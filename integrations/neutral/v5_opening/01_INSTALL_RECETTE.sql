-- V5 Alpha: approved opening carry-forward, isolated synthetic recipe only.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$' OR current_setting('server_version_num')::int<150000
 OR to_regclass('public.pilot_records') IS NOT NULL OR to_regclass('cloud4.closing_decision') IS NULL THEN
  RAISE EXCEPTION 'Isolated Cloud4 opening recipe required'; END IF;
END $$;
CREATE ROLE diavifin_v5_opening_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_opening_operator;
CREATE TABLE cloud4.opening_request (
 company_id bigint NOT NULL, request_id text NOT NULL CHECK(request_id ~ '^v5open_[A-Za-z0-9_-]{1,73}$'),
 source_year_id bigint NOT NULL, target_year_id bigint NOT NULL, closure_request_id text NOT NULL,
 journal_id bigint NOT NULL, period_id bigint NOT NULL, author_id bigint NOT NULL REFERENCES core.app_user(id),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 500 AND length(reason)<=500),
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 plan jsonb NOT NULL CHECK(jsonb_typeof(plan)='object' AND octet_length(plan::text)<=4000000),
 PRIMARY KEY(company_id,request_id), UNIQUE(company_id,request_id,target_year_id),
 CHECK(source_year_id<>target_year_id),
 FOREIGN KEY(company_id,source_year_id) REFERENCES core.fiscal_year(company_id,id),
 FOREIGN KEY(company_id,target_year_id) REFERENCES core.fiscal_year(company_id,id),
 FOREIGN KEY(company_id,closure_request_id) REFERENCES cloud4.closing_request(company_id,request_id),
 FOREIGN KEY(company_id,journal_id) REFERENCES accounting.journal(company_id,id),
 FOREIGN KEY(company_id,period_id) REFERENCES core.period(company_id,id)
);
CREATE TABLE cloud4.opening_decision (
 company_id bigint NOT NULL, request_id text NOT NULL,target_year_id bigint NOT NULL,
 reviewer_id bigint NOT NULL REFERENCES core.app_user(id), decision text NOT NULL CHECK(decision IN ('approve','reject')),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 500 AND length(reason)<=500),
 entry_id bigint UNIQUE,decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,request_id),
 FOREIGN KEY(company_id,request_id,target_year_id) REFERENCES cloud4.opening_request(company_id,request_id,target_year_id),
 FOREIGN KEY(company_id,entry_id) REFERENCES accounting.journal_entry(company_id,id),
 CHECK((decision='approve')=(entry_id IS NOT NULL))
);
CREATE UNIQUE INDEX v5_opening_once ON cloud4.opening_decision(company_id,target_year_id) WHERE decision='approve';
CREATE INDEX v5_opening_scope ON cloud4.opening_request(company_id,target_year_id);
CREATE TABLE cloud4.opening_lineage (
 company_id bigint NOT NULL,opening_line_id bigint NOT NULL,source_line_id bigint NOT NULL,party_id bigint NOT NULL,
 PRIMARY KEY(company_id,opening_line_id), UNIQUE(company_id,source_line_id),
 FOREIGN KEY(company_id,opening_line_id) REFERENCES accounting.journal_line(company_id,id),
 FOREIGN KEY(company_id,source_line_id) REFERENCES accounting.journal_line(company_id,id),
 FOREIGN KEY(company_id,party_id) REFERENCES operations.party(company_id,id),
 CHECK(opening_line_id<>source_line_id)
);
REVOKE ALL ON TABLE cloud4.opening_request,cloud4.opening_decision,cloud4.opening_lineage FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_opening_operator;
CREATE TRIGGER v5_opening_request_immutable BEFORE UPDATE OR DELETE ON cloud4.opening_request FOR EACH ROW EXECUTE FUNCTION cloud4.closing_immutable();
CREATE TRIGGER v5_opening_decision_immutable BEFORE UPDATE OR DELETE ON cloud4.opening_decision FOR EACH ROW EXECUTE FUNCTION cloud4.closing_immutable();
CREATE TRIGGER v5_opening_lineage_immutable BEFORE UPDATE OR DELETE ON cloud4.opening_lineage FOR EACH ROW EXECUTE FUNCTION cloud4.closing_immutable();
-- Opening plans are derived from the approved annual evidence, never client amounts.
CREATE FUNCTION cloud4.opening_preview(p_company bigint,p_source bigint,p_target bigint,p_journal bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE src core.fiscal_year%ROWTYPE; dst core.fiscal_year%ROWTYPE; cr cloud4.closing_request%ROWTYPE;
 first_period bigint; b jsonb; a jsonb; rows jsonb; gross_d numeric; gross_c numeric;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']); PERFORM cloud4.lock_company(p_company);
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT * INTO STRICT src FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_source) FOR SHARE;
 SELECT * INTO STRICT dst FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_target) FOR SHARE;
 IF NOT src.closed OR dst.closed OR src.end_date+1<>dst.start_date OR src.start_date<DATE '1900-01-01' OR dst.end_date>DATE '2199-12-31'
 OR EXISTS(SELECT 1 FROM core.fiscal_year y WHERE y.company_id=p_company AND y.id NOT IN (p_source,p_target) AND y.start_date<=dst.end_date AND y.end_date>=src.start_date) THEN
  RAISE EXCEPTION 'Consecutive closed/open non-overlapping years required'; END IF;
 SELECT r.* INTO STRICT cr FROM cloud4.closing_request r JOIN cloud4.closing_decision d USING(company_id,request_id)
 WHERE (r.company_id,r.fiscal_year_id)=(p_company,p_source) AND r.period_id IS NULL AND d.decision='approve';
 SELECT id INTO STRICT first_period FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,p_target) AND period_type='month' AND start_date=dst.start_date AND NOT closed;
 PERFORM cloud4.require_open(p_company,first_period,dst.start_date);
 IF (SELECT count(*) FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,p_target)) NOT BETWEEN 1 AND 24
 OR (SELECT max(end_date) FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,p_target)) IS DISTINCT FROM dst.end_date
 OR EXISTS(SELECT 1 FROM (SELECT p.*,lag(end_date,1,dst.start_date-1) OVER(ORDER BY start_date,id) AS prior_end FROM core.period p WHERE (p.company_id,p.fiscal_year_id)=(p_company,p_target)) q
 WHERE q.period_type<>'month' OR q.start_date<>q.prior_end+1 OR q.end_date<>least(dst.end_date,(date_trunc('month',q.start_date::timestamp)+interval '1 month - 1 day')::date)) THEN
  RAISE EXCEPTION 'Complete target monthly calendar required'; END IF;
 IF EXISTS(SELECT 1 FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,p_target) AND closed)
 OR EXISTS(SELECT 1 FROM accounting.journal_entry e JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id) WHERE (p.company_id,p.fiscal_year_id)=(p_company,p_target))
 OR EXISTS(SELECT 1 FROM accounting.journal_entry e WHERE e.company_id=p_company AND e.accounting_date BETWEEN dst.start_date AND dst.end_date) THEN
  RAISE EXCEPTION 'Target exercise must have no entries or closed periods'; END IF;
 PERFORM 1 FROM accounting.journal WHERE (company_id,id)=(p_company,p_journal) AND journal_type='opening' AND validation_status='validated' AND deleted_at IS NULL FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Validated opening journal required'; END IF;
 b:=cloud4.ledger_report(p_company,p_source,src.start_date,src.end_date);
 a:=cloud4.aging_report(p_company,p_source,src.end_date);
 IF b IS DISTINCT FROM cr.snapshot->'ledger' OR a IS DISTINCT FROM cr.snapshot->'aging' THEN RAISE EXCEPTION 'Annual evidence changed'; END IF;
 -- Validate the current bank evidence as well, including the scope of active banks.
 IF (SELECT count(*) FROM treasury.bank_account k WHERE k.company_id=p_company AND k.active AND k.deleted_at IS NULL)<>jsonb_array_length(cr.snapshot->'banks')
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(cr.snapshot->'banks') k WHERE NOT EXISTS(SELECT 1 FROM treasury.bank_account t WHERE (t.company_id,t.id)=(p_company,(k->>'bank_account_id')::bigint) AND t.active AND t.deleted_at IS NULL) OR cloud4.bank_reconciliation_report(p_company,(k->>'bank_account_id')::bigint,p_source,src.end_date) IS DISTINCT FROM k) THEN RAISE EXCEPTION 'Annual bank evidence changed'; END IF;
 -- Refuse unresolved or nonzero mapped bank carry until cross-year bank continuity is implemented.
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(cr.snapshot->'banks') k WHERE (k->>'bank_closing')::numeric<>0 OR (k->>'book_closing')::numeric<>0
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(k->'bank_lines') x WHERE (x->>'residual')::numeric<>0)
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(k->'book_lines') x WHERE (x->>'residual')::numeric<>0)) THEN RAISE EXCEPTION 'Bank opening or outstanding items require cross-year bank migration'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(b->'balance') x JOIN accounting.account ac ON (ac.company_id,ac.id)=(p_company,(x->>'account_id')::bigint)
 WHERE ((x->>'closing_debit')::numeric<>(x->>'closing_credit')::numeric) AND
 (ac.code !~ '^[1-5][0-9]{3,15}$' OR ac.account_class<>left(ac.code,1) OR ac.nature NOT IN ('asset','liability','equity') OR NOT ac.active OR ac.validation_status<>'validated' OR ac.deleted_at IS NOT NULL OR ac.auxiliary_type='other'
 OR EXISTS(SELECT 1 FROM treasury.bank_account k WHERE (k.company_id,k.account_id)=(p_company,ac.id) AND k.deleted_at IS NULL))) THEN
  RAISE EXCEPTION 'Nonzero result, unsupported/inactive account or bank balance; review closing'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(a->'lines') x WHERE (x->>'residual')::numeric<>0 AND (x->>'eligibility'<>'eligible' OR x->>'due_date' IS NULL AND ((x->>'party_type'='customer' AND (x->>'debit')::numeric>0) OR (x->>'party_type'='supplier' AND (x->>'credit')::numeric>0)))) THEN
  RAISE EXCEPTION 'Unresolved auxiliary line or missing due date'; END IF;
 IF EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
 JOIN accounting.account ac ON (ac.company_id,ac.id)=(l.company_id,l.account_id)
 WHERE e.company_id=p_company AND e.accounting_date BETWEEN src.start_date AND src.end_date AND e.posting_state='posted' AND e.validation_status='validated' AND left(ac.code,1) IN ('1','2','3','4','5') AND l.deleted_at IS NULL
 AND (l.foreign_currency_code IS NOT NULL OR l.foreign_amount IS NOT NULL OR l.fx_rate IS NOT NULL OR l.project_id IS NOT NULL OR l.cost_center_id IS NOT NULL OR l.establishment_id IS NOT NULL
 OR (ac.auxiliary_type IS DISTINCT FROM 'customer' AND ac.auxiliary_type IS DISTINCT FROM 'supplier' AND (l.auxiliary_code IS NOT NULL OR l.due_date IS NOT NULL OR l.matching_code IS NOT NULL)))) THEN
  RAISE EXCEPTION 'Unsupported dimensional or foreign currency opening'; END IF;
 WITH proposed AS (
 SELECT ac.id account_id,ac.code account_code,NULL::bigint source_line_id,NULL::bigint party_id,NULL::text auxiliary_code,NULL::date due_date,
 (x->>'closing_debit')::numeric debit,(x->>'closing_credit')::numeric credit
 FROM jsonb_array_elements(b->'balance') x JOIN accounting.account ac ON (ac.company_id,ac.id)=(p_company,(x->>'account_id')::bigint)
 WHERE ac.auxiliary_type IS DISTINCT FROM 'customer' AND ac.auxiliary_type IS DISTINCT FROM 'supplier' AND (x->>'closing_debit')::numeric<>(x->>'closing_credit')::numeric
 UNION ALL
 SELECT ac.id,ac.code,(x->>'line_id')::bigint,(x->>'party_id')::bigint,x->>'auxiliary_code',(x->>'due_date')::date,
 CASE WHEN (x->>'debit')::numeric>0 THEN (x->>'residual')::numeric ELSE 0 END,
 CASE WHEN (x->>'credit')::numeric>0 THEN (x->>'residual')::numeric ELSE 0 END
 FROM jsonb_array_elements(a->'lines') x JOIN accounting.account ac ON (ac.company_id,ac.id)=(p_company,(x->>'account_id')::bigint)
 WHERE (x->>'residual')::numeric>0
 )
 SELECT coalesce(jsonb_agg(jsonb_build_object('account_id',account_id,'account_code',account_code,'source_line_id',source_line_id,'party_id',party_id,'auxiliary_code',auxiliary_code,'due_date',due_date,'debit',debit::numeric(24,2)::text,'credit',credit::numeric(24,2)::text) ORDER BY account_id,source_line_id NULLS FIRST),'[]'::jsonb),coalesce(sum(debit),0),coalesce(sum(credit),0) INTO rows,gross_d,gross_c FROM proposed;
 IF jsonb_array_length(rows) NOT BETWEEN 2 AND 500 OR gross_d<>gross_c OR gross_d<=0 OR (SELECT count(DISTINCT x->>'account_id') FROM jsonb_array_elements(rows) x)<2
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(rows) x JOIN accounting.account ac ON (ac.company_id,ac.id)=(p_company,(x->>'account_id')::bigint) WHERE ac.code !~ '^[1-5][0-9]{3,15}$' OR ac.account_class<>left(ac.code,1) OR ac.nature NOT IN ('asset','liability','equity') OR NOT ac.active OR ac.deleted_at IS NOT NULL OR ac.validation_status<>'validated' OR greatest((x->>'debit')::numeric,(x->>'credit')::numeric)>=10000000000000000 OR EXISTS(SELECT 1 FROM treasury.bank_account k WHERE (k.company_id,k.account_id)=(p_company,ac.id) AND k.deleted_at IS NULL))
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(b->'balance') x WHERE (x->>'closing_debit')::numeric-(x->>'closing_credit')::numeric<>coalesce((SELECT sum((r->>'debit')::numeric-(r->>'credit')::numeric) FROM jsonb_array_elements(rows) r WHERE r->>'account_id'=x->>'account_id'),0)) THEN
  RAISE EXCEPTION 'Opening plan not balanced or inconsistent with closing accounts'; END IF;
 RETURN jsonb_build_object('recipe_only',true,'currency','MAD','company_id',p_company,'source_year_id',p_source,'target_year_id',p_target,'closure_request_id',cr.request_id,'journal_id',p_journal,'period_id',first_period,'opening_date',dst.start_date,'total_debit',gross_d::numeric(24,2)::text,'total_credit',gross_c::numeric(24,2)::text,'lines',rows);
END $$;
CREATE FUNCTION cloud4.inspect_opening(p_company bigint,p_request text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE result jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT jsonb_build_object('recipe_only',true,'company_id',r.company_id,'request_id',r.request_id,'author_id',r.author_id,'reason',r.reason,'submitted_at',r.submitted_at,'plan',r.plan,
 'state',coalesce(CASE d.decision WHEN 'approve' THEN 'approved' WHEN 'reject' THEN 'rejected' END,'submitted'),'reviewer_id',d.reviewer_id,'decision_reason',d.reason,'decided_at',d.decided_at,'entry_id',d.entry_id)
 INTO result FROM cloud4.opening_request r LEFT JOIN cloud4.opening_decision d USING(company_id,request_id) WHERE (r.company_id,r.request_id)=(p_company,p_request);
 IF result IS NULL THEN RAISE EXCEPTION 'Unknown opening request'; END IF; RETURN result;
END $$;
CREATE FUNCTION cloud4.request_opening(p_company bigint,p_request text,p_source bigint,p_target bigint,p_journal bigint,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; r cloud4.opening_request%ROWTYPE; plan jsonb;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst','reviewer']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['analyst','reviewer']);
 IF p_request IS NULL OR p_request !~ '^v5open_[A-Za-z0-9_-]{1,73}$' OR p_reason IS NULL OR length(btrim(p_reason))<1 OR length(p_reason)>500 THEN RAISE EXCEPTION 'Invalid opening request'; END IF;
 SELECT * INTO r FROM cloud4.opening_request WHERE (company_id,request_id)=(p_company,p_request);
 IF FOUND THEN
  IF (r.author_id,r.source_year_id,r.target_year_id,r.journal_id,r.reason) IS DISTINCT FROM (who,p_source,p_target,p_journal,p_reason) THEN RAISE EXCEPTION 'Opening request conflict'; END IF;
  RETURN cloud4.inspect_opening(p_company,p_request);
 END IF;
 IF EXISTS(SELECT 1 FROM cloud4.opening_request q LEFT JOIN cloud4.opening_decision d USING(company_id,request_id) WHERE (q.company_id,q.target_year_id)=(p_company,p_target) AND (d.request_id IS NULL OR d.decision='approve')) THEN RAISE EXCEPTION 'Pending or approved opening already exists'; END IF;
 plan:=cloud4.opening_preview(p_company,p_source,p_target,p_journal);
 INSERT INTO cloud4.opening_request(company_id,request_id,source_year_id,target_year_id,closure_request_id,journal_id,period_id,author_id,reason,plan)
 VALUES(p_company,p_request,p_source,p_target,plan->>'closure_request_id',p_journal,(plan->>'period_id')::bigint,who,p_reason,plan);
 RETURN cloud4.inspect_opening(p_company,p_request);
END $$;
CREATE FUNCTION cloud4.decide_opening(p_company bigint,p_request text,p_decision text,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; r cloud4.opening_request%ROWTYPE; actual jsonb; item jsonb; eid bigint; lid bigint; n integer:=0; book jsonb; aging jsonb;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['director']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['director']);
 IF p_decision IS NULL OR p_decision NOT IN ('approve','reject') OR p_reason IS NULL OR length(btrim(p_reason))<1 OR length(p_reason)>500 THEN RAISE EXCEPTION 'Invalid opening decision'; END IF;
 SELECT * INTO STRICT r FROM cloud4.opening_request WHERE (company_id,request_id)=(p_company,p_request) FOR UPDATE;
 IF r.author_id=who OR EXISTS(SELECT 1 FROM cloud4.opening_decision WHERE (company_id,request_id)=(p_company,p_request)) THEN RAISE EXCEPTION 'Self approval or repeated decision forbidden'; END IF;
 IF p_decision='approve' THEN
  actual:=cloud4.opening_preview(p_company,r.source_year_id,r.target_year_id,r.journal_id);
  IF actual IS DISTINCT FROM r.plan THEN RAISE EXCEPTION 'Opening plan changed'; END IF;
  PERFORM set_config('app.user_id',who::text,true);
  INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,source_type,created_by,updated_by,validation_status)
  VALUES(p_company,r.journal_id,r.period_id,'AN-'||r.target_year_id::text,(actual->>'opening_date')::date,'Report a-nouveaux exercice '||r.source_year_id::text,'calculated',r.author_id,who,'submitted') RETURNING id INTO eid;
  FOR item IN SELECT value FROM jsonb_array_elements(actual->'lines') LOOP
   n:=n+1;
   INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,auxiliary_code,due_date,label,debit,credit,source_type,created_by,updated_by,validation_status)
   VALUES(p_company,eid,n,(item->>'account_id')::bigint,item->>'auxiliary_code',(item->>'due_date')::date,'A-nouveaux', (item->>'debit')::numeric,(item->>'credit')::numeric,'calculated',r.author_id,who,'validated') RETURNING id INTO lid;
   IF item->>'source_line_id' IS NOT NULL THEN INSERT INTO cloud4.opening_lineage(company_id,opening_line_id,source_line_id,party_id) VALUES(p_company,lid,(item->>'source_line_id')::bigint,(item->>'party_id')::bigint); END IF;
  END LOOP;
  UPDATE accounting.journal_entry SET validation_status='validated',posting_state='posted' WHERE (company_id,id)=(p_company,eid);
  book:=cloud4.ledger_report(p_company,r.target_year_id,(actual->>'opening_date')::date,(actual->>'opening_date')::date);
  aging:=cloud4.aging_report(p_company,r.target_year_id,(actual->>'opening_date')::date);
  IF jsonb_array_length(book->'ledger')<>n OR EXISTS(SELECT 1 FROM jsonb_array_elements(book->'balance') b WHERE (b->>'closing_debit')::numeric-(b->>'closing_credit')::numeric<>coalesce((SELECT sum((x->>'debit')::numeric-(x->>'credit')::numeric) FROM jsonb_array_elements(actual->'lines') x WHERE x->>'account_id'=b->>'account_id'),0))
  OR EXISTS(SELECT 1 FROM jsonb_array_elements(actual->'lines') WITH ORDINALITY AS x(item,ord) LEFT JOIN accounting.journal_line l ON (l.company_id,l.entry_id,l.line_number)=(p_company,eid,x.ord::int) LEFT JOIN cloud4.opening_lineage g ON (g.company_id,g.opening_line_id)=(l.company_id,l.id)
  WHERE l.id IS NULL OR l.account_id IS DISTINCT FROM (x.item->>'account_id')::bigint OR l.debit IS DISTINCT FROM (x.item->>'debit')::numeric OR l.credit IS DISTINCT FROM (x.item->>'credit')::numeric OR l.auxiliary_code IS DISTINCT FROM x.item->>'auxiliary_code' OR l.due_date IS DISTINCT FROM (x.item->>'due_date')::date OR g.source_line_id IS DISTINCT FROM (x.item->>'source_line_id')::bigint OR g.party_id IS DISTINCT FROM (x.item->>'party_id')::bigint
  OR ((x.item->>'source_line_id') IS NOT NULL AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(aging->'lines') y WHERE (y->>'line_id')::bigint=l.id AND (y->>'party_id')::bigint=(x.item->>'party_id')::bigint AND y->>'eligibility'='eligible' AND (y->>'residual')::numeric=abs(l.debit-l.credit)))) THEN
   RAISE EXCEPTION 'Opening readback failed'; END IF;
 END IF;
 INSERT INTO cloud4.opening_decision(company_id,request_id,target_year_id,reviewer_id,decision,reason,entry_id) VALUES(p_company,p_request,r.target_year_id,who,p_decision,p_reason,eid);
 RETURN cloud4.inspect_opening(p_company,p_request);
END $$;
-- Reserve opening journals for the approved generator, not the generic manual submission route.
CREATE FUNCTION cloud4.opening_journal_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM accounting.journal j WHERE (j.company_id,j.id)=(NEW.company_id,NEW.journal_id) AND (j.journal_type='opening' OR j.code='AN')) AND
 (NEW.source_type<>'calculated' OR NOT EXISTS(SELECT 1 FROM cloud4.opening_request r JOIN core.fiscal_year y ON (y.company_id,y.id)=(r.company_id,r.target_year_id)
 LEFT JOIN cloud4.opening_decision d ON (d.company_id,d.request_id)=(r.company_id,r.request_id) WHERE (r.company_id,r.journal_id,r.period_id)=(NEW.company_id,NEW.journal_id,NEW.period_id) AND d.request_id IS NULL AND NEW.accounting_date=y.start_date AND NEW.entry_number='AN-'||r.target_year_id::text AND NEW.created_by=r.author_id)) THEN
  RAISE EXCEPTION 'Opening journals reserved for the opening approval workflow'; END IF; RETURN NEW;
END $$;
CREATE TRIGGER v5_opening_journal_guard BEFORE INSERT OR UPDATE ON accounting.journal_entry FOR EACH ROW EXECUTE FUNCTION cloud4.opening_journal_guard();
REVOKE ALL ON FUNCTION cloud4.opening_preview(bigint,bigint,bigint,bigint),cloud4.inspect_opening(bigint,text),cloud4.request_opening(bigint,text,bigint,bigint,bigint,text),cloud4.decide_opening(bigint,text,text,text),cloud4.opening_journal_guard() FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_opening_operator;
GRANT EXECUTE ON FUNCTION cloud4.opening_preview(bigint,bigint,bigint,bigint),cloud4.inspect_opening(bigint,text),cloud4.request_opening(bigint,text,bigint,bigint,bigint,text),cloud4.decide_opening(bigint,text,text,text) TO diavifin_v5_opening_operator;
COMMIT;

-- V5 Alpha: closing result in N, allocation after approved opening in N+1.
-- Synthetic Cloud4 recipe only. No official tax/legal approval or payment.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$' OR current_setting('server_version_num')::int<150000
 OR to_regclass('public.pilot_records') IS NOT NULL OR to_regclass('cloud4.opening_decision') IS NULL
 OR to_regprocedure('cloud4.statement_source(bigint,bigint,date,integer,text)') IS NULL THEN
  RAISE EXCEPTION 'Isolated Cloud4 result recipe required'; END IF;
END $$;
CREATE ROLE diavifin_v5_result_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_result_operator;
CREATE TABLE cloud4.result_request (
 company_id bigint NOT NULL REFERENCES core.company(id),
 request_id text NOT NULL CHECK(request_id ~ '^v5result_[A-Za-z0-9_-]{1,70}$'),
 kind text NOT NULL CHECK(kind IN ('close','allocate')),
 fiscal_year_id bigint NOT NULL,
 period_id bigint NOT NULL,
 journal_id bigint NOT NULL,
 result_account_id bigint,
 opening_request_id text,
 author_id bigint NOT NULL REFERENCES core.app_user(id),
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object' AND octet_length(payload::text)<=64000),
 plan jsonb NOT NULL CHECK(jsonb_typeof(plan)='object' AND octet_length(plan::text)<=16000000),
 PRIMARY KEY(company_id,request_id),
 UNIQUE(company_id,request_id,kind,fiscal_year_id),
 FOREIGN KEY(company_id,fiscal_year_id) REFERENCES core.fiscal_year(company_id,id),
 FOREIGN KEY(company_id,period_id) REFERENCES core.period(company_id,id),
 FOREIGN KEY(company_id,journal_id) REFERENCES accounting.journal(company_id,id),
 FOREIGN KEY(company_id,result_account_id) REFERENCES accounting.account(company_id,id),
 FOREIGN KEY(company_id,opening_request_id) REFERENCES cloud4.opening_request(company_id,request_id),
 CHECK((kind='close' AND opening_request_id IS NULL) OR (kind='allocate' AND opening_request_id IS NOT NULL AND result_account_id IS NOT NULL))
);
CREATE TABLE cloud4.result_decision (
 company_id bigint NOT NULL,
 request_id text NOT NULL,
 kind text NOT NULL,
 fiscal_year_id bigint NOT NULL,
 reviewer_id bigint NOT NULL REFERENCES core.app_user(id),
 decision text NOT NULL CHECK(decision IN ('approve','reject')),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 500 AND length(reason)<=500),
 decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 entry_id bigint,
 PRIMARY KEY(company_id,request_id),
 FOREIGN KEY(company_id,request_id,kind,fiscal_year_id) REFERENCES cloud4.result_request(company_id,request_id,kind,fiscal_year_id),
 FOREIGN KEY(company_id,entry_id) REFERENCES accounting.journal_entry(company_id,id),
 UNIQUE(company_id,entry_id),
 CHECK((decision='approve')=(entry_id IS NOT NULL))
);
CREATE UNIQUE INDEX v5_result_one_approval ON cloud4.result_decision(company_id,kind,fiscal_year_id) WHERE decision='approve';
CREATE INDEX v5_result_scope ON cloud4.result_request(company_id,kind,fiscal_year_id);
REVOKE ALL ON TABLE cloud4.result_request,cloud4.result_decision FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_result_operator;
CREATE TRIGGER v5_result_request_immutable BEFORE UPDATE OR DELETE ON cloud4.result_request FOR EACH ROW EXECUTE FUNCTION cloud4.closing_immutable();
CREATE TRIGGER v5_result_decision_immutable BEFORE UPDATE OR DELETE ON cloud4.result_decision FOR EACH ROW EXECUTE FUNCTION cloud4.closing_immutable();

-- All amount construction is server-side. The account role checks reuse the
-- existing general-model conventions in backend/year_end_operations.py.
CREATE FUNCTION cloud4.result_preview(p_company bigint,p jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE fy core.fiscal_year%ROWTYPE; pe core.period%ROWTYPE; j accounting.journal%ROWTYPE;
 a accounting.account%ROWTYPE; op cloud4.opening_request%ROWTYPE; od cloud4.opening_decision%ROWTYPE;
 prior cloud4.result_request%ROWTYPE; v_kind text; yr bigint; aid bigint; dt date;
 result numeric:=0; n numeric; total numeric:=0; item jsonb; source jsonb; lines jsonb:='[]'; ids bigint[]:='{}';
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 PERFORM cloud4.lock_company(p_company);
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 IF jsonb_typeof(p) IS DISTINCT FROM 'object' OR octet_length(p::text)>64000 THEN RAISE EXCEPTION 'Invalid result payload'; END IF;
 IF NOT(p ?& ARRAY['kind','fiscal_year_id','journal_id','accounting_date','result_account_id','opening_request_id','destinations','mapping_version','evidence_ref','distribution_evidence'])
 OR (SELECT count(*) FROM jsonb_object_keys(p))<>10 OR p->>'kind' IS NULL OR p->>'kind' NOT IN ('close','allocate')
 OR jsonb_typeof(p->'fiscal_year_id')<>'number' OR p->>'fiscal_year_id' !~ '^[1-9][0-9]{0,17}$'
 OR jsonb_typeof(p->'journal_id')<>'number' OR p->>'journal_id' !~ '^[1-9][0-9]{0,17}$'
 OR jsonb_typeof(p->'accounting_date')<>'string' OR p->>'accounting_date' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
 OR jsonb_typeof(p->'evidence_ref')<>'string' OR length(btrim(p->>'evidence_ref'))<1 OR length(p->>'evidence_ref')>500 OR p->>'evidence_ref' ~ '[[:cntrl:]]'
 OR jsonb_typeof(p->'destinations')<>'array'
 OR (p->'result_account_id'<>'null'::jsonb AND (jsonb_typeof(p->'result_account_id')<>'number' OR p->>'result_account_id' !~ '^[1-9][0-9]{0,17}$'))
 OR (p->'distribution_evidence'<>'null'::jsonb AND (jsonb_typeof(p->'distribution_evidence')<>'string' OR length(btrim(p->>'distribution_evidence'))<1 OR length(p->>'distribution_evidence')>500 OR p->>'distribution_evidence' ~ '[[:cntrl:]]')) THEN
  RAISE EXCEPTION 'Invalid result payload'; END IF;
 v_kind:=p->>'kind'; yr:=(p->>'fiscal_year_id')::bigint; aid:=(p->>'result_account_id')::bigint; dt:=(p->>'accounting_date')::date;
 SELECT * INTO STRICT fy FROM core.fiscal_year WHERE (company_id,id)=(p_company,yr) AND NOT closed FOR SHARE;
 IF dt NOT BETWEEN fy.start_date AND fy.end_date OR dt NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31' THEN RAISE EXCEPTION 'Invalid result date'; END IF;
 SELECT * INTO STRICT pe FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,yr) AND period_type='month' AND NOT closed AND dt BETWEEN start_date AND end_date FOR SHARE;
 PERFORM cloud4.require_open(p_company,pe.id,dt);
 SELECT * INTO STRICT j FROM accounting.journal WHERE (company_id,id)=(p_company,(p->>'journal_id')::bigint) AND validation_status='validated' AND deleted_at IS NULL FOR SHARE;
 IF j.journal_type<>(CASE v_kind WHEN 'close' THEN 'result_closing' ELSE 'result_allocation' END) THEN RAISE EXCEPTION 'Dedicated result journal required'; END IF;
 IF EXISTS(SELECT 1 FROM cloud4.result_decision d WHERE (d.company_id,d.kind,d.fiscal_year_id)=(p_company,v_kind,yr) AND d.decision='approve') THEN RAISE EXCEPTION 'Result operation already approved'; END IF;
 IF v_kind='close' THEN
  IF dt<>fy.end_date OR p->'opening_request_id'<>'null'::jsonb OR p->'distribution_evidence'<>'null'::jsonb OR jsonb_array_length(p->'destinations')<>0
  OR jsonb_typeof(p->'mapping_version')<>'number' OR p->>'mapping_version' !~ '^[1-9][0-9]{0,9}$' THEN RAISE EXCEPTION 'Invalid result closing parameters'; END IF;
  -- All prior months approved, no pending entries/allocations, valid bank coverage.
  PERFORM cloud4.closing_preview(p_company,yr,pe.id);
  source:=cloud4.statement_source(p_company,yr,dt,(p->>'mapping_version')::integer,p->>'evidence_ref');
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(source->'accounts') accrow WHERE accrow->>'account_class'<>left(accrow->>'account_code',1)) OR EXISTS(SELECT 1 FROM jsonb_array_elements(source->'ledger'->'balance') b WHERE b->>'account_code' ~ '^[67]' AND ((b->>'opening_debit')::numeric<>0 OR (b->>'opening_credit')::numeric<>0)) THEN RAISE EXCEPTION 'Invalid result class or opening'; END IF;
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(source->'ledger'->'balance') b
   WHERE b->>'account_code' ~ '^119[19]' AND (b->>'closing_debit')::numeric<>(b->>'closing_credit')::numeric) THEN RAISE EXCEPTION 'Prior result balance must first be allocated'; END IF;
  -- No loss of analytical dimensions or currency during aggregation.
  IF EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
   JOIN accounting.account ac ON (ac.company_id,ac.id)=(l.company_id,l.account_id)
   WHERE l.company_id=p_company AND e.accounting_date BETWEEN fy.start_date AND dt AND e.posting_state='posted' AND e.deleted_at IS NULL
   AND ac.account_class IN ('6','7') AND (l.auxiliary_code IS NOT NULL OR l.project_id IS NOT NULL OR l.cost_center_id IS NOT NULL OR l.establishment_id IS NOT NULL OR l.foreign_currency_code IS NOT NULL OR l.foreign_amount IS NOT NULL OR l.fx_rate IS NOT NULL OR l.matching_code IS NOT NULL)) THEN
   RAISE EXCEPTION 'Analytical or foreign currency result closing requires dedicated review'; END IF;
  FOR item IN SELECT value FROM jsonb_array_elements(source->'ledger'->'balance') WHERE value->>'account_code' ~ '^[67]' ORDER BY (value->>'account_id')::bigint LOOP
   n:=(item->>'closing_debit')::numeric-(item->>'closing_credit')::numeric;
   IF n=0 THEN CONTINUE; END IF;
   SELECT * INTO STRICT a FROM accounting.account WHERE (company_id,id)=(p_company,(item->>'account_id')::bigint) AND active AND deleted_at IS NULL AND validation_status='validated' AND auxiliary_type IS NULL FOR SHARE;
   IF a.account_class NOT IN ('6','7') OR a.account_class<>left(a.code,1) OR a.nature<>(CASE a.account_class WHEN '6' THEN 'expense' ELSE 'income' END) OR abs(n)>=10000000000000000 OR n<>round(n,2) THEN RAISE EXCEPTION 'Invalid result account balance'; END IF;
   result:=result-n;
   lines:=lines||jsonb_build_array(jsonb_build_object('account_id',a.id,'account_code',a.code,'account_version',a.row_version,'debit',greatest(-n,0)::numeric(24,2)::text,'credit',greatest(n,0)::numeric(24,2)::text));
  END LOOP;
  IF jsonb_array_length(lines)=0 THEN RAISE EXCEPTION 'No nonzero result accounts to settle'; END IF;
  IF result=0 THEN
   IF aid IS NOT NULL THEN RAISE EXCEPTION 'Zero result must not carry a result account'; END IF;
  ELSE
   SELECT * INTO STRICT a FROM accounting.account WHERE (company_id,id)=(p_company,aid) AND active AND deleted_at IS NULL AND validation_status='validated' AND account_class='1' AND nature='equity' AND auxiliary_type IS NULL FOR SHARE;
   IF a.code !~ (CASE WHEN result>0 THEN '^1191[0-9]{0,12}$' ELSE '^1199[0-9]{0,12}$' END) OR abs(result)>=10000000000000000 THEN RAISE EXCEPTION 'Result account or amount incompatible'; END IF;
   lines:=lines||jsonb_build_array(jsonb_build_object('account_id',a.id,'account_code',a.code,'account_version',a.row_version,'debit',greatest(-result,0)::numeric(24,2)::text,'credit',greatest(result,0)::numeric(24,2)::text));
  END IF;
 ELSE
  IF p->'mapping_version'<>'null'::jsonb OR aid IS NULL OR jsonb_typeof(p->'opening_request_id')<>'string' OR p->>'opening_request_id' !~ '^v5open_[A-Za-z0-9_-]{1,73}$' OR jsonb_array_length(p->'destinations') NOT BETWEEN 1 AND 30 THEN RAISE EXCEPTION 'Invalid allocation parameters'; END IF;
  SELECT * INTO STRICT op FROM cloud4.opening_request WHERE (company_id,request_id,target_year_id)=(p_company,p->>'opening_request_id',yr) FOR SHARE;
  SELECT * INTO STRICT od FROM cloud4.opening_decision WHERE (company_id,request_id)=(p_company,op.request_id) AND decision='approve' FOR SHARE;
  SELECT r.* INTO STRICT prior FROM cloud4.result_request r JOIN cloud4.result_decision d USING(company_id,request_id)
   WHERE (r.company_id,r.fiscal_year_id,r.kind,r.result_account_id)=(p_company,op.source_year_id,'close',aid) AND d.decision='approve';
  result:=(prior.plan->>'result_amount')::numeric;
  IF result=0 OR NOT EXISTS(SELECT 1 FROM core.fiscal_year y WHERE (y.company_id,y.id)=(p_company,op.source_year_id) AND y.closed AND y.end_date+1=fy.start_date)
  OR NOT EXISTS(SELECT 1 FROM accounting.journal_entry e WHERE (e.company_id,e.id)=(p_company,od.entry_id) AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL AND e.accounting_date=fy.start_date)
  THEN RAISE EXCEPTION 'Approved consecutive opening and result required'; END IF;
  SELECT * INTO STRICT a FROM accounting.account WHERE (company_id,id)=(p_company,aid) AND active AND deleted_at IS NULL AND validation_status='validated' AND account_class='1' AND nature='equity' AND auxiliary_type IS NULL FOR SHARE;
  IF a.code !~ (CASE WHEN result>0 THEN '^1191[0-9]{0,12}$' ELSE '^1199[0-9]{0,12}$' END) THEN RAISE EXCEPTION 'Invalid result carry account'; END IF;
  IF (SELECT count(*) FROM accounting.journal_line l WHERE (l.company_id,l.entry_id,l.account_id)=(p_company,od.entry_id,aid) AND l.deleted_at IS NULL AND l.validation_status='validated' AND l.credit-l.debit=result)<>1
  OR (SELECT count(*) FROM accounting.journal_line l WHERE (l.company_id,l.entry_id,l.account_id)=(p_company,od.entry_id,aid) AND l.deleted_at IS NULL)<>1
  OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id) WHERE l.company_id=p_company AND l.account_id=aid AND e.accounting_date BETWEEN fy.start_date AND fy.end_date AND e.id<>od.entry_id AND e.deleted_at IS NULL AND l.deleted_at IS NULL AND e.validation_status NOT IN ('rejected','void')) THEN RAISE EXCEPTION 'Result opening must be exclusive and exact'; END IF;
  -- Only a gross payable proposal, no cash payment or tax calculation.
  -- Negative retained earnings block dividends in this limited workflow.
  source:=jsonb_build_object('source_year_id',op.source_year_id,'opening_request_id',op.request_id,'opening_entry_id',od.entry_id,'closing_result_request_id',prior.request_id,'result_account_id',aid,'result_amount',result::numeric(24,2)::text);
  lines:=jsonb_build_array(jsonb_build_object('account_id',a.id,'account_code',a.code,'account_version',a.row_version,'debit',greatest(result,0)::numeric(24,2)::text,'credit',greatest(-result,0)::numeric(24,2)::text));
  ids:=ARRAY[aid];
  FOR item IN SELECT value FROM jsonb_array_elements(p->'destinations') ORDER BY (value->>'account_id')::bigint LOOP
   IF jsonb_typeof(item) IS DISTINCT FROM 'object' OR NOT(item ?& ARRAY['account_id','amount']) OR (SELECT count(*) FROM jsonb_object_keys(item))<>2
   OR jsonb_typeof(item->'account_id')<>'number' OR item->>'account_id' !~ '^[1-9][0-9]{0,17}$' OR jsonb_typeof(item->'amount')<>'string' OR item->>'amount' !~ '^(0|[1-9][0-9]{0,15})\.[0-9]{2}$' THEN RAISE EXCEPTION 'Invalid allocation line'; END IF;
   n:=(item->>'amount')::numeric;
   SELECT * INTO STRICT a FROM accounting.account WHERE (company_id,id)=(p_company,(item->>'account_id')::bigint) AND active AND deleted_at IS NULL AND validation_status='validated' AND auxiliary_type IS NULL FOR SHARE;
   IF a.id=ANY(ids) OR n<=0 OR (result<0 AND (a.code !~ '^1169[0-9]{0,12}$' OR a.nature<>'equity' OR a.account_class<>'1'))
   OR (result>0 AND NOT ((a.code ~ '^(1140|1151|1152|1161)[0-9]{0,12}$' AND a.nature='equity' AND a.account_class='1') OR (a.code ~ '^4465[0-9]{0,12}$' AND a.nature='liability' AND a.account_class='4'))) THEN RAISE EXCEPTION 'Invalid or duplicate allocation destination'; END IF;
   IF a.code ~ '^4465' AND (p->'distribution_evidence'='null'::jsonb OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.account ac ON (ac.company_id,ac.id)=(l.company_id,l.account_id) WHERE (l.company_id,l.entry_id)=(p_company,od.entry_id) AND ac.code ~ '^1169' AND l.debit>l.credit AND l.deleted_at IS NULL) OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id) JOIN accounting.account ac ON (ac.company_id,ac.id)=(l.company_id,l.account_id) WHERE l.company_id=p_company AND e.accounting_date BETWEEN fy.start_date AND dt AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL AND l.deleted_at IS NULL AND l.validation_status='validated' AND ac.code ~ '^1169' GROUP BY ac.id HAVING sum(l.debit-l.credit)>0)) THEN RAISE EXCEPTION 'Distribution requires reviewed evidence and no carried losses'; END IF;
   ids:=array_append(ids,a.id); total:=total+n;
   lines:=lines||jsonb_build_array(jsonb_build_object('account_id',a.id,'account_code',a.code,'account_version',a.row_version,'debit',CASE WHEN result<0 THEN n ELSE 0 END::numeric(24,2)::text,'credit',CASE WHEN result>0 THEN n ELSE 0 END::numeric(24,2)::text));
  END LOOP;
  IF total<>abs(result) THEN RAISE EXCEPTION 'Allocation must equal full prior result'; END IF;
 END IF;
 IF jsonb_array_length(lines) NOT BETWEEN 2 AND 500 OR (SELECT sum((x->>'debit')::numeric-(x->>'credit')::numeric) FROM jsonb_array_elements(lines) x)<>0 THEN RAISE EXCEPTION 'Unbalanced or oversized result entry'; END IF;
 RETURN jsonb_build_object('recipe_only',true,'company_id',p_company,'payload',p,'period_id',pe.id,'journal_version',j.row_version,'result_amount',result::numeric(24,2)::text,'lines',lines,'source',source);
END $$;

CREATE FUNCTION cloud4.inspect_result(p_company bigint,p_request text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT jsonb_build_object('recipe_only',true,'company_id',q.company_id,'request_id',q.request_id,'author_id',q.author_id,'submitted_at',q.submitted_at,'plan',q.plan,'state',coalesce(CASE d.decision WHEN 'approve' THEN 'approved' WHEN 'reject' THEN 'rejected' END,'submitted'),'reviewer_id',d.reviewer_id,'decision_reason',d.reason,'decided_at',d.decided_at,'entry_id',d.entry_id)
 INTO r FROM cloud4.result_request q LEFT JOIN cloud4.result_decision d USING(company_id,request_id) WHERE (q.company_id,q.request_id)=(p_company,p_request);
 IF r IS NULL THEN RAISE EXCEPTION 'Unknown result request'; END IF; RETURN r;
END $$;
CREATE FUNCTION cloud4.request_result(p_company bigint,p_request text,p jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; q cloud4.result_request%ROWTYPE; plan jsonb;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst','reviewer']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['analyst','reviewer']);
 IF p_request IS NULL OR p_request !~ '^v5result_[A-Za-z0-9_-]{1,70}$' THEN RAISE EXCEPTION 'Invalid result request identifier'; END IF;
 SELECT * INTO q FROM cloud4.result_request WHERE (company_id,request_id)=(p_company,p_request);
 IF FOUND THEN
  IF q.author_id<>who OR q.payload IS DISTINCT FROM p THEN RAISE EXCEPTION 'Result request conflict'; END IF;
  RETURN cloud4.inspect_result(p_company,p_request);
 END IF;
 plan:=cloud4.result_preview(p_company,p);
 IF EXISTS(SELECT 1 FROM cloud4.result_request r LEFT JOIN cloud4.result_decision d USING(company_id,request_id) WHERE (r.company_id,r.kind,r.fiscal_year_id)=(p_company,p->>'kind',(p->>'fiscal_year_id')::bigint) AND d.request_id IS NULL) THEN RAISE EXCEPTION 'Pending result request exists'; END IF;
 INSERT INTO cloud4.result_request(company_id,request_id,kind,fiscal_year_id,period_id,journal_id,result_account_id,opening_request_id,author_id,payload,plan)
 VALUES(p_company,p_request,p->>'kind',(p->>'fiscal_year_id')::bigint,(plan->>'period_id')::bigint,(p->>'journal_id')::bigint,(p->>'result_account_id')::bigint,p->>'opening_request_id',who,p,plan);
 RETURN cloud4.inspect_result(p_company,p_request);
END $$;
CREATE FUNCTION cloud4.decide_result(p_company bigint,p_request text,p_decision text,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; q cloud4.result_request%ROWTYPE; actual jsonb; item jsonb; eid bigint; n integer:=0; dt date; label text; book jsonb;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['director']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['director']);
 IF p_decision IS NULL OR p_decision NOT IN ('approve','reject') OR p_reason IS NULL OR length(btrim(p_reason))<1 OR length(p_reason)>500 OR p_reason ~ '[[:cntrl:]]' THEN RAISE EXCEPTION 'Invalid result decision'; END IF;
 SELECT * INTO STRICT q FROM cloud4.result_request WHERE (company_id,request_id)=(p_company,p_request) FOR UPDATE;
 IF q.author_id=who OR EXISTS(SELECT 1 FROM cloud4.result_decision WHERE (company_id,request_id)=(p_company,p_request)) THEN RAISE EXCEPTION 'Self approval or repeated decision forbidden'; END IF;
 IF p_decision='approve' THEN
  actual:=cloud4.result_preview(p_company,q.payload);
  IF actual IS DISTINCT FROM q.plan THEN RAISE EXCEPTION 'Result plan changed; reject and resubmit'; END IF;
  dt:=(q.payload->>'accounting_date')::date; label:=CASE q.kind WHEN 'close' THEN 'Solde des comptes de resultat' ELSE 'Affectation du resultat reporte' END;
  PERFORM set_config('app.user_id',who::text,true);
  INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,source_type,created_by,updated_by,validation_status)
  VALUES(p_company,q.journal_id,q.period_id,CASE q.kind WHEN 'close' THEN 'RCL-' ELSE 'RAF-' END||q.fiscal_year_id::text,dt,label,'calculated',q.author_id,who,'submitted') RETURNING id INTO eid;
  FOR item IN SELECT value FROM jsonb_array_elements(actual->'lines') LOOP
   n:=n+1;
   INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,source_type,created_by,updated_by,validation_status)
   VALUES(p_company,eid,n,(item->>'account_id')::bigint,label,(item->>'debit')::numeric,(item->>'credit')::numeric,'calculated',q.author_id,who,'validated');
  END LOOP;
  UPDATE accounting.journal_entry SET validation_status='validated',posting_state='posted' WHERE (company_id,id)=(p_company,eid);
  IF (SELECT count(*) FROM accounting.journal_line WHERE (company_id,entry_id)=(p_company,eid))<>n OR EXISTS(SELECT 1 FROM jsonb_array_elements(actual->'lines') WITH ORDINALITY AS x(item,ord) LEFT JOIN accounting.journal_line l ON (l.company_id,l.entry_id,l.line_number)=(p_company,eid,x.ord::int) WHERE l.id IS NULL OR l.account_id IS DISTINCT FROM (x.item->>'account_id')::bigint OR l.debit IS DISTINCT FROM (x.item->>'debit')::numeric OR l.credit IS DISTINCT FROM (x.item->>'credit')::numeric OR l.validation_status<>'validated') THEN RAISE EXCEPTION 'Result entry readback failed'; END IF;
  book:=cloud4.ledger_report_opening(p_company,q.fiscal_year_id,(SELECT start_date FROM core.fiscal_year WHERE (company_id,id)=(p_company,q.fiscal_year_id)),dt);
  IF q.kind='close' AND (EXISTS(SELECT 1 FROM jsonb_array_elements(book->'balance') b WHERE b->>'account_code' ~ '^[678]' AND (b->>'closing_debit')::numeric<>(b->>'closing_credit')::numeric)
   OR (q.result_account_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(book->'balance') b WHERE (b->>'account_id')::bigint=q.result_account_id AND (b->>'closing_credit')::numeric-(b->>'closing_debit')::numeric=(actual->>'result_amount')::numeric))) THEN RAISE EXCEPTION 'Result closing balance check failed'; END IF;
  IF q.kind='allocate' AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(book->'balance') b WHERE (b->>'account_id')::bigint=q.result_account_id AND (b->>'closing_debit')::numeric=(b->>'closing_credit')::numeric) THEN RAISE EXCEPTION 'Allocation balance check failed'; END IF;
 END IF;
 INSERT INTO cloud4.result_decision(company_id,request_id,kind,fiscal_year_id,reviewer_id,decision,reason,entry_id) VALUES(p_company,p_request,q.kind,q.fiscal_year_id,who,p_decision,p_reason,eid);
 RETURN cloud4.inspect_result(p_company,p_request);
END $$;

-- Dedicated journals cannot be used through the generic submission API.
-- After a result closing decision, freeze further entry mutations in N.
CREATE FUNCTION cloud4.result_entry_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE jt text; yid bigint;
BEGIN
 SELECT fiscal_year_id INTO yid FROM core.period WHERE (company_id,id)=(NEW.company_id,NEW.period_id);
 IF EXISTS(SELECT 1 FROM cloud4.result_decision d JOIN core.fiscal_year y ON (y.company_id,y.id)=(d.company_id,d.fiscal_year_id) WHERE d.company_id=NEW.company_id AND d.kind='close' AND d.decision='approve' AND (d.fiscal_year_id=yid OR NEW.accounting_date BETWEEN y.start_date AND y.end_date)) THEN RAISE EXCEPTION 'Result settled; fiscal entries frozen'; END IF;
 SELECT journal_type INTO jt FROM accounting.journal WHERE (company_id,id)=(NEW.company_id,NEW.journal_id);
 IF jt IN ('result_closing','result_allocation') AND (NEW.source_type<>'calculated' OR NOT EXISTS(SELECT 1 FROM cloud4.result_request r LEFT JOIN cloud4.result_decision d USING(company_id,request_id) WHERE (r.company_id,r.journal_id,r.period_id,r.author_id)=(NEW.company_id,NEW.journal_id,NEW.period_id,NEW.created_by) AND d.request_id IS NULL AND r.kind=(CASE jt WHEN 'result_closing' THEN 'close' ELSE 'allocate' END) AND NEW.accounting_date=(r.payload->>'accounting_date')::date AND NEW.entry_number=(CASE r.kind WHEN 'close' THEN 'RCL-' ELSE 'RAF-' END)||r.fiscal_year_id::text)) THEN RAISE EXCEPTION 'Result journal reserved for approved workflow'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER v5_result_entry_guard BEFORE INSERT OR UPDATE ON accounting.journal_entry FOR EACH ROW EXECUTE FUNCTION cloud4.result_entry_guard();
-- Final month cannot close with unclosed result accounts or a pending result request.
CREATE FUNCTION cloud4.result_month_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF NEW.closed AND NOT OLD.closed AND EXISTS(SELECT 1 FROM core.fiscal_year y WHERE (y.company_id,y.id)=(NEW.company_id,NEW.fiscal_year_id) AND y.end_date=NEW.end_date) THEN
  IF EXISTS(SELECT 1 FROM cloud4.result_request r LEFT JOIN cloud4.result_decision d USING(company_id,request_id) WHERE (r.company_id,r.fiscal_year_id)=(NEW.company_id,NEW.fiscal_year_id) AND d.request_id IS NULL)
  OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id) JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id) JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id) WHERE (p.company_id,p.fiscal_year_id)=(NEW.company_id,NEW.fiscal_year_id) AND a.account_class IN ('6','7','8') AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL AND l.deleted_at IS NULL GROUP BY a.id HAVING sum(l.debit-l.credit)<>0) THEN RAISE EXCEPTION 'Settle result accounts before final month closing'; END IF;
 END IF; RETURN NEW;
END $$;
CREATE TRIGGER v5_result_month_guard BEFORE UPDATE OF closed ON core.period FOR EACH ROW EXECUTE FUNCTION cloud4.result_month_guard();
REVOKE ALL ON FUNCTION cloud4.result_preview(bigint,jsonb),cloud4.inspect_result(bigint,text),cloud4.request_result(bigint,text,jsonb),cloud4.decide_result(bigint,text,text,text),cloud4.result_entry_guard(),cloud4.result_month_guard() FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_result_operator;
GRANT EXECUTE ON FUNCTION cloud4.result_preview(bigint,jsonb),cloud4.inspect_result(bigint,text),cloud4.request_result(bigint,text,jsonb),cloud4.decide_result(bigint,text,text,text) TO diavifin_v5_result_operator;
COMMIT;

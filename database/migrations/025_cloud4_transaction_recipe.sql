-- Cloud4: dedicated synthetic normalized ledger recipe, not a production migration.
-- Use the existing accounting.journal_entry / journal_line, never pilot projection rows.
BEGIN;
SET LOCAL search_path=pg_catalog;
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
    OR current_setting('server_version_num')::int<150000
    OR to_regclass('ledger_projection.seal') IS NULL
    OR to_regclass('planning.rc321e_budget_grain') IS NULL
    OR to_regclass('public.pilot_records') IS NOT NULL
    OR EXISTS(SELECT 1 FROM core.organization) THEN
  RAISE EXCEPTION 'Cloud4 requires a fresh dedicated normalized synthetic recipe';
 END IF;
END $$;
CREATE SCHEMA cloud4;
REVOKE ALL ON SCHEMA cloud4 FROM PUBLIC;
CREATE ROLE diavifin_cloud4_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_cloud4_operator;

-- A trusted fixture administrator maps individual login roles to existing users.
-- No client-supplied user ID or mutable app.user_id is trusted for authorization.
CREATE TABLE cloud4.login_scope (
 login_name name PRIMARY KEY,
 user_id bigint NOT NULL UNIQUE REFERENCES core.app_user(id)
);
CREATE TABLE cloud4.submission (
 company_id bigint NOT NULL REFERENCES core.company(id),
 request_id text NOT NULL CHECK(request_id ~ '^[A-Za-z0-9_-]{1,80}$'),
 entry_id bigint NOT NULL UNIQUE,
 author_id bigint NOT NULL REFERENCES core.app_user(id),
 payload jsonb NOT NULL,
 state text NOT NULL DEFAULT 'submitted' CHECK(state IN ('submitted','approved','rejected')),
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 reviewer_id bigint REFERENCES core.app_user(id),
 decided_at timestamptz,
 reason text,
 PRIMARY KEY(company_id,request_id),
 FOREIGN KEY(company_id,entry_id) REFERENCES accounting.journal_entry(company_id,id),
 CHECK((state='submitted' AND reviewer_id IS NULL AND decided_at IS NULL AND reason IS NULL)
    OR (state IN ('approved','rejected') AND reviewer_id IS NOT NULL AND reviewer_id<>author_id AND decided_at IS NOT NULL AND reason IS NOT NULL))
);
CREATE TABLE cloud4.period_closure (
 company_id bigint NOT NULL,
 period_id bigint NOT NULL,
 actor_id bigint NOT NULL REFERENCES core.app_user(id),
 reason text NOT NULL,
 closed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,period_id),
 FOREIGN KEY(company_id,period_id) REFERENCES core.period(company_id,id)
);
REVOKE ALL ON ALL TABLES IN SCHEMA cloud4 FROM PUBLIC,diavifin_cloud4_operator;

CREATE FUNCTION cloud4.actor(p_company bigint,p_roles text[]) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint;
BEGIN
 SELECT u.id INTO who FROM cloud4.login_scope s
 JOIN core.app_user u ON u.id=s.user_id AND u.active
 JOIN core.company c ON c.id=p_company AND c.active AND c.currency_code='MAD'
 JOIN core.company_access a ON (a.organization_id,a.company_id,a.user_id)=(c.organization_id,c.id,u.id)
 JOIN core.organization_member m ON (m.organization_id,m.user_id,m.role_code)=(a.organization_id,a.user_id,a.role_code)
 WHERE s.login_name=session_user AND m.active AND a.role_code=ANY(p_roles)
 ORDER BY a.role_code LIMIT 1 FOR SHARE OF s,u,c,a,m;
 IF who IS NULL THEN RAISE EXCEPTION 'Cloud4 scope denied' USING ERRCODE='42501'; END IF;
 RETURN who;
END $$;

-- Serialize all supported writes per company; the foundation also locks period/year
-- rows on entry mutation. Administrative edits outside these functions are excluded.
CREATE FUNCTION cloud4.lock_company(p_company bigint) RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 PERFORM core.rc261_lock(p_company);
END $$;
CREATE FUNCTION cloud4.require_open(p_company bigint,p_period bigint,p_date date) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM core.period p JOIN core.fiscal_year y ON (y.company_id,y.id)=(p.company_id,p.fiscal_year_id)
   WHERE (p.company_id,p.id)=(p_company,p_period) AND NOT p.closed AND NOT y.closed
   AND p_date BETWEEN p.start_date AND p.end_date)
 OR EXISTS(SELECT 1 FROM core.period p WHERE p.company_id=p_company AND p.closed AND p_date BETWEEN p.start_date AND p.end_date)
 OR EXISTS(SELECT 1 FROM core.fiscal_year y WHERE y.company_id=p_company AND y.closed AND p_date BETWEEN y.start_date AND y.end_date) THEN
  RAISE EXCEPTION 'Cloud4 date outside open accounting intervals' USING ERRCODE='23514';
 END IF;
END $$;

-- Shared server-side validation: the client parser is never an authority.
CREATE FUNCTION cloud4.validate_lines(p_company bigint,p_lines jsonb) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE item jsonb; account bigint; d numeric; c numeric; total_d numeric:=0; total_c numeric:=0; accounts bigint[]:='{}';
BEGIN
 IF jsonb_typeof(p_lines) IS DISTINCT FROM 'array' THEN RAISE EXCEPTION 'Cloud4 invalid lines' USING ERRCODE='22023'; END IF;
 IF jsonb_array_length(p_lines) NOT BETWEEN 2 AND 500 THEN RAISE EXCEPTION 'Cloud4 invalid line count' USING ERRCODE='22023'; END IF;
 FOR item IN SELECT value FROM jsonb_array_elements(p_lines) LOOP
  IF jsonb_typeof(item) IS DISTINCT FROM 'object' THEN RAISE EXCEPTION 'Cloud4 invalid line' USING ERRCODE='22023'; END IF;
  IF NOT (item ?& ARRAY['account_id','label','debit','credit']) OR (SELECT count(*) FROM jsonb_object_keys(item))<>4
     OR jsonb_typeof(item->'account_id') IS DISTINCT FROM 'number' OR jsonb_typeof(item->'label') IS DISTINCT FROM 'string'
     OR jsonb_typeof(item->'debit') IS DISTINCT FROM 'number' OR jsonb_typeof(item->'credit') IS DISTINCT FROM 'number'
     OR (item->>'account_id') !~ '^[1-9][0-9]{0,17}$' OR length(btrim(item->>'label')) NOT BETWEEN 1 AND 240 OR length(item->>'label')>240 THEN
   RAISE EXCEPTION 'Cloud4 invalid line fields' USING ERRCODE='22023';
  END IF;
  account:=(item->>'account_id')::bigint; d:=(item->>'debit')::numeric; c:=(item->>'credit')::numeric;
  IF d<0 OR c<0 OR d>=10000000000000000 OR c>=10000000000000000 OR d<>round(d,2) OR c<>round(c,2)
     OR NOT ((d>0 AND c=0) OR (c>0 AND d=0)) THEN RAISE EXCEPTION 'Cloud4 invalid MAD amount' USING ERRCODE='23514'; END IF;
  IF NOT EXISTS(SELECT 1 FROM accounting.account a WHERE (a.company_id,a.id)=(p_company,account) AND a.active AND a.deleted_at IS NULL AND a.validation_status='validated') THEN
   RAISE EXCEPTION 'Cloud4 account not validated in company' USING ERRCODE='23514';
  END IF;
  accounts:=array_append(accounts,account); total_d:=total_d+d; total_c:=total_c+c;
 END LOOP;
 PERFORM 1 FROM accounting.account a WHERE a.company_id=p_company AND a.id=ANY(accounts) ORDER BY a.id FOR SHARE;
 IF EXISTS (SELECT 1 FROM unnest(accounts) x(id) LEFT JOIN accounting.account a ON (a.company_id,a.id)=(p_company,x.id) WHERE a.id IS NULL OR NOT a.active OR a.deleted_at IS NOT NULL OR a.validation_status<>'validated') THEN RAISE EXCEPTION 'Cloud4 accounting references no longer validated' USING ERRCODE='23514'; END IF;
 IF total_d<>total_c OR (SELECT count(DISTINCT a) FROM unnest(accounts) a)<2 THEN RAISE EXCEPTION 'Cloud4 unbalanced entry or missing counterpart' USING ERRCODE='23514'; END IF;
END $$;

CREATE FUNCTION cloud4.submit(p_company bigint,p_request text,p_journal bigint,p_period bigint,p_date date,p_number text,p_label text,p_lines jsonb)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; prior cloud4.submission%ROWTYPE; body jsonb; item jsonb; eid bigint; n integer:=0;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 IF p_request IS NULL OR p_request !~ '^[A-Za-z0-9_-]{1,80}$' OR p_journal IS NULL OR p_period IS NULL OR p_date IS NULL OR NOT isfinite(p_date)
   OR p_number IS NULL OR length(btrim(p_number)) NOT BETWEEN 1 AND 80 OR p_label IS NULL OR length(btrim(p_label)) NOT BETWEEN 1 AND 240
   OR length(p_number)>80 OR length(p_label)>240 OR jsonb_typeof(p_lines) IS DISTINCT FROM 'array' THEN
  RAISE EXCEPTION 'Cloud4 invalid entry' USING ERRCODE='22023';
 END IF;
 IF jsonb_array_length(p_lines) NOT BETWEEN 2 AND 500 THEN RAISE EXCEPTION 'Cloud4 invalid line count' USING ERRCODE='22023'; END IF;
 body:=jsonb_build_object('journal_id',p_journal,'period_id',p_period,'accounting_date',p_date,'entry_number',p_number,'label',p_label,'lines',p_lines);
 SELECT * INTO prior FROM cloud4.submission WHERE (company_id,request_id)=(p_company,p_request);
 IF FOUND THEN
  IF prior.author_id<>who OR prior.payload IS DISTINCT FROM body THEN RAISE EXCEPTION 'Cloud4 request conflict' USING ERRCODE='23505'; END IF;
  RETURN prior.entry_id;
 END IF;
 PERFORM cloud4.require_open(p_company,p_period,p_date);
 PERFORM 1 FROM accounting.journal WHERE (company_id,id)=(p_company,p_journal) AND deleted_at IS NULL AND validation_status='validated' FOR SHARE;
 IF NOT FOUND THEN
  RAISE EXCEPTION 'Cloud4 journal not validated in company' USING ERRCODE='23514';
 END IF;
 PERFORM cloud4.validate_lines(p_company,p_lines);
 PERFORM set_config('app.user_id',who::text,true);
 INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,created_by,updated_by,validation_status)
 VALUES(p_company,p_journal,p_period,p_number,p_date,p_label,who,who,'submitted') RETURNING id INTO eid;
 FOR item IN SELECT value FROM jsonb_array_elements(p_lines) LOOP
  n:=n+1;
  INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,created_by,updated_by,validation_status)
  VALUES(p_company,eid,n,(item->>'account_id')::bigint,item->>'label',(item->>'debit')::numeric,(item->>'credit')::numeric,who,who,'submitted');
 END LOOP;
 INSERT INTO cloud4.submission(company_id,request_id,entry_id,author_id,payload) VALUES(p_company,p_request,eid,who,body);
 RETURN eid;
END $$;

CREATE FUNCTION cloud4.inspect(p_company bigint,p_request text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE result jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT jsonb_build_object('request_id',s.request_id,'entry_id',s.entry_id,'author_id',s.author_id,'payload',s.payload,
 'state',s.state,'reviewer_id',s.reviewer_id,'reason',s.reason,'version',e.row_version,'recipe_only',true)
 INTO result FROM cloud4.submission s JOIN accounting.journal_entry e ON (e.company_id,e.id)=(s.company_id,s.entry_id)
 WHERE (s.company_id,s.request_id)=(p_company,p_request);
 IF result IS NULL THEN RAISE EXCEPTION 'Cloud4 submission unavailable' USING ERRCODE='22023'; END IF;
 RETURN result;
END $$;

-- RC22: author correction of a still-unreviewed manual submission. No new
-- line identities, no posting, no automatic approval, and no edit after review.
CREATE FUNCTION cloud4.amend(p_company bigint,p_request text,p_expected_version integer,p_label text,p_lines jsonb)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; s cloud4.submission%ROWTYPE; e accounting.journal_entry%ROWTYPE; actual jsonb; item jsonb; n integer:=0; affected integer;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 IF p_request IS NULL OR p_request !~ '^[A-Za-z0-9_-]{1,80}$' OR p_expected_version IS NULL OR p_expected_version<1
 OR p_label IS NULL OR length(btrim(p_label)) NOT BETWEEN 1 AND 240 OR length(p_label)>240 THEN
  RAISE EXCEPTION 'Cloud4 invalid amendment' USING ERRCODE='22023';
 END IF;
 SELECT * INTO s FROM cloud4.submission WHERE (company_id,request_id)=(p_company,p_request) FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Cloud4 submission unavailable' USING ERRCODE='22023'; END IF;
 IF s.author_id<>who THEN RAISE EXCEPTION 'Cloud4 only author may amend' USING ERRCODE='42501'; END IF;
 SELECT * INTO STRICT e FROM accounting.journal_entry WHERE (company_id,id)=(p_company,s.entry_id) FOR UPDATE;
 IF s.state<>'submitted' OR e.row_version<>p_expected_version OR e.posting_state<>'draft' OR e.validation_status<>'submitted' OR e.deleted_at IS NOT NULL
 OR e.source_type<>'manual' OR e.created_by IS DISTINCT FROM who OR e.source_document_id IS NOT NULL OR e.piece_date IS NOT NULL OR e.piece_reference IS NOT NULL THEN
  RAISE EXCEPTION 'Cloud4 stale or unsupported amendment' USING ERRCODE='55000';
 END IF;
 -- Lock the exact lines, including deleted ones. FK key-share locks conflict
 -- with this lock; cross-module dependencies are refused rather than rewritten.
 PERFORM 1 FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,e.id) ORDER BY l.line_number FOR UPDATE;
 -- Check the material actually submitted, not merely a version sent by the caller.
 SELECT jsonb_build_object('journal_id',e.journal_id,'period_id',e.period_id,'accounting_date',e.accounting_date,'entry_number',e.entry_number,'label',e.label,
 'lines',jsonb_agg(jsonb_build_object('account_id',l.account_id,'label',l.label,'debit',l.debit,'credit',l.credit) ORDER BY l.line_number))
 INTO actual FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,e.id) AND l.validation_status='submitted' AND l.deleted_at IS NULL;
 IF actual IS DISTINCT FROM s.payload OR EXISTS(SELECT 1 FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,e.id) AND (l.validation_status<>'submitted' OR l.deleted_at IS NOT NULL)) THEN
  RAISE EXCEPTION 'Cloud4 submitted contents changed' USING ERRCODE='55000';
 END IF;
 IF EXISTS(SELECT 1 FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,e.id) AND
 (l.source_type<>'manual' OR l.created_by IS DISTINCT FROM who OR l.auxiliary_code IS NOT NULL OR l.foreign_currency_code IS NOT NULL OR l.foreign_amount IS NOT NULL OR l.fx_rate IS NOT NULL OR l.value_date IS NOT NULL OR l.due_date IS NOT NULL OR l.project_id IS NOT NULL OR l.cost_center_id IS NOT NULL OR l.establishment_id IS NOT NULL OR l.payment_reference IS NOT NULL OR l.cheque_number IS NOT NULL OR l.matching_code IS NOT NULL OR l.source_document_id IS NOT NULL))
 OR EXISTS(SELECT 1 FROM accounting.business_proposal p WHERE (p.company_id,p.entry_id)=(p_company,e.id))
 OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN treasury.reconciliation r ON (r.company_id,r.journal_line_id)=(l.company_id,l.id) WHERE (l.company_id,l.entry_id)=(p_company,e.id))
 OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN operations.cost_detail d ON (d.company_id,d.journal_line_id)=(l.company_id,l.id) WHERE (l.company_id,l.entry_id)=(p_company,e.id)) THEN
  RAISE EXCEPTION 'Cloud4 linked or extended entry cannot be amended' USING ERRCODE='55000';
 END IF;
 PERFORM cloud4.require_open(p_company,e.period_id,e.accounting_date);
 PERFORM 1 FROM accounting.journal j WHERE (j.company_id,j.id)=(p_company,e.journal_id) AND j.validation_status='validated' AND j.deleted_at IS NULL FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Cloud4 journal not validated in company' USING ERRCODE='23514'; END IF;
 PERFORM cloud4.validate_lines(p_company,p_lines);
 IF jsonb_array_length(p_lines)<>jsonb_array_length(s.payload->'lines') OR EXISTS(
  SELECT 1 FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,e.id) AND l.line_number>jsonb_array_length(p_lines)) THEN
  RAISE EXCEPTION 'Cloud4 amendment must preserve line identities' USING ERRCODE='22023';
 END IF;
 PERFORM set_config('app.user_id',who::text,true);
 FOR item IN SELECT value FROM jsonb_array_elements(p_lines) LOOP
  n:=n+1;
  UPDATE accounting.journal_line SET account_id=(item->>'account_id')::bigint,label=item->>'label',debit=(item->>'debit')::numeric,credit=(item->>'credit')::numeric
   WHERE (company_id,entry_id,line_number)=(p_company,e.id,n);
  GET DIAGNOSTICS affected=ROW_COUNT;
  IF affected<>1 THEN RAISE EXCEPTION 'Cloud4 line identity mismatch' USING ERRCODE='55000'; END IF;
 END LOOP;
 UPDATE accounting.journal_entry SET label=p_label WHERE (company_id,id)=(p_company,e.id);
 UPDATE cloud4.submission SET payload=jsonb_build_object('journal_id',e.journal_id,'period_id',e.period_id,'accounting_date',e.accounting_date,'entry_number',e.entry_number,'label',p_label,'lines',p_lines)
 WHERE (company_id,request_id)=(p_company,p_request);
 RETURN e.id;
END $$;

CREATE FUNCTION cloud4.decide(p_company bigint,p_request text,p_expected_version integer,p_decision text,p_reason text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; s cloud4.submission%ROWTYPE; e accounting.journal_entry%ROWTYPE; actual jsonb;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['reviewer','director']);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,ARRAY['reviewer','director']);
 IF p_decision IS NULL OR p_decision NOT IN ('approve','reject') OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 500 OR length(p_reason)>500 OR p_expected_version IS NULL THEN
  RAISE EXCEPTION 'Cloud4 invalid decision' USING ERRCODE='22023';
 END IF;
 SELECT * INTO s FROM cloud4.submission WHERE (company_id,request_id)=(p_company,p_request) FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Cloud4 submission unavailable' USING ERRCODE='22023'; END IF;
 IF s.author_id=who THEN RAISE EXCEPTION 'Cloud4 author cannot review own entry' USING ERRCODE='42501'; END IF;
 SELECT * INTO STRICT e FROM accounting.journal_entry WHERE (company_id,id)=(p_company,s.entry_id) FOR UPDATE;
 IF s.state<>'submitted' OR e.row_version<>p_expected_version OR e.posting_state<>'draft' OR e.validation_status<>'submitted' OR e.deleted_at IS NOT NULL THEN
  RAISE EXCEPTION 'Cloud4 stale or already reviewed entry' USING ERRCODE='55000';
 END IF;
 -- Check the material actually submitted, not merely a version sent by the caller.
 SELECT jsonb_build_object('journal_id',e.journal_id,'period_id',e.period_id,'accounting_date',e.accounting_date,'entry_number',e.entry_number,'label',e.label,
 'lines',jsonb_agg(jsonb_build_object('account_id',l.account_id,'label',l.label,'debit',l.debit,'credit',l.credit) ORDER BY l.line_number))
 INTO actual FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,e.id) AND l.validation_status='submitted' AND l.deleted_at IS NULL;
 IF actual IS DISTINCT FROM s.payload OR EXISTS(SELECT 1 FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,e.id) AND (l.validation_status<>'submitted' OR l.deleted_at IS NOT NULL)) THEN
  RAISE EXCEPTION 'Cloud4 submitted contents changed' USING ERRCODE='55000';
 END IF;
 PERFORM set_config('app.user_id',who::text,true);
 IF p_decision='approve' THEN
  PERFORM cloud4.require_open(p_company,e.period_id,e.accounting_date);
  IF NOT EXISTS(SELECT 1 FROM accounting.journal j WHERE (j.company_id,j.id)=(p_company,e.journal_id) AND j.validation_status='validated' AND j.deleted_at IS NULL)
     OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id)
     WHERE (l.company_id,l.entry_id)=(p_company,e.id) AND (NOT a.active OR a.deleted_at IS NOT NULL OR a.validation_status<>'validated')) THEN
   RAISE EXCEPTION 'Cloud4 accounting references no longer validated' USING ERRCODE='23514';
  END IF;
  UPDATE accounting.journal_line SET validation_status='validated' WHERE (company_id,entry_id)=(p_company,e.id);
  UPDATE accounting.journal_entry SET validation_status='validated',posting_state='posted' WHERE (company_id,id)=(p_company,e.id);
 ELSE
  UPDATE accounting.journal_line SET validation_status='rejected' WHERE (company_id,entry_id)=(p_company,e.id);
  UPDATE accounting.journal_entry SET validation_status='rejected' WHERE (company_id,id)=(p_company,e.id);
 END IF;
 UPDATE cloud4.submission SET state=CASE p_decision WHEN 'approve' THEN 'approved' ELSE 'rejected' END,
 reviewer_id=who,decided_at=clock_timestamp(),reason=p_reason WHERE (company_id,request_id)=(p_company,p_request);
 RETURN e.id;
END $$;

CREATE FUNCTION cloud4.close_period(p_company bigint,p_period bigint,p_reason text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; p core.period%ROWTYPE;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['director']);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,ARRAY['director']);
 IF p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 500 OR length(p_reason)>500 THEN RAISE EXCEPTION 'Cloud4 closure reason required' USING ERRCODE='22023'; END IF;
 SELECT * INTO p FROM core.period WHERE (company_id,id)=(p_company,p_period) FOR UPDATE;
 IF NOT FOUND OR p.closed THEN RAISE EXCEPTION 'Cloud4 period unavailable or already closed' USING ERRCODE='55000'; END IF;
 IF EXISTS(SELECT 1 FROM accounting.journal_entry e WHERE e.company_id=p_company AND e.accounting_date BETWEEN p.start_date AND p.end_date
   AND e.deleted_at IS NULL AND e.posting_state='draft' AND e.validation_status IN ('draft','submitted')) THEN
  RAISE EXCEPTION 'Cloud4 unresolved entries in closing interval' USING ERRCODE='55000';
 END IF;
 PERFORM set_config('app.user_id',who::text,true);
 UPDATE core.period SET closed=true WHERE (company_id,id)=(p_company,p_period);
 INSERT INTO cloud4.period_closure(company_id,period_id,actor_id,reason) VALUES(p_company,p_period,who,p_reason);
END $$;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA cloud4 FROM PUBLIC,diavifin_cloud4_operator;
GRANT EXECUTE ON FUNCTION cloud4.submit(bigint,text,bigint,bigint,date,text,text,jsonb),
 cloud4.inspect(bigint,text),cloud4.amend(bigint,text,integer,text,jsonb),cloud4.decide(bigint,text,integer,text,text),cloud4.close_period(bigint,bigint,text) TO diavifin_cloud4_operator;
COMMIT;

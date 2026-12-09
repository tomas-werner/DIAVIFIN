-- V5 Alpha: closing workflow on isolated synthetic Cloud4 only.
-- Run AFTER the historical Cloud4 recipes (legacy close_period is retired here).
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regclass('cloud4.period_closure') IS NULL
 OR to_regprocedure('cloud4.aging_report(bigint,bigint,date)') IS NULL
 OR to_regprocedure('cloud4.bank_reconciliation_report(bigint,bigint,bigint,date)') IS NULL THEN
  RAISE EXCEPTION 'Isolated Cloud4 closing recipe required'; END IF;
END $$;
CREATE ROLE diavifin_v5_close_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_close_operator;
CREATE TABLE cloud4.closing_request (
 company_id bigint NOT NULL REFERENCES core.company(id),
 request_id text NOT NULL CHECK(request_id ~ '^v5close_[A-Za-z0-9_-]{1,72}$'),
 fiscal_year_id bigint NOT NULL,
 period_id bigint,
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 500 AND length(reason)<=500),
 evidence_ref text NOT NULL CHECK(length(btrim(evidence_ref)) BETWEEN 1 AND 240 AND length(evidence_ref)<=240),
 author_id bigint NOT NULL REFERENCES core.app_user(id),
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 snapshot jsonb NOT NULL CHECK(jsonb_typeof(snapshot)='object' AND octet_length(snapshot::text)<=16000000),
 PRIMARY KEY(company_id,request_id),
 FOREIGN KEY(company_id,fiscal_year_id) REFERENCES core.fiscal_year(company_id,id),
 FOREIGN KEY(company_id,period_id) REFERENCES core.period(company_id,id)
);
CREATE TABLE cloud4.closing_decision (
 company_id bigint NOT NULL,
 request_id text NOT NULL,
 reviewer_id bigint NOT NULL REFERENCES core.app_user(id),
 decision text NOT NULL CHECK(decision IN ('approve','reject')),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 500 AND length(reason)<=500),
 decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,request_id),
 FOREIGN KEY(company_id,request_id) REFERENCES cloud4.closing_request(company_id,request_id)
);
CREATE INDEX v5_closing_target ON cloud4.closing_request(company_id,fiscal_year_id,period_id);
REVOKE ALL ON TABLE cloud4.closing_request,cloud4.closing_decision FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_close_operator;
CREATE FUNCTION cloud4.closing_immutable() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN
 RAISE EXCEPTION 'Closing evidence is immutable' USING ERRCODE='55000'; END $$;
CREATE TRIGGER v5_closing_request_immutable BEFORE UPDATE OR DELETE ON cloud4.closing_request FOR EACH ROW EXECUTE FUNCTION cloud4.closing_immutable();
CREATE TRIGGER v5_closing_decision_immutable BEFORE UPDATE OR DELETE ON cloud4.closing_decision FOR EACH ROW EXECUTE FUNCTION cloud4.closing_immutable();

-- Preserve existing flags; prohibit reopening, and require an approved request
-- before the flag changes. The foundation performs harmless no-op flag writes.
CREATE FUNCTION cloud4.closing_calendar_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN
  IF OLD.closed THEN RAISE EXCEPTION 'Closed calendar cannot be deleted' USING ERRCODE='55000'; END IF;
  IF TG_TABLE_NAME='period' THEN
   IF EXISTS(SELECT 1 FROM core.fiscal_year y WHERE (y.company_id,y.id)=(OLD.company_id,OLD.fiscal_year_id) AND y.closed) THEN
    RAISE EXCEPTION 'Closed fiscal calendar' USING ERRCODE='55000'; END IF;
  END IF;
  RETURN OLD;
 END IF;
 IF TG_OP='INSERT' THEN
  IF NEW.closed THEN RAISE EXCEPTION 'Use approved closing workflow' USING ERRCODE='55000'; END IF;
  IF TG_TABLE_NAME='period' THEN
   IF EXISTS(SELECT 1 FROM core.fiscal_year y WHERE (y.company_id,y.id)=(NEW.company_id,NEW.fiscal_year_id) AND y.closed) THEN
    RAISE EXCEPTION 'Closed fiscal calendar' USING ERRCODE='55000'; END IF;
  END IF;
  RETURN NEW;
 END IF;
 IF NEW IS NOT DISTINCT FROM OLD THEN RETURN NEW; END IF;
 IF OLD.closed THEN RAISE EXCEPTION 'Closed calendar cannot be changed or reopened' USING ERRCODE='55000'; END IF;
 IF TG_TABLE_NAME='period' THEN
  IF EXISTS(SELECT 1 FROM core.fiscal_year y WHERE y.closed AND ((y.company_id,y.id)=(OLD.company_id,OLD.fiscal_year_id) OR (y.company_id,y.id)=(NEW.company_id,NEW.fiscal_year_id))) THEN
   RAISE EXCEPTION 'Closed fiscal calendar' USING ERRCODE='55000'; END IF;
 END IF;
 IF TG_TABLE_NAME='fiscal_year' THEN
  IF (NEW.company_id,NEW.id,NEW.label,NEW.start_date,NEW.end_date) IS DISTINCT FROM (OLD.company_id,OLD.id,OLD.label,OLD.start_date,OLD.end_date)
   AND EXISTS(SELECT 1 FROM core.period cp WHERE (cp.company_id,cp.fiscal_year_id)=(OLD.company_id,OLD.id) AND cp.closed) THEN
   RAISE EXCEPTION 'Fiscal year boundaries frozen by closed months' USING ERRCODE='55000'; END IF;
 END IF;
 IF NEW.closed AND NOT OLD.closed THEN
  IF TG_TABLE_NAME='period' THEN
   IF NOT EXISTS(SELECT 1 FROM cloud4.closing_request r JOIN cloud4.closing_decision d USING(company_id,request_id)
    WHERE (r.company_id,r.fiscal_year_id,r.period_id)=(NEW.company_id,NEW.fiscal_year_id,NEW.id) AND d.decision='approve') THEN
    RAISE EXCEPTION 'Approved monthly closing required' USING ERRCODE='55000'; END IF;
  ELSE
   IF NOT EXISTS(SELECT 1 FROM cloud4.closing_request r JOIN cloud4.closing_decision d USING(company_id,request_id)
    WHERE (r.company_id,r.fiscal_year_id)=(NEW.company_id,NEW.id) AND r.period_id IS NULL AND d.decision='approve') THEN
    RAISE EXCEPTION 'Approved annual closing required' USING ERRCODE='55000'; END IF;
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER v5_closing_period_guard BEFORE INSERT OR UPDATE OR DELETE ON core.period FOR EACH ROW EXECUTE FUNCTION cloud4.closing_calendar_guard();
CREATE TRIGGER v5_closing_year_guard BEFORE INSERT OR UPDATE OR DELETE ON core.fiscal_year FOR EACH ROW EXECUTE FUNCTION cloud4.closing_calendar_guard();
-- Prevent the weaker old API from bypassing the new review process.
REVOKE EXECUTE ON FUNCTION cloud4.close_period(bigint,bigint,text) FROM PUBLIC,diavifin_cloud4_operator;

CREATE FUNCTION cloud4.closing_preview(p_company bigint,p_year bigint,p_period bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE fy core.fiscal_year%ROWTYPE; p core.period%ROWTYPE; target core.period%ROWTYPE; next_day date; cutoff date; first_day date; n integer:=0; banks jsonb:='[]'; bank record; book jsonb; age jsonb; result jsonb; monthly jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 PERFORM cloud4.lock_company(p_company);
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT * INTO fy FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_year) FOR UPDATE;
 IF NOT FOUND OR fy.closed OR fy.start_date<DATE '1900-01-01' OR fy.end_date>DATE '2199-12-31' THEN
  RAISE EXCEPTION 'Open fiscal year required' USING ERRCODE='55000'; END IF;
 IF EXISTS(SELECT 1 FROM core.fiscal_year y WHERE y.company_id=p_company AND y.id<>p_year AND y.start_date<=fy.end_date AND y.end_date>=fy.start_date) THEN
  RAISE EXCEPTION 'Overlapping fiscal years' USING ERRCODE='23514'; END IF;
 first_day:=fy.start_date; cutoff:=fy.end_date;
 IF p_period IS NOT NULL THEN
  SELECT * INTO target FROM core.period WHERE (company_id,fiscal_year_id,id)=(p_company,p_year,p_period) FOR UPDATE;
  IF NOT FOUND OR target.closed OR target.period_type<>'month' THEN RAISE EXCEPTION 'Open monthly period required' USING ERRCODE='55000'; END IF;
  first_day:=target.start_date; cutoff:=target.end_date;
 END IF;
 IF cutoff>=CURRENT_DATE THEN RAISE EXCEPTION 'Closing requires an elapsed period' USING ERRCODE='55000'; END IF;
 -- A single contiguous monthly calendar; no overlapping quarter/year/custom buckets.
 next_day:=fy.start_date;
 FOR p IN SELECT * FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,p_year) ORDER BY start_date,id FOR UPDATE LOOP
  n:=n+1;
  IF n>24 OR p.period_type<>'month' OR p.start_date<>next_day OR p.end_date<>least(fy.end_date,(date_trunc('month',p.start_date::timestamp)+interval '1 month - 1 day')::date) THEN
   RAISE EXCEPTION 'Complete contiguous monthly calendar required' USING ERRCODE='23514'; END IF;
  IF (p_period IS NULL OR p.start_date<first_day) AND (NOT p.closed OR NOT EXISTS(
   SELECT 1 FROM cloud4.closing_request r JOIN cloud4.closing_decision d USING(company_id,request_id)
   JOIN cloud4.period_closure c ON (c.company_id,c.period_id)=(r.company_id,r.period_id)
   WHERE (r.company_id,r.fiscal_year_id,r.period_id)=(p_company,p_year,p.id) AND d.decision='approve' AND c.actor_id=d.reviewer_id)) THEN
   RAISE EXCEPTION 'All prior months require approved V5 closing' USING ERRCODE='55000'; END IF;
  next_day:=p.end_date+1;
 END LOOP;
 IF n=0 OR next_day<>fy.end_date+1 THEN RAISE EXCEPTION 'Incomplete fiscal calendar' USING ERRCODE='23514'; END IF;
 -- Close only after all accounting and allocation requests through cutoff are decided.
 IF EXISTS(SELECT 1 FROM accounting.journal_entry e JOIN core.period pe ON (pe.company_id,pe.id)=(e.company_id,e.period_id)
  WHERE e.company_id=p_company AND (e.accounting_date BETWEEN fy.start_date AND cutoff OR (pe.fiscal_year_id=p_year AND pe.start_date<=cutoff))
  AND e.deleted_at IS NULL AND NOT ((e.posting_state='posted' AND e.validation_status='validated') OR (e.posting_state='draft' AND e.validation_status IN ('rejected','void'))))
 OR EXISTS(SELECT 1 FROM cloud4.submission s JOIN accounting.journal_entry e ON (e.company_id,e.id)=(s.company_id,s.entry_id)
  WHERE s.company_id=p_company AND s.state='submitted' AND e.accounting_date BETWEEN fy.start_date AND cutoff)
 OR EXISTS(SELECT 1 FROM cloud4.match_request r LEFT JOIN cloud4.match_decision d USING(company_id,request_id) WHERE (r.company_id,r.fiscal_year_id)=(p_company,p_year) AND r.effective_on<=cutoff AND d.request_id IS NULL)
 OR EXISTS(SELECT 1 FROM cloud4.bank_match_request r LEFT JOIN cloud4.bank_match_decision d USING(company_id,request_id) WHERE (r.company_id,r.fiscal_year_id)=(p_company,p_year) AND r.effective_on<=cutoff AND d.request_id IS NULL) THEN
  RAISE EXCEPTION 'Unresolved accounting or allocation requests' USING ERRCODE='55000'; END IF;
 IF EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
  WHERE e.company_id=p_company AND e.accounting_date BETWEEN fy.start_date AND cutoff AND e.posting_state='posted' AND (l.debit<>round(l.debit,2) OR l.credit<>round(l.credit,2))) THEN
  RAISE EXCEPTION 'Non-centime posting requires review' USING ERRCODE='23514'; END IF;
 book:=cloud4.ledger_report(p_company,p_year,fy.start_date,cutoff);
 age:=cloud4.aging_report(p_company,p_year,cutoff);
 -- Include every active bank. Missing or invalid statement coverage is a blocker.
 FOR bank IN SELECT id FROM treasury.bank_account WHERE company_id=p_company AND active AND deleted_at IS NULL ORDER BY id LOOP
  IF jsonb_array_length(banks)>=30 THEN RAISE EXCEPTION 'Alpha bank capacity exceeded' USING ERRCODE='54000'; END IF;
  banks:=banks||jsonb_build_array(cloud4.bank_reconciliation_report(p_company,bank.id,p_year,cutoff));
 END LOOP;
 SELECT coalesce(jsonb_agg(jsonb_build_object('period_id',r.period_id,'request_id',r.request_id,'reviewer_id',d.reviewer_id) ORDER BY mp.start_date,r.request_id COLLATE "C"),'[]'::jsonb) INTO monthly
 FROM cloud4.closing_request r JOIN cloud4.closing_decision d USING(company_id,request_id) JOIN core.period mp ON (mp.company_id,mp.id)=(r.company_id,r.period_id)
 WHERE (r.company_id,r.fiscal_year_id)=(p_company,p_year) AND d.decision='approve' AND mp.end_date<first_day;
 -- For annual, include all twelve (or short/long fiscal year) monthly approvals.
 IF p_period IS NULL THEN
  SELECT coalesce(jsonb_agg(jsonb_build_object('period_id',r.period_id,'request_id',r.request_id,'reviewer_id',d.reviewer_id) ORDER BY mp.start_date,r.request_id COLLATE "C"),'[]'::jsonb) INTO monthly
  FROM cloud4.closing_request r JOIN cloud4.closing_decision d USING(company_id,request_id) JOIN core.period mp ON (mp.company_id,mp.id)=(r.company_id,r.period_id)
  WHERE (r.company_id,r.fiscal_year_id)=(p_company,p_year) AND d.decision='approve';
 END IF;
 result:=jsonb_build_object('recipe_only',true,'company_id',p_company,'fiscal_year_id',p_year,'period_id',p_period,'kind',CASE WHEN p_period IS NULL THEN 'year' ELSE 'month' END,
  'start_date',first_day,'end_date',cutoff,'currency','MAD','ledger',book,'aging',age,'banks',banks,'prior_months',monthly,'manual_review_required',true);
 IF octet_length(result::text)>16000000 THEN RAISE EXCEPTION 'Alpha snapshot capacity exceeded' USING ERRCODE='54000'; END IF;
 RETURN result;
END $$;

CREATE FUNCTION cloud4.inspect_closing(p_company bigint,p_request text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE result jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 PERFORM cloud4.lock_company(p_company);
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT jsonb_build_object('recipe_only',true,'company_id',r.company_id,'request_id',r.request_id,'fiscal_year_id',r.fiscal_year_id,'period_id',r.period_id,'reason',r.reason,'evidence_ref',r.evidence_ref,'author_id',r.author_id,'submitted_at',r.submitted_at,'snapshot',r.snapshot,'state',coalesce(CASE d.decision WHEN 'approve' THEN 'approved' WHEN 'reject' THEN 'rejected' END,'submitted'),'reviewer_id',d.reviewer_id,'decision_reason',d.reason,'decided_at',d.decided_at)
 INTO result FROM cloud4.closing_request r LEFT JOIN cloud4.closing_decision d USING(company_id,request_id) WHERE (r.company_id,r.request_id)=(p_company,p_request);
 IF result IS NULL THEN RAISE EXCEPTION 'Unknown closing request' USING ERRCODE='22023'; END IF;
 RETURN result;
END $$;
CREATE FUNCTION cloud4.request_closing(p_company bigint,p_request text,p_year bigint,p_period bigint,p_reason text,p_evidence text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; r cloud4.closing_request%ROWTYPE; snap jsonb;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst','reviewer']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['analyst','reviewer']);
 IF p_request IS NULL OR p_request !~ '^v5close_[A-Za-z0-9_-]{1,72}$' OR p_reason IS NULL OR length(btrim(p_reason))<1 OR length(p_reason)>500 OR p_evidence IS NULL OR length(btrim(p_evidence))<1 OR length(p_evidence)>240 THEN RAISE EXCEPTION 'Invalid closing request' USING ERRCODE='22023'; END IF;
 SELECT * INTO r FROM cloud4.closing_request WHERE (company_id,request_id)=(p_company,p_request);
 IF FOUND THEN
  IF r.author_id<>who OR r.fiscal_year_id IS DISTINCT FROM p_year OR r.period_id IS DISTINCT FROM p_period OR r.reason<>p_reason OR r.evidence_ref<>p_evidence THEN RAISE EXCEPTION 'Request identity conflict' USING ERRCODE='55000'; END IF;
  RETURN cloud4.inspect_closing(p_company,p_request);
 END IF;
 IF EXISTS(SELECT 1 FROM cloud4.closing_request q LEFT JOIN cloud4.closing_decision d USING(company_id,request_id) WHERE (q.company_id,q.fiscal_year_id)=(p_company,p_year) AND q.period_id IS NOT DISTINCT FROM p_period AND d.request_id IS NULL) THEN RAISE EXCEPTION 'Pending closing exists' USING ERRCODE='55000'; END IF;
 snap:=cloud4.closing_preview(p_company,p_year,p_period);
 INSERT INTO cloud4.closing_request(company_id,request_id,fiscal_year_id,period_id,reason,evidence_ref,author_id,snapshot) VALUES(p_company,p_request,p_year,p_period,p_reason,p_evidence,who,snap);
 RETURN cloud4.inspect_closing(p_company,p_request);
END $$;
CREATE FUNCTION cloud4.decide_closing(p_company bigint,p_request text,p_decision text,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; r cloud4.closing_request%ROWTYPE; actual jsonb;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['director']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['director']);
 IF p_decision IS NULL OR p_decision NOT IN ('approve','reject') OR p_reason IS NULL OR length(btrim(p_reason))<1 OR length(p_reason)>500 THEN RAISE EXCEPTION 'Invalid decision' USING ERRCODE='22023'; END IF;
 SELECT * INTO r FROM cloud4.closing_request WHERE (company_id,request_id)=(p_company,p_request) FOR UPDATE;
 IF NOT FOUND OR EXISTS(SELECT 1 FROM cloud4.closing_decision WHERE (company_id,request_id)=(p_company,p_request)) THEN RAISE EXCEPTION 'Closing request unavailable or decided' USING ERRCODE='55000'; END IF;
 IF r.author_id=who THEN RAISE EXCEPTION 'Author cannot decide own closure' USING ERRCODE='42501'; END IF;
 IF p_decision='approve' THEN
  actual:=cloud4.closing_preview(p_company,r.fiscal_year_id,r.period_id);
  IF actual IS DISTINCT FROM r.snapshot THEN RAISE EXCEPTION 'Closing snapshot changed; reject and resubmit' USING ERRCODE='55000'; END IF;
 END IF;
 INSERT INTO cloud4.closing_decision(company_id,request_id,reviewer_id,decision,reason) VALUES(p_company,p_request,who,p_decision,p_reason);
 IF p_decision='approve' THEN
  PERFORM set_config('app.user_id',who::text,true);
  IF r.period_id IS NULL THEN
   UPDATE core.fiscal_year SET closed=true WHERE (company_id,id)=(p_company,r.fiscal_year_id) AND NOT closed;
  ELSE
   UPDATE core.period SET closed=true WHERE (company_id,id)=(p_company,r.period_id) AND NOT closed;
   INSERT INTO cloud4.period_closure(company_id,period_id,actor_id,reason) VALUES(p_company,r.period_id,who,p_reason);
  END IF;
  -- Any exception rolls back both the decision and the flag.
  IF r.period_id IS NULL AND NOT EXISTS(SELECT 1 FROM core.fiscal_year WHERE (company_id,id)=(p_company,r.fiscal_year_id) AND closed) THEN RAISE EXCEPTION 'Annual flag not closed'; END IF;
  IF r.period_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM core.period WHERE (company_id,id)=(p_company,r.period_id) AND closed) THEN RAISE EXCEPTION 'Monthly flag not closed'; END IF;
 END IF;
 RETURN cloud4.inspect_closing(p_company,p_request);
END $$;
REVOKE ALL ON FUNCTION cloud4.closing_immutable(),cloud4.closing_calendar_guard(),cloud4.closing_preview(bigint,bigint,bigint),cloud4.inspect_closing(bigint,text),cloud4.request_closing(bigint,text,bigint,bigint,text,text),cloud4.decide_closing(bigint,text,text,text) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_close_operator;
GRANT EXECUTE ON FUNCTION cloud4.closing_preview(bigint,bigint,bigint),cloud4.inspect_closing(bigint,text),cloud4.request_closing(bigint,text,bigint,bigint,text,text),cloud4.decide_closing(bigint,text,text,text) TO diavifin_v5_close_operator;
COMMIT;

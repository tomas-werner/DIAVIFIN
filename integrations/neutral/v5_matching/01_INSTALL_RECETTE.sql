-- V5 Alpha: normalized pairwise partial matching, append-only approval and unmatching.
-- Synthetic Cloud4 recipe only. No accounting lines or historical migrations modified.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.login_scope') IS NULL OR to_regclass('cloud4.reversal_link') IS NULL
 OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regprocedure('cloud4.ledger_report(bigint,bigint,date,date)') IS NULL
 OR EXISTS(SELECT 1 FROM core.organization) THEN
  RAISE EXCEPTION 'Fresh isolated Cloud4 recipe required';
 END IF;
END $$;
CREATE ROLE diavifin_v5_matching_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_matching_operator;
CREATE TABLE cloud4.match_request (
 company_id bigint NOT NULL REFERENCES core.company(id),
 request_id text NOT NULL CHECK(request_id ~ '^v5match_[A-Za-z0-9_-]{1,70}$'),
 kind text NOT NULL CHECK(kind IN ('match','unmatch')),
 fiscal_year_id bigint NOT NULL,
 account_id bigint NOT NULL,
 party_id bigint NOT NULL,
 debit_line_id bigint NOT NULL,
 credit_line_id bigint NOT NULL,
 amount numeric(18,2) NOT NULL CHECK(amount>0 AND amount<10000000000000000),
 effective_on date NOT NULL CHECK(effective_on BETWEEN DATE '1900-01-01' AND DATE '2199-12-31'),
 original_request_id text,
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 190 AND length(reason)<=190),
 author_id bigint NOT NULL REFERENCES core.app_user(id),
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,request_id),
 FOREIGN KEY(company_id,fiscal_year_id) REFERENCES core.fiscal_year(company_id,id),
 FOREIGN KEY(company_id,account_id) REFERENCES accounting.account(company_id,id),
 FOREIGN KEY(company_id,party_id) REFERENCES operations.party(company_id,id),
 FOREIGN KEY(company_id,debit_line_id) REFERENCES accounting.journal_line(company_id,id),
 FOREIGN KEY(company_id,credit_line_id) REFERENCES accounting.journal_line(company_id,id),
 FOREIGN KEY(company_id,original_request_id) REFERENCES cloud4.match_request(company_id,request_id),
 CHECK(debit_line_id<>credit_line_id),
 CHECK((kind='match' AND original_request_id IS NULL) OR (kind='unmatch' AND original_request_id IS NOT NULL AND original_request_id<>request_id))
);
CREATE TABLE cloud4.match_decision (
 company_id bigint NOT NULL,
 request_id text NOT NULL,
 decision text NOT NULL CHECK(decision IN ('approve','reject')),
 reviewer_id bigint NOT NULL REFERENCES core.app_user(id),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 190 AND length(reason)<=190),
 decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,request_id),
 FOREIGN KEY(company_id,request_id) REFERENCES cloud4.match_request(company_id,request_id)
);
CREATE INDEX v5_match_debit ON cloud4.match_request(company_id,debit_line_id,effective_on);
CREATE INDEX v5_match_credit ON cloud4.match_request(company_id,credit_line_id,effective_on);
CREATE INDEX v5_match_original ON cloud4.match_request(company_id,original_request_id);
CREATE INDEX v5_match_year ON cloud4.match_request(company_id,fiscal_year_id,effective_on);
REVOKE ALL ON TABLE cloud4.match_request,cloud4.match_decision FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_matching_operator;
CREATE FUNCTION cloud4.match_immutable() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'Matching history is append-only' USING ERRCODE='55000'; END $$;
CREATE TRIGGER v5_match_immutable BEFORE UPDATE OR DELETE ON cloud4.match_request FOR EACH ROW EXECUTE FUNCTION cloud4.match_immutable();
CREATE TRIGGER v5_decision_immutable BEFORE UPDATE OR DELETE ON cloud4.match_decision FOR EACH ROW EXECUTE FUNCTION cloud4.match_immutable();
-- Approved allocations that have not been undone by the accounting cutoff.
CREATE FUNCTION cloud4.match_active(p_company bigint,p_asof date)
RETURNS TABLE(request_id text,fiscal_year_id bigint,debit_line_id bigint,credit_line_id bigint,amount numeric)
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT m.request_id,m.fiscal_year_id,m.debit_line_id,m.credit_line_id,m.amount
 FROM cloud4.match_request m JOIN cloud4.match_decision d USING(company_id,request_id)
 WHERE m.company_id=p_company AND m.kind='match' AND d.decision='approve' AND m.effective_on<=p_asof
 AND NOT EXISTS(SELECT 1 FROM cloud4.match_request u JOIN cloud4.match_decision ud USING(company_id,request_id)
 WHERE (u.company_id,u.original_request_id)=(m.company_id,m.request_id) AND u.kind='unmatch' AND ud.decision='approve' AND u.effective_on<=p_asof)
$$;
-- Shared authoritative validation at request AND approval. Uses the same company
-- write lock as posting, calendar, reversal and reporting (caller holds it).
CREATE FUNCTION cloud4.match_validate(p_company bigint,p_debit bigint,p_credit bigint,p_amount numeric,p_on date,p_original text)
RETURNS jsonb LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE v record; month_id bigint; used_debit numeric; used_credit numeric; orig cloud4.match_request%ROWTYPE;
BEGIN
 IF p_debit IS NULL OR p_credit IS NULL OR p_debit=p_credit OR p_amount IS NULL OR NOT(p_amount>0 AND p_amount<10000000000000000) OR p_amount<>round(p_amount,2)
 OR p_on IS NULL OR p_on NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31' THEN
  RAISE EXCEPTION 'Invalid matching input' USING ERRCODE='22023'; END IF;
 SELECT d.account_id,p.id AS party_id,y.id AS year_id,d.debit::numeric AS debit,c.credit::numeric AS credit
 INTO v
 FROM accounting.journal_line d
 JOIN accounting.journal_line c ON c.company_id=d.company_id AND c.id=p_credit AND c.account_id=d.account_id AND c.auxiliary_code=d.auxiliary_code
 JOIN accounting.journal_entry de ON (de.company_id,de.id)=(d.company_id,d.entry_id)
 JOIN accounting.journal_entry ce ON (ce.company_id,ce.id)=(c.company_id,c.entry_id)
 JOIN accounting.account a ON (a.company_id,a.id)=(d.company_id,d.account_id)
 JOIN core.period dp ON (dp.company_id,dp.id)=(de.company_id,de.period_id)
 JOIN core.period cp ON (cp.company_id,cp.id)=(ce.company_id,ce.period_id) AND cp.fiscal_year_id=dp.fiscal_year_id
 JOIN core.fiscal_year y ON (y.company_id,y.id)=(dp.company_id,dp.fiscal_year_id)
 JOIN operations.party p ON (p.company_id,p.code,p.account_id)=(d.company_id,d.auxiliary_code,d.account_id)
 WHERE (d.company_id,d.id)=(p_company,p_debit)
 AND d.debit>0 AND d.credit=0 AND c.credit>0 AND c.debit=0
 AND d.debit=round(d.debit,2) AND c.credit=round(c.credit,2)
 AND d.auxiliary_code IS NOT NULL AND btrim(d.auxiliary_code)<>''
 AND nullif(btrim(d.matching_code),'') IS NULL AND nullif(btrim(c.matching_code),'') IS NULL
 AND d.foreign_currency_code IS NULL AND d.foreign_amount IS NULL AND d.fx_rate IS NULL
 AND c.foreign_currency_code IS NULL AND c.foreign_amount IS NULL AND c.fx_rate IS NULL
 AND d.deleted_at IS NULL AND c.deleted_at IS NULL AND d.validation_status='validated' AND c.validation_status='validated'
 AND de.deleted_at IS NULL AND ce.deleted_at IS NULL AND de.posting_state='posted' AND ce.posting_state='posted'
 AND de.validation_status='validated' AND ce.validation_status='validated'
 AND de.accounting_date BETWEEN dp.start_date AND dp.end_date AND ce.accounting_date BETWEEN cp.start_date AND cp.end_date
 AND de.accounting_date BETWEEN y.start_date AND p_on AND ce.accounting_date BETWEEN y.start_date AND p_on
 AND p_on BETWEEN y.start_date AND y.end_date
 AND a.active AND a.deleted_at IS NULL AND a.validation_status='validated'
 AND p.deleted_at IS NULL AND p.validation_status='validated' AND (p.currency_code IS NULL OR p.currency_code='MAD')
 AND ((a.auxiliary_type='customer' AND p.is_customer) OR (a.auxiliary_type='supplier' AND p.is_supplier))
 AND NOT EXISTS(SELECT 1 FROM cloud4.reversal_link r WHERE r.company_id=p_company AND (r.original_entry_id IN (de.id,ce.id) OR r.reversal_entry_id IN (de.id,ce.id)))
 FOR SHARE OF d,c,de,ce,a,p,dp,cp,y;
 IF NOT FOUND THEN RAISE EXCEPTION 'Matching requires opposite posted MAD lines of the same validated party, account and year' USING ERRCODE='23514'; END IF;
 SELECT id INTO month_id FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,v.year_id) AND period_type='month' AND p_on BETWEEN start_date AND end_date;
 IF NOT FOUND THEN RAISE EXCEPTION 'Matching effective month unavailable' USING ERRCODE='23514'; END IF;
 PERFORM cloud4.require_open(p_company,month_id,p_on);
 IF EXISTS(SELECT 1 FROM core.fiscal_year fy WHERE fy.company_id=p_company AND fy.id<>v.year_id AND p_on BETWEEN fy.start_date AND fy.end_date) THEN
  RAISE EXCEPTION 'Ambiguous fiscal calendar' USING ERRCODE='23514'; END IF;
 -- Do not insert backdated events ahead of a later approved event on either leg.
 IF EXISTS(SELECT 1 FROM cloud4.match_request q JOIN cloud4.match_decision z USING(company_id,request_id)
 WHERE q.company_id=p_company AND z.decision='approve' AND q.effective_on>p_on
 AND (q.debit_line_id IN (p_debit,p_credit) OR q.credit_line_id IN (p_debit,p_credit))) THEN
  RAISE EXCEPTION 'Matching chronology conflict' USING ERRCODE='23514'; END IF;
 IF p_original IS NULL THEN
  SELECT coalesce(sum(amount) FILTER(WHERE debit_line_id=p_debit),0),coalesce(sum(amount) FILTER(WHERE credit_line_id=p_credit),0)
   INTO used_debit,used_credit FROM cloud4.match_active(p_company,p_on);
  IF used_debit+p_amount>v.debit OR used_credit+p_amount>v.credit THEN
   RAISE EXCEPTION 'Allocation exceeds residual' USING ERRCODE='23514'; END IF;
 ELSE
  SELECT * INTO orig FROM cloud4.match_request WHERE (company_id,request_id)=(p_company,p_original);
  IF NOT FOUND OR orig.kind<>'match' OR orig.debit_line_id<>p_debit OR orig.credit_line_id<>p_credit OR orig.amount<>p_amount
  OR orig.account_id<>v.account_id OR orig.party_id<>v.party_id OR orig.fiscal_year_id<>v.year_id
  OR NOT EXISTS(SELECT 1 FROM cloud4.match_active(p_company,p_on) a WHERE a.request_id=p_original) THEN
   RAISE EXCEPTION 'Original approved allocation no longer active' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN jsonb_build_object('account_id',v.account_id,'party_id',v.party_id,'fiscal_year_id',v.year_id);
END $$;
CREATE FUNCTION cloud4.inspect_match(p_company bigint,p_request text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE result jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT jsonb_build_object('recipe_only',true,'company_id',m.company_id,'request_id',m.request_id,'kind',m.kind,
 'fiscal_year_id',m.fiscal_year_id,'account_id',m.account_id,'party_id',m.party_id,'debit_line_id',m.debit_line_id,'credit_line_id',m.credit_line_id,
 'amount',m.amount::text,'effective_on',m.effective_on,'original_request_id',m.original_request_id,'reason',m.reason,
 'author_id',m.author_id,'submitted_at',m.submitted_at,'state',coalesce(CASE d.decision WHEN 'approve' THEN 'approved' WHEN 'reject' THEN 'rejected' END,'submitted'),
 'reviewer_id',d.reviewer_id,'decision_reason',d.reason,'decided_at',d.decided_at)
 INTO result FROM cloud4.match_request m LEFT JOIN cloud4.match_decision d USING(company_id,request_id)
 WHERE (m.company_id,m.request_id)=(p_company,p_request);
 IF result IS NULL THEN RAISE EXCEPTION 'Matching request unavailable' USING ERRCODE='22023'; END IF;
 RETURN result;
END $$;
CREATE FUNCTION cloud4.request_match(p_company bigint,p_request text,p_debit bigint,p_credit bigint,p_amount text,p_on date,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; m cloud4.match_request%ROWTYPE; scope jsonb; amt numeric;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['analyst']);
 IF p_request IS NULL OR p_request !~ '^v5match_[A-Za-z0-9_-]{1,70}$' OR p_debit IS NULL OR p_credit IS NULL OR p_debit=p_credit
 OR p_debit NOT BETWEEN 1 AND 999999999999999999 OR p_credit NOT BETWEEN 1 AND 999999999999999999
 OR p_amount IS NULL OR p_amount !~ '^(0|[1-9][0-9]{0,15})[.][0-9]{2}$' OR p_on IS NULL OR p_on NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31'
 OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 190 OR length(p_reason)>190 THEN
  RAISE EXCEPTION 'Invalid matching request' USING ERRCODE='22023'; END IF;
 amt:=p_amount::numeric;
 IF amt<=0 THEN RAISE EXCEPTION 'Positive amount required' USING ERRCODE='22023'; END IF;
 SELECT * INTO m FROM cloud4.match_request WHERE (company_id,request_id)=(p_company,p_request);
 IF FOUND THEN
  IF m.author_id<>who OR m.kind<>'match' OR m.debit_line_id<>p_debit OR m.credit_line_id<>p_credit OR m.amount<>amt OR m.effective_on<>p_on OR m.reason<>p_reason THEN
   RAISE EXCEPTION 'Matching idempotency conflict' USING ERRCODE='23505'; END IF;
  RETURN cloud4.inspect_match(p_company,p_request)||jsonb_build_object('replayed',true);
 END IF;
 scope:=cloud4.match_validate(p_company,p_debit,p_credit,amt,p_on,NULL);
 INSERT INTO cloud4.match_request(company_id,request_id,kind,fiscal_year_id,account_id,party_id,debit_line_id,credit_line_id,amount,effective_on,reason,author_id)
 VALUES(p_company,p_request,'match',(scope->>'fiscal_year_id')::bigint,(scope->>'account_id')::bigint,(scope->>'party_id')::bigint,p_debit,p_credit,amt,p_on,p_reason,who);
 RETURN cloud4.inspect_match(p_company,p_request)||jsonb_build_object('replayed',false);
END $$;
CREATE FUNCTION cloud4.request_unmatch(p_company bigint,p_request text,p_original text,p_on date,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; m cloud4.match_request%ROWTYPE; orig cloud4.match_request%ROWTYPE; scope jsonb;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['analyst']);
 IF p_request IS NULL OR p_request !~ '^v5match_[A-Za-z0-9_-]{1,70}$' OR p_original IS NULL OR p_original !~ '^v5match_[A-Za-z0-9_-]{1,70}$' OR p_request=p_original
 OR p_on IS NULL OR p_on NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31' OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 190 OR length(p_reason)>190 THEN
  RAISE EXCEPTION 'Invalid unmatching request' USING ERRCODE='22023'; END IF;
 SELECT * INTO m FROM cloud4.match_request WHERE (company_id,request_id)=(p_company,p_request);
 IF FOUND THEN
  IF m.author_id<>who OR m.kind<>'unmatch' OR m.original_request_id<>p_original OR m.effective_on<>p_on OR m.reason<>p_reason THEN
   RAISE EXCEPTION 'Unmatching idempotency conflict' USING ERRCODE='23505'; END IF;
  RETURN cloud4.inspect_match(p_company,p_request)||jsonb_build_object('replayed',true);
 END IF;
 SELECT * INTO orig FROM cloud4.match_request WHERE (company_id,request_id)=(p_company,p_original);
 IF NOT FOUND OR orig.kind<>'match' THEN RAISE EXCEPTION 'Original matching unavailable' USING ERRCODE='22023'; END IF;
 scope:=cloud4.match_validate(p_company,orig.debit_line_id,orig.credit_line_id,orig.amount,p_on,p_original);
 INSERT INTO cloud4.match_request(company_id,request_id,kind,fiscal_year_id,account_id,party_id,debit_line_id,credit_line_id,amount,effective_on,original_request_id,reason,author_id)
 VALUES(p_company,p_request,'unmatch',orig.fiscal_year_id,orig.account_id,orig.party_id,orig.debit_line_id,orig.credit_line_id,orig.amount,p_on,p_original,p_reason,who);
 RETURN cloud4.inspect_match(p_company,p_request)||jsonb_build_object('replayed',false);
END $$;
CREATE FUNCTION cloud4.decide_match(p_company bigint,p_request text,p_decision text,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; m cloud4.match_request%ROWTYPE; scope jsonb;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['reviewer','director']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['reviewer','director']);
 IF p_request IS NULL OR p_decision IS NULL OR p_decision NOT IN ('approve','reject') OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 190 OR length(p_reason)>190 THEN
  RAISE EXCEPTION 'Invalid matching decision' USING ERRCODE='22023'; END IF;
 SELECT * INTO m FROM cloud4.match_request WHERE (company_id,request_id)=(p_company,p_request);
 IF NOT FOUND THEN RAISE EXCEPTION 'Matching request unavailable' USING ERRCODE='22023'; END IF;
 IF m.author_id=who THEN RAISE EXCEPTION 'Self approval forbidden' USING ERRCODE='42501'; END IF;
 IF EXISTS(SELECT 1 FROM cloud4.match_decision WHERE (company_id,request_id)=(p_company,p_request)) THEN
  RAISE EXCEPTION 'Request already decided' USING ERRCODE='55000'; END IF;
 IF p_decision='approve' THEN
  scope:=cloud4.match_validate(p_company,m.debit_line_id,m.credit_line_id,m.amount,m.effective_on,m.original_request_id);
  IF (scope->>'account_id')::bigint<>m.account_id OR (scope->>'party_id')::bigint<>m.party_id OR (scope->>'fiscal_year_id')::bigint<>m.fiscal_year_id THEN
   RAISE EXCEPTION 'Matching references changed' USING ERRCODE='55000'; END IF;
 END IF;
 INSERT INTO cloud4.match_decision(company_id,request_id,decision,reviewer_id,reason) VALUES(p_company,p_request,p_decision,who,p_reason);
 RETURN cloud4.inspect_match(p_company,p_request);
END $$;
-- Aging report continues to expose all classified posted lines, even when they
-- cannot safely participate (legacy matching, missing auxiliary, foreign currency).
-- Known unsupported items are explicitly blocked; no invented due dates.
CREATE FUNCTION cloud4.aging_report(p_company bigint,p_year bigint,p_asof date) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE fy core.fiscal_year%ROWTYPE; book jsonb; result jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']); PERFORM cloud4.lock_company(p_company); PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT * INTO fy FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_year) FOR SHARE;
 IF NOT FOUND OR p_asof IS NULL OR p_asof NOT BETWEEN fy.start_date AND fy.end_date THEN RAISE EXCEPTION 'Invalid aging interval' USING ERRCODE='22023'; END IF;
 book:=cloud4.ledger_report(p_company,p_year,fy.start_date,p_asof);
 IF EXISTS(SELECT 1 FROM accounting.journal_entry e JOIN accounting.journal_line l ON (l.company_id,l.entry_id)=(e.company_id,e.id)
 JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id)
 WHERE e.company_id=p_company AND e.accounting_date BETWEEN fy.start_date AND p_asof AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL
 AND a.auxiliary_type IN ('customer','supplier') AND (l.debit<>round(l.debit,2) OR l.credit<>round(l.credit,2))) THEN
  RAISE EXCEPTION 'Non-centime auxiliary amount requires review' USING ERRCODE='23514'; END IF;
 WITH active AS MATERIALIZED(SELECT * FROM cloud4.match_active(p_company,p_asof) WHERE fiscal_year_id=p_year),
 used AS (SELECT line_id,sum(amount) AS allocated FROM (SELECT debit_line_id AS line_id,amount FROM active UNION ALL SELECT credit_line_id,amount FROM active) v GROUP BY line_id),
 classified AS MATERIALIZED (
 SELECT l.id AS line_id,e.id AS entry_id,a.id AS account_id,a.code AS account_code,a.auxiliary_type AS party_type,
 p.id AS party_id,l.auxiliary_code,e.accounting_date,l.due_date,l.debit::numeric AS debit,l.credit::numeric AS credit,
 coalesce(u.allocated,0) AS allocated,
 CASE WHEN nullif(btrim(l.matching_code),'') IS NOT NULL THEN 'legacy_matching'
 WHEN l.foreign_currency_code IS NOT NULL OR l.foreign_amount IS NOT NULL OR l.fx_rate IS NOT NULL THEN 'foreign_currency'
 WHEN p.id IS NULL THEN 'missing_or_unvalidated_party'
 WHEN NOT a.active OR a.deleted_at IS NOT NULL OR a.validation_status<>'validated' THEN 'inactive_or_unvalidated_account'
 WHEN EXISTS(SELECT 1 FROM cloud4.reversal_link r WHERE r.company_id=p_company AND (r.original_entry_id=e.id OR r.reversal_entry_id=e.id)) THEN 'reversal_linked'
 ELSE 'eligible' END AS eligibility
 FROM accounting.journal_entry e JOIN accounting.journal_line l ON (l.company_id,l.entry_id)=(e.company_id,e.id)
 JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id)
 LEFT JOIN operations.party p ON (p.company_id,p.code,p.account_id)=(l.company_id,l.auxiliary_code,l.account_id) AND nullif(btrim(l.auxiliary_code),'') IS NOT NULL AND p.validation_status='validated' AND p.deleted_at IS NULL AND (p.currency_code IS NULL OR p.currency_code='MAD') AND ((a.auxiliary_type='customer' AND p.is_customer) OR (a.auxiliary_type='supplier' AND p.is_supplier))
 LEFT JOIN used u ON u.line_id=l.id
 WHERE e.company_id=p_company AND e.accounting_date BETWEEN fy.start_date AND p_asof AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL
 AND l.validation_status='validated' AND l.deleted_at IS NULL AND a.auxiliary_type IN ('customer','supplier')
 ), rows AS MATERIALIZED (
 SELECT *,abs(debit-credit)-allocated AS residual,
 CASE WHEN eligibility<>'eligible' THEN 'blocked' WHEN abs(debit-credit)=allocated THEN 'settled'
 WHEN (party_type='customer' AND credit>0) OR (party_type='supplier' AND debit>0) THEN 'opposite_side'
 WHEN due_date IS NULL THEN 'unknown_due' WHEN due_date>=p_asof THEN 'not_due'
 WHEN p_asof-due_date<=30 THEN '1_30' WHEN p_asof-due_date<=60 THEN '31_60' WHEN p_asof-due_date<=90 THEN '61_90' ELSE 'over_90' END AS bucket
 FROM classified
 ), totals AS (
 SELECT account_id,party_id,auxiliary_code,party_type,bucket,
 sum(CASE WHEN debit>0 THEN residual ELSE 0 END) AS residual_debit,sum(CASE WHEN credit>0 THEN residual ELSE 0 END) AS residual_credit
 FROM rows GROUP BY account_id,party_id,auxiliary_code,party_type,bucket
 )
 SELECT jsonb_build_object('recipe_only',true,'company_id',p_company,'fiscal_year_id',p_year,'as_of',p_asof,'fiscal_year_start',fy.start_date,'currency','MAD',
 'coverage_complete',NOT EXISTS(SELECT 1 FROM rows WHERE eligibility<>'eligible' OR bucket='unknown_due'),
 'invalid',EXISTS(SELECT 1 FROM rows WHERE residual<0 OR (allocated>0 AND eligibility<>'eligible')) OR EXISTS(SELECT 1 FROM used u LEFT JOIN rows r ON r.line_id=u.line_id WHERE r.line_id IS NULL)
 OR EXISTS(SELECT 1 FROM active x JOIN cloud4.match_request m ON (m.company_id,m.request_id)=(p_company,x.request_id)
 LEFT JOIN rows d ON d.line_id=x.debit_line_id LEFT JOIN rows c ON c.line_id=x.credit_line_id
 WHERE d.party_id IS DISTINCT FROM m.party_id OR c.party_id IS DISTINCT FROM m.party_id OR d.account_id IS DISTINCT FROM m.account_id OR c.account_id IS DISTINCT FROM m.account_id OR d.debit<=0 OR c.credit<=0),
 'lines',coalesce((SELECT jsonb_agg(jsonb_build_object('line_id',line_id,'entry_id',entry_id,'account_id',account_id,'account_code',account_code,'party_type',party_type,'party_id',party_id,'auxiliary_code',auxiliary_code,
 'accounting_date',accounting_date,'due_date',due_date,'debit',debit::numeric(24,2)::text,'credit',credit::numeric(24,2)::text,'allocated',allocated::numeric(24,2)::text,'residual',residual::numeric(24,2)::text,'eligibility',eligibility,'bucket',bucket) ORDER BY account_id,line_id) FROM rows),'[]'::jsonb),
 'summary',coalesce((SELECT jsonb_agg(jsonb_build_object('account_id',account_id,'party_id',party_id,'auxiliary_code',auxiliary_code,'party_type',party_type,'bucket',bucket,'residual_debit',residual_debit::numeric(24,2)::text,'residual_credit',residual_credit::numeric(24,2)::text) ORDER BY account_id,party_id NULLS LAST,auxiliary_code COLLATE "C" NULLS LAST,bucket) FROM totals),'[]'::jsonb),
 'book_balance',coalesce((SELECT jsonb_agg(jsonb_build_object('account_id',a.id,'closing_debit',b->'closing_debit','closing_credit',b->'closing_credit') ORDER BY a.id)
 FROM jsonb_array_elements(book->'balance') b JOIN accounting.account a ON (a.company_id,a.id)=(p_company,(b->>'account_id')::bigint) WHERE a.auxiliary_type IN ('customer','supplier')),'[]'::jsonb)) INTO result;
 IF (result->>'invalid')::boolean THEN RAISE EXCEPTION 'Inconsistent matching residual or scope' USING ERRCODE='23514'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(result->'book_balance') b WHERE
 (b->>'closing_debit')::numeric-(b->>'closing_credit')::numeric IS DISTINCT FROM coalesce((SELECT sum((s->>'residual_debit')::numeric-(s->>'residual_credit')::numeric) FROM jsonb_array_elements(result->'summary') s WHERE s->>'account_id'=b->>'account_id'),0)) THEN
  RAISE EXCEPTION 'Auxiliary balances do not reconcile to general ledger' USING ERRCODE='23514'; END IF;
 RETURN result-'invalid';
END $$;
REVOKE ALL ON FUNCTION cloud4.match_immutable(),cloud4.match_active(bigint,date),cloud4.match_validate(bigint,bigint,bigint,numeric,date,text),cloud4.inspect_match(bigint,text),cloud4.request_match(bigint,text,bigint,bigint,text,date,text),cloud4.request_unmatch(bigint,text,text,date,text),cloud4.decide_match(bigint,text,text,text),cloud4.aging_report(bigint,bigint,date) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_matching_operator;
GRANT EXECUTE ON FUNCTION cloud4.inspect_match(bigint,text),cloud4.request_match(bigint,text,bigint,bigint,text,date,text),cloud4.request_unmatch(bigint,text,text,date,text),cloud4.decide_match(bigint,text,text,text),cloud4.aging_report(bigint,bigint,date) TO diavifin_v5_matching_operator;
COMMIT;

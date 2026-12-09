-- V5 Alpha: normalized bank reconciliation on isolated Cloud4 recipe only.
-- Existing treasury tables remain the bank source and active allocation projection.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.match_request') IS NULL OR to_regclass('cloud4.reversal_link') IS NULL
 OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regprocedure('cloud4.ledger_report(bigint,bigint,date,date)') IS NULL
 OR EXISTS(SELECT 1 FROM core.organization) THEN RAISE EXCEPTION 'Fresh isolated Cloud4 recipe required'; END IF;
END $$;
CREATE ROLE diavifin_v5_bank_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_bank_operator;
CREATE TABLE cloud4.bank_match_request (
 company_id bigint NOT NULL REFERENCES core.company(id),
 request_id text NOT NULL CHECK(request_id ~ '^v5bank_[A-Za-z0-9_-]{1,70}$'),
 kind text NOT NULL CHECK(kind IN ('match','unmatch')),
 bank_account_id bigint NOT NULL,
 fiscal_year_id bigint NOT NULL,
 bank_transaction_id bigint NOT NULL,
 journal_line_id bigint NOT NULL,
 amount numeric(18,2) NOT NULL CHECK(amount>0 AND amount<10000000000000000),
 effective_on date NOT NULL CHECK(effective_on BETWEEN DATE '1900-01-01' AND DATE '2199-12-31'),
 original_request_id text,
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 190 AND length(reason)<=190),
 author_id bigint NOT NULL REFERENCES core.app_user(id),
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,request_id),
 FOREIGN KEY(company_id,bank_account_id) REFERENCES treasury.bank_account(company_id,id),
 FOREIGN KEY(company_id,fiscal_year_id) REFERENCES core.fiscal_year(company_id,id),
 FOREIGN KEY(company_id,bank_transaction_id) REFERENCES treasury.bank_transaction(company_id,id),
 FOREIGN KEY(company_id,journal_line_id) REFERENCES accounting.journal_line(company_id,id),
 FOREIGN KEY(company_id,original_request_id) REFERENCES cloud4.bank_match_request(company_id,request_id),
 CHECK((kind='match' AND original_request_id IS NULL) OR (kind='unmatch' AND original_request_id IS NOT NULL AND original_request_id<>request_id))
);
CREATE TABLE cloud4.bank_match_decision (
 company_id bigint NOT NULL,
 request_id text NOT NULL,
 decision text NOT NULL CHECK(decision IN ('approve','reject')),
 reconciliation_id bigint,
 reviewer_id bigint NOT NULL REFERENCES core.app_user(id),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 190 AND length(reason)<=190),
 decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,request_id),
 FOREIGN KEY(company_id,request_id) REFERENCES cloud4.bank_match_request(company_id,request_id),
 FOREIGN KEY(company_id,reconciliation_id) REFERENCES treasury.reconciliation(company_id,id),
 CHECK((decision='approve')=(reconciliation_id IS NOT NULL))
);
CREATE INDEX v5_bank_req_tx ON cloud4.bank_match_request(company_id,bank_transaction_id,effective_on);
CREATE INDEX v5_bank_req_line ON cloud4.bank_match_request(company_id,journal_line_id,effective_on);
CREATE INDEX v5_bank_req_account ON cloud4.bank_match_request(company_id,bank_account_id,fiscal_year_id,effective_on);
CREATE INDEX v5_bank_req_origin ON cloud4.bank_match_request(company_id,original_request_id);
CREATE INDEX v5_bank_dec_recon ON cloud4.bank_match_decision(company_id,reconciliation_id);
REVOKE ALL ON TABLE cloud4.bank_match_request,cloud4.bank_match_decision FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_bank_operator;
CREATE TRIGGER v5_bank_request_immutable BEFORE UPDATE OR DELETE ON cloud4.bank_match_request FOR EACH ROW EXECUTE FUNCTION cloud4.match_immutable();
CREATE TRIGGER v5_bank_decision_immutable BEFORE UPDATE OR DELETE ON cloud4.bank_match_decision FOR EACH ROW EXECUTE FUNCTION cloud4.match_immutable();
-- Bank credits are receipts (asset debit in accounting); bank debits are payments.
CREATE FUNCTION cloud4.bank_account_scope(p_company bigint,p_bank bigint) RETURNS bigint LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE acc bigint;
BEGIN
 SELECT a.id INTO acc FROM treasury.bank_account b JOIN accounting.account a ON (a.company_id,a.id)=(b.company_id,b.account_id)
 WHERE (b.company_id,b.id)=(p_company,p_bank) AND b.active AND b.deleted_at IS NULL AND b.validation_status='validated' AND b.currency_code='MAD'
 AND a.active AND a.deleted_at IS NULL AND a.validation_status='validated' AND a.auxiliary_type IS NULL AND a.account_class='5'
 FOR SHARE OF b,a;
 IF NOT FOUND OR EXISTS(SELECT 1 FROM treasury.bank_account b WHERE b.company_id=p_company AND b.account_id=acc AND b.id<>p_bank AND b.deleted_at IS NULL) THEN
  RAISE EXCEPTION 'Unique validated MAD bank/account mapping required' USING ERRCODE='23514'; END IF;
 RETURN acc;
END $$;
CREATE FUNCTION cloud4.bank_statement_check(p_company bigint,p_statement bigint,p_bank bigint) RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE s treasury.bank_statement%ROWTYPE; movement numeric;
BEGIN
 SELECT * INTO s FROM treasury.bank_statement WHERE (company_id,id,bank_account_id)=(p_company,p_statement,p_bank) FOR SHARE;
 IF NOT FOUND OR s.deleted_at IS NOT NULL OR s.validation_status<>'validated' OR s.opening_balance<>round(s.opening_balance,2) OR s.closing_balance<>round(s.closing_balance,2)
 OR EXISTS(SELECT 1 FROM treasury.bank_statement x WHERE x.company_id=p_company AND x.bank_account_id=p_bank AND x.id<>p_statement AND x.deleted_at IS NULL AND x.start_date<=s.end_date AND x.end_date>=s.start_date) THEN
  RAISE EXCEPTION 'Validated non-overlapping statement with centime balances required' USING ERRCODE='23514'; END IF;
 IF EXISTS(SELECT 1 FROM treasury.bank_transaction t WHERE (t.company_id,t.statement_id)=(p_company,p_statement)
 AND (t.deleted_at IS NOT NULL OR t.validation_status<>'validated' OR t.operation_date NOT BETWEEN s.start_date AND s.end_date OR t.debit<>round(t.debit,2) OR t.credit<>round(t.credit,2))) THEN
  RAISE EXCEPTION 'Invalid or incomplete statement lines' USING ERRCODE='23514'; END IF;
 SELECT coalesce(sum(t.credit-t.debit),0) INTO movement FROM treasury.bank_transaction t WHERE (t.company_id,t.statement_id)=(p_company,p_statement);
 IF s.opening_balance+movement<>s.closing_balance OR EXISTS(
 SELECT 1 FROM (SELECT t.reported_balance,s.opening_balance+sum(t.credit-t.debit) OVER(ORDER BY t.line_number ROWS UNBOUNDED PRECEDING) AS calc
 FROM treasury.bank_transaction t WHERE (t.company_id,t.statement_id)=(p_company,p_statement)) v WHERE v.reported_balance IS NOT NULL AND v.reported_balance<>v.calc) THEN
  RAISE EXCEPTION 'Statement opening plus movements must equal closing and reported balances' USING ERRCODE='23514'; END IF;
END $$;
CREATE FUNCTION cloud4.bank_active(p_company bigint,p_bank bigint,p_asof date)
RETURNS TABLE(request_id text,fiscal_year_id bigint,bank_transaction_id bigint,journal_line_id bigint,amount numeric,reconciliation_id bigint)
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT m.request_id,m.fiscal_year_id,m.bank_transaction_id,m.journal_line_id,m.amount,d.reconciliation_id
 FROM cloud4.bank_match_request m JOIN cloud4.bank_match_decision d USING(company_id,request_id)
 WHERE m.company_id=p_company AND m.bank_account_id=p_bank AND m.kind='match' AND d.decision='approve' AND m.effective_on<=p_asof
 AND NOT EXISTS(SELECT 1 FROM cloud4.bank_match_request u JOIN cloud4.bank_match_decision ud USING(company_id,request_id)
 WHERE (u.company_id,u.original_request_id)=(m.company_id,m.request_id) AND u.kind='unmatch' AND ud.decision='approve' AND u.effective_on<=p_asof)
$$;
-- Reject unknown legacy allocations, and detect any drift in the existing projection.
CREATE FUNCTION cloud4.bank_projection_check(p_company bigint,p_bank bigint,p_account bigint) RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM treasury.reconciliation r JOIN treasury.bank_transaction t ON (t.company_id,t.id)=(r.company_id,r.bank_transaction_id)
 JOIN treasury.bank_statement s ON (s.company_id,s.id)=(t.company_id,t.statement_id)
 JOIN accounting.journal_line l ON (l.company_id,l.id)=(r.company_id,r.journal_line_id)
 WHERE r.company_id=p_company AND (s.bank_account_id=p_bank OR l.account_id=p_account)
 AND NOT EXISTS(SELECT 1 FROM cloud4.bank_match_request q JOIN cloud4.bank_match_decision d USING(company_id,request_id)
 WHERE q.company_id=p_company AND q.kind='match' AND q.bank_account_id=p_bank AND d.decision='approve' AND d.reconciliation_id=r.id)) THEN
  RAISE EXCEPTION 'Legacy or foreign bank allocation requires migration' USING ERRCODE='23514'; END IF;
 IF EXISTS(SELECT 1 FROM cloud4.bank_match_request q JOIN cloud4.bank_match_decision d USING(company_id,request_id)
 LEFT JOIN treasury.reconciliation r ON (r.company_id,r.id)=(d.company_id,d.reconciliation_id)
 LEFT JOIN treasury.bank_transaction t ON (t.company_id,t.id)=(r.company_id,r.bank_transaction_id)
 LEFT JOIN treasury.bank_statement s ON (s.company_id,s.id)=(t.company_id,t.statement_id)
 LEFT JOIN accounting.journal_line l ON (l.company_id,l.id)=(r.company_id,r.journal_line_id)
 WHERE q.company_id=p_company AND q.bank_account_id=p_bank AND q.kind='match' AND d.decision='approve'
 AND (r.id IS NULL OR r.bank_transaction_id IS DISTINCT FROM q.bank_transaction_id OR r.journal_line_id IS DISTINCT FROM q.journal_line_id
 OR r.matched_on IS DISTINCT FROM q.effective_on OR r.matched_amount_base IS DISTINCT FROM q.amount OR r.validation_status IS DISTINCT FROM 'validated'
 OR s.bank_account_id IS DISTINCT FROM p_bank OR l.account_id IS DISTINCT FROM p_account
 OR (r.deleted_at IS NOT NULL) IS DISTINCT FROM (EXISTS(SELECT 1 FROM cloud4.bank_match_request u JOIN cloud4.bank_match_decision ud USING(company_id,request_id)
 WHERE (u.company_id,u.original_request_id)=(q.company_id,q.request_id) AND u.kind='unmatch' AND ud.decision='approve' AND ud.reconciliation_id=r.id)))) THEN
  RAISE EXCEPTION 'Bank reconciliation projection inconsistent with decisions' USING ERRCODE='23514'; END IF;
END $$;
CREATE FUNCTION cloud4.bank_match_validate(p_company bigint,p_bank bigint,p_tx bigint,p_line bigint,p_amount numeric,p_on date,p_original text)
RETURNS bigint LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE acc bigint; v record; month_id bigint; used_bank numeric; used_book numeric;
BEGIN
 IF p_amount IS NULL OR NOT(p_amount>0 AND p_amount<10000000000000000) OR p_amount<>round(p_amount,2) OR p_on IS NULL OR p_on NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31' THEN
  RAISE EXCEPTION 'Invalid bank reconciliation amount/date' USING ERRCODE='22023'; END IF;
 acc:=cloud4.bank_account_scope(p_company,p_bank);
 PERFORM cloud4.bank_projection_check(p_company,p_bank,acc);
 SELECT t.statement_id,abs(t.credit-t.debit) AS bank_amount,abs(l.debit-l.credit) AS book_amount,y.id AS year_id INTO v
 FROM treasury.bank_transaction t JOIN treasury.bank_statement s ON (s.company_id,s.id)=(t.company_id,t.statement_id)
 JOIN accounting.journal_line l ON (l.company_id,l.id)=(t.company_id,p_line)
 JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
 JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id)
 JOIN core.fiscal_year y ON (y.company_id,y.id)=(p.company_id,p.fiscal_year_id)
 WHERE (t.company_id,t.id,s.bank_account_id,l.account_id)=(p_company,p_tx,p_bank,acc)
 AND t.deleted_at IS NULL AND t.validation_status='validated' AND t.operation_date BETWEEN s.start_date AND s.end_date
 AND l.deleted_at IS NULL AND l.validation_status='validated' AND e.deleted_at IS NULL AND e.validation_status='validated' AND e.posting_state='posted'
 AND ((t.credit>0 AND t.debit=0 AND l.debit>0 AND l.credit=0) OR (t.debit>0 AND t.credit=0 AND l.credit>0 AND l.debit=0))
 AND l.debit=round(l.debit,2) AND l.credit=round(l.credit,2) AND t.credit=round(t.credit,2) AND t.debit=round(t.debit,2)
 AND l.foreign_currency_code IS NULL AND l.foreign_amount IS NULL AND l.fx_rate IS NULL AND nullif(btrim(l.matching_code),'') IS NULL
 AND e.accounting_date BETWEEN p.start_date AND p.end_date AND e.accounting_date BETWEEN y.start_date AND p_on
 AND t.operation_date BETWEEN y.start_date AND p_on AND s.start_date>=y.start_date AND s.end_date<=y.end_date AND p_on<=y.end_date
 AND NOT EXISTS(SELECT 1 FROM cloud4.reversal_link r WHERE r.company_id=p_company AND (r.original_entry_id=e.id OR r.reversal_entry_id=e.id))
 FOR SHARE OF t,s,l,e,p,y;
 IF NOT FOUND THEN RAISE EXCEPTION 'Bank and book sides, dates, currency, posting or scope incompatible' USING ERRCODE='23514'; END IF;
 PERFORM cloud4.bank_statement_check(p_company,v.statement_id,p_bank);
 SELECT id INTO month_id FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,v.year_id) AND period_type='month' AND p_on BETWEEN start_date AND end_date;
 IF NOT FOUND OR EXISTS(SELECT 1 FROM core.fiscal_year y WHERE y.company_id=p_company AND y.id<>v.year_id AND p_on BETWEEN y.start_date AND y.end_date) THEN RAISE EXCEPTION 'Bank reconciliation effective month unavailable or ambiguous' USING ERRCODE='23514'; END IF;
 PERFORM cloud4.require_open(p_company,month_id,p_on);
 IF EXISTS(SELECT 1 FROM cloud4.bank_match_request q JOIN cloud4.bank_match_decision d USING(company_id,request_id) WHERE q.company_id=p_company AND d.decision='approve' AND q.effective_on>p_on AND (q.bank_transaction_id=p_tx OR q.journal_line_id=p_line)) THEN RAISE EXCEPTION 'Bank reconciliation chronology conflict' USING ERRCODE='23514'; END IF;
 IF p_original IS NULL THEN
  SELECT coalesce(sum(amount) FILTER(WHERE bank_transaction_id=p_tx),0),coalesce(sum(amount) FILTER(WHERE journal_line_id=p_line),0)
   INTO used_bank,used_book FROM cloud4.bank_active(p_company,p_bank,p_on);
  IF used_bank+p_amount>v.bank_amount OR used_book+p_amount>v.book_amount THEN RAISE EXCEPTION 'Allocation exceeds bank or book residual' USING ERRCODE='23514'; END IF;
 ELSE
  IF NOT EXISTS(SELECT 1 FROM cloud4.bank_active(p_company,p_bank,p_on) a WHERE a.request_id=p_original AND a.fiscal_year_id=v.year_id AND a.bank_transaction_id=p_tx AND a.journal_line_id=p_line AND a.amount=p_amount) THEN RAISE EXCEPTION 'Original allocation is no longer active' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN v.year_id;
END $$;
CREATE FUNCTION cloud4.inspect_bank_match(p_company bigint,p_request text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE result jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT jsonb_build_object('recipe_only',true,'company_id',m.company_id,'request_id',m.request_id,'kind',m.kind,
 'fiscal_year_id',m.fiscal_year_id,'bank_account_id',m.bank_account_id,'bank_transaction_id',m.bank_transaction_id,'journal_line_id',m.journal_line_id,
 'amount',m.amount::text,'effective_on',m.effective_on,'original_request_id',m.original_request_id,'reason',m.reason,
 'author_id',m.author_id,'submitted_at',m.submitted_at,'state',coalesce(CASE d.decision WHEN 'approve' THEN 'approved' WHEN 'reject' THEN 'rejected' END,'submitted'),
 'reviewer_id',d.reviewer_id,'decision_reason',d.reason,'decided_at',d.decided_at,'reconciliation_id',d.reconciliation_id)
 INTO result FROM cloud4.bank_match_request m LEFT JOIN cloud4.bank_match_decision d USING(company_id,request_id)
 WHERE (m.company_id,m.request_id)=(p_company,p_request);
 IF result IS NULL THEN RAISE EXCEPTION 'Bank reconciliation request unavailable' USING ERRCODE='22023'; END IF;
 RETURN result;
END $$;
CREATE FUNCTION cloud4.request_bank_match(p_company bigint,p_request text,p_bank bigint,p_tx bigint,p_line bigint,p_amount text,p_on date,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; m cloud4.bank_match_request%ROWTYPE; yr bigint; amt numeric;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['analyst']);
 IF p_request IS NULL OR p_request !~ '^v5bank_[A-Za-z0-9_-]{1,70}$' OR p_bank IS NULL OR p_tx IS NULL OR p_line IS NULL
 OR p_bank NOT BETWEEN 1 AND 999999999999999999 OR p_tx NOT BETWEEN 1 AND 999999999999999999 OR p_line NOT BETWEEN 1 AND 999999999999999999
 OR p_amount IS NULL OR p_amount !~ '^(0|[1-9][0-9]{0,15})[.][0-9]{2}$' OR p_on IS NULL OR p_on NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31'
 OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 190 OR length(p_reason)>190 THEN RAISE EXCEPTION 'Invalid bank reconciliation request' USING ERRCODE='22023'; END IF;
 amt:=p_amount::numeric;
 IF amt<=0 THEN RAISE EXCEPTION 'Positive amount required' USING ERRCODE='22023'; END IF;
 SELECT * INTO m FROM cloud4.bank_match_request WHERE (company_id,request_id)=(p_company,p_request);
 IF FOUND THEN
  IF m.author_id<>who OR m.kind<>'match' OR m.bank_account_id<>p_bank OR m.bank_transaction_id<>p_tx OR m.journal_line_id<>p_line OR m.amount<>amt OR m.effective_on<>p_on OR m.reason<>p_reason THEN RAISE EXCEPTION 'Bank reconciliation idempotency conflict' USING ERRCODE='23505'; END IF;
  RETURN cloud4.inspect_bank_match(p_company,p_request)||jsonb_build_object('replayed',true);
 END IF;
 yr:=cloud4.bank_match_validate(p_company,p_bank,p_tx,p_line,amt,p_on,NULL);
 INSERT INTO cloud4.bank_match_request(company_id,request_id,kind,bank_account_id,fiscal_year_id,bank_transaction_id,journal_line_id,amount,effective_on,reason,author_id)
 VALUES(p_company,p_request,'match',p_bank,yr,p_tx,p_line,amt,p_on,p_reason,who);
 RETURN cloud4.inspect_bank_match(p_company,p_request)||jsonb_build_object('replayed',false);
END $$;
CREATE FUNCTION cloud4.request_bank_unmatch(p_company bigint,p_request text,p_original text,p_on date,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; m cloud4.bank_match_request%ROWTYPE; orig cloud4.bank_match_request%ROWTYPE; yr bigint;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['analyst']);
 IF p_request IS NULL OR p_request !~ '^v5bank_[A-Za-z0-9_-]{1,70}$' OR p_original IS NULL OR p_original !~ '^v5bank_[A-Za-z0-9_-]{1,70}$' OR p_request=p_original
 OR p_on IS NULL OR p_on NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31' OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 190 OR length(p_reason)>190 THEN RAISE EXCEPTION 'Invalid bank undo request' USING ERRCODE='22023'; END IF;
 SELECT * INTO m FROM cloud4.bank_match_request WHERE (company_id,request_id)=(p_company,p_request);
 IF FOUND THEN
  IF m.author_id<>who OR m.kind<>'unmatch' OR m.original_request_id<>p_original OR m.effective_on<>p_on OR m.reason<>p_reason THEN RAISE EXCEPTION 'Bank undo idempotency conflict' USING ERRCODE='23505'; END IF;
  RETURN cloud4.inspect_bank_match(p_company,p_request)||jsonb_build_object('replayed',true);
 END IF;
 SELECT * INTO orig FROM cloud4.bank_match_request WHERE (company_id,request_id)=(p_company,p_original);
 IF NOT FOUND OR orig.kind<>'match' THEN RAISE EXCEPTION 'Original bank reconciliation unavailable' USING ERRCODE='22023'; END IF;
 yr:=cloud4.bank_match_validate(p_company,orig.bank_account_id,orig.bank_transaction_id,orig.journal_line_id,orig.amount,p_on,p_original);
 IF yr<>orig.fiscal_year_id THEN RAISE EXCEPTION 'Fiscal year changed' USING ERRCODE='55000'; END IF;
 INSERT INTO cloud4.bank_match_request(company_id,request_id,kind,bank_account_id,fiscal_year_id,bank_transaction_id,journal_line_id,amount,effective_on,original_request_id,reason,author_id)
 VALUES(p_company,p_request,'unmatch',orig.bank_account_id,orig.fiscal_year_id,orig.bank_transaction_id,orig.journal_line_id,orig.amount,p_on,p_original,p_reason,who);
 RETURN cloud4.inspect_bank_match(p_company,p_request)||jsonb_build_object('replayed',false);
END $$;
CREATE FUNCTION cloud4.decide_bank_match(p_company bigint,p_request text,p_decision text,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; m cloud4.bank_match_request%ROWTYPE; yr bigint; rid bigint;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['reviewer','director']); PERFORM cloud4.lock_company(p_company); who:=cloud4.actor(p_company,ARRAY['reviewer','director']);
 IF p_request IS NULL OR p_decision IS NULL OR p_decision NOT IN ('approve','reject') OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 190 OR length(p_reason)>190 THEN RAISE EXCEPTION 'Invalid bank decision' USING ERRCODE='22023'; END IF;
 SELECT * INTO m FROM cloud4.bank_match_request WHERE (company_id,request_id)=(p_company,p_request);
 IF NOT FOUND THEN RAISE EXCEPTION 'Bank request unavailable' USING ERRCODE='22023'; END IF;
 IF m.author_id=who THEN RAISE EXCEPTION 'Self approval forbidden' USING ERRCODE='42501'; END IF;
 IF EXISTS(SELECT 1 FROM cloud4.bank_match_decision WHERE (company_id,request_id)=(p_company,p_request)) THEN RAISE EXCEPTION 'Request already decided' USING ERRCODE='55000'; END IF;
 IF p_decision='approve' THEN
  yr:=cloud4.bank_match_validate(p_company,m.bank_account_id,m.bank_transaction_id,m.journal_line_id,m.amount,m.effective_on,m.original_request_id);
  IF yr<>m.fiscal_year_id THEN RAISE EXCEPTION 'Bank request fiscal year changed' USING ERRCODE='55000'; END IF;
  IF m.kind='match' THEN
   INSERT INTO treasury.reconciliation(company_id,bank_transaction_id,journal_line_id,matched_on,matched_amount_base,method,comment,validation_status,created_by,updated_by)
   VALUES(p_company,m.bank_transaction_id,m.journal_line_id,m.effective_on,m.amount,'manual',m.reason,'validated',m.author_id,who) RETURNING id INTO rid;
  ELSE
   SELECT reconciliation_id INTO rid FROM cloud4.bank_match_decision WHERE (company_id,request_id)=(p_company,m.original_request_id) AND decision='approve';
   UPDATE treasury.reconciliation SET deleted_at=clock_timestamp(),updated_at=clock_timestamp(),updated_by=who,row_version=row_version+1
   WHERE (company_id,id)=(p_company,rid) AND deleted_at IS NULL;
   IF NOT FOUND THEN RAISE EXCEPTION 'Original bank allocation projection unavailable' USING ERRCODE='55000'; END IF;
  END IF;
 END IF;
 INSERT INTO cloud4.bank_match_decision(company_id,request_id,decision,reconciliation_id,reviewer_id,reason) VALUES(p_company,p_request,p_decision,rid,who,p_reason);
 RETURN cloud4.inspect_bank_match(p_company,p_request);
END $$;
-- Historical situation by effective date; complete statement sequence required from FY start.
-- No inferred opening journal entry, no certification of external bank data, no auto posting.
CREATE FUNCTION cloud4.bank_reconciliation_report(p_company bigint,p_bank bigint,p_year bigint,p_asof date) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE fy core.fiscal_year%ROWTYPE; stmt treasury.bank_statement%ROWTYPE; acc bigint; first_open numeric; last_close numeric; next_date date; book jsonb; result jsonb; n integer:=0; book_close numeric;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']); PERFORM cloud4.lock_company(p_company); PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT * INTO fy FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_year) FOR SHARE;
 IF NOT FOUND OR p_asof IS NULL OR p_asof NOT BETWEEN fy.start_date AND fy.end_date OR p_asof NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31' THEN RAISE EXCEPTION 'Invalid bank report cutoff' USING ERRCODE='22023'; END IF;
 acc:=cloud4.bank_account_scope(p_company,p_bank);
 PERFORM cloud4.bank_projection_check(p_company,p_bank,acc);
 next_date:=fy.start_date;
 FOR stmt IN SELECT * FROM treasury.bank_statement WHERE (company_id,bank_account_id)=(p_company,p_bank) AND deleted_at IS NULL AND start_date<=p_asof AND end_date>=fy.start_date ORDER BY start_date,id LOOP
  n:=n+1;
  IF n>366 OR stmt.start_date<>next_date OR stmt.end_date>p_asof OR (last_close IS NOT NULL AND stmt.opening_balance<>last_close) THEN RAISE EXCEPTION 'Missing, overlapping or discontinuous statement coverage' USING ERRCODE='23514'; END IF;
  PERFORM cloud4.bank_statement_check(p_company,stmt.id,p_bank);
  first_open:=coalesce(first_open,stmt.opening_balance); last_close:=stmt.closing_balance; next_date:=stmt.end_date+1;
 END LOOP;
 IF n=0 OR next_date<>p_asof+1 THEN RAISE EXCEPTION 'Report requires continuous statements from fiscal year start to cutoff' USING ERRCODE='23514'; END IF;
 IF (SELECT count(*) FROM treasury.bank_transaction t JOIN treasury.bank_statement s ON (s.company_id,s.id)=(t.company_id,t.statement_id) WHERE t.company_id=p_company AND s.bank_account_id=p_bank AND s.deleted_at IS NULL AND s.start_date>=fy.start_date AND s.end_date<=p_asof)>10000 OR (SELECT count(*) FROM cloud4.bank_active(p_company,p_bank,p_asof) WHERE fiscal_year_id=p_year)>10000 THEN RAISE EXCEPTION 'Alpha bank report capacity exceeded' USING ERRCODE='54000'; END IF;
 -- Refuse rounding on raw book lines before using the existing ledger report.
 IF EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
 WHERE l.company_id=p_company AND l.account_id=acc AND e.accounting_date BETWEEN fy.start_date AND p_asof AND e.posting_state='posted' AND e.validation_status='validated'
 AND (l.debit<>round(l.debit,2) OR l.credit<>round(l.credit,2) OR (l.debit>0)=(l.credit>0))) THEN RAISE EXCEPTION 'Non-centime or invalid bank accounting line' USING ERRCODE='23514'; END IF;
 book:=cloud4.ledger_report(p_company,p_year,fy.start_date,p_asof);
 SELECT (b->>'closing_debit')::numeric-(b->>'closing_credit')::numeric INTO book_close FROM jsonb_array_elements(book->'balance') b WHERE (b->>'account_id')::bigint=acc;
 IF book_close IS NULL THEN RAISE EXCEPTION 'Bank ledger account unavailable' USING ERRCODE='23514'; END IF;
 WITH active AS MATERIALIZED(SELECT * FROM cloud4.bank_active(p_company,p_bank,p_asof) WHERE fiscal_year_id=p_year),
 bank_used AS (SELECT bank_transaction_id,sum(amount) AS allocated FROM active GROUP BY bank_transaction_id),
 book_used AS (SELECT journal_line_id,sum(amount) AS allocated FROM active GROUP BY journal_line_id),
 bank_rows AS MATERIALIZED (
 SELECT t.id AS id,t.statement_id,t.operation_date AS day,t.value_date,t.original_label AS label,t.bank_reference,t.cheque_number,t.credit::numeric-t.debit::numeric AS signed_amount,
 coalesce(u.allocated,0) AS allocated,abs(t.credit-t.debit)-coalesce(u.allocated,0) AS residual
 FROM treasury.bank_transaction t JOIN treasury.bank_statement s ON (s.company_id,s.id)=(t.company_id,t.statement_id) LEFT JOIN bank_used u ON u.bank_transaction_id=t.id
 WHERE t.company_id=p_company AND s.bank_account_id=p_bank AND s.deleted_at IS NULL AND s.start_date>=fy.start_date AND s.end_date<=p_asof
 ), book_rows AS MATERIALIZED (
 SELECT l.id AS id,e.id AS entry_id,e.accounting_date AS day,l.label,e.entry_number,l.debit::numeric-l.credit::numeric AS signed_amount,
 coalesce(u.allocated,0) AS allocated,abs(l.debit-l.credit)-coalesce(u.allocated,0) AS residual,
 CASE WHEN l.foreign_currency_code IS NOT NULL OR l.foreign_amount IS NOT NULL OR l.fx_rate IS NOT NULL OR nullif(btrim(l.matching_code),'') IS NOT NULL THEN 'blocked'
 WHEN EXISTS(SELECT 1 FROM cloud4.reversal_link r WHERE r.company_id=p_company AND (r.original_entry_id=e.id OR r.reversal_entry_id=e.id)) THEN 'blocked' ELSE 'eligible' END AS eligibility
 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id) LEFT JOIN book_used u ON u.journal_line_id=l.id
 WHERE l.company_id=p_company AND l.account_id=acc AND e.accounting_date BETWEEN fy.start_date AND p_asof AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL AND l.deleted_at IS NULL AND l.validation_status='validated'
 )
 SELECT jsonb_build_object('recipe_only',true,'company_id',p_company,'bank_account_id',p_bank,'account_id',acc,'fiscal_year_id',p_year,'as_of',p_asof,'fiscal_year_start',fy.start_date,'currency','MAD',
 'statement_count',n,'bank_opening',first_open::numeric(24,2)::text,'bank_closing',last_close::numeric(24,2)::text,'book_closing',book_close::numeric(24,2)::text,'difference',(last_close-book_close)::numeric(24,2)::text,
 'bank_unmatched_net',coalesce((SELECT sum(sign(signed_amount)*residual) FROM bank_rows),0)::numeric(24,2)::text,
 'book_unmatched_net',coalesce((SELECT sum(sign(signed_amount)*residual) FROM book_rows),0)::numeric(24,2)::text,
 'invalid',EXISTS(SELECT 1 FROM bank_rows WHERE residual<0) OR EXISTS(SELECT 1 FROM book_rows WHERE residual<0 OR (eligibility='blocked' AND allocated>0))
 OR EXISTS(SELECT 1 FROM active x LEFT JOIN bank_rows b ON b.id=x.bank_transaction_id LEFT JOIN book_rows l ON l.id=x.journal_line_id WHERE b.id IS NULL OR l.id IS NULL OR sign(b.signed_amount)<>sign(l.signed_amount))
 OR first_open+coalesce((SELECT sum(signed_amount) FROM bank_rows),0)<>last_close OR coalesce((SELECT sum(signed_amount) FROM book_rows),0)<>book_close,
 'bank_lines',coalesce((SELECT jsonb_agg(jsonb_build_object('id',id,'statement_id',statement_id,'date',day,'value_date',value_date,'label',label,'bank_reference',bank_reference,'cheque_number',cheque_number,'signed_amount',signed_amount::numeric(24,2)::text,'allocated',allocated::numeric(24,2)::text,'residual',residual::numeric(24,2)::text) ORDER BY day,id) FROM bank_rows),'[]'::jsonb),
 'book_lines',coalesce((SELECT jsonb_agg(jsonb_build_object('id',id,'entry_id',entry_id,'date',day,'entry_number',entry_number,'label',label,'eligibility',eligibility,'signed_amount',signed_amount::numeric(24,2)::text,'allocated',allocated::numeric(24,2)::text,'residual',residual::numeric(24,2)::text) ORDER BY day,id) FROM book_rows),'[]'::jsonb),
 'allocations',coalesce((SELECT jsonb_agg(jsonb_build_object('request_id',request_id,'reconciliation_id',reconciliation_id,'bank_transaction_id',bank_transaction_id,'journal_line_id',journal_line_id,'amount',amount::numeric(24,2)::text) ORDER BY request_id COLLATE "C") FROM active),'[]'::jsonb)) INTO result;
 IF (result->>'invalid')::boolean OR (result->>'difference')::numeric<>first_open+(result->>'bank_unmatched_net')::numeric-(result->>'book_unmatched_net')::numeric THEN RAISE EXCEPTION 'Bank report residual/projection or ledger reconciliation failed' USING ERRCODE='23514'; END IF;
 RETURN result-'invalid';
END $$;
REVOKE ALL ON FUNCTION cloud4.bank_account_scope(bigint,bigint),cloud4.bank_statement_check(bigint,bigint,bigint),cloud4.bank_active(bigint,bigint,date),cloud4.bank_projection_check(bigint,bigint,bigint),cloud4.bank_match_validate(bigint,bigint,bigint,bigint,numeric,date,text),cloud4.inspect_bank_match(bigint,text),cloud4.request_bank_match(bigint,text,bigint,bigint,bigint,text,date,text),cloud4.request_bank_unmatch(bigint,text,text,date,text),cloud4.decide_bank_match(bigint,text,text,text),cloud4.bank_reconciliation_report(bigint,bigint,bigint,date) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_bank_operator;
GRANT EXECUTE ON FUNCTION cloud4.inspect_bank_match(bigint,text),cloud4.request_bank_match(bigint,text,bigint,bigint,bigint,text,date,text),cloud4.request_bank_unmatch(bigint,text,text,date,text),cloud4.decide_bank_match(bigint,text,text,text),cloud4.bank_reconciliation_report(bigint,bigint,bigint,date) TO diavifin_v5_bank_operator;
COMMIT;

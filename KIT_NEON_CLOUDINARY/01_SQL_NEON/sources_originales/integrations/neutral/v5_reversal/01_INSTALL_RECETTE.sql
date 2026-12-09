-- V5 Alpha: full reversal of simple, approved Cloud4 entries. Synthetic recipe only.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.login_scope') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regprocedure('cloud4.submit_numbered(bigint,text,bigint,bigint,date,text,jsonb)') IS NULL
 OR to_regprocedure('cloud4.ledger_report(bigint,bigint,date,date)') IS NULL
 OR EXISTS(SELECT 1 FROM core.organization) THEN
  RAISE EXCEPTION 'Fresh isolated Cloud4 recipe required';
 END IF;
END $$;
CREATE ROLE diavifin_v5_reversal_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_reversal_operator;
-- One attempt per original (including rejected attempts) in this alpha.
-- Status and decision history remain authoritative in cloud4.submission.
CREATE TABLE cloud4.reversal_link (
 company_id bigint NOT NULL,
 original_entry_id bigint NOT NULL,
 reversal_entry_id bigint NOT NULL,
 request_id text NOT NULL CHECK(request_id ~ '^v5auto_rev_[A-Za-z0-9_-]{1,69}$'),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 190 AND length(reason)<=190),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,original_entry_id),
 UNIQUE(company_id,reversal_entry_id), UNIQUE(company_id,request_id),
 FOREIGN KEY(company_id,original_entry_id) REFERENCES accounting.journal_entry(company_id,id),
 FOREIGN KEY(company_id,reversal_entry_id) REFERENCES accounting.journal_entry(company_id,id),
 FOREIGN KEY(company_id,request_id) REFERENCES cloud4.submission(company_id,request_id),
 CHECK(original_entry_id<>reversal_entry_id)
);
REVOKE ALL ON TABLE cloud4.reversal_link FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_reversal_operator;
-- Private helper: no client-supplied amounts, accounts or labels. Refuse all
-- extensions not represented by the underlying four-field Cloud4 contract.
CREATE FUNCTION cloud4.reversal_lines(p_company bigint,p_original bigint) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE e accounting.journal_entry%ROWTYPE; s cloud4.submission%ROWTYPE; actual jsonb; inverse jsonb;
BEGIN
 SELECT * INTO e FROM accounting.journal_entry WHERE (company_id,id)=(p_company,p_original) FOR SHARE;
 IF NOT FOUND OR e.validation_status<>'validated' OR e.posting_state<>'posted' OR e.deleted_at IS NOT NULL
 OR e.source_type<>'manual' OR e.source_document_id IS NOT NULL OR e.piece_date IS NOT NULL OR e.piece_reference IS NOT NULL
 OR EXISTS(SELECT 1 FROM cloud4.reversal_link r WHERE (r.company_id,r.reversal_entry_id)=(p_company,p_original)) THEN
  RAISE EXCEPTION 'Original unavailable or unsupported' USING ERRCODE='23514'; END IF;
 SELECT * INTO s FROM cloud4.submission WHERE (company_id,entry_id)=(p_company,p_original) FOR SHARE;
 IF NOT FOUND OR s.state<>'approved' OR s.author_id IS DISTINCT FROM e.created_by THEN
  RAISE EXCEPTION 'Original must be an approved Cloud4 submission' USING ERRCODE='23514'; END IF;
 PERFORM 1 FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,p_original) ORDER BY l.line_number FOR UPDATE;
 IF EXISTS(SELECT 1 FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,p_original) AND
 (l.deleted_at IS NOT NULL OR l.validation_status<>'validated' OR l.source_type<>'manual' OR l.created_by IS DISTINCT FROM s.author_id
 OR l.auxiliary_code IS NOT NULL OR l.foreign_currency_code IS NOT NULL OR l.foreign_amount IS NOT NULL OR l.fx_rate IS NOT NULL
 OR l.value_date IS NOT NULL OR l.due_date IS NOT NULL OR l.project_id IS NOT NULL OR l.cost_center_id IS NOT NULL OR l.establishment_id IS NOT NULL
 OR l.payment_reference IS NOT NULL OR l.cheque_number IS NOT NULL OR l.matching_code IS NOT NULL OR l.source_document_id IS NOT NULL))
 OR EXISTS(SELECT 1 FROM accounting.business_proposal p WHERE (p.company_id,p.entry_id)=(p_company,p_original))
 OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN treasury.reconciliation r ON (r.company_id,r.journal_line_id)=(l.company_id,l.id) WHERE (l.company_id,l.entry_id)=(p_company,p_original))
 OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN operations.cost_detail d ON (d.company_id,d.journal_line_id)=(l.company_id,l.id) WHERE (l.company_id,l.entry_id)=(p_company,p_original)) THEN
  RAISE EXCEPTION 'Extended or linked original unsupported' USING ERRCODE='23514'; END IF;
 SELECT jsonb_build_object('journal_id',e.journal_id,'period_id',e.period_id,'accounting_date',e.accounting_date,
 'entry_number',e.entry_number,'label',e.label,'lines',jsonb_agg(jsonb_build_object('account_id',l.account_id,'label',l.label,'debit',l.debit,'credit',l.credit) ORDER BY l.line_number)),
 jsonb_agg(jsonb_build_object('account_id',l.account_id,'label',l.label,'debit',l.credit,'credit',l.debit) ORDER BY l.line_number)
 INTO actual,inverse FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,p_original);
 IF actual IS DISTINCT FROM s.payload THEN RAISE EXCEPTION 'Original material changed' USING ERRCODE='55000'; END IF;
 PERFORM cloud4.validate_lines(p_company,inverse);
 RETURN inverse;
END $$;
-- Freeze the relation itself and any amendment of the linked submission.
CREATE FUNCTION cloud4.reversal_link_immutable() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'Reversal relationship is immutable' USING ERRCODE='55000'; END $$;
CREATE TRIGGER v5_reversal_link_immutable BEFORE UPDATE OR DELETE ON cloud4.reversal_link FOR EACH ROW EXECUTE FUNCTION cloud4.reversal_link_immutable();
CREATE FUNCTION cloud4.reversal_submission_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE r cloud4.reversal_link%ROWTYPE; e accounting.journal_entry%ROWTYPE; original accounting.journal_entry%ROWTYPE; inverse jsonb; actual jsonb;
BEGIN
 SELECT * INTO r FROM cloud4.reversal_link WHERE (company_id,request_id)=(OLD.company_id,OLD.request_id);
 IF NOT FOUND THEN IF TG_OP='DELETE' THEN RETURN OLD; ELSE RETURN NEW; END IF; END IF;
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Linked submission cannot be deleted' USING ERRCODE='55000'; END IF;
 IF OLD.state<>'submitted' OR NEW.state NOT IN ('approved','rejected') OR NEW.payload IS DISTINCT FROM OLD.payload
 OR NEW.company_id IS DISTINCT FROM OLD.company_id OR NEW.request_id IS DISTINCT FROM OLD.request_id
 OR NEW.entry_id IS DISTINCT FROM OLD.entry_id OR NEW.author_id IS DISTINCT FROM OLD.author_id
 OR NEW.submitted_at IS DISTINCT FROM OLD.submitted_at THEN
  RAISE EXCEPTION 'Linked reversal is not amendable' USING ERRCODE='55000'; END IF;
 IF NEW.state='approved' THEN
  inverse:=cloud4.reversal_lines(r.company_id,r.original_entry_id);
  SELECT * INTO STRICT e FROM accounting.journal_entry WHERE (company_id,id)=(r.company_id,r.reversal_entry_id);
  SELECT * INTO STRICT original FROM accounting.journal_entry WHERE (company_id,id)=(r.company_id,r.original_entry_id);
  SELECT jsonb_agg(jsonb_build_object('account_id',l.account_id,'label',l.label,'debit',l.debit,'credit',l.credit) ORDER BY l.line_number)
   INTO actual FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(r.company_id,r.reversal_entry_id);
  IF NEW.entry_id<>r.reversal_entry_id OR e.posting_state<>'posted' OR e.validation_status<>'validated' OR e.deleted_at IS NOT NULL
  OR e.journal_id<>original.journal_id OR e.accounting_date<original.accounting_date OR e.label<>('Contrepassation #'||r.original_entry_id::text||' : '||r.reason)
  OR e.source_type<>'manual' OR e.source_document_id IS NOT NULL OR e.piece_date IS NOT NULL OR e.piece_reference IS NOT NULL
  OR NOT EXISTS(SELECT 1 FROM core.period op JOIN core.period rp ON (rp.company_id,rp.fiscal_year_id)=(op.company_id,op.fiscal_year_id) WHERE (op.company_id,op.id)=(r.company_id,original.period_id) AND rp.id=e.period_id AND rp.period_type='month' AND e.accounting_date BETWEEN rp.start_date AND rp.end_date)
  OR EXISTS(SELECT 1 FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(r.company_id,e.id) AND (l.deleted_at IS NOT NULL OR l.validation_status<>'validated' OR l.source_type<>'manual' OR l.created_by IS DISTINCT FROM NEW.author_id OR l.auxiliary_code IS NOT NULL OR l.foreign_currency_code IS NOT NULL OR l.foreign_amount IS NOT NULL OR l.fx_rate IS NOT NULL OR l.value_date IS NOT NULL OR l.due_date IS NOT NULL OR l.project_id IS NOT NULL OR l.cost_center_id IS NOT NULL OR l.establishment_id IS NOT NULL OR l.payment_reference IS NOT NULL OR l.cheque_number IS NOT NULL OR l.matching_code IS NOT NULL OR l.source_document_id IS NOT NULL))
  OR EXISTS(SELECT 1 FROM accounting.business_proposal p WHERE (p.company_id,p.entry_id)=(r.company_id,e.id))
  OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN treasury.reconciliation t ON (t.company_id,t.journal_line_id)=(l.company_id,l.id) WHERE (l.company_id,l.entry_id)=(r.company_id,e.id))
  OR EXISTS(SELECT 1 FROM accounting.journal_line l JOIN operations.cost_detail d ON (d.company_id,d.journal_line_id)=(l.company_id,l.id) WHERE (l.company_id,l.entry_id)=(r.company_id,e.id))
  OR actual IS DISTINCT FROM inverse OR NEW.payload->'lines' IS DISTINCT FROM inverse THEN
   RAISE EXCEPTION 'Reversal approval symmetry failed' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER v5_reversal_submission_guard BEFORE UPDATE OR DELETE ON cloud4.submission FOR EACH ROW EXECUTE FUNCTION cloud4.reversal_submission_guard();
CREATE FUNCTION cloud4.submit_reversal(p_company bigint,p_original bigint,p_request text,p_period bigint,p_date date,p_reason text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; e accounting.journal_entry%ROWTYPE; link cloud4.reversal_link%ROWTYPE; s cloud4.submission%ROWTYPE; lines jsonb; receipt jsonb; replay boolean;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 IF p_original IS NULL OR p_original NOT BETWEEN 1 AND 999999999999999999 OR p_period IS NULL OR p_period NOT BETWEEN 1 AND 999999999999999999
 OR p_request IS NULL OR p_request !~ '^v5auto_rev_[A-Za-z0-9_-]{1,69}$' OR p_date IS NULL OR p_date NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31'
 OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 190 OR length(p_reason)>190 THEN
  RAISE EXCEPTION 'Invalid reversal request' USING ERRCODE='22023'; END IF;
 SELECT * INTO link FROM cloud4.reversal_link WHERE (company_id,original_entry_id)=(p_company,p_original) FOR SHARE;
 replay:=FOUND;
 IF replay THEN
  IF link.request_id<>p_request OR link.reason<>p_reason THEN RAISE EXCEPTION 'Original already has a reversal attempt' USING ERRCODE='23505'; END IF;
 ELSE
  IF EXISTS(SELECT 1 FROM cloud4.submission WHERE (company_id,request_id)=(p_company,p_request)) THEN
   RAISE EXCEPTION 'Request identifier already used' USING ERRCODE='23505'; END IF;
 END IF;
 lines:=cloud4.reversal_lines(p_company,p_original);
 SELECT * INTO STRICT e FROM accounting.journal_entry WHERE (company_id,id)=(p_company,p_original);
 -- No cross-year reversals in this first alpha; original period may be closed.
 IF p_date<e.accounting_date OR NOT EXISTS(SELECT 1 FROM core.period op JOIN core.period rp ON (rp.company_id,rp.fiscal_year_id)=(op.company_id,op.fiscal_year_id)
 WHERE (op.company_id,op.id)=(p_company,e.period_id) AND rp.id=p_period AND rp.period_type='month' AND p_date BETWEEN rp.start_date AND rp.end_date) THEN
  RAISE EXCEPTION 'Reversal chronology or fiscal year unsupported' USING ERRCODE='23514'; END IF;
 receipt:=cloud4.submit_numbered(p_company,p_request,e.journal_id,p_period,p_date,'Contrepassation #'||p_original::text||' : '||p_reason,lines);
 IF (receipt->>'replayed')::boolean IS DISTINCT FROM replay THEN RAISE EXCEPTION 'Unexpected reversal replay' USING ERRCODE='55000'; END IF;
 IF NOT replay THEN
  INSERT INTO cloud4.reversal_link(company_id,original_entry_id,reversal_entry_id,request_id,reason)
   VALUES(p_company,p_original,(receipt->>'entry_id')::bigint,p_request,p_reason) RETURNING * INTO link;
 END IF;
 SELECT * INTO STRICT s FROM cloud4.submission WHERE (company_id,request_id)=(p_company,p_request);
 IF link.reversal_entry_id<>s.entry_id OR s.entry_id<>(receipt->>'entry_id')::bigint OR s.author_id<>who OR s.payload->'lines' IS DISTINCT FROM lines THEN
  RAISE EXCEPTION 'Reversal relationship readback mismatch' USING ERRCODE='55000'; END IF;
 RETURN receipt||jsonb_build_object('company_id',p_company,'original_entry_id',p_original,'reason',p_reason,'original_journal_id',e.journal_id,'original_date',e.accounting_date,'original_lines',
 (SELECT jsonb_agg(jsonb_build_object('account_id',l.account_id,'label',l.label,'debit',l.debit,'credit',l.credit) ORDER BY l.line_number) FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,p_original)));
END $$;
-- Recover the relation after a network failure without resubmitting an entry.
CREATE FUNCTION cloud4.inspect_reversal(p_company bigint,p_original bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r cloud4.reversal_link%ROWTYPE; result jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 IF p_original IS NULL OR p_original NOT BETWEEN 1 AND 999999999999999999 THEN
  RAISE EXCEPTION 'Invalid reversal identity' USING ERRCODE='22023'; END IF;
 SELECT * INTO r FROM cloud4.reversal_link WHERE (company_id,original_entry_id)=(p_company,p_original);
 IF NOT FOUND THEN RAISE EXCEPTION 'Reversal relationship unavailable' USING ERRCODE='22023'; END IF;
 result:=cloud4.inspect(p_company,r.request_id);
 IF (result->>'entry_id')::bigint IS DISTINCT FROM r.reversal_entry_id THEN
  RAISE EXCEPTION 'Reversal relationship readback mismatch' USING ERRCODE='55000'; END IF;
 RETURN result||jsonb_build_object('company_id',p_company,'original_entry_id',p_original,'reversal_reason',r.reason,'linked_at',r.created_at);
END $$;
REVOKE ALL ON FUNCTION cloud4.inspect_reversal(bigint,bigint),cloud4.reversal_lines(bigint,bigint),cloud4.reversal_link_immutable(),cloud4.reversal_submission_guard(),cloud4.submit_reversal(bigint,bigint,text,bigint,date,text) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_reversal_operator;
GRANT EXECUTE ON FUNCTION cloud4.inspect_reversal(bigint,bigint),cloud4.submit_reversal(bigint,bigint,text,bigint,date,text) TO diavifin_v5_reversal_operator;
COMMIT;

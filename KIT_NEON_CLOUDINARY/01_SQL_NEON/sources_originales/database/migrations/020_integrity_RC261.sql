-- RC26.1 normalized RECIPE ONLY; no production posting or data repair.
BEGIN;
SET LOCAL search_path=pg_catalog,public;
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' OR current_setting('server_version_num')::int<150000 OR to_regclass('ledger_projection.snapshot') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL THEN
  RAISE EXCEPTION 'Isolated normalized RC26 recipe required';
 END IF;
END $$;

-- A write to a dedicated row serializes integrity-sensitive changes by company.
-- Unlike a bare advisory lock, concurrent changes under repeatable read can
-- cause a serialization failure rather than relying on an old MVCC snapshot.
CREATE TABLE core.rc261_integrity_guard (
 company_id bigint PRIMARY KEY REFERENCES core.company(id) ON DELETE CASCADE,
 generation bigint NOT NULL DEFAULT 0 CHECK(generation>=0)
);
REVOKE ALL ON core.rc261_integrity_guard FROM PUBLIC;
CREATE FUNCTION core.rc261_lock(p_company bigint) RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 INSERT INTO core.rc261_integrity_guard(company_id,generation) VALUES(p_company,1)
 ON CONFLICT(company_id) DO UPDATE SET generation=core.rc261_integrity_guard.generation+1;
END $$;
REVOKE ALL ON FUNCTION core.rc261_lock(bigint) FROM PUBLIC;

-- Reject preexisting anomalies, never silently change legacy data.
DO $$ BEGIN
 IF EXISTS (WITH RECURSIVE ancestry(company_id,root_id,parent_id) AS (
  SELECT company_id,id,parent_id FROM accounting.account WHERE parent_id IS NOT NULL
  UNION SELECT a.company_id,a.root_id,p.parent_id FROM ancestry a JOIN accounting.account p ON (p.company_id,p.id)=(a.company_id,a.parent_id) WHERE p.parent_id IS NOT NULL
 ) SELECT 1 FROM ancestry WHERE root_id=parent_id) THEN RAISE EXCEPTION 'Existing cycle in account hierarchy'; END IF;
 IF EXISTS (SELECT 1 FROM core.period p JOIN core.period q ON (p.company_id,p.fiscal_year_id,p.period_type)=(q.company_id,q.fiscal_year_id,q.period_type) AND p.id<q.id AND p.start_date<=q.end_date AND q.start_date<=p.end_date WHERE p.period_type IN ('month','quarter','year')) THEN RAISE EXCEPTION 'Existing overlapping standard periods'; END IF;
END $$;
CREATE FUNCTION accounting.rc261_account_parent() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='UPDATE' AND NEW.company_id<>OLD.company_id THEN RAISE EXCEPTION 'Account company immutable'; END IF;
 PERFORM core.rc261_lock(NEW.company_id);
 IF NEW.parent_id IS NOT NULL AND EXISTS (WITH RECURSIVE ancestors(id,parent_id) AS (
  SELECT a.id,a.parent_id FROM accounting.account a WHERE (a.company_id,a.id)=(NEW.company_id,NEW.parent_id)
  UNION SELECT p.id,p.parent_id FROM ancestors a JOIN accounting.account p ON p.company_id=NEW.company_id AND p.id=a.parent_id
 ) SELECT 1 FROM ancestors WHERE id=NEW.id OR parent_id=NEW.id) THEN RAISE EXCEPTION 'Cycle in account hierarchy'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER rc261_account_parent BEFORE INSERT OR UPDATE OF parent_id,company_id,id ON accounting.account FOR EACH ROW EXECUTE FUNCTION accounting.rc261_account_parent();
CREATE FUNCTION core.rc261_period_overlap() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='UPDATE' AND NEW.company_id<>OLD.company_id THEN RAISE EXCEPTION 'Period company immutable'; END IF;
 PERFORM core.rc261_lock(NEW.company_id);
 IF NEW.period_type IN ('month','quarter','year') AND EXISTS(SELECT 1 FROM core.period p WHERE (p.company_id,p.fiscal_year_id,p.period_type)=(NEW.company_id,NEW.fiscal_year_id,NEW.period_type) AND p.id<>NEW.id AND p.start_date<=NEW.end_date AND NEW.start_date<=p.end_date) THEN RAISE EXCEPTION 'Overlapping periods of the same standard type'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER rc261_period_overlap BEFORE INSERT OR UPDATE OF company_id,fiscal_year_id,period_type,start_date,end_date,id ON core.period FOR EACH ROW EXECUTE FUNCTION core.rc261_period_overlap();

-- The official schema stays a recipe target. Additional posting checks.
CREATE FUNCTION accounting.rc261_posting_checks() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE n bigint; a bigint; first_line integer; last_line integer;
BEGIN
 IF NEW.posting_state='posted' THEN
  PERFORM 1 FROM accounting.account a JOIN accounting.journal_line l ON (l.company_id,l.account_id)=(a.company_id,a.id) WHERE (l.company_id,l.entry_id)=(NEW.company_id,NEW.id) AND l.deleted_at IS NULL ORDER BY a.id FOR SHARE OF a;
  IF EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id) WHERE (l.company_id,l.entry_id)=(NEW.company_id,NEW.id) AND l.deleted_at IS NULL AND (NOT a.active OR a.deleted_at IS NOT NULL)) THEN RAISE EXCEPTION 'Inactive account in posting'; END IF;
  IF NOT EXISTS(SELECT 1 FROM accounting.journal j WHERE (j.company_id,j.id)=(NEW.company_id,NEW.journal_id) AND j.deleted_at IS NULL) THEN RAISE EXCEPTION 'Inactive journal in posting'; END IF;
  SELECT count(*),count(DISTINCT account_id),min(line_number),max(line_number) INTO n,a,first_line,last_line FROM accounting.journal_line WHERE (company_id,entry_id)=(NEW.company_id,NEW.id) AND deleted_at IS NULL;
  IF n<2 OR a<2 OR first_line<>1 OR last_line<>n THEN RAISE EXCEPTION 'Posting requires distinct accounts and contiguous line numbering'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER rc261_posting_checks BEFORE INSERT OR UPDATE ON accounting.journal_entry FOR EACH ROW EXECUTE FUNCTION accounting.rc261_posting_checks();

-- Durable cross-reference, including subsequent changes of the due date's parent.
ALTER TABLE operations.invoice_due ADD CONSTRAINT rc261_due_invoice_key UNIQUE(company_id,invoice_id,id);
ALTER TABLE operations.payment_allocation ADD CONSTRAINT rc261_allocation_due_invoice_fk FOREIGN KEY(company_id,invoice_id,invoice_due_id) REFERENCES operations.invoice_due(company_id,invoice_id,id);
-- RC19's single noncancelled sale and no payment reuse, now enforced on SQL target.
-- Draft reservations count; explicit cancellation releases the unit. Splits need a future allocation table.
CREATE UNIQUE INDEX rc261_one_live_sale ON sector.property_sale(company_id,unit_id) WHERE deleted_at IS NULL AND state<>'cancelled' AND validation_status NOT IN ('rejected','void');
CREATE UNIQUE INDEX rc261_one_property_payment ON sector.property_payment(company_id,payment_id) WHERE deleted_at IS NULL AND payment_id IS NOT NULL AND validation_status NOT IN ('rejected','void');
ALTER TABLE sector.property_payment ADD CONSTRAINT rc261_notary_amount CHECK(notary_remitted_amount IS NULL OR notary_received_amount IS NULL OR notary_remitted_amount<=notary_received_amount);
ALTER TABLE sector.property_payment ADD CONSTRAINT rc261_notary_dates CHECK(notary_remitted_on IS NULL OR notary_received_on IS NULL OR notary_remitted_on>=notary_received_on);
-- Six targeted FK/index paths; do not generate hundreds of unmeasured indexes.
CREATE INDEX rc261_account_parent ON accounting.account(company_id,parent_id);
CREATE INDEX rc261_payment_invoice ON operations.payment_allocation(company_id,invoice_id,invoice_due_id);
CREATE INDEX rc261_payment_source ON operations.payment_allocation(company_id,payment_id);
CREATE INDEX rc261_credit_invoice ON operations.credit_allocation(company_id,invoice_id);
CREATE INDEX rc261_credit_source ON operations.credit_allocation(company_id,credit_note_id);
CREATE INDEX rc261_reconciliation_bank ON treasury.reconciliation(company_id,bank_transaction_id);

-- RC26 projection: seal explicitly after rows are written. A deferred trigger
-- on the manifest alone was insufficient if SET CONSTRAINTS forced it early.
CREATE TABLE ledger_projection.seal (
 workspace_id text NOT NULL, company_id bigint NOT NULL, revision integer NOT NULL,
 sealed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(workspace_id,revision),
 FOREIGN KEY(workspace_id,company_id,revision) REFERENCES ledger_projection.snapshot(workspace_id,company_id,revision)
);
REVOKE ALL ON ledger_projection.seal FROM PUBLIC,diavifin_ledger_projection_reader;
CREATE FUNCTION ledger_projection.rc261_check_contents(p_w text,p_c bigint,p_r integer) RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE s ledger_projection.snapshot%ROWTYPE; n bigint; m bigint; d numeric; c numeric;
BEGIN
 SELECT * INTO STRICT s FROM ledger_projection.snapshot WHERE (workspace_id,company_id,revision)=(p_w,p_c,p_r);
 SELECT count(*) INTO n FROM ledger_projection.entry WHERE (workspace_id,company_id,revision)=(p_w,p_c,p_r);
 SELECT count(*),coalesce(sum(debit),0),coalesce(sum(credit),0) INTO m,d,c FROM ledger_projection.line WHERE (workspace_id,company_id,revision)=(p_w,p_c,p_r);
 IF (n,m,d,c) IS DISTINCT FROM (s.entry_count::bigint,s.line_count::bigint,s.total_debit,s.total_credit) THEN RAISE EXCEPTION 'Projection manifest mismatch'; END IF;
 IF EXISTS(SELECT 1 FROM ledger_projection.entry e LEFT JOIN ledger_projection.line l ON (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(e.workspace_id,e.company_id,e.revision,e.source_entry_id) WHERE (e.workspace_id,e.company_id,e.revision)=(p_w,p_c,p_r) GROUP BY e.source_entry_id HAVING count(l.source_line_id)<2 OR count(DISTINCT l.account_id)<2 OR sum(l.debit)<>sum(l.credit) OR min(l.line_number)<>1 OR max(l.line_number)<>count(l.source_line_id)) THEN RAISE EXCEPTION 'Unbalanced or incomplete projected entry'; END IF;
 IF EXISTS(SELECT 1 FROM ledger_projection.entry e WHERE (e.workspace_id,e.company_id,e.revision)=(p_w,p_c,p_r) AND e.reversal_of IS NOT NULL GROUP BY e.reversal_of HAVING count(*)>1) THEN RAISE EXCEPTION 'Duplicate reversal'; END IF;
 IF EXISTS(SELECT 1 FROM ledger_projection.entry e LEFT JOIN ledger_projection.entry o ON (o.workspace_id,o.company_id,o.revision,o.source_entry_id)=(e.workspace_id,e.company_id,e.revision,e.reversal_of) WHERE (e.workspace_id,e.company_id,e.revision)=(p_w,p_c,p_r) AND e.reversal_of IS NOT NULL AND (o.source_entry_id IS NULL OR o.reversal_of IS NOT NULL OR e.accounting_date<o.accounting_date OR EXISTS(
   (SELECT l.account_id,l.debit,l.credit FROM ledger_projection.line l WHERE (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(p_w,p_c,p_r,e.source_entry_id)
    EXCEPT ALL SELECT l.account_id,l.credit,l.debit FROM ledger_projection.line l WHERE (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(p_w,p_c,p_r,o.source_entry_id))
   UNION ALL
   (SELECT l.account_id,l.credit,l.debit FROM ledger_projection.line l WHERE (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(p_w,p_c,p_r,o.source_entry_id)
    EXCEPT ALL SELECT l.account_id,l.debit,l.credit FROM ledger_projection.line l WHERE (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(p_w,p_c,p_r,e.source_entry_id))
 ))) THEN RAISE EXCEPTION 'Invalid reversal symmetry or chronology'; END IF;
END $$;
-- Existing snapshots receive a seal only after their stored contents pass.
DO $$ DECLARE s record; BEGIN
 FOR s IN SELECT workspace_id,company_id,revision FROM ledger_projection.snapshot LOOP
  PERFORM ledger_projection.rc261_check_contents(s.workspace_id,s.company_id,s.revision);
  INSERT INTO ledger_projection.seal(workspace_id,company_id,revision) VALUES(s.workspace_id,s.company_id,s.revision);
 END LOOP;
END $$;
CREATE UNIQUE INDEX rc261_unique_reversal ON ledger_projection.entry(workspace_id,revision,reversal_of) WHERE reversal_of IS NOT NULL;
CREATE FUNCTION ledger_projection.rc261_seal() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM ledger_projection.snapshot s WHERE (s.workspace_id,s.company_id,s.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision) AND s.publication_xid=pg_current_xact_id()) THEN RAISE EXCEPTION 'Seal only in publishing transaction'; END IF;
 PERFORM ledger_projection.rc261_check_contents(NEW.workspace_id,NEW.company_id,NEW.revision);
 -- IDs and redundant source codes/dates must agree at the time of sealing.
 IF EXISTS(SELECT 1 FROM ledger_projection.entry e JOIN accounting.journal j ON (j.company_id,j.id)=(e.company_id,e.journal_id) JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id) JOIN core.fiscal_year y ON (y.company_id,y.id)=(p.company_id,p.fiscal_year_id) WHERE (e.workspace_id,e.company_id,e.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision) AND (e.journal_code<>j.code OR e.fiscal_year_label<>y.label OR e.accounting_date NOT BETWEEN p.start_date AND p.end_date OR j.deleted_at IS NOT NULL)) THEN RAISE EXCEPTION 'Projection journal or period metadata mismatch'; END IF;
 IF EXISTS(SELECT 1 FROM ledger_projection.line l JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id) WHERE (l.workspace_id,l.company_id,l.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision) AND (l.account_code<>a.code OR a.deleted_at IS NOT NULL)) THEN RAISE EXCEPTION 'Projection account metadata mismatch'; END IF;
 NEW.sealed_at=clock_timestamp(); RETURN NEW;
END $$;
CREATE TRIGGER rc261_seal BEFORE INSERT ON ledger_projection.seal FOR EACH ROW EXECUTE FUNCTION ledger_projection.rc261_seal();
CREATE TRIGGER rc261_seal_immutable BEFORE UPDATE OR DELETE ON ledger_projection.seal FOR EACH ROW EXECUTE FUNCTION ledger_projection.no_mutation();
CREATE TRIGGER rc261_seal_no_truncate BEFORE TRUNCATE ON ledger_projection.seal FOR EACH STATEMENT EXECUTE FUNCTION ledger_projection.no_mutation();
CREATE OR REPLACE FUNCTION ledger_projection.verify_snapshot() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM ledger_projection.seal s WHERE (s.workspace_id,s.company_id,s.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision)) THEN RAISE EXCEPTION 'Projection requires explicit seal'; END IF;
 RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION ledger_projection.same_transaction() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM ledger_projection.snapshot s WHERE (s.workspace_id,s.company_id,s.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision) AND s.publication_xid=pg_current_xact_id()) OR EXISTS(SELECT 1 FROM ledger_projection.seal s WHERE (s.workspace_id,s.company_id,s.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision)) THEN RAISE EXCEPTION 'Snapshot is already sealed or not in publishing transaction'; END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE FUNCTION ledger_projection.stamp_publication() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 PERFORM core.rc261_lock(NEW.company_id);
 IF EXISTS(SELECT 1 FROM ledger_projection.snapshot s WHERE s.workspace_id=NEW.workspace_id AND s.revision>=NEW.revision) THEN RAISE EXCEPTION 'Stale or repeated revision'; END IF;
 NEW.publication_xid=pg_current_xact_id(); RETURN NEW;
END $$;
ALTER TABLE ledger_projection.seal ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_workspace ON ledger_projection.seal FOR SELECT TO diavifin_ledger_projection_reader USING(EXISTS(SELECT 1 FROM ledger_projection.reader_scope s WHERE s.role_name=session_user AND s.workspace_id=seal.workspace_id AND s.company_id=seal.company_id));
GRANT SELECT ON ledger_projection.seal TO diavifin_ledger_projection_reader;
REVOKE ALL ON FUNCTION ledger_projection.rc261_check_contents(text,bigint,integer),ledger_projection.rc261_seal() FROM PUBLIC,diavifin_ledger_projection_reader;
COMMIT;

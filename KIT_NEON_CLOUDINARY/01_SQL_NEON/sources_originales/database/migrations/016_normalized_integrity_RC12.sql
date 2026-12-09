-- RC12: normalized target ONLY. After foundation + 0002 + 009 + 010.
-- Run on a verified disposable clone first. One transaction; no data correction.
-- Not the SQLite/pilot migration chain. PostgreSQL execution must be verified.
BEGIN;
SET LOCAL search_path = pg_catalog, public;

-- PostgreSQL numeric accepts NaN; nonnegative checks alone do not reject it.
ALTER DOMAIN core.money_amount ADD CONSTRAINT money_finite CHECK (VALUE::text NOT IN ('NaN','Infinity','-Infinity'));
ALTER DOMAIN core.nonnegative_money ADD CONSTRAINT nonnegative_money_finite CHECK (VALUE::text NOT IN ('NaN','Infinity','-Infinity'));
ALTER DOMAIN core.quantity ADD CONSTRAINT quantity_finite CHECK (VALUE::text NOT IN ('NaN','Infinity','-Infinity'));
ALTER DOMAIN core.ratio ADD CONSTRAINT ratio_finite CHECK (VALUE::text NOT IN ('NaN','Infinity','-Infinity'));
ALTER DOMAIN core.fraction ADD CONSTRAINT fraction_finite CHECK (VALUE::text NOT IN ('NaN','Infinity','-Infinity'));
ALTER DOMAIN core.fx_rate ADD CONSTRAINT fx_rate_finite CHECK (VALUE::text NOT IN ('NaN','Infinity','-Infinity'));

-- Existing anomalies must stop installation; do not silently fix legacy rows.
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM core.period p JOIN core.fiscal_year y ON (y.company_id,y.id)=(p.company_id,p.fiscal_year_id) WHERE p.start_date<y.start_date OR p.end_date>y.end_date) THEN
   RAISE EXCEPTION 'Existing period outside fiscal year; review before migration';
 END IF;
 IF EXISTS (SELECT 1 FROM accounting.journal_entry e JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id) WHERE e.deleted_at IS NULL AND (e.accounting_date<p.start_date OR e.accounting_date>p.end_date)) THEN
   RAISE EXCEPTION 'Existing accounting date outside period; review before migration';
 END IF;
END $$;

-- Both directions: changing a fiscal year must not invalidate its periods.
CREATE FUNCTION core.guard_fiscal_year_bounds() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
BEGIN
 IF (NEW.start_date,NEW.end_date) IS DISTINCT FROM (OLD.start_date,OLD.end_date) AND EXISTS (
    SELECT 1 FROM core.period p WHERE (p.company_id,p.fiscal_year_id)=(OLD.company_id,OLD.id)
    AND (p.start_date<NEW.start_date OR p.end_date>NEW.end_date)) THEN
   RAISE EXCEPTION 'Fiscal year would exclude existing period';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER fiscal_year_bounds_guard BEFORE UPDATE OF start_date,end_date ON core.fiscal_year FOR EACH ROW EXECUTE FUNCTION core.guard_fiscal_year_bounds();

CREATE OR REPLACE FUNCTION core.check_period_bounds() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
DECLARE fy core.fiscal_year%ROWTYPE;
BEGIN
 -- Serialize competing fiscal-year boundary changes with child insertion/update.
 UPDATE core.fiscal_year SET closed=closed WHERE company_id=NEW.company_id AND id=NEW.fiscal_year_id RETURNING * INTO fy;
 IF NOT FOUND OR NEW.start_date<fy.start_date OR NEW.end_date>fy.end_date THEN RAISE EXCEPTION 'Period outside fiscal year'; END IF;
 IF TG_OP='UPDATE' THEN
   IF (NEW.company_id,NEW.fiscal_year_id,NEW.start_date,NEW.end_date) IS DISTINCT FROM (OLD.company_id,OLD.fiscal_year_id,OLD.start_date,OLD.end_date) THEN
     IF EXISTS (SELECT 1 FROM accounting.journal_entry e WHERE (e.company_id,e.period_id)=(OLD.company_id,OLD.id) AND e.deleted_at IS NULL AND (e.posting_state IN ('posted','reversed') OR e.accounting_date<NEW.start_date OR e.accounting_date>NEW.end_date)) OR
        EXISTS (SELECT 1 FROM accounting.balance_snapshot s WHERE (s.company_id,s.period_id)=(OLD.company_id,OLD.id) AND s.status='approved') OR
        EXISTS (SELECT 1 FROM accounting.statement_snapshot s WHERE (s.company_id,s.period_id)=(OLD.company_id,OLD.id) AND s.status='approved') THEN
       RAISE EXCEPTION 'Period boundaries locked by accounting data';
     END IF;
   END IF;
 END IF;
 RETURN NEW;
END $$;

-- Extend posting guard to DELETE and forbid direct reversed rows. No automatic
-- reversal implemented: create a distinct correcting entry in an open period.
CREATE OR REPLACE FUNCTION accounting.check_posting() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
DECLARE line_count bigint; difference numeric; invalid_count bigint; start_on date; end_on date; period_closed boolean; year_closed boolean; fy_id bigint;
BEGIN
 IF TG_OP IN ('UPDATE','DELETE') THEN
   IF OLD.posting_state IN ('posted','reversed') THEN RAISE EXCEPTION 'Posted entry is immutable; post a correcting entry'; END IF;
 END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;
 -- Write the unchanged period flag to serialize with concurrent period/year changes.
 -- Its period_bounds trigger also takes a write lock on the fiscal year.
 UPDATE core.period SET closed=closed WHERE (company_id,id)=(NEW.company_id,NEW.period_id)
 RETURNING start_date,end_date,closed,fiscal_year_id INTO start_on,end_on,period_closed,fy_id;
 IF NOT FOUND OR NEW.accounting_date<start_on OR NEW.accounting_date>end_on THEN RAISE EXCEPTION 'Accounting date outside period'; END IF;
 SELECT closed INTO year_closed FROM core.fiscal_year WHERE (company_id,id)=(NEW.company_id,fy_id);
 IF NEW.posting_state='reversed' THEN RAISE EXCEPTION 'Direct reversed state is not supported'; END IF;
 IF NEW.posting_state='posted' THEN
   IF period_closed OR year_closed OR NEW.deleted_at IS NOT NULL THEN RAISE EXCEPTION 'Posting requires an open period and an active entry'; END IF;
   SELECT count(*),COALESCE(sum(debit-credit),0),count(*) FILTER(WHERE validation_status<>'validated')
    INTO line_count,difference,invalid_count FROM accounting.journal_line WHERE company_id=NEW.company_id AND entry_id=NEW.id AND deleted_at IS NULL;
   IF line_count<2 OR difference<>0 OR invalid_count<>0 OR NEW.validation_status<>'validated' THEN RAISE EXCEPTION 'Posting requires validated and balanced lines'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER check_posting_delete BEFORE DELETE ON accounting.journal_entry FOR EACH ROW EXECUTE FUNCTION accounting.check_posting();

-- An approval must serialize with changes to the period boundaries. Do not
-- prohibit approval after accounting closure (financial closing workflow differs).
CREATE FUNCTION accounting.lock_period_on_approval() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
BEGIN
 IF NEW.status='approved' THEN
   UPDATE core.period SET closed=closed WHERE (company_id,id)=(NEW.company_id,NEW.period_id);
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER lock_period_on_approval BEFORE INSERT OR UPDATE ON accounting.balance_snapshot FOR EACH ROW EXECUTE FUNCTION accounting.lock_period_on_approval();
CREATE TRIGGER lock_period_on_approval BEFORE INSERT OR UPDATE ON accounting.statement_snapshot FOR EACH ROW EXECUTE FUNCTION accounting.lock_period_on_approval();

-- Prevent a mapping already used by an official basis from being edited later.
-- Registry survives reselection/deletion of that basis. Current rules copied
-- as-is; this is not certification of their accounting classification.
CREATE TABLE accounting.mapping_release (
 company_id bigint NOT NULL REFERENCES core.company(id),
 mapping_version integer NOT NULL CHECK(mapping_version>0),
 frozen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,mapping_version)
);
INSERT INTO accounting.mapping_release(company_id,mapping_version)
 SELECT DISTINCT company_id,mapping_version FROM accounting.analysis_basis WHERE balance_snapshot_id IS NOT NULL AND mapping_version IS NOT NULL;
CREATE FUNCTION accounting.reject_mapping_release_change() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
BEGIN RAISE EXCEPTION 'Mapping release is immutable'; END $$;
CREATE TRIGGER mapping_release_immutable BEFORE UPDATE OR DELETE ON accounting.mapping_release FOR EACH ROW EXECUTE FUNCTION accounting.reject_mapping_release_change();
CREATE FUNCTION accounting.freeze_mapping_on_basis() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
BEGIN
 IF NEW.balance_snapshot_id IS NOT NULL AND NEW.mapping_version IS NOT NULL THEN
   -- Same company lock as mapping edits; prevents new rule in a frozen version.
   UPDATE core.company SET active=active WHERE id=NEW.company_id;
   INSERT INTO accounting.mapping_release(company_id,mapping_version) VALUES(NEW.company_id,NEW.mapping_version) ON CONFLICT DO NOTHING;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER freeze_mapping_on_basis BEFORE INSERT OR UPDATE ON accounting.analysis_basis FOR EACH ROW EXECUTE FUNCTION accounting.freeze_mapping_on_basis();
CREATE FUNCTION accounting.guard_mapping_rule() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
BEGIN
 -- Keep context immutable on UPDATE; copies/new versions use INSERT.
 IF TG_OP='UPDATE' THEN
   IF (NEW.company_id,NEW.mapping_version) IS DISTINCT FROM (OLD.company_id,OLD.mapping_version) THEN RAISE EXCEPTION 'Create a new mapping rule in a new version'; END IF;
 END IF;
 IF TG_OP<>'INSERT' THEN
   UPDATE core.company SET active=active WHERE id=OLD.company_id;
   IF EXISTS (SELECT 1 FROM accounting.mapping_release r WHERE (r.company_id,r.mapping_version)=(OLD.company_id,OLD.mapping_version)) THEN RAISE EXCEPTION 'Mapping version used by financial analysis is frozen'; END IF;
 END IF;
 IF TG_OP<>'DELETE' THEN
   UPDATE core.company SET active=active WHERE id=NEW.company_id;
   IF EXISTS (SELECT 1 FROM accounting.mapping_release r WHERE (r.company_id,r.mapping_version)=(NEW.company_id,NEW.mapping_version)) THEN RAISE EXCEPTION 'Mapping version used by financial analysis is frozen'; END IF;
   RETURN NEW;
 END IF;
 RETURN OLD;
END $$;
CREATE TRIGGER guard_mapping_rule BEFORE INSERT OR UPDATE OR DELETE ON accounting.mapping_rule FOR EACH ROW EXECUTE FUNCTION accounting.guard_mapping_rule();

-- Effective-date, selected-balance control. Account nature is a declared
-- classification, not inferred from CGNC prefixes. Other -> manual review.
-- A P&L account with zero closing balance may still have nonzero movements.
CREATE VIEW accounting.v_mapping_basis_control AS
WITH scoped AS (
 SELECT b.company_id,b.period_id,b.balance_snapshot_id,b.mapping_version,p.end_date,l.account_id,a.code,a.name,a.nature,
  CASE WHEN a.nature IN ('income','expense') THEN 'income_statement' WHEN a.nature IN ('asset','liability','equity') THEN 'balance_sheet' ELSE NULL END AS expected_statement,
  CASE WHEN a.nature IN ('income','expense') THEN l.movement_debit-l.movement_credit WHEN a.nature IN ('asset','liability','equity') THEN l.closing_debit-l.closing_credit ELSE NULL END AS basis_amount,
  l.closing_debit-l.closing_credit AS net_closing,l.movement_debit-l.movement_credit AS net_movement
 FROM accounting.analysis_basis b JOIN core.period p ON (p.company_id,p.id)=(b.company_id,b.period_id)
 JOIN accounting.balance_line l ON (l.company_id,l.snapshot_id)=(b.company_id,b.balance_snapshot_id)
 JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id)
 WHERE l.deleted_at IS NULL AND l.validation_status='validated'
)
SELECT s.*,m.rule_count,m.allocated_ratio,
 CASE WHEN expected_statement IS NULL THEN 'manual_review'
      WHEN basis_amount=0 THEN 'zero_net_basis'
      WHEN m.rule_count=0 THEN 'unmapped'
      WHEN m.allocated_ratio<>1 THEN 'allocation_error'
      ELSE 'mapped' END AS control_status
FROM scoped s LEFT JOIN LATERAL (
 SELECT count(*) AS rule_count,sum(r.allocation_ratio) AS allocated_ratio FROM accounting.mapping_rule r
 WHERE (r.company_id,r.account_id,r.mapping_version,r.statement_type)=(s.company_id,s.account_id,s.mapping_version,s.expected_statement)
 AND r.validation_status='validated' AND r.deleted_at IS NULL AND r.valid_from<=s.end_date AND (r.valid_until IS NULL OR r.valid_until>=s.end_date)
) m ON true;

-- Focused indexes for frequent financial joins and FK lookups. The full
-- candidate inventory remains a review list, not an automatic index dump.
CREATE INDEX rc12_balance_account ON accounting.balance_line(company_id,account_id);
CREATE INDEX rc12_journal_account ON accounting.journal_line(company_id,account_id);
CREATE INDEX rc12_journal_period ON accounting.journal_entry(company_id,period_id);
CREATE INDEX rc12_basis_balance ON accounting.analysis_basis(company_id,period_id,balance_snapshot_id);
CREATE INDEX rc12_basis_statement ON accounting.analysis_basis(company_id,period_id,statement_snapshot_id);
CREATE INDEX rc12_balance_document ON accounting.balance_line(company_id,source_document_id);
CREATE INDEX rc12_statement_document ON accounting.statement_line(company_id,source_document_id);
CREATE INDEX rc12_invoice_contract ON operations.invoice(company_id,contract_id);
CREATE INDEX rc12_invoice_item ON operations.invoice_line(company_id,item_id);
CREATE INDEX rc12_invoice_account ON operations.invoice_line(company_id,account_id);
CREATE INDEX rc12_bank_party ON treasury.bank_transaction(company_id,party_id);
CREATE INDEX rc12_allocation_due ON operations.payment_allocation(company_id,invoice_due_id);
CREATE INDEX rc12_task_period ON workflow.task(company_id,period_id);
CREATE INDEX rc12_task_mission ON workflow.task(company_id,fiscal_year_id,mission_id);
CREATE INDEX rc12_task_assignee ON workflow.task(assigned_to);
COMMIT;

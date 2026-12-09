-- RC32.1D: explicit analytic IDs in the immutable, non-official ledger projection.
-- Apply only after 020. Existing sealed snapshots retain NULL assignments.
BEGIN;
ALTER TABLE ledger_projection.line ADD COLUMN project_id bigint;
ALTER TABLE ledger_projection.line ADD COLUMN cost_center_id bigint;
ALTER TABLE ledger_projection.line ADD COLUMN establishment_id bigint;
ALTER TABLE ledger_projection.line ADD CONSTRAINT rc321d_project_fk FOREIGN KEY (company_id,project_id) REFERENCES core.project(company_id,id);
ALTER TABLE ledger_projection.line ADD CONSTRAINT rc321d_cost_center_fk FOREIGN KEY (company_id,cost_center_id) REFERENCES core.cost_center(company_id,id);
ALTER TABLE ledger_projection.line ADD CONSTRAINT rc321d_establishment_fk FOREIGN KEY (company_id,establishment_id) REFERENCES core.establishment(company_id,id);
CREATE FUNCTION ledger_projection.rc321d_check_reversal_axes() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF EXISTS(SELECT 1 FROM ledger_projection.entry e
   WHERE (e.workspace_id,e.company_id,e.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision) AND e.reversal_of IS NOT NULL AND EXISTS(
   (SELECT account_id,project_id,cost_center_id,establishment_id,debit,credit FROM ledger_projection.line l WHERE (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(e.workspace_id,e.company_id,e.revision,e.source_entry_id)
    EXCEPT ALL SELECT account_id,project_id,cost_center_id,establishment_id,credit,debit FROM ledger_projection.line l WHERE (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(e.workspace_id,e.company_id,e.revision,e.reversal_of))
   UNION ALL
   (SELECT account_id,project_id,cost_center_id,establishment_id,credit,debit FROM ledger_projection.line l WHERE (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(e.workspace_id,e.company_id,e.revision,e.reversal_of)
    EXCEPT ALL SELECT account_id,project_id,cost_center_id,establishment_id,debit,credit FROM ledger_projection.line l WHERE (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(e.workspace_id,e.company_id,e.revision,e.source_entry_id))
 )) THEN RAISE EXCEPTION 'Invalid analytic reversal symmetry'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER rc321d_seal_axes BEFORE INSERT ON ledger_projection.seal FOR EACH ROW EXECUTE FUNCTION ledger_projection.rc321d_check_reversal_axes();
REVOKE ALL ON FUNCTION ledger_projection.rc321d_check_reversal_axes() FROM PUBLIC,diavifin_ledger_projection_reader;
COMMIT;

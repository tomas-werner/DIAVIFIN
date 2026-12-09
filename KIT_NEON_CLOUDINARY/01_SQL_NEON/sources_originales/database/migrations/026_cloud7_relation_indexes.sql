-- Cloud7: targeted FK support indexes. Synthetic normalized recipe only.
-- Full (non-partial) btree indexes: no data or constraint changes.
-- Production rollout requires workload EXPLAIN, write-cost review and a separate migration plan.
BEGIN;
SET LOCAL search_path=pg_catalog;
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
    OR to_regclass('cloud4.submission') IS NULL
    OR to_regclass('public.pilot_records') IS NOT NULL
    OR EXISTS(SELECT 1 FROM core.organization) THEN
  RAISE EXCEPTION 'Cloud7 requires the empty dedicated normalized Cloud4 recipe';
 END IF;
END $$;
CREATE INDEX c7_company_access_organization_id_company_id ON core.company_access (organization_id, company_id);
CREATE INDEX c7_company_access_organization_id_user_id_role_code ON core.company_access (organization_id, user_id, role_code);
CREATE INDEX c7_journal_entry_company_id_source_document_id ON accounting.journal_entry (company_id, source_document_id);
CREATE INDEX c7_journal_line_company_id_source_document_id ON accounting.journal_line (company_id, source_document_id);
CREATE INDEX c7_journal_line_company_id_project_id ON accounting.journal_line (company_id, project_id);
CREATE INDEX c7_journal_line_company_id_cost_center_id ON accounting.journal_line (company_id, cost_center_id);
CREATE INDEX c7_journal_line_company_id_establishment_id ON accounting.journal_line (company_id, establishment_id);
CREATE INDEX c7_invoice_company_id_source_document_id ON operations.invoice (company_id, source_document_id);
CREATE INDEX c7_invoice_company_id_original_invoice_id ON operations.invoice (company_id, original_invoice_id);
CREATE INDEX c7_invoice_company_id_project_id ON operations.invoice (company_id, project_id);
CREATE INDEX c7_invoice_company_id_cost_center_id ON operations.invoice (company_id, cost_center_id);
CREATE INDEX c7_invoice_line_company_id_source_document_id ON operations.invoice_line (company_id, source_document_id);
CREATE INDEX c7_invoice_line_company_id_project_id ON operations.invoice_line (company_id, project_id);
CREATE INDEX c7_invoice_line_company_id_cost_center_id ON operations.invoice_line (company_id, cost_center_id);
CREATE INDEX c7_bank_statement_company_id_source_document_id ON treasury.bank_statement (company_id, source_document_id);
CREATE INDEX c7_bank_statement_company_id_period_id ON treasury.bank_statement (company_id, period_id);
CREATE INDEX c7_bank_transaction_company_id_source_document_id ON treasury.bank_transaction (company_id, source_document_id);
CREATE INDEX c7_payment_company_id_source_document_id ON treasury.payment (company_id, source_document_id);
CREATE INDEX c7_payment_company_id_period_id ON treasury.payment (company_id, period_id);
CREATE INDEX c7_payment_company_id_bank_account_id ON treasury.payment (company_id, bank_account_id);
CREATE INDEX c7_payment_company_id_cash_account_id ON treasury.payment (company_id, cash_account_id);
CREATE INDEX c7_payment_company_id_bank_transaction_id ON treasury.payment (company_id, bank_transaction_id);
CREATE INDEX c7_budget_line_company_id_source_document_id ON planning.budget_line (company_id, source_document_id);
CREATE INDEX c7_budget_line_company_id_period_id ON planning.budget_line (company_id, period_id);
CREATE INDEX c7_budget_line_company_id_account_id ON planning.budget_line (company_id, account_id);
CREATE INDEX c7_budget_line_company_id_cost_center_id ON planning.budget_line (company_id, cost_center_id);
CREATE INDEX c7_budget_line_company_id_project_id ON planning.budget_line (company_id, project_id);
CREATE INDEX c7_entry_company_id_journal_id ON ledger_projection.entry (company_id, journal_id);
CREATE INDEX c7_entry_company_id_period_id ON ledger_projection.entry (company_id, period_id);
CREATE INDEX c7_entry_workspace_id_company_id_revision_reversal_of ON ledger_projection.entry (workspace_id, company_id, revision, reversal_of);
CREATE INDEX c7_line_workspace_id_company_id_revision_source_entry_id ON ledger_projection.line (workspace_id, company_id, revision, source_entry_id);
CREATE INDEX c7_line_company_id_account_id ON ledger_projection.line (company_id, account_id);
CREATE INDEX c7_line_company_id_project_id ON ledger_projection.line (company_id, project_id);
CREATE INDEX c7_line_company_id_cost_center_id ON ledger_projection.line (company_id, cost_center_id);
CREATE INDEX c7_line_company_id_establishment_id ON ledger_projection.line (company_id, establishment_id);
CREATE INDEX c7_submission_company_id_entry_id ON cloud4.submission (company_id, entry_id);
COMMIT;

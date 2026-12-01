-- Execute only against the synthetic Cloud4/7 normalized recipe.
BEGIN READ ONLY;
SET LOCAL search_path=pg_catalog;
DO $$
DECLARE expected record; found_index boolean;
BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$' THEN
  RAISE EXCEPTION 'Cloud7 synthetic recipe database required';
 END IF;
 FOR expected IN SELECT * FROM (VALUES
  ('c7_company_access_organization_id_company_id','core.company_access',ARRAY['organization_id','company_id']::text[]),
  ('c7_company_access_organization_id_user_id_role_code','core.company_access',ARRAY['organization_id','user_id','role_code']::text[]),
  ('c7_journal_entry_company_id_source_document_id','accounting.journal_entry',ARRAY['company_id','source_document_id']::text[]),
  ('c7_journal_line_company_id_source_document_id','accounting.journal_line',ARRAY['company_id','source_document_id']::text[]),
  ('c7_journal_line_company_id_project_id','accounting.journal_line',ARRAY['company_id','project_id']::text[]),
  ('c7_journal_line_company_id_cost_center_id','accounting.journal_line',ARRAY['company_id','cost_center_id']::text[]),
  ('c7_journal_line_company_id_establishment_id','accounting.journal_line',ARRAY['company_id','establishment_id']::text[]),
  ('c7_invoice_company_id_source_document_id','operations.invoice',ARRAY['company_id','source_document_id']::text[]),
  ('c7_invoice_company_id_original_invoice_id','operations.invoice',ARRAY['company_id','original_invoice_id']::text[]),
  ('c7_invoice_company_id_project_id','operations.invoice',ARRAY['company_id','project_id']::text[]),
  ('c7_invoice_company_id_cost_center_id','operations.invoice',ARRAY['company_id','cost_center_id']::text[]),
  ('c7_invoice_line_company_id_source_document_id','operations.invoice_line',ARRAY['company_id','source_document_id']::text[]),
  ('c7_invoice_line_company_id_project_id','operations.invoice_line',ARRAY['company_id','project_id']::text[]),
  ('c7_invoice_line_company_id_cost_center_id','operations.invoice_line',ARRAY['company_id','cost_center_id']::text[]),
  ('c7_bank_statement_company_id_source_document_id','treasury.bank_statement',ARRAY['company_id','source_document_id']::text[]),
  ('c7_bank_statement_company_id_period_id','treasury.bank_statement',ARRAY['company_id','period_id']::text[]),
  ('c7_bank_transaction_company_id_source_document_id','treasury.bank_transaction',ARRAY['company_id','source_document_id']::text[]),
  ('c7_payment_company_id_source_document_id','treasury.payment',ARRAY['company_id','source_document_id']::text[]),
  ('c7_payment_company_id_period_id','treasury.payment',ARRAY['company_id','period_id']::text[]),
  ('c7_payment_company_id_bank_account_id','treasury.payment',ARRAY['company_id','bank_account_id']::text[]),
  ('c7_payment_company_id_cash_account_id','treasury.payment',ARRAY['company_id','cash_account_id']::text[]),
  ('c7_payment_company_id_bank_transaction_id','treasury.payment',ARRAY['company_id','bank_transaction_id']::text[]),
  ('c7_budget_line_company_id_source_document_id','planning.budget_line',ARRAY['company_id','source_document_id']::text[]),
  ('c7_budget_line_company_id_period_id','planning.budget_line',ARRAY['company_id','period_id']::text[]),
  ('c7_budget_line_company_id_account_id','planning.budget_line',ARRAY['company_id','account_id']::text[]),
  ('c7_budget_line_company_id_cost_center_id','planning.budget_line',ARRAY['company_id','cost_center_id']::text[]),
  ('c7_budget_line_company_id_project_id','planning.budget_line',ARRAY['company_id','project_id']::text[]),
  ('c7_entry_company_id_journal_id','ledger_projection.entry',ARRAY['company_id','journal_id']::text[]),
  ('c7_entry_company_id_period_id','ledger_projection.entry',ARRAY['company_id','period_id']::text[]),
  ('c7_entry_workspace_id_company_id_revision_reversal_of','ledger_projection.entry',ARRAY['workspace_id','company_id','revision','reversal_of']::text[]),
  ('c7_line_workspace_id_company_id_revision_source_entry_id','ledger_projection.line',ARRAY['workspace_id','company_id','revision','source_entry_id']::text[]),
  ('c7_line_company_id_account_id','ledger_projection.line',ARRAY['company_id','account_id']::text[]),
  ('c7_line_company_id_project_id','ledger_projection.line',ARRAY['company_id','project_id']::text[]),
  ('c7_line_company_id_cost_center_id','ledger_projection.line',ARRAY['company_id','cost_center_id']::text[]),
  ('c7_line_company_id_establishment_id','ledger_projection.line',ARRAY['company_id','establishment_id']::text[]),
  ('c7_submission_company_id_entry_id','cloud4.submission',ARRAY['company_id','entry_id']::text[])
 ) AS v(index_name,table_name,columns) LOOP
  SELECT EXISTS (
   SELECT 1 FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
    JOIN pg_am am ON am.oid=idx.relam
   WHERE i.indrelid=to_regclass(expected.table_name) AND idx.relname=expected.index_name
    AND am.amname='btree' AND i.indisvalid AND i.indisready AND i.indislive
    AND i.indpred IS NULL AND i.indexprs IS NULL
    AND i.indnkeyatts=cardinality(expected.columns)
    AND (SELECT array_agg(a.attname::text ORDER BY k.ord)
         FROM unnest(i.indkey::smallint[]) WITH ORDINALITY AS k(attnum,ord)
         JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.attnum
         WHERE k.ord<=i.indnkeyatts)=expected.columns
  ) INTO found_index;
  IF NOT found_index THEN RAISE EXCEPTION 'Cloud7 invalid/missing index %',expected.index_name; END IF;
 END LOOP;
 -- Every FK in the normalized app schemas must be validated.
 IF EXISTS (SELECT 1 FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid
   JOIN pg_namespace n ON n.oid=t.relnamespace
   WHERE c.contype='f' AND n.nspname IN ('accounting','audit','cloud4','configuration','core','documents','imports','ledger_projection','legal','operations','planning','reference','reporting','risk','sector','strategy','tax','treasury','valuation','workflow')
    AND NOT c.convalidated) THEN RAISE EXCEPTION 'Cloud7 unvalidated foreign key'; END IF;
 -- The declared keys use matching simple PostgreSQL base types.
 IF EXISTS (SELECT 1 FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid
   JOIN pg_namespace n ON n.oid=t.relnamespace
   CROSS JOIN LATERAL unnest(c.conkey,c.confkey) AS pair(src,dst)
   JOIN pg_attribute sa ON sa.attrelid=c.conrelid AND sa.attnum=pair.src
   JOIN pg_attribute ta ON ta.attrelid=c.confrelid AND ta.attnum=pair.dst
   WHERE c.contype='f' AND n.nspname IN ('accounting','audit','cloud4','configuration','core','documents','imports','ledger_projection','legal','operations','planning','reference','reporting','risk','sector','strategy','tax','treasury','valuation','workflow')
    AND sa.atttypid<>ta.atttypid) THEN RAISE EXCEPTION 'Cloud7 FK base type mismatch'; END IF;
 -- Where both sides have a company_id, it must be the paired tenant key.
 IF EXISTS (SELECT 1 FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid
   JOIN pg_namespace n ON n.oid=t.relnamespace
   JOIN pg_attribute sa ON sa.attrelid=c.conrelid AND sa.attname='company_id' AND NOT sa.attisdropped
   JOIN pg_attribute ta ON ta.attrelid=c.confrelid AND ta.attname='company_id' AND NOT ta.attisdropped
   WHERE c.contype='f' AND n.nspname IN ('accounting','audit','cloud4','configuration','core','documents','imports','ledger_projection','legal','operations','planning','reference','reporting','risk','sector','strategy','tax','treasury','valuation','workflow')
    AND NOT EXISTS (SELECT 1 FROM unnest(c.conkey,c.confkey) AS pair(src,dst)
     WHERE pair.src=sa.attnum AND pair.dst=ta.attnum)) THEN RAISE EXCEPTION 'Cloud7 unpaired tenant key'; END IF;
END $$;
ROLLBACK;

-- RC03.1: diagnostic preparatoire, branche de recette Neon uniquement.
-- Ne calcule pas un cout de revient; ne cree ni politique ni droit.
-- Resultats limites par le role courant et les politiques RLS.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=pg_catalog;
WITH ledger AS (
 SELECT e.company_id,e.period_id,e.id AS entry_id,e.source_document_id,j.journal_type,
        l.id AS line_id,l.project_id,l.cost_center_id,l.debit,l.credit,a.code,a.account_class,
        (a.account_class='2' OR (a.account_class='3' AND a.code LIKE '31%')) AS capital_candidate
 FROM accounting.journal_entry e
 JOIN accounting.journal j ON (j.company_id,j.id)=(e.company_id,e.journal_id)
 JOIN accounting.journal_line l ON (l.company_id,l.entry_id)=(e.company_id,e.id)
 JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id)
 WHERE e.deleted_at IS NULL AND e.posting_state='posted' AND e.validation_status='validated'
 AND l.deleted_at IS NULL AND l.validation_status='validated'
 AND j.journal_type NOT IN ('opening','closing','result_closing','year_end_closing','result_transfer','result_allocation')
), entry_flags AS (
 SELECT company_id,entry_id,bool_or(capital_candidate) AS has_capital,
 bool_or(account_class='6') AS has_expense,
 count(*) FILTER(WHERE capital_candidate AND debit>0) AS capital_debits
 FROM ledger GROUP BY company_id,entry_id
), docs AS (
 SELECT company_id,source_document_id,count(*) AS entries
 FROM accounting.journal_entry WHERE source_document_id IS NOT NULL AND deleted_at IS NULL
 AND posting_state='posted' AND validation_status='validated' GROUP BY company_id,source_document_id
), programs AS (
 SELECT p.company_id,p.id,p.planned_units,count(u.id) FILTER(WHERE u.validation_status='validated' AND u.deleted_at IS NULL AND u.state<>'cancelled') AS eligible_units,
 count(u.id) FILTER(WHERE u.validation_status='validated' AND u.deleted_at IS NULL AND u.state<>'cancelled' AND (u.surface_m2 IS NULL OR u.surface_m2<=0)) AS invalid_surfaces
 FROM sector.property_program p LEFT JOIN sector.property_unit u ON (u.company_id,u.program_id)=(p.company_id,p.id)
 WHERE p.validation_status='validated' AND p.deleted_at IS NULL GROUP BY p.company_id,p.id,p.planned_units
)
SELECT 'class6_posted_visible' AS diagnostic,count(*) AS row_count FROM ledger WHERE account_class='6'
UNION ALL SELECT 'class6_without_project',count(*) FROM ledger WHERE account_class='6' AND project_id IS NULL
UNION ALL SELECT 'class6_without_cost_center',count(*) FROM ledger WHERE account_class='6' AND cost_center_id IS NULL
UNION ALL SELECT 'capital_stock_candidate_lines',count(*) FROM ledger WHERE capital_candidate
UNION ALL SELECT 'mixed_expense_and_capital_entries_to_review',count(*) FROM entry_flags WHERE has_capital AND has_expense
UNION ALL SELECT 'purchase_capital_debits_missing_document',count(*) FROM ledger WHERE capital_candidate AND debit>0 AND journal_type='purchase' AND source_document_id IS NULL
UNION ALL SELECT 'purchase_capital_debits_shared_document',count(*) FROM ledger l JOIN docs d ON (d.company_id,d.source_document_id)=(l.company_id,l.source_document_id) WHERE l.capital_candidate AND l.debit>0 AND l.journal_type='purchase' AND d.entries>1
UNION ALL SELECT 'candidate_purchase_capital_debits',count(*) FROM ledger l JOIN entry_flags f ON (f.company_id,f.entry_id)=(l.company_id,l.entry_id) WHERE l.capital_candidate AND l.debit>0 AND l.journal_type='purchase' AND l.source_document_id IS NOT NULL AND NOT f.has_expense
UNION ALL SELECT 'validated_property_programs',count(*) FROM programs
UNION ALL SELECT 'programs_planned_count_missing_or_mismatch',count(*) FROM programs WHERE planned_units IS DISTINCT FROM eligible_units
UNION ALL SELECT 'programs_without_eligible_units',count(*) FROM programs WHERE eligible_units=0
UNION ALL SELECT 'eligible_units_missing_positive_surface',coalesce(sum(invalid_surfaces),0)::bigint FROM programs;
ROLLBACK;

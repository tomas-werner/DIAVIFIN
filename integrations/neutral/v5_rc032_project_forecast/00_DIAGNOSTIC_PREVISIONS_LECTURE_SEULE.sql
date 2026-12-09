-- RC03.2: diagnostic preparatoire; branche Neon de recette, role autorise.
-- Ne calcule pas le cout a terminaison ni les engagements signes. Aucun droit,
-- aucune migration et aucune extrapolation des situations de travaux.
-- Les montants HT/TTC des contrats et la signature ne sont pas prouvables ici.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=pg_catalog;
WITH contracts AS (
 SELECT c.company_id,c.id,c.project_id,c.start_date,c.end_date,c.amount,c.currency_code,c.source_document_id
 FROM operations.contract c
 WHERE c.contract_type='purchase' AND c.validation_status='validated' AND c.deleted_at IS NULL
), invoices AS (
 SELECT i.company_id,i.id,i.contract_id,i.project_id,i.invoice_date,i.invoice_kind,i.currency_code
 FROM operations.invoice i
 WHERE i.direction='purchase' AND i.validation_status='validated' AND i.deleted_at IS NULL
), line_totals AS (
 SELECT i.company_id,i.id,count(l.id) AS line_count,
 count(l.id) FILTER(WHERE l.net_amount IS NULL) AS missing_net,
 sum(CASE WHEN i.invoice_kind='credit_note' THEN -l.net_amount ELSE l.net_amount END) AS candidate_net_ht
 FROM invoices i LEFT JOIN operations.invoice_line l
 ON (l.company_id,l.invoice_id)=(i.company_id,i.id) AND l.deleted_at IS NULL AND l.validation_status='validated'
 GROUP BY i.company_id,i.id
), programs AS (
 SELECT p.company_id,p.id,p.project_id,p.planned_units,count(u.id) FILTER(WHERE u.validation_status='validated' AND u.deleted_at IS NULL AND u.state<>'cancelled') AS eligible_units
 FROM sector.property_program p LEFT JOIN sector.property_unit u ON (u.company_id,u.program_id)=(p.company_id,p.id)
 WHERE p.validation_status='validated' AND p.deleted_at IS NULL GROUP BY p.company_id,p.id,p.project_id,p.planned_units
)
SELECT 'purchase_contracts_visible' AS diagnostic,count(*) AS row_count FROM contracts
UNION ALL SELECT 'purchase_contracts_without_amount',count(*) FROM contracts WHERE amount IS NULL
UNION ALL SELECT 'purchase_contracts_without_project',count(*) FROM contracts WHERE project_id IS NULL
UNION ALL SELECT 'purchase_contracts_without_document',count(*) FROM contracts WHERE source_document_id IS NULL
UNION ALL SELECT 'purchase_contracts_non_mad',count(*) FROM contracts WHERE currency_code IS DISTINCT FROM 'MAD'
UNION ALL SELECT 'purchase_contracts_invalid_dates',count(*) FROM contracts WHERE start_date IS NULL OR end_date<start_date
UNION ALL SELECT 'purchase_invoices_visible',count(*) FROM invoices
UNION ALL SELECT 'purchase_invoices_without_contract',count(*) FROM invoices WHERE contract_id IS NULL
UNION ALL SELECT 'purchase_invoices_missing_eligible_contract',count(*) FROM invoices i LEFT JOIN contracts c ON (c.company_id,c.id)=(i.company_id,i.contract_id) WHERE i.contract_id IS NOT NULL AND c.id IS NULL
UNION ALL SELECT 'purchase_invoices_project_mismatch',count(*) FROM invoices i JOIN contracts c ON (c.company_id,c.id)=(i.company_id,i.contract_id) WHERE i.project_id IS NOT NULL AND i.project_id IS DISTINCT FROM c.project_id
UNION ALL SELECT 'purchase_invoices_before_contract',count(*) FROM invoices i JOIN contracts c ON (c.company_id,c.id)=(i.company_id,i.contract_id) WHERE i.invoice_date<c.start_date
UNION ALL SELECT 'purchase_invoices_unknown_kind',count(*) FROM invoices WHERE invoice_kind IS NULL OR invoice_kind NOT IN ('invoice','credit_note')
UNION ALL SELECT 'purchase_invoices_non_mad',count(*) FROM invoices WHERE currency_code IS DISTINCT FROM 'MAD'
UNION ALL SELECT 'purchase_invoices_missing_validated_lines',count(*) FROM line_totals WHERE line_count=0 OR missing_net>0
UNION ALL SELECT 'purchase_invoice_negative_candidate_net_ht',count(*) FROM line_totals l JOIN invoices i ON (i.company_id,i.id)=(l.company_id,l.id) WHERE i.invoice_kind='invoice' AND candidate_net_ht<0
UNION ALL SELECT 'validated_property_programs',count(*) FROM programs
UNION ALL SELECT 'programs_planned_count_missing_or_mismatch',count(*) FROM programs WHERE planned_units IS DISTINCT FROM eligible_units;
ROLLBACK;

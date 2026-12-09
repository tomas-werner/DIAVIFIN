-- RC03.3 diagnostic only. Run on a Neon acceptance branch with a scoped role.
-- Current records, not historical recognition or stock valuation. No writes.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=pg_catalog;
WITH units AS (
 SELECT u.company_id,u.id,u.state,u.program_id,p.project_id,u.surface_m2
 FROM sector.property_unit u JOIN sector.property_program p
 ON (p.company_id,p.id)=(u.company_id,u.program_id)
 WHERE u.validation_status='validated' AND u.deleted_at IS NULL
 AND p.validation_status='validated' AND p.deleted_at IS NULL
), sales AS (
 SELECT s.company_id,s.id,s.unit_id,s.buyer_party_id,s.contract_id,s.invoice_id,s.final_deed_on,s.source_document_id,s.state
 FROM sector.property_sale s WHERE s.validation_status='validated' AND s.deleted_at IS NULL AND s.state<>'cancelled'
), completed AS (SELECT * FROM sales WHERE state='completed'),
 reused_invoices AS (SELECT company_id,invoice_id FROM sales WHERE invoice_id IS NOT NULL GROUP BY company_id,invoice_id HAVING count(*)>1),
 reused_units AS (SELECT company_id,unit_id FROM sales GROUP BY company_id,unit_id HAVING count(*)>1),
 ledger AS (
 SELECT l.company_id,l.id,l.project_id,a.code
 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
 JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id)
 JOIN accounting.journal j ON (j.company_id,j.id)=(e.company_id,e.journal_id)
 WHERE l.validation_status='validated' AND l.deleted_at IS NULL AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL
 AND j.journal_type NOT IN ('opening','closing','result_closing','year_end_closing','result_transfer','result_allocation')
)
SELECT 'eligible_property_units' AS diagnostic,count(*) AS row_count FROM units WHERE state<>'cancelled'
UNION ALL SELECT 'units_without_positive_surface',count(*) FROM units WHERE state<>'cancelled' AND (surface_m2 IS NULL OR surface_m2<=0)
UNION ALL SELECT 'completed_sales',count(*) FROM completed
UNION ALL SELECT 'completed_sales_without_deed_or_document',count(*) FROM completed WHERE final_deed_on IS NULL OR source_document_id IS NULL
UNION ALL SELECT 'completed_sales_without_invoice',count(*) FROM completed WHERE invoice_id IS NULL
UNION ALL SELECT 'multiple_active_sales_per_unit',count(*) FROM reused_units
UNION ALL SELECT 'invoices_shared_by_sales',count(*) FROM reused_invoices
UNION ALL SELECT 'completed_sale_without_sold_unit',count(*) FROM completed s LEFT JOIN units u ON (u.company_id,u.id)=(s.company_id,s.unit_id) WHERE u.id IS NULL OR u.state IS DISTINCT FROM 'sold'
UNION ALL SELECT 'sold_unit_without_completed_sale',count(*) FROM units u WHERE u.state='sold' AND NOT EXISTS(SELECT 1 FROM completed s WHERE (s.company_id,s.unit_id)=(u.company_id,u.id))
UNION ALL SELECT 'completed_sale_invoice_mismatch',count(*) FROM completed s LEFT JOIN units u ON (u.company_id,u.id)=(s.company_id,s.unit_id) LEFT JOIN operations.invoice i ON (i.company_id,i.id)=(s.company_id,s.invoice_id) WHERE s.invoice_id IS NOT NULL AND (i.id IS NULL OR i.validation_status IS DISTINCT FROM 'validated' OR i.deleted_at IS NOT NULL OR i.direction IS DISTINCT FROM 'sale' OR i.invoice_kind IS DISTINCT FROM 'invoice' OR i.party_id IS DISTINCT FROM s.buyer_party_id OR i.currency_code IS DISTINCT FROM 'MAD' OR i.project_id IS DISTINCT FROM u.project_id OR (s.contract_id IS NOT NULL AND i.contract_id IS DISTINCT FROM s.contract_id))
UNION ALL SELECT 'posted_sales_lines_without_project',count(*) FROM ledger WHERE (code LIKE '711%' OR code LIKE '712%') AND project_id IS NULL
UNION ALL SELECT 'posted_stock_class31_lines_without_project',count(*) FROM ledger WHERE code LIKE '31%' AND project_id IS NULL;
ROLLBACK;

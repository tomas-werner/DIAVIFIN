-- RC03 diagnostic on an authorized Neon TEST branch, PostgreSQL 15+.
-- No writes, no grants, no migrations. Counts are limited by current role/RLS.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=pg_catalog;
WITH contracts AS (
 SELECT c.*,p.id AS project_found,p.validation_status AS project_status,p.deleted_at AS project_deleted,
        t.id AS party_found,t.is_supplier,t.validation_status AS party_status,t.deleted_at AS party_deleted
 FROM operations.contract c
 LEFT JOIN core.project p ON (p.company_id,p.id)=(c.company_id,c.project_id)
 LEFT JOIN operations.party t ON (t.company_id,t.id)=(c.company_id,c.party_id)
 WHERE c.validation_status='validated' AND c.deleted_at IS NULL AND c.contract_type='purchase'
), progress AS (
 SELECT s.*,p.id AS project_found,p.validation_status AS project_status,p.deleted_at AS project_deleted,
        pe.id AS period_found,pe.period_type,pe.start_date,pe.end_date,c.id AS contract_found,c.project_id AS contract_project,c.contract_type,c.validation_status AS contract_status,c.deleted_at AS contract_deleted,c.start_date AS contract_start
 FROM sector.project_progress s
 LEFT JOIN core.project p ON (p.company_id,p.id)=(s.company_id,s.project_id)
 LEFT JOIN core.period pe ON (pe.company_id,pe.id)=(s.company_id,s.period_id)
 LEFT JOIN operations.contract c ON (c.company_id,c.id)=(s.company_id,s.contract_id)
 WHERE s.validation_status='validated' AND s.deleted_at IS NULL
), invoices AS (
 SELECT i.*,c.id AS contract_found,c.project_id AS contract_project,c.party_id AS contract_party,c.contract_type,c.currency_code AS contract_currency,c.start_date AS contract_start,c.validation_status AS contract_status,c.deleted_at AS contract_deleted,
        p.id AS period_found,p.period_type,p.start_date,p.end_date
 FROM operations.invoice i
 LEFT JOIN operations.contract c ON (c.company_id,c.id)=(i.company_id,i.contract_id)
 LEFT JOIN core.period p ON (p.company_id,p.id)=(i.company_id,i.period_id)
 WHERE i.validation_status='validated' AND i.deleted_at IS NULL AND i.direction='purchase'
), allocated AS (
 SELECT a.*,i.id AS invoice_found,i.party_id AS invoice_party,i.direction AS invoice_direction,i.invoice_kind,i.invoice_date,i.currency_code AS invoice_currency,i.fx_rate_to_base AS invoice_fx,i.validation_status AS invoice_status,i.deleted_at AS invoice_deleted,
        p.id AS payment_found,p.party_id AS payment_party,p.direction AS payment_direction,p.payment_state,p.cleared_on,p.currency_code AS payment_currency,p.fx_rate_to_base AS payment_fx,p.validation_status AS payment_status,p.deleted_at AS payment_deleted
 FROM operations.payment_allocation a
 JOIN operations.invoice i ON (i.company_id,i.id)=(a.company_id,a.invoice_id) AND i.direction='purchase'
 LEFT JOIN treasury.payment p ON (p.company_id,p.id)=(a.company_id,a.payment_id)
 WHERE a.validation_status='validated' AND a.deleted_at IS NULL
)
SELECT 'purchase_contracts_visible' AS diagnostic,count(*) AS row_count FROM contracts
UNION ALL SELECT 'purchase_contract_missing_amount',count(*) FROM contracts WHERE amount IS NULL
UNION ALL SELECT 'purchase_contract_scope_anomalies',count(*) FROM contracts WHERE (project_id IS NOT NULL AND (project_found IS NULL OR project_status<>'validated' OR project_deleted IS NOT NULL)) OR party_found IS NULL OR NOT is_supplier OR party_status<>'validated' OR party_deleted IS NOT NULL OR currency_code<>'MAD'
UNION ALL SELECT 'validated_progress_visible',count(*) FROM progress
UNION ALL SELECT 'progress_without_contract',count(*) FROM progress WHERE contract_id IS NULL
UNION ALL SELECT 'progress_certified_amount_basis_unspecified',count(*) FROM progress WHERE certified_amount IS NOT NULL
UNION ALL SELECT 'progress_scope_anomalies',count(*) FROM progress WHERE project_found IS NULL OR project_status<>'validated' OR project_deleted IS NOT NULL OR period_found IS NULL OR period_type<>'month' OR measured_on NOT BETWEEN start_date AND end_date OR (contract_id IS NOT NULL AND (contract_found IS NULL OR contract_project IS DISTINCT FROM project_id OR contract_type<>'purchase' OR contract_status<>'validated' OR contract_deleted IS NOT NULL OR measured_on<contract_start))
UNION ALL SELECT 'validated_purchase_invoices_visible',count(*) FROM invoices
UNION ALL SELECT 'purchase_invoice_contract_anomalies',count(*) FROM invoices WHERE period_found IS NULL OR period_type<>'month' OR invoice_date NOT BETWEEN start_date AND end_date OR currency_code<>'MAD' OR fx_rate_to_base<>1 OR (contract_id IS NOT NULL AND (contract_found IS NULL OR (project_id IS NOT NULL AND project_id IS DISTINCT FROM contract_project) OR contract_party IS DISTINCT FROM party_id OR contract_type<>'purchase' OR contract_currency<>currency_code OR contract_status<>'validated' OR contract_deleted IS NOT NULL OR invoice_date<contract_start))
UNION ALL SELECT 'project_purchase_invoices_without_contract',count(*) FROM invoices WHERE project_id IS NOT NULL AND contract_id IS NULL
UNION ALL SELECT 'purchase_invoice_lines_with_conflicting_project',count(*) FROM invoices i JOIN operations.invoice_line l ON (l.company_id,l.invoice_id)=(i.company_id,i.id) WHERE l.deleted_at IS NULL AND l.validation_status='validated' AND i.contract_project IS NOT NULL AND coalesce(l.project_id,i.project_id) IS DISTINCT FROM i.contract_project
UNION ALL SELECT 'purchase_allocations_visible',count(*) FROM allocated
UNION ALL SELECT 'purchase_allocation_anomalies',count(*) FROM allocated WHERE invoice_status<>'validated' OR invoice_deleted IS NOT NULL OR invoice_kind<>'invoice' OR payment_found IS NULL OR payment_status<>'validated' OR payment_deleted IS NOT NULL OR payment_state<>'cleared' OR payment_direction<>'outgoing' OR payment_party IS DISTINCT FROM invoice_party OR invoice_currency<>'MAD' OR payment_currency<>'MAD' OR invoice_fx<>1 OR payment_fx<>1 OR invoice_amount<>payment_amount OR allocated_on<invoice_date OR cleared_on IS NULL OR allocated_on<cleared_on
UNION ALL SELECT 'validated_class6_lines_without_project',count(*) FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id) JOIN accounting.account ac ON (ac.company_id,ac.id)=(l.company_id,l.account_id) WHERE l.validation_status='validated' AND l.deleted_at IS NULL AND e.validation_status='validated' AND e.posting_state='posted' AND e.deleted_at IS NULL AND ac.account_class='6' AND l.project_id IS NULL;
ROLLBACK;

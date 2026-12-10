-- RC07.2 read-only project-cost readiness diagnostic (normalized PostgreSQL).
-- No change to official ledger, project data, workflow or schema.
-- Counts current live rows, not a reconstruction of status at a historical date.
-- Class 6 net expense is NOT a certified cost price: acquisition, stock,
-- classification, cutoff, completeness and allocation reviews remain necessary.
-- Do not add contracts, certificates, invoices or payments to ledger expenses.
-- Legacy contract.amount has no explicit HT/TTC basis. Legacy
-- project_progress.certified_amount has no explicit periodic/cumulative basis.
-- Do not infer an aggregate or a retention/advance calculation from them.
WITH companies AS (
 SELECT id,code FROM core.company WHERE active
), counts AS (
 SELECT c.id,c.code,
 (SELECT count(*) FROM core.project p WHERE p.company_id=c.id AND p.validation_status='validated' AND p.deleted_at IS NULL) AS validated_projects,
 (SELECT count(*) FROM core.cost_center p WHERE p.company_id=c.id AND p.active AND p.validation_status='validated' AND p.deleted_at IS NULL) AS validated_cost_centers,
 (SELECT count(*) FROM operations.contract p WHERE p.company_id=c.id AND p.contract_type='purchase' AND p.validation_status='validated' AND p.deleted_at IS NULL) AS validated_purchase_contracts,
 (SELECT count(*) FROM sector.project_progress p WHERE p.company_id=c.id AND p.validation_status='validated' AND p.deleted_at IS NULL) AS validated_progress_records,
 (SELECT count(*) FROM operations.invoice p WHERE p.company_id=c.id AND p.direction='purchase' AND p.validation_status='validated' AND p.deleted_at IS NULL) AS validated_purchase_invoices,
 (SELECT count(*) FROM operations.payment_allocation p WHERE p.company_id=c.id AND p.validation_status='validated' AND p.deleted_at IS NULL) AS validated_payment_allocations,
 (SELECT count(*) FROM sector.property_program p WHERE p.company_id=c.id AND p.validation_status='validated' AND p.deleted_at IS NULL) AS validated_property_programs,
 (SELECT count(*) FROM sector.property_unit p WHERE p.company_id=c.id AND p.state<>'cancelled' AND p.validation_status='validated' AND p.deleted_at IS NULL) AS validated_property_units,
 (SELECT count(*) FROM sector.property_unit p WHERE p.company_id=c.id AND p.state<>'cancelled' AND p.validation_status='validated' AND p.deleted_at IS NULL AND (p.surface_m2 IS NULL OR p.surface_m2<=0)) AS units_missing_positive_surface,
 (SELECT count(*) FROM planning.budget_line p WHERE p.company_id=c.id AND p.validation_status='validated' AND p.deleted_at IS NULL AND p.plan_type='budget') AS validated_budget_lines,
 (SELECT count(*) FROM planning.budget_line p WHERE p.company_id=c.id AND p.validation_status='validated' AND p.deleted_at IS NULL AND p.plan_type='budget' AND p.project_id IS NULL) AS budget_lines_without_project
 FROM companies c
), expense AS (
 SELECT l.company_id,count(*) AS expense_lines,
 count(*) FILTER(WHERE l.project_id IS NULL) AS expense_lines_without_project,
 count(*) FILTER(WHERE l.cost_center_id IS NULL) AS expense_lines_without_cost_center,
 count(*) FILTER(WHERE l.establishment_id IS NULL) AS expense_lines_without_establishment,
 count(*) FILTER(WHERE l.project_id IS NOT NULL AND (p.id IS NULL OR p.deleted_at IS NOT NULL OR p.validation_status<>'validated')) AS expense_lines_invalid_project,
 sum(l.debit-l.credit) AS net_class6,
 sum(l.debit-l.credit) FILTER(WHERE l.project_id IS NULL) AS net_class6_without_project
 FROM accounting.journal_line l
 JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
 JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id)
 JOIN accounting.journal j ON (j.company_id,j.id)=(e.company_id,e.journal_id)
 LEFT JOIN core.project p ON (p.company_id,p.id)=(l.company_id,l.project_id)
 WHERE e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL
 AND l.validation_status='validated' AND l.deleted_at IS NULL
 AND a.account_class='6' AND j.journal_type IN ('purchase','sale','bank','cash','general')
 GROUP BY l.company_id
)
SELECT c.code AS company_code,c.validated_projects,c.validated_cost_centers,
 c.validated_purchase_contracts,c.validated_progress_records,c.validated_purchase_invoices,c.validated_payment_allocations,
 c.validated_property_programs,c.validated_property_units,c.units_missing_positive_surface,
 c.validated_budget_lines,c.budget_lines_without_project,
 coalesce(e.expense_lines,0) AS expense_lines,
 coalesce(e.expense_lines_without_project,0) AS expense_lines_without_project,
 coalesce(e.expense_lines_without_cost_center,0) AS expense_lines_without_cost_center,
 coalesce(e.expense_lines_without_establishment,0) AS expense_lines_without_establishment,
 coalesce(e.expense_lines_invalid_project,0) AS expense_lines_invalid_project,
 e.net_class6,e.net_class6_without_project,
 false AS legacy_contract_basis_confirmed,
 false AS legacy_progress_aggregation_authorized,
 false AS cost_price_certified,
 false AS production_authorized
FROM counts c LEFT JOIN expense e ON e.company_id=c.id ORDER BY c.code;

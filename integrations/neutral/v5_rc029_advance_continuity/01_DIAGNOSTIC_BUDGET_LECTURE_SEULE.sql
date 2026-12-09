-- RC02.9 normalized budget/ledger readiness, PostgreSQL 15+ diagnostic only.
-- Run on an authorized Neon TEST branch with existing schema and read access.
-- Counts are visible to the current role only (RLS may hide rows).
-- No grants, no DDL, no data modification, no claims of complete actuals.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=pg_catalog;
WITH budget_scope AS (
 SELECT b.company_id,b.id,b.scenario_id,b.period_id,b.plan_type,b.account_id,b.project_id,b.cost_center_id,
        b.validation_status,b.currency_code,b.fx_rate_to_base,
        s.id AS scenario_found,s.validation_status AS scenario_status,s.deleted_at AS scenario_deleted,
        p.id AS period_found,p.period_type,p.start_date,p.end_date,s.start_date AS scenario_start,s.end_date AS scenario_end,
        y.id AS year_found,y.start_date AS year_start,y.end_date AS year_end,
        a.id AS account_found,a.code,a.account_class,a.validation_status AS account_status,a.deleted_at AS account_deleted,
        pr.id AS project_found,pr.validation_status AS project_status,pr.deleted_at AS project_deleted,
        cc.id AS center_found,cc.validation_status AS center_status,cc.deleted_at AS center_deleted
 FROM planning.budget_line b
 LEFT JOIN planning.scenario s ON (s.company_id,s.id)=(b.company_id,b.scenario_id)
 LEFT JOIN core.period p ON (p.company_id,p.id)=(b.company_id,b.period_id)
 LEFT JOIN core.fiscal_year y ON (y.company_id,y.id)=(p.company_id,p.fiscal_year_id)
 LEFT JOIN accounting.account a ON (a.company_id,a.id)=(b.company_id,b.account_id)
 LEFT JOIN core.project pr ON (pr.company_id,pr.id)=(b.company_id,b.project_id)
 LEFT JOIN core.cost_center cc ON (cc.company_id,cc.id)=(b.company_id,b.cost_center_id)
 WHERE b.deleted_at IS NULL
), duplicate_grains AS (
 SELECT company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type
 FROM budget_scope GROUP BY 1,2,3,4,5,6,7 HAVING count(*)>1
), entries AS (
 SELECT e.company_id,e.id,e.posting_state,e.validation_status,e.deleted_at,
        p.id AS period_found,p.period_type,e.accounting_date,p.start_date,p.end_date,j.id AS journal_found,j.journal_type,
        count(l.id) AS line_count,count(DISTINCT l.account_id) AS account_count,
        coalesce(sum(l.debit),0) AS debit,coalesce(sum(l.credit),0) AS credit,
        count(l.id) FILTER (WHERE l.validation_status<>'validated' OR l.deleted_at IS NOT NULL OR NOT ((l.debit>0 AND l.credit=0) OR (l.credit>0 AND l.debit=0))) AS invalid_lines
 FROM accounting.journal_entry e
 LEFT JOIN accounting.journal_line l ON (l.company_id,l.entry_id)=(e.company_id,e.id)
 LEFT JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id)
 LEFT JOIN accounting.journal j ON (j.company_id,j.id)=(e.company_id,e.journal_id)
 WHERE e.posting_state IN ('posted','reversed') OR e.validation_status='validated'
 GROUP BY e.company_id,e.id,e.posting_state,e.validation_status,e.deleted_at,p.id,p.period_type,e.accounting_date,p.start_date,p.end_date,j.id,j.journal_type
)
SELECT 'budget_rows_visible' AS diagnostic,count(*) AS row_count FROM budget_scope
UNION ALL SELECT 'duplicate_budget_grains',count(*) FROM duplicate_grains
UNION ALL SELECT 'validated_budget_invalid_scope',count(*) FROM budget_scope WHERE validation_status='validated' AND (
 scenario_found IS NULL OR scenario_status<>'validated' OR scenario_deleted IS NOT NULL OR period_found IS NULL OR period_type<>'month' OR year_found IS NULL
 OR start_date<scenario_start OR end_date>scenario_end OR start_date<year_start OR end_date>year_end
 OR account_found IS NULL OR account_status<>'validated' OR account_deleted IS NOT NULL OR account_class<>left(code,1)
 OR (project_id IS NOT NULL AND (project_found IS NULL OR project_status<>'validated' OR project_deleted IS NOT NULL))
 OR (cost_center_id IS NOT NULL AND (center_found IS NULL OR center_status<>'validated' OR center_deleted IS NOT NULL))
 OR currency_code<>'MAD' OR fx_rate_to_base<>1)
UNION ALL SELECT 'posted_entries_visible',count(*) FROM entries
UNION ALL SELECT 'invalid_posted_entries',count(*) FROM entries WHERE posting_state<>'posted' OR validation_status<>'validated' OR deleted_at IS NOT NULL OR line_count<2 OR account_count<2 OR debit<>credit OR debit<=0 OR invalid_lines>0 OR period_found IS NULL OR period_type<>'month' OR accounting_date NOT BETWEEN start_date AND end_date OR journal_found IS NULL
UNION ALL SELECT 'orphan_validated_lines',count(*) FROM accounting.journal_line l LEFT JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id) WHERE l.validation_status='validated' AND e.id IS NULL
UNION ALL SELECT 'validated_lines_on_unposted_headers',count(*) FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id) WHERE l.validation_status='validated' AND (e.posting_state<>'posted' OR e.validation_status<>'validated');
ROLLBACK;

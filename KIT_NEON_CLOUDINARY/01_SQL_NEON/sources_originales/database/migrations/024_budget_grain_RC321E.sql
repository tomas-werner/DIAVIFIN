-- RC32.1E: exact budget grain; PostgreSQL 15+ candidate for isolated recipe.
-- Existing duplicates deliberately abort this migration; no deletion or auto-merge.
BEGIN;
CREATE UNIQUE INDEX rc321e_budget_grain ON planning.budget_line
    (company_id, scenario_id, period_id, account_id, project_id, cost_center_id, plan_type)
    NULLS NOT DISTINCT WHERE deleted_at IS NULL;
COMMIT;

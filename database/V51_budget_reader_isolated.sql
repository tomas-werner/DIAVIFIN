-- Installed only by the disposable budget-unified tests. No runtime DDL.
-- Independent from the operator role that can perform approval transitions.
DO $$ BEGIN
 IF current_database() <> 'diavifin_test_rc301_budget_unified'
    OR current_user <> 'diavifin_test'
    OR inet_server_addr() IS DISTINCT FROM '127.0.0.1'::inet
    OR to_regclass('public.pilot_records') IS NOT NULL
    OR to_regclass('pilot_bridge.projection_manifest') IS NULL
 THEN RAISE EXCEPTION 'Isolated normalized database required'; END IF;
END $$;

CREATE SCHEMA budget_read;
REVOKE ALL ON SCHEMA budget_read FROM PUBLIC;
CREATE ROLE diavifin_budget_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA budget_read TO diavifin_budget_reader;

-- Explicit, one-to-one binding between a login and an application subject.
-- The operator provisions scopes separately. An authenticated admin is not
-- implicitly a budget reader. A role revoked in core takes effect at next read.
CREATE TABLE budget_read.principal (
    login_name name PRIMARY KEY CHECK (login_name::text ~ '^budget_ro_[a-f0-9]{16}$'),
    user_id bigint UNIQUE NOT NULL REFERENCES core.app_user(id)
);
CREATE TABLE budget_read.workspace (
    workspace_id uuid PRIMARY KEY,
    company_key text NOT NULL CHECK (length(company_key) BETWEEN 1 AND 128),
    company_id bigint UNIQUE NOT NULL REFERENCES core.company(id),
    UNIQUE (workspace_id, company_id)
);
CREATE TABLE budget_read.scenario (
    workspace_id uuid NOT NULL,
    scenario_key text NOT NULL CHECK (length(scenario_key) BETWEEN 1 AND 128),
    company_id bigint NOT NULL,
    scenario_id bigint NOT NULL,
    PRIMARY KEY (workspace_id, scenario_key),
    UNIQUE (company_id, scenario_id),
    FOREIGN KEY (workspace_id, company_id) REFERENCES budget_read.workspace(workspace_id, company_id),
    FOREIGN KEY (company_id, scenario_id) REFERENCES planning.scenario(company_id, id)
);
CREATE TABLE budget_read.permission (
    user_id bigint NOT NULL REFERENCES budget_read.principal(user_id),
    workspace_id uuid NOT NULL,
    scenario_key text NOT NULL,
    role_code text NOT NULL CHECK (role_code IN ('analyst','reviewer','director','auditor')),
    PRIMARY KEY (user_id, workspace_id, scenario_key),
    FOREIGN KEY (workspace_id, scenario_key) REFERENCES budget_read.scenario(workspace_id, scenario_key)
);
REVOKE ALL ON ALL TABLES IN SCHEMA budget_read FROM PUBLIC;

-- Never expose free text notes, attachments, or approval credentials. Keep
-- invalid lines visible to the consistency check instead of filtering them out.
CREATE VIEW budget_read.monthly WITH (security_barrier=true) AS
SELECT u.external_subject, w.workspace_id::text AS workspace_id, w.company_key,
       g.scenario_key, c.code AS company_code, c.id AS company_id,
       s.id AS scenario_id, s.code AS scenario_code, s.revision, s.start_date,
       s.end_date, s.scenario_type, s.validation_status::text AS sql_status,
       s.row_version, l.id AS line_id, l.plan_type, l.amount,
       p.start_date AS month_start, p.end_date AS month_end, y.start_date AS year_start,
       y.end_date AS year_end, a.code AS account_code, j.code AS project_code,
       k.code AS center_code,
       (s.source_document_id IS NULL AND s.base_period_id IS NULL AND l.source_document_id IS NULL
        AND l.validation_status=s.validation_status AND l.currency_code='MAD'
        AND l.fx_rate_to_base=1 AND p.period_type='month'
        AND a.active AND a.deleted_at IS NULL AND a.account_class=left(a.code,1)
        AND (l.project_id IS NULL OR (j.id IS NOT NULL AND j.deleted_at IS NULL))
        AND (l.cost_center_id IS NULL OR (k.id IS NOT NULL AND k.active AND k.deleted_at IS NULL))
       ) AS consistent
FROM budget_read.principal b
JOIN core.app_user u ON u.id=b.user_id AND u.active
JOIN budget_read.permission g ON g.user_id=b.user_id
JOIN budget_read.scenario m USING (workspace_id,scenario_key)
JOIN budget_read.workspace w ON (w.workspace_id,w.company_id)=(m.workspace_id,m.company_id)
JOIN core.company c ON c.id=w.company_id AND c.active AND c.currency_code='MAD' AND c.accounting_standard='CGNC'
JOIN core.company_access ca ON (ca.organization_id,ca.company_id,ca.user_id,ca.role_code)
    =(c.organization_id,c.id,u.id,g.role_code)
JOIN core.organization_member om ON (om.organization_id,om.user_id,om.role_code)
    =(ca.organization_id,ca.user_id,ca.role_code) AND om.active
JOIN planning.scenario s ON (s.company_id,s.id)=(m.company_id,m.scenario_id) AND s.deleted_at IS NULL
JOIN planning.budget_line l ON (l.company_id,l.scenario_id)=(s.company_id,s.id) AND l.deleted_at IS NULL
LEFT JOIN core.period p ON (p.company_id,p.id)=(c.id,l.period_id)
LEFT JOIN core.fiscal_year y ON (y.company_id,y.id)=(c.id,p.fiscal_year_id)
LEFT JOIN accounting.account a ON (a.company_id,a.id)=(c.id,l.account_id)
LEFT JOIN core.project j ON (j.company_id,j.id)=(c.id,l.project_id)
LEFT JOIN core.cost_center k ON (k.company_id,k.id)=(c.id,l.cost_center_id)
WHERE b.login_name=session_user;
REVOKE ALL ON budget_read.monthly FROM PUBLIC;
GRANT SELECT ON budget_read.monthly TO diavifin_budget_reader;

-- RC07.2: read-only ledger projection identity/readiness diagnostic.
-- Run on the explicitly selected normalized recipe database; no DDL or DML.
-- Counts only. A scope is an explicit (session login, workspace, company) grant.
-- A blank projection is not a data-loss finding or proof of a working ledger.
-- This does not certify balances, validate MPI, or prove runtime authentication.
WITH reader_group AS (
  SELECT oid FROM pg_roles WHERE rolname='diavifin_ledger_projection_reader'
), eligible AS (
  SELECT r.rolname FROM pg_roles r
  WHERE r.rolcanlogin
    AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication)
    AND EXISTS (SELECT 1 FROM reader_group g WHERE pg_has_role(r.oid,g.oid,'MEMBER'))
    AND NOT EXISTS (
      SELECT 1 FROM pg_roles p WHERE p.oid<>r.oid
        AND (p.rolsuper OR p.rolbypassrls OR p.rolcreaterole OR p.rolcreatedb OR p.rolreplication)
        AND pg_has_role(r.oid,p.oid,'MEMBER')
    )
), scope_rows AS (
  SELECT s.role_name,s.workspace_id,s.company_id,
         EXISTS(SELECT 1 FROM eligible e WHERE e.rolname=s.role_name) AS eligible
  FROM ledger_projection.reader_scope s
), snapshots AS (
  SELECT workspace_id,company_id FROM ledger_projection.snapshot
), metrics AS (
  SELECT 'reader_group_exists' AS check_name,count(*) AS observed,'REQUIRE' AS rule FROM reader_group
  UNION ALL SELECT 'nonprivileged_reader_logins',count(*),'REQUIRE' FROM eligible
  UNION ALL SELECT 'scope_mappings',count(*),'REQUIRE' FROM scope_rows
  UNION ALL SELECT 'scope_mappings_for_ineligible_roles',count(*),'ZERO' FROM scope_rows WHERE NOT eligible
  UNION ALL SELECT 'scoped_nonprivileged_reader_logins',count(DISTINCT role_name),'REQUIRE' FROM scope_rows WHERE eligible
  UNION ALL SELECT 'snapshot_rows',count(*),'REQUIRE' FROM snapshots
  UNION ALL SELECT 'snapshot_workspace_company_pairs_without_eligible_scope',count(*),'REVIEW_NONZERO'
    FROM (SELECT DISTINCT workspace_id,company_id FROM snapshots) s
    WHERE NOT EXISTS (SELECT 1 FROM scope_rows r WHERE r.eligible AND
      (r.workspace_id,r.company_id)=(s.workspace_id,s.company_id))
  UNION ALL SELECT 'eligible_scope_pairs_without_snapshot',count(*),'INFO'
    FROM (SELECT DISTINCT workspace_id,company_id FROM scope_rows WHERE eligible) r
    WHERE NOT EXISTS (SELECT 1 FROM snapshots s WHERE
      (r.workspace_id,r.company_id)=(s.workspace_id,s.company_id))
)
SELECT check_name,observed,
       CASE WHEN rule='ZERO' AND observed<>0 THEN 'BLOCK'
            WHEN rule='ZERO' THEN 'PASS'
            WHEN rule='REQUIRE' AND observed=0 THEN 'REVIEW'
            WHEN rule='REVIEW_NONZERO' AND observed<>0 THEN 'REVIEW'
            WHEN rule='REVIEW_NONZERO' THEN 'PASS'
            ELSE 'INFO' END AS status
FROM metrics ORDER BY check_name;

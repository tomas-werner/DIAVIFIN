-- RC07.2: read-only least-privilege diagnostic for normalized V5 recipe.
-- Run on a verified isolated branch after the cumulative schema diagnostic.
-- BLOCK: unexpected privilege that must be investigated; REVIEW: provisioning
-- or runtime evidence still required. No grants, DDL, credentials or data exports.
-- Prefix identifies V5 group roles, not every possible application login.
-- This audit cannot prove session_user-based RLS or service authorization.
-- Administrative ownership is not an application identity.
WITH domain AS (
  SELECT oid,nspname FROM pg_namespace WHERE nspname IN
  ('accounting','audit','cloud4','configuration','core','documents','imports',
   'ledger_projection','legal','operations','planning','reference','reporting',
   'risk','sector','strategy','tax','treasury','valuation','workflow')
), relations AS (
  SELECT c.oid,c.relowner,c.relacl,c.relkind,c.relrowsecurity,c.relforcerowsecurity,
         d.oid AS schema_oid
  FROM pg_class c JOIN domain d ON d.oid=c.relnamespace
  WHERE c.relkind IN ('r','p','v','m','f')
), groups AS (
  SELECT * FROM pg_roles WHERE rolname LIKE 'diavifin%'
), definers AS (
  SELECT f.oid,f.proacl,f.proowner,f.proconfig
  FROM pg_proc f JOIN domain d ON d.oid=f.pronamespace WHERE f.prosecdef
), privileges AS (
  SELECT g.oid AS role_oid, r.oid AS relation_oid, r.relkind,r.relrowsecurity,
      has_schema_privilege(g.oid,r.schema_oid,'USAGE') AS usable,
      (has_table_privilege(g.oid,r.oid,'SELECT') OR
       has_any_column_privilege(g.oid,r.oid,'SELECT')) AS readable,
      (has_table_privilege(g.oid,r.oid,'INSERT,UPDATE,DELETE,TRUNCATE') OR
       has_any_column_privilege(g.oid,r.oid,'INSERT,UPDATE')) AS writable,
      pg_has_role(g.oid,r.relowner,'MEMBER') AS owns_relation
  FROM groups g CROSS JOIN relations r
), logins AS (
  SELECT r.oid,r.rolname,r.rolsuper,r.rolbypassrls,r.rolcreaterole,r.rolcreatedb,r.rolreplication
  FROM pg_roles r
  WHERE r.rolcanlogin AND EXISTS(SELECT 1 FROM groups g WHERE pg_has_role(r.oid,g.oid,'MEMBER'))
), metrics AS (
  SELECT 'domain_schemas' AS check_name,count(*) AS observed,'INFO' AS rule FROM domain
  UNION ALL SELECT 'domain_tables',count(*),'INFO' FROM relations WHERE relkind IN ('r','p')
  UNION ALL SELECT 'rls_tables',count(*),'INFO' FROM relations WHERE relrowsecurity
  UNION ALL SELECT 'forced_rls_tables',count(*),'INFO' FROM relations WHERE relforcerowsecurity
  UNION ALL SELECT 'application_group_roles',count(*),'REQUIRE' FROM groups
  UNION ALL SELECT 'unsafe_group_attributes',count(*),'ZERO' FROM groups
     WHERE rolcanlogin OR rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication
  UNION ALL SELECT 'groups_with_privileged_membership',count(*),'ZERO' FROM groups g
     WHERE EXISTS(SELECT 1 FROM pg_roles p WHERE p.oid<>g.oid
       AND (p.rolsuper OR p.rolbypassrls OR p.rolcreaterole OR p.rolcreatedb OR p.rolreplication)
       AND pg_has_role(g.oid,p.oid,'MEMBER'))
  UNION ALL SELECT 'group_relation_ownership_pairs',count(*),'ZERO' FROM privileges WHERE owns_relation
  UNION ALL SELECT 'group_direct_write_pairs',count(*),'ZERO' FROM privileges WHERE writable
  UNION ALL SELECT 'group_reads_without_table_rls',count(*),'ZERO' FROM privileges
     WHERE usable AND readable AND relkind IN ('r','p') AND NOT relrowsecurity
  UNION ALL SELECT 'public_relation_grants',count(*),'ZERO' FROM relations r
     CROSS JOIN LATERAL aclexplode(coalesce(r.relacl,acldefault('r',r.relowner))) a WHERE a.grantee=0
  UNION ALL SELECT 'public_column_grants',count(*),'ZERO' FROM pg_attribute c JOIN relations r ON r.oid=c.attrelid
     CROSS JOIN LATERAL aclexplode(c.attacl) a WHERE c.attnum>0 AND NOT c.attisdropped AND a.grantee=0
  UNION ALL SELECT 'public_domain_create_grants',count(*),'ZERO' FROM pg_namespace n JOIN domain d ON d.oid=n.oid
     CROSS JOIN LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a
     WHERE a.grantee=0 AND a.privilege_type='CREATE'
  UNION ALL SELECT 'security_definer_routines',count(*),'INFO' FROM definers
  UNION ALL SELECT 'public_security_definer_execute',count(*),'ZERO' FROM definers f
     CROSS JOIN LATERAL aclexplode(coalesce(f.proacl,acldefault('f',f.proowner))) a
     WHERE a.grantee=0 AND a.privilege_type='EXECUTE'
  UNION ALL SELECT 'definers_without_catalog_only_search_path',count(*),'ZERO' FROM definers f
     WHERE NOT ('search_path=pg_catalog'=ANY(coalesce(f.proconfig,ARRAY[]::text[])))
  UNION ALL SELECT 'nonprivileged_group_member_logins',count(*),'REQUIRE' FROM logins
     WHERE NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
  UNION ALL SELECT 'privileged_group_member_logins',count(*),'INFO' FROM logins
     WHERE rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication
  UNION ALL SELECT 'companies',count(*),'REQUIRE' FROM core.company
  UNION ALL SELECT 'company_access_mappings',count(*),'REQUIRE' FROM core.company_access
  UNION ALL SELECT 'sage_reader_scopes',count(*),'REQUIRE' FROM accounting.sage_reader_scope
  UNION ALL SELECT 'ledger_reader_scopes',count(*),'REQUIRE' FROM ledger_projection.reader_scope
)
SELECT check_name, observed,
       CASE WHEN rule='ZERO' AND observed<>0 THEN 'BLOCK'
            WHEN rule='ZERO' THEN 'PASS'
            WHEN rule='REQUIRE' AND observed=0 THEN 'REVIEW'
            ELSE 'INFO' END AS status
FROM metrics ORDER BY check_name;

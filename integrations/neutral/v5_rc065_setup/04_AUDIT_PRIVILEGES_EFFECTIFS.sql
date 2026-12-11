-- DIAVIFIN: aggregate catalog audit for the 20 normalized schemas.
-- READ ONLY. No financial rows, login names or credentials returned.
-- Counts are inventory indicators, not authorization or cross-company tests.
-- Actual grants do not prove the identities are used by the running app.
-- Role privileges can be mediated by SECURITY DEFINER; review their bodies.
-- No FORCE RLS is not itself proof of a vulnerability.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='3s';
WITH RECURSIVE
scope(schema_name) AS (VALUES ('accounting'),('audit'),('cloud4'),('configuration'),('core'),('documents'),('imports'),('ledger_projection'),('legal'),('operations'),('planning'),('reference'),('reporting'),('risk'),('sector'),('strategy'),('tax'),('treasury'),('valuation'),('workflow')),
objects AS (
 SELECT c.oid,c.relowner,c.relacl,c.relkind,c.relrowsecurity,c.relforcerowsecurity,n.oid AS ns
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN scope s ON s.schema_name=n.nspname
 WHERE c.relkind IN ('r','p','v','m')
),
groups AS (SELECT oid,rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolbypassrls,rolreplication FROM pg_roles WHERE rolname LIKE 'diavifin%'),
-- Traverse actual grants rather than pg_has_role for membership: superusers
-- may satisfy pg_has_role without an actual membership grant.
membership(group_oid,member_oid) AS (
 SELECT g.oid,a.member FROM groups g JOIN pg_auth_members a ON a.roleid=g.oid
 UNION
 SELECT m.group_oid,a.member FROM membership m JOIN pg_auth_members a ON a.roleid=m.member_oid
),
logins AS (
 SELECT DISTINCT p.oid,p.rolsuper,p.rolcreatedb,p.rolcreaterole,p.rolbypassrls,p.rolreplication
 FROM pg_roles p WHERE p.rolcanlogin AND (p.oid IN (SELECT member_oid FROM membership) OR p.oid IN (SELECT oid FROM groups))
),
definers AS (
 SELECT p.oid,p.proacl,p.proowner,p.proconfig FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN scope s ON s.schema_name=n.nspname WHERE p.prosecdef
),
role_checks AS (
 SELECT g.rolname,
 count(*) FILTER(WHERE has_schema_privilege(g.oid,o.ns,'USAGE') AND has_any_column_privilege(g.oid,o.oid,'SELECT')) AS readable,
 count(*) FILTER(WHERE has_schema_privilege(g.oid,o.ns,'USAGE') AND (has_any_column_privilege(g.oid,o.oid,'INSERT') OR has_any_column_privilege(g.oid,o.oid,'UPDATE') OR has_table_privilege(g.oid,o.oid,'DELETE') OR has_table_privilege(g.oid,o.oid,'TRUNCATE') OR has_table_privilege(g.oid,o.oid,'TRIGGER'))) AS write_or_trigger,
 count(*) FILTER(WHERE pg_has_role(g.oid,o.relowner,'MEMBER')) AS owner_capable
 FROM groups g CROSS JOIN objects o GROUP BY g.rolname
),
summary(metric,value) AS (
 SELECT 'base_tables',count(*) FROM objects WHERE relkind IN ('r','p')
 UNION ALL SELECT 'views',count(*) FROM objects WHERE relkind IN ('v','m')
 UNION ALL SELECT 'rls_enabled_tables',count(*) FROM objects WHERE relkind IN ('r','p') AND relrowsecurity
 UNION ALL SELECT 'rls_forced_tables',count(*) FROM objects WHERE relkind IN ('r','p') AND relforcerowsecurity
 UNION ALL SELECT 'diavifin_roles',count(*) FROM groups
 UNION ALL SELECT 'elevated_diavifin_roles',count(*) FROM groups WHERE rolsuper OR rolcreatedb OR rolcreaterole OR rolbypassrls OR rolreplication
 UNION ALL SELECT 'assigned_login_roles',count(*) FROM logins
 UNION ALL SELECT 'elevated_assigned_login_roles',count(*) FROM logins WHERE rolsuper OR rolcreatedb OR rolcreaterole OR rolbypassrls OR rolreplication
 UNION ALL SELECT 'owner_capable_login_roles',count(*) FROM logins WHERE pg_has_role(oid,(SELECT datdba FROM pg_database WHERE datname=current_database()),'MEMBER')
 UNION ALL SELECT 'roles_with_write_or_trigger',count(*) FROM role_checks WHERE write_or_trigger>0
 UNION ALL SELECT 'roles_with_owner_capability',count(*) FROM role_checks WHERE owner_capable>0
 UNION ALL SELECT 'objects_with_public_acl',count(*) FROM objects o WHERE EXISTS(SELECT 1 FROM aclexplode(coalesce(o.relacl,acldefault('r',o.relowner))) a WHERE a.grantee=0)
 UNION ALL SELECT 'objects_with_public_column_acl',count(DISTINCT o.oid) FROM objects o JOIN pg_attribute at ON at.attrelid=o.oid AND at.attnum>0 AND NOT at.attisdropped WHERE EXISTS(SELECT 1 FROM aclexplode(at.attacl) a WHERE a.grantee=0)
 UNION ALL SELECT 'security_definers',count(*) FROM definers
 UNION ALL SELECT 'public_security_definer_execute',count(*) FROM definers d WHERE EXISTS(SELECT 1 FROM aclexplode(coalesce(d.proacl,acldefault('f',d.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE')
 UNION ALL SELECT 'security_definers_without_search_path_setting',count(*) FROM definers d WHERE NOT EXISTS(SELECT 1 FROM unnest(d.proconfig) opt WHERE opt LIKE 'search_path=%')
)
SELECT 'SUMMARY'::text AS section,metric AS object, value AS count FROM summary
UNION ALL SELECT 'ROLE_READ',rolname,readable FROM role_checks
UNION ALL SELECT 'ROLE_WRITE_OR_TRIGGER',rolname,write_or_trigger FROM role_checks
UNION ALL SELECT 'ROLE_OWNER_CAPABILITY',rolname,owner_capable FROM role_checks
ORDER BY section,object;
ROLLBACK;

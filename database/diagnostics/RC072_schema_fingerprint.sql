-- DIAVIFIN RC07.2: read-only normalized-schema comparison.
-- Run the same statement on each isolated, fully migrated normalized database,
-- with the same PostgreSQL major version, role and search_path. Compare results.
-- The query requires the configuration catalog; do not run against an empty DB.
-- No DDL, DML, credentials, business rows, or document contents are exported.
-- The digest is a drift detector, not a cryptographic integrity attestation.
-- It covers tables, columns, constraints, indexes, views, policies and triggers.
-- Routine bodies, ACLs, sequence state and business data require separate checks.
-- Matching counts or hashes do not establish conformity to the Git contract.
WITH s AS (
    SELECT oid, nspname FROM pg_namespace
    WHERE nspname NOT IN ('pg_catalog','information_schema','neon_auth','auth','pgrst')
      AND nspname NOT LIKE 'pg_toast%' AND nspname NOT LIKE 'pg_temp_%'
), t AS (
    SELECT c.oid, s.nspname, c.relname, c.relrowsecurity, c.relforcerowsecurity
    FROM pg_class c JOIN s ON s.oid=c.relnamespace
    WHERE c.relkind IN ('r','p')
), a AS (
    SELECT t.nspname, t.relname, p.attname, p.attnum,
           format_type(p.atttypid,p.atttypmod) AS data_type,
           p.attnotnull, p.attidentity, p.attgenerated,
           pg_get_expr(d.adbin,d.adrelid) AS def
    FROM t JOIN pg_attribute p ON p.attrelid=t.oid
    LEFT JOIN pg_attrdef d ON d.adrelid=p.attrelid AND d.adnum=p.attnum
    WHERE p.attnum>0 AND NOT p.attisdropped
), objects AS (
    SELECT jsonb_build_array('table',nspname,relname,relrowsecurity,relforcerowsecurity)::text AS line FROM t
    UNION ALL
    SELECT jsonb_build_array('column',nspname,relname,attname,attnum,data_type,attnotnull,attidentity,attgenerated,def)::text FROM a
    UNION ALL
    SELECT jsonb_build_array('constraint',t.nspname,t.relname,c.conname,c.convalidated,pg_get_constraintdef(c.oid))::text
    FROM pg_constraint c JOIN t ON t.oid=c.conrelid
    UNION ALL
    SELECT jsonb_build_array('index',t.nspname,t.relname,i.relname,x.indisvalid,pg_get_indexdef(i.oid))::text
    FROM pg_index x JOIN t ON t.oid=x.indrelid JOIN pg_class i ON i.oid=x.indexrelid
    UNION ALL
    SELECT jsonb_build_array('view',s.nspname,c.relname,pg_get_viewdef(c.oid))::text
    FROM pg_class c JOIN s ON s.oid=c.relnamespace WHERE c.relkind IN ('v','m')
    UNION ALL
    SELECT jsonb_build_array('policy',p.schemaname,p.tablename,p.policyname,p.permissive,p.roles,p.cmd,p.qual,p.with_check)::text
    FROM pg_policies p JOIN s ON s.nspname=p.schemaname
    UNION ALL
    SELECT jsonb_build_array('trigger',t.nspname,t.relname,g.tgname,g.tgenabled,pg_get_triggerdef(g.oid))::text
    FROM pg_trigger g JOIN t ON t.oid=g.tgrelid WHERE NOT g.tgisinternal
)
SELECT
    (SELECT count(*) FROM t) AS tables,
    (SELECT count(*) FROM a) AS columns,
    (SELECT count(*) FROM pg_constraint c JOIN t ON t.oid=c.conrelid WHERE c.contype='f') AS foreign_keys,
    (SELECT count(*) FROM pg_constraint c JOIN t ON t.oid=c.conrelid WHERE NOT c.convalidated) AS unvalidated_constraints,
    (SELECT count(*) FROM pg_index x JOIN t ON t.oid=x.indrelid WHERE NOT x.indisvalid) AS invalid_indexes,
    (SELECT count(*) FROM pg_class c JOIN s ON s.oid=c.relnamespace WHERE c.relkind='v') AS views,
    (SELECT count(*) FROM pg_policies p JOIN s ON s.nspname=p.schemaname) AS policies,
    (SELECT count(*) FROM configuration.form_definition) AS form_definitions,
    (SELECT count(*) FROM configuration.form_field) AS form_fields,
    (SELECT count(*) FROM objects) AS fingerprint_objects,
    (SELECT md5(string_agg(line,E'\n' ORDER BY line COLLATE "C")) FROM objects) AS structure_fingerprint;

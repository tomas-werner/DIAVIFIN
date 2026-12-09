-- DIAVIFIN RC22 - SYNTHETIC recipe only. No installation, migration or deployment.
-- Execute the ENTIRE file on an isolated, authorized normalized test database
-- named diavifin_test_*. NEVER run on a live or production branch. A database
-- name does not prove which Neon branch is selected. Verify the branch first.
-- All inserted rows roll back; PostgreSQL identity sequences can advance.
-- A successful owner-run recipe does not validate RLS or application roles.
BEGIN;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path = pg_catalog;
DO $recipe$
DECLARE
    tag text := 'RC22_VIEW_' || txid_current()::text;
    org_id bigint;
    co_id bigint;
    other_co bigint;
    actor bigint;
    outsider bigint;
    pref_id bigint;
    n bigint;
    initial_doc jsonb := '{"recipe_preserve":{"keep":true}}'::jsonb;
    view_doc jsonb := '{"contract":"diavifin.grid-layouts.v1","views":[{"name":"Vue neutre","columns":["code","name"],"limit":30,"sort":"name","descending":false,"layout":{"widths":{"name":240},"pin":2,"quality":true}}]}'::jsonb;
    new_doc jsonb;
    actual jsonb;
BEGIN
    IF current_database() !~ '^diavifin_test_[a-z0-9_]{1,40}$'
       OR current_setting('server_version_num')::integer < 150000
       OR current_setting('server_encoding') <> 'UTF8' THEN
        RAISE EXCEPTION 'Isolated UTF8 PostgreSQL 15+ test database required';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_class t JOIN pg_namespace s ON s.oid=t.relnamespace WHERE s.nspname='public' AND left(t.relname,6)='pilot_') THEN
        RAISE EXCEPTION 'Normalized target must be separate from the pilot';
    END IF;
    IF to_regclass('configuration.form_preference') IS NULL OR to_regclass('audit.change_log') IS NULL
       OR to_regclass('configuration.form_definition') IS NULL OR to_regclass('configuration.form_field') IS NULL
       OR to_regprocedure('core.has_company_access(bigint,bigint,text)') IS NULL THEN
        RAISE EXCEPTION 'Install and verify the official normalized RC22 schema first';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM configuration.form_definition WHERE code='core.project' AND target_schema='core' AND target_table='project' AND enabled)
       OR (SELECT count(*) FROM configuration.form_field WHERE form_code='core.project' AND field_name IN ('code','name')) <> 2 THEN
        RAISE EXCEPTION 'Expected normalized form catalogue absent or incompatible';
    END IF;
    -- Refuse a pre-existing colliding synthetic identity; no existing data is updated.
    INSERT INTO core.organization(code,name) VALUES(tag,tag) RETURNING id INTO org_id;
    INSERT INTO core.app_user(external_subject,email,display_name) VALUES(tag||'_actor',tag||'_actor@example.invalid','Synthetic actor') RETURNING id INTO actor;
    INSERT INTO core.app_user(external_subject,email,display_name) VALUES(tag||'_other',tag||'_other@example.invalid','Synthetic outsider') RETURNING id INTO outsider;
    INSERT INTO core.company(organization_id,code,legal_name) VALUES(org_id,tag||'_A','Synthetic A') RETURNING id INTO co_id;
    INSERT INTO core.company(organization_id,code,legal_name) VALUES(org_id,tag||'_B','Synthetic B') RETURNING id INTO other_co;
    INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(org_id,actor,'analyst');
    INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(org_id,co_id,actor,'analyst');
    IF NOT core.has_company_access(actor,co_id) OR core.has_company_access(actor,other_co) OR core.has_company_access(outsider,co_id) THEN
        RAISE EXCEPTION 'Explicit company scope check failed';
    END IF;
    PERFORM set_config('app.user_id',actor::text,true);
    INSERT INTO configuration.form_preference(company_id,form_code,user_id,preferences)
    SELECT co_id,'core.project',actor,initial_doc
    WHERE core.has_company_access(actor,co_id)
    RETURNING id INTO pref_id;
    IF pref_id IS NULL THEN RAISE EXCEPTION 'Scoped insert failed'; END IF;
    -- Compare-and-swap of the COMPLETE previous JSON document, not only a timestamp.
    -- The grid namespace is versioned; the prior unrelated preference is preserved.
    new_doc := jsonb_set(initial_doc,'{grid_v1}',view_doc,true);
    UPDATE configuration.form_preference AS p
    SET preferences=new_doc, updated_at=clock_timestamp()
    WHERE p.id=pref_id AND p.company_id=co_id AND p.user_id=actor AND p.form_code='core.project'
      AND p.preferences=initial_doc AND core.has_company_access(actor,co_id);
    GET DIAGNOSTICS n=ROW_COUNT;
    IF n<>1 THEN RAISE EXCEPTION 'Compare-and-swap failed'; END IF;
    SELECT p.preferences INTO STRICT actual FROM configuration.form_preference p
    WHERE p.company_id=co_id AND p.user_id=actor AND p.form_code='core.project' AND core.has_company_access(actor,co_id);
    IF actual IS DISTINCT FROM new_doc OR actual->'recipe_preserve' IS DISTINCT FROM initial_doc->'recipe_preserve' THEN
        RAISE EXCEPTION 'Exact readback or preservation failed';
    END IF;
    UPDATE configuration.form_preference p SET preferences=initial_doc
    WHERE p.id=pref_id AND p.company_id=co_id AND p.user_id=actor AND p.form_code='core.project'
      AND p.preferences=initial_doc AND core.has_company_access(actor,co_id);
    GET DIAGNOSTICS n=ROW_COUNT;
    IF n<>0 THEN RAISE EXCEPTION 'Stale preferences were accepted'; END IF;
    -- These are explicit application scope predicates, NOT an RLS certification.
    IF EXISTS (SELECT 1 FROM configuration.form_preference p WHERE p.id=pref_id AND p.company_id=other_co AND p.user_id=actor AND core.has_company_access(actor,other_co))
       OR EXISTS (SELECT 1 FROM configuration.form_preference p WHERE p.id=pref_id AND p.company_id=co_id AND p.user_id=outsider AND core.has_company_access(outsider,co_id)) THEN
        RAISE EXCEPTION 'Foreign scope accepted';
    END IF;
    BEGIN
        INSERT INTO configuration.form_preference(company_id,form_code,user_id,preferences) VALUES(co_id,'core.project',actor,initial_doc);
        RAISE EXCEPTION 'Duplicate preference key accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO configuration.form_preference(company_id,form_code,user_id,preferences) VALUES(co_id,tag||'_missing_form',actor,initial_doc);
        RAISE EXCEPTION 'Unknown form accepted';
    EXCEPTION WHEN foreign_key_violation THEN NULL;
    END;
    SELECT count(*) INTO n FROM audit.change_log a
    WHERE a.schema_name='configuration' AND a.table_name='form_preference' AND a.record_id=pref_id;
    IF n<>2 OR NOT EXISTS (SELECT 1 FROM audit.change_log a WHERE a.schema_name='configuration' AND a.table_name='form_preference' AND a.record_id=pref_id AND a.company_id=co_id AND a.actor_id=actor AND a.action='INSERT' AND a.new_data->'preferences'=initial_doc)
       OR NOT EXISTS (SELECT 1 FROM audit.change_log a WHERE a.schema_name='configuration' AND a.table_name='form_preference' AND a.record_id=pref_id AND a.company_id=co_id AND a.actor_id=actor AND a.action='UPDATE' AND a.old_data->'preferences'=initial_doc AND a.new_data->'preferences'=new_doc) THEN
        RAISE EXCEPTION 'Missing or inconsistent physical preference audit';
    END IF;
    IF (SELECT count(*) FROM configuration.form_preference p WHERE p.company_id=co_id)<>1 THEN
        RAISE EXCEPTION 'Unexpected preference rows';
    END IF;
    RAISE NOTICE 'PASS synthetic preference insert, exact readback, unrelated JSON preserved, stale CAS rejected, explicit scopes, unique and FK constraints, audit actor and values. ROLLBACK follows.';
END;
$recipe$;
ROLLBACK;

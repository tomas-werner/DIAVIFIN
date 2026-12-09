-- V5 Alpha: synthetic Cloud4 recipe only. Install BEFORE fixtures, after 025/026.
-- No production grants, no pilot connection, no new business table.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.login_scope') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL
 OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='diavifin_v5_pref_operator')
 OR EXISTS(SELECT 1 FROM core.organization)
 OR (SELECT count(*) FROM configuration.form_definition WHERE enabled AND target_schema='core' AND code='core.'||target_table AND target_table IN ('establishment','cost_center','project'))<>3 THEN
  RAISE EXCEPTION 'Fresh isolated Cloud4 normalized recipe required';
 END IF;
END $$;
CREATE ROLE diavifin_v5_ref_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_ref_operator;

CREATE FUNCTION cloud4.ref_actor(p_company bigint,p_form text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE n integer;
BEGIN
 IF p_company IS NULL OR p_company NOT BETWEEN 1 AND 999999999999999999
 OR p_form IS NULL OR p_form NOT IN ('core.establishment','core.cost_center','core.project')
 OR NOT pg_has_role(session_user,'diavifin_v5_ref_operator','MEMBER') THEN
  RAISE EXCEPTION 'Reference scope denied' USING ERRCODE='42501'; END IF;
 PERFORM 1 FROM configuration.form_definition WHERE code=p_form AND enabled AND target_schema='core' AND code='core.'||target_table AND entry_mode IN ('form','both') FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Reference catalogue denied' USING ERRCODE='42501'; END IF;
 PERFORM 1 FROM configuration.form_field WHERE form_code=p_form AND NOT read_only
 AND ((field_name IN ('code','name') AND input_type='text') OR (p_form='core.project' AND field_name IN ('establishment_id','cost_center_id') AND input_type='relation')) ORDER BY field_name FOR SHARE;
 GET DIAGNOSTICS n=ROW_COUNT;
 IF n<>(CASE WHEN p_form='core.project' THEN 4 ELSE 2 END) THEN RAISE EXCEPTION 'Reference field scope changed' USING ERRCODE='42501'; END IF;
 RETURN cloud4.actor(p_company,ARRAY['analyst']);
END $$;

-- Private fixed-table projection. No client table/column interpolation.
CREATE FUNCTION cloud4.ref_rows(p_company bigint,p_who bigint,p_form text,p_after bigint,p_limit integer,p_code text,p_id bigint)
RETURNS TABLE(id bigint,code text,name text,establishment_id bigint,cost_center_id bigint,row_version integer)
LANGUAGE sql VOLATILE SET search_path=pg_catalog AS $$
 SELECT e.id,e.code,e.name,NULL::bigint,NULL::bigint,e.row_version FROM core.establishment e
 WHERE p_form='core.establishment' AND e.company_id=p_company AND e.id>p_after AND (p_code IS NULL OR e.code=p_code) AND (p_id IS NULL OR e.id=p_id) AND e.created_by=p_who AND e.active AND e.source_type='manual' AND e.source_document_id IS NULL AND e.validation_status='draft' AND e.deleted_at IS NULL
 UNION ALL
 SELECT c.id,c.code,c.name,NULL::bigint,NULL::bigint,c.row_version FROM core.cost_center c
 WHERE p_form='core.cost_center' AND c.company_id=p_company AND c.id>p_after AND (p_code IS NULL OR c.code=p_code) AND (p_id IS NULL OR c.id=p_id) AND c.created_by=p_who AND c.active AND c.source_type='manual' AND c.source_document_id IS NULL AND c.validation_status='draft' AND c.deleted_at IS NULL
 UNION ALL
 SELECT p.id,p.code,p.name,p.establishment_id,p.cost_center_id,p.row_version FROM core.project p
 WHERE p_form='core.project' AND p.company_id=p_company AND p.id>p_after AND (p_code IS NULL OR p.code=p_code) AND (p_id IS NULL OR p.id=p_id) AND p.created_by=p_who AND p.source_type='manual' AND p.source_document_id IS NULL AND p.validation_status='draft' AND p.deleted_at IS NULL AND p.status='planned'
 ORDER BY 1 LIMIT p_limit;
$$;

CREATE FUNCTION cloud4.ref_list(p_company bigint,p_form text,p_after bigint,p_limit integer,p_code text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; result jsonb; last_id bigint; more boolean;
BEGIN
 who:=cloud4.ref_actor(p_company,p_form);
 IF p_after IS NULL OR p_after NOT BETWEEN 0 AND 999999999999999999 OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100
 OR (p_code IS NOT NULL AND p_code !~ '^[A-Z0-9][A-Z0-9_-]{0,63}$') THEN
  RAISE EXCEPTION 'Invalid reference page' USING ERRCODE='22023'; END IF;
 WITH candidates AS MATERIALIZED (SELECT r.* FROM cloud4.ref_rows(p_company,who,p_form,p_after,p_limit+1,p_code,NULL) r),
 page AS (SELECT * FROM candidates ORDER BY id LIMIT p_limit)
 SELECT coalesce(jsonb_agg(to_jsonb(page) ORDER BY page.id),'[]'::jsonb),max(page.id),(SELECT count(*)>p_limit FROM candidates)
 INTO result,last_id,more FROM page;
 RETURN jsonb_build_object('form_code',p_form,'rows',result,'next_after_id',CASE WHEN more THEN last_id ELSE NULL END);
END $$;

CREATE FUNCTION cloud4.ref_name_ok(p_name text) RETURNS boolean
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
 SELECT p_name IS NOT NULL AND length(p_name) BETWEEN 1 AND 160 AND p_name=btrim(p_name) AND p_name !~ '[[:cntrl:]]';
$$;

CREATE FUNCTION cloud4.ref_create(p_company bigint,p_form text,p_data jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; rid bigint; e bigint; c bigint; k text; result jsonb;
BEGIN
 who:=cloud4.ref_actor(p_company,p_form);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.ref_actor(p_company,p_form);
 IF jsonb_typeof(p_data) IS DISTINCT FROM 'object' OR octet_length(p_data::text)>8192 THEN RAISE EXCEPTION 'Invalid reference object' USING ERRCODE='22023'; END IF;
 IF NOT (p_data ?& ARRAY['code','name']) OR jsonb_typeof(p_data->'code') IS DISTINCT FROM 'string' OR p_data->>'code' !~ '^[A-Z0-9][A-Z0-9_-]{0,63}$'
 OR jsonb_typeof(p_data->'name') IS DISTINCT FROM 'string' OR NOT cloud4.ref_name_ok(p_data->>'name') THEN
  RAISE EXCEPTION 'Invalid reference fields' USING ERRCODE='22023'; END IF;
 IF p_form='core.project' THEN
  IF NOT (p_data ?& ARRAY['establishment_id','cost_center_id']) OR (SELECT count(*) FROM jsonb_object_keys(p_data))<>4 THEN RAISE EXCEPTION 'Invalid project fields' USING ERRCODE='22023'; END IF;
  FOREACH k IN ARRAY ARRAY['establishment_id','cost_center_id'] LOOP
   IF p_data->k IS DISTINCT FROM 'null'::jsonb AND (jsonb_typeof(p_data->k) IS DISTINCT FROM 'number' OR p_data->>k !~ '^[1-9][0-9]{0,17}$') THEN RAISE EXCEPTION 'Invalid relation identifier' USING ERRCODE='22023'; END IF;
  END LOOP;
  e:=(p_data->>'establishment_id')::bigint;c:=(p_data->>'cost_center_id')::bigint;
  -- Only own active manual drafts in the same company are admissible here.
  IF e IS NOT NULL THEN
   PERFORM 1 FROM core.establishment WHERE company_id=p_company AND id=e AND created_by=who AND active AND source_type='manual' AND source_document_id IS NULL AND validation_status='draft' AND deleted_at IS NULL FOR SHARE;
   IF NOT FOUND THEN RAISE EXCEPTION 'Establishment unavailable' USING ERRCODE='42501'; END IF;
  END IF;
  IF c IS NOT NULL THEN
   PERFORM 1 FROM core.cost_center WHERE company_id=p_company AND id=c AND created_by=who AND active AND source_type='manual' AND source_document_id IS NULL AND validation_status='draft' AND deleted_at IS NULL FOR SHARE;
   IF NOT FOUND THEN RAISE EXCEPTION 'Cost center unavailable' USING ERRCODE='42501'; END IF;
  END IF;
 ELSE
  IF (SELECT count(*) FROM jsonb_object_keys(p_data))<>2 THEN RAISE EXCEPTION 'Unexpected reference fields' USING ERRCODE='22023'; END IF;
 END IF;
 PERFORM set_config('app.user_id',who::text,true);
 IF p_form='core.establishment' THEN
  INSERT INTO core.establishment(company_id,code,name,created_by,updated_by) VALUES(p_company,p_data->>'code',p_data->>'name',who,who) RETURNING id INTO rid;
 ELSIF p_form='core.cost_center' THEN
  INSERT INTO core.cost_center(company_id,code,name,created_by,updated_by) VALUES(p_company,p_data->>'code',p_data->>'name',who,who) RETURNING id INTO rid;
 ELSE
  INSERT INTO core.project(company_id,code,name,establishment_id,cost_center_id,created_by,updated_by) VALUES(p_company,p_data->>'code',p_data->>'name',e,c,who,who) RETURNING id INTO rid;
 END IF;
 SELECT to_jsonb(r) INTO STRICT result FROM cloud4.ref_rows(p_company,who,p_form,0,1,NULL,rid) r;
 RETURN result;
END $$;

CREATE FUNCTION cloud4.ref_rename(p_company bigint,p_form text,p_id bigint,p_version integer,p_name text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; old_name text; old_version integer; result jsonb;
BEGIN
 who:=cloud4.ref_actor(p_company,p_form);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.ref_actor(p_company,p_form);
 IF p_id IS NULL OR p_id NOT BETWEEN 1 AND 999999999999999999 OR p_version IS NULL OR p_version NOT BETWEEN 1 AND 2147483646 OR NOT cloud4.ref_name_ok(p_name) THEN RAISE EXCEPTION 'Invalid amendment' USING ERRCODE='22023'; END IF;
 IF p_form='core.establishment' THEN
  SELECT name,row_version INTO old_name,old_version FROM core.establishment WHERE company_id=p_company AND id=p_id AND created_by=who AND active AND source_type='manual' AND source_document_id IS NULL AND validation_status='draft' AND deleted_at IS NULL FOR UPDATE;
 ELSIF p_form='core.cost_center' THEN
  SELECT name,row_version INTO old_name,old_version FROM core.cost_center WHERE company_id=p_company AND id=p_id AND created_by=who AND active AND source_type='manual' AND source_document_id IS NULL AND validation_status='draft' AND deleted_at IS NULL FOR UPDATE;
 ELSE
  SELECT name,row_version INTO old_name,old_version FROM core.project WHERE company_id=p_company AND id=p_id AND created_by=who AND source_type='manual' AND source_document_id IS NULL AND validation_status='draft' AND deleted_at IS NULL AND status='planned' FOR UPDATE;
 END IF;
 IF NOT FOUND THEN RAISE EXCEPTION 'Reference unavailable' USING ERRCODE='42501'; END IF;
 IF old_version<>p_version THEN RAISE EXCEPTION 'Stale reference version' USING ERRCODE='55000'; END IF;
 IF old_name IS DISTINCT FROM p_name THEN
  PERFORM set_config('app.user_id',who::text,true);
  IF p_form='core.establishment' THEN UPDATE core.establishment SET name=p_name WHERE company_id=p_company AND id=p_id AND row_version=p_version;
  ELSIF p_form='core.cost_center' THEN UPDATE core.cost_center SET name=p_name WHERE company_id=p_company AND id=p_id AND row_version=p_version;
  ELSE UPDATE core.project SET name=p_name WHERE company_id=p_company AND id=p_id AND row_version=p_version; END IF;
  IF NOT FOUND THEN RAISE EXCEPTION 'Stale reference version' USING ERRCODE='55000'; END IF;
 END IF;
 SELECT to_jsonb(r) INTO STRICT result FROM cloud4.ref_rows(p_company,who,p_form,0,1,NULL,p_id) r;
 RETURN result;
END $$;
REVOKE ALL ON FUNCTION cloud4.ref_actor(bigint,text),cloud4.ref_rows(bigint,bigint,text,bigint,integer,text,bigint),cloud4.ref_name_ok(text),cloud4.ref_list(bigint,text,bigint,integer,text),cloud4.ref_create(bigint,text,jsonb),cloud4.ref_rename(bigint,text,bigint,integer,text) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_pref_operator,diavifin_v5_ref_operator;
GRANT EXECUTE ON FUNCTION cloud4.ref_list(bigint,text,bigint,integer,text),cloud4.ref_create(bigint,text,jsonb),cloud4.ref_rename(bigint,text,bigint,integer,text) TO diavifin_v5_ref_operator;
COMMIT;

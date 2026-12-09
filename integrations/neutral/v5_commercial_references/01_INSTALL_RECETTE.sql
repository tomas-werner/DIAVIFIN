-- V5 Alpha commercial references. Synthetic Cloud4 only, after both earlier V5 lots.
-- Install before fixtures. No production grant, no pilot connection.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.login_scope') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regprocedure('cloud4.ref_name_ok(text)') IS NULL
 OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='diavifin_v5_ref_operator')
 OR EXISTS(SELECT 1 FROM core.organization)
 OR (SELECT count(*) FROM configuration.form_definition WHERE enabled AND target_schema='operations' AND code='operations.'||target_table AND target_table IN ('warehouse','party','item'))<>3 THEN
  RAISE EXCEPTION 'Fresh isolated Cloud4 normalized recipe required';
 END IF;
END $$;
CREATE ROLE diavifin_v5_comref_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_comref_operator;

CREATE FUNCTION cloud4.comref_actor(p_company bigint,p_form text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE n integer;
BEGIN
 IF p_company IS NULL OR p_company NOT BETWEEN 1 AND 999999999999999999
 OR p_form IS NULL OR p_form NOT IN ('operations.warehouse','operations.party','operations.item')
 OR NOT pg_has_role(session_user,'diavifin_v5_comref_operator','MEMBER') THEN
  RAISE EXCEPTION 'Commercial reference scope denied' USING ERRCODE='42501'; END IF;
 PERFORM 1 FROM configuration.form_definition WHERE code=p_form AND enabled AND target_schema='operations' AND code='operations.'||target_table AND entry_mode IN ('form','both') FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Commercial reference catalogue denied' USING ERRCODE='42501'; END IF;
 PERFORM 1 FROM configuration.form_field WHERE form_code=p_form AND NOT read_only AND
 ((field_name='code' AND input_type='text')
 OR (p_form IN ('operations.warehouse','operations.item') AND field_name='name' AND input_type='text')
 OR (p_form='operations.warehouse' AND field_name='establishment_id' AND input_type='relation')
 OR (p_form='operations.party' AND ((field_name='legal_name' AND input_type='text') OR (field_name IN ('is_customer','is_supplier') AND input_type='checkbox')))
 OR (p_form='operations.item' AND ((field_name='unit' AND input_type='text') OR (field_name='item_type' AND input_type='select' AND settings->'options'='["goods","service","property","material","other"]'::jsonb))))
 ORDER BY field_name FOR SHARE;
 GET DIAGNOSTICS n=ROW_COUNT;
 IF n<>(CASE WHEN p_form='operations.warehouse' THEN 3 ELSE 4 END) THEN RAISE EXCEPTION 'Commercial reference field scope changed' USING ERRCODE='42501'; END IF;
 RETURN cloud4.actor(p_company,ARRAY['analyst']);
END $$;

-- Private fixed-table projection; never expose actor selectors or physical table identifiers to callers.
CREATE FUNCTION cloud4.comref_rows(p_company bigint,p_who bigint,p_form text,p_after bigint,p_limit integer,p_code text,p_id bigint)
RETURNS TABLE(id bigint,payload jsonb) LANGUAGE sql VOLATILE SET search_path=pg_catalog AS $$
 SELECT w.id,jsonb_build_object('id',w.id,'code',w.code,'name',w.name,'establishment_id',w.establishment_id,'row_version',w.row_version)
 FROM operations.warehouse w WHERE p_form='operations.warehouse' AND w.company_id=p_company AND w.created_by=p_who AND w.id>p_after AND (p_code IS NULL OR w.code=p_code) AND (p_id IS NULL OR w.id=p_id) AND w.source_type='manual' AND w.source_document_id IS NULL AND w.validation_status='draft' AND w.deleted_at IS NULL
 UNION ALL
 SELECT t.id,jsonb_build_object('id',t.id,'code',t.code,'legal_name',t.legal_name,'is_customer',t.is_customer,'is_supplier',t.is_supplier,'row_version',t.row_version)
 FROM operations.party t WHERE p_form='operations.party' AND t.company_id=p_company AND t.created_by=p_who AND t.id>p_after AND (p_code IS NULL OR t.code=p_code) AND (p_id IS NULL OR t.id=p_id) AND t.source_type='manual' AND t.source_document_id IS NULL AND t.validation_status='draft' AND t.deleted_at IS NULL
 UNION ALL
 SELECT i.id,jsonb_build_object('id',i.id,'code',i.code,'name',i.name,'item_type',i.item_type,'unit',i.unit,'row_version',i.row_version)
 FROM operations.item i WHERE p_form='operations.item' AND i.company_id=p_company AND i.created_by=p_who AND i.id>p_after AND (p_code IS NULL OR i.code=p_code) AND (p_id IS NULL OR i.id=p_id) AND i.source_type='manual' AND i.source_document_id IS NULL AND i.validation_status='draft' AND i.deleted_at IS NULL AND i.active
 ORDER BY 1 LIMIT p_limit;
$$;

CREATE FUNCTION cloud4.comref_list(p_company bigint,p_form text,p_after bigint,p_limit integer,p_code text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; result jsonb; last_id bigint; more boolean;
BEGIN
 who:=cloud4.comref_actor(p_company,p_form);
 IF p_after IS NULL OR p_after NOT BETWEEN 0 AND 999999999999999999 OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100
 OR (p_code IS NOT NULL AND p_code !~ '^[A-Z0-9][A-Z0-9_-]{0,63}$') THEN
  RAISE EXCEPTION 'Invalid reference page' USING ERRCODE='22023'; END IF;
 WITH candidates AS MATERIALIZED (SELECT r.* FROM cloud4.comref_rows(p_company,who,p_form,p_after,p_limit+1,p_code,NULL) r),
 page AS (SELECT * FROM candidates ORDER BY id LIMIT p_limit)
 SELECT coalesce(jsonb_agg(page.payload ORDER BY page.id),'[]'::jsonb),max(page.id),(SELECT count(*)>p_limit FROM candidates)
 INTO result,last_id,more FROM page;
 RETURN jsonb_build_object('form_code',p_form,'rows',result,'next_after_id',CASE WHEN more THEN last_id ELSE NULL END);
END $$;

CREATE FUNCTION cloud4.comref_create(p_company bigint,p_form text,p_data jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; rid bigint; e bigint; label_key text; result jsonb;
BEGIN
 who:=cloud4.comref_actor(p_company,p_form);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.comref_actor(p_company,p_form);
 IF jsonb_typeof(p_data) IS DISTINCT FROM 'object' OR octet_length(p_data::text)>8192 THEN RAISE EXCEPTION 'Invalid reference object' USING ERRCODE='22023'; END IF;
 label_key:=CASE WHEN p_form='operations.party' THEN 'legal_name' ELSE 'name' END;
 IF jsonb_typeof(p_data->'code') IS DISTINCT FROM 'string' OR p_data->>'code' !~ '^[A-Z0-9][A-Z0-9_-]{0,63}$'
 OR jsonb_typeof(p_data->label_key) IS DISTINCT FROM 'string' OR NOT cloud4.ref_name_ok(p_data->>label_key) THEN
  RAISE EXCEPTION 'Invalid reference fields' USING ERRCODE='22023'; END IF;
 IF p_form='operations.warehouse' THEN
  IF NOT (p_data ?& ARRAY['code','name','establishment_id']) OR (SELECT count(*) FROM jsonb_object_keys(p_data))<>3 THEN RAISE EXCEPTION 'Invalid warehouse fields' USING ERRCODE='22023'; END IF;
  IF p_data->'establishment_id' IS DISTINCT FROM 'null'::jsonb AND (jsonb_typeof(p_data->'establishment_id') IS DISTINCT FROM 'number' OR p_data->>'establishment_id' !~ '^[1-9][0-9]{0,17}$') THEN RAISE EXCEPTION 'Invalid establishment' USING ERRCODE='22023'; END IF;
  e:=(p_data->>'establishment_id')::bigint;
  IF e IS NOT NULL THEN
   PERFORM 1 FROM core.establishment WHERE company_id=p_company AND id=e AND created_by=who AND active AND source_type='manual' AND source_document_id IS NULL AND validation_status='draft' AND deleted_at IS NULL FOR SHARE;
   IF NOT FOUND THEN RAISE EXCEPTION 'Establishment unavailable' USING ERRCODE='42501'; END IF;
  END IF;
 ELSIF p_form='operations.party' THEN
  IF NOT (p_data ?& ARRAY['code','legal_name','is_customer','is_supplier']) OR (SELECT count(*) FROM jsonb_object_keys(p_data))<>4
  OR jsonb_typeof(p_data->'is_customer') IS DISTINCT FROM 'boolean' OR jsonb_typeof(p_data->'is_supplier') IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'Invalid party fields' USING ERRCODE='22023'; END IF;
  IF NOT ((p_data->>'is_customer')::boolean OR (p_data->>'is_supplier')::boolean) THEN RAISE EXCEPTION 'At least one party role required' USING ERRCODE='22023'; END IF;
 ELSE
  IF NOT (p_data ?& ARRAY['code','name','item_type','unit']) OR (SELECT count(*) FROM jsonb_object_keys(p_data))<>4
  OR jsonb_typeof(p_data->'item_type') IS DISTINCT FROM 'string' OR p_data->>'item_type' NOT IN ('goods','service','property','material','other')
  OR jsonb_typeof(p_data->'unit') IS DISTINCT FROM 'string' OR NOT cloud4.ref_name_ok(p_data->>'unit') OR length(p_data->>'unit')>40 THEN RAISE EXCEPTION 'Invalid item fields' USING ERRCODE='22023'; END IF;
 END IF;
 PERFORM set_config('app.user_id',who::text,true);
 IF p_form='operations.warehouse' THEN
  INSERT INTO operations.warehouse(company_id,code,name,establishment_id,created_by,updated_by) VALUES(p_company,p_data->>'code',p_data->>'name',e,who,who) RETURNING id INTO rid;
 ELSIF p_form='operations.party' THEN
  INSERT INTO operations.party(company_id,code,legal_name,is_customer,is_supplier,created_by,updated_by) VALUES(p_company,p_data->>'code',p_data->>'legal_name',(p_data->>'is_customer')::boolean,(p_data->>'is_supplier')::boolean,who,who) RETURNING id INTO rid;
 ELSE
  INSERT INTO operations.item(company_id,code,name,item_type,unit,created_by,updated_by) VALUES(p_company,p_data->>'code',p_data->>'name',p_data->>'item_type',p_data->>'unit',who,who) RETURNING id INTO rid;
 END IF;
 SELECT r.payload INTO STRICT result FROM cloud4.comref_rows(p_company,who,p_form,0,1,NULL,rid) r;
 RETURN result;
END $$;

CREATE FUNCTION cloud4.comref_rename(p_company bigint,p_form text,p_id bigint,p_version integer,p_name text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; old_name text; old_version integer; n integer; result jsonb;
BEGIN
 who:=cloud4.comref_actor(p_company,p_form);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.comref_actor(p_company,p_form);
 IF p_id IS NULL OR p_id NOT BETWEEN 1 AND 999999999999999999 OR p_version IS NULL OR p_version NOT BETWEEN 1 AND 2147483646 OR NOT cloud4.ref_name_ok(p_name) THEN RAISE EXCEPTION 'Invalid amendment' USING ERRCODE='22023'; END IF;
 IF p_form='operations.warehouse' THEN
  SELECT name,row_version INTO old_name,old_version FROM operations.warehouse WHERE company_id=p_company AND id=p_id AND created_by=who AND source_type='manual' AND source_document_id IS NULL AND validation_status='draft' AND deleted_at IS NULL FOR UPDATE;
 ELSIF p_form='operations.party' THEN
  SELECT legal_name,row_version INTO old_name,old_version FROM operations.party WHERE company_id=p_company AND id=p_id AND created_by=who AND source_type='manual' AND source_document_id IS NULL AND validation_status='draft' AND deleted_at IS NULL FOR UPDATE;
 ELSE
  SELECT name,row_version INTO old_name,old_version FROM operations.item WHERE company_id=p_company AND id=p_id AND created_by=who AND source_type='manual' AND source_document_id IS NULL AND validation_status='draft' AND deleted_at IS NULL AND active FOR UPDATE;
 END IF;
 IF NOT FOUND THEN RAISE EXCEPTION 'Reference unavailable' USING ERRCODE='42501'; END IF;
 IF old_version<>p_version THEN RAISE EXCEPTION 'Stale reference version' USING ERRCODE='55000'; END IF;
 IF old_name IS DISTINCT FROM p_name THEN
  PERFORM set_config('app.user_id',who::text,true);
  IF p_form='operations.warehouse' THEN UPDATE operations.warehouse SET name=p_name,updated_by=who WHERE company_id=p_company AND id=p_id AND row_version=p_version;
  ELSIF p_form='operations.party' THEN UPDATE operations.party SET legal_name=p_name,updated_by=who WHERE company_id=p_company AND id=p_id AND row_version=p_version;
  ELSE UPDATE operations.item SET name=p_name,updated_by=who WHERE company_id=p_company AND id=p_id AND row_version=p_version;
  END IF;
  GET DIAGNOSTICS n=ROW_COUNT;
  IF n<>1 THEN RAISE EXCEPTION 'Unexpected update count' USING ERRCODE='55000'; END IF;
 END IF;
 SELECT r.payload INTO STRICT result FROM cloud4.comref_rows(p_company,who,p_form,0,1,NULL,p_id) r;
 IF (result->>'row_version')::integer <> (CASE WHEN old_name IS DISTINCT FROM p_name THEN p_version+1 ELSE p_version END) THEN RAISE EXCEPTION 'Unexpected reference version' USING ERRCODE='55000'; END IF;
 RETURN result;
END $$;
REVOKE ALL ON FUNCTION cloud4.comref_actor(bigint,text),cloud4.comref_rows(bigint,bigint,text,bigint,integer,text,bigint),cloud4.comref_list(bigint,text,bigint,integer,text),cloud4.comref_create(bigint,text,jsonb),cloud4.comref_rename(bigint,text,bigint,integer,text) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_pref_operator,diavifin_v5_ref_operator,diavifin_v5_comref_operator;
GRANT EXECUTE ON FUNCTION cloud4.comref_list(bigint,text,bigint,integer,text),cloud4.comref_create(bigint,text,jsonb),cloud4.comref_rename(bigint,text,bigint,integer,text) TO diavifin_v5_comref_operator;
COMMIT;

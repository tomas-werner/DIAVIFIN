-- V5 Alpha / isolated Cloud4 synthetic recipe ONLY; never deploy to production.
-- Run after official normalized Cloud4 recipe installation, before fixtures.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.login_scope') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL
 OR EXISTS(SELECT 1 FROM core.organization)
 OR NOT EXISTS(SELECT 1 FROM configuration.form_definition WHERE code='core.project' AND enabled AND target_schema='core' AND target_table='project')
 OR (SELECT count(*) FROM configuration.form_field WHERE form_code='core.project' AND field_name IN ('code','name'))<>2 THEN
  RAISE EXCEPTION 'Fresh isolated Cloud4 normalized recipe required';
 END IF;
END $$;
CREATE ROLE diavifin_v5_pref_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_pref_operator;
-- Dedicated grant is independent of journal privileges. The actor is always derived
-- from the individual SQL login. This is not the final application auth/RLS model.
CREATE FUNCTION cloud4.pref_actor(p_company bigint,p_form text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF p_form IS DISTINCT FROM 'core.project' OR NOT pg_has_role(session_user,'diavifin_v5_pref_operator','MEMBER') THEN
  RAISE EXCEPTION 'Preference scope denied' USING ERRCODE='42501';
 END IF;
 PERFORM 1 FROM configuration.form_definition WHERE code=p_form AND enabled AND target_schema='core' AND target_table='project' FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Preference scope denied' USING ERRCODE='42501'; END IF;
 PERFORM 1 FROM configuration.form_field WHERE form_code=p_form AND field_name IN ('code','name') ORDER BY field_name FOR SHARE;
 IF (SELECT count(*) FROM configuration.form_field WHERE form_code=p_form AND field_name IN ('code','name'))<>2 THEN
  RAISE EXCEPTION 'Preference catalogue changed' USING ERRCODE='42501';
 END IF;
 RETURN cloud4.actor(p_company,ARRAY['analyst','reviewer','director']);
END $$;
CREATE FUNCTION cloud4.pref_validate(p_views jsonb) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE v jsonb; l jsonb; kv record; item jsonb; col text; names text[]:=ARRAY[]::text[]; cols text[];
BEGIN
 IF jsonb_typeof(p_views) IS DISTINCT FROM 'array' OR octet_length(p_views::text)>65536 THEN
  RAISE EXCEPTION 'Invalid preference views' USING ERRCODE='22023'; END IF;
 IF jsonb_array_length(p_views)>12 THEN RAISE EXCEPTION 'Too many views' USING ERRCODE='22023'; END IF;
 FOR v IN SELECT value FROM jsonb_array_elements(p_views) LOOP
  IF jsonb_typeof(v) IS DISTINCT FROM 'object' THEN RAISE EXCEPTION 'Invalid view' USING ERRCODE='22023'; END IF;
  IF NOT (v ?& ARRAY['name','columns','limit','sort','descending','layout']) OR (SELECT count(*) FROM jsonb_object_keys(v))<>6
   OR jsonb_typeof(v->'name') IS DISTINCT FROM 'string' OR length(v->>'name') NOT BETWEEN 1 AND 60
   OR v->>'name'<>btrim(v->>'name') OR v->>'name' ~ '[[:cntrl:]]' OR v->>'name' IN ('__proto__','constructor','prototype')
   OR v->>'name'=ANY(names) OR jsonb_typeof(v->'columns') IS DISTINCT FROM 'array'
   OR jsonb_typeof(v->'limit') IS DISTINCT FROM 'number' OR v->>'limit' NOT IN ('15','30','60','100')
   OR jsonb_typeof(v->'sort') IS DISTINCT FROM 'string' OR v->>'sort' NOT IN ('','code','name')
   OR jsonb_typeof(v->'descending') IS DISTINCT FROM 'boolean' OR (v->>'sort'='' AND v->>'descending'='true') THEN
   RAISE EXCEPTION 'Invalid view fields' USING ERRCODE='22023'; END IF;
  names:=array_append(names,v->>'name'); cols:=ARRAY[]::text[];
  IF jsonb_array_length(v->'columns') NOT BETWEEN 1 AND 2 THEN RAISE EXCEPTION 'Invalid column count' USING ERRCODE='22023'; END IF;
  FOR item IN SELECT value FROM jsonb_array_elements(v->'columns') LOOP
   col:=item#>>'{}';
   IF jsonb_typeof(item) IS DISTINCT FROM 'string' OR col NOT IN ('code','name') OR col=ANY(cols) THEN
    RAISE EXCEPTION 'Forbidden or duplicate column' USING ERRCODE='22023'; END IF;
   cols:=array_append(cols,col);
  END LOOP;
  l:=v->'layout';
  IF jsonb_typeof(l) IS DISTINCT FROM 'object' THEN RAISE EXCEPTION 'Invalid layout' USING ERRCODE='22023'; END IF;
  IF NOT (l ?& ARRAY['widths','pin','quality']) OR (SELECT count(*) FROM jsonb_object_keys(l))<>3
   OR jsonb_typeof(l->'widths') IS DISTINCT FROM 'object' OR jsonb_typeof(l->'pin') IS DISTINCT FROM 'number'
   OR l->>'pin' NOT IN ('0','1','2','3') OR jsonb_typeof(l->'quality') IS DISTINCT FROM 'boolean' THEN
   RAISE EXCEPTION 'Invalid layout fields' USING ERRCODE='22023'; END IF;
  FOR kv IN SELECT key,value FROM jsonb_each(l->'widths') LOOP
   IF kv.key NOT IN ('code','name') OR jsonb_typeof(kv.value) IS DISTINCT FROM 'number' OR kv.value::text !~ '^[0-9]{2,3}$' THEN
    RAISE EXCEPTION 'Invalid width' USING ERRCODE='22023'; END IF;
   IF kv.value::text::integer NOT BETWEEN 90 AND 420 THEN RAISE EXCEPTION 'Invalid width' USING ERRCODE='22023'; END IF;
  END LOOP;
 END LOOP;
END $$;
-- Read only our namespace. Existing unrelated JSON is never returned or replaced.
CREATE FUNCTION cloud4.pref_document(p_preferences jsonb) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE doc jsonb;
BEGIN
 IF jsonb_typeof(p_preferences) IS DISTINCT FROM 'object' THEN RAISE EXCEPTION 'Invalid stored preferences' USING ERRCODE='55000'; END IF;
 IF NOT (p_preferences ? 'grid_v1') THEN RETURN jsonb_build_object('contract','diavifin.grid-layouts.v1','revision',0,'views','[]'::jsonb); END IF;
 doc:=p_preferences->'grid_v1';
 IF jsonb_typeof(doc) IS DISTINCT FROM 'object' THEN RAISE EXCEPTION 'Invalid stored layout' USING ERRCODE='55000'; END IF;
 IF NOT (doc ?& ARRAY['contract','revision','views']) OR (SELECT count(*) FROM jsonb_object_keys(doc))<>3
 OR doc->'contract' IS DISTINCT FROM '"diavifin.grid-layouts.v1"'::jsonb
 OR jsonb_typeof(doc->'revision') IS DISTINCT FROM 'number' OR doc->>'revision' !~ '^[1-9][0-9]{0,9}$' THEN
  RAISE EXCEPTION 'Unknown stored layout; manual reconciliation required' USING ERRCODE='55000'; END IF;
 IF (doc->>'revision')::bigint>2147483646 THEN RAISE EXCEPTION 'Stored revision exhausted' USING ERRCODE='55000'; END IF;
 PERFORM cloud4.pref_validate(doc->'views');
 RETURN doc;
END $$;
CREATE FUNCTION cloud4.pref_read(p_company bigint,p_form text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; doc jsonb;
BEGIN
 who:=cloud4.pref_actor(p_company,p_form);
 SELECT preferences INTO doc FROM configuration.form_preference WHERE company_id=p_company AND form_code=p_form AND user_id=who;
 IF NOT FOUND THEN doc:='{}'::jsonb; END IF;
 RETURN cloud4.pref_document(doc);
END $$;
CREATE FUNCTION cloud4.pref_save(p_company bigint,p_form text,p_revision integer,p_views jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; rid bigint; prior jsonb; doc jsonb; updated jsonb;
BEGIN
 who:=cloud4.pref_actor(p_company,p_form);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.pref_actor(p_company,p_form);
 IF p_revision IS NULL OR p_revision NOT BETWEEN 0 AND 2147483645 THEN RAISE EXCEPTION 'Invalid revision' USING ERRCODE='22023'; END IF;
 PERFORM cloud4.pref_validate(p_views);
 SELECT id,preferences INTO rid,prior FROM configuration.form_preference WHERE company_id=p_company AND form_code=p_form AND user_id=who FOR UPDATE;
 IF NOT FOUND THEN prior:='{}'::jsonb; END IF;
 doc:=cloud4.pref_document(prior);
 IF (doc->>'revision')::integer<>p_revision THEN RAISE EXCEPTION 'Stale preference revision' USING ERRCODE='55000'; END IF;
 -- A repeat at the same revision with identical views need not generate an audit event.
 IF doc->'views'=p_views THEN RETURN doc; END IF;
 doc:=jsonb_build_object('contract','diavifin.grid-layouts.v1','revision',p_revision+1,'views',p_views);
 updated:=jsonb_set(prior,'{grid_v1}',doc,true);
 PERFORM set_config('app.user_id',who::text,true);
 IF rid IS NULL THEN
  INSERT INTO configuration.form_preference(company_id,form_code,user_id,preferences) VALUES(p_company,p_form,who,updated);
 ELSE
  UPDATE configuration.form_preference SET preferences=updated,updated_at=clock_timestamp()
  WHERE id=rid AND company_id=p_company AND form_code=p_form AND user_id=who AND preferences=prior;
  IF NOT FOUND THEN RAISE EXCEPTION 'Stale preference document' USING ERRCODE='55000'; END IF;
 END IF;
 RETURN doc;
END $$;
REVOKE ALL ON FUNCTION cloud4.pref_actor(bigint,text),cloud4.pref_validate(jsonb),cloud4.pref_document(jsonb),cloud4.pref_read(bigint,text),cloud4.pref_save(bigint,text,integer,jsonb) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_pref_operator;
GRANT EXECUTE ON FUNCTION cloud4.pref_read(bigint,text),cloud4.pref_save(bigint,text,integer,jsonb) TO diavifin_v5_pref_operator;
COMMIT;

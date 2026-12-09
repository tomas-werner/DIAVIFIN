-- V5 Alpha: isolated synthetic Cloud4 accounting setup only. Install before fixtures.
-- No production migration, no journal entry, no activation, no closure.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.login_scope') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regprocedure('cloud4.comref_list(bigint,text,bigint,integer,text)') IS NULL
 OR to_regprocedure('cloud4.ref_name_ok(text)') IS NULL
 OR EXISTS(SELECT 1 FROM core.organization)
 OR (SELECT count(*) FROM configuration.form_definition WHERE enabled AND code=target_schema||'.'||target_table AND code IN ('accounting.account','accounting.journal','core.fiscal_year','core.period'))<>4 THEN
  RAISE EXCEPTION 'Fresh isolated Cloud4 normalized recipe required';
 END IF;
END $$;
CREATE ROLE diavifin_v5_acctsetup_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_acctsetup_operator;

CREATE FUNCTION cloud4.acctsetup_actor(p_company bigint,p_form text,p_write boolean) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE n integer;
BEGIN
 IF p_company IS NULL OR p_company NOT BETWEEN 1 AND 999999999999999999 OR p_form IS NULL
 OR p_form NOT IN ('accounting.account','accounting.journal','core.fiscal_year','core.period') OR p_write IS NULL
 OR (p_write AND p_form NOT IN ('accounting.account','accounting.journal'))
 OR NOT pg_has_role(session_user,'diavifin_v5_acctsetup_operator','MEMBER') THEN
  RAISE EXCEPTION 'Accounting setup scope denied' USING ERRCODE='42501'; END IF;
 PERFORM 1 FROM configuration.form_definition WHERE code=p_form AND enabled AND code=target_schema||'.'||target_table AND (NOT p_write OR entry_mode IN ('form','both')) FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Accounting catalogue denied' USING ERRCODE='42501'; END IF;
 IF p_write THEN
  PERFORM 1 FROM configuration.form_field WHERE form_code=p_form AND NOT read_only AND
   ((field_name IN ('code','name') AND input_type='text')
   OR (p_form='accounting.account' AND ((field_name='account_class' AND input_type='text') OR (field_name='parent_id' AND input_type='relation') OR (field_name='active' AND input_type='checkbox') OR (field_name='nature' AND input_type='select' AND settings->'options'='["asset","liability","equity","expense","income","other"]'::jsonb) OR (field_name='expected_side' AND input_type='select' AND settings->'options'='["debit","credit","mixed"]'::jsonb)))
   OR (p_form='accounting.journal' AND field_name='journal_type' AND input_type='text')) ORDER BY field_name FOR SHARE;
  GET DIAGNOSTICS n=ROW_COUNT;
  IF n<>(CASE WHEN p_form='accounting.account' THEN 7 ELSE 3 END) THEN RAISE EXCEPTION 'Accounting field scope changed' USING ERRCODE='42501'; END IF;
 END IF;
 RETURN cloud4.actor(p_company,ARRAY['analyst']);
END $$;

-- Fixed-table projections only; this private function is not granted to operators.
CREATE FUNCTION cloud4.acctsetup_rows(p_company bigint,p_who bigint,p_form text,p_after bigint,p_limit integer,p_key text,p_year bigint,p_id bigint)
RETURNS TABLE(id bigint,payload jsonb) LANGUAGE sql VOLATILE SET search_path=pg_catalog AS $$
 SELECT a.id,jsonb_build_object('id',a.id,'code',a.code,'name',a.name,'account_class',a.account_class,'parent_id',a.parent_id,'nature',a.nature,'expected_side',a.expected_side,'active',a.active,'validation_status',a.validation_status,'row_version',a.row_version)
 FROM accounting.account a WHERE p_form='accounting.account' AND a.company_id=p_company AND a.id>p_after AND (p_key IS NULL OR a.code=p_key) AND (p_id IS NULL OR a.id=p_id) AND a.deleted_at IS NULL
 AND ((a.active AND a.validation_status='validated') OR (NOT a.active AND a.validation_status='draft' AND a.created_by=p_who AND a.source_type='manual' AND a.source_document_id IS NULL))
 UNION ALL
 SELECT j.id,jsonb_build_object('id',j.id,'code',j.code,'name',j.name,'journal_type',j.journal_type,'validation_status',j.validation_status,'row_version',j.row_version)
 FROM accounting.journal j WHERE p_form='accounting.journal' AND j.company_id=p_company AND j.id>p_after AND (p_key IS NULL OR j.code=p_key) AND (p_id IS NULL OR j.id=p_id) AND j.deleted_at IS NULL
 AND (j.validation_status='validated' OR (j.validation_status='draft' AND j.created_by=p_who AND j.source_type='manual' AND j.source_document_id IS NULL))
 UNION ALL
 SELECT y.id,jsonb_build_object('id',y.id,'label',y.label,'start_date',y.start_date,'end_date',y.end_date,'closed',y.closed)
 FROM core.fiscal_year y WHERE p_form='core.fiscal_year' AND y.company_id=p_company AND y.id>p_after AND (p_key IS NULL OR y.label=p_key) AND (p_id IS NULL OR y.id=p_id)
 UNION ALL
 SELECT p.id,jsonb_build_object('id',p.id,'label',p.label,'fiscal_year_id',p.fiscal_year_id,'period_type',p.period_type,'start_date',p.start_date,'end_date',p.end_date,'closed',p.closed)
 FROM core.period p WHERE p_form='core.period' AND p.company_id=p_company AND p.fiscal_year_id=p_year AND p.id>p_after AND (p_key IS NULL OR p.label=p_key) AND (p_id IS NULL OR p.id=p_id)
 ORDER BY 1 LIMIT p_limit;
$$;

CREATE FUNCTION cloud4.acctsetup_list(p_company bigint,p_form text,p_after bigint,p_limit integer,p_key text,p_year bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; result jsonb; last_id bigint; more boolean;
BEGIN
 who:=cloud4.acctsetup_actor(p_company,p_form,false);
 IF p_after IS NULL OR p_after NOT BETWEEN 0 AND 999999999999999999 OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100
 OR (p_key IS NOT NULL AND NOT cloud4.ref_name_ok(p_key)) OR (p_form<>'core.period' AND p_year IS NOT NULL)
 OR (p_form='core.period' AND (p_year IS NULL OR p_year NOT BETWEEN 1 AND 999999999999999999)) THEN RAISE EXCEPTION 'Invalid accounting page' USING ERRCODE='22023'; END IF;
 IF p_form='core.period' THEN
  PERFORM 1 FROM core.fiscal_year WHERE company_id=p_company AND id=p_year FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Fiscal year unavailable' USING ERRCODE='42501'; END IF;
 END IF;
 WITH candidates AS MATERIALIZED (SELECT r.* FROM cloud4.acctsetup_rows(p_company,who,p_form,p_after,p_limit+1,p_key,p_year,NULL) r), page AS (SELECT * FROM candidates ORDER BY id LIMIT p_limit)
 SELECT coalesce(jsonb_agg(page.payload ORDER BY page.id),'[]'::jsonb),max(page.id),(SELECT count(*)>p_limit FROM candidates) INTO result,last_id,more FROM page;
 RETURN jsonb_build_object('form_code',p_form,'rows',result,'next_after_id',CASE WHEN more THEN last_id ELSE NULL END);
END $$;

-- Counts only. Different period types can legitimately overlap. No closure or calendar change.
CREATE FUNCTION cloud4.acctsetup_calendar(p_company bigint,p_year bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; y core.fiscal_year%ROWTYPE; n bigint; nc bigint; nb bigint; no bigint; ny bigint;
BEGIN
 who:=cloud4.acctsetup_actor(p_company,'core.fiscal_year',false);
 PERFORM cloud4.acctsetup_actor(p_company,'core.period',false);
 IF p_year IS NULL OR p_year NOT BETWEEN 1 AND 999999999999999999 THEN RAISE EXCEPTION 'Invalid fiscal year' USING ERRCODE='22023'; END IF;
 SELECT * INTO y FROM core.fiscal_year WHERE company_id=p_company AND id=p_year FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Fiscal year unavailable' USING ERRCODE='42501'; END IF;
 -- A single statement for all diagnostic counts, no materialized external snapshot.
 SELECT count(*),count(*) FILTER(WHERE p.closed),count(*) FILTER(WHERE p.start_date<y.start_date OR p.end_date>y.end_date),
 (SELECT count(*) FROM core.period a JOIN core.period b ON (b.company_id,b.fiscal_year_id,b.period_type)=(a.company_id,a.fiscal_year_id,a.period_type) AND b.id>a.id AND b.start_date<=a.end_date AND a.start_date<=b.end_date WHERE a.company_id=p_company AND a.fiscal_year_id=p_year),
 (SELECT count(*) FROM core.fiscal_year f WHERE f.company_id=p_company AND f.id<>p_year AND f.start_date<=y.end_date AND y.start_date<=f.end_date)
 INTO n,nc,nb,no,ny FROM core.period p WHERE p.company_id=p_company AND p.fiscal_year_id=p_year;
 RETURN jsonb_build_object('year',jsonb_build_object('id',y.id,'label',y.label,'start_date',y.start_date,'end_date',y.end_date,'closed',y.closed),'diagnostics',jsonb_build_object('period_count',n,'closed_periods',nc,'out_of_bounds',nb,'same_type_overlap_pairs',no,'overlapping_years',ny));
END $$;

CREATE FUNCTION cloud4.acctsetup_create(p_company bigint,p_form text,p_data jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; rid bigint; parent bigint; c text; result jsonb;
BEGIN
 who:=cloud4.acctsetup_actor(p_company,p_form,true);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.acctsetup_actor(p_company,p_form,true);
 IF jsonb_typeof(p_data) IS DISTINCT FROM 'object' OR octet_length(p_data::text)>8192 THEN RAISE EXCEPTION 'Invalid reference object' USING ERRCODE='22023'; END IF;
 IF jsonb_typeof(p_data->'code') IS DISTINCT FROM 'string' OR jsonb_typeof(p_data->'name') IS DISTINCT FROM 'string' OR NOT cloud4.ref_name_ok(p_data->>'name') THEN RAISE EXCEPTION 'Invalid reference text' USING ERRCODE='22023'; END IF;
 c:=p_data->>'code';
 PERFORM set_config('app.user_id',who::text,true);
 IF p_form='accounting.account' THEN
  IF NOT (p_data ?& ARRAY['code','name','nature','expected_side','parent_id']) OR (SELECT count(*) FROM jsonb_object_keys(p_data))<>5
  OR c !~ '^[0-9]{1,16}$' OR jsonb_typeof(p_data->'nature') IS DISTINCT FROM 'string' OR (p_data->>'nature') NOT IN ('asset','liability','equity','expense','income','other')
  OR jsonb_typeof(p_data->'expected_side') IS DISTINCT FROM 'string' OR (p_data->>'expected_side') NOT IN ('debit','credit','mixed') THEN RAISE EXCEPTION 'Invalid account fields' USING ERRCODE='22023'; END IF;
  IF jsonb_typeof(p_data->'parent_id') IS DISTINCT FROM 'null' THEN
   IF jsonb_typeof(p_data->'parent_id') IS DISTINCT FROM 'number' OR (p_data->>'parent_id') !~ '^[1-9][0-9]{0,17}$' THEN RAISE EXCEPTION 'Invalid parent identifier' USING ERRCODE='22023'; END IF;
   parent:=(p_data->>'parent_id')::bigint;
   PERFORM 1 FROM accounting.account a WHERE a.company_id=p_company AND a.id=parent AND a.deleted_at IS NULL AND a.account_class=left(c,1) AND length(a.code)<length(c) AND left(c,length(a.code))=a.code
   AND ((a.active AND a.validation_status='validated') OR (NOT a.active AND a.validation_status='draft' AND a.created_by=who AND a.source_type='manual' AND a.source_document_id IS NULL)) FOR SHARE;
   IF NOT FOUND THEN RAISE EXCEPTION 'Account parent unavailable or not a strict prefix' USING ERRCODE='42501'; END IF;
  END IF;
  INSERT INTO accounting.account(company_id,code,name,account_class,nature,expected_side,parent_id,active,source_type,validation_status,created_by,updated_by)
  VALUES(p_company,c,p_data->>'name',left(c,1),p_data->>'nature',p_data->>'expected_side',parent,false,'manual','draft',who,who) RETURNING id INTO rid;
 ELSE
  IF NOT (p_data ?& ARRAY['code','name','journal_type']) OR (SELECT count(*) FROM jsonb_object_keys(p_data))<>3
  OR c !~ '^[A-Z0-9][A-Z0-9_-]{0,15}$' OR jsonb_typeof(p_data->'journal_type') IS DISTINCT FROM 'string' OR (p_data->>'journal_type') NOT IN ('purchase','sale','bank','cash','general','opening')
  OR (c='AN' AND p_data->>'journal_type'<>'opening') THEN RAISE EXCEPTION 'Invalid journal fields' USING ERRCODE='22023'; END IF;
  INSERT INTO accounting.journal(company_id,code,name,journal_type,source_type,validation_status,created_by,updated_by)
  VALUES(p_company,c,p_data->>'name',p_data->>'journal_type','manual','draft',who,who) RETURNING id INTO rid;
 END IF;
 SELECT r.payload INTO STRICT result FROM cloud4.acctsetup_rows(p_company,who,p_form,0,1,NULL,NULL,rid) r;
 RETURN result;
END $$;

CREATE FUNCTION cloud4.acctsetup_rename(p_company bigint,p_form text,p_id bigint,p_version integer,p_name text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; old_name text; old_version integer; n integer; result jsonb;
BEGIN
 who:=cloud4.acctsetup_actor(p_company,p_form,true);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.acctsetup_actor(p_company,p_form,true);
 IF p_id IS NULL OR p_id NOT BETWEEN 1 AND 999999999999999999 OR p_version IS NULL OR p_version NOT BETWEEN 1 AND 2147483646 OR NOT cloud4.ref_name_ok(p_name) THEN RAISE EXCEPTION 'Invalid amendment' USING ERRCODE='22023'; END IF;
 IF p_form='accounting.account' THEN
  SELECT name,row_version INTO old_name,old_version FROM accounting.account WHERE company_id=p_company AND id=p_id AND created_by=who AND NOT active AND validation_status='draft' AND source_type='manual' AND source_document_id IS NULL AND deleted_at IS NULL FOR UPDATE;
 ELSE
  SELECT name,row_version INTO old_name,old_version FROM accounting.journal WHERE company_id=p_company AND id=p_id AND created_by=who AND validation_status='draft' AND source_type='manual' AND source_document_id IS NULL AND deleted_at IS NULL FOR UPDATE;
 END IF;
 IF NOT FOUND THEN RAISE EXCEPTION 'Accounting draft unavailable' USING ERRCODE='42501'; END IF;
 IF old_version<>p_version THEN RAISE EXCEPTION 'Stale reference version' USING ERRCODE='55000'; END IF;
 IF old_name IS DISTINCT FROM p_name THEN
  -- A draft must not already be used in a financial entry, even if a fixture administrator bypassed the service.
  IF (p_form='accounting.account' AND EXISTS(SELECT 1 FROM accounting.journal_line WHERE company_id=p_company AND account_id=p_id))
  OR (p_form='accounting.journal' AND EXISTS(SELECT 1 FROM accounting.journal_entry WHERE company_id=p_company AND journal_id=p_id)) THEN RAISE EXCEPTION 'Referenced accounting draft' USING ERRCODE='42501'; END IF;
  PERFORM set_config('app.user_id',who::text,true);
  IF p_form='accounting.account' THEN UPDATE accounting.account SET name=p_name,updated_by=who WHERE company_id=p_company AND id=p_id AND row_version=p_version;
  ELSE UPDATE accounting.journal SET name=p_name,updated_by=who WHERE company_id=p_company AND id=p_id AND row_version=p_version;
  END IF;
  GET DIAGNOSTICS n=ROW_COUNT;
  IF n<>1 THEN RAISE EXCEPTION 'Unexpected update count' USING ERRCODE='55000'; END IF;
 END IF;
 SELECT r.payload INTO STRICT result FROM cloud4.acctsetup_rows(p_company,who,p_form,0,1,NULL,NULL,p_id) r;
 IF (result->>'row_version')::integer <> (CASE WHEN old_name IS DISTINCT FROM p_name THEN p_version+1 ELSE p_version END) THEN RAISE EXCEPTION 'Unexpected reference version' USING ERRCODE='55000'; END IF;
 RETURN result;
END $$;
REVOKE ALL ON FUNCTION cloud4.acctsetup_actor(bigint,text,boolean),cloud4.acctsetup_rows(bigint,bigint,text,bigint,integer,text,bigint,bigint),cloud4.acctsetup_list(bigint,text,bigint,integer,text,bigint),cloud4.acctsetup_calendar(bigint,bigint),cloud4.acctsetup_create(bigint,text,jsonb),cloud4.acctsetup_rename(bigint,text,bigint,integer,text) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_pref_operator,diavifin_v5_ref_operator,diavifin_v5_comref_operator,diavifin_v5_acctsetup_operator;
GRANT EXECUTE ON FUNCTION cloud4.acctsetup_list(bigint,text,bigint,integer,text,bigint),cloud4.acctsetup_calendar(bigint,bigint),cloud4.acctsetup_create(bigint,text,jsonb),cloud4.acctsetup_rename(bigint,text,bigint,integer,text) TO diavifin_v5_acctsetup_operator;
COMMIT;

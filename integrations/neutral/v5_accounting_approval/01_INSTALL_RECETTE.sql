-- V5 Alpha synthetic Cloud4 only. Never install on a live or pilot database.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.login_scope') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regprocedure('cloud4.acctsetup_create(bigint,text,jsonb)') IS NULL
 OR EXISTS(SELECT 1 FROM core.organization) THEN
  RAISE EXCEPTION 'Fresh isolated Cloud4 recipe required';
 END IF;
END $$;
CREATE ROLE diavifin_v5_acctreview_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_acctreview_operator;

CREATE FUNCTION cloud4.acctreview_actor(p_company bigint,p_form text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF p_company IS NULL OR p_company NOT BETWEEN 1 AND 999999999999999999 OR p_form IS NULL
 OR p_form NOT IN ('accounting.account','accounting.journal','core.fiscal_year','core.period')
 OR NOT pg_has_role(session_user,'diavifin_v5_acctreview_operator','MEMBER') THEN
  RAISE EXCEPTION 'Accounting reviewer scope denied' USING ERRCODE='42501'; END IF;
 PERFORM 1 FROM configuration.form_definition WHERE code=p_form AND enabled AND code=target_schema||'.'||target_table AND entry_mode IN ('form','both') FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Catalogue scope denied' USING ERRCODE='42501'; END IF;
 RETURN cloud4.actor(p_company,ARRAY['reviewer']);
END $$;

-- Fixed, bounded projection; private helper, never granted to a login.
CREATE FUNCTION cloud4.acctreview_row(p_company bigint,p_form text,p_id bigint) RETURNS jsonb
LANGUAGE sql VOLATILE SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object('id',a.id,'code',a.code,'name',a.name,'account_class',a.account_class,'parent_id',a.parent_id,'nature',a.nature,'expected_side',a.expected_side,'active',a.active,'validation_status',a.validation_status,'row_version',a.row_version,'created_by',a.created_by)
 FROM accounting.account a WHERE p_form='accounting.account' AND a.company_id=p_company AND a.id=p_id AND a.deleted_at IS NULL AND a.source_type='manual' AND a.source_document_id IS NULL AND a.created_by IS NOT NULL AND a.auxiliary_type IS NULL AND ((NOT a.active AND a.validation_status='draft') OR (a.active AND a.validation_status='validated'))
 UNION ALL
 SELECT jsonb_build_object('id',j.id,'code',j.code,'name',j.name,'journal_type',j.journal_type,'validation_status',j.validation_status,'row_version',j.row_version,'created_by',j.created_by)
 FROM accounting.journal j WHERE p_form='accounting.journal' AND j.company_id=p_company AND j.id=p_id AND j.deleted_at IS NULL AND j.source_type='manual' AND j.source_document_id IS NULL AND j.created_by IS NOT NULL AND j.validation_status IN ('draft','validated');
$$;

CREATE FUNCTION cloud4.acctreview_inspect(p_company bigint,p_form text,p_id bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; result jsonb;
BEGIN
 who:=cloud4.acctreview_actor(p_company,p_form);
 IF p_form NOT IN ('accounting.account','accounting.journal') OR p_id IS NULL OR p_id NOT BETWEEN 1 AND 999999999999999999 THEN
  RAISE EXCEPTION 'Invalid reference scope' USING ERRCODE='22023'; END IF;
 result:=cloud4.acctreview_row(p_company,p_form,p_id);
 IF result IS NULL THEN RAISE EXCEPTION 'Reference unavailable' USING ERRCODE='42501'; END IF;
 RETURN result;
END $$;

-- The reviewer approves the exact version read, not a mutable payload or user ID.
CREATE FUNCTION cloud4.acctreview_approve(p_company bigint,p_form text,p_id bigint,p_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; before_row jsonb; result jsonb; n integer;
BEGIN
 who:=cloud4.acctreview_actor(p_company,p_form);
 IF p_form NOT IN ('accounting.account','accounting.journal') OR p_id IS NULL OR p_id NOT BETWEEN 1 AND 999999999999999999 OR p_version IS NULL OR p_version NOT BETWEEN 1 AND 2147483646 THEN
  RAISE EXCEPTION 'Invalid approval scope' USING ERRCODE='22023'; END IF;
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.acctreview_actor(p_company,p_form);
 IF p_form='accounting.account' THEN
  PERFORM 1 FROM accounting.account WHERE company_id=p_company AND id=p_id FOR UPDATE;
 ELSE
  PERFORM 1 FROM accounting.journal WHERE company_id=p_company AND id=p_id FOR UPDATE;
 END IF;
 before_row:=cloud4.acctreview_row(p_company,p_form,p_id);
 IF before_row IS NULL OR (before_row->>'created_by')::bigint=who THEN
  RAISE EXCEPTION 'Reference unavailable or self approval denied' USING ERRCODE='42501'; END IF;
 IF before_row->>'validation_status'<>'draft' OR (before_row->>'row_version')::integer<>p_version THEN
  RAISE EXCEPTION 'Draft or version changed' USING ERRCODE='55000'; END IF;
 PERFORM set_config('app.user_id',who::text,true);
 IF p_form='accounting.account' THEN
  -- A structural synthetic check only, not a certification of the CGNC.
  IF before_row->>'code' !~ '^[0-9]{1,16}$' OR before_row->>'account_class'<>left(before_row->>'code',1)
  OR NOT cloud4.ref_name_ok(before_row->>'name') OR before_row->>'expected_side' IS NULL
  OR EXISTS(SELECT 1 FROM accounting.journal_line WHERE company_id=p_company AND account_id=p_id) THEN
   RAISE EXCEPTION 'Ineligible accounting draft' USING ERRCODE='23514'; END IF;
  IF before_row->>'parent_id' IS NOT NULL THEN
   PERFORM 1 FROM accounting.account a WHERE a.company_id=p_company AND a.id=(before_row->>'parent_id')::bigint AND a.active AND a.validation_status='validated' AND a.deleted_at IS NULL AND a.account_class=before_row->>'account_class' AND length(a.code)<length(before_row->>'code') AND left(before_row->>'code',length(a.code))=a.code FOR SHARE;
   IF NOT FOUND THEN RAISE EXCEPTION 'Parent must be validated first' USING ERRCODE='23514'; END IF;
  END IF;
  UPDATE accounting.account SET active=true,validation_status='validated',updated_by=who WHERE company_id=p_company AND id=p_id AND row_version=p_version AND NOT active AND validation_status='draft';
 ELSE
  IF before_row->>'code' !~ '^[A-Z0-9][A-Z0-9_-]{0,15}$' OR NOT cloud4.ref_name_ok(before_row->>'name') OR before_row->>'journal_type' NOT IN ('purchase','sale','bank','cash','general','opening') OR (before_row->>'code'='AN' AND before_row->>'journal_type'<>'opening')
  OR EXISTS(SELECT 1 FROM accounting.journal_entry WHERE company_id=p_company AND journal_id=p_id) THEN
   RAISE EXCEPTION 'Ineligible journal draft' USING ERRCODE='23514'; END IF;
  UPDATE accounting.journal SET validation_status='validated',updated_by=who WHERE company_id=p_company AND id=p_id AND row_version=p_version AND validation_status='draft';
 END IF;
 GET DIAGNOSTICS n=ROW_COUNT;
 IF n<>1 THEN RAISE EXCEPTION 'Unexpected update count' USING ERRCODE='55000'; END IF;
 result:=cloud4.acctreview_row(p_company,p_form,p_id);
 IF result IS DISTINCT FROM (before_row||jsonb_build_object('validation_status','validated','row_version',p_version+1)||CASE WHEN p_form='accounting.account' THEN '{"active":true}'::jsonb ELSE '{}'::jsonb END) THEN
  RAISE EXCEPTION 'Unexpected approval readback' USING ERRCODE='55000'; END IF;
 RETURN result;
END $$;

-- Create only a NEW fiscal year and all its calendar-month slices atomically.
-- No modification, closure or reopening of existing periods. Reviewer only.
CREATE FUNCTION cloud4.acctreview_create_calendar(p_company bigint,p_label text,p_start date,p_end date) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; yid bigint; d date; e date; pid bigint; periods jsonb:='[]'::jsonb; actual_periods jsonb; actual_year jsonb;
BEGIN
 who:=cloud4.acctreview_actor(p_company,'core.fiscal_year');
 PERFORM cloud4.acctreview_actor(p_company,'core.period');
 IF p_label IS NULL OR NOT cloud4.ref_name_ok(p_label) OR p_start IS NULL OR p_end IS NULL OR NOT isfinite(p_start) OR NOT isfinite(p_end)
 OR p_start NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31' OR p_end NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31'
 OR p_end<p_start OR p_end-p_start>365 THEN RAISE EXCEPTION 'Invalid fiscal interval' USING ERRCODE='22023'; END IF;
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.acctreview_actor(p_company,'core.fiscal_year');
 PERFORM cloud4.acctreview_actor(p_company,'core.period');
 IF EXISTS(SELECT 1 FROM core.fiscal_year WHERE company_id=p_company AND (label=p_label OR (start_date<=p_end AND end_date>=p_start))) THEN
  RAISE EXCEPTION 'Existing or overlapping fiscal year' USING ERRCODE='23505'; END IF;
 PERFORM set_config('app.user_id',who::text,true);
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date,closed) VALUES(p_company,p_label,p_start,p_end,false) RETURNING id INTO yid;
 d:=p_start;
 WHILE d<=p_end LOOP
  e:=least(p_end,(date_trunc('month',d::timestamp)+interval '1 month'-interval '1 day')::date);
  INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date,closed) VALUES(p_company,yid,to_char(d,'YYYY-MM'),'month',d,e,false) RETURNING id INTO pid;
  periods:=periods||jsonb_build_array(jsonb_build_object('id',pid,'label',to_char(d,'YYYY-MM'),'start_date',d,'end_date',e,'period_type','month','fiscal_year_id',yid,'closed',false));
  d:=e+1;
 END LOOP;
 SELECT jsonb_agg(jsonb_build_object('id',p.id,'label',p.label,'start_date',p.start_date,'end_date',p.end_date,'period_type',p.period_type,'fiscal_year_id',p.fiscal_year_id,'closed',p.closed) ORDER BY p.start_date,p.id) INTO actual_periods FROM core.period p WHERE p.company_id=p_company AND p.fiscal_year_id=yid;
 SELECT jsonb_build_object('id',y.id,'label',y.label,'start_date',y.start_date,'end_date',y.end_date,'closed',y.closed) INTO actual_year FROM core.fiscal_year y WHERE y.company_id=p_company AND y.id=yid;
 IF actual_periods IS DISTINCT FROM periods OR actual_year IS DISTINCT FROM jsonb_build_object('id',yid,'label',p_label,'start_date',p_start,'end_date',p_end,'closed',false)
 OR (SELECT coalesce(sum(end_date-start_date+1),0) FROM core.period WHERE company_id=p_company AND fiscal_year_id=yid)<>p_end-p_start+1 THEN
  RAISE EXCEPTION 'Unexpected calendar readback' USING ERRCODE='55000'; END IF;
 RETURN jsonb_build_object('year',actual_year,'periods',actual_periods);
END $$;
REVOKE ALL ON FUNCTION cloud4.acctreview_actor(bigint,text),cloud4.acctreview_row(bigint,text,bigint),cloud4.acctreview_inspect(bigint,text,bigint),cloud4.acctreview_approve(bigint,text,bigint,integer),cloud4.acctreview_create_calendar(bigint,text,date,date) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_pref_operator,diavifin_v5_ref_operator,diavifin_v5_comref_operator,diavifin_v5_acctsetup_operator,diavifin_v5_acctreview_operator;
GRANT EXECUTE ON FUNCTION cloud4.acctreview_inspect(bigint,text,bigint),cloud4.acctreview_approve(bigint,text,bigint,integer),cloud4.acctreview_create_calendar(bigint,text,date,date) TO diavifin_v5_acctreview_operator;
COMMIT;

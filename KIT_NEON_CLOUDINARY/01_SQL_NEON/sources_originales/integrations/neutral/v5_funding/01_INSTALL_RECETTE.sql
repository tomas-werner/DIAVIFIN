-- V5 Alpha: read-only approved annual source for CAF/funding, isolated recipe.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$' OR current_setting('server_version_num')::int<150000
 OR to_regclass('public.pilot_records') IS NOT NULL OR to_regclass('cloud4.result_decision') IS NULL OR to_regclass('cloud4.closing_decision') IS NULL THEN
  RAISE EXCEPTION 'Isolated Cloud4 funding recipe required'; END IF;
END $$;
CREATE ROLE diavifin_v5_funding_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_funding_reader;
CREATE FUNCTION cloud4.funding_source(p_company bigint,p_year bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE fy core.fiscal_year%ROWTYPE; annual text; result_data jsonb; allocations jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 PERFORM cloud4.lock_company(p_company);
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT * INTO STRICT fy FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_year) AND closed FOR SHARE;
 SELECT r.request_id INTO STRICT annual FROM cloud4.closing_request r JOIN cloud4.closing_decision d USING(company_id,request_id)
 WHERE (r.company_id,r.fiscal_year_id)=(p_company,p_year) AND r.period_id IS NULL AND d.decision='approve';
 SELECT jsonb_build_object('request_id',r.request_id,'entry_id',d.entry_id,'plan',r.plan) INTO STRICT result_data
 FROM cloud4.result_request r JOIN cloud4.result_decision d USING(company_id,request_id)
 JOIN accounting.journal_entry e ON (e.company_id,e.id)=(d.company_id,d.entry_id)
 WHERE (r.company_id,r.fiscal_year_id)=(p_company,p_year) AND r.kind='close' AND d.decision='approve'
 AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL AND e.accounting_date=fy.end_date;
 IF result_data->'plan'->'source'->>'fiscal_year_end' IS DISTINCT FROM fy.end_date::text THEN RAISE EXCEPTION 'Archived result period mismatch'; END IF;
 IF EXISTS(SELECT 1 FROM cloud4.result_request r JOIN cloud4.result_decision d USING(company_id,request_id)
 LEFT JOIN accounting.journal_entry e ON (e.company_id,e.id)=(d.company_id,d.entry_id)
 WHERE (r.company_id,r.fiscal_year_id)=(p_company,p_year) AND r.kind='allocate' AND d.decision='approve'
 AND (e.id IS NULL OR e.posting_state IS DISTINCT FROM 'posted' OR e.validation_status IS DISTINCT FROM 'validated' OR e.deleted_at IS NOT NULL OR e.accounting_date NOT BETWEEN fy.start_date AND fy.end_date)) THEN
  RAISE EXCEPTION 'Allocation source not valid'; END IF;
 SELECT coalesce(jsonb_agg(jsonb_build_object('request_id',r.request_id,'entry_id',d.entry_id,'plan',r.plan) ORDER BY r.request_id),'[]'::jsonb) INTO allocations
 FROM cloud4.result_request r JOIN cloud4.result_decision d USING(company_id,request_id)
 WHERE (r.company_id,r.fiscal_year_id)=(p_company,p_year) AND r.kind='allocate' AND d.decision='approve';
 RETURN jsonb_build_object('recipe_only',true,'company_id',p_company,'fiscal_year_id',p_year,'closure_request_id',annual,'result',result_data,'allocations',allocations);
END $$;
REVOKE ALL ON FUNCTION cloud4.funding_source(bigint,bigint) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_result_operator,diavifin_v5_statement_reader;
GRANT EXECUTE ON FUNCTION cloud4.funding_source(bigint,bigint) TO diavifin_v5_funding_reader;
COMMIT;

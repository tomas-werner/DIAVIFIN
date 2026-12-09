-- V5 Alpha: financial statement source, restricted isolated recipe only.
-- No new tables, no posting and no official statement snapshot publication.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$' OR current_setting('server_version_num')::int<150000
 OR to_regclass('accounting.mapping_rule') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regprocedure('cloud4.ledger_report_opening(bigint,bigint,date,date)') IS NULL THEN
  RAISE EXCEPTION 'Isolated Cloud4 statements recipe required'; END IF;
END $$;
CREATE ROLE diavifin_v5_statement_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_statement_reader;
CREATE FUNCTION cloud4.statement_source(p_company bigint,p_year bigint,p_end date,p_version integer,p_evidence text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE fy core.fiscal_year%ROWTYPE; raw jsonb; mappings jsonb; accounts jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 PERFORM cloud4.lock_company(p_company);
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 IF p_version IS NULL OR p_version<1 OR p_end IS NULL OR p_evidence IS NULL OR length(btrim(p_evidence))=0 OR length(p_evidence)>500 OR p_evidence ~ '[[:cntrl:]]' THEN
  RAISE EXCEPTION 'Mapping version and preclosing evidence required' USING ERRCODE='22023'; END IF;
 SELECT * INTO fy FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_year) FOR SHARE;
 IF NOT FOUND OR p_end NOT BETWEEN fy.start_date AND fy.end_date THEN RAISE EXCEPTION 'Invalid statement period'; END IF;
 -- A preclosing analytical report must not infer the result from already settled accounts.
 -- The explicit attestation is not a substitute for accounting review.
 IF EXISTS(SELECT 1 FROM accounting.journal_entry e JOIN accounting.journal j ON (j.company_id,j.id)=(e.company_id,e.journal_id)
 WHERE e.company_id=p_company AND e.accounting_date BETWEEN fy.start_date AND p_end AND e.posting_state='posted' AND e.deleted_at IS NULL
 AND lower(j.journal_type) IN ('closing','result_closing','year_end_closing','result_transfer')) THEN
  RAISE EXCEPTION 'Result closing journal present; preclosing source required'; END IF;
 raw:=cloud4.ledger_report_opening(p_company,p_year,fy.start_date,p_end);
 -- Include every account with opening or movements, even when its final balance is zero.
 WITH used AS (SELECT (x->>'account_id')::bigint id FROM jsonb_array_elements(raw->'balance') x
 WHERE (x->>'opening_debit')::numeric+(x->>'opening_credit')::numeric+(x->>'movement_debit')::numeric+(x->>'movement_credit')::numeric<>0)
 SELECT coalesce(jsonb_agg(jsonb_build_object('account_id',a.id,'account_code',a.code,'account_class',a.account_class,'validation_status',a.validation_status,'deleted',a.deleted_at IS NOT NULL) ORDER BY a.id),'[]'::jsonb) INTO accounts
 FROM accounting.account a JOIN used u ON u.id=a.id WHERE a.company_id=p_company;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(accounts) a WHERE a->>'validation_status'<>'validated' OR (a->>'deleted')::boolean OR a->>'account_class' NOT IN ('1','2','3','4','5','6','7')) THEN
  RAISE EXCEPTION 'Invalid account or result class 8 present; preclosing source required'; END IF;
 -- Deliberately retain invalid and duplicate candidate rules in the readback so they cannot disappear silently.
 SELECT coalesce(jsonb_agg(jsonb_build_object('rule_id',r.id,'account_id',r.account_id,'statement_type',r.statement_type,'line_code',r.line_code,
 'sign_multiplier',r.sign_multiplier,'allocation_ratio',r.allocation_ratio::text,'mapping_version',r.mapping_version,
 'valid_from',r.valid_from,'valid_until',r.valid_until,'validation_status',r.validation_status,'deleted',r.deleted_at IS NOT NULL,'row_version',r.row_version) ORDER BY r.account_id,r.id),'[]'::jsonb) INTO mappings
 FROM accounting.mapping_rule r WHERE r.company_id=p_company AND r.mapping_version=p_version
 AND EXISTS(SELECT 1 FROM jsonb_array_elements(accounts) a WHERE (a->>'account_id')::bigint=r.account_id);
 IF jsonb_array_length(mappings)>10000 OR EXISTS(SELECT 1 FROM jsonb_array_elements(accounts) a
 WHERE (SELECT count(*) FROM jsonb_array_elements(mappings) m WHERE m->>'account_id'=a->>'account_id')<>1) THEN
  RAISE EXCEPTION 'Exactly one rule per used account required'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(mappings) m WHERE m->>'validation_status'<>'validated' OR (m->>'deleted')::boolean
 OR (m->>'allocation_ratio')::numeric<>1 OR (m->>'valid_from')::date>fy.start_date OR coalesce((m->>'valid_until')::date,p_end)<p_end) THEN
  RAISE EXCEPTION 'Mapping invalid, partial or not valid over full interval'; END IF;
 RETURN jsonb_build_object('recipe_only',true,'company_id',p_company,'fiscal_year_id',p_year,'fiscal_year_end',fy.end_date,
 'mapping_version',p_version,'preclosing_evidence',p_evidence,'ledger',raw,'accounts',accounts,'mappings',mappings);
END $$;
REVOKE ALL ON FUNCTION cloud4.statement_source(bigint,bigint,date,integer,text) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_ledger_reader;
GRANT EXECUTE ON FUNCTION cloud4.statement_source(bigint,bigint,date,integer,text) TO diavifin_v5_statement_reader;
COMMIT;

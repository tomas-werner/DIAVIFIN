-- Physical evidence audit for the disposable budget-unified profile.
-- Does not re-certify the source values or prove production authorization.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog,public;
SET LOCAL statement_timeout='30s';
DO $$
DECLARE m record; p jsonb; proof jsonb; t text; n bigint; expected bigint;
BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' OR to_regclass('public.pilot_workspaces') IS NOT NULL THEN
  RAISE EXCEPTION 'Isolated normalized recipe required';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pilot_bridge.projection_manifest WHERE summary->'rc312_unified' ? 'budget_readback') THEN RAISE EXCEPTION 'Budget evidence missing'; END IF;
 FOR m IN SELECT * FROM pilot_bridge.projection_manifest WHERE summary->'rc312_unified' ? 'budget_readback' LOOP
  p:=m.summary->'rc312_unified'->'budget'; proof:=m.summary->'rc312_unified'->'budget_readback';
  IF jsonb_typeof(p) IS DISTINCT FROM 'object' OR jsonb_typeof(proof) IS DISTINCT FROM 'object' OR p->'approvals_transferred' IS DISTINCT FROM 'false'::jsonb OR p->'production_authorized' IS DISTINCT FROM 'false'::jsonb THEN RAISE EXCEPTION 'Invalid budget evidence'; END IF;
  IF (p->>'comparison_slices')::bigint IS DISTINCT FROM (proof->>'comparisons_verified')::bigint OR coalesce((proof->>'comparisons_verified')::bigint,0)<1 THEN RAISE EXCEPTION 'Budget comparison evidence missing'; END IF;
  FOREACH t IN ARRAY ARRAY['planning.scenario','planning.budget_line'] LOOP
   expected:=CASE WHEN t='planning.scenario' THEN (p->>'scenario_rows')::bigint ELSE (p->>'budget_rows')::bigint END;
   IF expected IS NULL OR expected<1 OR expected IS DISTINCT FROM (CASE WHEN t='planning.scenario' THEN (proof->>'scenario_rows_verified')::bigint ELSE (proof->>'budget_rows_verified')::bigint END) THEN RAISE EXCEPTION 'Budget evidence count mismatch'; END IF;
   EXECUTE format('SELECT count(*) FROM %I.%I WHERE company_id=$1',split_part(t,'.',1),split_part(t,'.',2)) INTO n USING m.company_id;
   IF n IS DISTINCT FROM expected THEN RAISE EXCEPTION 'Budget row count mismatch'; END IF;
   EXECUTE format('SELECT count(*) FROM %I.%I d JOIN pilot_bridge.source_map a ON a.target_table=$1 AND a.target_id=d.id AND a.workspace_id=$2 AND a.source_revision=$3 WHERE d.company_id=$4 AND d.validation_status=''draft'' AND d.source_type=''import'' AND d.deleted_at IS NULL AND a.source_status IN (''draft'',''submitted'',''reviewed'',''approved'')',split_part(t,'.',1),split_part(t,'.',2)) INTO n USING t,m.workspace_id,m.source_revision,m.company_id;
   IF n IS DISTINCT FROM expected OR (SELECT count(*) FROM pilot_bridge.source_map a WHERE a.workspace_id=m.workspace_id AND a.target_table=t) IS DISTINCT FROM expected THEN RAISE EXCEPTION 'Budget mapping or status mismatch'; END IF;
  END LOOP;
  IF EXISTS (SELECT 1 FROM planning.budget_line b WHERE b.company_id=m.company_id AND (b.currency_code<>'MAD' OR b.fx_rate_to_base<>1 OR b.amount::text IN ('NaN','Infinity','-Infinity'))) THEN RAISE EXCEPTION 'Invalid budget amount or currency'; END IF;
  IF EXISTS (SELECT 1 FROM planning.budget_line b WHERE b.company_id=m.company_id AND b.deleted_at IS NULL GROUP BY scenario_id,period_id,account_id,project_id,cost_center_id,plan_type HAVING count(*)>1) THEN RAISE EXCEPTION 'Duplicate budget grain'; END IF;
  IF EXISTS (SELECT 1 FROM accounting.journal_entry e WHERE e.company_id=m.company_id) THEN RAISE EXCEPTION 'Unexpected official posting'; END IF;
 END LOOP;
END $$;
SELECT count(*) AS verified_budget_manifests,false AS production_authorized FROM pilot_bridge.projection_manifest WHERE summary->'rc312_unified' ? 'budget_readback';
ROLLBACK;

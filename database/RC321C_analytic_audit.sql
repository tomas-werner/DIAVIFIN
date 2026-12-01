-- RC32.1C: read-only physical audit of analytic projection (disposable normalized target).
-- Application readback checks exact source values. This SQL checks physical scope,
-- source-map bijection, analytic reference targets and evidence counts after commit.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog,public;
SET LOCAL statement_timeout='30s';
DO $$
DECLARE m record; t text; n bigint; mapped bigint; expected bigint; evidence jsonb; p jsonb;
BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' OR to_regclass('public.pilot_workspaces') IS NOT NULL THEN
  RAISE EXCEPTION 'Isolated normalized recipe required';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified') THEN RAISE EXCEPTION 'Combined projection missing'; END IF;
 FOR m IN SELECT * FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified' LOOP
  p:=m.summary->'rc312_unified'->'analytic';
  evidence:=m.summary->'rc312_unified'->'analytic_readback';
  IF jsonb_typeof(p) IS DISTINCT FROM 'object' OR jsonb_typeof(evidence) IS DISTINCT FROM 'object' OR p->'official_posting' IS DISTINCT FROM 'false'::jsonb THEN
   RAISE EXCEPTION 'Analytic evidence missing';
  END IF;
  mapped:=0;
  FOREACH t IN ARRAY ARRAY['core.establishment','core.cost_center','core.project'] LOOP
   expected:=coalesce((p->'dimension_counts'->>t)::bigint,0);
   -- t is restricted to this constant array, quoted as separate identifiers.
   EXECUTE format('SELECT count(*) FROM %I.%I WHERE company_id=$1',split_part(t,'.',1),split_part(t,'.',2)) INTO n USING m.company_id;
   IF n IS DISTINCT FROM expected THEN RAISE EXCEPTION 'Analytic row count mismatch: %',t; END IF;
   EXECUTE format('SELECT count(*) FROM %I.%I d JOIN pilot_bridge.source_map a ON a.target_table=$1 AND a.target_id=d.id AND a.workspace_id=$2 AND a.source_revision=$3 WHERE d.company_id=$4 AND d.validation_status=''draft'' AND d.source_type=''import'' AND d.deleted_at IS NULL',split_part(t,'.',1),split_part(t,'.',2)) INTO n USING t,m.workspace_id,m.source_revision,m.company_id;
   IF n IS DISTINCT FROM expected OR (SELECT count(*) FROM pilot_bridge.source_map a WHERE a.workspace_id=m.workspace_id AND a.target_table=t) IS DISTINCT FROM expected THEN RAISE EXCEPTION 'Analytic source map mismatch: %',t; END IF;
   mapped:=mapped+n;
  END LOOP;
  IF mapped IS DISTINCT FROM (p->>'dimension_rows')::bigint OR mapped IS DISTINCT FROM (evidence->>'dimension_rows_verified')::bigint THEN RAISE EXCEPTION 'Dimension readback count mismatch'; END IF;
  SELECT count(*) INTO n FROM (
   SELECT project_id,cost_center_id FROM operations.invoice WHERE company_id=m.company_id
   UNION ALL SELECT project_id,cost_center_id FROM operations.invoice_line WHERE company_id=m.company_id
  ) x;
  IF n IS DISTINCT FROM (evidence->>'invoice_rows_verified')::bigint THEN RAISE EXCEPTION 'Invoice readback count mismatch'; END IF;
  SELECT coalesce(sum((project_id IS NOT NULL)::int+(cost_center_id IS NOT NULL)::int),0) INTO n FROM (
   SELECT project_id,cost_center_id FROM operations.invoice WHERE company_id=m.company_id
   UNION ALL SELECT project_id,cost_center_id FROM operations.invoice_line WHERE company_id=m.company_id
  ) x;
  IF n IS DISTINCT FROM (p->>'explicit_invoice_links')::bigint OR n IS DISTINCT FROM (evidence->>'explicit_links_verified')::bigint THEN RAISE EXCEPTION 'Analytic link count mismatch'; END IF;
  IF EXISTS (SELECT 1 FROM (
   SELECT project_id,cost_center_id FROM operations.invoice WHERE company_id=m.company_id
   UNION ALL SELECT project_id,cost_center_id FROM operations.invoice_line WHERE company_id=m.company_id
  ) x WHERE (x.project_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM pilot_bridge.source_map a WHERE a.workspace_id=m.workspace_id AND a.target_table='core.project' AND a.target_id=x.project_id)) OR (x.cost_center_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM pilot_bridge.source_map a WHERE a.workspace_id=m.workspace_id AND a.target_table='core.cost_center' AND a.target_id=x.cost_center_id))) THEN RAISE EXCEPTION 'Analytic reference not mapped'; END IF;
 END LOOP;
END $$;
SELECT count(*) AS verified_analytic_manifests,false AS production_authorized FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified';
ROLLBACK;

-- RC32.1D: independent post-commit audit of journal analytic assignments in recipe only.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog,public;
SET LOCAL statement_timeout='30s';
DO $$
DECLARE m record; p jsonb; evidence jsonb; n bigint; assigned bigint; unassigned bigint;
BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' OR to_regclass('public.pilot_workspaces') IS NOT NULL THEN RAISE EXCEPTION 'Isolated normalized recipe required'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified') THEN RAISE EXCEPTION 'Combined projection missing'; END IF;
 FOR m IN SELECT * FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified' LOOP
  p:=m.summary->'rc312_unified'->'analytic'; evidence:=m.summary->'rc312_unified'->'exact_readback';
  SELECT coalesce(sum((project_id IS NOT NULL)::int+(cost_center_id IS NOT NULL)::int+(establishment_id IS NOT NULL)::int),0),
   count(*) FILTER (WHERE project_id IS NOT NULL OR cost_center_id IS NOT NULL OR establishment_id IS NOT NULL),
   count(*) FILTER (WHERE project_id IS NULL AND cost_center_id IS NULL AND establishment_id IS NULL)
  INTO n,assigned,unassigned FROM ledger_projection.line WHERE (workspace_id,company_id,revision)=(m.workspace_id,m.company_id,m.source_revision);
  IF n IS DISTINCT FROM (p->>'explicit_journal_links')::bigint OR n IS DISTINCT FROM (evidence->>'journal_analytic_links_verified')::bigint
   OR assigned IS DISTINCT FROM (p->>'journal_lines_assigned')::bigint OR unassigned IS DISTINCT FROM (p->>'journal_lines_unassigned')::bigint THEN RAISE EXCEPTION 'Journal analytic count mismatch'; END IF;
  IF EXISTS (SELECT 1 FROM ledger_projection.line l CROSS JOIN LATERAL (VALUES ('core.project',l.project_id),('core.cost_center',l.cost_center_id),('core.establishment',l.establishment_id)) x(target_table,target_id)
   WHERE (l.workspace_id,l.company_id,l.revision)=(m.workspace_id,m.company_id,m.source_revision) AND x.target_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM pilot_bridge.source_map a WHERE (a.workspace_id,a.source_revision,a.target_table,a.target_id)=(m.workspace_id,m.source_revision,x.target_table,x.target_id))) THEN RAISE EXCEPTION 'Unmapped analytic journal reference'; END IF;
 END LOOP;
END $$;
SELECT count(*) AS verified_journal_analytic_manifests,false AS production_authorized FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified';
ROLLBACK;

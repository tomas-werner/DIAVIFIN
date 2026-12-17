-- RC32.1: independent physical audit AFTER unified disposable recipe.
-- This complements exact application readback; it cannot prove source values
-- without the original source. Never apply it to a production database.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog,public;
SET LOCAL statement_timeout='15s';
DO $$
DECLARE m record; proof jsonb; n bigint; fields jsonb; candidates jsonb;
BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' OR to_regclass('public.pilot_records') IS NOT NULL THEN
  RAISE EXCEPTION 'Isolated normalized recipe required';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified') THEN
  RAISE EXCEPTION 'Combined projection manifest missing';
 END IF;
 FOR m IN SELECT * FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified' LOOP
  proof := m.summary->'rc312_unified'->'exact_readback';
  IF jsonb_typeof(proof) IS DISTINCT FROM 'object'
   OR proof->'snapshot_verified' IS DISTINCT FROM 'true'::jsonb
   OR proof->'seal_verified' IS DISTINCT FROM 'true'::jsonb
   OR proof->'binding_verified' IS DISTINCT FROM 'true'::jsonb THEN
    RAISE EXCEPTION 'Exact readback evidence missing';
  END IF;
  IF m.summary->'rc312_unified'->'cutover'->>'status' IS DISTINCT FROM 'blocked'
   OR m.summary->'rc312_unified'->'cutover'->'production_cutover' IS DISTINCT FROM 'false'::jsonb THEN
    RAISE EXCEPTION 'Unexpected cutover authorization';
  END IF;
  SELECT count(*) INTO n FROM pilot_bridge.source_map WHERE workspace_id=m.workspace_id;
  IF n IS DISTINCT FROM (proof->>'source_map_rows')::bigint THEN RAISE EXCEPTION 'Exact map count mismatch'; END IF;
  IF EXISTS (SELECT 1 FROM pilot_bridge.source_map a WHERE a.workspace_id=m.workspace_id
      AND (a.source_revision<>m.source_revision OR a.row_sha256::text !~ '^[0-9a-f]{64}$')) THEN
    RAISE EXCEPTION 'Invalid source map revision or digest';
  END IF;
  -- Optional private source facts must agree with the exact mapped identity.
  -- Values themselves are independently verified against the pilot in Python.
  candidates := coalesce(m.summary->'rc312_unified'->'cutover'->'source_provenance_candidates','{}'::jsonb);
  IF candidates <> '{}'::jsonb OR proof ? 'source_provenance' THEN
    IF to_regclass('pilot_bridge.source_provenance') IS NULL THEN
      RAISE EXCEPTION 'Missing source provenance';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pilot_bridge.source_provenance p
        LEFT JOIN pilot_bridge.source_map a USING (workspace_id,source_id)
        WHERE a.source_id IS NULL OR (p.workspace_id,p.source_revision,p.company_id)
            IS DISTINCT FROM (m.workspace_id,m.source_revision,m.company_id)
           OR (p.target_table,p.target_id) IS DISTINCT FROM (a.target_table,a.target_id)
    ) THEN RAISE EXCEPTION 'Source provenance mapping mismatch'; END IF;
    SELECT count(*) INTO n FROM pilot_bridge.source_provenance;
    SELECT jsonb_object_agg(field, occurrences) INTO fields FROM (
      SELECT field,count(*) AS occurrences FROM (
        SELECT target_table||'.active' AS field FROM pilot_bridge.source_provenance WHERE party_active IS NOT NULL
        UNION ALL
        SELECT target_table||'.source_type' FROM pilot_bridge.source_provenance WHERE original_kind IS NOT NULL
      ) AS facts GROUP BY field
    ) AS totals;
    IF to_jsonb(n) IS DISTINCT FROM proof->'source_provenance'->'rows_checked'
       OR fields IS DISTINCT FROM proof->'source_provenance'->'fields'
       OR fields IS DISTINCT FROM candidates THEN
      RAISE EXCEPTION 'Source provenance counts differ from the manifest';
    END IF;
  ELSIF to_regclass('pilot_bridge.source_provenance') IS NOT NULL THEN
    RAISE EXCEPTION 'Unexpected source provenance table';
  END IF;
  SELECT count(*) INTO n FROM ledger_projection.entry WHERE workspace_id=m.workspace_id;
  IF n IS DISTINCT FROM (proof->>'entry_rows')::bigint THEN RAISE EXCEPTION 'Exact entry count mismatch'; END IF;
  SELECT count(*) INTO n FROM ledger_projection.line WHERE workspace_id=m.workspace_id;
  IF n IS DISTINCT FROM (proof->>'line_rows')::bigint THEN RAISE EXCEPTION 'Exact line count mismatch'; END IF;
  IF EXISTS (SELECT 1 FROM ledger_projection.entry e LEFT JOIN ledger_projection.line l
      ON (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(e.workspace_id,e.company_id,e.revision,e.source_entry_id)
      WHERE e.workspace_id=m.workspace_id
      GROUP BY e.workspace_id,e.company_id,e.revision,e.source_entry_id
      HAVING count(l.source_line_id)<2 OR coalesce(sum(l.debit),0)<>coalesce(sum(l.credit),0)) THEN
    RAISE EXCEPTION 'Individual entry unbalanced or incomplete';
  END IF;
  IF EXISTS (SELECT 1 FROM ledger_projection.entry e WHERE e.workspace_id=m.workspace_id AND (e.company_id,e.revision)<>(m.company_id,m.source_revision))
   OR EXISTS (SELECT 1 FROM ledger_projection.line l WHERE l.workspace_id=m.workspace_id AND (l.company_id,l.revision)<>(m.company_id,m.source_revision)) THEN
    RAISE EXCEPTION 'Unexpected ledger scope or revision';
  END IF;
 END LOOP;
END $$;
SELECT count(*) AS verified_combined_manifests, false AS production_authorized FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified';
ROLLBACK;

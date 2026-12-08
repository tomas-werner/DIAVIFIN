-- RC31.2 independent read-only reconciliation of the combined synthetic recipe.
-- Run only after the unified profile. No actual accounting writes or production authorization.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog,public;
SET LOCAL statement_timeout='15s';
DO $$
DECLARE m record; s record; n bigint; ndebit numeric; ncredit numeric; expected integer;
BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' OR to_regclass('public.pilot_records') IS NOT NULL THEN
  RAISE EXCEPTION 'Isolated normalized recipe required';
 END IF;
 IF to_regclass('pilot_bridge.projection_manifest') IS NULL OR to_regclass('ledger_projection.seal') IS NULL THEN
  RAISE EXCEPTION 'Combined projection unavailable';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified') THEN
  RAISE EXCEPTION 'No combined projection manifest';
 END IF;
 FOR m IN SELECT * FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified' LOOP
  IF (m.summary->'rc312_unified'->>'source_revision')::integer IS DISTINCT FROM m.source_revision OR (m.summary->'rc312_unified'->>'source_state_sha256') IS DISTINCT FROM m.source_state_sha256::text THEN
   RAISE EXCEPTION 'Source revision or hash mismatch';
  END IF;
  SELECT sn.* INTO STRICT s FROM ledger_projection.snapshot sn
   JOIN ledger_projection.seal z ON (z.workspace_id,z.company_id,z.revision)=(sn.workspace_id,sn.company_id,sn.revision)
   WHERE (sn.workspace_id,sn.company_id,sn.revision)=(m.workspace_id,m.company_id,m.source_revision)
     AND sn.source_sha256=m.source_state_sha256::text;
  IF s.entry_count IS DISTINCT FROM (m.summary->'rc312_unified'->>'approved_entries')::integer
   OR s.line_count IS DISTINCT FROM (m.summary->'rc312_unified'->>'approved_lines')::integer
   OR s.total_debit IS DISTINCT FROM (m.summary->'rc312_unified'->>'total_debit')::numeric
   OR s.total_credit IS DISTINCT FROM (m.summary->'rc312_unified'->>'total_credit')::numeric THEN
   RAISE EXCEPTION 'Combined manifest totals mismatch';
  END IF;
  SELECT count(*) INTO n FROM ledger_projection.entry e WHERE (e.workspace_id,e.company_id,e.revision)=(m.workspace_id,m.company_id,m.source_revision);
  IF n<>s.entry_count THEN RAISE EXCEPTION 'Entry count mismatch'; END IF;
  SELECT count(*),coalesce(sum(l.debit),0),coalesce(sum(l.credit),0) INTO n,ndebit,ncredit
   FROM ledger_projection.line l WHERE (l.workspace_id,l.company_id,l.revision)=(m.workspace_id,m.company_id,m.source_revision);
  IF n<>s.line_count OR ndebit<>s.total_debit OR ncredit<>s.total_credit OR ndebit<>ncredit THEN
   RAISE EXCEPTION 'Line count or amount mismatch';
  END IF;
  expected := (m.summary->'rc312_unified'->>'commercial_and_directory_rows')::integer + (m.summary->'rc312_unified'->>'journal_references')::integer
    + coalesce((m.summary->'rc312_unified'->'budget'->>'scenario_rows')::integer,0)
    + coalesce((m.summary->'rc312_unified'->'budget'->>'budget_rows')::integer,0)
    + coalesce((m.summary->'rc312_unified'->'assets'->'counts'->>'operations.fixed_asset')::integer,0)
    + coalesce((m.summary->'rc312_unified'->'assets'->'counts'->>'operations.asset_movement')::integer,0)
    + (SELECT coalesce(sum(value::integer),0) FROM jsonb_each_text(coalesce(m.summary->'rc312_unified'->'import_history'->'counts','{}'::jsonb)))
    + (SELECT coalesce(sum(value::integer),0) FROM jsonb_each_text(coalesce(m.summary->'rc312_unified'->'treasury_history'->'counts','{}'::jsonb)))
    + (SELECT coalesce(sum(value::integer),0) FROM jsonb_each_text(coalesce(m.summary->'rc312_unified'->'analysis_history'->'counts','{}'::jsonb)));
  IF expected IS DISTINCT FROM ((m.summary->'rc312_unified'->'coverage'->>'projected')::integer - s.entry_count - s.line_count) THEN
   RAISE EXCEPTION 'Combined coverage count mismatch';
  END IF;
  SELECT count(*) INTO n FROM pilot_bridge.source_map WHERE workspace_id=m.workspace_id AND source_revision=m.source_revision;
  IF n IS DISTINCT FROM expected::bigint THEN RAISE EXCEPTION 'Source map count mismatch'; END IF;
  IF EXISTS (SELECT 1 FROM pilot_bridge.source_map WHERE workspace_id=m.workspace_id AND source_revision<>m.source_revision) THEN RAISE EXCEPTION 'Mixed source revisions'; END IF;
  IF EXISTS (SELECT 1 FROM ledger_projection.entry e WHERE (e.workspace_id,e.company_id,e.revision)=(m.workspace_id,m.company_id,m.source_revision)
   AND (NOT EXISTS (SELECT 1 FROM pilot_bridge.source_map a WHERE a.workspace_id=m.workspace_id AND a.source_revision=m.source_revision AND a.target_table='accounting.journal' AND a.target_id=e.journal_id)
    OR NOT EXISTS (SELECT 1 FROM pilot_bridge.source_map a WHERE a.workspace_id=m.workspace_id AND a.source_revision=m.source_revision AND a.target_table='core.period' AND a.target_id=e.period_id))) THEN RAISE EXCEPTION 'Journal or period mapping missing'; END IF;
  IF EXISTS (SELECT 1 FROM ledger_projection.line l WHERE (l.workspace_id,l.company_id,l.revision)=(m.workspace_id,m.company_id,m.source_revision)
    AND NOT EXISTS (SELECT 1 FROM pilot_bridge.source_map a WHERE a.workspace_id=m.workspace_id AND a.source_revision=m.source_revision AND a.target_table='accounting.account' AND a.target_id=l.account_id)) THEN RAISE EXCEPTION 'Account mapping missing'; END IF;
  IF jsonb_typeof(m.summary->'rc312_lineage') IS DISTINCT FROM 'array' THEN RAISE EXCEPTION 'Lineage missing'; END IF;
  IF jsonb_array_length(m.summary->'rc312_lineage') IS DISTINCT FROM (m.summary->'rc312_unified'->>'explicit_proposal_links')::integer THEN RAISE EXCEPTION 'Lineage count mismatch'; END IF;
  IF EXISTS (SELECT 1 FROM jsonb_array_elements(m.summary->'rc312_lineage') AS k(x)
    WHERE x->>'source_form' NOT IN ('operations.invoice','treasury.payment')
     OR NOT EXISTS (SELECT 1 FROM pilot_bridge.source_map a WHERE a.workspace_id=m.workspace_id AND a.source_revision=m.source_revision AND a.source_id=x->>'source_id' AND a.target_table=x->>'source_form')
     OR NOT EXISTS (SELECT 1 FROM ledger_projection.entry e WHERE (e.workspace_id,e.company_id,e.revision)=(m.workspace_id,m.company_id,m.source_revision) AND e.source_entry_id=x->>'entry_id')) THEN RAISE EXCEPTION 'Unresolved proposal lineage'; END IF;
  IF EXISTS (SELECT x->>'entry_id' FROM jsonb_array_elements(m.summary->'rc312_lineage') AS k(x) GROUP BY x->>'entry_id' HAVING count(*)>1)
    OR EXISTS (SELECT x->>'source_id' FROM jsonb_array_elements(m.summary->'rc312_lineage') AS k(x) GROUP BY x->>'source_id' HAVING count(*)>1) THEN RAISE EXCEPTION 'Duplicate proposal lineage'; END IF;
  IF EXISTS (SELECT 1 FROM accounting.journal_entry e WHERE e.company_id=m.company_id) THEN RAISE EXCEPTION 'Unexpected official ledger entries'; END IF;
 END LOOP;
END $$;
SELECT count(*) AS verified_combined_manifests, false AS production_authorized FROM pilot_bridge.projection_manifest WHERE summary ? 'rc312_unified';
ROLLBACK;

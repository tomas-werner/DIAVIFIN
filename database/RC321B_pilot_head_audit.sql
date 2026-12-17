-- Independent read-only check, after dedicated disposable PostgreSQL recipe.
-- No migration, no production repair. Run with ON_ERROR_STOP=1.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog,public;
SET LOCAL statement_timeout='30s';
DO $$
BEGIN
 IF current_database() !~ '^diavifin_test_[a-z0-9_]+$' OR to_regclass('public.pilot_records') IS NULL THEN
    RAISE EXCEPTION 'Disposable pilot database required';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pilot_workspaces) THEN RAISE EXCEPTION 'Missing synthetic workspace'; END IF;
 IF EXISTS (
   SELECT 1 FROM pilot_workspaces w
   LEFT JOIN pilot_record_checkpoints cp ON cp.workspace_id=w.id
   LEFT JOIN LATERAL (SELECT revision,state FROM pilot_versions v WHERE v.workspace_id=w.id ORDER BY revision DESC LIMIT 1) v ON true
   WHERE cp.revision IS DISTINCT FROM w.revision OR v.revision IS DISTINCT FROM w.revision OR v.state::jsonb IS DISTINCT FROM w.state::jsonb
 ) THEN RAISE EXCEPTION 'Workspace head/checkpoint mismatch'; END IF;
 IF EXISTS (
   SELECT 1 FROM pilot_record_events e
   WHERE NOT EXISTS (
     SELECT 1 FROM pilot_versions v
     WHERE v.workspace_id=e.workspace_id AND v.revision=e.revision AND v.actor_id=e.actor_id
   )
 ) THEN RAISE EXCEPTION 'Missing revision or event author mismatch'; END IF;
 IF EXISTS (
   WITH historical AS MATERIALIZED (
      SELECT v.workspace_id,v.revision,f.key AS form_code,r->>'id' AS record_id,r AS payload
      FROM pilot_versions v CROSS JOIN LATERAL jsonb_each(v.state::jsonb->'rows') f
      CROSS JOIN LATERAL jsonb_array_elements(f.value) AS x(r)
   )
   SELECT 1 FROM pilot_record_events e
   LEFT JOIN historical h USING(workspace_id,revision,record_id)
   WHERE h.record_id IS NULL OR h.form_code IS DISTINCT FROM e.form_code
      OR h.payload IS DISTINCT FROM e.payload::jsonb
   UNION ALL
   SELECT 1 FROM historical GROUP BY workspace_id,revision,record_id HAVING count(*)<>1
 ) THEN RAISE EXCEPTION 'Historical event content mismatch'; END IF;
 IF EXISTS (
   WITH source AS (
      SELECT w.id AS workspace_id,w.revision AS head_revision,f.key AS form_code,r->>'id' AS record_id,r AS payload
      FROM pilot_workspaces w CROSS JOIN LATERAL jsonb_each(w.state::jsonb->'rows') f
      CROSS JOIN LATERAL jsonb_array_elements(f.value) AS x(r)
   ), latest_event AS (
      SELECT DISTINCT ON (workspace_id,record_id) workspace_id,record_id,revision,form_code,payload
      FROM pilot_record_events ORDER BY workspace_id,record_id,revision DESC
   ), combined AS (
      SELECT s.record_id AS sr,i.record_id AS ir,e.record_id AS er,
       s.head_revision,s.form_code AS sf,i.form_code AS inf,e.form_code AS ef,
       s.payload AS sp,i.payload::jsonb AS ip,e.payload::jsonb AS ep,
       i.company_id,i.fiscal_year_id,i.status,i.deleted,i.revision AS iv,e.revision AS ev
      FROM source s FULL JOIN pilot_records i USING(workspace_id,record_id)
      FULL JOIN latest_event e USING(workspace_id,record_id)
   )
   SELECT 1 FROM combined WHERE sr IS NULL OR ir IS NULL OR er IS NULL
      OR iv<0 OR iv>head_revision OR iv IS DISTINCT FROM ev
      OR sf IS DISTINCT FROM inf OR sf IS DISTINCT FROM ef
      OR sp IS DISTINCT FROM ip OR sp IS DISTINCT FROM ep
      OR company_id IS DISTINCT FROM nullif(sp->>'company','')
      OR fiscal_year_id IS DISTINCT FROM nullif(sp->>'year','')
      OR status IS DISTINCT FROM sp->>'status'
      OR deleted IS DISTINCT FROM CASE jsonb_typeof(sp->'deleted')
         WHEN 'boolean' THEN (sp->>'deleted')::boolean
         WHEN 'string' THEN (sp->>'deleted')<>''
         WHEN 'number' THEN (sp->>'deleted')::numeric<>0
         WHEN 'array' THEN jsonb_array_length(sp->'deleted')<>0
         WHEN 'object' THEN sp->'deleted'<>'{}'::jsonb
         ELSE false END
   UNION ALL
   SELECT 1 FROM source GROUP BY workspace_id,record_id HAVING count(*)<>1
 ) THEN RAISE EXCEPTION 'Pilot record or event content mismatch'; END IF;
END $$;
COMMIT;

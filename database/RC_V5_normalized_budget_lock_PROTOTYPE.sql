-- Recipe-only DDL. Requires the disposable local budget-unified profile.
-- Caller owns the transaction; never run against Neon.
DO $$ BEGIN
 IF current_database()<>'diavifin_test_rc301_budget_unified'
    OR current_user<>'diavifin_test'
    OR inet_server_addr() IS DISTINCT FROM '127.0.0.1'::inet
    OR to_regclass('public.pilot_records') IS NOT NULL
    OR to_regclass('pilot_bridge.projection_manifest') IS NULL
 THEN RAISE EXCEPTION 'Dedicated local budget recipe required'; END IF;
END $$;

CREATE FUNCTION planning.recipe_v5_lock_scenario() RETURNS trigger
 LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN
  IF OLD.validation_status='validated' THEN RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Validated scenario immutable'; END IF;
  RETURN OLD;
 END IF;
 IF TG_OP='INSERT' THEN
  IF NEW.validation_status='validated' THEN RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Validated scenario cannot be inserted'; END IF;
  RETURN NEW;
 END IF;
 IF OLD.validation_status='validated' OR (OLD.company_id,OLD.id) IS DISTINCT FROM (NEW.company_id,NEW.id)
 THEN RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Scenario locked or identity changed'; END IF;
 IF NEW.validation_status='validated' AND
    (NEW.deleted_at IS NOT NULL OR NOT EXISTS(
      SELECT 1 FROM planning.budget_line b WHERE (b.company_id,b.scenario_id)=(NEW.company_id,NEW.id) AND b.deleted_at IS NULL)
     OR EXISTS(SELECT 1 FROM planning.budget_line b
       WHERE (b.company_id,b.scenario_id)=(NEW.company_id,NEW.id) AND b.deleted_at IS NULL AND b.validation_status<>'validated'))
 THEN RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Incomplete scenario'; END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION planning.recipe_v5_lock_line() RETURNS trigger
 LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE co bigint; sc bigint; status core.record_status;
BEGIN
 IF TG_OP='UPDATE' THEN
  IF (OLD.company_id,OLD.scenario_id,OLD.id) IS DISTINCT FROM (NEW.company_id,NEW.scenario_id,NEW.id)
  THEN RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Budget identity cannot change'; END IF;
 END IF;
 IF TG_OP='DELETE' THEN co:=OLD.company_id;sc:=OLD.scenario_id;
 ELSE co:=NEW.company_id;sc:=NEW.scenario_id; END IF;
 -- Write the parent version, not only its row lock: older RR snapshots
 -- must fail serialization instead of validating stale child contents.
 -- audit.touch_row increments row_version even for this no-op assignment.
 UPDATE planning.scenario s SET row_version=s.row_version
 WHERE (s.company_id,s.id)=(co,sc)
   AND s.validation_status<>'validated' AND s.deleted_at IS NULL
 RETURNING s.validation_status INTO status;
 IF NOT FOUND THEN
  RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Parent scenario absent or locked';
 END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;
 RETURN NEW;
END $$;

CREATE TRIGGER recipe_v5_lock_scenario BEFORE INSERT OR UPDATE OR DELETE
 ON planning.scenario FOR EACH ROW EXECUTE FUNCTION planning.recipe_v5_lock_scenario();
CREATE TRIGGER recipe_v5_lock_line BEFORE INSERT OR UPDATE OR DELETE
 ON planning.budget_line FOR EACH ROW EXECUTE FUNCTION planning.recipe_v5_lock_line();

-- Statement-level truncation must not bypass the row-level prototype.
CREATE FUNCTION planning.recipe_v5_no_truncate() RETURNS trigger
 LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 RAISE EXCEPTION USING ERRCODE='PBL01',MESSAGE='Budget truncate forbidden in recipe';
END $$;
CREATE TRIGGER recipe_v5_no_truncate BEFORE TRUNCATE ON planning.scenario
 FOR EACH STATEMENT EXECUTE FUNCTION planning.recipe_v5_no_truncate();
CREATE TRIGGER recipe_v5_no_truncate BEFORE TRUNCATE ON planning.budget_line
 FOR EACH STATEMENT EXECUTE FUNCTION planning.recipe_v5_no_truncate();

-- DISPOSABLE cluster, after creating/copying all 20 pilot tables. Run as migration owner.
-- This script modifies privileges within the synthetic DB and creates one cluster role.
-- No LOGIN password is created or stored. Never run on a shared/production cluster.
BEGIN;
DO $$
DECLARE expected text[] := ARRAY[
  'pilot_users','pilot_sessions','pilot_workspaces','pilot_memberships','pilot_versions',
  'pilot_admin_events','pilot_login_limits','pilot_records','pilot_record_events','pilot_record_checkpoints',
  'pilot_mfa_credentials','pilot_write_policies','pilot_read_policies','pilot_team_tasks','pilot_team_events',
  'pilot_vault_documents','pilot_vault_events','pilot_financial_proofs','pilot_workflow_policies','pilot_group_budget_snapshots'];
  actual text[];
BEGIN
  IF current_database() !~ '^diavifin_test_[a-z0-9_]{1,40}$' THEN RAISE EXCEPTION 'Disposable test database required'; END IF;
  IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname IN ('core','accounting','pilot_bridge')) THEN RAISE EXCEPTION 'Separate pilot database required'; END IF;
  SELECT array_agg(c.relname::text ORDER BY c.relname::text) INTO actual FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p');
  IF actual IS DISTINCT FROM ARRAY(SELECT unnest(expected) ORDER BY 1) THEN RAISE EXCEPTION 'Exact 20-table pilot required'; END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='diavifin_pilot_runtime') THEN RAISE EXCEPTION 'Use a fresh disposable cluster; runtime role already exists'; END IF;
END $$;
CREATE ROLE diavifin_pilot_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
DO $$ BEGIN
  EXECUTE format('REVOKE CONNECT, TEMPORARY ON DATABASE %I FROM PUBLIC',current_database());
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO diavifin_pilot_runtime',current_database());
END $$;
GRANT USAGE ON SCHEMA public TO diavifin_pilot_runtime;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO diavifin_pilot_runtime;
REVOKE UPDATE, DELETE, TRUNCATE ON pilot_workflow_policies, pilot_group_budget_snapshots, pilot_admin_events FROM diavifin_pilot_runtime;
COMMIT;

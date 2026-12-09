-- Install ONLY on a disposable synthetic local Cloud4 instance, after cumulative kit.
-- No production tables, row policies or previous function definitions are changed.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database()<>'diavifin_test_normalized_cloud4'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.login_scope') IS NULL
 OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND left(c.relname,6)='pilot_')
 OR to_regprocedure('cloud4.ledger_report(bigint,bigint,date,date)') IS NULL
 OR to_regprocedure('cloud4.aging_report(bigint,bigint,date)') IS NULL
 OR to_regprocedure('cloud4.bank_reconciliation_report(bigint,bigint,bigint,date)') IS NULL THEN
 RAISE EXCEPTION 'Isolated Cloud4 recipe required'; END IF;
END $$;
CREATE ROLE diavifin_v5_rc054_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_rc054_reader;
GRANT EXECUTE ON FUNCTION cloud4.ledger_report(bigint,bigint,date,date),cloud4.aging_report(bigint,bigint,date),cloud4.bank_reconciliation_report(bigint,bigint,bigint,date) TO diavifin_v5_rc054_reader;
COMMIT;

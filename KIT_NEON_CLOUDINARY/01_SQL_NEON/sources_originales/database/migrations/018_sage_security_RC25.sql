-- RC25: controlled recipe only; PostgreSQL 15+ (security_invoker views).
-- Administrative imports only. Dedicated company-scoped read role; no posting.
BEGIN;
SET LOCAL search_path=pg_catalog,public;
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' THEN RAISE EXCEPTION 'Disposable recipe database required'; END IF;
 IF current_setting('server_version_num')::int < 150000 THEN RAISE EXCEPTION 'PostgreSQL 15+ required'; END IF;
 IF to_regclass('accounting.sage_selection') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL THEN RAISE EXCEPTION 'Normalized RC24 target required'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='diavifin_sage_reader') THEN
  CREATE ROLE diavifin_sage_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
 END IF;
 IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='diavifin_sage_reader' AND (rolcanlogin OR rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)) OR EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname='diavifin_sage_reader') THEN
  RAISE EXCEPTION 'Unsafe sage reader role';
 END IF;
END $$;
CREATE TABLE accounting.sage_reader_scope (
 role_name name PRIMARY KEY,
 company_id bigint NOT NULL REFERENCES core.company(id)
);
REVOKE ALL ON accounting.sage_reader_scope FROM PUBLIC,diavifin_sage_reader;
ALTER TABLE accounting.sage_reader_scope ENABLE ROW LEVEL SECURITY;
CREATE POLICY rc25_own_scope ON accounting.sage_reader_scope FOR SELECT TO diavifin_sage_reader USING (role_name=session_user);
GRANT SELECT ON accounting.sage_reader_scope TO diavifin_sage_reader;

-- Append-only history. Existing selections are baselined, not retroactively certified.
CREATE TABLE accounting.sage_selection_event (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 company_id bigint NOT NULL,
 fiscal_year_id bigint NOT NULL,
 old_batch_id bigint,
 new_batch_id bigint,
 event_type text NOT NULL CHECK(event_type IN ('baseline','insert','update','delete')),
 occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 actor_session name NOT NULL DEFAULT session_user,
 actor_role name NOT NULL DEFAULT current_user,
 FOREIGN KEY(company_id,fiscal_year_id,old_batch_id) REFERENCES accounting.sage_batch(company_id,fiscal_year_id,batch_id),
 FOREIGN KEY(company_id,fiscal_year_id,new_batch_id) REFERENCES accounting.sage_batch(company_id,fiscal_year_id,batch_id),
 CHECK((event_type IN ('baseline','insert') AND old_batch_id IS NULL AND new_batch_id IS NOT NULL)
    OR (event_type='update' AND old_batch_id IS NOT NULL AND new_batch_id IS NOT NULL AND old_batch_id<>new_batch_id)
    OR (event_type='delete' AND old_batch_id IS NOT NULL AND new_batch_id IS NULL))
);
CREATE INDEX rc25_selection_event_idx ON accounting.sage_selection_event(company_id,fiscal_year_id,id);
INSERT INTO accounting.sage_selection_event(company_id,fiscal_year_id,new_batch_id,event_type)
 SELECT company_id,fiscal_year_id,batch_id,'baseline' FROM accounting.sage_selection;
CREATE FUNCTION accounting.rc25_log_selection() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
BEGIN
 IF TG_OP='UPDATE' THEN
  IF (NEW.company_id,NEW.fiscal_year_id) IS DISTINCT FROM (OLD.company_id,OLD.fiscal_year_id) THEN RAISE EXCEPTION 'Selection scope immutable; remove and select explicitly'; END IF;
  IF NEW.batch_id=OLD.batch_id THEN RETURN NEW; END IF;
  INSERT INTO accounting.sage_selection_event(company_id,fiscal_year_id,old_batch_id,new_batch_id,event_type) VALUES(NEW.company_id,NEW.fiscal_year_id,OLD.batch_id,NEW.batch_id,'update');
  RETURN NEW;
 ELSIF TG_OP='INSERT' THEN
  INSERT INTO accounting.sage_selection_event(company_id,fiscal_year_id,new_batch_id,event_type) VALUES(NEW.company_id,NEW.fiscal_year_id,NEW.batch_id,'insert');
  RETURN NEW;
 ELSE
  INSERT INTO accounting.sage_selection_event(company_id,fiscal_year_id,old_batch_id,event_type) VALUES(OLD.company_id,OLD.fiscal_year_id,OLD.batch_id,'delete');
  RETURN OLD;
 END IF;
END $$;
CREATE TRIGGER rc25_selection_log AFTER INSERT OR UPDATE OR DELETE ON accounting.sage_selection FOR EACH ROW EXECUTE FUNCTION accounting.rc25_log_selection();
CREATE FUNCTION accounting.rc25_no_history_mutation() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
BEGIN RAISE EXCEPTION 'Sage selection audit retained'; END $$;
CREATE TRIGGER rc25_event_immutable BEFORE UPDATE OR DELETE ON accounting.sage_selection_event FOR EACH ROW EXECUTE FUNCTION accounting.rc25_no_history_mutation();
CREATE TRIGGER rc25_event_no_truncate BEFORE TRUNCATE ON accounting.sage_selection_event FOR EACH STATEMENT EXECUTE FUNCTION accounting.rc25_no_history_mutation();
CREATE TRIGGER rc25_selection_no_truncate BEFORE TRUNCATE ON accounting.sage_selection FOR EACH STATEMENT EXECUTE FUNCTION accounting.rc25_no_history_mutation();
CREATE TRIGGER rc25_batch_no_truncate BEFORE TRUNCATE ON accounting.sage_batch FOR EACH STATEMENT EXECUTE FUNCTION accounting.rc25_no_history_mutation();
CREATE TRIGGER rc25_line_no_truncate BEFORE TRUNCATE ON accounting.sage_line FOR EACH STATEMENT EXECUTE FUNCTION accounting.rc25_no_history_mutation();
REVOKE ALL ON FUNCTION accounting.rc25_log_selection(),accounting.rc25_no_history_mutation() FROM PUBLIC,diavifin_sage_reader;

-- All six historic views execute as the caller, including nested views.
-- The underlying account/journal catalogs must be scoped as well.
-- Table owner/admin bypass is intentional for the isolated migration role;
-- application logins must not own tables, have BYPASSRLS, or inherit other grants.
REVOKE ALL ON SCHEMA accounting FROM PUBLIC,diavifin_sage_reader;
REVOKE ALL ON ALL TABLES IN SCHEMA accounting FROM PUBLIC,diavifin_sage_reader;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA accounting FROM PUBLIC,diavifin_sage_reader;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA accounting FROM PUBLIC,diavifin_sage_reader;
GRANT USAGE ON SCHEMA accounting TO diavifin_sage_reader;
GRANT SELECT ON accounting.sage_reader_scope TO diavifin_sage_reader;
DO $$ DECLARE t text; v text; BEGIN
 FOREACH t IN ARRAY ARRAY['sage_batch','sage_line','sage_selection','sage_selection_event','account','journal'] LOOP
  EXECUTE format('REVOKE ALL ON accounting.%I FROM PUBLIC,diavifin_sage_reader',t);
  EXECUTE format('ALTER TABLE accounting.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY rc25_sage_company ON accounting.%I FOR SELECT TO diavifin_sage_reader USING (EXISTS (SELECT 1 FROM accounting.sage_reader_scope s WHERE s.role_name=session_user AND s.company_id=%I.company_id))',t,t);
  EXECUTE format('GRANT SELECT ON accounting.%I TO diavifin_sage_reader',t);
 END LOOP;
 FOREACH v IN ARRAY ARRAY['v_sage_batch_control','v_sage_ledger','v_sage_balance','v_sage_active_balance','v_sage_piece_control','v_sage_counterpart_candidates'] LOOP
  EXECUTE format('ALTER VIEW accounting.%I SET (security_invoker=true,security_barrier=true)',v);
  EXECUTE format('REVOKE ALL ON accounting.%I FROM PUBLIC,diavifin_sage_reader',v);
  EXECUTE format('GRANT SELECT ON accounting.%I TO diavifin_sage_reader',v);
 END LOOP;
END $$;
-- Not part of this read contract: official journal entries or entry counterpart views.
REVOKE ALL ON accounting.journal_entry,accounting.journal_line,accounting.v_entry_counterparts FROM PUBLIC,diavifin_sage_reader;
COMMENT ON TABLE accounting.sage_reader_scope IS 'Dedicated login to one company; session_user is authoritative, never a request GUC';
COMMENT ON TABLE accounting.sage_selection_event IS 'Transactional selection history, not an accounting posting or regulatory approval';
COMMIT;

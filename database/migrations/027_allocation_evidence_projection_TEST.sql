-- V5 isolated analytical evidence projection. NOT a production migration.
BEGIN;
SET LOCAL search_path=pg_catalog,public;
DO $$ BEGIN
 IF current_database()<>'diavifin_test_allocation_projection'
 OR current_setting('server_version_num')::integer<150000
 OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regnamespace('core') IS NOT NULL THEN
  RAISE EXCEPTION 'Dedicated empty allocation projection recipe database required';
 END IF;
END $$;
CREATE SCHEMA allocation_projection;
REVOKE ALL ON SCHEMA allocation_projection FROM PUBLIC;
CREATE TABLE allocation_projection.snapshot (
 workspace_id text NOT NULL, revision integer NOT NULL CHECK(revision>=0),
 source_company_id text NOT NULL, source_state_sha256 text NOT NULL CHECK(source_state_sha256 ~ '^[0-9a-f]{64}$'),
 receipt_manifest_sha256 text NOT NULL CHECK(receipt_manifest_sha256 ~ '^[0-9a-f]{64}$'),
 audit_chain_sha256 text NOT NULL CHECK(audit_chain_sha256 ~ '^[0-9a-f]{64}$'),
 receipt_count integer NOT NULL CHECK(receipt_count>=0),
 split_count integer NOT NULL CHECK(split_count>=0),
 event_count integer NOT NULL CHECK(event_count>=0),
 active_debit numeric NOT NULL CHECK(active_debit>=0 AND active_debit<1e20 AND scale(active_debit)<=2),
 active_credit numeric NOT NULL CHECK(active_credit>=0 AND active_credit<1e20 AND scale(active_credit)<=2),
 publication_xid xid8 NOT NULL DEFAULT pg_current_xact_id(),
 PRIMARY KEY(workspace_id,revision)
);
CREATE TABLE allocation_projection.receipt (
 workspace_id text NOT NULL, revision integer NOT NULL, receipt_id text NOT NULL,
 form_code text NOT NULL CHECK(form_code IN ('technical.actual_allocation','technical.actual_allocation_withdrawal')),
 source_status text NOT NULL CHECK(source_status IN ('draft','submitted','reviewed','approved','cancelled','withdrawn')),
 source_year_id text NOT NULL, source_period_id text NOT NULL,
 receipt_digest text NOT NULL CHECK(receipt_digest ~ '^[0-9a-f]{64}$'),
 source_version integer NOT NULL CHECK(source_version>0),
 target_receipt_id text, target_receipt_digest text,
 payload text NOT NULL CHECK(jsonb_typeof(payload::jsonb)='object'),
 PRIMARY KEY(workspace_id,revision,receipt_id),
 UNIQUE(workspace_id,revision,receipt_id,receipt_digest),
 FOREIGN KEY(workspace_id,revision) REFERENCES allocation_projection.snapshot(workspace_id,revision),
 FOREIGN KEY(workspace_id,revision,target_receipt_id,target_receipt_digest)
 REFERENCES allocation_projection.receipt(workspace_id,revision,receipt_id,receipt_digest) DEFERRABLE INITIALLY DEFERRED,
 CHECK((form_code='technical.actual_allocation' AND target_receipt_id IS NULL AND target_receipt_digest IS NULL)
 OR (form_code='technical.actual_allocation_withdrawal' AND target_receipt_id IS NOT NULL AND target_receipt_digest IS NOT NULL AND target_receipt_id<>receipt_id AND source_status<>'withdrawn'))
);
CREATE TABLE allocation_projection.split (
 workspace_id text NOT NULL, revision integer NOT NULL, receipt_id text NOT NULL,
 split_number integer NOT NULL CHECK(split_number>0),
 source_line_id text NOT NULL, source_entry_id text NOT NULL, source_batch_id text NOT NULL,
 source_account_id text NOT NULL, source_project_id text NOT NULL, source_cost_center_id text NOT NULL,
 debit numeric NOT NULL CHECK(debit>=0 AND debit<1e20 AND scale(debit)<=2),
 credit numeric NOT NULL CHECK(credit>=0 AND credit<1e20 AND scale(credit)<=2),
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 payload text NOT NULL CHECK(jsonb_typeof(payload::jsonb)='object'),
 PRIMARY KEY(workspace_id,revision,receipt_id,split_number),
 FOREIGN KEY(workspace_id,revision,receipt_id) REFERENCES allocation_projection.receipt(workspace_id,revision,receipt_id),
 CHECK((debit>0 AND credit=0) OR (credit>0 AND debit=0))
);
CREATE TABLE allocation_projection.event (
 workspace_id text NOT NULL, revision integer NOT NULL, receipt_id text NOT NULL,
 event_revision integer NOT NULL CHECK(event_revision>=0 AND event_revision<=revision),
 actor_id text NOT NULL, event_action text NOT NULL CHECK(event_action IN ('create','submitted','reviewed','approved','draft','archive')),
 event_created bigint NOT NULL CHECK(event_created>=0),
 payload text NOT NULL CHECK(jsonb_typeof(payload::jsonb)='object'),
 PRIMARY KEY(workspace_id,revision,receipt_id,event_revision),
 FOREIGN KEY(workspace_id,revision,receipt_id) REFERENCES allocation_projection.receipt(workspace_id,revision,receipt_id)
);
CREATE FUNCTION allocation_projection.no_mutation() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'Analytical projection history immutable'; END $$;
CREATE FUNCTION allocation_projection.same_transaction() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM allocation_projection.snapshot s WHERE (s.workspace_id,s.revision)=(NEW.workspace_id,NEW.revision) AND s.publication_xid=pg_current_xact_id())
 THEN RAISE EXCEPTION 'Analytical snapshot already sealed'; END IF;
 RETURN NEW;
END $$;
CREATE FUNCTION allocation_projection.stamp() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN NEW.publication_xid=pg_current_xact_id(); RETURN NEW; END $$;
CREATE TRIGGER stamp_snapshot BEFORE INSERT ON allocation_projection.snapshot FOR EACH ROW EXECUTE FUNCTION allocation_projection.stamp();
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['snapshot','receipt','split','event'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_%I BEFORE UPDATE OR DELETE ON allocation_projection.%I FOR EACH ROW EXECUTE FUNCTION allocation_projection.no_mutation()',t,t);
  EXECUTE format('CREATE TRIGGER no_truncate_%I BEFORE TRUNCATE ON allocation_projection.%I FOR EACH STATEMENT EXECUTE FUNCTION allocation_projection.no_mutation()',t,t);
  IF t<>'snapshot' THEN
   EXECUTE format('CREATE TRIGGER same_tx_%I BEFORE INSERT ON allocation_projection.%I FOR EACH ROW EXECUTE FUNCTION allocation_projection.same_transaction()',t,t);
  END IF;
 END LOOP;
END $$;
CREATE FUNCTION allocation_projection.verify_snapshot() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE n bigint; m bigint; e bigint; d numeric; c numeric;
BEGIN
 SELECT count(*) INTO n FROM allocation_projection.receipt r WHERE (r.workspace_id,r.revision)=(NEW.workspace_id,NEW.revision);
 SELECT count(*) INTO m FROM allocation_projection.split s WHERE (s.workspace_id,s.revision)=(NEW.workspace_id,NEW.revision);
 SELECT count(*) INTO e FROM allocation_projection.event x WHERE (x.workspace_id,x.revision)=(NEW.workspace_id,NEW.revision);
 SELECT coalesce(sum(s.debit),0),coalesce(sum(s.credit),0) INTO d,c
 FROM allocation_projection.split s JOIN allocation_projection.receipt r USING(workspace_id,revision,receipt_id)
 WHERE (r.workspace_id,r.revision)=(NEW.workspace_id,NEW.revision) AND r.source_status='approved' AND r.form_code='technical.actual_allocation';
 IF (n,m,e,d,c) IS DISTINCT FROM (NEW.receipt_count::bigint,NEW.split_count::bigint,NEW.event_count::bigint,NEW.active_debit,NEW.active_credit)
 THEN RAISE EXCEPTION 'Analytical projection manifest mismatch'; END IF;
 IF EXISTS(SELECT 1 FROM allocation_projection.receipt r LEFT JOIN allocation_projection.event x USING(workspace_id,revision,receipt_id)
 WHERE (r.workspace_id,r.revision)=(NEW.workspace_id,NEW.revision) GROUP BY r.receipt_id,r.source_version HAVING count(x.event_revision)<>r.source_version)
 THEN RAISE EXCEPTION 'Incomplete receipt history'; END IF;
 IF EXISTS(SELECT 1 FROM allocation_projection.split s JOIN allocation_projection.receipt r USING(workspace_id,revision,receipt_id)
 WHERE (s.workspace_id,s.revision)=(NEW.workspace_id,NEW.revision) AND r.form_code<>'technical.actual_allocation')
 THEN RAISE EXCEPTION 'Invalid withdrawal split'; END IF;
 IF EXISTS(SELECT 1 FROM allocation_projection.split s JOIN allocation_projection.receipt r USING(workspace_id,revision,receipt_id)
 WHERE (s.workspace_id,s.revision)=(NEW.workspace_id,NEW.revision) AND r.source_status='approved'
 GROUP BY s.source_line_id HAVING count(DISTINCT r.receipt_id)>1)
 THEN RAISE EXCEPTION 'Active source line assigned twice'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER verify_manifest AFTER INSERT ON allocation_projection.snapshot DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION allocation_projection.verify_snapshot();
REVOKE ALL ON ALL TABLES IN SCHEMA allocation_projection FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA allocation_projection FROM PUBLIC;
COMMIT;

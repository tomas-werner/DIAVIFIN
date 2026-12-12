-- V5 normalized analytical candidates; disposable recipe only.
BEGIN;
SET LOCAL search_path=pg_catalog,public;
DO $$ BEGIN
 IF current_database()<>'diavifin_test_allocation_normalized'
 OR to_regclass('ledger_projection.seal') IS NULL
 OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regclass('pilot_bridge.projection_manifest') IS NOT NULL
 THEN RAISE EXCEPTION 'Fresh normalized allocation recipe required'; END IF;
END $$;
CREATE SCHEMA allocation_candidate;
REVOKE ALL ON SCHEMA allocation_candidate FROM PUBLIC;
CREATE UNIQUE INDEX allocation_candidate_source_line_ref
 ON ledger_projection.line(workspace_id,company_id,revision,source_line_id,source_entry_id,account_id);
CREATE TABLE allocation_candidate.manifest (
 workspace_id text NOT NULL, company_id bigint NOT NULL, revision integer NOT NULL,
 source_state_sha256 text NOT NULL CHECK(source_state_sha256 ~ '^[0-9a-f]{64}$'),
 receipt_manifest_sha256 text NOT NULL CHECK(receipt_manifest_sha256 ~ '^[0-9a-f]{64}$'),
 audit_chain_sha256 text NOT NULL CHECK(audit_chain_sha256 ~ '^[0-9a-f]{64}$'),
 mapping_sha256 text NOT NULL CHECK(mapping_sha256 ~ '^[0-9a-f]{64}$'),
 audit_events_verified integer NOT NULL CHECK(audit_events_verified>=0),
 receipt_count integer NOT NULL CHECK(receipt_count>=0),
 line_count integer NOT NULL CHECK(line_count>=0),
 active_debit numeric NOT NULL CHECK(active_debit>=0 AND active_debit<1e20 AND scale(active_debit)<=2),
 active_credit numeric NOT NULL CHECK(active_credit>=0 AND active_credit<1e20 AND scale(active_credit)<=2),
 publication_xid xid8 NOT NULL DEFAULT pg_current_xact_id(),
 PRIMARY KEY(workspace_id,company_id,revision),
 FOREIGN KEY(workspace_id,company_id,revision) REFERENCES ledger_projection.snapshot(workspace_id,company_id,revision)
);
CREATE TABLE allocation_candidate.receipt (
 workspace_id text NOT NULL, company_id bigint NOT NULL, revision integer NOT NULL,
 source_receipt_id text NOT NULL, receipt_digest text NOT NULL CHECK(receipt_digest ~ '^[0-9a-f]{64}$'),
 fiscal_year_id bigint NOT NULL, period_id bigint NOT NULL, scenario_id bigint NOT NULL,
 plan_type text NOT NULL CHECK(plan_type IN ('budget','forecast')),
 validation_status text NOT NULL DEFAULT 'draft' CHECK(validation_status='draft'),
 PRIMARY KEY(workspace_id,company_id,revision,source_receipt_id),
 FOREIGN KEY(workspace_id,company_id,revision) REFERENCES allocation_candidate.manifest(workspace_id,company_id,revision),
 FOREIGN KEY(company_id,fiscal_year_id) REFERENCES core.fiscal_year(company_id,id),
 FOREIGN KEY(company_id,period_id) REFERENCES core.period(company_id,id),
 FOREIGN KEY(company_id,scenario_id) REFERENCES planning.scenario(company_id,id)
);
CREATE TABLE allocation_candidate.line (
 workspace_id text NOT NULL, company_id bigint NOT NULL, revision integer NOT NULL,
 source_receipt_id text NOT NULL, split_number integer NOT NULL CHECK(split_number>0),
 source_line_id text NOT NULL, source_entry_id text NOT NULL, account_id bigint NOT NULL,
 project_id bigint NOT NULL, cost_center_id bigint NOT NULL, batch_id bigint NOT NULL,
 debit numeric NOT NULL CHECK(debit>=0 AND debit<1e20 AND scale(debit)<=2),
 credit numeric NOT NULL CHECK(credit>=0 AND credit<1e20 AND scale(credit)<=2),
 source_line_sha256 text NOT NULL CHECK(source_line_sha256 ~ '^[0-9a-f]{64}$'),
 justification text NOT NULL CHECK(length(btrim(justification))>0),
 PRIMARY KEY(workspace_id,company_id,revision,source_receipt_id,split_number),
 UNIQUE(workspace_id,company_id,revision,source_receipt_id,source_line_id,project_id,cost_center_id),
 FOREIGN KEY(workspace_id,company_id,revision,source_receipt_id) REFERENCES allocation_candidate.receipt(workspace_id,company_id,revision,source_receipt_id),
 FOREIGN KEY(workspace_id,company_id,revision,source_line_id,source_entry_id,account_id)
 REFERENCES ledger_projection.line(workspace_id,company_id,revision,source_line_id,source_entry_id,account_id),
 FOREIGN KEY(company_id,project_id) REFERENCES core.project(company_id,id),
 FOREIGN KEY(company_id,cost_center_id) REFERENCES core.cost_center(company_id,id),
 FOREIGN KEY(company_id,batch_id) REFERENCES imports.batch(company_id,id),
 CHECK((debit>0 AND credit=0) OR (credit>0 AND debit=0))
);
CREATE FUNCTION allocation_candidate.no_mutation() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'Candidate projection immutable'; END $$;
CREATE FUNCTION allocation_candidate.same_transaction() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM allocation_candidate.manifest m WHERE (m.workspace_id,m.company_id,m.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision) AND m.publication_xid=pg_current_xact_id())
 THEN RAISE EXCEPTION 'Candidate projection already sealed'; END IF;
 RETURN NEW;
END $$;
CREATE FUNCTION allocation_candidate.stamp() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN NEW.publication_xid=pg_current_xact_id(); RETURN NEW; END $$;
CREATE TRIGGER stamp_manifest BEFORE INSERT ON allocation_candidate.manifest FOR EACH ROW EXECUTE FUNCTION allocation_candidate.stamp();
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['manifest','receipt','line'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_%I BEFORE UPDATE OR DELETE ON allocation_candidate.%I FOR EACH ROW EXECUTE FUNCTION allocation_candidate.no_mutation()',t,t);
  EXECUTE format('CREATE TRIGGER no_truncate_%I BEFORE TRUNCATE ON allocation_candidate.%I FOR EACH STATEMENT EXECUTE FUNCTION allocation_candidate.no_mutation()',t,t);
  IF t<>'manifest' THEN
   EXECUTE format('CREATE TRIGGER same_tx_%I BEFORE INSERT ON allocation_candidate.%I FOR EACH ROW EXECUTE FUNCTION allocation_candidate.same_transaction()',t,t);
  END IF;
 END LOOP;
END $$;
CREATE FUNCTION allocation_candidate.verify_manifest() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE n bigint; m bigint; d numeric; c numeric;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM ledger_projection.snapshot s JOIN ledger_projection.seal z USING(workspace_id,company_id,revision)
   WHERE (s.workspace_id,s.company_id,s.revision,s.source_sha256)=(NEW.workspace_id,NEW.company_id,NEW.revision,NEW.source_state_sha256))
 THEN RAISE EXCEPTION 'Candidate ledger not sealed or source mismatch'; END IF;
 SELECT count(*) INTO n FROM allocation_candidate.receipt r WHERE (r.workspace_id,r.company_id,r.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision);
 SELECT count(*),coalesce(sum(debit),0),coalesce(sum(credit),0) INTO m,d,c
 FROM allocation_candidate.line l WHERE (l.workspace_id,l.company_id,l.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision);
 IF (n,m,d,c) IS DISTINCT FROM (NEW.receipt_count::bigint,NEW.line_count::bigint,NEW.active_debit,NEW.active_credit)
 THEN RAISE EXCEPTION 'Candidate manifest mismatch'; END IF;
 IF EXISTS(SELECT 1 FROM allocation_candidate.receipt r LEFT JOIN allocation_candidate.line l USING(workspace_id,company_id,revision,source_receipt_id)
 WHERE (r.workspace_id,r.company_id,r.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision)
 GROUP BY r.source_receipt_id HAVING count(l.split_number)=0 OR min(l.split_number)<>1 OR max(l.split_number)<>count(l.split_number))
 THEN RAISE EXCEPTION 'Incomplete candidate receipt'; END IF;
 IF EXISTS(SELECT 1 FROM allocation_candidate.line l JOIN ledger_projection.line j USING(workspace_id,company_id,revision,source_line_id,source_entry_id,account_id)
 WHERE (l.workspace_id,l.company_id,l.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision)
 GROUP BY l.source_line_id,j.debit,j.credit
 HAVING count(DISTINCT l.source_receipt_id)<>1 OR sum(l.debit)<>j.debit OR sum(l.credit)<>j.credit)
 THEN RAISE EXCEPTION 'Candidate source line amount or uniqueness mismatch'; END IF;
 IF EXISTS(SELECT 1 FROM allocation_candidate.receipt r JOIN allocation_candidate.line l USING(workspace_id,company_id,revision,source_receipt_id)
 JOIN core.period p ON (p.company_id,p.id)=(r.company_id,r.period_id)
 JOIN planning.scenario s ON (s.company_id,s.id)=(r.company_id,r.scenario_id)
 JOIN ledger_projection.entry e ON (e.workspace_id,e.company_id,e.revision,e.source_entry_id)=(l.workspace_id,l.company_id,l.revision,l.source_entry_id)
 WHERE (r.workspace_id,r.company_id,r.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision)
 AND (p.fiscal_year_id<>r.fiscal_year_id OR p.period_type<>'month' OR p.start_date<s.start_date OR p.end_date>s.end_date OR e.period_id<>r.period_id))
 THEN RAISE EXCEPTION 'Candidate period or scenario mismatch'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER verify_manifest AFTER INSERT ON allocation_candidate.manifest DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION allocation_candidate.verify_manifest();
REVOKE ALL ON ALL TABLES IN SCHEMA allocation_candidate FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA allocation_candidate FROM PUBLIC;
COMMIT;

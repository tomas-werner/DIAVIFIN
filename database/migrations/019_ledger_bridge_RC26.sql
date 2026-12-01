-- RC26: one-way, versioned projection of approved pilot entries. NOT official posting.
BEGIN;
SET LOCAL search_path=pg_catalog,public;
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' OR current_setting('server_version_num')::int<150000 OR to_regclass('accounting.sage_reader_scope') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL THEN RAISE EXCEPTION 'Isolated normalized RC25 recipe required'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='diavifin_ledger_projection_reader') THEN
  CREATE ROLE diavifin_ledger_projection_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='diavifin_ledger_projection_reader' AND (rolcanlogin OR rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)) OR EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname='diavifin_ledger_projection_reader') THEN RAISE EXCEPTION 'Unsafe reader role'; END IF;
END $$;
CREATE SCHEMA ledger_projection;
REVOKE ALL ON SCHEMA ledger_projection FROM PUBLIC;
CREATE TABLE ledger_projection.binding (
 workspace_id text PRIMARY KEY, source_company_id text NOT NULL,
 company_id bigint NOT NULL UNIQUE REFERENCES core.company(id),
 UNIQUE(workspace_id,company_id)
);
CREATE TABLE ledger_projection.reader_scope (
 role_name name PRIMARY KEY, workspace_id text NOT NULL UNIQUE, company_id bigint NOT NULL,
 FOREIGN KEY(workspace_id,company_id) REFERENCES ledger_projection.binding(workspace_id,company_id)
);
CREATE TABLE ledger_projection.snapshot (
 workspace_id text NOT NULL, company_id bigint NOT NULL, revision integer NOT NULL CHECK(revision>=0),
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 entry_count integer NOT NULL CHECK(entry_count>=0), line_count integer NOT NULL CHECK(line_count>=0),
 total_debit numeric(30,2) NOT NULL CHECK(total_debit>=0), total_credit numeric(30,2) NOT NULL CHECK(total_credit>=0 AND total_credit=total_debit),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 publication_xid xid8 NOT NULL DEFAULT pg_current_xact_id(),
 CHECK(total_debit::text NOT IN ('NaN','Infinity','-Infinity') AND total_credit::text NOT IN ('NaN','Infinity','-Infinity')),
 PRIMARY KEY(workspace_id,revision), UNIQUE(workspace_id,company_id,revision),
 FOREIGN KEY(workspace_id,company_id) REFERENCES ledger_projection.binding(workspace_id,company_id)
);
CREATE TABLE ledger_projection.entry (
 workspace_id text NOT NULL, company_id bigint NOT NULL, revision integer NOT NULL,
 source_entry_id text NOT NULL, journal_id bigint NOT NULL, period_id bigint NOT NULL,
 journal_code text NOT NULL, fiscal_year_label text NOT NULL, accounting_date date NOT NULL,
 entry_number text NOT NULL, piece_reference text NOT NULL, label text NOT NULL, reversal_of text,
 PRIMARY KEY(workspace_id,revision,source_entry_id), UNIQUE(workspace_id,company_id,revision,source_entry_id),
 FOREIGN KEY(workspace_id,company_id,revision) REFERENCES ledger_projection.snapshot(workspace_id,company_id,revision),
 FOREIGN KEY(company_id,journal_id) REFERENCES accounting.journal(company_id,id),
 FOREIGN KEY(company_id,period_id) REFERENCES core.period(company_id,id),
 FOREIGN KEY(workspace_id,company_id,revision,reversal_of) REFERENCES ledger_projection.entry(workspace_id,company_id,revision,source_entry_id) DEFERRABLE INITIALLY DEFERRED,
 CHECK(reversal_of IS NULL OR reversal_of<>source_entry_id)
);
CREATE TABLE ledger_projection.line (
 workspace_id text NOT NULL, company_id bigint NOT NULL, revision integer NOT NULL,
 source_entry_id text NOT NULL, source_line_id text NOT NULL, line_number integer NOT NULL CHECK(line_number>0), account_id bigint NOT NULL,
 account_code text NOT NULL, account_name text NOT NULL, label text NOT NULL, debit numeric(20,2) NOT NULL, credit numeric(20,2) NOT NULL,
 auxiliary_code text NOT NULL, cheque_number text NOT NULL, matching_code text NOT NULL,
 PRIMARY KEY(workspace_id,revision,source_line_id), UNIQUE(workspace_id,revision,source_entry_id,line_number),
 FOREIGN KEY(workspace_id,company_id,revision,source_entry_id) REFERENCES ledger_projection.entry(workspace_id,company_id,revision,source_entry_id),
 FOREIGN KEY(company_id,account_id) REFERENCES accounting.account(company_id,id),
 CHECK((debit>0 AND credit=0) OR (credit>0 AND debit=0)), CHECK(debit::text NOT IN ('NaN','Infinity','-Infinity') AND credit::text NOT IN ('NaN','Infinity','-Infinity'))
);
CREATE INDEX rc26_line_account ON ledger_projection.line(workspace_id,revision,account_id);
CREATE INDEX rc26_entry_date ON ledger_projection.entry(workspace_id,revision,accounting_date,source_entry_id);
-- Prevent mutation of published snapshots by ordinary DML. Administrator remains trusted.
CREATE FUNCTION ledger_projection.no_mutation() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN RAISE EXCEPTION 'Projection history immutable'; END $$;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['binding','snapshot','entry','line'] LOOP
  EXECUTE format('CREATE TRIGGER immutable_%I BEFORE UPDATE OR DELETE ON ledger_projection.%I FOR EACH ROW EXECUTE FUNCTION ledger_projection.no_mutation()',t,t);
  EXECUTE format('CREATE TRIGGER no_truncate_%I BEFORE TRUNCATE ON ledger_projection.%I FOR EACH STATEMENT EXECUTE FUNCTION ledger_projection.no_mutation()',t,t);
 END LOOP;
END $$;
-- Deferred verification of a whole snapshot at commit, including each entry's balance.
CREATE FUNCTION ledger_projection.verify_snapshot() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE n bigint; m bigint; d numeric; c numeric;
BEGIN
 SELECT count(*) INTO n FROM ledger_projection.entry e WHERE e.workspace_id=NEW.workspace_id AND e.revision=NEW.revision;
 SELECT count(*),coalesce(sum(debit),0),coalesce(sum(credit),0) INTO m,d,c FROM ledger_projection.line l WHERE l.workspace_id=NEW.workspace_id AND l.revision=NEW.revision;
 IF (n,m,d,c) IS DISTINCT FROM (NEW.entry_count::bigint,NEW.line_count::bigint,NEW.total_debit,NEW.total_credit) THEN RAISE EXCEPTION 'Projection manifest mismatch'; END IF;
 IF EXISTS(SELECT 1 FROM ledger_projection.entry e LEFT JOIN ledger_projection.line l ON (l.workspace_id,l.revision,l.source_entry_id)=(e.workspace_id,e.revision,e.source_entry_id) WHERE e.workspace_id=NEW.workspace_id AND e.revision=NEW.revision GROUP BY e.source_entry_id HAVING count(l.source_line_id)<2 OR count(DISTINCT l.account_id)<2 OR sum(l.debit)<>sum(l.credit) OR min(l.line_number)<>1 OR max(l.line_number)<>count(l.source_line_id)) THEN RAISE EXCEPTION 'Unbalanced or incomplete projected entry'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER rc26_verify AFTER INSERT ON ledger_projection.snapshot DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger_projection.verify_snapshot();
-- A publication inserts its manifest first, then rows in the same transaction.
-- Block later appends to sealed revisions using the full publishing transaction ID.
CREATE FUNCTION ledger_projection.stamp_publication() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN NEW.publication_xid=pg_current_xact_id(); RETURN NEW; END $$;
CREATE TRIGGER rc26_stamp BEFORE INSERT ON ledger_projection.snapshot FOR EACH ROW EXECUTE FUNCTION ledger_projection.stamp_publication();
CREATE FUNCTION ledger_projection.same_transaction() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM ledger_projection.snapshot s WHERE (s.workspace_id,s.company_id,s.revision)=(NEW.workspace_id,NEW.company_id,NEW.revision) AND s.publication_xid=pg_current_xact_id()) THEN RAISE EXCEPTION 'Snapshot is already sealed'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER rc26_entry_same_tx BEFORE INSERT ON ledger_projection.entry FOR EACH ROW EXECUTE FUNCTION ledger_projection.same_transaction();
CREATE TRIGGER rc26_line_same_tx BEFORE INSERT ON ledger_projection.line FOR EACH ROW EXECUTE FUNCTION ledger_projection.same_transaction();
-- Read-only dedicated login: scope cannot be supplied by HTTP.
ALTER TABLE ledger_projection.reader_scope ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_scope ON ledger_projection.reader_scope FOR SELECT TO diavifin_ledger_projection_reader USING(role_name=session_user);
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['snapshot','entry','line'] LOOP
  EXECUTE format('ALTER TABLE ledger_projection.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY own_workspace ON ledger_projection.%I FOR SELECT TO diavifin_ledger_projection_reader USING(EXISTS(SELECT 1 FROM ledger_projection.reader_scope s WHERE s.role_name=session_user AND s.workspace_id=%I.workspace_id AND s.company_id=%I.company_id))',t,t,t);
 END LOOP;
END $$;
REVOKE ALL ON ALL TABLES IN SCHEMA ledger_projection FROM PUBLIC,diavifin_ledger_projection_reader;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA ledger_projection FROM PUBLIC,diavifin_ledger_projection_reader;
GRANT USAGE ON SCHEMA ledger_projection TO diavifin_ledger_projection_reader;
GRANT SELECT ON ledger_projection.reader_scope,ledger_projection.snapshot,ledger_projection.entry,ledger_projection.line TO diavifin_ledger_projection_reader;
COMMIT;

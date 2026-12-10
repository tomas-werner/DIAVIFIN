-- RC07.3 review-only PostgreSQL fragment, not an installable migration.
-- Execute ONLY between 01_MODELE... BEGIN and ROLLBACK on a disposable DB.
-- No access granted, no posting, no runtime writer. Existing tables untouched.
-- These constraints protect the new certificate lifecycle; source provenance,
-- actual actor authorization, BOQ/revision locks and calculation are still
-- responsibilities of a future restricted SQL service and acceptance tests.
DO $guard$ BEGIN
 IF current_database() !~ '^diavifin_test_[a-zA-Z0-9_]+$'
 OR to_regclass('market_rc073.certificate') IS NULL
 OR EXISTS(SELECT 1 FROM market_rc073.certificate) THEN
  RAISE EXCEPTION 'Empty dedicated certificate preview required';
 END IF;
END $guard$;

ALTER TABLE market_rc073.certificate ADD CONSTRAINT certificate_lifecycle_version CHECK (
 (state='draft' AND row_version=1) OR (state='submitted' AND row_version=2)
 OR (state IN ('validated','rejected') AND row_version=3)
);

CREATE TABLE market_rc073.certificate_review (
 company_id bigint NOT NULL, contract_id bigint NOT NULL, certificate_no integer NOT NULL,
 author_id bigint NOT NULL REFERENCES core.app_user(id),
 submitted_sha256 text CHECK(submitted_sha256 ~ '^[0-9a-f]{64}$'),
 PRIMARY KEY(company_id,contract_id,certificate_no),
 UNIQUE(company_id,contract_id,certificate_no,author_id,submitted_sha256),
 FOREIGN KEY(company_id,contract_id,certificate_no)
  REFERENCES market_rc073.certificate(company_id,contract_id,certificate_no)
);
CREATE TABLE market_rc073.certificate_event (
 company_id bigint NOT NULL, contract_id bigint NOT NULL, certificate_no integer NOT NULL,
 version integer NOT NULL, action text NOT NULL,
 author_id bigint NOT NULL, actor_id bigint NOT NULL REFERENCES core.app_user(id),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 500),
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,contract_id,certificate_no,version),
 FOREIGN KEY(company_id,contract_id,certificate_no,author_id,source_sha256)
  REFERENCES market_rc073.certificate_review(company_id,contract_id,certificate_no,author_id,submitted_sha256),
 CHECK ((version=2 AND action='submit' AND actor_id=author_id)
 OR (version=3 AND action IN ('approve','reject') AND actor_id<>author_id))
);
ALTER TABLE market_rc073.certificate_review ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_rc073.certificate_event ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA market_rc073 FROM PUBLIC;

CREATE FUNCTION market_rc073.guard_certificate() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.state<>'draft' OR NEW.row_version<>1 THEN
   RAISE EXCEPTION 'New certificate must be draft' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
 END IF;
 IF TG_OP='DELETE' THEN
  IF OLD.state<>'draft' THEN RAISE EXCEPTION 'Submitted certificate cannot be deleted' USING ERRCODE='55000'; END IF;
  RETURN OLD;
 END IF;
 IF (NEW.company_id,NEW.contract_id,NEW.certificate_no) IS DISTINCT FROM
    (OLD.company_id,OLD.contract_id,OLD.certificate_no) THEN
  RAISE EXCEPTION 'Certificate identity is immutable' USING ERRCODE='55000';
 END IF;
 IF OLD.state='draft' AND NEW.state='draft' AND NEW.row_version=1 THEN RETURN NEW; END IF;
 IF (to_jsonb(NEW)-'state'-'row_version') IS DISTINCT FROM (to_jsonb(OLD)-'state'-'row_version')
 OR NOT ((OLD.state='draft' AND NEW.state='submitted' AND NEW.row_version=2)
      OR (OLD.state='submitted' AND NEW.state IN ('validated','rejected') AND NEW.row_version=3)) THEN
  RAISE EXCEPTION 'Invalid certificate transition or frozen material changed' USING ERRCODE='55000';
 END IF;
 RETURN NEW;
END $fn$;
CREATE TRIGGER guard_certificate BEFORE INSERT OR UPDATE OR DELETE ON market_rc073.certificate
FOR EACH ROW EXECUTE FUNCTION market_rc073.guard_certificate();

-- Child writers acquire the same parent row lock as a state transition.
CREATE FUNCTION market_rc073.guard_certificate_material() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
DECLARE co bigint; ct bigint; cn integer; st text;
BEGIN
 IF TG_OP='UPDATE' AND (NEW.company_id,NEW.contract_id,NEW.certificate_no) IS DISTINCT FROM
    (OLD.company_id,OLD.contract_id,OLD.certificate_no) THEN
  RAISE EXCEPTION 'Material cannot be moved between certificates' USING ERRCODE='55000';
 END IF;
 IF TG_OP='DELETE' THEN co:=OLD.company_id;ct:=OLD.contract_id;cn:=OLD.certificate_no;
 ELSE co:=NEW.company_id;ct:=NEW.contract_id;cn:=NEW.certificate_no; END IF;
 SELECT state INTO st FROM market_rc073.certificate
 WHERE (company_id,contract_id,certificate_no)=(co,ct,cn) FOR UPDATE;
 IF NOT FOUND OR st<>'draft' THEN
  RAISE EXCEPTION 'Certificate material frozen or parent absent' USING ERRCODE='55000';
 END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;
 RETURN NEW;
END $fn$;
CREATE TRIGGER guard_certificate_line BEFORE INSERT OR UPDATE OR DELETE ON market_rc073.certificate_line
FOR EACH ROW EXECUTE FUNCTION market_rc073.guard_certificate_material();
CREATE TRIGGER guard_certificate_adjustment BEFORE INSERT OR UPDATE OR DELETE ON market_rc073.adjustment
FOR EACH ROW EXECUTE FUNCTION market_rc073.guard_certificate_material();

CREATE FUNCTION market_rc073.guard_review() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
DECLARE co bigint; ct bigint; cn integer; st text;
BEGIN
 IF TG_OP='UPDATE' AND (NEW.company_id,NEW.contract_id,NEW.certificate_no,NEW.author_id) IS DISTINCT FROM
    (OLD.company_id,OLD.contract_id,OLD.certificate_no,OLD.author_id) THEN
  RAISE EXCEPTION 'Review identity is immutable' USING ERRCODE='55000';
 END IF;
 IF TG_OP='DELETE' THEN co:=OLD.company_id;ct:=OLD.contract_id;cn:=OLD.certificate_no;
 ELSE co:=NEW.company_id;ct:=NEW.contract_id;cn:=NEW.certificate_no; END IF;
 SELECT state INTO st FROM market_rc073.certificate
 WHERE (company_id,contract_id,certificate_no)=(co,ct,cn) FOR UPDATE;
 IF NOT FOUND OR st<>'draft' THEN RAISE EXCEPTION 'Review frozen' USING ERRCODE='55000'; END IF;
 IF TG_OP='INSERT' THEN
  IF NEW.submitted_sha256 IS NOT NULL THEN RAISE EXCEPTION 'Initial review must not be submitted' USING ERRCODE='55000'; END IF;
  RETURN NEW;
 END IF;
 IF OLD.submitted_sha256 IS NOT NULL THEN RAISE EXCEPTION 'Submitted proof frozen' USING ERRCODE='55000'; END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;
 IF NEW.submitted_sha256 IS NULL THEN RAISE EXCEPTION 'Submission proof required' USING ERRCODE='55000'; END IF;
 RETURN NEW;
END $fn$;
CREATE TRIGGER guard_review BEFORE INSERT OR UPDATE OR DELETE ON market_rc073.certificate_review
FOR EACH ROW EXECUTE FUNCTION market_rc073.guard_review();

CREATE FUNCTION market_rc073.guard_event() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
DECLARE st text; ver integer;
BEGIN
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Audit event is immutable' USING ERRCODE='55000'; END IF;
 SELECT state,row_version INTO st,ver FROM market_rc073.certificate
 WHERE (company_id,contract_id,certificate_no)=(NEW.company_id,NEW.contract_id,NEW.certificate_no) FOR UPDATE;
 IF NOT FOUND OR NEW.version<>ver OR
 NOT ((st='submitted' AND NEW.action='submit') OR (st='validated' AND NEW.action='approve') OR (st='rejected' AND NEW.action='reject')) THEN
  RAISE EXCEPTION 'Audit event does not match transition' USING ERRCODE='55000';
 END IF;
 RETURN NEW;
END $fn$;
CREATE TRIGGER guard_event BEFORE INSERT OR UPDATE OR DELETE ON market_rc073.certificate_event
FOR EACH ROW EXECUTE FUNCTION market_rc073.guard_event();

-- All related rows are checked at commit (or SET CONSTRAINTS ... IMMEDIATE).
-- A caller must not commit a bare header transition without its audit event.
CREATE FUNCTION market_rc073.check_lifecycle() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
DECLARE co bigint; ct bigint; cn integer; st text; proof text;
        cnt bigint; submits bigint; approves bigint; rejects bigint;
BEGIN
 IF TG_OP='DELETE' THEN co:=OLD.company_id;ct:=OLD.contract_id;cn:=OLD.certificate_no;
 ELSE co:=NEW.company_id;ct:=NEW.contract_id;cn:=NEW.certificate_no; END IF;
 SELECT state INTO st FROM market_rc073.certificate
 WHERE (company_id,contract_id,certificate_no)=(co,ct,cn);
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT submitted_sha256 INTO proof FROM market_rc073.certificate_review
 WHERE (company_id,contract_id,certificate_no)=(co,ct,cn);
 IF NOT FOUND THEN RAISE EXCEPTION 'Certificate author binding missing' USING ERRCODE='23514'; END IF;
 SELECT count(*),count(*) FILTER(WHERE action='submit'),count(*) FILTER(WHERE action='approve'),
 count(*) FILTER(WHERE action='reject') INTO cnt,submits,approves,rejects
 FROM market_rc073.certificate_event WHERE (company_id,contract_id,certificate_no)=(co,ct,cn);
 IF NOT (
  (st='draft' AND proof IS NULL AND cnt=0)
  OR (st='submitted' AND proof IS NOT NULL AND cnt=1 AND submits=1)
  OR (st='validated' AND proof IS NOT NULL AND cnt=2 AND submits=1 AND approves=1)
  OR (st='rejected' AND proof IS NOT NULL AND cnt=2 AND submits=1 AND rejects=1)
 ) THEN RAISE EXCEPTION 'Certificate state/proof/event inconsistency' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $fn$;
CREATE CONSTRAINT TRIGGER certificate_lifecycle_check AFTER INSERT OR UPDATE OR DELETE ON market_rc073.certificate
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION market_rc073.check_lifecycle();
CREATE CONSTRAINT TRIGGER review_lifecycle_check AFTER INSERT OR UPDATE OR DELETE ON market_rc073.certificate_review
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION market_rc073.check_lifecycle();
CREATE CONSTRAINT TRIGGER event_lifecycle_check AFTER INSERT OR UPDATE OR DELETE ON market_rc073.certificate_event
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION market_rc073.check_lifecycle();

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA market_rc073 FROM PUBLIC;

-- Next gate: SQL source reconstruction + actual session_user identity via
-- cloud4.actor, company locks, independent amount reconciliation, prior source
-- seals, correction of rejected certificates, signed documents, and runtime
-- grants limited to tested entry points. RLS has no allow policies yet.
-- Invoice links, BOQ revisions and advances are NOT frozen by these triggers.
-- No COMMIT here; the parent proposal must end with ROLLBACK.

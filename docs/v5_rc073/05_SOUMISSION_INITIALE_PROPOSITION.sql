-- RC07.3 first-certificate submission prototype, not an installable migration.
-- Execute after proposals 01-04 inside an isolated disposable test transaction.
-- No production grant, no approval, no accounting posting. Only certificate 1,
-- initial validated revision, measured work and explicit retention withholding.
-- Other certificates/adjustments/advances deliberately fail closed.
-- Independent trusted Python execution, evidence bytes, owner/grant review,
-- concurrency and historical seals remain mandatory before deployment.
DO $guard$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR to_regprocedure('market_rc073.amounts_crosscheck(jsonb)') IS NULL
 OR EXISTS(SELECT 1 FROM market_rc073.certificate) THEN
  RAISE EXCEPTION 'Empty isolated Cloud4 submission fixture required';
 END IF;
END $guard$;

CREATE TABLE market_rc073.submission_snapshot (
 company_id bigint NOT NULL,contract_id bigint NOT NULL,
 certificate_no integer NOT NULL CHECK(certificate_no=1),
 author_id bigint NOT NULL,source_sha256 text NOT NULL,
 material jsonb NOT NULL,recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,contract_id,certificate_no),
 FOREIGN KEY(company_id,contract_id,certificate_no,author_id,source_sha256)
 REFERENCES market_rc073.certificate_review(company_id,contract_id,certificate_no,author_id,submitted_sha256),
 CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 CHECK((material->>'schema') IS NOT DISTINCT FROM 'diavifin.market-certificate.pg-seal.v1'),
 CHECK(octet_length(material::text)<=4194304),
 CHECK(source_sha256=encode(sha256(convert_to(material::text,'UTF8')),'hex'))
);
ALTER TABLE market_rc073.submission_snapshot ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE market_rc073.submission_snapshot FROM PUBLIC;

CREATE FUNCTION market_rc073.guard_snapshot() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
BEGIN
 IF TG_OP<>'INSERT' THEN
  RAISE EXCEPTION 'Submission snapshot is immutable' USING ERRCODE='55000';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM market_rc073.certificate c
 WHERE (c.company_id,c.contract_id,c.certificate_no)=(NEW.company_id,NEW.contract_id,NEW.certificate_no)
 AND c.state='submitted' AND c.row_version=2) THEN
  RAISE EXCEPTION 'Snapshot requires submitted certificate' USING ERRCODE='23514';
 END IF;
 IF (NEW.material#>>'{source,company_id}') IS DISTINCT FROM NEW.company_id::text
 OR (NEW.material#>>'{source,contract_id}') IS DISTINCT FROM NEW.contract_id::text
 OR (NEW.material#>>'{source,certificate_no}') IS DISTINCT FROM NEW.certificate_no::text
 OR (NEW.material#>>'{source,author_id}') IS DISTINCT FROM NEW.author_id::text THEN
  RAISE EXCEPTION 'Snapshot scope mismatch' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $fn$;
CREATE TRIGGER guard_snapshot BEFORE INSERT OR UPDATE OR DELETE ON market_rc073.submission_snapshot
FOR EACH ROW EXECUTE FUNCTION market_rc073.guard_snapshot();

CREATE FUNCTION market_rc073.require_snapshot() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
DECLARE st text;
BEGIN
 SELECT state INTO st FROM market_rc073.certificate
 WHERE (company_id,contract_id,certificate_no)=(NEW.company_id,NEW.contract_id,NEW.certificate_no);
 IF st IN ('submitted','validated','rejected') AND NOT EXISTS(
 SELECT 1 FROM market_rc073.submission_snapshot s JOIN market_rc073.certificate_review r
 USING(company_id,contract_id,certificate_no,author_id)
 WHERE (s.company_id,s.contract_id,s.certificate_no)=(NEW.company_id,NEW.contract_id,NEW.certificate_no)
 AND s.source_sha256=r.submitted_sha256) THEN
  RAISE EXCEPTION 'Sealed submission material required' USING ERRCODE='23514';
 END IF;
 RETURN NULL;
END $fn$;
CREATE CONSTRAINT TRIGGER sealed_submission_check AFTER INSERT OR UPDATE ON market_rc073.certificate
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION market_rc073.require_snapshot();

-- Server-generated preview: all amounts are recomputed from relational data.
-- This PostgreSQL JSONB serialization fingerprint is intentionally distinct
-- from the earlier Python preview hash. Do not interchange the two domains.
CREATE FUNCTION market_rc073.first_submission_material(p_company bigint,p_contract bigint)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE who bigint; h market_rc073.certificate%ROWTYPE;
 rev market_rc073.revision%ROWTYPE; src jsonb; amounts jsonb; material jsonb;
 metadata jsonb; proof text; start_on date;
BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('transaction_isolation')<>'serializable'
 OR current_setting('transaction_read_only')<>'off' THEN
  RAISE EXCEPTION 'Serializable isolated recipe required' USING ERRCODE='25000';
 END IF;
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 IF p_contract IS NULL OR p_contract<1 THEN
  RAISE EXCEPTION 'Invalid market' USING ERRCODE='22023';
 END IF;
 SELECT start_date INTO start_on FROM operations.contract
 WHERE (company_id,id)=(p_company,p_contract) AND contract_type='purchase'
 AND validation_status='validated' AND deleted_at IS NULL FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Market unavailable' USING ERRCODE='42501'; END IF;
 SELECT * INTO h FROM market_rc073.certificate
 WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,1) FOR UPDATE;
 IF NOT FOUND OR h.state<>'draft' OR h.row_version<>1
 OR NOT EXISTS(SELECT 1 FROM market_rc073.certificate_review r
 WHERE (r.company_id,r.contract_id,r.certificate_no)=(p_company,p_contract,1)
 AND r.author_id=who AND r.submitted_sha256 IS NULL) THEN
  RAISE EXCEPTION 'Own initial draft required' USING ERRCODE='42501';
 END IF;
 PERFORM cloud4.require_open(p_company,h.period_id,h.measured_on);
 SELECT * INTO rev FROM market_rc073.revision
 WHERE (company_id,contract_id,revision_no)=(p_company,p_contract,1) FOR SHARE;
 IF NOT FOUND OR rev.state<>'validated' OR rev.effective_on<start_on OR rev.effective_on>h.measured_on
 OR h.revision_no<>1 OR h.legacy_progress_id IS NOT NULL
 OR (SELECT count(*) FROM market_rc073.revision WHERE (company_id,contract_id)=(p_company,p_contract))<>1
 OR (SELECT count(*) FROM market_rc073.certificate WHERE (company_id,contract_id)=(p_company,p_contract))<>1
 OR EXISTS(SELECT 1 FROM market_rc073.advance WHERE (company_id,contract_id)=(p_company,p_contract))
 OR EXISTS(SELECT 1 FROM market_rc073.certificate_invoice WHERE (company_id,contract_id)=(p_company,p_contract))
 OR EXISTS(SELECT 1 FROM market_rc073.adjustment WHERE (company_id,contract_id)=(p_company,p_contract)
 AND (kind<>'retention_withheld' OR settlement_ttc::text !~ '^[0-9]+(\.[0-9]+)?$')) THEN
  RAISE EXCEPTION 'Outside initial submission recipe scope' USING ERRCODE='23514';
 END IF;
 IF (SELECT count(*) FROM market_rc073.revision_item
 WHERE (company_id,contract_id)=(p_company,p_contract)) NOT BETWEEN 1 AND 1000
 OR (SELECT count(*) FROM market_rc073.certificate_line
 WHERE (company_id,contract_id)=(p_company,p_contract)) NOT BETWEEN 1 AND 1000
 OR (SELECT count(*) FROM market_rc073.adjustment
 WHERE (company_id,contract_id)=(p_company,p_contract))>1000 THEN
  RAISE EXCEPTION 'Initial certificate capacity or empty works' USING ERRCODE='23514';
 END IF;
 IF EXISTS(SELECT 1 FROM market_rc073.revision_item i
 WHERE (i.company_id,i.contract_id)=(p_company,p_contract)
 AND (i.contracted_quantity::text !~ '^[0-9]+(\.[0-9]+)?$'
 OR i.unit_price_ht::text !~ '^[0-9]+(\.[0-9]+)?$'
 OR i.tax_fraction::text !~ '^[0-9]+(\.[0-9]+)?$'))
 OR EXISTS(SELECT 1 FROM market_rc073.certificate_line l
 JOIN market_rc073.revision_item i USING(company_id,contract_id,revision_no,item_code)
 WHERE (l.company_id,l.contract_id)=(p_company,p_contract)
 AND (l.period_quantity::text !~ '^[0-9]+(\.[0-9]+)?$'
 OR l.period_quantity>i.contracted_quantity)) THEN
  RAISE EXCEPTION 'Invalid or excessive quantities or prices' USING ERRCODE='23514';
 END IF;
 src:=market_rc073.certificate_source(p_company,p_contract,1);
 amounts:=market_rc073.amounts_crosscheck(src->'calculation_inputs');
 IF amounts IS NULL OR (amounts->>'line_count')::integer<>(amounts->>'matched_line_count')::integer
 OR (amounts->>'cumulative_net_to_pay')::numeric<0
 OR (amounts->>'retention_outstanding')::numeric<0
 OR (amounts->>'remaining_quantity_estimate_ht')::numeric<0 THEN
  RAISE EXCEPTION 'Initial amount calculation invalid' USING ERRCODE='23514';
 END IF;
 SELECT jsonb_agg(jsonb_build_object('item_code',i.item_code,'label',i.label,'unit_code',i.unit_code)
 ORDER BY i.item_code COLLATE "C") INTO metadata
 FROM market_rc073.item i JOIN market_rc073.revision_item r USING(company_id,contract_id,item_code)
 WHERE (i.company_id,i.contract_id)=(p_company,p_contract) AND r.revision_no=1;
 material:=jsonb_build_object('schema','diavifin.market-certificate.pg-seal.v1',
 'source',src-'actor_id'-'actual_state'-'row_version',
 'header',to_jsonb(h)-'state'-'row_version',
 'revision',to_jsonb(rev),'item_metadata',metadata,'amounts',amounts);
 IF octet_length(material::text)>4194304 THEN
  RAISE EXCEPTION 'Initial submission material too large' USING ERRCODE='54000';
 END IF;
 proof:=encode(sha256(convert_to(material::text,'UTF8')),'hex');
 RETURN jsonb_build_object('schema','diavifin.market-certificate.initial-submission-preview.v1',
 'company_id',p_company,'contract_id',p_contract,'certificate_no',1,
 'author_id',who,'row_version',1,'source_sha256',proof,'material',material,
 'recipe_only',true,'approval_authorized',false,'production_authorized',false);
END $fn$;

-- Test-only entry point. The supplied projection must agree EXACTLY with
-- the server-computed SQL projection. Agreement does not attest where the
-- supplied projection was calculated. No application EXECUTE grant yet.
CREATE FUNCTION market_rc073.submit_first_certificate(
 p_company bigint,p_contract bigint,p_expected_version integer,
 p_expected_sha256 text,p_expected_amounts jsonb,p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE preview jsonb; material jsonb; proof text; who bigint; changed bigint;
BEGIN
 IF p_expected_version IS DISTINCT FROM 1 OR p_expected_sha256 IS NULL
 OR p_expected_sha256 !~ '^[0-9a-f]{64}$' OR p_expected_amounts IS NULL
 OR octet_length(p_expected_amounts::text)>4194304
 OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 500
 OR length(p_reason)>500 THEN
  RAISE EXCEPTION 'Invalid submission contract' USING ERRCODE='22023';
 END IF;
 preview:=market_rc073.first_submission_material(p_company,p_contract);
 material:=preview->'material';proof:=preview->>'source_sha256';
 who:=(preview->>'author_id')::bigint;
 IF proof IS DISTINCT FROM p_expected_sha256
 OR (material->'amounts') IS DISTINCT FROM p_expected_amounts THEN
  RAISE EXCEPTION 'Stale financial material or amount discrepancy' USING ERRCODE='55000';
 END IF;
 -- The four lifecycle checks are deferred until all four records exist.
 -- Run them before returning from this restricted SECURITY DEFINER function;
 -- their invoker context must not be the unprivileged application session.
 -- No direct table grants, disabled triggers or suppressed exceptions.
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check, market_rc073.review_lifecycle_check,
  market_rc073.event_lifecycle_check, market_rc073.sealed_submission_check DEFERRED;
 UPDATE market_rc073.certificate_review SET submitted_sha256=proof
 WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,1)
 AND author_id=who AND submitted_sha256 IS NULL;
 GET DIAGNOSTICS changed=ROW_COUNT;
 IF changed<>1 THEN RAISE EXCEPTION 'Submission proof conflict' USING ERRCODE='55000'; END IF;
 UPDATE market_rc073.certificate SET state='submitted',row_version=2
 WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,1)
 AND state='draft' AND row_version=1;
 GET DIAGNOSTICS changed=ROW_COUNT;
 IF changed<>1 THEN RAISE EXCEPTION 'Submission version conflict' USING ERRCODE='55000'; END IF;
 INSERT INTO market_rc073.certificate_event(company_id,contract_id,certificate_no,version,action,author_id,actor_id,reason,source_sha256)
 VALUES(p_company,p_contract,1,2,'submit',who,who,p_reason,proof);
 INSERT INTO market_rc073.submission_snapshot(company_id,contract_id,certificate_no,author_id,source_sha256,material)
 VALUES(p_company,p_contract,1,who,proof,material);
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check, market_rc073.review_lifecycle_check,
  market_rc073.event_lifecycle_check, market_rc073.sealed_submission_check IMMEDIATE;
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check, market_rc073.review_lifecycle_check,
  market_rc073.event_lifecycle_check, market_rc073.sealed_submission_check DEFERRED;
 RETURN jsonb_build_object('schema','diavifin.market-certificate.initial-submission-receipt.v1',
 'company_id',p_company,'contract_id',p_contract,'certificate_no',1,'author_id',who,
 'state','submitted','row_version',2,'source_sha256',proof,'recipe_only',true,
 'approval_authorized',false,'posting_authorized',false,'production_authorized',false);
END $fn$;

REVOKE ALL ON FUNCTION market_rc073.guard_snapshot(),market_rc073.require_snapshot(),
 market_rc073.first_submission_material(bigint,bigint),
 market_rc073.submit_first_certificate(bigint,bigint,integer,text,jsonb,text) FROM PUBLIC;
-- No grant or COMMIT. Follow-up: verify this narrow prototype using mapped
-- individual logins and trusted Python projection in disposable Cloud8.
-- Test stale source, bad amount, excessive quantity, closed month, rollback,
-- concurrent calls, duplicate submission, immutable seal and no ledger writes.
-- Approval/rejection service and recovery/correction are intentionally absent.

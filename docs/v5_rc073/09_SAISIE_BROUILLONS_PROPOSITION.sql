-- RC07.3 draft creation/replacement prototype, disposable Cloud4 only.
-- Install after 01-08 in an empty isolated fixture. No application grants.
-- A draft is saved atomically as header + author binding + measured lines
-- + adjustments. A supplied financial fingerprint prevents blind overwrites.
-- Existing initial/successive material routines remain the validation gates.
-- No implicit creation of markets, revisions, payments or documents.
-- Invalid or externally stale drafts need a separate supervised recovery path.
DO $guard$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR to_regprocedure('market_rc073.successive_material(bigint,bigint,integer,text)') IS NULL
 OR EXISTS(SELECT 1 FROM market_rc073.certificate) THEN
  RAISE EXCEPTION 'Empty disposable draft fixture required';
 END IF;
END $guard$;

CREATE FUNCTION market_rc073.draft_keys(p_object jsonb,p_keys text[])
RETURNS void LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $fn$
BEGIN
 IF jsonb_typeof(p_object) IS DISTINCT FROM 'object' THEN
  RAISE EXCEPTION 'Object required' USING ERRCODE='22023';
 END IF;
 IF NOT p_object ?& p_keys OR
 (SELECT count(*) FROM jsonb_object_keys(p_object))<>cardinality(p_keys) THEN
  RAISE EXCEPTION 'Unexpected or missing draft fields' USING ERRCODE='22023';
 END IF;
END $fn$;

CREATE FUNCTION market_rc073.draft_id(p_value jsonb,p_nullable boolean DEFAULT false)
RETURNS bigint LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $fn$
BEGIN
 IF p_value='null'::jsonb AND p_nullable THEN RETURN NULL; END IF;
 IF jsonb_typeof(p_value) IS DISTINCT FROM 'number'
 OR p_value::text !~ '^[1-9][0-9]{0,17}$' THEN
  RAISE EXCEPTION 'Positive integer identifier required' USING ERRCODE='22023';
 END IF;
 RETURN p_value::text::bigint;
END $fn$;

CREATE FUNCTION market_rc073.draft_decimal(p_value jsonb,p_scale integer,p_digits integer,
 p_nullable boolean DEFAULT false)
RETURNS numeric LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $fn$
DECLARE s text; v numeric;
BEGIN
 IF p_value='null'::jsonb AND p_nullable THEN RETURN NULL; END IF;
 IF jsonb_typeof(p_value) IS DISTINCT FROM 'string' THEN
  RAISE EXCEPTION 'Exact decimal string required' USING ERRCODE='22023';
 END IF;
 s:=p_value#>>'{}';
 IF length(s)>40 OR s !~ '^[0-9]+(\.[0-9]+)?$' THEN
  RAISE EXCEPTION 'Invalid decimal representation' USING ERRCODE='22023';
 END IF;
 v:=s::numeric;
 IF v<>round(v,p_scale) OR v>=power(10::numeric,p_digits-p_scale) THEN
  RAISE EXCEPTION 'Decimal precision exceeded' USING ERRCODE='22023';
 END IF;
 RETURN v;
END $fn$;

CREATE FUNCTION market_rc073.draft_text(p_value jsonb,p_max integer)
RETURNS text LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $fn$
DECLARE s text;
BEGIN
 IF jsonb_typeof(p_value) IS DISTINCT FROM 'string' THEN
  RAISE EXCEPTION 'Text required' USING ERRCODE='22023';
 END IF;
 s:=p_value#>>'{}';
 IF length(btrim(s))<1 OR length(s)>p_max THEN
  RAISE EXCEPTION 'Invalid text length' USING ERRCODE='22023';
 END IF;
 RETURN s;
END $fn$;

-- This helper is not exposed directly. It deliberately retains the
-- existing narrow first-certificate policy. The full Python calculation
-- must still run independently in the future trusted backend.
CREATE FUNCTION market_rc073.draft_material(p_company bigint,p_contract bigint,p_certificate integer)
RETURNS jsonb LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
BEGIN
 IF p_certificate=1 THEN
  RETURN market_rc073.first_submission_material(p_company,p_contract);
 END IF;
 RETURN market_rc073.successive_material(p_company,p_contract,p_certificate,'submit');
END $fn$;

-- Contract: NULL expected hash means create only. A 64-hex hash means
-- replace only the author's current draft with identical reviewed source.
-- IDs are JSON integers; decimals are JSON strings, optional values are
-- explicit JSON null. The service assigns the active revision and author.
-- No delete/reopen/rejected-certificate correction is supported here.
CREATE FUNCTION market_rc073.save_certificate_draft(
 p_company bigint,p_contract bigint,p_certificate integer,
 p_expected_sha256 text,p_payload jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE who bigint; old market_rc073.certificate%ROWTYPE;
 prev jsonb; result jsonb; v_revision integer; v_period bigint;
 v_document bigint; v_measured date; v_reference text; v_physical numeric;
 v_line jsonb; v_adjust jsonb; v_line_no bigint; v_code text;
 v_quantity numeric; v_kind text; v_advance bigint; v_ht numeric;
 v_tax numeric; v_ttc numeric; v_reason text; v_adj_doc bigint;
 v_exists boolean; v_count integer; v_changed bigint; v_date text;
BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('transaction_isolation')<>'serializable'
 OR current_setting('transaction_read_only')<>'off' THEN
  RAISE EXCEPTION 'Serializable isolated recipe required' USING ERRCODE='25000';
 END IF;
 IF p_company IS NULL OR p_company<1 OR p_contract IS NULL OR p_contract<1
 OR p_certificate IS NULL OR p_certificate NOT BETWEEN 1 AND 100
 OR (p_expected_sha256 IS NOT NULL AND p_expected_sha256 !~ '^[0-9a-f]{64}$')
 OR p_payload IS NULL OR octet_length(p_payload::text)>1048576 THEN
  RAISE EXCEPTION 'Invalid draft request' USING ERRCODE='22023';
 END IF;
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 PERFORM 1 FROM operations.contract m
 WHERE (m.company_id,m.id)=(p_company,p_contract)
 AND m.contract_type='purchase' AND m.currency_code='MAD'
 AND m.validation_status='validated' AND m.deleted_at IS NULL FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Market unavailable' USING ERRCODE='42501'; END IF;

 SELECT * INTO old FROM market_rc073.certificate h
 WHERE (h.company_id,h.contract_id,h.certificate_no)=(p_company,p_contract,p_certificate) FOR UPDATE;
 v_exists:=FOUND;
 IF v_exists THEN
  IF old.state<>'draft' OR old.row_version<>1 OR old.legacy_progress_id IS NOT NULL
  OR NOT EXISTS(SELECT 1 FROM market_rc073.certificate_review r
   WHERE (r.company_id,r.contract_id,r.certificate_no)=(p_company,p_contract,p_certificate)
   AND r.author_id=who AND r.submitted_sha256 IS NULL) THEN
   RAISE EXCEPTION 'Own editable draft required' USING ERRCODE='42501';
  END IF;
  IF p_expected_sha256 IS NULL THEN
   RAISE EXCEPTION 'Draft already exists' USING ERRCODE='55000';
  END IF;
  prev:=market_rc073.draft_material(p_company,p_contract,p_certificate);
  IF prev->>'source_sha256' IS DISTINCT FROM p_expected_sha256 THEN
   RAISE EXCEPTION 'Stale draft material' USING ERRCODE='55000';
  END IF;
 ELSE
  IF p_expected_sha256 IS NOT NULL THEN
   RAISE EXCEPTION 'Draft no longer exists' USING ERRCODE='55000';
  END IF;
  SELECT count(*) INTO v_count FROM market_rc073.certificate h
  WHERE (h.company_id,h.contract_id)=(p_company,p_contract);
  IF v_count<>p_certificate-1 OR EXISTS(
   SELECT 1 FROM market_rc073.certificate h
   WHERE (h.company_id,h.contract_id)=(p_company,p_contract)
   AND (h.certificate_no>=p_certificate OR h.state<>'validated')) THEN
   RAISE EXCEPTION 'Previous certificate not validated or sequence invalid' USING ERRCODE='23514';
  END IF;
 END IF;

 PERFORM market_rc073.draft_keys(p_payload,ARRAY['period_id','measured_on','reference',
  'document_id','physical_fraction','lines','adjustments']);
 v_period:=market_rc073.draft_id(p_payload->'period_id');
 v_document:=market_rc073.draft_id(p_payload->'document_id');
 v_reference:=market_rc073.draft_text(p_payload->'reference',120);
 v_date:=market_rc073.draft_text(p_payload->'measured_on',10);
 IF v_date !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN
  RAISE EXCEPTION 'ISO measurement date required' USING ERRCODE='22023';
 END IF;
 v_measured:=v_date::date;
 v_physical:=market_rc073.draft_decimal(p_payload->'physical_fraction',6,9,true);
 IF v_physical>1 THEN RAISE EXCEPTION 'Physical fraction exceeds one' USING ERRCODE='22023'; END IF;
 IF jsonb_typeof(p_payload->'lines') IS DISTINCT FROM 'array'
 OR jsonb_typeof(p_payload->'adjustments') IS DISTINCT FROM 'array' THEN
  RAISE EXCEPTION 'Draft line and adjustment arrays required' USING ERRCODE='22023';
 END IF;
 IF jsonb_array_length(p_payload->'lines')>1000
 OR jsonb_array_length(p_payload->'adjustments')>1000
 OR jsonb_array_length(p_payload->'lines')+jsonb_array_length(p_payload->'adjustments')=0 THEN
  RAISE EXCEPTION 'Empty or oversized draft' USING ERRCODE='22023';
 END IF;
 PERFORM cloud4.require_open(p_company,v_period,v_measured);
 SELECT max(r.revision_no) INTO v_revision FROM market_rc073.revision r
 WHERE (r.company_id,r.contract_id)=(p_company,p_contract) AND r.effective_on<=v_measured;
 IF v_revision IS NULL OR NOT EXISTS(SELECT 1 FROM market_rc073.revision r
  WHERE (r.company_id,r.contract_id,r.revision_no)=(p_company,p_contract,v_revision)
  AND r.state='validated') THEN
  RAISE EXCEPTION 'Applicable validated revision required' USING ERRCODE='23514';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM documents.document d WHERE (d.company_id,d.id)=(p_company,v_document)
 AND d.deleted_at IS NULL AND d.sha256 ~ '^[0-9a-fA-F]{64}$') THEN
  RAISE EXCEPTION 'Draft document unavailable' USING ERRCODE='23514';
 END IF;

 SET CONSTRAINTS market_rc073.certificate_lifecycle_check,market_rc073.review_lifecycle_check,
 market_rc073.event_lifecycle_check,market_rc073.sealed_submission_check DEFERRED;
 IF v_exists THEN
  -- Delete children first so a revision change cannot invalidate their
  -- composite foreign keys. The entire function is one atomic statement.
  DELETE FROM market_rc073.adjustment WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,p_certificate);
  DELETE FROM market_rc073.certificate_line WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,p_certificate);
  UPDATE market_rc073.certificate SET revision_no=v_revision,period_id=v_period,
   measured_on=v_measured,reference=v_reference,document_id=v_document,physical_fraction=v_physical
  WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,p_certificate)
  AND state='draft' AND row_version=1;
  GET DIAGNOSTICS v_changed=ROW_COUNT;
  IF v_changed<>1 THEN RAISE EXCEPTION 'Draft update conflict' USING ERRCODE='55000'; END IF;
 ELSE
  INSERT INTO market_rc073.certificate(company_id,contract_id,certificate_no,revision_no,
   period_id,measured_on,reference,document_id,physical_fraction)
  VALUES(p_company,p_contract,p_certificate,v_revision,v_period,v_measured,v_reference,v_document,v_physical);
  INSERT INTO market_rc073.certificate_review(company_id,contract_id,certificate_no,author_id)
  VALUES(p_company,p_contract,p_certificate,who);
 END IF;
 FOR v_line IN SELECT value FROM jsonb_array_elements(p_payload->'lines') LOOP
  PERFORM market_rc073.draft_keys(v_line,ARRAY['item_code','period_quantity']);
  v_code:=market_rc073.draft_text(v_line->'item_code',80);
  v_quantity:=market_rc073.draft_decimal(v_line->'period_quantity',6,18);
  IF v_quantity<=0 THEN RAISE EXCEPTION 'Positive measured quantity required' USING ERRCODE='22023'; END IF;
  INSERT INTO market_rc073.certificate_line(company_id,contract_id,certificate_no,revision_no,item_code,period_quantity)
  VALUES(p_company,p_contract,p_certificate,v_revision,v_code,v_quantity);
 END LOOP;
 FOR v_adjust IN SELECT value FROM jsonb_array_elements(p_payload->'adjustments') LOOP
  PERFORM market_rc073.draft_keys(v_adjust,ARRAY['line_no','kind','advance_no',
   'amount_ht','amount_tax','settlement_ttc','reason','document_id']);
  v_line_no:=market_rc073.draft_id(v_adjust->'line_no');
  IF v_line_no>1000000 THEN RAISE EXCEPTION 'Adjustment line number too large' USING ERRCODE='22023'; END IF;
  v_kind:=market_rc073.draft_text(v_adjust->'kind',30);
  v_advance:=market_rc073.draft_id(v_adjust->'advance_no',true);
  IF v_advance>2147483647 THEN RAISE EXCEPTION 'Advance number too large' USING ERRCODE='22023'; END IF;
  v_ht:=market_rc073.draft_decimal(v_adjust->'amount_ht',2,18,true);
  v_tax:=market_rc073.draft_decimal(v_adjust->'amount_tax',2,18,true);
  v_ttc:=market_rc073.draft_decimal(v_adjust->'settlement_ttc',2,18,true);
  v_reason:=market_rc073.draft_text(v_adjust->'reason',500);
  v_adj_doc:=market_rc073.draft_id(v_adjust->'document_id');
  INSERT INTO market_rc073.adjustment(company_id,contract_id,certificate_no,line_no,
   kind,advance_no,amount_ht,amount_tax,settlement_ttc,reason,document_id)
  VALUES(p_company,p_contract,p_certificate,v_line_no::integer,v_kind,v_advance::integer,
   v_ht,v_tax,v_ttc,v_reason,v_adj_doc);
 END LOOP;

 -- Reconstruct and validate the saved material before returning. Any
 -- exception rolls back the entire replacement, including deleted rows.
 result:=market_rc073.draft_material(p_company,p_contract,p_certificate);
 IF (result->>'author_id')::bigint IS DISTINCT FROM who OR
 (result->>'row_version')::integer IS DISTINCT FROM 1 THEN
  RAISE EXCEPTION 'Draft readback mismatch' USING ERRCODE='23514';
 END IF;
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check,market_rc073.review_lifecycle_check,
 market_rc073.event_lifecycle_check,market_rc073.sealed_submission_check IMMEDIATE;
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check,market_rc073.review_lifecycle_check,
 market_rc073.event_lifecycle_check,market_rc073.sealed_submission_check DEFERRED;
 RETURN jsonb_build_object('schema','diavifin.market-certificate.draft-save-receipt.v1',
 'company_id',p_company,'contract_id',p_contract,'certificate_no',p_certificate,
 'author_id',who,'state','draft','row_version',1,'created',NOT v_exists,
 'source_sha256',result->>'source_sha256','preview',result,'recipe_only',true,
 'submission_authorized',false,'posting_authorized',false,'production_authorized',false);
END $fn$;

REVOKE ALL ON FUNCTION market_rc073.draft_keys(jsonb,text[]),
 market_rc073.draft_id(jsonb,boolean),market_rc073.draft_decimal(jsonb,integer,integer,boolean),
 market_rc073.draft_text(jsonb,integer),market_rc073.draft_material(bigint,bigint,integer),
 market_rc073.save_certificate_draft(bigint,bigint,integer,text,jsonb) FROM PUBLIC;
-- No grants or COMMIT. Next acceptance: actual login, create/edit, stale
-- fingerprint, concurrent replacements, invalid lines/adjustments/documents,
-- full rollback, no historical changes, and trusted Python revalidation.
-- Hash comparison is material-based, not an independent edit sequence.
-- The initial service still excludes advances and amendments at certificate 1.

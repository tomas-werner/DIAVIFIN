-- RC07.3: historical seal verifier for successive certificates.
-- Execute after proposals 01-06 in an empty disposable Cloud4 fixture.
-- Read-only business operation (locks require a read-write transaction).
-- No grant, no migration COMMIT, no change to historical certificates.
-- Prior seals are reconstructed from relational sources at their own
-- measurement dates, not from the newest prices or latest document list.
-- Later amendments/advances may be included only after the prior cutoff.
-- For now proposal 05 can seal certificate 1 only; extending the writer
-- and snapshot constraint is a separate acceptance gate.
DO $guard$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR to_regclass('market_rc073.submission_snapshot') IS NULL
 OR to_regprocedure('market_rc073.decide_first_certificate(bigint,bigint,integer,text,jsonb,text,text)') IS NULL
 OR EXISTS(SELECT 1 FROM market_rc073.certificate) THEN
  RAISE EXCEPTION 'Empty isolated Cloud4 history fixture required';
 END IF;
END $guard$;

CREATE FUNCTION market_rc073.verify_prior_certificates(
 p_company bigint,p_contract bigint,p_certificate integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE who bigint; src jsonb; inputs jsonb; prior_inputs jsonb;
 previous_source jsonb; material jsonb; amounts jsonb; metadata jsonb;
 prior_revs jsonb; prior_certs jsonb; prior_advances jsonb; prior_docs jsonb;
 h market_rc073.certificate%ROWTYPE; rev market_rc073.revision%ROWTYPE;
 seal market_rc073.submission_snapshot%ROWTYPE;
 proof text; prior_cutoff date; current_cutoff date; n integer;
 verified jsonb:='[]'::jsonb; source_rows bigint;
BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('transaction_isolation')<>'serializable'
 OR current_setting('transaction_read_only')<>'off' THEN
  RAISE EXCEPTION 'Serializable isolated recipe required' USING ERRCODE='25000';
 END IF;
 IF p_company IS NULL OR p_company<1 OR p_contract IS NULL OR p_contract<1
 OR p_certificate IS NULL OR p_certificate NOT BETWEEN 2 AND 100 THEN
  RAISE EXCEPTION 'Successive certificate number outside recipe scope' USING ERRCODE='22023';
 END IF;
 who:=cloud4.actor(p_company,ARRAY['analyst','reviewer','director']);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,ARRAY['analyst','reviewer','director']);
 PERFORM 1 FROM operations.contract m WHERE (m.company_id,m.id)=(p_company,p_contract)
 AND m.validation_status='validated' AND m.deleted_at IS NULL FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Market unavailable' USING ERRCODE='42501'; END IF;
 -- Restrict the cumulative snapshot BEFORE constructing nested JSON arrays.
 SELECT (SELECT count(*) FROM market_rc073.revision r WHERE (r.company_id,r.contract_id)=(p_company,p_contract))
 +(SELECT count(*) FROM market_rc073.revision_item i WHERE (i.company_id,i.contract_id)=(p_company,p_contract))
 +(SELECT count(*) FROM market_rc073.certificate c WHERE (c.company_id,c.contract_id)=(p_company,p_contract))
 +(SELECT count(*) FROM market_rc073.certificate_line l WHERE (l.company_id,l.contract_id)=(p_company,p_contract))
 +(SELECT count(*) FROM market_rc073.adjustment a WHERE (a.company_id,a.contract_id)=(p_company,p_contract))
 +(SELECT count(*) FROM market_rc073.advance a WHERE (a.company_id,a.contract_id)=(p_company,p_contract))
 INTO source_rows;
 IF source_rows>10000 THEN RAISE EXCEPTION 'Historical source capacity exceeded' USING ERRCODE='54000'; END IF;
 src:=market_rc073.certificate_source(p_company,p_contract,p_certificate);
 IF (src->>'actor_id')::bigint IS DISTINCT FROM who THEN
  RAISE EXCEPTION 'Source actor divergent' USING ERRCODE='42501';
 END IF;
 IF octet_length(src::text)>4194304 THEN RAISE EXCEPTION 'Historical source too large' USING ERRCODE='54000'; END IF;
 inputs:=src->'calculation_inputs';
 current_cutoff:=(inputs->>'cutoff')::date;
 IF jsonb_array_length(inputs->'certificates')<>p_certificate THEN
  RAISE EXCEPTION 'Incomplete certificate sequence' USING ERRCODE='23514';
 END IF;
 -- Preserve the original chronological cutoff for each prior certificate.
 -- A future revision or advance dated at/before a prior cutoff will be
 -- detected even when the currently calculated net happens to be equal.
 FOR n IN 1..p_certificate-1 LOOP
  SELECT * INTO h FROM market_rc073.certificate c
  WHERE (c.company_id,c.contract_id,c.certificate_no)=(p_company,p_contract,n) FOR SHARE;
  IF NOT FOUND OR h.state<>'validated' OR h.row_version<>3
  OR h.measured_on>current_cutoff THEN
   RAISE EXCEPTION 'Missing validated prior certificate' USING ERRCODE='23514';
  END IF;
  prior_cutoff:=h.measured_on;
  SELECT * INTO seal FROM market_rc073.submission_snapshot s
  WHERE (s.company_id,s.contract_id,s.certificate_no)=(p_company,p_contract,n) FOR SHARE;
  IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM market_rc073.certificate_review r
   WHERE (r.company_id,r.contract_id,r.certificate_no)=(p_company,p_contract,n)
   AND r.author_id=seal.author_id AND r.submitted_sha256=seal.source_sha256) THEN
   RAISE EXCEPTION 'Missing historical submission seal' USING ERRCODE='23514';
  END IF;
  IF (SELECT count(*) FROM market_rc073.certificate_event e
   WHERE (e.company_id,e.contract_id,e.certificate_no)=(p_company,p_contract,n))<>2
  OR NOT EXISTS(SELECT 1 FROM market_rc073.certificate_event e
   WHERE (e.company_id,e.contract_id,e.certificate_no)=(p_company,p_contract,n)
   AND e.version=2 AND e.action='submit' AND e.actor_id=seal.author_id
   AND e.author_id=seal.author_id AND e.source_sha256=seal.source_sha256)
  OR NOT EXISTS(SELECT 1 FROM market_rc073.certificate_event e
   WHERE (e.company_id,e.contract_id,e.certificate_no)=(p_company,p_contract,n)
   AND e.version=3 AND e.action='approve' AND e.actor_id<>seal.author_id
   AND e.author_id=seal.author_id AND e.source_sha256=seal.source_sha256) THEN
   RAISE EXCEPTION 'Incomplete historical approval trail' USING ERRCODE='23514';
  END IF;
  SELECT * INTO rev FROM market_rc073.revision r
  WHERE (r.company_id,r.contract_id,r.revision_no)=(p_company,p_contract,h.revision_no) FOR SHARE;
  IF NOT FOUND OR rev.state<>'validated' THEN
   RAISE EXCEPTION 'Historical revision unavailable' USING ERRCODE='23514';
  END IF;
  SELECT coalesce(jsonb_agg(x ORDER BY (x->>'revision_no')::integer),'[]'::jsonb)
   INTO prior_revs FROM jsonb_array_elements(inputs->'revisions') x
   WHERE (x->>'effective_on')::date<=prior_cutoff;
  SELECT coalesce(jsonb_agg(x ORDER BY (x->>'certificate_no')::integer),'[]'::jsonb)
   INTO prior_certs FROM jsonb_array_elements(inputs->'certificates') x
   WHERE (x->>'certificate_no')::integer<=n;
  SELECT coalesce(jsonb_agg(x ORDER BY (x->>'advance_no')::integer),'[]'::jsonb)
   INTO prior_advances FROM jsonb_array_elements(inputs->'advances') x
   WHERE (x->>'paid_on')::date<=prior_cutoff;
  IF jsonb_array_length(prior_certs)<>n THEN
   RAISE EXCEPTION 'Incomplete historical calculation inputs' USING ERRCODE='23514';
  END IF;
  prior_inputs:=jsonb_build_object('revisions',prior_revs,'certificates',prior_certs,
   'advances',prior_advances,'cutoff',prior_cutoff,'currency','MAD');
  WITH needed AS (
   SELECT (x->>'document_id')::bigint id FROM jsonb_array_elements(prior_revs) x
   UNION SELECT (x->>'document_id')::bigint FROM jsonb_array_elements(prior_certs) x
   UNION SELECT (x->>'document_id')::bigint FROM jsonb_array_elements(prior_advances) x
   UNION SELECT (a->>'document_id')::bigint FROM jsonb_array_elements(prior_certs) x
    CROSS JOIN LATERAL jsonb_array_elements(x->'adjustments') a
  )
  SELECT coalesce(jsonb_agg(d ORDER BY (d->>'document_id')::bigint),'[]'::jsonb)
  INTO prior_docs FROM jsonb_array_elements(src->'document_evidence') d
  JOIN needed ON needed.id=(d->>'document_id')::bigint;
  previous_source:=(src-'actor_id'-'actual_state'-'row_version')||
   jsonb_build_object('certificate_no',n,'author_id',seal.author_id,
   'document_evidence',prior_docs,'calculation_inputs',prior_inputs);
  SELECT jsonb_agg(jsonb_build_object('item_code',i.item_code,'label',i.label,'unit_code',i.unit_code)
   ORDER BY i.item_code COLLATE "C") INTO metadata
   FROM market_rc073.item i JOIN market_rc073.revision_item r USING(company_id,contract_id,item_code)
   WHERE (i.company_id,i.contract_id)=(p_company,p_contract) AND r.revision_no=h.revision_no;
  amounts:=market_rc073.amounts_crosscheck(prior_inputs);
  IF amounts IS NULL THEN RAISE EXCEPTION 'Historical arithmetic unavailable' USING ERRCODE='23514'; END IF;
  material:=jsonb_build_object('schema','diavifin.market-certificate.pg-seal.v1',
   'source',previous_source,'header',to_jsonb(h)-'state'-'row_version',
   'revision',to_jsonb(rev),'item_metadata',metadata,'amounts',amounts);
  proof:=encode(sha256(convert_to(material::text,'UTF8')),'hex');
  IF material IS DISTINCT FROM seal.material OR proof IS DISTINCT FROM seal.source_sha256 THEN
   RAISE EXCEPTION 'Historical sealed material diverges at certificate %',n USING ERRCODE='55000';
  END IF;
  verified:=verified||jsonb_build_array(jsonb_build_object(
   'certificate_no',n,'cutoff',prior_cutoff,'source_sha256',proof,
   'cumulative_certified_ht',amounts->>'cumulative_certified_ht',
   'cumulative_net_to_pay',amounts->>'cumulative_net_to_pay'));
 END LOOP;
 RETURN jsonb_build_object('schema','diavifin.market-certificate.history-preview.v1',
  'company_id',p_company,'contract_id',p_contract,'certificate_no',p_certificate,
  'actor_id',who,'verified_count',p_certificate-1,'historical_seals_verified',true,
  'verified',verified,'source',src,'recipe_only',true,
  'document_content_verified',false,'submission_authorized',false,
  'approval_authorized',false,'posting_authorized',false,'production_authorized',false);
END $fn$;
REVOKE ALL ON FUNCTION market_rc073.verify_prior_certificates(bigint,bigint,integer) FROM PUBLIC;
-- No advance, revision or certificate writer is enabled by this proposal.
-- Future writers must maintain the same company lock and seal format,
-- refuse retroactive changes, validate all quantities/adjustments and
-- use independently trusted Python comparison before any state transition.

-- RC07.3: successive certificate submission and decision prototype.
-- Install after 01-07 only in an EMPTY disposable Cloud4 recipe. The
-- initial-certificate services remain unchanged. No runtime grants, no
-- production migration, no invoice allocation or ledger posting.
-- The trusted Python workpaper must be calculated independently by the
-- future application service; a matching client JSON cannot attest that.
DO $guard$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR to_regprocedure('market_rc073.verify_prior_certificates(bigint,bigint,integer)') IS NULL
 OR EXISTS(SELECT 1 FROM market_rc073.certificate)
 OR EXISTS(SELECT 1 FROM market_rc073.submission_snapshot) THEN
  RAISE EXCEPTION 'Empty disposable successive certificate fixture required';
 END IF;
END $guard$;

-- Extend only the prototype seal's certificate-number capacity.
ALTER TABLE market_rc073.submission_snapshot
 DROP CONSTRAINT submission_snapshot_certificate_no_check,
 ADD CONSTRAINT submission_snapshot_sequence_check CHECK(certificate_no BETWEEN 1 AND 100);

CREATE FUNCTION market_rc073.assert_successive_inputs(
 p_company bigint,p_contract bigint,p_certificate integer,p_cutoff date)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
BEGIN
 -- Strict chronology, complete full-BOQ revisions and active revision
 -- selected at each measurement date. Later revisions are not used yet.
 IF EXISTS(
  SELECT 1 FROM (
   SELECT r.*,row_number() OVER(ORDER BY revision_no) AS expected_no,
    lag(effective_on) OVER(ORDER BY revision_no) AS previous_date
   FROM market_rc073.revision r
   WHERE (r.company_id,r.contract_id)=(p_company,p_contract) AND r.effective_on<=p_cutoff
  ) r WHERE r.revision_no<>r.expected_no OR r.state<>'validated'
   OR (r.previous_date IS NOT NULL AND r.effective_on<=r.previous_date)
   OR r.effective_on<(SELECT start_date FROM operations.contract
                     WHERE (company_id,id)=(p_company,p_contract))
   OR NOT EXISTS(SELECT 1 FROM market_rc073.revision_item i
    WHERE (i.company_id,i.contract_id,i.revision_no)=(r.company_id,r.contract_id,r.revision_no))
 ) OR NOT EXISTS(SELECT 1 FROM market_rc073.revision r
  WHERE (r.company_id,r.contract_id,r.revision_no)=(p_company,p_contract,1)
   AND r.effective_on<=p_cutoff) THEN
  RAISE EXCEPTION 'Invalid revision chronology or empty BOQ' USING ERRCODE='23514';
 END IF;
 IF EXISTS(
  SELECT 1 FROM (
   SELECT h.*,row_number() OVER(ORDER BY certificate_no) AS expected_no,
    lag(measured_on) OVER(ORDER BY certificate_no) AS previous_date
   FROM market_rc073.certificate h WHERE (h.company_id,h.contract_id)=(p_company,p_contract)
  ) h WHERE h.certificate_no<>h.expected_no OR h.certificate_no>p_certificate
   OR h.measured_on>p_cutoff OR h.legacy_progress_id IS NOT NULL
   OR (h.previous_date IS NOT NULL AND h.measured_on<h.previous_date)
   OR h.revision_no IS DISTINCT FROM (SELECT max(r.revision_no) FROM market_rc073.revision r
    WHERE (r.company_id,r.contract_id)=(h.company_id,h.contract_id) AND r.effective_on<=h.measured_on)
   OR (NOT EXISTS(SELECT 1 FROM market_rc073.certificate_line l
       WHERE (l.company_id,l.contract_id,l.certificate_no)=(h.company_id,h.contract_id,h.certificate_no))
       AND NOT EXISTS(SELECT 1 FROM market_rc073.adjustment a
       WHERE (a.company_id,a.contract_id,a.certificate_no)=(h.company_id,h.contract_id,h.certificate_no)))
 ) THEN
  RAISE EXCEPTION 'Invalid certificate chronology or empty certificate' USING ERRCODE='23514';
 END IF;
 -- Reject non-finite numerics explicitly; PostgreSQL numeric NaN sorts high.
 IF EXISTS(SELECT 1 FROM market_rc073.revision_item i JOIN market_rc073.revision r USING(company_id,contract_id,revision_no)
 WHERE (i.company_id,i.contract_id)=(p_company,p_contract) AND r.effective_on<=p_cutoff
 AND (i.contracted_quantity::text !~ '^[0-9]+(\.[0-9]+)?$'
  OR i.unit_price_ht::text !~ '^[0-9]+(\.[0-9]+)?$'
  OR i.tax_fraction::text !~ '^[0-9]+(\.[0-9]+)?$'))
 OR EXISTS(SELECT 1 FROM market_rc073.certificate_line l
 WHERE (l.company_id,l.contract_id)=(p_company,p_contract)
 AND l.period_quantity::text !~ '^[0-9]+(\.[0-9]+)?$')
 OR EXISTS(SELECT 1 FROM market_rc073.adjustment a
 WHERE (a.company_id,a.contract_id)=(p_company,p_contract)
 AND ((a.amount_ht IS NOT NULL AND a.amount_ht::text !~ '^[0-9]+(\.[0-9]+)?$')
 OR (a.amount_tax IS NOT NULL AND a.amount_tax::text !~ '^[0-9]+(\.[0-9]+)?$')
 OR (a.settlement_ttc IS NOT NULL AND a.settlement_ttc::text !~ '^[0-9]+(\.[0-9]+)?$')))
 OR EXISTS(SELECT 1 FROM market_rc073.advance a
 WHERE (a.company_id,a.contract_id)=(p_company,p_contract)
 AND a.amount_ttc::text !~ '^[0-9]+(\.[0-9]+)?$') THEN
  RAISE EXCEPTION 'Non-finite financial source' USING ERRCODE='23514';
 END IF;
 -- At EVERY effective revision, previous measured quantities must still
 -- exist within its approved limits, even if no certificate used it yet.
 IF EXISTS(
  SELECT 1 FROM market_rc073.revision r
  CROSS JOIN LATERAL (
   SELECT l.item_code,sum(l.period_quantity) AS used
   FROM market_rc073.certificate_line l JOIN market_rc073.certificate h USING(company_id,contract_id,certificate_no)
   WHERE (l.company_id,l.contract_id)=(r.company_id,r.contract_id) AND h.measured_on<r.effective_on
   GROUP BY l.item_code
  ) used
  LEFT JOIN market_rc073.revision_item i ON
   (i.company_id,i.contract_id,i.revision_no,i.item_code)=(r.company_id,r.contract_id,r.revision_no,used.item_code)
  WHERE (r.company_id,r.contract_id)=(p_company,p_contract) AND r.effective_on<=p_cutoff
  AND (i.item_code IS NULL OR used.used>i.contracted_quantity)
 ) OR EXISTS(
  SELECT 1 FROM market_rc073.certificate h
  CROSS JOIN LATERAL (
   SELECT l.item_code,sum(l.period_quantity) AS used
   FROM market_rc073.certificate_line l
   WHERE (l.company_id,l.contract_id)=(h.company_id,h.contract_id) AND l.certificate_no<=h.certificate_no
   GROUP BY l.item_code
  ) used
  LEFT JOIN market_rc073.revision_item i ON
   (i.company_id,i.contract_id,i.revision_no,i.item_code)=(h.company_id,h.contract_id,h.revision_no,used.item_code)
  WHERE (h.company_id,h.contract_id)=(p_company,p_contract)
  AND (i.item_code IS NULL OR used.used>i.contracted_quantity)
 ) THEN
  RAISE EXCEPTION 'Cumulative quantity exceeds approved BOQ' USING ERRCODE='23514';
 END IF;
 -- An advance can only be recovered after its cleared payment date, and
 -- its own cumulative recovery must not exceed the actual paid amount.
 IF EXISTS(SELECT 1 FROM market_rc073.adjustment a
 JOIN market_rc073.certificate h USING(company_id,contract_id,certificate_no)
 LEFT JOIN market_rc073.advance v USING(company_id,contract_id,advance_no)
 LEFT JOIN treasury.payment p ON (p.company_id,p.id)=(v.company_id,v.payment_id)
 WHERE (a.company_id,a.contract_id)=(p_company,p_contract) AND a.kind='advance_recovery'
 AND (p.id IS NULL OR p.cleared_on IS NULL OR p.cleared_on>h.measured_on))
 OR EXISTS(SELECT 1 FROM market_rc073.advance v
 JOIN treasury.payment p ON (p.company_id,p.id)=(v.company_id,v.payment_id)
 WHERE (v.company_id,v.contract_id)=(p_company,p_contract) AND p.cleared_on<=p_cutoff
 AND (p.cleared_on<(SELECT min(effective_on) FROM market_rc073.revision
                    WHERE (company_id,contract_id)=(p_company,p_contract))
 OR coalesce((SELECT sum(a.settlement_ttc) FROM market_rc073.adjustment a
   WHERE (a.company_id,a.contract_id,a.advance_no)=(v.company_id,v.contract_id,v.advance_no)
    AND a.kind='advance_recovery'),0)>v.amount_ttc)) THEN
  RAISE EXCEPTION 'Invalid or excessive advance recovery' USING ERRCODE='23514';
 END IF;
END $fn$;

CREATE FUNCTION market_rc073.successive_material(
 p_company bigint,p_contract bigint,p_certificate integer,p_stage text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE who bigint; h market_rc073.certificate%ROWTYPE;
 rev market_rc073.revision%ROWTYPE; binding market_rc073.certificate_review%ROWTYPE;
 seal market_rc073.submission_snapshot%ROWTYPE;
 history jsonb; src jsonb; amounts jsonb; material jsonb; metadata jsonb; proof text;
BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('transaction_isolation')<>'serializable'
 OR current_setting('transaction_read_only')<>'off' THEN
  RAISE EXCEPTION 'Serializable isolated recipe required' USING ERRCODE='25000';
 END IF;
 IF p_company IS NULL OR p_company<1 OR p_contract IS NULL OR p_contract<1
 OR p_certificate IS NULL OR p_certificate NOT BETWEEN 2 AND 100
 OR p_stage IS NULL OR p_stage NOT IN ('submit','decide') THEN
  RAISE EXCEPTION 'Invalid successive certificate scope' USING ERRCODE='22023';
 END IF;
 who:=cloud4.actor(p_company,CASE WHEN p_stage='submit' THEN ARRAY['analyst'] ELSE ARRAY['reviewer','director'] END);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,CASE WHEN p_stage='submit' THEN ARRAY['analyst'] ELSE ARRAY['reviewer','director'] END);
 PERFORM 1 FROM operations.contract WHERE (company_id,id)=(p_company,p_contract)
 AND validation_status='validated' AND deleted_at IS NULL FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Market unavailable' USING ERRCODE='42501'; END IF;
 SELECT * INTO h FROM market_rc073.certificate
 WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,p_certificate) FOR UPDATE;
 IF NOT FOUND OR (p_stage='submit' AND (h.state,h.row_version)<>('draft',1))
 OR (p_stage='decide' AND (h.state,h.row_version)<>('submitted',2)) THEN
  RAISE EXCEPTION 'Certificate stage unavailable' USING ERRCODE='42501';
 END IF;
 SELECT * INTO binding FROM market_rc073.certificate_review r
 WHERE (r.company_id,r.contract_id,r.certificate_no)=(p_company,p_contract,p_certificate) FOR SHARE;
 IF NOT FOUND OR (p_stage='submit' AND (binding.author_id<>who OR binding.submitted_sha256 IS NOT NULL))
 OR (p_stage='decide' AND (binding.author_id=who OR binding.submitted_sha256 IS NULL)) THEN
  RAISE EXCEPTION 'Distinct actor or author binding required' USING ERRCODE='42501';
 END IF;
 PERFORM cloud4.require_open(p_company,h.period_id,h.measured_on);
 -- Invoice reconciliation and correction of historical legacy links are
 -- out of scope; refuse rather than infer balances or amend earlier seals.
 IF EXISTS(SELECT 1 FROM market_rc073.certificate_invoice
 WHERE (company_id,contract_id)=(p_company,p_contract)) THEN
  RAISE EXCEPTION 'Invoice-linked market requires separate reconciliation' USING ERRCODE='23514';
 END IF;
 -- Freeze referenced rows during this transaction. All future supported
 -- writers must use the same company lock; administrative bypass is not
 -- claimed safe for production by this disposable prototype.
 PERFORM 1 FROM market_rc073.revision r WHERE (r.company_id,r.contract_id)=(p_company,p_contract)
 ORDER BY r.revision_no FOR SHARE;
 PERFORM 1 FROM market_rc073.revision_item i WHERE (i.company_id,i.contract_id)=(p_company,p_contract)
 ORDER BY i.revision_no,i.item_code COLLATE "C" FOR SHARE;
 PERFORM 1 FROM market_rc073.item i WHERE (i.company_id,i.contract_id)=(p_company,p_contract)
 ORDER BY i.item_code COLLATE "C" FOR SHARE;
 PERFORM 1 FROM market_rc073.advance a JOIN treasury.payment p ON (p.company_id,p.id)=(a.company_id,a.payment_id)
 WHERE (a.company_id,a.contract_id)=(p_company,p_contract) ORDER BY a.advance_no FOR SHARE OF a,p;
 history:=market_rc073.verify_prior_certificates(p_company,p_contract,p_certificate);
 src:=history->'source';
 IF (src->>'actor_id')::bigint IS DISTINCT FROM who OR (src->>'author_id')::bigint IS DISTINCT FROM binding.author_id
 OR (history->>'verified_count')::integer<>p_certificate-1 THEN
  RAISE EXCEPTION 'Historical source or actor mismatch' USING ERRCODE='23514';
 END IF;
 PERFORM 1 FROM documents.document d JOIN jsonb_array_elements(src->'document_evidence') e
 ON d.id=(e->>'document_id')::bigint WHERE d.company_id=p_company ORDER BY d.id FOR SHARE OF d;
 PERFORM market_rc073.assert_successive_inputs(p_company,p_contract,p_certificate,h.measured_on);
 amounts:=market_rc073.amounts_crosscheck(src->'calculation_inputs');
 IF amounts IS NULL OR (amounts->>'line_count')::integer<>(amounts->>'matched_line_count')::integer
 OR jsonb_array_length(amounts->'certificates')<>p_certificate
 OR (amounts->>'remaining_quantity_estimate_ht')::numeric<0
 OR (amounts->>'advance_outstanding')::numeric<0
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(amounts->'certificates') a
 WHERE (a->>'certified_ht')::numeric<0 OR (a->>'tax')::numeric<0
 OR (a->>'net_to_pay')::numeric<0 OR (a->>'retention_outstanding')::numeric<0) THEN
  RAISE EXCEPTION 'Invalid successive financial amounts' USING ERRCODE='23514';
 END IF;
 SELECT * INTO STRICT rev FROM market_rc073.revision r
 WHERE (r.company_id,r.contract_id,r.revision_no)=(p_company,p_contract,h.revision_no);
 SELECT jsonb_agg(jsonb_build_object('item_code',i.item_code,'label',i.label,'unit_code',i.unit_code)
 ORDER BY i.item_code COLLATE "C") INTO metadata
 FROM market_rc073.item i JOIN market_rc073.revision_item r USING(company_id,contract_id,item_code)
 WHERE (i.company_id,i.contract_id,r.revision_no)=(p_company,p_contract,h.revision_no);
 material:=jsonb_build_object('schema','diavifin.market-certificate.pg-seal.v1',
 'source',src-'actor_id'-'actual_state'-'row_version',
 'header',to_jsonb(h)-'state'-'row_version','revision',to_jsonb(rev),'item_metadata',metadata,'amounts',amounts);
 IF octet_length(material::text)>4194304 THEN RAISE EXCEPTION 'Successive material too large' USING ERRCODE='54000'; END IF;
 proof:=encode(sha256(convert_to(material::text,'UTF8')),'hex');
 IF p_stage='decide' THEN
  SELECT * INTO seal FROM market_rc073.submission_snapshot s
  WHERE (s.company_id,s.contract_id,s.certificate_no)=(p_company,p_contract,p_certificate) FOR SHARE;
  IF NOT FOUND OR seal.author_id<>binding.author_id OR proof IS DISTINCT FROM binding.submitted_sha256
  OR proof IS DISTINCT FROM seal.source_sha256 OR material IS DISTINCT FROM seal.material
  OR (SELECT count(*) FROM market_rc073.certificate_event e
      WHERE (e.company_id,e.contract_id,e.certificate_no)=(p_company,p_contract,p_certificate))<>1
  OR NOT EXISTS(SELECT 1 FROM market_rc073.certificate_event e
   WHERE (e.company_id,e.contract_id,e.certificate_no)=(p_company,p_contract,p_certificate)
   AND e.version=2 AND e.action='submit' AND e.author_id=binding.author_id
   AND e.actor_id=binding.author_id AND e.source_sha256=proof) THEN
   RAISE EXCEPTION 'Successive submission seal or audit divergent' USING ERRCODE='55000';
  END IF;
 END IF;
 RETURN jsonb_build_object('schema','diavifin.market-certificate.successive-preview.v1',
 'company_id',p_company,'contract_id',p_contract,'certificate_no',p_certificate,
 'author_id',binding.author_id,'actor_id',who,'row_version',h.row_version,
 'source_sha256',proof,'material',material,'verified_prior_count',p_certificate-1,
 'recipe_only',true,'posting_authorized',false,'production_authorized',false);
END $fn$;

CREATE FUNCTION market_rc073.transition_successive(
 p_company bigint,p_contract bigint,p_certificate integer,p_expected_version integer,
 p_expected_sha256 text,p_expected_amounts jsonb,p_action text,p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE preview jsonb; who bigint; author bigint; proof text; state_after text;
 version_after integer; changed bigint;
BEGIN
 IF p_action IS NULL OR p_action NOT IN ('submit','approve','reject')
 OR p_expected_version IS DISTINCT FROM (CASE WHEN p_action='submit' THEN 1 ELSE 2 END)
 OR p_expected_sha256 IS NULL OR p_expected_sha256 !~ '^[0-9a-f]{64}$'
 OR p_expected_amounts IS NULL OR octet_length(p_expected_amounts::text)>4194304
 OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 500 OR length(p_reason)>500 THEN
  RAISE EXCEPTION 'Invalid successive transition contract' USING ERRCODE='22023';
 END IF;
 preview:=market_rc073.successive_material(p_company,p_contract,p_certificate,
 CASE WHEN p_action='submit' THEN 'submit' ELSE 'decide' END);
 who:=(preview->>'actor_id')::bigint;author:=(preview->>'author_id')::bigint;
 proof:=preview->>'source_sha256';
 IF proof IS DISTINCT FROM p_expected_sha256 OR (preview#>'{material,amounts}') IS DISTINCT FROM p_expected_amounts THEN
  RAISE EXCEPTION 'Stale successive proof or amount discrepancy' USING ERRCODE='55000';
 END IF;
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check,market_rc073.review_lifecycle_check,
 market_rc073.event_lifecycle_check,market_rc073.sealed_submission_check DEFERRED;
 IF p_action='submit' THEN
  UPDATE market_rc073.certificate_review SET submitted_sha256=proof
  WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,p_certificate)
  AND author_id=who AND submitted_sha256 IS NULL;
  GET DIAGNOSTICS changed=ROW_COUNT;
  IF changed<>1 THEN RAISE EXCEPTION 'Successive proof conflict' USING ERRCODE='55000'; END IF;
  state_after:='submitted';version_after:=2;
 ELSE
  state_after:=CASE WHEN p_action='approve' THEN 'validated' ELSE 'rejected' END;version_after:=3;
 END IF;
 UPDATE market_rc073.certificate SET state=state_after,row_version=version_after
 WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,p_certificate)
 AND row_version=p_expected_version AND state=CASE WHEN p_action='submit' THEN 'draft' ELSE 'submitted' END;
 GET DIAGNOSTICS changed=ROW_COUNT;
 IF changed<>1 THEN RAISE EXCEPTION 'Successive version conflict' USING ERRCODE='55000'; END IF;
 INSERT INTO market_rc073.certificate_event(company_id,contract_id,certificate_no,version,action,author_id,actor_id,reason,source_sha256)
 VALUES(p_company,p_contract,p_certificate,version_after,p_action,author,who,p_reason,proof);
 IF p_action='submit' THEN
  INSERT INTO market_rc073.submission_snapshot(company_id,contract_id,certificate_no,author_id,source_sha256,material)
  VALUES(p_company,p_contract,p_certificate,who,proof,preview->'material');
 END IF;
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check,market_rc073.review_lifecycle_check,
 market_rc073.event_lifecycle_check,market_rc073.sealed_submission_check IMMEDIATE;
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check,market_rc073.review_lifecycle_check,
 market_rc073.event_lifecycle_check,market_rc073.sealed_submission_check DEFERRED;
 RETURN jsonb_build_object('schema','diavifin.market-certificate.successive-receipt.v1',
 'company_id',p_company,'contract_id',p_contract,'certificate_no',p_certificate,
 'author_id',author,'actor_id',who,'state',state_after,'row_version',version_after,
 'source_sha256',proof,'recipe_only',true,'posting_authorized',false,'production_authorized',false);
END $fn$;

REVOKE ALL ON FUNCTION market_rc073.assert_successive_inputs(bigint,bigint,integer,date),
 market_rc073.successive_material(bigint,bigint,integer,text),
 market_rc073.transition_successive(bigint,bigint,integer,integer,text,jsonb,text,text) FROM PUBLIC;
-- Next gate: physical second/third certificate tests, overrun and recovery
-- refusals, altered prior seals, concurrent requests, terminal rejection,
-- trusted Python service and evidence verification. No production grants.

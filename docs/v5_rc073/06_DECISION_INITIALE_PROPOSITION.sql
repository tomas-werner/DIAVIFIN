-- RC07.3 first-certificate decision prototype. Install only after 01-05
-- inside the disposable Cloud4 recipe; no runtime grants or migration COMMIT.
-- The decision is restricted to a distinct mapped reviewer/director. It
-- reconstructs exactly the material sealed by proposal 05 and refuses
-- divergent evidence rather than silently recalculating a new approval.
-- This is NOT a document-signature or independent Python execution proof.
-- Both decision paths require an unchanged, open-period submission.
-- A correction/recovery path for stale or rejected submissions is separate.
DO $guard$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR to_regclass('market_rc073.submission_snapshot') IS NULL
 OR EXISTS(SELECT 1 FROM market_rc073.certificate) THEN
  RAISE EXCEPTION 'Empty isolated Cloud4 decision fixture required';
 END IF;
END $guard$;

CREATE FUNCTION market_rc073.first_decision_material(p_company bigint,p_contract bigint)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE who bigint; h market_rc073.certificate%ROWTYPE;
 rev market_rc073.revision%ROWTYPE; seal market_rc073.submission_snapshot%ROWTYPE;
 src jsonb; amounts jsonb; material jsonb; metadata jsonb; proof text; start_on date;
BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('transaction_isolation')<>'serializable'
 OR current_setting('transaction_read_only')<>'off' THEN
  RAISE EXCEPTION 'Serializable isolated recipe required' USING ERRCODE='25000';
 END IF;
 IF p_company IS NULL OR p_company<1 OR p_contract IS NULL OR p_contract<1 THEN
  RAISE EXCEPTION 'Invalid market scope' USING ERRCODE='22023';
 END IF;
 who:=cloud4.actor(p_company,ARRAY['reviewer','director']);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,ARRAY['reviewer','director']);
 SELECT start_date INTO start_on FROM operations.contract
 WHERE (company_id,id)=(p_company,p_contract) AND contract_type='purchase'
 AND validation_status='validated' AND deleted_at IS NULL FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Market unavailable' USING ERRCODE='42501'; END IF;
 SELECT * INTO h FROM market_rc073.certificate
 WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,1) FOR UPDATE;
 IF NOT FOUND OR h.state<>'submitted' OR h.row_version<>2 THEN
  RAISE EXCEPTION 'Submitted initial certificate required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO seal FROM market_rc073.submission_snapshot s
 WHERE (s.company_id,s.contract_id,s.certificate_no)=(p_company,p_contract,1) FOR SHARE;
 IF NOT FOUND OR seal.author_id=who OR NOT EXISTS(
 SELECT 1 FROM market_rc073.certificate_review r
 WHERE (r.company_id,r.contract_id,r.certificate_no)=(p_company,p_contract,1)
 AND r.author_id=seal.author_id AND r.submitted_sha256=seal.source_sha256) THEN
  RAISE EXCEPTION 'Distinct reviewer and sealed author required' USING ERRCODE='42501';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM market_rc073.certificate_event e
 WHERE (e.company_id,e.contract_id,e.certificate_no)=(p_company,p_contract,1)
 AND e.version=2 AND e.action='submit' AND e.actor_id=seal.author_id
 AND e.author_id=seal.author_id AND e.source_sha256=seal.source_sha256)
 OR (SELECT count(*) FROM market_rc073.certificate_event e
 WHERE (e.company_id,e.contract_id,e.certificate_no)=(p_company,p_contract,1))<>1 THEN
  RAISE EXCEPTION 'Invalid submission audit history' USING ERRCODE='23514';
 END IF;

 -- Lock current financial source references under the same company lock.
 -- Administrative changes outside supported writers remain outside this
 -- prototype's deployment guarantee; immutable seals preserve the decision.
 PERFORM 1 FROM core.period p JOIN core.fiscal_year f
 ON (f.company_id,f.id)=(p.company_id,p.fiscal_year_id)
 WHERE (p.company_id,p.id)=(p_company,h.period_id) FOR SHARE OF p,f;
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
 AND kind<>'retention_withheld') THEN
  RAISE EXCEPTION 'Outside initial decision recipe scope' USING ERRCODE='23514';
 END IF;
 PERFORM 1 FROM market_rc073.revision_item r
 JOIN market_rc073.item i USING(company_id,contract_id,item_code)
 WHERE (r.company_id,r.contract_id,r.revision_no)=(p_company,p_contract,1)
 ORDER BY r.item_code COLLATE "C" FOR SHARE OF r,i;
 PERFORM 1 FROM operations.contract m JOIN core.project p ON (p.company_id,p.id)=(m.company_id,m.project_id)
 JOIN operations.party a ON (a.company_id,a.id)=(m.company_id,m.party_id)
 WHERE (m.company_id,m.id)=(p_company,p_contract) FOR SHARE OF p,a;
 PERFORM 1 FROM documents.document d
 JOIN jsonb_array_elements(seal.material#>'{source,document_evidence}') e
 ON d.id=(e->>'document_id')::bigint
 WHERE d.company_id=p_company ORDER BY d.id FOR SHARE OF d;

 -- Never substitute the stored seal for current source validation. The
 -- existing source routine rechecks the company, references and open period.
 src:=market_rc073.certificate_source(p_company,p_contract,1);
 IF (src->>'actor_id')::bigint IS DISTINCT FROM who
 OR (src->>'author_id')::bigint IS DISTINCT FROM seal.author_id
 OR src->>'actual_state'<>'submitted' THEN
  RAISE EXCEPTION 'Decision identity divergent' USING ERRCODE='42501';
 END IF;
 amounts:=market_rc073.amounts_crosscheck(src->'calculation_inputs');
 IF amounts IS NULL OR (amounts->>'line_count')::integer<>(amounts->>'matched_line_count')::integer
 OR (amounts->>'cumulative_net_to_pay')::numeric<0
 OR (amounts->>'retention_outstanding')::numeric<0
 OR (amounts->>'remaining_quantity_estimate_ht')::numeric<0 THEN
  RAISE EXCEPTION 'Invalid reconstructed financial amounts' USING ERRCODE='23514';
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
  RAISE EXCEPTION 'Decision material too large' USING ERRCODE='54000';
 END IF;
 proof:=encode(sha256(convert_to(material::text,'UTF8')),'hex');
 IF material IS DISTINCT FROM seal.material OR proof IS DISTINCT FROM seal.source_sha256 THEN
  RAISE EXCEPTION 'Submitted financial material changed' USING ERRCODE='55000';
 END IF;
 RETURN jsonb_build_object('schema','diavifin.market-certificate.initial-decision-preview.v1',
 'company_id',p_company,'contract_id',p_contract,'certificate_no',1,
 'author_id',seal.author_id,'reviewer_id',who,'row_version',2,
 'source_sha256',proof,'material',material,'recipe_only',true,
 'posting_authorized',false,'production_authorized',false);
END $fn$;

CREATE FUNCTION market_rc073.decide_first_certificate(
 p_company bigint,p_contract bigint,p_expected_version integer,
 p_expected_sha256 text,p_expected_amounts jsonb,p_action text,p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE preview jsonb; who bigint; author bigint; proof text; next_state text; changed bigint;
BEGIN
 IF p_expected_version IS DISTINCT FROM 2 OR p_expected_sha256 IS NULL
 OR p_expected_sha256 !~ '^[0-9a-f]{64}$' OR p_expected_amounts IS NULL
 OR octet_length(p_expected_amounts::text)>4194304
 OR p_action IS NULL OR p_action NOT IN ('approve','reject')
 OR p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 500
 OR length(p_reason)>500 THEN
  RAISE EXCEPTION 'Invalid initial decision contract' USING ERRCODE='22023';
 END IF;
 preview:=market_rc073.first_decision_material(p_company,p_contract);
 who:=(preview->>'reviewer_id')::bigint;author:=(preview->>'author_id')::bigint;
 proof:=preview->>'source_sha256';
 IF proof IS DISTINCT FROM p_expected_sha256
 OR (preview#>'{material,amounts}') IS DISTINCT FROM p_expected_amounts THEN
  RAISE EXCEPTION 'Stale decision proof or amount discrepancy' USING ERRCODE='55000';
 END IF;
 next_state:=CASE p_action WHEN 'approve' THEN 'validated' ELSE 'rejected' END;
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check,market_rc073.review_lifecycle_check,
  market_rc073.event_lifecycle_check,market_rc073.sealed_submission_check DEFERRED;
 UPDATE market_rc073.certificate SET state=next_state,row_version=3
 WHERE (company_id,contract_id,certificate_no)=(p_company,p_contract,1)
 AND state='submitted' AND row_version=2;
 GET DIAGNOSTICS changed=ROW_COUNT;
 IF changed<>1 THEN RAISE EXCEPTION 'Decision version conflict' USING ERRCODE='55000'; END IF;
 INSERT INTO market_rc073.certificate_event(company_id,contract_id,certificate_no,version,
 action,author_id,actor_id,reason,source_sha256)
 VALUES(p_company,p_contract,1,3,p_action,author,who,p_reason,proof);
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check,market_rc073.review_lifecycle_check,
  market_rc073.event_lifecycle_check,market_rc073.sealed_submission_check IMMEDIATE;
 SET CONSTRAINTS market_rc073.certificate_lifecycle_check,market_rc073.review_lifecycle_check,
  market_rc073.event_lifecycle_check,market_rc073.sealed_submission_check DEFERRED;
 RETURN jsonb_build_object('schema','diavifin.market-certificate.initial-decision-receipt.v1',
 'company_id',p_company,'contract_id',p_contract,'certificate_no',1,
 'author_id',author,'reviewer_id',who,'state',next_state,'row_version',3,
 'source_sha256',proof,'recipe_only',true,'posting_authorized',false,'production_authorized',false);
END $fn$;

REVOKE ALL ON FUNCTION market_rc073.first_decision_material(bigint,bigint),
 market_rc073.decide_first_certificate(bigint,bigint,integer,text,jsonb,text,text) FROM PUBLIC;
-- No grant, commit, invoice/payment change or journal posting.
-- Required next: test both decisions, stale BOQ/document source, dual-role
-- self-approval, separate login grants, concurrency and retry/recovery.
-- The caller's matching amounts alone cannot attest independent Python
-- execution. No production deployment until the trusted service and all
-- release gates are verified.

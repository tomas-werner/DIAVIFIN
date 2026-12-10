-- RC07.3: candidate scoped PostgreSQL source for the pure calculation engine.
-- Execute after proposals 01 and 02, before their enclosing ROLLBACK, on a
-- disposable normalized Cloud4 fixture. No COMMIT, no role grants, no writer.
-- This is not the approval API and does not authorize any financial operation.
-- Caller must use REPEATABLE READ or SERIALIZABLE. cloud4.actor locks its
-- authorization rows, so this preview requires a read-write transaction.
-- An eventual writer must serialize all sources and re-read the exact proof.
CREATE FUNCTION market_rc073.certificate_source(p_company bigint,p_contract bigint,p_certificate integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
DECLARE who bigint; market operations.contract%ROWTYPE;
 head market_rc073.certificate%ROWTYPE; review market_rc073.certificate_review%ROWTYPE;
 cutoff date; revs jsonb; certs jsonb; advs jsonb; docs jsonb;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst','reviewer','director']);
 IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable')
 OR current_setting('transaction_read_only')<>'off' THEN
  RAISE EXCEPTION 'Consistent preview transaction required' USING ERRCODE='25000';
 END IF;
 IF p_contract IS NULL OR p_contract<1 OR p_certificate IS NULL OR p_certificate NOT BETWEEN 1 AND 10000 THEN
  RAISE EXCEPTION 'Invalid market selection' USING ERRCODE='22023';
 END IF;
 SELECT * INTO market FROM operations.contract
 WHERE (company_id,id)=(p_company,p_contract) AND contract_type='purchase'
 AND currency_code='MAD' AND validation_status='validated' AND deleted_at IS NULL FOR SHARE;
 IF NOT FOUND OR market.project_id IS NULL THEN RAISE EXCEPTION 'Market unavailable' USING ERRCODE='42501'; END IF;
 IF NOT EXISTS(SELECT 1 FROM core.project p WHERE (p.company_id,p.id)=(p_company,market.project_id)
 AND p.validation_status='validated' AND p.deleted_at IS NULL)
 OR NOT EXISTS(SELECT 1 FROM operations.party p WHERE (p.company_id,p.id)=(p_company,market.party_id)
 AND p.is_supplier AND p.validation_status='validated' AND p.deleted_at IS NULL) THEN
  RAISE EXCEPTION 'Invalid market references' USING ERRCODE='23514';
 END IF;
 SELECT * INTO head FROM market_rc073.certificate c
 WHERE (c.company_id,c.contract_id,c.certificate_no)=(p_company,p_contract,p_certificate) FOR SHARE;
 IF NOT FOUND OR head.state NOT IN ('draft','submitted') THEN
  RAISE EXCEPTION 'Certificate unavailable for preview' USING ERRCODE='42501';
 END IF;
 SELECT * INTO review FROM market_rc073.certificate_review r
 WHERE (r.company_id,r.contract_id,r.certificate_no)=(p_company,p_contract,p_certificate);
 IF NOT FOUND THEN RAISE EXCEPTION 'Author binding absent' USING ERRCODE='23514'; END IF;
 IF who<>review.author_id THEN
  IF head.state='draft' THEN RAISE EXCEPTION 'Draft author required' USING ERRCODE='42501'; END IF;
  PERFORM cloud4.actor(p_company,ARRAY['reviewer','director']);
 END IF;
 cutoff:=head.measured_on;
 IF cutoff<market.start_date OR (SELECT count(*) FROM market_rc073.certificate c
 WHERE (c.company_id,c.contract_id)=(p_company,p_contract))<>p_certificate
 OR EXISTS(SELECT 1 FROM market_rc073.certificate c
 WHERE (c.company_id,c.contract_id)=(p_company,p_contract)
 AND c.certificate_no<p_certificate AND c.state<>'validated') THEN
  RAISE EXCEPTION 'Incomplete or incompatible certificate history' USING ERRCODE='23514';
 END IF;
 -- Dates and open current period; no invented period or project association.
 IF EXISTS(
 SELECT 1 FROM market_rc073.certificate c
 LEFT JOIN core.period p ON (p.company_id,p.id)=(c.company_id,c.period_id)
 LEFT JOIN core.fiscal_year f ON (f.company_id,f.id)=(p.company_id,p.fiscal_year_id)
 WHERE (c.company_id,c.contract_id)=(p_company,p_contract)
 AND (p.id IS NULL OR f.id IS NULL OR p.period_type<>'month'
 OR c.measured_on NOT BETWEEN p.start_date AND p.end_date
 OR p.start_date<f.start_date OR p.end_date>f.end_date
 OR c.measured_on<market.start_date OR c.measured_on>cutoff
 OR (c.certificate_no=p_certificate AND (p.closed OR f.closed)))) THEN
  RAISE EXCEPTION 'Incompatible or closed period' USING ERRCODE='23514';
 END IF;
 IF EXISTS(
 SELECT 1 FROM market_rc073.certificate c
 LEFT JOIN sector.project_progress s ON (s.company_id,s.id)=(c.company_id,c.legacy_progress_id)
 WHERE (c.company_id,c.contract_id)=(p_company,p_contract) AND c.legacy_progress_id IS NOT NULL
 AND (s.id IS NULL OR s.validation_status<>'validated' OR s.deleted_at IS NOT NULL
 OR (s.contract_id,s.project_id,s.period_id,s.measured_on)
 IS DISTINCT FROM (c.contract_id,market.project_id,c.period_id,c.measured_on))) THEN
  RAISE EXCEPTION 'Legacy progress link divergent' USING ERRCODE='23514';
 END IF;
 -- No allocation inference. Initial scope excludes an advance payment already
 -- applied directly to an invoice; later reconciliation must support recovery.
 IF EXISTS(
 SELECT 1 FROM market_rc073.advance a
 LEFT JOIN treasury.payment p ON (p.company_id,p.id)=(a.company_id,a.payment_id)
 WHERE (a.company_id,a.contract_id)=(p_company,p_contract)
 AND (p.id IS NULL OR p.validation_status<>'validated' OR p.deleted_at IS NOT NULL
 OR p.party_id IS DISTINCT FROM market.party_id OR p.direction<>'outgoing'
 OR p.payment_state<>'cleared' OR p.cleared_on IS NULL OR p.cleared_on<p.payment_date
 OR p.currency_code<>'MAD' OR p.fx_rate_to_base<>1 OR p.amount<>a.amount_ttc
 OR EXISTS(SELECT 1 FROM operations.payment_allocation x
 WHERE (x.company_id,x.payment_id)=(a.company_id,a.payment_id) AND x.deleted_at IS NULL))) THEN
  RAISE EXCEPTION 'Advance evidence or allocation divergent' USING ERRCODE='23514';
 END IF;
 SELECT coalesce(jsonb_agg(jsonb_build_object(
  'revision_no',r.revision_no,'effective_on',r.effective_on,'reference',r.reference,
  'document_id',r.document_id,'state',r.state,'items',
  (SELECT coalesce(jsonb_agg(jsonb_build_object('item_code',i.item_code,
    'contracted_quantity',i.contracted_quantity::text,'unit_price_ht',i.unit_price_ht::text,
    'tax_fraction',i.tax_fraction::text) ORDER BY i.item_code),'[]'::jsonb)
   FROM market_rc073.revision_item i
   WHERE (i.company_id,i.contract_id,i.revision_no)=(r.company_id,r.contract_id,r.revision_no))
 ) ORDER BY r.revision_no),'[]'::jsonb) INTO revs
 FROM market_rc073.revision r WHERE (r.company_id,r.contract_id)=(p_company,p_contract)
 AND r.effective_on<=cutoff;
 SELECT coalesce(jsonb_agg(jsonb_build_object(
  'certificate_no',c.certificate_no,'revision_no',c.revision_no,'measured_on',c.measured_on,
  'period_start',p.start_date,'period_end',p.end_date,'reference',c.reference,'document_id',c.document_id,
  'state',CASE WHEN c.certificate_no=p_certificate THEN 'validated' ELSE c.state END,
  'lines',(SELECT coalesce(jsonb_agg(jsonb_build_object('item_code',l.item_code,'period_quantity',l.period_quantity::text)
   ORDER BY l.item_code),'[]'::jsonb) FROM market_rc073.certificate_line l
   WHERE (l.company_id,l.contract_id,l.certificate_no)=(c.company_id,c.contract_id,c.certificate_no)),
  'adjustments',(SELECT coalesce(jsonb_agg(jsonb_build_object('line_no',a.line_no,'kind',a.kind,
   'advance_no',a.advance_no,'amount_ht',a.amount_ht::text,'amount_tax',a.amount_tax::text,
   'settlement_ttc',a.settlement_ttc::text,'reason',a.reason,'document_id',a.document_id)
   ORDER BY a.line_no),'[]'::jsonb) FROM market_rc073.adjustment a
   WHERE (a.company_id,a.contract_id,a.certificate_no)=(c.company_id,c.contract_id,c.certificate_no))
 ) ORDER BY c.certificate_no),'[]'::jsonb) INTO certs
 FROM market_rc073.certificate c JOIN core.period p ON (p.company_id,p.id)=(c.company_id,c.period_id)
 WHERE (c.company_id,c.contract_id)=(p_company,p_contract);
 SELECT coalesce(jsonb_agg(jsonb_build_object('advance_no',a.advance_no,'payment_id',a.payment_id,
  'paid_on',p.cleared_on,'document_id',a.document_id,'amount_ttc',a.amount_ttc::text)
  ORDER BY a.advance_no),'[]'::jsonb) INTO advs
 FROM market_rc073.advance a JOIN treasury.payment p ON (p.company_id,p.id)=(a.company_id,a.payment_id)
 WHERE (a.company_id,a.contract_id)=(p_company,p_contract) AND p.cleared_on<=cutoff;
 -- Return only IDs and hashes of evidence, not storage keys or private files.
 WITH needed AS (
  SELECT (x->>'document_id')::bigint id FROM jsonb_array_elements(revs) x
  UNION SELECT (x->>'document_id')::bigint FROM jsonb_array_elements(certs) x
  UNION SELECT (x->>'document_id')::bigint FROM jsonb_array_elements(advs) x
  UNION SELECT (a->>'document_id')::bigint FROM jsonb_array_elements(certs) x
        CROSS JOIN LATERAL jsonb_array_elements(x->'adjustments') a
 )
 SELECT coalesce(jsonb_agg(jsonb_build_object('document_id',n.id,'sha256',d.sha256)
 ORDER BY n.id),'[]'::jsonb) INTO docs FROM needed n
 LEFT JOIN documents.document d ON (d.company_id,d.id)=(p_company,n.id)
 AND d.deleted_at IS NULL;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(docs) x
 WHERE x->>'sha256' IS NULL OR x->>'sha256' !~ '^[0-9a-fA-F]{64}$') THEN
  RAISE EXCEPTION 'Missing document evidence' USING ERRCODE='23514';
 END IF;
 -- Candidate state is normalized ONLY inside calculation inputs; the actual
 -- state/version are separate. No persisted digest or approval is asserted.
 RETURN jsonb_build_object('schema','diavifin.market-certificate.pg-source.preview.v1',
 'company_id',p_company,'contract_id',p_contract,'certificate_no',p_certificate,
 'project_id',market.project_id,'party_id',market.party_id,'author_id',review.author_id,
 'actual_state',head.state,'row_version',head.row_version,'actor_id',who,
 'market_row_version',market.row_version,'document_evidence',docs,
 'calculation_inputs',jsonb_build_object('revisions',revs,'certificates',certs,'advances',advs,
 'cutoff',cutoff,'currency','MAD'),
 'recipe_only',true,'approval_authorized',false,'production_authorized',false);
END $fn$;
REVOKE ALL ON FUNCTION market_rc073.certificate_source(bigint,bigint,integer) FROM PUBLIC;
-- Required: physical test with mapped session_user on disposable Cloud4,
-- bounded source size, complete historical seals and exact independently
-- recomputed amounts, immutable revision/advance provenance, restricted owner,
-- explicit grants and atomic decision service. This routine is not a writer.

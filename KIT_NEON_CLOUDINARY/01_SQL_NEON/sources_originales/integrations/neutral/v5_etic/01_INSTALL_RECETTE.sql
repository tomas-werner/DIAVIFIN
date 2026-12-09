-- V5 Alpha: selected documentary evidence for annual ETIC workpapers.
-- Isolated synthetic database only. No official publication or writes.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$' OR current_setting('server_version_num')::int<150000
 OR to_regclass('public.pilot_records') IS NOT NULL OR to_regprocedure('cloud4.funding_source(bigint,bigint)') IS NULL THEN
  RAISE EXCEPTION 'Isolated Cloud4 ETIC recipe required'; END IF;
END $$;
CREATE ROLE diavifin_v5_etic_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_etic_reader;
CREATE FUNCTION cloud4.etic_source(p_company bigint,p_year bigint,p_documents bigint[],p_guarantees bigint[]) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE annual jsonb; docs jsonb; guarantees jsonb; cutoff date;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 PERFORM cloud4.lock_company(p_company);
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 IF p_documents IS NULL OR p_guarantees IS NULL OR cardinality(p_documents)>2000 OR cardinality(p_guarantees)>2000
 OR coalesce(array_ndims(p_documents),1)<>1 OR coalesce(array_ndims(p_guarantees),1)<>1
 OR EXISTS(SELECT 1 FROM unnest(p_documents) AS x(id) WHERE id IS NULL OR id<=0 OR id>=1000000000000000000)
 OR EXISTS(SELECT 1 FROM unnest(p_guarantees) AS x(id) WHERE id IS NULL OR id<=0 OR id>=1000000000000000000)
 OR (SELECT count(DISTINCT id) FROM unnest(p_documents) AS x(id))<>cardinality(p_documents)
 OR (SELECT count(DISTINCT id) FROM unnest(p_guarantees) AS x(id))<>cardinality(p_guarantees) THEN
  RAISE EXCEPTION 'Invalid evidence identity list'; END IF;
 annual:=cloud4.funding_source(p_company,p_year);
 SELECT end_date INTO STRICT cutoff FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_year) AND closed;
 -- Metadata only: no storage keys, no file contents or unselected documents.
 SELECT coalesce(jsonb_agg(jsonb_build_object('document_id',d.id,'company_id',d.company_id,'sha256',lower(d.sha256::text),'issued_on',d.issued_on) ORDER BY d.id),'[]'::jsonb) INTO docs
 FROM documents.document d WHERE d.company_id=p_company AND d.id=ANY(p_documents) AND d.deleted_at IS NULL AND d.sha256 IS NOT NULL;
 IF jsonb_array_length(docs)<>cardinality(p_documents) THEN RAISE EXCEPTION 'Evidence unavailable'; END IF;
 -- The mutable current register is NOT an archived guarantee snapshot.
 -- Select only explicitly reviewed, dated, validated MAD records with a referenced document.
 SELECT coalesce(jsonb_agg(jsonb_build_object('guarantee_id',g.id,'company_id',g.company_id,'direction',g.direction,'amount',round(g.amount,2)::text,'currency',g.currency_code::text,'start_date',g.start_date,'expiry_date',g.expiry_date,'document_id',g.source_document_id,'row_version',g.row_version,'guarantee_type',g.guarantee_type) ORDER BY g.id),'[]'::jsonb) INTO guarantees
 FROM treasury.guarantee g WHERE g.company_id=p_company AND g.id=ANY(p_guarantees) AND g.deleted_at IS NULL AND g.validation_status='validated'
 AND g.currency_code='MAD' AND g.amount>0 AND g.amount=round(g.amount,2)
 AND g.start_date<=cutoff AND (g.expiry_date IS NULL OR g.expiry_date>=cutoff)
 AND g.source_document_id=ANY(p_documents);
 IF jsonb_array_length(guarantees)<>cardinality(p_guarantees) THEN RAISE EXCEPTION 'Guarantee evidence unavailable'; END IF;
 RETURN jsonb_build_object('recipe_only',true,'company_id',p_company,'fiscal_year_id',p_year,'cutoff',cutoff,'annual',annual,'documents',docs,'guarantees',guarantees);
END $$;
REVOKE ALL ON FUNCTION cloud4.etic_source(bigint,bigint,bigint[],bigint[]) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_funding_reader,diavifin_v5_statement_reader;
GRANT EXECUTE ON FUNCTION cloud4.etic_source(bigint,bigint,bigint[],bigint[]) TO diavifin_v5_etic_reader;
COMMIT;

-- Proposition de persistance versionnee des hypotheses de marche.
-- RECETTE UNIQUEMENT : aucune installation permanente, aucun droit applicatif.
BEGIN;
SET LOCAL search_path=pg_catalog,public;
DO $guard$ BEGIN
 IF current_database()<>'diavifin_test_normalized'
    OR inet_server_addr() IS NULL
    OR to_regclass('core.company') IS NULL
    OR to_regclass('public.pilot_workspaces') IS NOT NULL THEN
  RAISE EXCEPTION 'Base normalisee locale jetable requise';
 END IF;
END $guard$;

CREATE SCHEMA market_draft_rc073;
REVOKE ALL ON SCHEMA market_draft_rc073 FROM PUBLIC;
CREATE TABLE market_draft_rc073.snapshot (
 company_id bigint NOT NULL,
 contract_id bigint NOT NULL,
 scenario_id bigint NOT NULL,
 cutoff_period_id bigint NOT NULL,
 version_no integer NOT NULL CHECK(version_no>0),
 previous_version integer,
 project_id bigint NOT NULL,
 contract_row_version integer NOT NULL CHECK(contract_row_version>0),
 scenario_row_version integer NOT NULL CHECK(scenario_row_version>0),
 source_digest text NOT NULL CHECK(source_digest ~ '^[0-9a-f]{64}$'),
 snapshot_digest text NOT NULL CHECK(snapshot_digest ~ '^[0-9a-f]{64}$'),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object' AND octet_length(payload::text)<=1000000),
 author_id bigint NOT NULL REFERENCES core.app_user(id),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 state text NOT NULL DEFAULT 'draft' CHECK(state='draft'),
 PRIMARY KEY(company_id,contract_id,scenario_id,cutoff_period_id,version_no),
 FOREIGN KEY(company_id,contract_id) REFERENCES operations.contract(company_id,id),
 FOREIGN KEY(company_id,project_id) REFERENCES core.project(company_id,id),
 FOREIGN KEY(company_id,scenario_id) REFERENCES planning.scenario(company_id,id),
 FOREIGN KEY(company_id,cutoff_period_id) REFERENCES core.period(company_id,id),
 FOREIGN KEY(company_id,contract_id,scenario_id,cutoff_period_id,previous_version)
 REFERENCES market_draft_rc073.snapshot(company_id,contract_id,scenario_id,cutoff_period_id,version_no),
 CHECK((version_no=1 AND previous_version IS NULL) OR
       (version_no>1 AND previous_version IS NOT NULL AND previous_version=version_no-1))
);
-- Do not assert the hash is a digital signature or documentary validation.
COMMENT ON TABLE market_draft_rc073.snapshot IS 'Hypotheses de simulation seulement; aucune ecriture, validation, publication ni approbation.';
ALTER TABLE market_draft_rc073.snapshot ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA market_draft_rc073 FROM PUBLIC;

CREATE FUNCTION market_draft_rc073.immutable() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
BEGIN
 RAISE EXCEPTION 'Historique de simulation immutable' USING ERRCODE='55000';
END $fn$;
CREATE TRIGGER immutable_snapshot BEFORE UPDATE OR DELETE
 ON market_draft_rc073.snapshot FOR EACH ROW EXECUTE FUNCTION market_draft_rc073.immutable();
CREATE TRIGGER immutable_snapshot_truncate BEFORE TRUNCATE
 ON market_draft_rc073.snapshot FOR EACH STATEMENT EXECUTE FUNCTION market_draft_rc073.immutable();

-- Common scoped source, with locks covering the membership and source rows.
-- Actor is an explicit trusted fixture mapping, not a credential.
CREATE FUNCTION market_draft_rc073.source_context(
 p_company bigint,p_contract bigint,p_scenario bigint,p_period bigint,p_actor bigint
) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
DECLARE market operations.contract%ROWTYPE; scenario planning.scenario%ROWTYPE;
 period core.period%ROWTYPE; project core.project%ROWTYPE; result jsonb;
BEGIN
 PERFORM 1 FROM core.company_access a
 JOIN core.organization_member m ON
  (m.organization_id,m.user_id,m.role_code)=(a.organization_id,a.user_id,a.role_code)
 JOIN core.app_user u ON u.id=a.user_id
 JOIN core.company c ON (c.organization_id,c.id)=(a.organization_id,a.company_id)
 WHERE a.company_id=p_company AND a.user_id=p_actor
 AND a.role_code IN ('analyst','reviewer','director') AND m.active AND u.active AND c.active
 FOR SHARE OF a,m,u,c;
 IF NOT FOUND THEN
  RAISE EXCEPTION 'Auteur sans habilitation dans la societe' USING ERRCODE='42501';
 END IF;
 SELECT * INTO market FROM operations.contract
 WHERE (company_id,id)=(p_company,p_contract) FOR UPDATE;
 IF NOT FOUND OR market.deleted_at IS NOT NULL OR market.validation_status<>'validated'
    OR market.contract_type<>'purchase' OR market.currency_code<>'MAD'
    OR market.project_id IS NULL THEN
  RAISE EXCEPTION 'Marche achat MAD valide requis' USING ERRCODE='23514';
 END IF;
 SELECT * INTO scenario FROM planning.scenario
 WHERE (company_id,id)=(p_company,p_scenario) FOR SHARE;
 IF NOT FOUND OR scenario.deleted_at IS NOT NULL THEN
  RAISE EXCEPTION 'Scenario absent ou supprime' USING ERRCODE='23514';
 END IF;
 SELECT * INTO period FROM core.period
 WHERE (company_id,id)=(p_company,p_period) FOR SHARE;
 IF NOT FOUND OR period.period_type<>'month'
    OR period.start_date<scenario.start_date OR period.end_date>scenario.end_date
    OR market.start_date>period.end_date THEN
  RAISE EXCEPTION 'Arrete hors perimetre' USING ERRCODE='23514';
 END IF;
 SELECT * INTO project FROM core.project
 WHERE (company_id,id)=(p_company,market.project_id) FOR SHARE;
 IF NOT FOUND OR project.deleted_at IS NOT NULL OR project.validation_status<>'validated' THEN
  RAISE EXCEPTION 'Projet non valide' USING ERRCODE='23514';
 END IF;
 -- Source proof covers normalized scope, versions and relevant dates,
 -- not the actual ledger or completeness of the documentary history.
 result:=jsonb_build_object('company_id',p_company,'contract_id',p_contract,
 'scenario_id',p_scenario,'cutoff_period_id',p_period,'project_id',project.id,
 'contract_row_version',market.row_version,'scenario_row_version',scenario.row_version,
 'project_row_version',project.row_version,'contract_reference',market.reference,
 'contract_start',market.start_date,'contract_end',market.end_date,
 'currency','MAD','period_start',period.start_date,'cutoff',period.end_date,
 'scenario_start',scenario.start_date,'scenario_end',scenario.end_date,
 'period_closed',period.closed);
 RETURN result||jsonb_build_object('source_digest',
  encode(sha256(convert_to(result::text,'UTF8')),'hex'));
END $fn$;

-- Trusted fixture/adapter actor argument, not an authentication mechanism.
-- No SECURITY DEFINER and no runtime grant. The caller must already be
-- authenticated and mapped to a normalized actor by a future server adapter.
CREATE FUNCTION market_draft_rc073.append_snapshot(
 p_company bigint,p_contract bigint,p_scenario bigint,p_period bigint,
 p_actor bigint,p_expected_version integer,p_contract_version integer,
 p_scenario_version integer,p_source_digest text,p_payload jsonb
) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
DECLARE context jsonb; n integer; saved market_draft_rc073.snapshot%ROWTYPE;
BEGIN
 IF p_company IS NULL OR p_contract IS NULL OR p_scenario IS NULL OR p_period IS NULL OR
    p_actor IS NULL OR p_expected_version IS NULL OR p_expected_version<0 OR
    p_expected_version>=2147483646 OR p_contract_version IS NULL OR p_scenario_version IS NULL
    OR p_source_digest IS NULL OR p_source_digest !~ '^[0-9a-f]{64}$'
    OR p_payload IS NULL OR jsonb_typeof(p_payload)<>'object'
    OR octet_length(p_payload::text)>1000000 THEN
  RAISE EXCEPTION 'Structure de brouillon invalide' USING ERRCODE='22023';
 END IF;
 IF NOT (p_payload ?& ARRAY['reference','revisions','certificates','advances'])
    OR (p_payload - ARRAY['reference','revisions','certificates','advances']) <> '{}'::jsonb
    OR jsonb_typeof(p_payload->'reference')<>'string'
    OR length(btrim(p_payload->>'reference')) NOT BETWEEN 1 AND 500
    OR jsonb_typeof(p_payload->'revisions')<>'array'
    OR jsonb_typeof(p_payload->'certificates')<>'array'
    OR jsonb_typeof(p_payload->'advances')<>'array' THEN
  RAISE EXCEPTION 'Champs de simulation non conformes' USING ERRCODE='22023';
 END IF;
 IF jsonb_array_length(p_payload->'revisions') NOT BETWEEN 1 AND 50
    OR jsonb_array_length(p_payload->'certificates')>100
    OR jsonb_array_length(p_payload->'advances')>100 THEN
  RAISE EXCEPTION 'Limites de simulation depassees' USING ERRCODE='22023';
 END IF;
 context:=market_draft_rc073.source_context(p_company,p_contract,p_scenario,p_period,p_actor);
 IF (context->>'contract_row_version')::integer<>p_contract_version
    OR (context->>'scenario_row_version')::integer<>p_scenario_version
    OR context->>'source_digest'<>p_source_digest THEN
  RAISE EXCEPTION 'Source modifiee' USING ERRCODE='40001';
 END IF;
 SELECT coalesce(max(version_no),0) INTO n FROM market_draft_rc073.snapshot
 WHERE (company_id,contract_id,scenario_id,cutoff_period_id)=(p_company,p_contract,p_scenario,p_period);
 IF n<>p_expected_version THEN
  RAISE EXCEPTION 'Conflit de version' USING ERRCODE='40001';
 END IF;
 INSERT INTO market_draft_rc073.snapshot(
  company_id,contract_id,scenario_id,cutoff_period_id,version_no,previous_version,
  project_id,contract_row_version,scenario_row_version,source_digest,snapshot_digest,payload,author_id)
 VALUES(p_company,p_contract,p_scenario,p_period,n+1,nullif(n,0),(context->>'project_id')::bigint,
        p_contract_version,p_scenario_version,p_source_digest,
        encode(sha256(convert_to(p_payload::text,'UTF8')),'hex'),p_payload,p_actor)
 RETURNING * INTO saved;
 RETURN jsonb_build_object('version_no',saved.version_no,'snapshot_digest',saved.snapshot_digest,
   'state','draft','source_completeness_verified',false,'approval_authorized',false,
   'posting_authorized',false,'production_authorized',false);
END $fn$;

-- Bounded history without payloads. Scope and permissions are rechecked.
CREATE FUNCTION market_draft_rc073.list_snapshots(
 p_company bigint,p_contract bigint,p_scenario bigint,p_period bigint,p_actor bigint,
 p_before integer DEFAULT NULL,p_limit integer DEFAULT 25
) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
DECLARE context jsonb; result jsonb; head integer;
BEGIN
 IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 50 OR
    (p_before IS NOT NULL AND p_before<1) THEN
  RAISE EXCEPTION 'Pagination invalide' USING ERRCODE='22023';
 END IF;
 context:=market_draft_rc073.source_context(p_company,p_contract,p_scenario,p_period,p_actor);
 SELECT coalesce(max(version_no),0) INTO head FROM market_draft_rc073.snapshot
 WHERE (company_id,contract_id,scenario_id,cutoff_period_id)=(p_company,p_contract,p_scenario,p_period);
 SELECT coalesce(jsonb_agg(row_data ORDER BY version_no DESC),'[]'::jsonb) INTO result FROM (
  SELECT version_no,jsonb_build_object('version_no',version_no,'previous_version',previous_version,
   'author_id',author_id,'created_at',created_at,'state',state,
   'reference',payload->>'reference','snapshot_digest',snapshot_digest,
   'source_digest',source_digest,'source_current',source_digest=context->>'source_digest') AS row_data
  FROM market_draft_rc073.snapshot
  WHERE (company_id,contract_id,scenario_id,cutoff_period_id)=(p_company,p_contract,p_scenario,p_period)
  AND (p_before IS NULL OR version_no<p_before)
  ORDER BY version_no DESC LIMIT p_limit
 ) AS page;
 RETURN jsonb_build_object('source',context,'head_version',head,'versions',result,
  'next_before',CASE WHEN jsonb_array_length(result)=p_limit AND
    (result->(p_limit-1)->>'version_no')::integer>1
    THEN (result->(p_limit-1)->>'version_no')::integer ELSE NULL END,
  'state','draft','production_authorized',false);
END $fn$;

CREATE FUNCTION market_draft_rc073.load_snapshot(
 p_company bigint,p_contract bigint,p_scenario bigint,p_period bigint,p_actor bigint,
 p_version integer
) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog AS $fn$
DECLARE context jsonb; saved market_draft_rc073.snapshot%ROWTYPE;
BEGIN
 IF p_version IS NULL OR p_version<1 THEN
  RAISE EXCEPTION 'Version invalide' USING ERRCODE='22023';
 END IF;
 context:=market_draft_rc073.source_context(p_company,p_contract,p_scenario,p_period,p_actor);
 SELECT * INTO saved FROM market_draft_rc073.snapshot
 WHERE (company_id,contract_id,scenario_id,cutoff_period_id,version_no)=
 (p_company,p_contract,p_scenario,p_period,p_version);
 IF NOT FOUND THEN RAISE EXCEPTION 'Brouillon introuvable' USING ERRCODE='P0002'; END IF;
 IF saved.snapshot_digest<>encode(sha256(convert_to(saved.payload::text,'UTF8')),'hex') THEN
  RAISE EXCEPTION 'Integrite du brouillon incoherente' USING ERRCODE='55000';
 END IF;
 RETURN jsonb_build_object('source',context,'version_no',saved.version_no,
  'previous_version',saved.previous_version,'author_id',saved.author_id,'created_at',saved.created_at,
  'snapshot_digest',saved.snapshot_digest,'saved_source_digest',saved.source_digest,
  'source_current',saved.source_digest=context->>'source_digest',
  'snapshot',saved.payload,'state','draft','approval_authorized',false,'production_authorized',false);
END $fn$;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA market_draft_rc073 FROM PUBLIC;
-- Remaining before a runtime installation: strict server-side Snapshot validation
-- and RC07.3 recalculation, actor binding, narrowly granted functions/read policies,
-- recheck membership under lock, concurrency/backup/restore, migration and cutover.
-- Never treat p_source_digest as proof of authenticity or approved documents.
ROLLBACK;

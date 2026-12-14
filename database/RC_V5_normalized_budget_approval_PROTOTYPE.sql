-- Local disposable budget-unified recipe only. No Neon / production migration.
-- Requires RC_V5_normalized_budget_lock_PROTOTYPE.sql installed in this cluster.
-- The pilot register remains authoritative. No historic approvals are transferred.
DO $guard$ BEGIN
 IF current_database()<>'diavifin_test_rc301_budget_unified'
 OR current_user<>'diavifin_test'
 OR inet_server_addr() IS DISTINCT FROM '127.0.0.1'::inet
 OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regclass('pilot_bridge.projection_manifest') IS NULL
 OR NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='planning.budget_line'::regclass
               AND tgname='recipe_v5_lock_line' AND tgenabled='O')
 THEN RAISE EXCEPTION 'Dedicated local budget recipe required'; END IF;
END $guard$;

CREATE SCHEMA budget_v5_recipe;
REVOKE ALL ON SCHEMA budget_v5_recipe FROM PUBLIC;
CREATE ROLE diavifin_v5_budget_recipe_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA budget_v5_recipe TO diavifin_v5_budget_recipe_operator;

CREATE TABLE budget_v5_recipe.login_scope (
 login_name name PRIMARY KEY,
 user_id bigint NOT NULL UNIQUE REFERENCES core.app_user(id)
);
CREATE TABLE budget_v5_recipe.cycle (
 company_id bigint NOT NULL,
 scenario_id bigint NOT NULL,
 cycle_no integer NOT NULL CHECK(cycle_no>0),
 snapshot jsonb NOT NULL,
 fingerprint text NOT NULL CHECK(fingerprint ~ '^[0-9a-f]{64}$'),
 state text NOT NULL CHECK(state IN ('submitted','reviewed','approved','returned')),
 submitted_by bigint NOT NULL REFERENCES core.app_user(id),
 reviewed_by bigint REFERENCES core.app_user(id),
 approved_by bigint REFERENCES core.app_user(id),
 PRIMARY KEY(company_id,scenario_id,cycle_no),
 FOREIGN KEY(company_id,scenario_id) REFERENCES planning.scenario(company_id,id),
 CHECK(reviewed_by IS NULL OR reviewed_by<>submitted_by),
 CHECK(approved_by IS NULL OR (reviewed_by IS NOT NULL AND approved_by<>reviewed_by AND approved_by<>submitted_by)),
 CHECK((state='submitted' AND reviewed_by IS NULL AND approved_by IS NULL)
 OR (state='reviewed' AND reviewed_by IS NOT NULL AND approved_by IS NULL)
 OR (state='approved' AND reviewed_by IS NOT NULL AND approved_by IS NOT NULL)
 OR (state='returned' AND approved_by IS NULL))
);
CREATE TABLE budget_v5_recipe.event (
 company_id bigint NOT NULL,
 scenario_id bigint NOT NULL,
 cycle_no integer NOT NULL,
 action text NOT NULL CHECK(action IN ('submit','review','approve','return')),
 actor_id bigint NOT NULL REFERENCES core.app_user(id),
 event_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,scenario_id,cycle_no,action),
 FOREIGN KEY(company_id,scenario_id,cycle_no) REFERENCES budget_v5_recipe.cycle(company_id,scenario_id,cycle_no)
);

CREATE FUNCTION budget_v5_recipe.actor(p_company bigint,p_roles text[]) RETURNS bigint
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE who bigint;
BEGIN
 SELECT u.id INTO who FROM budget_v5_recipe.login_scope s
 JOIN core.app_user u ON u.id=s.user_id AND u.active
 JOIN core.company c ON c.id=p_company AND c.active AND c.currency_code='MAD' AND c.accounting_standard='CGNC'
 JOIN core.company_access a ON (a.organization_id,a.company_id,a.user_id)=(c.organization_id,c.id,u.id)
 JOIN core.organization_member m ON (m.organization_id,m.user_id,m.role_code)=(a.organization_id,a.user_id,a.role_code)
 WHERE s.login_name=session_user AND m.active AND a.role_code=ANY(p_roles)
 ORDER BY a.role_code LIMIT 1 FOR SHARE OF s,u,c,a,m;
 IF who IS NULL THEN RAISE EXCEPTION 'Budget scope denied' USING ERRCODE='42501'; END IF;
 RETURN who;
END $$;

-- Snapshot of a restricted monthly operating budget/forecast (MAD, CGNC,
-- accounts 6/7 on ten digits). Document-linked and mixed scenarios are blocked
-- rather than silently omitting evidence. No accounting-status changes here.
-- Shared calendar contract for empty drafts and material snapshots.
-- Caller holds the company guard; lock calendar references before use.
CREATE FUNCTION budget_v5_recipe.calendar_year(p_company bigint,p_start date,p_end date,p_base_period bigint) RETURNS bigint
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE fy bigint; n integer; months integer;
BEGIN
 IF p_start IS NULL OR p_end IS NULL OR NOT isfinite(p_start) OR NOT isfinite(p_end)
 OR p_start<DATE '0001-01-01' OR p_end>DATE '9999-12-31' OR p_end<p_start
 THEN RAISE EXCEPTION 'Invalid budget date range' USING ERRCODE='23514'; END IF;
 months:=(extract(year FROM p_end)::integer-extract(year FROM p_start)::integer)*12
        +extract(month FROM p_end)::integer-extract(month FROM p_start)::integer+1;
 IF months NOT BETWEEN 1 AND 12 OR p_start<>date_trunc('month',p_start)::date
 OR p_end<>(date_trunc('month',p_end)+interval '1 month - 1 day')::date
 THEN RAISE EXCEPTION 'Budget requires complete calendar months' USING ERRCODE='23514'; END IF;
 PERFORM 1 FROM core.fiscal_year y WHERE y.company_id=p_company
 AND y.start_date<=p_end AND y.end_date>=p_start ORDER BY y.id FOR SHARE;
 SELECT count(*),min(id) INTO n,fy FROM core.fiscal_year
 WHERE company_id=p_company AND NOT closed AND start_date<=p_start AND end_date>=p_end;
 IF n<>1 OR EXISTS(SELECT 1 FROM core.fiscal_year y WHERE y.company_id=p_company AND y.id<>fy
    AND y.start_date<=p_end AND y.end_date>=p_start)
 THEN RAISE EXCEPTION 'Budget fiscal scope invalid' USING ERRCODE='23514'; END IF;
 PERFORM 1 FROM core.period p WHERE p.company_id=p_company AND
 ((p.period_type='month' AND p.start_date<=p_end AND p.end_date>=p_start) OR p.id=p_base_period)
 ORDER BY p.id FOR SHARE;
 IF p_base_period IS NOT NULL AND NOT EXISTS(SELECT 1 FROM core.period p
 WHERE (p.company_id,p.id,p.fiscal_year_id)=(p_company,p_base_period,fy))
 THEN RAISE EXCEPTION 'Invalid base period' USING ERRCODE='23514'; END IF;
 IF (SELECT count(*) FROM core.period p WHERE p.company_id=p_company AND p.period_type='month'
    AND p.start_date<=p_end AND p.end_date>=p_start)<>months
 OR EXISTS(SELECT 1 FROM generate_series(p_start::timestamp,p_end::timestamp,interval '1 month') g(d)
 WHERE (SELECT count(*) FROM core.period p WHERE p.company_id=p_company AND p.fiscal_year_id=fy AND p.period_type='month'
 AND NOT p.closed AND p.start_date=g.d::date AND p.end_date=(g.d+interval '1 month - 1 day')::date)<>1)
 OR EXISTS(SELECT 1 FROM core.period p WHERE p.company_id=p_company AND p.closed
 AND p.start_date<=p_end AND p.end_date>=p_start)
 THEN RAISE EXCEPTION 'Budget monthly calendar invalid' USING ERRCODE='23514'; END IF;
 RETURN fy;
END $$;

CREATE FUNCTION budget_v5_recipe.material(p_company bigint,p_scenario bigint) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE s planning.scenario%ROWTYPE; fy bigint; n integer; out_json jsonb;
BEGIN
 SELECT * INTO STRICT s FROM planning.scenario WHERE (company_id,id)=(p_company,p_scenario) FOR UPDATE;
 IF s.deleted_at IS NOT NULL OR s.source_document_id IS NOT NULL
 OR s.validation_status NOT IN ('draft','submitted','validated')
 OR NOT isfinite(s.start_date) OR NOT isfinite(s.end_date)
 OR s.start_date<>date_trunc('month',s.start_date)::date
 OR s.end_date<>(date_trunc('month',s.end_date)+interval '1 month - 1 day')::date
 THEN RAISE EXCEPTION 'Unsupported budget scenario' USING ERRCODE='23514'; END IF;
 fy:=budget_v5_recipe.calendar_year(p_company,s.start_date,s.end_date,s.base_period_id);

 IF EXISTS(SELECT 1 FROM (
  SELECT scenario_id,company_id,deleted_at FROM planning.assumption
  UNION ALL SELECT scenario_id,company_id,deleted_at FROM planning.revenue_driver
  UNION ALL SELECT scenario_id,company_id,deleted_at FROM planning.cost_driver
  UNION ALL SELECT scenario_id,company_id,deleted_at FROM planning.working_capital_driver
  UNION ALL SELECT scenario_id,company_id,deleted_at FROM planning.capex_plan
  UNION ALL SELECT scenario_id,company_id,deleted_at FROM planning.financing_plan
  UNION ALL SELECT scenario_id,company_id,deleted_at FROM planning.cash_flow_plan
  UNION ALL SELECT scenario_id,company_id,deleted_at FROM planning.simulation_run
 ) x WHERE (x.company_id,x.scenario_id)=(p_company,p_scenario) AND x.deleted_at IS NULL)
 THEN RAISE EXCEPTION 'Mixed scenario not supported' USING ERRCODE='23514'; END IF;

 PERFORM 1 FROM planning.budget_line b WHERE (b.company_id,b.scenario_id)=(p_company,p_scenario) ORDER BY b.id FOR UPDATE;
 SELECT count(*) INTO n FROM planning.budget_line b WHERE (b.company_id,b.scenario_id)=(p_company,p_scenario) AND b.deleted_at IS NULL;
 IF n NOT BETWEEN 1 AND 2000 THEN RAISE EXCEPTION 'Budget line count invalid' USING ERRCODE='23514'; END IF;
 PERFORM 1 FROM accounting.account a WHERE a.company_id=p_company AND a.id IN
 (SELECT account_id FROM planning.budget_line WHERE (company_id,scenario_id)=(p_company,p_scenario) AND deleted_at IS NULL) ORDER BY a.id FOR SHARE;
 PERFORM 1 FROM core.project p WHERE p.company_id=p_company AND p.id IN
 (SELECT project_id FROM planning.budget_line WHERE (company_id,scenario_id)=(p_company,p_scenario) AND deleted_at IS NULL) ORDER BY p.id FOR SHARE;
 PERFORM 1 FROM core.cost_center c WHERE c.company_id=p_company AND c.id IN
 (SELECT cost_center_id FROM planning.budget_line WHERE (company_id,scenario_id)=(p_company,p_scenario) AND deleted_at IS NULL) ORDER BY c.id FOR SHARE;
 IF EXISTS(SELECT 1 FROM planning.budget_line b
 LEFT JOIN core.period p ON (p.company_id,p.id)=(b.company_id,b.period_id)
 LEFT JOIN accounting.account a ON (a.company_id,a.id)=(b.company_id,b.account_id)
 LEFT JOIN core.project j ON (j.company_id,j.id)=(b.company_id,b.project_id)
 LEFT JOIN core.cost_center c ON (c.company_id,c.id)=(b.company_id,b.cost_center_id)
 WHERE (b.company_id,b.scenario_id)=(p_company,p_scenario) AND b.deleted_at IS NULL AND
 (b.validation_status<>s.validation_status OR b.currency_code<>'MAD' OR b.fx_rate_to_base<>1 OR b.amount<>round(b.amount,2)
 OR b.source_document_id IS NOT NULL OR p.id IS NULL OR p.closed OR p.fiscal_year_id<>fy OR p.period_type<>'month'
 OR p.start_date<s.start_date OR p.end_date>s.end_date
 OR a.id IS NULL OR NOT a.active OR a.deleted_at IS NOT NULL OR a.code !~ '^[67][0-9]{9}$' OR a.account_class<>left(a.code,1)
 OR EXISTS(SELECT 1 FROM accounting.account child WHERE child.company_id=a.company_id AND child.parent_id=a.id AND child.deleted_at IS NULL)
 OR (b.project_id IS NOT NULL AND (j.id IS NULL OR j.deleted_at IS NOT NULL OR j.status IN ('closed','cancelled')))
 OR (b.cost_center_id IS NOT NULL AND (c.id IS NULL OR c.deleted_at IS NOT NULL OR NOT c.active))
 OR (j.cost_center_id IS NOT NULL AND b.cost_center_id IS DISTINCT FROM j.cost_center_id)))
 THEN RAISE EXCEPTION 'Budget line or reference invalid' USING ERRCODE='23514'; END IF;

 SELECT jsonb_build_object(
 'scenario',to_jsonb(s)-ARRAY['validation_status','row_version','updated_at','updated_by'],
 'company',(SELECT jsonb_build_object('id',id,'organization_id',organization_id,'currency_code',currency_code,'accounting_standard',accounting_standard,'active',active) FROM core.company WHERE id=p_company),
 'year',(SELECT to_jsonb(y) FROM core.fiscal_year y WHERE y.id=fy),
 'periods',(SELECT jsonb_agg(to_jsonb(p) ORDER BY p.id) FROM core.period p WHERE p.company_id=p_company
 AND ((p.period_type='month' AND p.start_date<=s.end_date AND p.end_date>=s.start_date) OR p.id=s.base_period_id)),
 'lines',(SELECT jsonb_agg(to_jsonb(b)-ARRAY['validation_status','row_version','updated_at','updated_by'] ORDER BY b.id)
 FROM planning.budget_line b WHERE (b.company_id,b.scenario_id)=(p_company,p_scenario) AND b.deleted_at IS NULL),
 'accounts',(SELECT jsonb_agg(to_jsonb(a) ORDER BY a.id) FROM accounting.account a WHERE a.company_id=p_company AND a.id IN
 (SELECT account_id FROM planning.budget_line WHERE (company_id,scenario_id)=(p_company,p_scenario) AND deleted_at IS NULL)),
 'projects',(SELECT coalesce(jsonb_agg(to_jsonb(p) ORDER BY p.id),'[]'::jsonb) FROM core.project p WHERE p.company_id=p_company AND p.id IN
 (SELECT project_id FROM planning.budget_line WHERE (company_id,scenario_id)=(p_company,p_scenario) AND deleted_at IS NULL)),
 'centers',(SELECT coalesce(jsonb_agg(to_jsonb(c) ORDER BY c.id),'[]'::jsonb) FROM core.cost_center c WHERE c.company_id=p_company AND c.id IN
 (SELECT cost_center_id FROM planning.budget_line WHERE (company_id,scenario_id)=(p_company,p_scenario) AND deleted_at IS NULL))
 ) INTO out_json;
 RETURN out_json;
END $$;

CREATE FUNCTION budget_v5_recipe.fingerprint(p_material jsonb) RETURNS text
LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $$
 SELECT encode(sha256(convert_to(p_material::text,'UTF8')),'hex')
$$;

-- Project the dossier from the exact fingerprinted material, not current
-- references after approval. Keep internal audit and identity fields private.
CREATE FUNCTION budget_v5_recipe.dossier(p_material jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object(
 'code',p_material->'scenario'->>'code', 'label',p_material->'scenario'->>'label',
 'revision',(p_material->'scenario'->>'revision')::integer,
 'start_date',p_material->'scenario'->>'start_date','end_date',p_material->'scenario'->>'end_date',
 'currency_code','MAD','coverage_certified',false,
 'lines',COALESCE((SELECT jsonb_agg(jsonb_build_object(
  'line_id',l->>'id','period',p->>'start_date',
  'account_code',a->>'code','account_name',a->>'name',
  'project_code',j->>'code','project_name',j->>'name',
  'cost_center_code',c->>'code','cost_center_name',c->>'name',
  'plan_type',l->>'plan_type','amount',round((l->>'amount')::numeric,2)::text,
  'justification',l->>'justification') ORDER BY (l->>'id')::bigint)
 FROM jsonb_array_elements(p_material->'lines') l
 JOIN jsonb_array_elements(p_material->'periods') p ON p->>'id'=l->>'period_id'
 JOIN jsonb_array_elements(p_material->'accounts') a ON a->>'id'=l->>'account_id'
 LEFT JOIN jsonb_array_elements(p_material->'projects') j ON j->>'id'=l->>'project_id'
 LEFT JOIN jsonb_array_elements(p_material->'centers') c ON c->>'id'=l->>'cost_center_id'), '[]'::jsonb))
$$;

-- Authorized financial detail, not private internal audit fields.
-- Read-only in business terms, uses locks for stable preview.
CREATE FUNCTION budget_v5_recipe.preview(p_company bigint,p_scenario bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC' AS $$
DECLARE s planning.scenario%ROWTYPE; c budget_v5_recipe.cycle%ROWTYPE; m jsonb;
BEGIN
 PERFORM budget_v5_recipe.actor(p_company,ARRAY['analyst','reviewer','director']);
 PERFORM core.rc261_lock(p_company);
 PERFORM budget_v5_recipe.actor(p_company,ARRAY['analyst','reviewer','director']);
 SELECT * INTO STRICT s FROM planning.scenario WHERE (company_id,id)=(p_company,p_scenario) FOR UPDATE;
 SELECT * INTO c FROM budget_v5_recipe.cycle WHERE (company_id,scenario_id)=(p_company,p_scenario) ORDER BY cycle_no DESC LIMIT 1;
 m:=budget_v5_recipe.material(p_company,p_scenario);
 RETURN jsonb_build_object('version',s.row_version,'status',s.validation_status,'line_count',jsonb_array_length(m->'lines'),
 'fingerprint',budget_v5_recipe.fingerprint(m),'cycle',c.cycle_no,'cycle_state',c.state,'submitted_fingerprint',c.fingerprint,'dossier',budget_v5_recipe.dossier(m),'production_authorized',false);
END $$;

CREATE FUNCTION budget_v5_recipe.transition(p_company bigint,p_scenario bigint,p_version integer,p_action text,p_fingerprint text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC' AS $$
DECLARE who bigint; roles text[]; s planning.scenario%ROWTYPE; c budget_v5_recipe.cycle%ROWTYPE; m jsonb; f text; next_status core.record_status;
BEGIN
 IF p_action IS NULL OR p_action NOT IN ('submit','review','approve','return') OR p_version IS NULL OR p_version<1
 OR p_fingerprint IS NULL OR p_fingerprint !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION 'Invalid transition request' USING ERRCODE='22023'; END IF;
 roles:=CASE p_action WHEN 'submit' THEN ARRAY['analyst'] WHEN 'review' THEN ARRAY['reviewer'] WHEN 'approve' THEN ARRAY['director'] ELSE ARRAY['reviewer','director'] END;
 who:=budget_v5_recipe.actor(p_company,roles);
 PERFORM core.rc261_lock(p_company);
 who:=budget_v5_recipe.actor(p_company,roles);
 SELECT * INTO STRICT s FROM planning.scenario WHERE (company_id,id)=(p_company,p_scenario) FOR UPDATE;
 IF s.row_version<>p_version OR s.deleted_at IS NOT NULL THEN RAISE EXCEPTION 'Budget version changed' USING ERRCODE='PBA01'; END IF;
 SELECT * INTO c FROM budget_v5_recipe.cycle WHERE (company_id,scenario_id)=(p_company,p_scenario) ORDER BY cycle_no DESC LIMIT 1 FOR UPDATE;
 IF p_action='submit' THEN
  IF s.validation_status<>'draft' OR (c.cycle_no IS NOT NULL AND c.state<>'returned') THEN RAISE EXCEPTION 'Invalid submission state' USING ERRCODE='PBA01'; END IF;
  m:=budget_v5_recipe.material(p_company,p_scenario); f:=budget_v5_recipe.fingerprint(m);
  IF f<>p_fingerprint THEN RAISE EXCEPTION 'Budget preview changed' USING ERRCODE='PBA01'; END IF;
  INSERT INTO budget_v5_recipe.cycle(company_id,scenario_id,cycle_no,snapshot,fingerprint,state,submitted_by)
  VALUES(p_company,p_scenario,coalesce(c.cycle_no,0)+1,m,f,'submitted',who) RETURNING * INTO c;
  next_status:='submitted';
 ELSE
  IF s.validation_status<>'submitted' OR c.cycle_no IS NULL OR c.fingerprint<>p_fingerprint OR c.state NOT IN ('submitted','reviewed')
  THEN RAISE EXCEPTION 'Invalid decision state or fingerprint' USING ERRCODE='PBA01'; END IF;
  IF who=c.submitted_by OR (p_action='approve' AND who=c.reviewed_by) THEN RAISE EXCEPTION 'Independent budget actor required' USING ERRCODE='42501'; END IF;
  IF p_action='return' THEN
   IF NOT EXISTS(SELECT 1 FROM planning.budget_line b WHERE (b.company_id,b.scenario_id)=(p_company,p_scenario) AND b.deleted_at IS NULL)
   OR EXISTS(SELECT 1 FROM planning.budget_line b WHERE (b.company_id,b.scenario_id)=(p_company,p_scenario) AND b.deleted_at IS NULL AND b.validation_status<>'submitted')
   THEN RAISE EXCEPTION 'Inconsistent returned lines' USING ERRCODE='PBA01'; END IF;
   UPDATE budget_v5_recipe.cycle SET state='returned' WHERE (company_id,scenario_id,cycle_no)=(p_company,p_scenario,c.cycle_no) RETURNING * INTO c;
   next_status:='draft';
  ELSE
   m:=budget_v5_recipe.material(p_company,p_scenario);
   IF m IS DISTINCT FROM c.snapshot OR budget_v5_recipe.fingerprint(m)<>c.fingerprint THEN RAISE EXCEPTION 'Submitted material changed; return required' USING ERRCODE='PBA01'; END IF;
   IF p_action='review' AND c.state='submitted' THEN
    UPDATE budget_v5_recipe.cycle SET state='reviewed',reviewed_by=who WHERE (company_id,scenario_id,cycle_no)=(p_company,p_scenario,c.cycle_no) RETURNING * INTO c;
   ELSIF p_action='approve' AND c.state='reviewed' THEN
    UPDATE budget_v5_recipe.cycle SET state='approved',approved_by=who WHERE (company_id,scenario_id,cycle_no)=(p_company,p_scenario,c.cycle_no) RETURNING * INTO c;
    next_status:='validated';
   ELSE RAISE EXCEPTION 'Independent review required' USING ERRCODE='PBA01'; END IF;
  END IF;
 END IF;
 -- Audit attribution derived from the authenticated login, not a supplied ID.
 IF next_status IS NOT NULL THEN
  PERFORM set_config('app.user_id',who::text,true);
  UPDATE planning.budget_line SET validation_status=next_status WHERE (company_id,scenario_id)=(p_company,p_scenario) AND deleted_at IS NULL;
  UPDATE planning.scenario SET validation_status=next_status WHERE (company_id,id)=(p_company,p_scenario) RETURNING * INTO s;
 END IF;
 INSERT INTO budget_v5_recipe.event(company_id,scenario_id,cycle_no,action,actor_id)
 VALUES(p_company,p_scenario,c.cycle_no,p_action,who);
 RETURN jsonb_build_object('version',s.row_version,'status',s.validation_status,'cycle',c.cycle_no,'cycle_state',c.state,'submitted_fingerprint',c.fingerprint,'production_authorized',false);
END $$;

-- Return only a recorded cycle and its decisions, not a recalculation.
CREATE FUNCTION budget_v5_recipe.receipt(p_company bigint,p_scenario bigint,p_cycle integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC' AS $$
DECLARE c budget_v5_recipe.cycle%ROWTYPE; evidence jsonb; expected_actions text[];
BEGIN
 PERFORM budget_v5_recipe.actor(p_company,ARRAY['analyst','reviewer','director']);
 SELECT * INTO STRICT c FROM budget_v5_recipe.cycle
 WHERE (company_id,scenario_id,cycle_no)=(p_company,p_scenario,p_cycle) FOR SHARE;
 IF budget_v5_recipe.fingerprint(c.snapshot)<>c.fingerprint THEN
  RAISE EXCEPTION 'Historical snapshot integrity failure' USING ERRCODE='PBA01';
 END IF;
 expected_actions:=CASE c.state WHEN 'submitted' THEN ARRAY['submit']
 WHEN 'reviewed' THEN ARRAY['review','submit']
 WHEN 'approved' THEN ARRAY['approve','review','submit']
 ELSE CASE WHEN c.reviewed_by IS NULL THEN ARRAY['return','submit'] ELSE ARRAY['return','review','submit'] END END;
 IF (SELECT array_agg(e.action ORDER BY e.action COLLATE "C") FROM budget_v5_recipe.event e
 WHERE (e.company_id,e.scenario_id,e.cycle_no)=(p_company,p_scenario,p_cycle))
 IS DISTINCT FROM expected_actions THEN RAISE EXCEPTION 'Historical action coverage failure' USING ERRCODE='PBA01'; END IF;
 IF EXISTS(SELECT 1 FROM budget_v5_recipe.event e WHERE (e.company_id,e.scenario_id,e.cycle_no)=(p_company,p_scenario,p_cycle)
 AND ((e.action='submit' AND e.actor_id IS DISTINCT FROM c.submitted_by)
 OR (e.action='review' AND e.actor_id IS DISTINCT FROM c.reviewed_by)
 OR (e.action='approve' AND e.actor_id IS DISTINCT FROM c.approved_by)
 OR (e.action='return' AND e.actor_id=c.submitted_by)))
 THEN RAISE EXCEPTION 'Historical actor integrity failure' USING ERRCODE='PBA01'; END IF;
 SELECT jsonb_agg(jsonb_build_object('action',e.action,'actor_id',e.actor_id::text,'event_at',e.event_at)
 ORDER BY CASE e.action WHEN 'submit' THEN 1 WHEN 'review' THEN 2 ELSE 3 END)
 INTO evidence FROM budget_v5_recipe.event e WHERE (e.company_id,e.scenario_id,e.cycle_no)=(p_company,p_scenario,p_cycle);
 RETURN jsonb_build_object('cycle',c.cycle_no,'state',c.state,'fingerprint',c.fingerprint,
 'line_count',jsonb_array_length(c.snapshot->'lines'),'events',evidence,'dossier',budget_v5_recipe.dossier(c.snapshot),'production_authorized',false);
END $$;

-- Append-only draft import. Codes are resolved within the authorized company.
-- Never use for an approved budget or replace rows from a previous import.
-- Caller supplies complete explicit amounts in MAD; no implicit zero or FX.
CREATE FUNCTION budget_v5_recipe.append_draft(p_company bigint,p_scenario bigint,p_version integer,p_rows jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $$
DECLARE who bigint; s planning.scenario%ROWTYPE; latest text; v jsonb; m jsonb;
 per bigint; ac bigint; pr bigint; cc bigint; n integer; old_count integer; amount_value numeric; inserted_amount numeric;
BEGIN
 IF p_version IS NULL OR p_version<1 OR jsonb_typeof(p_rows) IS DISTINCT FROM 'array'
 THEN RAISE EXCEPTION 'Invalid draft import' USING ERRCODE='22023'; END IF;
 n:=jsonb_array_length(p_rows);
 IF n NOT BETWEEN 1 AND 1200 THEN RAISE EXCEPTION 'Invalid batch size' USING ERRCODE='22023'; END IF;
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM core.rc261_lock(p_company);
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 SELECT * INTO STRICT s FROM planning.scenario WHERE (company_id,id)=(p_company,p_scenario) FOR UPDATE;
 SELECT state INTO latest FROM budget_v5_recipe.cycle
 WHERE (company_id,scenario_id)=(p_company,p_scenario) ORDER BY cycle_no DESC LIMIT 1 FOR SHARE;
 IF s.validation_status<>'draft' OR s.deleted_at IS NOT NULL OR s.row_version<>p_version
 OR (latest IS NOT NULL AND latest<>'returned')
 THEN RAISE EXCEPTION 'Draft locked or stale' USING ERRCODE='PBA01'; END IF;
 SELECT count(*) INTO old_count FROM planning.budget_line WHERE (company_id,scenario_id)=(p_company,p_scenario) AND deleted_at IS NULL;
 IF old_count+n>2000 THEN RAISE EXCEPTION 'Scenario line limit exceeded' USING ERRCODE='23514'; END IF;
 IF old_count>0 THEN PERFORM budget_v5_recipe.material(p_company,p_scenario); END IF;
 PERFORM set_config('app.user_id',who::text,true);
 FOR v IN SELECT value FROM jsonb_array_elements(p_rows) LOOP
  IF jsonb_typeof(v) IS DISTINCT FROM 'object'
  THEN RAISE EXCEPTION 'Invalid import row' USING ERRCODE='22023'; END IF;
  IF NOT (v ?& ARRAY['period','account_code','project_code','cost_center_code','plan_type','amount','justification'])
   OR (v-ARRAY['period','account_code','project_code','cost_center_code','plan_type','amount','justification'])<>'{}'::jsonb
   OR jsonb_typeof(v->'period') IS DISTINCT FROM 'string' OR (v->>'period') !~ '^[0-9]{4}-[0-9]{2}-01$'
   OR jsonb_typeof(v->'account_code') IS DISTINCT FROM 'string' OR (v->>'account_code') !~ '^[67][0-9]{9}$'
   OR jsonb_typeof(v->'plan_type') IS DISTINCT FROM 'string' OR v->>'plan_type' NOT IN ('budget','forecast')
   OR jsonb_typeof(v->'amount') IS DISTINCT FROM 'string' OR (v->>'amount') !~ '^-?(0|[1-9][0-9]{0,15})[.][0-9]{2}$' OR v->>'amount'='-0.00'
   OR jsonb_typeof(v->'project_code') NOT IN ('null','string')
   OR jsonb_typeof(v->'cost_center_code') NOT IN ('null','string')
   OR jsonb_typeof(v->'justification') NOT IN ('null','string')
   OR (v->>'project_code' IS NOT NULL AND (length(btrim(v->>'project_code'))=0 OR length(v->>'project_code')>512))
   OR (v->>'cost_center_code' IS NOT NULL AND (length(btrim(v->>'cost_center_code'))=0 OR length(v->>'cost_center_code')>512))
   OR length(v->>'justification')>8000
  THEN RAISE EXCEPTION 'Invalid draft row format' USING ERRCODE='22023'; END IF;
  pr:=NULL; cc:=NULL;
  BEGIN
   SELECT p.id INTO STRICT per FROM core.period p JOIN core.fiscal_year y ON (p.company_id,p.fiscal_year_id)=(y.company_id,y.id)
   WHERE p.company_id=p_company AND p.period_type='month' AND NOT p.closed AND NOT y.closed
   AND to_char(p.start_date,'YYYY-MM-DD')=v->>'period' AND p.start_date>=s.start_date AND p.end_date<=s.end_date
   FOR SHARE OF p,y;
   SELECT a.id INTO STRICT ac FROM accounting.account a WHERE a.company_id=p_company AND a.code=v->>'account_code'
   AND a.active AND a.deleted_at IS NULL AND a.account_class=left(a.code,1)
   AND NOT EXISTS(SELECT 1 FROM accounting.account ch WHERE ch.company_id=a.company_id AND ch.parent_id=a.id AND ch.deleted_at IS NULL)
   FOR SHARE;
   IF v->>'project_code' IS NOT NULL THEN
    SELECT j.id INTO STRICT pr FROM core.project j WHERE j.company_id=p_company AND j.code=v->>'project_code'
    AND j.deleted_at IS NULL AND j.status NOT IN ('closed','cancelled') FOR SHARE;
   END IF;
   IF v->>'cost_center_code' IS NOT NULL THEN
    SELECT c.id INTO STRICT cc FROM core.cost_center c WHERE c.company_id=p_company AND c.code=v->>'cost_center_code'
    AND c.active AND c.deleted_at IS NULL FOR SHARE;
   END IF;
  EXCEPTION WHEN no_data_found OR too_many_rows THEN
   RAISE EXCEPTION 'Missing or ambiguous scoped budget reference' USING ERRCODE='23514';
  END;
  amount_value:=(v->>'amount')::numeric;
  BEGIN
   INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,
   plan_type,amount,currency_code,fx_rate_to_base,justification,source_type,validation_status,created_by,updated_by)
   VALUES(p_company,p_scenario,per,ac,pr,cc,v->>'plan_type',amount_value,'MAD',1,v->>'justification','import','draft',who,who)
   RETURNING amount INTO inserted_amount;
  EXCEPTION WHEN unique_violation THEN
   RAISE EXCEPTION 'Duplicate budget grain; no row replaced' USING ERRCODE='PBA01';
  END;
  IF inserted_amount IS DISTINCT FROM amount_value THEN
   RAISE EXCEPTION 'Budget amount changed during insert' USING ERRCODE='23514'; END IF;
 END LOOP;
 -- Validate the ENTIRE resulting draft (calendar, references, dimensions, mixed
 -- scenario restrictions, amounts and state). Any failure rolls back the lot.
 m:=budget_v5_recipe.material(p_company,p_scenario);
 IF jsonb_array_length(m->'lines')<>old_count+n THEN
  RAISE EXCEPTION 'Budget readback coverage failure' USING ERRCODE='23514'; END IF;
 SELECT * INTO STRICT s FROM planning.scenario WHERE (company_id,id)=(p_company,p_scenario);
 RETURN jsonb_build_object('inserted_count',n,'line_count',old_count+n,'version',s.row_version,
 'fingerprint',budget_v5_recipe.fingerprint(m),'status','draft','production_authorized',false);
END $$;

REVOKE ALL ON ALL TABLES IN SCHEMA budget_v5_recipe FROM PUBLIC,diavifin_v5_budget_recipe_operator;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA budget_v5_recipe FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.preview(bigint,bigint),budget_v5_recipe.transition(bigint,bigint,integer,text,text),budget_v5_recipe.receipt(bigint,bigint,integer),budget_v5_recipe.append_draft(bigint,bigint,integer,jsonb) TO diavifin_v5_budget_recipe_operator;

-- Idempotent import: only in the same disposable local recipe.
CREATE TABLE budget_v5_recipe.import_receipt (
 company_id bigint NOT NULL, scenario_id bigint NOT NULL,
 request_key text NOT NULL CHECK(request_key ~ '^[0-9a-f]{32}$'),
 actor_id bigint NOT NULL REFERENCES core.app_user(id),
 request_fingerprint text NOT NULL CHECK(request_fingerprint ~ '^[0-9a-f]{64}$'),
 result jsonb NOT NULL CHECK(jsonb_typeof(result)='object'),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,scenario_id,request_key),
 FOREIGN KEY(company_id,scenario_id) REFERENCES planning.scenario(company_id,id)
);
REVOKE ALL ON budget_v5_recipe.import_receipt FROM PUBLIC,diavifin_v5_budget_recipe_operator;

CREATE FUNCTION budget_v5_recipe.append_idempotent(p_company bigint,p_scenario bigint,p_version integer,p_rows jsonb,p_key text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $$
DECLARE who bigint; fp text; previous budget_v5_recipe.import_receipt%ROWTYPE; out_json jsonb;
BEGIN
 IF p_key IS NULL OR length(p_key)<>32 OR p_key !~ '^[0-9a-f]{32}$'
 OR p_version IS NULL OR p_version<1 OR jsonb_typeof(p_rows) IS DISTINCT FROM 'array'
 THEN RAISE EXCEPTION 'Invalid import request' USING ERRCODE='22023'; END IF;
 IF jsonb_array_length(p_rows) NOT BETWEEN 1 AND 1200
 THEN RAISE EXCEPTION 'Invalid batch size' USING ERRCODE='22023'; END IF;
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM core.rc261_lock(p_company);
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM 1 FROM planning.scenario
 WHERE (company_id,id)=(p_company,p_scenario) AND deleted_at IS NULL FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Scenario unavailable' USING ERRCODE='P0002'; END IF;
 fp:=budget_v5_recipe.fingerprint(jsonb_build_object('version',p_version,'rows',p_rows));
 SELECT * INTO previous FROM budget_v5_recipe.import_receipt
 WHERE (company_id,scenario_id,request_key)=(p_company,p_scenario,p_key);
 IF FOUND THEN
  IF previous.actor_id<>who THEN RAISE EXCEPTION 'Import receipt scope denied' USING ERRCODE='42501'; END IF;
  IF previous.request_fingerprint<>fp THEN RAISE EXCEPTION 'Import key already used' USING ERRCODE='PBA01'; END IF;
  RETURN previous.result || jsonb_build_object('replayed',true);
 END IF;
 out_json:=budget_v5_recipe.append_draft(p_company,p_scenario,p_version,p_rows);
 INSERT INTO budget_v5_recipe.import_receipt(company_id,scenario_id,request_key,actor_id,request_fingerprint,result)
 VALUES(p_company,p_scenario,p_key,who,fp,out_json);
 RETURN out_json || jsonb_build_object('replayed',false);
END $$;
REVOKE ALL ON FUNCTION budget_v5_recipe.append_idempotent(bigint,bigint,integer,jsonb,text) FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.append_idempotent(bigint,bigint,integer,jsonb,text) TO diavifin_v5_budget_recipe_operator;

-- Initial scenario only: no copy, auto-revision, approval or budget lines.
CREATE FUNCTION budget_v5_recipe.create_scenario(p_company bigint,p_code text,p_label text,p_type text,p_start date,p_end date) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $$
DECLARE who bigint; created planning.scenario%ROWTYPE;
BEGIN
 IF p_code IS NULL OR length(p_code)>128 OR p_code !~ '^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$'
 OR p_label IS NULL OR length(p_label) NOT BETWEEN 1 AND 2000 OR p_label ~ '^[[:space:]]|[[:space:]]$'
 OR p_type IS NULL OR p_type NOT IN ('base','optimistic','pessimistic','stress','custom')
 THEN RAISE EXCEPTION 'Invalid scenario definition' USING ERRCODE='22023'; END IF;
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM core.rc261_lock(p_company);
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM budget_v5_recipe.calendar_year(p_company,p_start,p_end,NULL);
 -- Do not silently reuse a code or allocate a new revision.
 IF EXISTS(SELECT 1 FROM planning.scenario WHERE company_id=p_company AND code=p_code)
 THEN RAISE EXCEPTION 'Scenario code already exists' USING ERRCODE='PBA01'; END IF;
 PERFORM set_config('app.user_id',who::text,true);
 BEGIN
  INSERT INTO planning.scenario(company_id,code,label,scenario_type,revision,start_date,end_date,
   source_type,validation_status,created_by,updated_by)
  VALUES(p_company,p_code,p_label,p_type,1,p_start,p_end,'manual','draft',who,who)
  RETURNING * INTO created;
 EXCEPTION WHEN unique_violation THEN
  RAISE EXCEPTION 'Scenario code already exists' USING ERRCODE='PBA01';
 END;
 IF created.validation_status<>'draft' OR created.revision<>1 OR created.created_by IS DISTINCT FROM who
 THEN RAISE EXCEPTION 'Scenario readback invalid' USING ERRCODE='23514'; END IF;
 RETURN jsonb_build_object('company_id',created.company_id::text,'scenario_id',created.id::text,
 'code',created.code,'label',created.label,'scenario_type',created.scenario_type,
 'start_date',created.start_date,'end_date',created.end_date,'version',created.row_version,
 'revision',created.revision,'status','draft','line_count',0,'production_authorized',false);
END $$;
REVOKE ALL ON FUNCTION budget_v5_recipe.create_scenario(bigint,text,text,text,date,date) FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.create_scenario(bigint,text,text,text,date,date) TO diavifin_v5_budget_recipe_operator;

-- Local disposable recipe: atomic creation and historical request receipt.
-- A scenario ID is not yet available when the request key is allocated.
CREATE TABLE budget_v5_recipe.creation_receipt (
 company_id bigint NOT NULL, scenario_id bigint NOT NULL,
 request_key text NOT NULL CHECK(request_key ~ '^[0-9a-f]{32}$'),
 actor_id bigint NOT NULL REFERENCES core.app_user(id),
 request_fingerprint text NOT NULL CHECK(request_fingerprint ~ '^[0-9a-f]{64}$'),
 result jsonb NOT NULL CHECK(jsonb_typeof(result)='object'),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,request_key),
 UNIQUE(company_id,scenario_id),
 FOREIGN KEY(company_id,scenario_id) REFERENCES planning.scenario(company_id,id)
);
REVOKE ALL ON budget_v5_recipe.creation_receipt FROM PUBLIC,diavifin_v5_budget_recipe_operator;

CREATE FUNCTION budget_v5_recipe.create_idempotent(p_company bigint,p_code text,p_label text,p_type text,
 p_start date,p_end date,p_key text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $$
DECLARE who bigint; fp text; previous budget_v5_recipe.creation_receipt%ROWTYPE; out_json jsonb;
BEGIN
 IF p_key IS NULL OR length(p_key)<>32 OR p_key !~ '^[0-9a-f]{32}$'
 OR p_code IS NULL OR length(p_code)>128 OR p_code !~ '^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$'
 OR p_label IS NULL OR length(p_label) NOT BETWEEN 1 AND 2000 OR p_label ~ '^[[:space:]]|[[:space:]]$'
 OR p_type IS NULL OR p_type NOT IN ('base','optimistic','pessimistic','stress','custom')
 OR p_start IS NULL OR p_end IS NULL OR NOT isfinite(p_start) OR NOT isfinite(p_end)
 THEN RAISE EXCEPTION 'Invalid creation request' USING ERRCODE='22023'; END IF;
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM core.rc261_lock(p_company);
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 fp:=budget_v5_recipe.fingerprint(jsonb_build_object('code',p_code,'label',p_label,'scenario_type',p_type,
                                                   'start_date',p_start,'end_date',p_end));
 SELECT * INTO previous FROM budget_v5_recipe.creation_receipt
 WHERE (company_id,request_key)=(p_company,p_key);
 IF FOUND THEN
  IF previous.actor_id<>who THEN RAISE EXCEPTION 'Creation receipt scope denied' USING ERRCODE='42501'; END IF;
  IF previous.request_fingerprint<>fp THEN RAISE EXCEPTION 'Creation key already used' USING ERRCODE='PBA01'; END IF;
  PERFORM 1 FROM planning.scenario
   WHERE (company_id,id)=(p_company,previous.scenario_id) AND deleted_at IS NULL FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Scenario unavailable' USING ERRCODE='P0002'; END IF;
  RETURN previous.result || jsonb_build_object('replayed',true);
 END IF;
 out_json:=budget_v5_recipe.create_scenario(p_company,p_code,p_label,p_type,p_start,p_end);
 INSERT INTO budget_v5_recipe.creation_receipt(company_id,scenario_id,request_key,actor_id,request_fingerprint,result)
 VALUES(p_company,(out_json->>'scenario_id')::bigint,p_key,who,fp,out_json);
 RETURN out_json || jsonb_build_object('replayed',false);
END $$;
REVOKE ALL ON FUNCTION budget_v5_recipe.create_idempotent(bigint,text,text,text,date,date,text) FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.create_idempotent(bigint,text,text,text,date,date,text) TO diavifin_v5_budget_recipe_operator;

-- One independent successor of the latest approved scenario. The receipt
-- records lineage to the immutable approval, never a change to that approval.
CREATE TABLE budget_v5_recipe.revision_receipt (
 company_id bigint NOT NULL, source_scenario_id bigint NOT NULL, source_cycle integer NOT NULL,
 scenario_id bigint NOT NULL,
 request_key text NOT NULL CHECK(request_key ~ '^[0-9a-f]{32}$'),
 actor_id bigint NOT NULL REFERENCES core.app_user(id),
 request_fingerprint text NOT NULL CHECK(request_fingerprint ~ '^[0-9a-f]{64}$'),
 result jsonb NOT NULL CHECK(jsonb_typeof(result)='object'),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,request_key),
 UNIQUE(company_id,source_scenario_id),
 UNIQUE(company_id,scenario_id),
 FOREIGN KEY(company_id,source_scenario_id,source_cycle) REFERENCES budget_v5_recipe.cycle(company_id,scenario_id,cycle_no),
 FOREIGN KEY(company_id,scenario_id) REFERENCES planning.scenario(company_id,id),
 CHECK(source_scenario_id<>scenario_id)
);
REVOKE ALL ON budget_v5_recipe.revision_receipt FROM PUBLIC,diavifin_v5_budget_recipe_operator;

CREATE FUNCTION budget_v5_recipe.revise(p_company bigint,p_source bigint,p_version integer,p_cycle integer,
 p_fingerprint text,p_label text,p_key text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $$
DECLARE who bigint; req text; previous budget_v5_recipe.revision_receipt%ROWTYPE;
 source planning.scenario%ROWTYPE; target planning.scenario%ROWTYPE;
 approved budget_v5_recipe.cycle%ROWTYPE; m jsonb; new_material jsonb; proof jsonb; n integer; out_json jsonb;
BEGIN
 IF p_version IS NULL OR p_version<1 OR p_cycle IS NULL OR p_cycle<1
 OR p_fingerprint IS NULL OR length(p_fingerprint)<>64 OR p_fingerprint !~ '^[0-9a-f]{64}$'
 OR p_key IS NULL OR length(p_key)<>32 OR p_key !~ '^[0-9a-f]{32}$'
 OR p_label IS NULL OR length(p_label) NOT BETWEEN 1 AND 2000 OR p_label ~ '^[[:space:]]|[[:space:]]$'
 THEN RAISE EXCEPTION 'Invalid revision request' USING ERRCODE='22023'; END IF;
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM core.rc261_lock(p_company);
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 req:=budget_v5_recipe.fingerprint(jsonb_build_object('source',p_source,'version',p_version,'cycle',p_cycle,
                                                   'fingerprint',p_fingerprint,'label',p_label));
 SELECT * INTO previous FROM budget_v5_recipe.revision_receipt
 WHERE (company_id,request_key)=(p_company,p_key);
 IF FOUND THEN
  IF previous.actor_id<>who THEN RAISE EXCEPTION 'Revision receipt scope denied' USING ERRCODE='42501'; END IF;
  IF previous.request_fingerprint<>req THEN RAISE EXCEPTION 'Revision key already used' USING ERRCODE='PBA01'; END IF;
  PERFORM 1 FROM planning.scenario WHERE (company_id,id)=(p_company,previous.scenario_id)
   AND deleted_at IS NULL FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Revision unavailable' USING ERRCODE='P0002'; END IF;
  RETURN previous.result || jsonb_build_object('replayed',true);
 END IF;

 SELECT * INTO STRICT source FROM planning.scenario
 WHERE (company_id,id)=(p_company,p_source) FOR UPDATE;
 IF source.deleted_at IS NOT NULL OR source.validation_status<>'validated' OR source.row_version<>p_version
 OR source.revision>=2147483647
 THEN RAISE EXCEPTION 'Approved source version required' USING ERRCODE='PBA01'; END IF;
 -- Include deleted revisions: never resurrect a revision number or branch the lineage.
 IF EXISTS(SELECT 1 FROM planning.scenario s WHERE s.company_id=p_company AND s.code=source.code
           AND s.revision>source.revision)
 OR EXISTS(SELECT 1 FROM budget_v5_recipe.revision_receipt r WHERE (r.company_id,r.source_scenario_id)=(p_company,p_source))
 THEN RAISE EXCEPTION 'Source is not the latest revision' USING ERRCODE='PBA01'; END IF;
 SELECT * INTO approved FROM budget_v5_recipe.cycle
 WHERE (company_id,scenario_id)=(p_company,p_source) ORDER BY cycle_no DESC LIMIT 1 FOR SHARE;
 IF NOT FOUND OR approved.state<>'approved' OR approved.cycle_no<>p_cycle OR approved.fingerprint<>p_fingerprint
 THEN RAISE EXCEPTION 'Recorded approval required' USING ERRCODE='PBA01'; END IF;
 proof:=budget_v5_recipe.receipt(p_company,p_source,p_cycle);
 m:=budget_v5_recipe.material(p_company,p_source);
 IF m IS DISTINCT FROM approved.snapshot OR budget_v5_recipe.fingerprint(m)<>p_fingerprint
 OR proof->>'state'<>'approved'
 THEN RAISE EXCEPTION 'Approved source or references changed' USING ERRCODE='PBA01'; END IF;

 PERFORM set_config('app.user_id',who::text,true);
 BEGIN
  INSERT INTO planning.scenario(company_id,code,label,scenario_type,revision,start_date,end_date,
   base_period_id,notes,source_type,validation_status,created_by,updated_by)
  VALUES(p_company,source.code,p_label,source.scenario_type,source.revision+1,source.start_date,source.end_date,
   source.base_period_id,source.notes,'manual','draft',who,who)
  RETURNING * INTO target;
 EXCEPTION WHEN unique_violation THEN
  RAISE EXCEPTION 'Revision already exists' USING ERRCODE='PBA01';
 END;
 -- Copy the active financial grain and amounts exactly. New IDs and audit
 -- actors; no inherited approval, receipt, document link or old timestamps.
 INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,
   plan_type,amount,currency_code,fx_rate_to_base,justification,source_type,validation_status,created_by,updated_by)
 SELECT p_company,target.id,b.period_id,b.account_id,b.project_id,b.cost_center_id,
   b.plan_type,b.amount,b.currency_code,b.fx_rate_to_base,b.justification,'manual','draft',who,who
 FROM planning.budget_line b WHERE (b.company_id,b.scenario_id)=(p_company,p_source) AND b.deleted_at IS NULL ORDER BY b.id;
 GET DIAGNOSTICS n=ROW_COUNT;
 new_material:=budget_v5_recipe.material(p_company,target.id);
 SELECT * INTO STRICT target FROM planning.scenario WHERE (company_id,id)=(p_company,target.id);
 IF n<>jsonb_array_length(m->'lines') OR n<>jsonb_array_length(new_material->'lines')
 OR target.validation_status<>'draft' OR target.revision<>source.revision+1
 OR target.created_by IS DISTINCT FROM who
 OR EXISTS(
   (SELECT period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code,fx_rate_to_base,justification
    FROM planning.budget_line WHERE (company_id,scenario_id)=(p_company,p_source) AND deleted_at IS NULL)
   EXCEPT ALL
   (SELECT period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code,fx_rate_to_base,justification
    FROM planning.budget_line WHERE (company_id,scenario_id)=(p_company,target.id) AND deleted_at IS NULL))
 THEN RAISE EXCEPTION 'Revision copy mismatch' USING ERRCODE='23514'; END IF;
 out_json:=jsonb_build_object('company_id',p_company::text,'source_scenario_id',p_source::text,
 'scenario_id',target.id::text,'source_revision',source.revision,'revision',target.revision,
 'source_cycle',p_cycle,'source_fingerprint',p_fingerprint,'label',target.label,'version',target.row_version,
 'line_count',n,'fingerprint',budget_v5_recipe.fingerprint(new_material),'status','draft','production_authorized',false);
 INSERT INTO budget_v5_recipe.revision_receipt(company_id,source_scenario_id,source_cycle,scenario_id,
  request_key,actor_id,request_fingerprint,result)
 VALUES(p_company,p_source,p_cycle,target.id,p_key,who,req,out_json);
 RETURN out_json || jsonb_build_object('replayed',false);
END $$;
REVOKE ALL ON FUNCTION budget_v5_recipe.revise(bigint,bigint,integer,integer,text,text,text) FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.revise(bigint,bigint,integer,integer,text,text,text) TO diavifin_v5_budget_recipe_operator;

-- Disposable recipe: update existing draft amounts only, atomically.
CREATE TABLE budget_v5_recipe.adjustment_receipt (
 company_id bigint NOT NULL, scenario_id bigint NOT NULL,
 request_key text NOT NULL CHECK(request_key ~ '^[0-9a-f]{32}$'),
 actor_id bigint NOT NULL REFERENCES core.app_user(id),
 request_fingerprint text NOT NULL CHECK(request_fingerprint ~ '^[0-9a-f]{64}$'),
 changes jsonb NOT NULL CHECK(jsonb_typeof(changes)='array'),
 result jsonb NOT NULL CHECK(jsonb_typeof(result)='object'),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,scenario_id,request_key),
 FOREIGN KEY(company_id,scenario_id) REFERENCES planning.scenario(company_id,id)
);
REVOKE ALL ON budget_v5_recipe.adjustment_receipt FROM PUBLIC,diavifin_v5_budget_recipe_operator;

CREATE FUNCTION budget_v5_recipe.adjust_draft(p_company bigint,p_scenario bigint,p_version integer,
 p_fingerprint text,p_rows jsonb,p_key text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC' SET DateStyle='ISO, YMD' AS $$
DECLARE who bigint; req text; s planning.scenario%ROWTYPE; latest text;
 previous budget_v5_recipe.adjustment_receipt%ROWTYPE; before_material jsonb; after_material jsonb;
 v jsonb; rid bigint; seen bigint[]:=ARRAY[]::bigint[]; b planning.budget_line%ROWTYPE;
 after_row planning.budget_line%ROWTYPE; new_amount numeric; n integer;
 evidence jsonb:='[]'::jsonb; out_json jsonb;
BEGIN
 IF p_version IS NULL OR p_version<1
 OR p_fingerprint IS NULL OR length(p_fingerprint)<>64 OR p_fingerprint !~ '^[0-9a-f]{64}$'
 OR p_key IS NULL OR length(p_key)<>32 OR p_key !~ '^[0-9a-f]{32}$'
 OR jsonb_typeof(p_rows) IS DISTINCT FROM 'array'
 THEN RAISE EXCEPTION 'Invalid adjustment request' USING ERRCODE='22023'; END IF;
 n:=jsonb_array_length(p_rows);
 IF n NOT BETWEEN 1 AND 1200 THEN RAISE EXCEPTION 'Invalid adjustment size' USING ERRCODE='22023'; END IF;
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM core.rc261_lock(p_company);
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 SELECT * INTO s FROM planning.scenario WHERE (company_id,id)=(p_company,p_scenario)
 AND deleted_at IS NULL FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Scenario unavailable' USING ERRCODE='P0002'; END IF;
 req:=budget_v5_recipe.fingerprint(jsonb_build_object('version',p_version,'fingerprint',p_fingerprint,'rows',p_rows));
 SELECT * INTO previous FROM budget_v5_recipe.adjustment_receipt
 WHERE (company_id,scenario_id,request_key)=(p_company,p_scenario,p_key);
 IF FOUND THEN
  IF previous.actor_id<>who THEN RAISE EXCEPTION 'Adjustment receipt scope denied' USING ERRCODE='42501'; END IF;
  IF previous.request_fingerprint<>req THEN RAISE EXCEPTION 'Adjustment key already used' USING ERRCODE='PBA01'; END IF;
  RETURN previous.result || jsonb_build_object('replayed',true);
 END IF;
 SELECT state INTO latest FROM budget_v5_recipe.cycle
 WHERE (company_id,scenario_id)=(p_company,p_scenario) ORDER BY cycle_no DESC LIMIT 1 FOR SHARE;
 IF s.validation_status<>'draft' OR s.row_version<>p_version OR (latest IS NOT NULL AND latest<>'returned')
 THEN RAISE EXCEPTION 'Draft locked or stale' USING ERRCODE='PBA01'; END IF;
 before_material:=budget_v5_recipe.material(p_company,p_scenario);
 IF budget_v5_recipe.fingerprint(before_material)<>p_fingerprint
 THEN RAISE EXCEPTION 'Draft fingerprint changed' USING ERRCODE='PBA01'; END IF;
 PERFORM set_config('app.user_id',who::text,true);
 FOR v IN SELECT value FROM jsonb_array_elements(p_rows) LOOP
  IF jsonb_typeof(v) IS DISTINCT FROM 'object' THEN RAISE EXCEPTION 'Invalid adjustment row' USING ERRCODE='22023'; END IF;
  IF NOT (v ?& ARRAY['line_id','amount','reason'])
   OR (v-ARRAY['line_id','amount','reason'])<>'{}'::jsonb
   OR jsonb_typeof(v->'line_id') IS DISTINCT FROM 'string' OR (v->>'line_id') !~ '^[1-9][0-9]{0,17}$'
   OR jsonb_typeof(v->'amount') IS DISTINCT FROM 'string' OR (v->>'amount') !~ '^-?(0|[1-9][0-9]{0,15})[.][0-9]{2}$'
   OR v->>'amount'='-0.00' OR jsonb_typeof(v->'reason') IS DISTINCT FROM 'string'
   OR length(v->>'reason') NOT BETWEEN 1 AND 8000 OR (v->>'reason') ~ '^[[:space:]]|[[:space:]]$'
  THEN RAISE EXCEPTION 'Invalid adjustment row format' USING ERRCODE='22023'; END IF;
  rid:=(v->>'line_id')::bigint;
  IF rid=ANY(seen) THEN RAISE EXCEPTION 'Duplicate adjustment line' USING ERRCODE='22023'; END IF;
  seen:=array_append(seen,rid);
  SELECT * INTO b FROM planning.budget_line WHERE (company_id,scenario_id,id)=(p_company,p_scenario,rid)
   AND deleted_at IS NULL AND validation_status='draft' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Draft line unavailable' USING ERRCODE='23514'; END IF;
  new_amount:=(v->>'amount')::numeric;
  IF b.amount=new_amount THEN RAISE EXCEPTION 'No amount change' USING ERRCODE='23514'; END IF;
  UPDATE planning.budget_line SET amount=new_amount,updated_by=who
   WHERE (company_id,scenario_id,id)=(p_company,p_scenario,rid) RETURNING * INTO after_row;
  IF after_row.amount IS DISTINCT FROM new_amount OR after_row.updated_by IS DISTINCT FROM who
   OR (to_jsonb(after_row)-ARRAY['amount','row_version','updated_at','updated_by'])
      IS DISTINCT FROM (to_jsonb(b)-ARRAY['amount','row_version','updated_at','updated_by'])
  THEN RAISE EXCEPTION 'Adjustment readback mismatch' USING ERRCODE='23514'; END IF;
  evidence:=evidence||jsonb_build_array(jsonb_build_object('line_id',rid::text,
    'old_amount',round(b.amount,2)::text,'new_amount',round(after_row.amount,2)::text,'reason',v->>'reason'));
 END LOOP;
 after_material:=budget_v5_recipe.material(p_company,p_scenario);
 SELECT * INTO STRICT s FROM planning.scenario WHERE (company_id,id)=(p_company,p_scenario);
 IF jsonb_array_length(after_material->'lines')<>jsonb_array_length(before_material->'lines')
 OR s.row_version<=p_version OR s.validation_status<>'draft'
 OR budget_v5_recipe.fingerprint(after_material)=p_fingerprint
 THEN RAISE EXCEPTION 'Adjustment coverage mismatch' USING ERRCODE='23514'; END IF;
 out_json:=jsonb_build_object('version',s.row_version,'updated_count',n,
 'line_count',jsonb_array_length(after_material->'lines'),
 'fingerprint',budget_v5_recipe.fingerprint(after_material),'status','draft','production_authorized',false);
 INSERT INTO budget_v5_recipe.adjustment_receipt(company_id,scenario_id,request_key,actor_id,request_fingerprint,changes,result)
 VALUES(p_company,p_scenario,p_key,who,req,evidence,out_json);
 RETURN out_json || jsonb_build_object('replayed',false);
END $$;
REVOKE ALL ON FUNCTION budget_v5_recipe.adjust_draft(bigint,bigint,integer,text,jsonb,text) FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.adjust_draft(bigint,bigint,integer,text,jsonb,text) TO diavifin_v5_budget_recipe_operator;

-- Provenance of a workbook parsed by the trusted recipe adapter.
-- Hash metadata is not a storage receipt; no cloud object is asserted here.
CREATE TABLE budget_v5_recipe.workbook_receipt (
 company_id bigint NOT NULL, scenario_id bigint NOT NULL,
 operation text NOT NULL CHECK(operation IN ('append','adjust')),
 request_key text NOT NULL CHECK(request_key ~ '^[0-9a-f]{32}$'),
 actor_id bigint NOT NULL REFERENCES core.app_user(id),
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 source_bytes integer NOT NULL CHECK(source_bytes BETWEEN 1 AND 4194304),
 import_key text, adjustment_key text,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,scenario_id,operation,request_key),
 FOREIGN KEY(company_id,scenario_id,import_key) REFERENCES budget_v5_recipe.import_receipt(company_id,scenario_id,request_key),
 FOREIGN KEY(company_id,scenario_id,adjustment_key) REFERENCES budget_v5_recipe.adjustment_receipt(company_id,scenario_id,request_key),
 CHECK ((operation='append' AND import_key IS NOT NULL AND import_key=request_key AND adjustment_key IS NULL)
 OR (operation='adjust' AND adjustment_key IS NOT NULL AND adjustment_key=request_key AND import_key IS NULL))
);
REVOKE ALL ON budget_v5_recipe.workbook_receipt FROM PUBLIC,diavifin_v5_budget_recipe_operator;

CREATE FUNCTION budget_v5_recipe.apply_workbook(p_company bigint,p_scenario bigint,p_operation text,
 p_version integer,p_fingerprint text,p_rows jsonb,p_key text,p_sha text,p_bytes integer)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC'
 SET DateStyle='ISO, YMD' AS $$
DECLARE who bigint; previous budget_v5_recipe.workbook_receipt%ROWTYPE; exists_base boolean;
 existed boolean; outcome jsonb;
BEGIN
 IF p_operation IS NULL OR p_operation NOT IN ('append','adjust')
 OR (p_operation='append' AND p_fingerprint IS NOT NULL)
 OR p_key IS NULL OR length(p_key)<>32 OR p_key !~ '^[0-9a-f]{32}$'
 OR p_sha IS NULL OR length(p_sha)<>64 OR p_sha !~ '^[0-9a-f]{64}$'
 OR p_bytes IS NULL OR p_bytes NOT BETWEEN 1 AND 4194304
 THEN RAISE EXCEPTION 'Invalid workbook provenance' USING ERRCODE='22023'; END IF;
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM core.rc261_lock(p_company);
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM 1 FROM planning.scenario WHERE (company_id,id)=(p_company,p_scenario)
 AND deleted_at IS NULL FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Scenario unavailable' USING ERRCODE='P0002'; END IF;
 SELECT * INTO previous FROM budget_v5_recipe.workbook_receipt
 WHERE (company_id,scenario_id,operation,request_key)=(p_company,p_scenario,p_operation,p_key);
 existed:=FOUND;
 IF existed THEN
  IF previous.actor_id<>who THEN RAISE EXCEPTION 'Workbook receipt scope denied' USING ERRCODE='42501'; END IF;
  IF previous.source_sha256<>p_sha OR previous.source_bytes<>p_bytes
  THEN RAISE EXCEPTION 'Workbook bytes changed' USING ERRCODE='PBA01'; END IF;
 END IF;
 IF p_operation='append' THEN
  SELECT EXISTS(SELECT 1 FROM budget_v5_recipe.import_receipt WHERE
    (company_id,scenario_id,request_key)=(p_company,p_scenario,p_key)) INTO exists_base;
 ELSE
  SELECT EXISTS(SELECT 1 FROM budget_v5_recipe.adjustment_receipt WHERE
    (company_id,scenario_id,request_key)=(p_company,p_scenario,p_key)) INTO exists_base;
 END IF;
 IF exists_base IS DISTINCT FROM existed
 THEN RAISE EXCEPTION 'Cannot retrospectively bind workbook provenance' USING ERRCODE='PBA01'; END IF;
 IF p_operation='append' THEN
  outcome:=budget_v5_recipe.append_idempotent(p_company,p_scenario,p_version,p_rows,p_key);
 ELSE
  outcome:=budget_v5_recipe.adjust_draft(p_company,p_scenario,p_version,p_fingerprint,p_rows,p_key);
 END IF;
 IF (outcome->>'replayed')::boolean IS DISTINCT FROM existed
 THEN RAISE EXCEPTION 'Workbook replay mismatch' USING ERRCODE='PBA01'; END IF;
 IF NOT existed THEN
  INSERT INTO budget_v5_recipe.workbook_receipt(company_id,scenario_id,operation,request_key,actor_id,
    source_sha256,source_bytes,import_key,adjustment_key)
  VALUES(p_company,p_scenario,p_operation,p_key,who,p_sha,p_bytes,
    CASE WHEN p_operation='append' THEN p_key END,CASE WHEN p_operation='adjust' THEN p_key END);
 END IF;
 RETURN outcome||jsonb_build_object('workbook',jsonb_build_object('sha256',p_sha,'bytes',p_bytes,
   'operation',p_operation,'format','xlsx','storage_verified',false));
END $$;
REVOKE ALL ON FUNCTION budget_v5_recipe.apply_workbook(bigint,bigint,text,integer,text,jsonb,text,text,integer) FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.apply_workbook(bigint,bigint,text,integer,text,jsonb,text,text,integer) TO diavifin_v5_budget_recipe_operator;

-- Encrypted archive, explicitly bound to a successful workbook receipt.
-- A trusted application encrypts/decrypts; SQL checks scope, sizes and quota.
CREATE TABLE budget_v5_recipe.workbook_archive (
 company_id bigint NOT NULL, scenario_id bigint NOT NULL, operation text NOT NULL,
 request_key text NOT NULL, key_id text NOT NULL CHECK(key_id ~ '^[0-9a-f]{64}$'),
 nonce bytea NOT NULL CHECK(octet_length(nonce)=12),
 ciphertext bytea NOT NULL CHECK(octet_length(ciphertext) BETWEEN 17 AND 4194320),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(company_id,scenario_id,operation,request_key),
 FOREIGN KEY(company_id,scenario_id,operation,request_key)
 REFERENCES budget_v5_recipe.workbook_receipt(company_id,scenario_id,operation,request_key)
);
REVOKE ALL ON budget_v5_recipe.workbook_archive FROM PUBLIC,diavifin_v5_budget_recipe_operator;

CREATE FUNCTION budget_v5_recipe.store_workbook_archive(p_company bigint,p_scenario bigint,p_operation text,
 p_key text,p_sha text,p_bytes integer,p_key_id text,p_nonce bytea,p_ciphertext bytea)
 RETURNS TABLE(key_id text,nonce bytea,ciphertext bytea)
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC'
 SET DateStyle='ISO, YMD' AS $$
DECLARE who bigint; receipt budget_v5_recipe.workbook_receipt%ROWTYPE;
 n bigint; total bigint;
BEGIN
 IF p_operation IS NULL OR p_operation NOT IN ('append','adjust')
 OR p_key IS NULL OR length(p_key)<>32 OR p_key !~ '^[0-9a-f]{32}$'
 OR p_sha IS NULL OR length(p_sha)<>64 OR p_sha !~ '^[0-9a-f]{64}$'
 OR p_bytes IS NULL OR p_bytes NOT BETWEEN 1 AND 4194304
 OR p_key_id IS NULL OR length(p_key_id)<>64 OR p_key_id !~ '^[0-9a-f]{64}$'
 OR p_nonce IS NULL OR octet_length(p_nonce)<>12
 OR p_ciphertext IS NULL OR octet_length(p_ciphertext)<>p_bytes+16
 THEN RAISE EXCEPTION 'Invalid encrypted workbook' USING ERRCODE='22023'; END IF;
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM core.rc261_lock(p_company);
 who:=budget_v5_recipe.actor(p_company,ARRAY['analyst']);
 PERFORM 1 FROM planning.scenario WHERE (company_id,id)=(p_company,p_scenario)
 AND deleted_at IS NULL FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Scenario unavailable' USING ERRCODE='P0002'; END IF;
 SELECT * INTO receipt FROM budget_v5_recipe.workbook_receipt r
 WHERE (r.company_id,r.scenario_id,r.operation,r.request_key)=(p_company,p_scenario,p_operation,p_key) FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Workbook receipt unavailable' USING ERRCODE='P0002'; END IF;
 IF receipt.actor_id<>who THEN RAISE EXCEPTION 'Workbook archive scope denied' USING ERRCODE='42501'; END IF;
 IF receipt.source_sha256<>p_sha OR receipt.source_bytes<>p_bytes
 THEN RAISE EXCEPTION 'Workbook digest mismatch' USING ERRCODE='PBA01'; END IF;
 IF EXISTS(SELECT 1 FROM budget_v5_recipe.workbook_archive a
 WHERE (a.company_id,a.scenario_id,a.operation,a.request_key)=(p_company,p_scenario,p_operation,p_key)) THEN
  RETURN QUERY SELECT a.key_id,a.nonce,a.ciphertext FROM budget_v5_recipe.workbook_archive a
   WHERE (a.company_id,a.scenario_id,a.operation,a.request_key)=(p_company,p_scenario,p_operation,p_key);
  RETURN;
 END IF;
 SELECT count(*),coalesce(sum(octet_length(a.ciphertext)),0) INTO n,total
 FROM budget_v5_recipe.workbook_archive a WHERE a.company_id=p_company;
 IF n>=500 OR total+octet_length(p_ciphertext)>262144000
 THEN RAISE EXCEPTION 'Workbook archive quota reached' USING ERRCODE='23514'; END IF;
 INSERT INTO budget_v5_recipe.workbook_archive(company_id,scenario_id,operation,request_key,key_id,nonce,ciphertext)
 VALUES(p_company,p_scenario,p_operation,p_key,p_key_id,p_nonce,p_ciphertext);
 RETURN QUERY SELECT a.key_id,a.nonce,a.ciphertext FROM budget_v5_recipe.workbook_archive a
 WHERE (a.company_id,a.scenario_id,a.operation,a.request_key)=(p_company,p_scenario,p_operation,p_key);
END $$;
REVOKE ALL ON FUNCTION budget_v5_recipe.store_workbook_archive(bigint,bigint,text,text,text,integer,text,bytea,bytea) FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.store_workbook_archive(bigint,bigint,text,text,text,integer,text,bytea,bytea) TO diavifin_v5_budget_recipe_operator;

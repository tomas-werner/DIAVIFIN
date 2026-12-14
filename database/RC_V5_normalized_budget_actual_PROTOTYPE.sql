-- Local disposable budget-unified recipe only. NOT a Neon migration.
-- Execute after RC_V5_normalized_budget_approval_PROTOTYPE.sql.
DO $guard$ BEGIN
 IF current_database()<>'diavifin_test_rc301_budget_unified'
 OR current_user<>'diavifin_test'
 OR inet_server_addr() IS DISTINCT FROM '127.0.0.1'::inet
 OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regclass('pilot_bridge.projection_manifest') IS NULL
 OR to_regclass('budget_v5_recipe.cycle') IS NULL
 OR NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='planning.budget_line'::regclass
               AND tgname='recipe_v5_lock_line' AND tgenabled='O')
 THEN RAISE EXCEPTION 'Dedicated local budget recipe required'; END IF;
END $guard$;

-- Compare one month against the actual immutable approved cycle, rather than
-- reconstructing the budget from current, possibly closed fiscal references.
-- Actuals are observed posted ledger movements, not certified completeness.
CREATE FUNCTION budget_v5_recipe.compare_month(
 p_company bigint,p_scenario bigint,p_cycle integer,p_month date,p_plan_type text
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC'
 SET DateStyle='ISO, YMD' AS $$
DECLARE c budget_v5_recipe.cycle%ROWTYPE; pid bigint; ending date; fy bigint;
 bad_scope boolean; invalid_count bigint; posted_count bigint; ledger_count bigint;
 orphan_count bigint; refs_changed boolean; payload jsonb;
BEGIN
 IF p_cycle IS NULL OR p_cycle<1 OR p_month IS NULL OR NOT isfinite(p_month)
 OR p_month<>date_trunc('month',p_month)::date
 OR p_plan_type IS NULL OR p_plan_type NOT IN ('budget','forecast')
 THEN RAISE EXCEPTION 'Invalid comparison request' USING ERRCODE='22023'; END IF;
 PERFORM budget_v5_recipe.actor(p_company,ARRAY['analyst','reviewer','director']);
 PERFORM core.rc261_lock(p_company);
 PERFORM budget_v5_recipe.actor(p_company,ARRAY['analyst','reviewer','director']);
 SELECT * INTO STRICT c FROM budget_v5_recipe.cycle q
 WHERE (q.company_id,q.scenario_id,q.cycle_no)=(p_company,p_scenario,p_cycle) FOR SHARE;
 IF c.state<>'approved' OR c.fingerprint IS DISTINCT FROM budget_v5_recipe.fingerprint(c.snapshot)
 OR NOT EXISTS(SELECT 1 FROM planning.scenario s WHERE (s.company_id,s.id)=(p_company,p_scenario)
      AND s.validation_status='validated' AND s.deleted_at IS NULL)
 THEN RAISE EXCEPTION 'Approved budget snapshot required' USING ERRCODE='PBA01'; END IF;
 ending:=(p_month+interval '1 month - 1 day')::date;
 IF p_month<(c.snapshot->'scenario'->>'start_date')::date
 OR ending>(c.snapshot->'scenario'->>'end_date')::date
 THEN RAISE EXCEPTION 'Month outside approved horizon' USING ERRCODE='23514'; END IF;
 SELECT p.id,p.fiscal_year_id INTO STRICT pid,fy
 FROM jsonb_to_recordset(c.snapshot->'periods') AS p(id bigint,fiscal_year_id bigint,
 period_type text,start_date date,end_date date)
 WHERE p.period_type='month' AND p.start_date=p_month AND p.end_date=ending;

 -- One statement provides a coherent MVCC view of journal entries, accounts
 -- and analytic axes. Period closure is allowed; changed identity is not.
 WITH budget AS (
  SELECT b.id AS line_id,b.account_id,b.project_id,b.cost_center_id,b.amount,
   a.code AS account_code,a.name AS account_name,j.code AS project_code,z.code AS cost_center_code
  FROM jsonb_to_recordset(c.snapshot->'lines') AS b(id bigint,period_id bigint,account_id bigint,
       project_id bigint,cost_center_id bigint,plan_type text,amount numeric)
  JOIN jsonb_to_recordset(c.snapshot->'accounts') AS a(id bigint,code text,name text) ON a.id=b.account_id
  LEFT JOIN jsonb_to_recordset(c.snapshot->'projects') AS j(id bigint,code text) ON j.id=b.project_id
  LEFT JOIN jsonb_to_recordset(c.snapshot->'centers') AS z(id bigint,code text) ON z.id=b.cost_center_id
  WHERE b.period_id=pid AND b.plan_type=p_plan_type
 ), scope_check AS (
  SELECT NOT EXISTS(SELECT 1 FROM core.period p WHERE (p.company_id,p.id,p.fiscal_year_id)=(p_company,pid,fy)
        AND p.period_type='month' AND p.start_date=p_month AND p.end_date=ending)
     OR (SELECT count(*) FROM core.period p WHERE p.company_id=p_company AND p.period_type='month'
         AND p.start_date<=ending AND p.end_date>=p_month)<>1 AS invalid_scope,
   EXISTS(SELECT 1 FROM budget b
    LEFT JOIN accounting.account a ON (a.company_id,a.id)=(p_company,b.account_id)
    LEFT JOIN core.project j ON (j.company_id,j.id)=(p_company,b.project_id)
    LEFT JOIN core.cost_center z ON (z.company_id,z.id)=(p_company,b.cost_center_id)
    WHERE a.id IS NULL OR a.code IS DISTINCT FROM b.account_code
       OR (b.project_id IS NOT NULL AND (j.id IS NULL OR j.code IS DISTINCT FROM b.project_code))
       OR (b.cost_center_id IS NOT NULL AND (z.id IS NULL OR z.code IS DISTINCT FROM b.cost_center_code))) AS reference_drift
 ), heads AS (
  SELECT e.id,e.row_version,e.period_id,e.accounting_date,e.posting_state,e.validation_status,e.deleted_at,
         j.id AS journal_id,j.journal_type,j.validation_status AS journal_status,j.deleted_at AS journal_deleted,j.row_version AS journal_version
  FROM accounting.journal_entry e
  LEFT JOIN accounting.journal j ON (j.company_id,j.id)=(e.company_id,e.journal_id)
  WHERE e.company_id=p_company AND (e.period_id=pid OR e.accounting_date BETWEEN p_month AND ending)
   AND (e.posting_state IN ('posted','reversed') OR e.validation_status='validated'
    OR EXISTS(SELECT 1 FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(e.company_id,e.id) AND l.validation_status='validated'))
 ), ledger AS (
  SELECT h.id AS entry_id,l.id,l.line_number,l.row_version,l.account_id,l.project_id,l.cost_center_id,l.debit,l.credit,
    a.code AS account_code,a.name AS account_name,a.account_class,a.row_version AS account_version,
    j.code AS project_code,j.row_version AS project_version,z.code AS cost_center_code,z.row_version AS center_version,
    (l.validation_status='validated' AND l.deleted_at IS NULL
     AND l.debit::text NOT IN ('NaN','Infinity','-Infinity') AND l.credit::text NOT IN ('NaN','Infinity','-Infinity')
     AND l.debit=round(l.debit,2) AND l.credit=round(l.credit,2)
     AND ((l.debit>0 AND l.credit=0) OR (l.credit>0 AND l.debit=0))
     AND a.id IS NOT NULL AND a.code~'^[1-8][0-9]{9}$' AND a.account_class=left(a.code,1)
     AND a.validation_status='validated' AND a.deleted_at IS NULL
     AND (l.project_id IS NULL OR (j.id IS NOT NULL AND j.deleted_at IS NULL))
     AND (l.cost_center_id IS NULL OR (z.id IS NOT NULL AND z.deleted_at IS NULL))
     AND (j.cost_center_id IS NULL OR j.cost_center_id IS NOT DISTINCT FROM l.cost_center_id)) IS TRUE AS valid_line
  FROM heads h JOIN accounting.journal_line l ON (l.company_id,l.entry_id)=(p_company,h.id)
  LEFT JOIN accounting.account a ON (a.company_id,a.id)=(p_company,l.account_id)
  LEFT JOIN core.project j ON (j.company_id,j.id)=(p_company,l.project_id)
  LEFT JOIN core.cost_center z ON (z.company_id,z.id)=(p_company,l.cost_center_id)
 ), checked AS (
  SELECT h.id,h.journal_type,(h.posting_state='posted' AND h.validation_status='validated'
    AND h.deleted_at IS NULL AND h.period_id=pid AND h.accounting_date BETWEEN p_month AND ending
    AND h.journal_id IS NOT NULL AND h.journal_status='validated' AND h.journal_deleted IS NULL
    AND h.journal_type IN ('purchase','sale','bank','cash','general','opening','closing','result_closing','year_end_closing','result_transfer','result_allocation')
    AND k.n>=2 AND k.accounts>=2 AND k.numbers=k.n
    AND k.first_line=1 AND k.last_line=k.n
    AND k.debit=k.credit AND k.debit>0 AND k.valid_lines) IS TRUE AS valid_entry,
    budget_v5_recipe.fingerprint(jsonb_build_object('entry',to_jsonb(h),'lines',k.lines)) AS entry_hash
  FROM heads h CROSS JOIN LATERAL (
    SELECT count(*) AS n,count(DISTINCT l.account_id) AS accounts,
      count(DISTINCT l.line_number) AS numbers,min(l.line_number) AS first_line,max(l.line_number) AS last_line,
      sum(l.debit) AS debit,sum(l.credit) AS credit,bool_and(l.valid_line) AS valid_lines,
      coalesce(jsonb_agg(to_jsonb(l) ORDER BY l.line_number,l.id),'[]'::jsonb) AS lines
    FROM ledger l WHERE l.entry_id=h.id
  ) k
 ), actual AS (
  SELECT l.account_id,l.project_id,l.cost_center_id,l.account_code,l.account_name,l.project_code,l.cost_center_code,
         sum(l.debit) AS debit,sum(l.credit) AS credit,count(*) AS observed_lines,
         jsonb_agg(l.id::text ORDER BY l.id) AS line_ids
  FROM ledger l JOIN checked h ON h.id=l.entry_id
  WHERE h.valid_entry AND h.journal_type IN ('purchase','sale','bank','cash','general') AND l.account_class IN ('6','7')
  GROUP BY l.account_id,l.project_id,l.cost_center_id,l.account_code,l.account_name,l.project_code,l.cost_center_code
 ), combined AS (
  SELECT coalesce(b.account_id,a.account_id) AS account_id,coalesce(b.project_id,a.project_id) AS project_id,
   coalesce(b.cost_center_id,a.cost_center_id) AS cost_center_id,
   coalesce(b.account_code,a.account_code) AS account_code,coalesce(b.account_name,a.account_name) AS account_name,
   coalesce(b.project_code,a.project_code) AS project_code,coalesce(b.cost_center_code,a.cost_center_code) AS cost_center_code,
   b.line_id AS budget_line_id,b.amount AS budget,a.debit-a.credit AS actual,a.debit,a.credit,a.observed_lines,a.line_ids
  FROM budget b FULL JOIN actual a ON a.account_id=b.account_id
   AND coalesce(a.project_id,0)=coalesce(b.project_id,0) AND (a.project_id IS NULL)=(b.project_id IS NULL)
   AND coalesce(a.cost_center_id,0)=coalesce(b.cost_center_id,0) AND (a.cost_center_id IS NULL)=(b.cost_center_id IS NULL)
 ), rows AS (
  SELECT *,actual-budget AS delta,CASE WHEN actual IS NOT NULL AND budget IS NOT NULL THEN 'comparable'
   WHEN budget IS NOT NULL THEN 'budget_only' ELSE 'actual_only' END AS comparison_status FROM combined
 ), checks AS (
  SELECT count(*) FILTER(WHERE NOT valid_entry) AS invalid_count,
   count(*) FILTER(WHERE valid_entry AND journal_type IN ('purchase','sale','bank','cash','general')) AS posted_count,
   count(*) FILTER(WHERE valid_entry AND journal_type NOT IN ('purchase','sale','bank','cash','general')) AS excluded_count,
   budget_v5_recipe.fingerprint(coalesce(jsonb_agg(jsonb_build_array(id::text,entry_hash) ORDER BY id),'[]'::jsonb)) AS ledger_sha256
  FROM checked
 )
 SELECT sc.invalid_scope,sc.reference_drift,k.invalid_count,k.posted_count,
  (SELECT count(*) FROM ledger),
  (SELECT count(*) FROM accounting.journal_line l LEFT JOIN accounting.journal_entry h ON (h.company_id,h.id)=(l.company_id,l.entry_id)
    WHERE l.company_id=p_company AND l.validation_status='validated' AND h.id IS NULL),
  jsonb_build_object('company_id',p_company::text,'scenario_id',p_scenario::text,'cycle',p_cycle,
    'approved_fingerprint',c.fingerprint,'ledger_fingerprint',k.ledger_sha256,'period',p_month::text,
    'plan_type',p_plan_type,'currency','MAD','signed_convention','debit_minus_credit',
    'posted_entries',k.posted_count,'excluded_opening_closing_entries',k.excluded_count,
    'actual_completeness_confirmed',false,'source_workflow_certified',false,'production_authorized',false,
    'rows',coalesce((SELECT jsonb_agg(jsonb_build_object(
       'account_code',r.account_code,'account_name',r.account_name,'project_code',r.project_code,'cost_center_code',r.cost_center_code,
       'budget_line_id',r.budget_line_id::text,'budget',round(r.budget,2)::text,'actual',round(r.actual,2)::text,
       'actual_debit',round(r.debit,2)::text,'actual_credit',round(r.credit,2)::text,'delta',round(r.delta,2)::text,
       'delta_pct',round(r.delta/nullif(abs(r.budget),0)*100,2)::text,'state',r.comparison_status,
       'assessment',CASE WHEN r.delta<0 THEN 'favorable' WHEN r.delta>0 THEN 'unfavorable' WHEN r.delta=0 THEN 'on_budget' END,
       'actual_line_ids',coalesce(r.line_ids,'[]'::jsonb))
      ORDER BY r.account_code,r.account_id,r.project_id NULLS FIRST,r.cost_center_id NULLS FIRST) FROM rows r),'[]'::jsonb),
    'counts',(SELECT jsonb_build_object('comparable',count(*) FILTER(WHERE comparison_status='comparable'),
      'budget_only',count(*) FILTER(WHERE comparison_status='budget_only'),'actual_only',count(*) FILTER(WHERE comparison_status='actual_only')) FROM rows),
    'comparable_totals',(SELECT jsonb_build_object('budget',round(sum(budget),2)::text,'actual',round(sum(actual),2)::text,
      'delta',round(sum(delta),2)::text) FROM rows WHERE comparison_status='comparable'))
 INTO bad_scope,refs_changed,invalid_count,posted_count,ledger_count,orphan_count,payload
 FROM scope_check sc CROSS JOIN checks k;
 IF bad_scope OR refs_changed OR invalid_count>0 OR orphan_count>0 OR ledger_count>20000 OR posted_count>5000
 THEN RAISE EXCEPTION 'Comparison blocked: invalid ledger, references, period or scope' USING ERRCODE='23514'; END IF;
 RETURN payload||jsonb_build_object('fingerprint',budget_v5_recipe.fingerprint(payload));
END $$;

REVOKE ALL ON FUNCTION budget_v5_recipe.compare_month(bigint,bigint,integer,date,text) FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.compare_month(bigint,bigint,integer,date,text) TO diavifin_v5_budget_recipe_operator;

-- Compare two independently approved consecutive revisions against one
-- observed ledger. Never use a current draft as the approved baseline.
CREATE FUNCTION budget_v5_recipe.compare_revisions(
 p_company bigint,p_source bigint,p_source_cycle integer,p_revised bigint,p_revised_cycle integer,
 p_month date,p_plan_type text
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC'
 SET DateStyle='ISO, YMD' AS $$
DECLARE lineage budget_v5_recipe.revision_receipt%ROWTYPE; original_proof jsonb; revised_proof jsonb;
 original_report jsonb; revised_report jsonb; payload jsonb;
BEGIN
 IF p_source IS NULL OR p_revised IS NULL OR p_source=p_revised
 OR p_source_cycle IS NULL OR p_source_cycle<1 OR p_revised_cycle IS NULL OR p_revised_cycle<1
 THEN RAISE EXCEPTION 'Invalid revision comparison' USING ERRCODE='22023'; END IF;
 PERFORM budget_v5_recipe.actor(p_company,ARRAY['analyst','reviewer','director']);
 PERFORM core.rc261_lock(p_company);
 PERFORM budget_v5_recipe.actor(p_company,ARRAY['analyst','reviewer','director']);
 SELECT * INTO lineage FROM budget_v5_recipe.revision_receipt
 WHERE (company_id,source_scenario_id,source_cycle,scenario_id)=(p_company,p_source,p_source_cycle,p_revised)
 FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'No verified direct revision lineage' USING ERRCODE='PBA01'; END IF;
 original_proof:=budget_v5_recipe.receipt(p_company,p_source,p_source_cycle);
 revised_proof:=budget_v5_recipe.receipt(p_company,p_revised,p_revised_cycle);
 IF original_proof->>'state'<>'approved' OR revised_proof->>'state'<>'approved'
 OR lineage.result->>'source_fingerprint' IS DISTINCT FROM original_proof->>'fingerprint'
 OR (original_proof->'dossier'->>'revision')::integer+1<>(revised_proof->'dossier'->>'revision')::integer
 OR original_proof->'dossier'->>'code' IS DISTINCT FROM revised_proof->'dossier'->>'code'
 OR original_proof->'dossier'->>'start_date' IS DISTINCT FROM revised_proof->'dossier'->>'start_date'
 OR original_proof->'dossier'->>'end_date' IS DISTINCT FROM revised_proof->'dossier'->>'end_date'
 THEN RAISE EXCEPTION 'Revision approval lineage invalid' USING ERRCODE='PBA01'; END IF;
 original_report:=budget_v5_recipe.compare_month(p_company,p_source,p_source_cycle,p_month,p_plan_type);
 revised_report:=budget_v5_recipe.compare_month(p_company,p_revised,p_revised_cycle,p_month,p_plan_type);
 IF original_report->>'ledger_fingerprint' IS DISTINCT FROM revised_report->>'ledger_fingerprint'
 OR original_report->>'approved_fingerprint' IS DISTINCT FROM original_proof->>'fingerprint'
 OR revised_report->>'approved_fingerprint' IS DISTINCT FROM revised_proof->>'fingerprint'
 THEN RAISE EXCEPTION 'Comparison snapshots diverged; reload' USING ERRCODE='PBA01'; END IF;
 payload:=jsonb_build_object('source_revision',(original_proof->'dossier'->>'revision')::integer,
  'revision',(revised_proof->'dossier'->>'revision')::integer,
  'original',original_report,'revised',revised_report,'production_authorized',false);
 RETURN payload||jsonb_build_object('fingerprint',budget_v5_recipe.fingerprint(payload));
END $$;
REVOKE ALL ON FUNCTION budget_v5_recipe.compare_revisions(bigint,bigint,integer,bigint,integer,date,text) FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.compare_revisions(bigint,bigint,integer,bigint,integer,date,text) TO diavifin_v5_budget_recipe_operator;

-- Explicitly selected independent forecast, never substituted for a budget.
-- Same requested month and observed ledger; no automatic forecast selection.
CREATE FUNCTION budget_v5_recipe.compare_outlook(
 p_company bigint,p_source bigint,p_source_cycle integer,p_revised bigint,p_revised_cycle integer,
 p_forecast bigint,p_forecast_cycle integer,p_month date
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET TimeZone='UTC'
 SET DateStyle='ISO, YMD' AS $$
DECLARE revisions jsonb; forecast_proof jsonb; forecast_report jsonb; payload jsonb;
 source_code text;
BEGIN
 IF p_forecast IS NULL OR p_forecast=p_source OR p_forecast=p_revised
 OR p_forecast_cycle IS NULL OR p_forecast_cycle<1
 THEN RAISE EXCEPTION 'Independent forecast required' USING ERRCODE='22023'; END IF;
 PERFORM budget_v5_recipe.actor(p_company,ARRAY['analyst','reviewer','director']);
 PERFORM core.rc261_lock(p_company);
 PERFORM budget_v5_recipe.actor(p_company,ARRAY['analyst','reviewer','director']);
 revisions:=budget_v5_recipe.compare_revisions(p_company,p_source,p_source_cycle,p_revised,p_revised_cycle,p_month,'budget');
 source_code:=budget_v5_recipe.receipt(p_company,p_source,p_source_cycle)->'dossier'->>'code';
 forecast_proof:=budget_v5_recipe.receipt(p_company,p_forecast,p_forecast_cycle);
 IF forecast_proof->>'state'<>'approved'
 OR forecast_proof->'dossier'->>'code' IS NOT DISTINCT FROM source_code
 THEN RAISE EXCEPTION 'Independent approved forecast required' USING ERRCODE='PBA01'; END IF;
 forecast_report:=budget_v5_recipe.compare_month(p_company,p_forecast,p_forecast_cycle,p_month,'forecast');
 IF forecast_report->>'ledger_fingerprint' IS DISTINCT FROM revisions->'original'->>'ledger_fingerprint'
 OR forecast_report->>'approved_fingerprint' IS DISTINCT FROM forecast_proof->>'fingerprint'
 THEN RAISE EXCEPTION 'Comparison snapshots diverged; reload' USING ERRCODE='PBA01'; END IF;
 IF NOT EXISTS(SELECT 1 FROM jsonb_array_elements(forecast_report->'rows') r
               WHERE r->>'budget' IS NOT NULL)
 THEN RAISE EXCEPTION 'No forecast lines for selected month' USING ERRCODE='23514'; END IF;
 payload:=jsonb_build_object('revisions',revisions,'forecast',forecast_report,'production_authorized',false);
 RETURN payload||jsonb_build_object('fingerprint',budget_v5_recipe.fingerprint(payload));
END $$;
REVOKE ALL ON FUNCTION budget_v5_recipe.compare_outlook(bigint,bigint,integer,bigint,integer,bigint,integer,date) FROM PUBLIC,diavifin_v5_budget_recipe_operator;
GRANT EXECUTE ON FUNCTION budget_v5_recipe.compare_outlook(bigint,bigint,integer,bigint,integer,bigint,integer,date) TO diavifin_v5_budget_recipe_operator;

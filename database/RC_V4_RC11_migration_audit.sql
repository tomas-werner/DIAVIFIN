-- Read-only physical proof for the dedicated V4 migration profile.
-- The Python source comparison is still mandatory; this is not a full migration.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog,public;
SET LOCAL statement_timeout='15s';
DO $$
DECLARE m record; proof jsonb; spec record; actual bigint; mapped bigint;
BEGIN
 IF current_database() <> 'diavifin_test_rc301_v4_migration' OR to_regclass('public.pilot_records') IS NOT NULL THEN
  RAISE EXCEPTION 'Isolated V4 migration recipe required';
 END IF;
 SELECT * INTO STRICT m FROM pilot_bridge.projection_manifest;
 proof := m.summary->'rc312_unified'->'migration_readback';
 IF proof->>'scope' IS DISTINCT FROM 'mapped_base_and_legacy_recipe_only'
    OR (proof->>'tables_checked')::integer IS DISTINCT FROM 99
    OR (proof->>'rows_checked')::integer IS DISTINCT FROM 114
    OR proof->'production_authorized' IS DISTINCT FROM 'false'::jsonb
    OR (m.summary->'rc312_unified'->'coverage'->>'import_receipt_rows_outside_projection')::integer IS DISTINCT FROM 0 THEN
  RAISE EXCEPTION 'V4 source proof incomplete';
 END IF;
 IF (SELECT count(*) FROM operations.fixed_asset WHERE company_id=m.company_id AND validation_status='draft' AND deleted_at IS NULL)<>2
    OR (SELECT count(*) FROM operations.asset_movement WHERE company_id=m.company_id AND validation_status='draft' AND deleted_at IS NULL)<>1 THEN
  RAISE EXCEPTION 'Unexpected asset rows or status';
 END IF;
 IF (SELECT count(*) FROM operations.asset_movement x JOIN operations.fixed_asset a ON (x.company_id,x.asset_id)=(a.company_id,a.id)
      JOIN core.period p ON (x.company_id,x.period_id)=(p.company_id,p.id)
      WHERE x.company_id=m.company_id AND x.movement_date BETWEEN p.start_date AND p.end_date
        AND x.movement_type='disposal' AND x.amount=500 AND x.sale_proceeds=450 AND a.asset_code='A002')<>1 THEN
  RAISE EXCEPTION 'Asset movement relationship or amount mismatch';
 END IF;
 IF (SELECT count(*) FROM pilot_bridge.source_map s JOIN operations.fixed_asset a ON s.target_id=a.id
      WHERE s.workspace_id=m.workspace_id AND s.source_revision=m.source_revision AND s.target_table='operations.fixed_asset' AND a.company_id=m.company_id)<>2
    OR (SELECT count(*) FROM pilot_bridge.source_map s JOIN operations.asset_movement x ON s.target_id=x.id
      WHERE s.workspace_id=m.workspace_id AND s.source_revision=m.source_revision AND s.target_table='operations.asset_movement' AND x.company_id=m.company_id)<>1 THEN
  RAISE EXCEPTION 'Asset provenance map incomplete';
 END IF;
 IF EXISTS(SELECT 1 FROM accounting.journal_entry) THEN RAISE EXCEPTION 'Official posting forbidden'; END IF;
 -- Explicit recipe fixture counts, not a general production migration proof.
 FOR spec IN SELECT * FROM (VALUES
   ('imports.batch',8),
   ('imports.row_error',1),
   ('treasury.financing',1),
   ('treasury.debt_schedule',1),
   ('treasury.debt_payment',1),
   ('treasury.guarantee',1),
   ('treasury.covenant',1),
   ('treasury.cheque',1),
   ('legal.agreement',1),
   ('legal.compliance_obligation',1),
   ('legal.assembly',1),
   ('legal.litigation',1),
   ('strategy.business_model',1),
   ('strategy.market_observation',1),
   ('strategy.assessment',1),
   ('strategy.objective',1),
   ('strategy.action_plan',1),
   ('risk.register',1),
   ('risk.control',1),
   ('risk.control_test',1),
   ('risk.incident',1),
   ('risk.mitigation',1),
   ('risk.scorecard',1),
   ('risk.score_criterion',1),
   ('tax.obligation',1),
   ('tax.return_header',1),
   ('tax.vat_detail',1),
   ('tax.income_tax_adjustment',1),
   ('tax.tax_payment',1),
   ('tax.tax_audit',1),
   ('planning.assumption',1),
   ('planning.revenue_driver',1),
   ('planning.cost_driver',1),
   ('planning.working_capital_driver',1),
   ('planning.capex_plan',1),
   ('planning.financing_plan',1),
   ('planning.cash_flow_plan',1),
   ('valuation.model',1),
   ('valuation.cash_flow',1),
   ('valuation.comparable',1),
   ('valuation.adjustment',1),
   ('reporting.analysis_note',1),
   ('operations.item',1),
   ('operations.warehouse',1),
   ('operations.contract',1),
   ('operations.order_header',1),
   ('operations.order_line',1),
   ('operations.delivery',1),
   ('operations.stock_movement',1),
   ('operations.stock_count',1),
   ('operations.receivable_issue',1),
   ('core.shareholder',1),
   ('core.director',1),
   ('core.participation',1),
   ('operations.sales_detail',1),
   ('operations.cost_detail',1),
   ('operations.hr_metric',1),
   ('sector.project_progress',1),
   ('sector.production_metric',1),
   ('sector.service_metric',1),
   ('sector.property_program',1),
   ('sector.property_unit',1),
   ('sector.property_sale',1),
   ('sector.property_payment',1),
   ('reporting.kpi_definition',1),
   ('reporting.kpi_result',1),
   ('planning.simulation_run',1),
   ('reporting.dashboard_template',1),
   ('accounting.mapping_rule',1),
   ('accounting.adjustment',1),
   ('workflow.mission',1),
   ('workflow.task',1)
 ) AS v(table_name,expected_rows) LOOP
  IF spec.table_name='reporting.dashboard_template' THEN
   SELECT count(*) INTO actual FROM reporting.dashboard_template WHERE company_id=m.company_id AND created_by IS NULL;
  ELSE
   EXECUTE format('SELECT count(*) FROM %I.%I WHERE company_id=$1 AND validation_status=''draft'' AND deleted_at IS NULL',split_part(spec.table_name,'.',1),split_part(spec.table_name,'.',2)) INTO actual USING m.company_id;
  END IF;
  SELECT count(*) INTO mapped FROM pilot_bridge.source_map WHERE workspace_id=m.workspace_id AND source_revision=m.source_revision AND target_table=spec.table_name;
  IF actual IS DISTINCT FROM spec.expected_rows::bigint OR mapped IS DISTINCT FROM actual
     OR (proof->'rows_by_table'->>spec.table_name)::integer IS DISTINCT FROM spec.expected_rows THEN
   RAISE EXCEPTION 'Documentary table count mismatch: %',spec.table_name;
  END IF;
 END LOOP;
 IF (SELECT count(*) FROM workflow.task t JOIN workflow.mission ms ON (t.company_id,t.fiscal_year_id,t.mission_id)=(ms.company_id,ms.fiscal_year_id,ms.id) JOIN core.collaborator_directory d ON (d.company_id,d.id)=(t.company_id,t.collaborator_id) WHERE t.company_id=m.company_id AND ms.code='000012' AND d.code='000009' AND ms.coordinator_id IS NULL AND t.assigned_to IS NULL AND t.validation_status='draft' AND ms.validation_status='draft')<>1 THEN
   RAISE EXCEPTION 'Mission/task relation mismatch';
 END IF;
 IF (SELECT count(*) FROM legal.agreement WHERE company_id=m.company_id AND reference='000012' AND amount=12000.1234)<>1
    OR (SELECT count(*) FROM legal.litigation WHERE company_id=m.company_id AND probability=0.12345678)<>1
    OR (SELECT count(*) FROM risk.control WHERE company_id=m.company_id AND active=false)<>1
    OR (SELECT count(*) FROM valuation.cash_flow WHERE company_id=m.company_id AND fx_rate_to_base=10.1234567890)<>1
    OR (SELECT count(*) FROM planning.revenue_driver WHERE company_id=m.company_id AND volume=100.123456)<>1
    OR (SELECT count(*) FROM tax.return_header WHERE company_id=m.company_id AND reference='000019')<>1
    OR (SELECT count(*) FROM core.shareholder WHERE company_id=m.company_id AND shares=9007199254740993 AND ownership_ratio=0.12345678)<>1
    OR (SELECT count(*) FROM core.participation WHERE company_id=m.company_id AND investee_company_id IS NULL)<>1
    OR (SELECT count(*) FROM operations.cost_detail WHERE company_id=m.company_id AND fx_rate_to_base=10.1234567890 AND recurring=false AND journal_line_id IS NULL)<>1
    OR (SELECT count(*) FROM reporting.kpi_definition WHERE company_id=m.company_id AND code='000007' AND version_no=2)<>1
    OR (SELECT count(*) FROM reporting.kpi_result WHERE company_id=m.company_id AND value=-1234.1234 AND calculated_at='2026-03-01T09:11:12.123456Z'::timestamptz AND input_manifest->>'source_id'='000012')<>1
    OR (SELECT count(*) FROM planning.simulation_run WHERE company_id=m.company_id AND random_seed=-9007199254740993)<>1
    OR (SELECT count(*) FROM reporting.dashboard_template WHERE company_id=m.company_id AND code='DASH_TEST' AND revision=2 AND config->'metrics'='["SALES","USR_TEST"]'::jsonb)<>1 THEN
   RAISE EXCEPTION 'Documentary values mismatch';
 END IF;
END $$;
SELECT 2 AS asset_rows,1 AS movement_rows,60 AS analysis_rows, false AS production_authorized;
ROLLBACK;

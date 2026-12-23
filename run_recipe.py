"""Run synthetic tests independently. No production DB; optional browser suite.
A timeout, nonzero exit, or missing dependency is a failure, not a pass.
"""
from pathlib import Path
import argparse, os, subprocess, sys, time, json, tempfile, hashlib, signal
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from backend.release import RELEASE, RECIPE_VERSION
from tools.recipe_postgres_rc301 import clean_environment
ROOT=Path(__file__).resolve().parent
JS=['test_financial_engine.js','test_bank_engine.js','test_planning_engine.js']
PY=['test_collaboration.py','test_records.py','test_entry_controls.py','test_bank_transactions.py','test_planning_transactions.py','test_reporting_transactions.py','test_review_transactions.py','test_restore_copy.py','test_document_vault.py','test_login_limits.py','test_financial_server.py','test_document_review.py','smoke_api.py','test_deployment_rc4.py','test_encrypted_backup.py','test_normalized_bridge.py','test_load_rc4.py','test_mfa_rc5.py','test_write_access_rc5.py','test_migration_rc5.py','test_read_access_rc6.py','test_business_integration_rc7.py','test_team_work_rc8.py','test_customization_rc9.py','test_io_rc10.py','test_sage_intake_rc11.py','test_sage_distribution_v4.py','test_import_center_v4rc2.py','test_commercial_import_v4rc3.py','test_matching_v4rc4.py','test_asset_import_v4rc5.py','test_vat_register_v4rc6.py','test_source_formats_v4rc7.py','test_operational_bi_v4rc8.py','test_project_config_v4rc9.py','test_db_runtime_v4rc10.py','test_migration_v4rc11.py','test_sage_sync_v4rc12.py','test_schema_rc12.py','test_projection_rc13.py','test_pilot_transfer_rc14.py','test_statement_builder_rc15.py','test_business_cycle_rc16.py','test_financial_automation_rc17.py','test_server_entrypoint_rc17.py','test_bi_portfolio_rc18.py','test_real_estate_rc19.py','test_commissioning_rc20.py','test_recovery_drill_rc20.py','test_commercial_projection_rc21.py','test_accounting_ledger_rc22.py','test_ledger_bridge_rc26.py','test_integrity_rc261_static.py','test_business_relations_rc262.py','test_accounting_proposals_rc271.py','test_accounting_reference_rc272.py','test_asset_register_rc273.py','test_closing_review_rc274.py','test_closing_operations_rc275.py','test_sage_exchange_rc281.py','test_cycle_trace_rc282.py','test_external_adapter_rc283.py','test_financial_analysis_rc291.py','test_fpa_review_rc292.py','test_group_review_rc293.py','test_management_reporting_rc294.py','test_postgres_orchestrator_rc301.py','test_workflow_builder_rc302.py','test_load_rc303.py']
PY.extend(['test_audit_rc304.py','test_recipe_runner_rc304.py','test_legacy_normalization_rc311.py','test_audit_rc311.py','test_unified_projection_rc312.py','test_audit_rc312.py'])
PY.extend(['test_annual_close_rc313.py','test_chart_import_rc313.py','test_delegations_rc314.py','test_external_batches_rc315.py','test_pilot_reconciliation_rc316.py','test_vat_reconciliation_rc317.py','test_year_end_operations_rc318.py','test_vat_timing_rc319.py','test_reception_v3_rc319.py'])
PY.extend(['test_advanced_finance_rc320.py','test_pilot_repository_rc321b.py','test_journal_analytic_rc321d.py','test_analytic_budget_rc321e.py','test_budget_projection_rc321f.py','test_unified_read_rc321g.py','test_cutover_readiness_rc321h.py','test_opening_continuity_rc322a.py','test_funding_table_rc322b.py'])
PY.extend(['test_etic_review_rc322c.py','test_partial_disposal_rc322d.py','test_adjustment_review_rc322e.py','test_adjustment_lock_rc322e.py','test_framework_readiness_rc322f.py','test_fiscal_reference_rc323a.py'])
PY.extend(['test_vat_declaration_review_rc323b.py','test_income_tax_review_rc323c.py','test_withholding_review_rc323d.py','test_tax_calendar_rc323e.py','test_fiscal_risk_rc323f.py','test_financial_quality_rc324a.py','test_financial_diagnostic_rc324b.py','test_financial_scoring_rc324c.py','test_valuation_review_rc324d.py'])
PY.extend(['test_group_scope_rc324e.py','test_direction_cockpit_rc324f.py','test_access_matrix_rc325a.py',
           'test_cloud_config_rc325a.py','test_cloud_vault_rc325a.py','test_cloud_backup_rc325a.py',
           'test_cloud_projection_rc325a.py','test_cloud_journal_rc325a.py','test_sage_supervision_cloud5.py',
           'test_cloud7_architecture.py','test_cloud8_recipe.py','test_workflow_cloud10.py','test_reception_v4rc14.py','test_migration_preservation_v4rc15.py','test_import_followup_v4rc16.py','test_integrations_v4rc17.py','test_advanced_import_v4rc18.py','test_security_admin_v4rc19.py','test_final_reception_v4rc20.py','test_import_projection_v4rc21.py','test_scan_transcription_v4rc22.py','test_treasury_projection_v4rc22.py','test_analysis_projection_v4rc22.py','test_financial_projection_v4rc22.py','test_commercial_projection_v4rc22.py','test_governance_projection_v4rc22.py','test_property_projection_v4rc22.py','test_reporting_projection_v4rc22.py','test_accounting_projection_v4rc22.py','test_reference_migration_v4rc22.py','test_mission_projection_v4rc22.py','test_identity_migration_v4rc22.py','test_document_migration_v4rc22.py','test_review_migration_v4rc22.py','test_accounting_cutover_preflight_v4rc22.py','test_intercompany_migration_v4rc22.py','test_report_snapshot_migration_v4rc22.py','test_normalized_journal_rehearsal_v4rc22.py','test_analysis_basis_rehearsal_v4rc22.py','test_combined_transaction_rehearsal_v4rc22.py','test_global_transaction_rehearsal_v4rc22.py','test_federated_transaction_rehearsal_v4rc22.py'])
PRIVATE_PY=['test_mpi_relations_rc24.py','test_mpi_server_rc23.py']
PRIVATE_UI=['smoke_mpi_rc23.py','smoke_relations_rc24.py']
if sys.platform.startswith('linux'):PY.extend(['test_backup_job_rc303.py','test_cloud6_deployment.py','test_private_host_v4rc13.py','test_b2_backup_recipe.py','test_prepare_private_recipe_v51.py','test_v51_private_recipe_runner.py','test_v51_host_preflight.py','test_registry_setup_v51.py']) # Linux-only recipes
UI=['smoke_browser.py','smoke_missions.py','smoke_studio.py','smoke_studio_shared.py','smoke_shared_browser_inprocess.py','smoke_records_browser.py','smoke_financial.py','smoke_bank.py','smoke_planning.py','smoke_reporting.py','smoke_review.py','smoke_vault.py','smoke_financial_server.py','smoke_operations.py','smoke_permissions.py','smoke_read_access_rc6.py','smoke_business_integration_rc7.py','smoke_team_work_rc8.py','smoke_customization_rc9.py','smoke_sage_intake_rc11.py','smoke_sage_distribution_v4.py','smoke_import_center_v4rc2.py','smoke_import_followup_v4rc16.py','smoke_commercial_import_v4rc3.py','smoke_matching_v4rc4.py','smoke_asset_import_v4rc5.py','smoke_vat_register_v4rc6.py','smoke_source_formats_v4rc7.py','smoke_operational_bi_v4rc8.py','smoke_project_config_v4rc9.py','smoke_statement_builder_rc15.py','smoke_business_cycle_rc16.py','smoke_financial_automation_rc17.py','smoke_bi_portfolio_rc18.py','smoke_real_estate_rc19.py','smoke_accounting_ledger_rc22.py','smoke_release_rc25.py','smoke_release_rc26.py','smoke_ledger_projection_rc26.py','smoke_accounting_proposals_rc271.py','smoke_accounting_reference_rc272.py','smoke_asset_register_rc273.py','smoke_closing_review_rc274.py','smoke_closing_operations_rc275.py','smoke_sage_exchange_rc281.py','smoke_sage_sync_v4rc12.py','smoke_cycle_trace_rc282.py','smoke_external_adapter_rc283.py','smoke_financial_analysis_rc291.py','smoke_fpa_review_rc292.py','smoke_group_review_rc293.py','smoke_management_reporting_rc294.py','smoke_workflow_builder_rc302.py','smoke_migration_rc311.py','smoke_unified_projection_rc312.py']
UI.extend(['smoke_accounting_general_rc313.py','smoke_delegations_rc314.py','smoke_external_batches_rc315.py','smoke_vat_reconciliation_rc317.py','smoke_year_end_operations_rc318.py','smoke_vat_timing_rc319.py'])
UI.extend(['smoke_advanced_finance_rc320.py','smoke_journal_analytic_rc321d.py','smoke_analytic_budget_rc321e.py','smoke_opening_continuity_rc322a.py','smoke_funding_table_rc322b.py'])
UI.extend(['smoke_etic_review_rc322c.py','smoke_partial_disposal_rc322d.py','smoke_adjustment_review_rc322e.py','smoke_framework_readiness_rc322f.py','smoke_fiscal_reference_rc323a.py'])
UI.extend(['smoke_vat_declaration_review_rc323b.py','smoke_income_tax_review_rc323c.py','smoke_withholding_review_rc323d.py','smoke_tax_calendar_rc323e.py','smoke_fiscal_risk_rc323f.py','smoke_financial_quality_rc324a.py','smoke_financial_diagnostic_rc324b.py','smoke_financial_scoring_rc324c.py','smoke_valuation_review_rc324d.py'])
UI.extend(['smoke_group_scope_rc324e.py','smoke_direction_cockpit_rc324f.py','smoke_access_matrix_rc325a.py','smoke_sage_supervision_cloud5.py','smoke_advanced_import_v4rc18.py','smoke_security_admin_v4rc19.py','smoke_scan_transcription_v4rc22.py'])
PY.append('test_grid_structure_v4rc22.py')
UI.append('smoke_grid_structure_v4rc22.py')
PY.append('test_grid_analysis_v4rc22.py')
UI.append('smoke_grid_analysis_v4rc22.py')
PY.append('test_grid_reconciliation_v4rc22.py')
UI.append('smoke_grid_reconciliation_v4rc22.py')
PY.append('test_remote_grid_v4rc22.py')
UI.append('smoke_remote_grid_v4rc22.py')
PY.append('test_remote_grid_typed_v4rc22.py')
UI.append('smoke_remote_grid_typed_v4rc22.py')
PY.append('test_grid_preferences_v4rc22.py')
PY.extend(['test_catalog_reconciliation_v4rc22.py','test_preference_identity_preflight_v4rc22.py'])
PY.extend(['test_v5_preflight.py','test_normalized_preferences_v5alpha.py','test_normalized_references_v5alpha.py','test_normalized_commercial_references_v5alpha.py'])
PY.extend(['test_normalized_accounting_setup_v5alpha.py','test_normalized_chart_batch_v5alpha.py','test_normalized_accounting_approval_v5alpha.py'])
PY.append('test_normalized_numbered_journal_v5alpha.py')
PY.append('test_normalized_ledger_report_v5alpha.py')
PY.extend(['test_normalized_reversal_v5alpha.py','test_normalized_matching_v5alpha.py'])
PY.append('test_normalized_bank_reconciliation_v5alpha.py')
PY.append('test_normalized_closing_v5alpha.py')
PY.append('test_normalized_opening_v5alpha.py')
PY.append('test_normalized_bank_continuity_v5alpha.py')
PY.append('test_normalized_statements_v5alpha.py')
PY.append('test_normalized_result_v5alpha.py')
PY.append('test_normalized_funding_v5alpha.py')
PY.extend(['test_normalized_etic_v5alpha.py','test_patrimoine_v5rc01.py','test_financial_package_v5rc01.py'])
UI.append('smoke_grid_preferences_v4rc22.py')
# RC02.1: cumulative structure audit and replay-verified local annual viewer.
PY.extend(['test_v5_rc02_audit.py','test_v5_financial_view.py'])
UI.append('smoke_v5_financial_view.py')
# RC02.2: field-level normalized form contract and evidence import.
PY.append('test_v5_form_contract.py')
PY.append('test_v5_form_readiness.py')
# RC02.3--RC06.5: cumulative neutral tests must actually run in CI.
# Physical variants remain separately gated by the PostgreSQL orchestrator.
V5_PY=[
 'test_accounting_center_rc041.py',
 'test_backup_rc065.py',
 'test_commercial_center_rc042.py',
 'test_finance_center_rc044.py',
 'test_form_center_rc04.py',
 'test_form_register_v51.py',
 'test_integration_center_rc055.py',
 'test_management_center_rc043.py',
 'test_market_certificate_rc073.py',
 'test_market_workflow_rc073.py',
 'test_market_pg_adapter_rc073.py',
 'test_migration_map_rc061.py',
 'test_normalized_advance_continuity_rc029.py',
 'test_normalized_advance_workflow_rc028.py',
 'test_normalized_auxiliary_reconciliation_rc027.py',
 'test_normalized_budget_actual_rc029.py',
 'test_normalized_commercial_allocations_rc026.py',
 'test_normalized_commercial_drafts_rc024.py',
 'test_normalized_commercial_proposals_rc023.py',
 'test_normalized_commercial_workflow_rc025.py',
 'test_normalized_cost_price_rc031.py',
 'test_normalized_finance_chain_rc053.py',
 'test_normalized_fpa_rc034.py',
 'test_normalized_inventory_margin_rc033.py',
 'test_normalized_pg_adapter_rc054.py',
 'test_normalized_project_chain_rc051.py',
 'test_normalized_project_cost_rc03.py',
 'test_normalized_project_forecast_rc032.py',
 'test_normalized_trade_chain_rc052.py',
 'test_readback_rc064.py',
 'test_recipe_rc064.py',
 'test_special_paths_rc063.py',
 'test_transfer_plan_rc062.py',
 'test_workbench_rc045.py',
 'test_governance_center_v51.py',
 'test_operations_center_v51.py',
 'test_reporting_center_v51.py',
 'test_analysis_data_center_v51.py',
]
V5_UI=[
 'smoke_accounting_center_rc041.py',
 'smoke_commercial_center_rc042.py',
 'smoke_finance_center_rc044.py',
 'smoke_form_center_rc04.py',
 'smoke_integration_center_rc055.py',
 'smoke_management_center_rc043.py',
 'smoke_migration_map_rc061.py',
 'smoke_workbench_rc045.py',
 'smoke_governance_center_v51.py',
 'smoke_operations_center_v51.py',
 'smoke_reporting_center_v51.py',
 'smoke_analysis_data_center_v51.py',
]
# V5 budget additions must run from the extracted release, not only checkout.
# unittest discovery provides the same import context as the targeted CI steps.
V5_UNITTEST=[
 'test_vault_independent_recovery_v5.py',
    'test_budget_monthly_workbook_v5.py',
 'test_budget_commitment_reconciliation_v5.py',
 'test_group_budget_history_v5.py',
 'test_budget_commitments_v5.py',
 'test_market_commitment_evidence_v5.py',
 'test_market_detail_design_v5.py',
 'test_pilot_budget_exports_v5.py',
 'test_pilot_cash_forecast_v5.py',
 'test_pilot_cost_price_v5.py',
 'test_pilot_project_forecast_v5.py',
 'test_sage_reference_plans_v5.py',
]
V5_PYTEST=['test_budget_dossier_contract.py','test_budget_import_http_excel.py']
V5_PY.extend(V5_PYTEST)
V5_PY.extend(V5_UNITTEST+['test_budget_monthly_import_v5.py','test_budget_actual_after_approval_v5.py','test_sage_incremental_commit_v5.py','test_market_draft_pilot_v5.py','test_group_budget_v5.py','test_group_budget_schema_v5.py'])
V5_BROWSER_TESTS=['test_market_editor_browser_v5.py','test_budget_approval_browser_v5.py','test_budget_outlook_browser_v51.py','test_cost_price_forecast_browser_v5.py','test_group_budget_browser_v5.py','test_sage_incremental_browser_v5.py','test_allocation_correction_browser_v5.py']
PY.extend(V5_PY)
PY.append("test_engineering_boundaries_v51.py")
PY.append("test_web_routes_v51.py")
PY.extend(["test_assignment_v51.py","test_release_guards_v51.py"])
PY.append("test_provider_boundaries_v51.py")
PY.append("test_accounting_boundaries_v51.py")
PY.append("test_treasury_tax_boundaries_v51.py")
PY.append("test_finance_boundaries_v51.py")
PY.append("test_operations_boundaries_v51.py")
PY.append("test_identity_boundaries_v51.py")
PY.append("test_governance_boundaries_v51.py")
PY.append("test_frontend_feature_sources_v51.py")
PY.extend(["test_frontend_consumer_inventory_v51.py","test_sql_kit_inventory_v51.py","test_sql_cumulative_v51.py","test_v51_cloud4_history.py"])
PY.append("test_verify_budget_bi.py")
PY.append("test_sage_ten_digit_roundtrip_v51.py")
PY.append("test_sage_reconciliation_v51.py")
UI.append("smoke_frontend_feature_sources_v51.py")
UI.extend(V5_UI+V5_BROWSER_TESTS)

def python_command(f):
 if f in V5_PYTEST:return [sys.executable,'-m','pytest','-q','-p','no:cacheprovider','tests/'+f]
 if f in V5_UNITTEST:return [sys.executable,'-m','unittest','discover','-s','tests','-p',f]
 return [sys.executable,'tests/'+f]

def run_one(item,timeout):
 cmd,f=item;start=time.monotonic()
 # Fail safely even if a script accidentally falls back to configured storage.
 env=clean_environment(os.environ)
 with tempfile.TemporaryDirectory(prefix='diavifin-recipe-') as td:
  d=Path(td);env.update(DIAVIFIN_RECIPE_NO_DOTENV='1',DIAVIFIN_CLOUD_MIRROR='0',DIAVIFIN_DATABASE_URL='sqlite:///'+(d/'synthetic.sqlite3').as_posix(),DIAVIFIN_ARCHIVE_KEY_FILE=str(d/'archive.key'),DIAVIFIN_BACKUP_KEY_FILE=str(d/'backup.key'))
  try:
   proc=subprocess.Popen(cmd,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,start_new_session=(os.name=='posix'))
   try:
    log,_=proc.communicate(timeout=timeout);status='passed' if proc.returncode==0 else 'failed'
   except subprocess.TimeoutExpired:
    if os.name=='posix':os.killpg(proc.pid,signal.SIGKILL)
    else:proc.kill()
    log,_=proc.communicate();status='timeout'
  except OSError as e:status='unavailable';log=type(e).__name__
 return {'script':f,'status':status,'seconds':round(time.monotonic()-start,2),'explicit_skips':[x.strip()[:240] for x in log.splitlines() if x.strip().startswith('SKIP')]},log

def main():
 if not __debug__:raise RuntimeError('Run without Python optimization: test assertions are required')
 p=argparse.ArgumentParser();p.add_argument('--browser',action='store_true');p.add_argument('--browser-only',action='store_true',help='Run the browser suite without repeating local scripts');p.add_argument('--only',action='append',default=[],help='Run named scripts only; partial evidence, never full acceptance');p.add_argument('--network-browser',action='store_true',help='Also run real loopback Chromium navigation; requires a permitted target host');p.add_argument('--public-recipe',action='store_true',help='Neutral CI only; historical workbook not certified');p.add_argument('--private-mpi',action='store_true',help='Explicit opt-in to isolated private MPI fixture tests; never use public CI');p.add_argument('--timeout',type=int,default=120);p.add_argument('--jobs',type=int,default=1);p.add_argument('--report',type=Path);a=p.parse_args()
 if not 1<=a.jobs<=4 or not 10<=a.timeout<=600:p.error('jobs 1..4, timeout 10..600 seconds')
 if a.browser_only:a.browser=True
 if a.browser and a.jobs!=1:p.error('Browser suite writes screenshots; use --jobs 1')
 if a.network_browser and not a.browser:p.error('--network-browser requires --browser')
 if a.public_recipe and a.private_mpi:p.error('Public recipe cannot include private MPI')
 if a.private_mpi and not (ROOT/'private'/'mpi_workspace.json').is_file():p.error('Private MPI fixture unavailable')
 if a.report and a.report.exists():p.error('Report already exists; choose a new file')
 py=[('test_public_recipe_rc072.py' if f=='test_patrimoine_v5rc01.py' else f) for f in PY] if a.public_recipe else PY
 tests=[(['node','tests/'+f],f) for f in JS]+[(python_command(f),f) for f in py+(PRIVATE_PY if a.private_mpi else [])+(UI if a.browser else [])+(PRIVATE_UI if a.browser and a.private_mpi else [])+(['smoke_shared_browser.py'] if a.network_browser else [])];results=[]
 if a.browser_only:tests=[item for item in tests if item[1] in UI+PRIVATE_UI+['smoke_shared_browser.py']]
 if a.only:
  if len(set(a.only))!=len(a.only) or not set(a.only)<={f for _,f in tests}:p.error('Unknown or repeated script selection')
  tests=[item for item in tests if item[1] in a.only]
 with ThreadPoolExecutor(max_workers=a.jobs) as pool:
  for item,log in pool.map(lambda t:run_one(t,a.timeout),tests):
   results.append(item);print(item['status'].upper(),item['script'],item['seconds'],'s',flush=True)
   if item['status']!='passed':print(log[-8000:],flush=True)
 manifest=ROOT/'SHA256SUMS.txt'
 report={'scope':'isolated_partial_recipe' if a.only else ('isolated_browser_recipe' if a.browser_only else 'isolated_local_recipe'),'private_mpi_included':a.private_mpi,'browser_included':a.browser,'network_browser_included':a.network_browser,'explicit_skip_count':sum(len(r['explicit_skips']) for r in results),'linux_backup_recipe_included':sys.platform.startswith('linux'),'version':RECIPE_VERSION,'build':RELEASE,'finished_utc':datetime.now(timezone.utc).isoformat(),'manifest_sha256':hashlib.sha256(manifest.read_bytes()).hexdigest() if manifest.is_file() else None,'passed':sum(r['status']=='passed' for r in results),'total':len(results),'results':results,'postgresql_executed':False,'production_authorized':False}
 if a.public_recipe:
  report['scope']='isolated_public_partial_recipe' if a.only else ('isolated_public_browser_recipe' if a.browser_only else 'isolated_public_local_recipe')
  report['historical_register_verified']=False
  report['excluded_full_release_checks']=['test_patrimoine_v5rc01.py']
 print(f"\n{report['passed']}/{report['total']} scripts completed successfully.",flush=True)
 if a.report:
  with a.report.open('x',encoding='utf-8') as f:json.dump(report,f,ensure_ascii=False,indent=2);f.write('\n')
 return report['passed']!=report['total']
if __name__=='__main__':raise SystemExit(main())

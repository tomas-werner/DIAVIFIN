"""Build a source-only, checked release archive; never include live storage.
Call with --check-only to validate required files before a recipe.
"""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import argparse,hashlib
ROOT=Path(__file__).resolve().parents[1]
# The root guide is the only Markdown asset in both distributions.
ROOT_NAMES={'compose.rc301.yaml', 'README.md', 'DIAVIFIN.html', 'build.py', 'run_recipe.py',
    'compose.recipe.yaml', 'compose.transfer.rc14.yaml', '.gitignore'}
DIRS={'backend','frontend','database','docs','deployment','tests','tools','integrations','.github'}
EXTS={'.py','.js','.cjs','.css','.html','.sql','.png','.pq','.yml','.yaml','.example','.json'}
REQUIRED={'README.md', 'backend/server.py','backend/collaboration.py','backend/schema_guard.py','backend/financial_runner.cjs','frontend/financial_engine.js','frontend/reporting_engine.js','frontend/formula_engine.js','frontend/catalog.json','frontend/index.template.html','DIAVIFIN.html','database/DIAVIFIN_database.sql','database/pilot_schema_RC12.sql','database/migrations/016_normalized_integrity_RC12.sql','database/RC12_integrity_test.sql','database/recipe_pilot_rc12.sh','database/RC13_projection_rls.sql','database/recipe_projection_rc13.sh','backend/normalized_read.py','frontend/normalized.html','tests/test_projection_rc13.py','backend/requirements.txt','backend/requirements-postgres.txt','tests/test_schema_rc12.py','tools/audit_schema.py','tools/package_release.py','run_recipe.py','.github/workflows/recipe.yml','backend/pilot_transfer.py','tests/test_pilot_transfer_rc14.py','database/recipe_pilot_transfer_rc14.sh','database/RC14_pilot_runtime_grants.sql','backend/postgres_readiness.py','compose.transfer.rc14.yaml'}
REQUIRED.update({'backend/statement_builder.py','frontend/statement_builder.html','tests/test_statement_builder_rc15.py','tests/smoke_statement_builder_rc15.py'})
REQUIRED.update({"backend/business_cycle.py","frontend/business_cycle.html","tests/test_business_cycle_rc16.py","tests/smoke_business_cycle_rc16.py"})
REQUIRED.update({'backend/financial_automation.py','frontend/financial_automation.html','tests/test_financial_automation_rc17.py','tests/smoke_financial_automation_rc17.py','tests/test_server_entrypoint_rc17.py'})
REQUIRED.update({'backend/bi_portfolio.py','frontend/bi_portfolio.html','integrations/powerbi/Portfolio_KPI.pq','tests/test_bi_portfolio_rc18.py','tests/smoke_bi_portfolio_rc18.py'})
REQUIRED.update({'backend/real_estate.py','frontend/real_estate.html','tests/test_real_estate_rc19.py','tests/smoke_real_estate_rc19.py','integrations/powerbi/RealEstate_Advances.pq','integrations/powerbi/RealEstate_Payments.pq'})
REQUIRED.update({'backend/commissioning.py', 'backend/recovery_drill.py', 'tools/verify_release.py',
    'tests/test_commissioning_rc20.py', 'tests/test_recovery_drill_rc20.py'})
REQUIRED.update({'tests/test_commercial_projection_rc21.py', 'database/recipe_commercial_rc21.sh'})
REQUIRED.update({'backend/accounting_ledger.py', 'frontend/accounting_ledger.html',
    'tests/test_accounting_ledger_rc22.py', 'tests/smoke_accounting_ledger_rc22.py'})
REQUIRED.update({'database/migrations/017_accounting_relations_RC24.sql',
    'database/RC24_accounting_relations_test.sql', 'tools/prepare_mpi_sql_rc24.py',
    'tests/test_mpi_relations_rc24.py', 'tests/smoke_relations_rc24.py'})
REQUIRED.update({'database/migrations/018_sage_security_RC25.sql', 'tests/test_sage_security_rc25.py',
    'database/recipe_sage_rc25.sh', 'tests/smoke_release_rc25.py'})
REQUIRED.update({'backend/ledger_bridge.py', 'frontend/ledger_projection.html',
    'database/migrations/019_ledger_bridge_RC26.sql', 'database/recipe_ledger_rc26.sh',
    'tests/test_ledger_bridge_rc26.py', 'tests/smoke_release_rc26.py',
    'tests/smoke_ledger_projection_rc26.py'})
REQUIRED.update({'database/migrations/020_integrity_RC261.sql', 'database/RC261_integrity_test.sql',
    'tests/test_integrity_concurrency_rc261.py', 'tests/test_integrity_rc261_static.py'})
REQUIRED.update({'database/migrations/021_business_relations_RC262.sql',
    'tests/test_business_relations_rc262.py', 'tests/test_business_relations_postgres_rc262.py'})
REQUIRED.update({'backend/accounting_proposals.py', 'frontend/accounting_proposals.html',
    'frontend/rc271_proposals.js', 'tests/test_accounting_proposals_rc271.py',
    'tests/smoke_accounting_proposals_rc271.py'})
REQUIRED.update({'backend/accounting_reference.py', 'frontend/accounting_reference.html',
    'frontend/rc272_reference.js', 'tests/test_accounting_reference_rc272.py',
    'tests/smoke_accounting_reference_rc272.py', 'docs/TEST_RESULTS_RC272.json'})
REQUIRED.update({'backend/asset_register.py', 'frontend/asset_register.html', 'frontend/rc273_assets.js',
    'tests/test_asset_register_rc273.py', 'tests/smoke_asset_register_rc273.py',
    'docs/TEST_RESULTS_RC273.json'})
REQUIRED.update({'backend/closing_review.py', 'frontend/closing_review.html', 'frontend/rc274_closing.js',
    'tests/test_closing_review_rc274.py', 'tests/smoke_closing_review_rc274.py',
    'docs/TEST_RESULTS_RC274.json'})
REQUIRED.update({'backend/closing_operations.py', 'frontend/closing_operations.html',
    'frontend/rc275_closing_ops.js', 'tests/test_closing_operations_rc275.py',
    'tests/smoke_closing_operations_rc275.py', 'docs/TEST_RESULTS_RC275.json'})
REQUIRED.update({'backend/sage_exchange.py', 'frontend/sage_exchange.html', 'frontend/rc281_exchange.js',
    'tests/test_sage_exchange_rc281.py', 'tests/smoke_sage_exchange_rc281.py',
    'docs/TEST_RESULTS_RC281.json'})
REQUIRED.update({'backend/cycle_trace.py', 'frontend/cycle_trace.html', 'frontend/rc282_cycle.js',
    'tests/test_cycle_trace_rc282.py', 'tests/smoke_cycle_trace_rc282.py', 'docs/TEST_RESULTS_RC282.json'})
REQUIRED.update({'backend/external_adapter.py', 'frontend/external_adapter.html',
    'frontend/rc283_adapter.js', 'tests/test_external_adapter_rc283.py',
    'tests/smoke_external_adapter_rc283.py', 'docs/TEST_RESULTS_RC283.json',
    'integrations/external/example_event.json'})
REQUIRED.update({'backend/financial_analysis.py', 'frontend/financial_analysis.html',
    'frontend/rc291_analysis.js', 'tests/test_financial_analysis_rc291.py',
    'tests/smoke_financial_analysis_rc291.py', 'docs/TEST_RESULTS_RC291.json'})
REQUIRED.update({'backend/fpa_review.py', 'frontend/fpa_review.html', 'tests/test_fpa_review_rc292.py',
    'tests/smoke_fpa_review_rc292.py', 'docs/TEST_RESULTS_RC292.json'})
REQUIRED.update({'backend/group_review.py', 'frontend/group_review.html', 'tests/test_group_review_rc293.py',
    'tests/smoke_group_review_rc293.py', 'docs/TEST_RESULTS_RC293.json'})
REQUIRED.update({'backend/management_reporting.py', 'frontend/management_reporting.html',
    'tests/test_management_reporting_rc294.py', 'tests/smoke_management_reporting_rc294.py',
    'docs/TEST_RESULTS_RC294.json', 'integrations/powerbi/Management_Dataset.pq'})
REQUIRED.update({'compose.rc301.yaml', 'tools/recipe_postgres_rc301.py', 'database/RC301_catalog_audit.sql',
    'tests/test_postgres_orchestrator_rc301.py', 'docs/TEST_RESULTS_RC301.json',
    'docs/POSTGRES_STATUS_RC301.json', '.github/workflows/postgres-rc301.yml'})
EXCLUDED={'__pycache__','.venv','venv','node_modules','data','private','secrets','uploads','backups','.git','.pytest_cache','.neon'}
REQUIRED.update({'backend/workflow_builder.py', 'frontend/workflow_builder.html',
    'tests/test_workflow_builder_rc302.py', 'database/pilot_schema_RC302.sql',
    'docs/TEST_RESULTS_RC302.json', 'docs/POSTGRES_STATUS_RC302.json',
    'tests/smoke_workflow_builder_rc302.py'})

REQUIRED.update({'backend/backup_job.py', 'tests/test_backup_job_rc303.py', 'tests/test_load_rc303.py',
    'database/RC303_performance_readonly.sql', 'deployment/diavifin-backup.recipe.service.example',
    'deployment/diavifin-backup.recipe.timer.example', 'docs/TEST_RESULTS_RC303.json',
    'docs/POSTGRES_STATUS_RC303.json'})

REQUIRED.update({'docs/RC304_ECARTS.json', 'docs/AUDIT_RC304.json', 'docs/TEST_RESULTS_RC304.json',
    'docs/POSTGRES_STATUS_RC304.json', 'tools/audit_rc304.py', 'tests/test_audit_rc304.py',
    'tests/test_recipe_runner_rc304.py'})

REQUIRED.update({'docs/RC311_ECARTS.json', 'docs/AUDIT_RC311.json', 'docs/TEST_RESULTS_RC311.json',
    'docs/POSTGRES_STATUS_RC311.json', 'backend/legacy_normalization.py',
    'database/migrations/022_legacy_normalization_RC311.sql', 'tools/audit_rc311.py',
    'tests/test_legacy_normalization_rc311.py', 'tests/test_audit_rc311.py',
    'tests/smoke_migration_rc311.py'})

REQUIRED.update({'docs/RC312_ECARTS.json', 'docs/AUDIT_RC312.json', 'docs/TEST_RESULTS_RC312.json',
    'docs/POSTGRES_STATUS_RC312.json', 'backend/unified_projection.py', 'database/RC312_unified_audit.sql',
    'tools/audit_rc312.py', 'tests/test_unified_projection_rc312.py', 'tests/test_audit_rc312.py',
    'tests/smoke_unified_projection_rc312.py'})

REQUIRED.update({'docs/RC313_ECARTS.json', 'docs/AUDIT_RC313.json', 'docs/TEST_RESULTS_RC313.json',
    'docs/POSTGRES_STATUS_RC313.json', 'backend/accounting_frameworks.py', 'backend/annual_close.py',
    'backend/chart_import.py', 'frontend/annual_close.html', 'tests/test_annual_close_rc313.py',
    'tests/test_chart_import_rc313.py', 'tests/smoke_accounting_general_rc313.py'})

REQUIRED.update({'docs/RC314_ECARTS.json', 'docs/AUDIT_RC314.json', 'docs/TEST_RESULTS_RC314.json',
    'docs/POSTGRES_STATUS_RC314.json', 'tests/test_delegations_rc314.py', 'tests/smoke_delegations_rc314.py'})

REQUIRED.update({'docs/RC315_ECARTS.json', 'docs/AUDIT_RC315.json', 'docs/TEST_RESULTS_RC315.json',
    'docs/POSTGRES_STATUS_RC315.json', 'tests/test_external_batches_rc315.py',
    'tests/smoke_external_batches_rc315.py', 'integrations/neutral/external_batch.example.json'})

REQUIRED.update({'docs/RC316_ECARTS.json', 'docs/AUDIT_RC316.json', 'docs/TEST_RESULTS_RC316.json',
    'docs/POSTGRES_STATUS_RC316.json', 'backend/pilot_reconciliation.py',
    'tests/test_pilot_reconciliation_rc316.py'})

REQUIRED.update({'docs/RC317_ECARTS.json', 'docs/AUDIT_RC317.json', 'docs/TEST_RESULTS_RC317.json',
    'docs/POSTGRES_STATUS_RC317.json', 'backend/vat_reconciliation.py',
    'tests/test_vat_reconciliation_rc317.py', 'tests/smoke_vat_reconciliation_rc317.py'})

REQUIRED.update({'docs/RC318_ECARTS.json', 'docs/AUDIT_RC318.json', 'docs/TEST_RESULTS_RC318.json',
    'docs/POSTGRES_STATUS_RC318.json', 'backend/year_end_operations.py', 'frontend/year_end_operations.html',
    'tests/test_year_end_operations_rc318.py', 'tests/smoke_year_end_operations_rc318.py'})

REQUIRED.update({'docs/RC319_ECARTS.json', 'docs/AUDIT_RC319.json', 'docs/TEST_RESULTS_RC319.json',
    'docs/POSTGRES_STATUS_RC319.json', 'backend/vat_timing.py', 'tools/reception_v3.py',
    'tests/test_vat_timing_rc319.py', 'tests/smoke_vat_timing_rc319.py', 'tests/test_reception_v3_rc319.py'})

REQUIRED.update({'docs/RC320_ECARTS.json', 'docs/AUDIT_RC320.json', 'docs/TEST_RESULTS_RC320.json',
    'docs/POSTGRES_STATUS_RC320.json', 'backend/advanced_finance.py', 'tests/test_advanced_finance_rc320.py',
    'tests/smoke_advanced_finance_rc320.py'})

REQUIRED.update({'backend/projection_reconciliation.py', 'database/RC321_reconciliation_audit.sql',
    'docs/RC321_ECARTS.json', 'docs/AUDIT_RC321.json', 'docs/TEST_RESULTS_RC321.json',
    'docs/POSTGRES_STATUS_RC321.json'})

REQUIRED.update({'backend/pilot_repository.py', 'database/RC321B_pilot_head_audit.sql',
    'tests/test_pilot_repository_rc321b.py', 'docs/RC321B_ECARTS.json', 'docs/AUDIT_RC321B.json',
    'docs/TEST_RESULTS_RC321B.json', 'docs/POSTGRES_STATUS_RC321B.json'})

REQUIRED.update({'backend/analytic_projection.py', 'database/RC321C_analytic_audit.sql',
    'docs/RC321C_ECARTS.json', 'docs/AUDIT_RC321C.json', 'docs/TEST_RESULTS_RC321C.json',
    'docs/POSTGRES_STATUS_RC321C.json'})

REQUIRED.update({'database/migrations/023_journal_analytic_RC321D.sql',
    'database/RC321D_journal_analytic_audit.sql', 'tests/test_journal_analytic_rc321d.py',
    'tests/smoke_journal_analytic_rc321d.py', 'docs/RC321D_ECARTS.json', 'docs/AUDIT_RC321D.json',
    'docs/TEST_RESULTS_RC321D.json', 'docs/POSTGRES_STATUS_RC321D.json'})

REQUIRED.update({'backend/analytic_budget.py', 'frontend/analytic_budget.html',
    'integrations/powerbi/Analytic_Budget.pq', 'database/migrations/024_budget_grain_RC321E.sql',
    'database/RC321E_budget_grain_test.sql', 'tests/test_analytic_budget_rc321e.py',
    'tests/smoke_analytic_budget_rc321e.py', 'docs/RC321E_ECARTS.json', 'docs/AUDIT_RC321E.json',
    'docs/TEST_RESULTS_RC321E.json', 'docs/POSTGRES_STATUS_RC321E.json'})

REQUIRED.update({'backend/budget_projection.py', 'database/RC321F_budget_projection_audit.sql',
    'tests/test_budget_projection_rc321f.py', 'docs/RC321F_ECARTS.json', 'docs/AUDIT_RC321F.json',
    'docs/TEST_RESULTS_RC321F.json', 'docs/POSTGRES_STATUS_RC321F.json'})

REQUIRED.update({'backend/unified_read.py', 'tests/test_unified_read_rc321g.py', 'docs/RC321G_ECARTS.json',
    'docs/AUDIT_RC321G.json', 'docs/TEST_RESULTS_RC321G.json', 'docs/POSTGRES_STATUS_RC321G.json'})

REQUIRED.update({'backend/cutover_readiness.py', 'tests/test_cutover_readiness_rc321h.py',
    'docs/RC321H_ECARTS.json', 'docs/AUDIT_RC321H.json', 'docs/TEST_RESULTS_RC321H.json',
    'docs/POSTGRES_STATUS_RC321H.json'})

REQUIRED.update({'backend/opening_continuity.py', 'tests/test_opening_continuity_rc322a.py',
    'tests/smoke_opening_continuity_rc322a.py', 'docs/RC322A_ECARTS.json', 'docs/AUDIT_RC322A.json',
    'docs/TEST_RESULTS_RC322A.json', 'docs/POSTGRES_STATUS_RC322A.json'})

REQUIRED.update({'backend/funding_table.py', 'frontend/funding_table.html',
    'tests/test_funding_table_rc322b.py', 'tests/smoke_funding_table_rc322b.py', 'docs/RC322B_ECARTS.json',
    'docs/AUDIT_RC322B.json', 'docs/TEST_RESULTS_RC322B.json', 'docs/POSTGRES_STATUS_RC322B.json'})

REQUIRED.update({'backend/etic_review.py', 'frontend/etic_review.html', 'tests/test_etic_review_rc322c.py',
    'tests/smoke_etic_review_rc322c.py', 'docs/RC322C_ECARTS.json', 'docs/AUDIT_RC322C.json',
    'docs/TEST_RESULTS_RC322C.json', 'docs/POSTGRES_STATUS_RC322C.json'})

REQUIRED.update({'tests/test_partial_disposal_rc322d.py', 'tests/smoke_partial_disposal_rc322d.py',
    'docs/RC322D_ECARTS.json', 'docs/AUDIT_RC322D.json', 'docs/TEST_RESULTS_RC322D.json',
    'docs/POSTGRES_STATUS_RC322D.json'})

REQUIRED.update({'backend/adjustment_review.py', 'tests/test_adjustment_review_rc322e.py',
    'tests/test_adjustment_lock_rc322e.py', 'tests/smoke_adjustment_review_rc322e.py',
    'docs/RC322E_ECARTS.json', 'docs/AUDIT_RC322E.json', 'docs/TEST_RESULTS_RC322E.json',
    'docs/POSTGRES_STATUS_RC322E.json'})

REQUIRED.update({'backend/framework_readiness.py', 'tests/test_framework_readiness_rc322f.py',
    'tests/smoke_framework_readiness_rc322f.py', 'docs/RC322F_ECARTS.json', 'docs/AUDIT_RC322F.json',
    'docs/TEST_RESULTS_RC322F.json', 'docs/POSTGRES_STATUS_RC322F.json'})
REQUIRED.update({'backend/fiscal_reference.py', 'tests/test_fiscal_reference_rc323a.py',
    'tests/smoke_fiscal_reference_rc323a.py', 'docs/RC323A_ECARTS.json', 'docs/AUDIT_RC323A.json',
    'docs/TEST_RESULTS_RC323A.json', 'docs/POSTGRES_STATUS_RC323A.json'})
REQUIRED.update({'backend/vat_declaration_review.py', 'tests/test_vat_declaration_review_rc323b.py',
    'tests/smoke_vat_declaration_review_rc323b.py', 'docs/RC323B_ECARTS.json', 'docs/AUDIT_RC323B.json',
    'docs/TEST_RESULTS_RC323B.json', 'docs/POSTGRES_STATUS_RC323B.json'})
REQUIRED.update({'backend/income_tax_review.py', 'frontend/income_tax_review.html',
    'tests/test_income_tax_review_rc323c.py', 'tests/smoke_income_tax_review_rc323c.py',
    'docs/RC323C_ECARTS.json', 'docs/AUDIT_RC323C.json', 'docs/TEST_RESULTS_RC323C.json',
    'docs/POSTGRES_STATUS_RC323C.json'})
REQUIRED.update({'backend/withholding_review.py', 'frontend/withholding_review.html',
    'tests/test_withholding_review_rc323d.py', 'tests/smoke_withholding_review_rc323d.py',
    'docs/RC323D_ECARTS.json', 'docs/AUDIT_RC323D.json', 'docs/TEST_RESULTS_RC323D.json',
    'docs/POSTGRES_STATUS_RC323D.json'})
REQUIRED.update({'backend/tax_calendar.py', 'frontend/tax_calendar.html',
    'tests/test_tax_calendar_rc323e.py', 'tests/smoke_tax_calendar_rc323e.py', 'docs/RC323E_ECARTS.json',
    'docs/AUDIT_RC323E.json', 'docs/TEST_RESULTS_RC323E.json', 'docs/POSTGRES_STATUS_RC323E.json'})
REQUIRED.update({'backend/fiscal_risk.py', 'frontend/fiscal_risk.html', 'tests/test_fiscal_risk_rc323f.py',
    'tests/smoke_fiscal_risk_rc323f.py', 'docs/RC323F_ECARTS.json', 'docs/AUDIT_RC323F.json',
    'docs/TEST_RESULTS_RC323F.json', 'docs/POSTGRES_STATUS_RC323F.json'})
REQUIRED.update({'tests/test_financial_quality_rc324a.py', 'tests/smoke_financial_quality_rc324a.py',
    'docs/RC324A_ECARTS.json', 'docs/AUDIT_RC324A.json', 'docs/TEST_RESULTS_RC324A.json',
    'docs/POSTGRES_STATUS_RC324A.json'})
REQUIRED.update({'backend/financial_diagnostic.py', 'frontend/financial_diagnostic.html',
    'tests/test_financial_diagnostic_rc324b.py', 'tests/smoke_financial_diagnostic_rc324b.py',
    'docs/RC324B_ECARTS.json', 'docs/AUDIT_RC324B.json', 'docs/TEST_RESULTS_RC324B.json',
    'docs/POSTGRES_STATUS_RC324B.json'})
REQUIRED.update({'backend/financial_scoring.py', 'frontend/financial_scoring.html',
    'tests/test_financial_scoring_rc324c.py', 'tests/smoke_financial_scoring_rc324c.py',
    'docs/RC324C_ECARTS.json', 'docs/AUDIT_RC324C.json', 'docs/TEST_RESULTS_RC324C.json',
    'docs/POSTGRES_STATUS_RC324C.json'})
REQUIRED.update({'backend/valuation_review.py', 'frontend/valuation_review.html',
    'tests/test_valuation_review_rc324d.py', 'tests/smoke_valuation_review_rc324d.py',
    'docs/RC324D_ECARTS.json', 'docs/AUDIT_RC324D.json', 'docs/TEST_RESULTS_RC324D.json',
    'docs/POSTGRES_STATUS_RC324D.json'})
REQUIRED.update({'backend/group_scope.py', 'tests/test_group_scope_rc324e.py',
    'tests/smoke_group_scope_rc324e.py', 'docs/RC324E_ECARTS.json', 'docs/AUDIT_RC324E.json',
    'docs/TEST_RESULTS_RC324E.json', 'docs/POSTGRES_STATUS_RC324E.json'})
REQUIRED.update({'backend/direction_cockpit.py', 'frontend/direction_cockpit.html',
    'integrations/powerbi/Direction_Cockpit.pq', 'tests/test_direction_cockpit_rc324f.py',
    'tests/smoke_direction_cockpit_rc324f.py', 'docs/RC324F_ECARTS.json', 'docs/AUDIT_RC324F.json',
    'docs/TEST_RESULTS_RC324F.json', 'docs/POSTGRES_STATUS_RC324F.json'})
ROOT_NAMES.update({'.env.example'})
REQUIRED.update({'backend/cloud_backup.py', 'backend/release.py', 'tests/test_cloud_backup_rc325a.py',
    'tests/test_cloud_postgres_rc325a.py', '.github/workflows/cloud2-recipe.yml',
    'docs/CLOUD2_TEST_RESULTS.json'})
REQUIRED.update({'backend/access_matrix.py', 'frontend/access_matrix.html',
    'tests/test_access_matrix_rc325a.py', 'tests/smoke_access_matrix_rc325a.py', 'docs/RC325A_ECARTS.json',
    'docs/AUDIT_RC325A.json', 'docs/TEST_RESULTS_RC325A.json', 'docs/POSTGRES_STATUS_RC325A.json'})
REQUIRED.update({'backend/cloud_projection.py', 'tests/test_cloud_projection_rc325a.py',
    'docs/CLOUD3_TEST_RESULTS.json'})
REQUIRED.update({'backend/cloud_journal.py', 'database/migrations/025_cloud4_transaction_recipe.sql',
    'tests/test_cloud_journal_rc325a.py', 'docs/CLOUD4_TEST_RESULTS.json'})
REQUIRED.update({'backend/sage_supervision.py', 'tests/test_sage_supervision_cloud5.py',
    'tests/smoke_sage_supervision_cloud5.py', 'docs/CLOUD5_TEST_RESULTS.json'})
ROOT_NAMES.update({'Dockerfile.cloud6', '.dockerignore', 'compose.cloud6.yaml'})
REQUIRED.update({'Dockerfile.cloud6', '.dockerignore', 'compose.cloud6.yaml', 'backend/cloud6_host.py',
    'backend/cloud6_preflight.py', 'tests/test_cloud6_deployment.py', 'tests/test_cloud6_postgres.py',
    'docs/CLOUD6_TEST_RESULTS.json', '.github/workflows/cloud6-recipe.yml'})
REQUIRED.update({'tools/audit_cloud7.py', 'tests/test_cloud7_architecture.py',
    'database/migrations/026_cloud7_relation_indexes.sql', 'database/RC_CLOUD7_relation_test.sql',
    'docs/CLOUD7_AUDIT.json', 'docs/CLOUD7_TEST_RESULTS.json', 'docs/CLOUD7_RELATIONS.json'})
REQUIRED.update({'tools/cloud8_recipe.py', 'tests/test_cloud8_recipe.py', 'docs/CLOUD8_TEST_RESULTS.json',
    '.github/workflows/postgres-rc301.yml'})
REQUIRED.update({'docs/CLOUD9_TEST_RESULTS.json', 'backend/ledger_bridge.py',
    'frontend/ledger_projection.html', 'tests/test_ledger_bridge_rc26.py',
    'tests/smoke_ledger_projection_rc26.py'})
REQUIRED.update({'docs/CLOUD10_TEST_RESULTS.json', 'tests/test_workflow_cloud10.py'})
REQUIRED.update({'backend/sage_reconciliation.py', 'tests/test_sage_reconciliation_v51.py'})
REQUIRED.update({'backend/sage_distribution.py', 'tests/test_sage_distribution_v4.py',
    'tests/smoke_sage_distribution_v4.py', 'docs/V4_TEST_RESULTS.json', 'docs/V4_AUDIT.json'})
REQUIRED.update({'backend/import_center.py', 'frontend/import_center.html',
    'tests/test_import_center_v4rc2.py', 'tests/smoke_import_center_v4rc2.py', 'docs/V4_RC2_AUDIT.json',
    'docs/V4_RC2_TEST_RESULTS.json'})
REQUIRED.update({'backend/commercial_import.py', 'tests/test_commercial_import_v4rc3.py',
    'tests/smoke_commercial_import_v4rc3.py', 'docs/V4_RC3_AUDIT.json', 'docs/V4_RC3_TEST_RESULTS.json'})
REQUIRED.update({'backend/matching.py', 'frontend/matching.html', 'tests/test_matching_v4rc4.py',
    'tests/smoke_matching_v4rc4.py', 'docs/V4_RC4_AUDIT.json', 'docs/V4_RC4_TEST_RESULTS.json'})
REQUIRED.update({'backend/asset_import.py', 'tests/test_asset_import_v4rc5.py',
    'tests/smoke_asset_import_v4rc5.py', 'docs/V4_RC5_AUDIT.json', 'docs/V4_RC5_TEST_RESULTS.json'})
REQUIRED.update({'backend/vat_register.py', 'tests/test_vat_register_v4rc6.py',
    'tests/smoke_vat_register_v4rc6.py', 'docs/V4_RC6_AUDIT.json', 'docs/V4_RC6_TEST_RESULTS.json'})
REQUIRED.update({'backend/source_formats.py', 'tests/test_source_formats_v4rc7.py',
    'tests/smoke_source_formats_v4rc7.py', 'docs/V4_RC7_AUDIT.json', 'docs/V4_RC7_TEST_RESULTS.json'})
ROOT_NAMES.update({'.env.neon.example'})
REQUIRED.update({'backend/operational_bi.py', 'frontend/operational_bi.html',
    'integrations/powerbi/Operational_Dataset.pq', 'tests/test_operational_bi_v4rc8.py',
    'tests/smoke_operational_bi_v4rc8.py', 'docs/V4_RC8_AUDIT.json', 'docs/V4_RC8_TEST_RESULTS.json'})
REQUIRED.update({'.env.example', '.env.neon.example', 'backend/project_config.py',
    'backend/configure_env.py', 'frontend/runtime-config.js', 'CONFIGURE_WINDOWS.bat', 'CONFIGURE_LINUX.sh',
    'CHECK_CONFIG_WINDOWS.bat', 'tests/test_project_config_v4rc9.py', 'tests/smoke_project_config_v4rc9.py',
    'docs/V4_RC9_AUDIT.json', 'docs/V4_RC9_TEST_RESULTS.json'})
REQUIRED.update({'backend/db_runtime.py', 'tests/test_db_runtime_v4rc10.py', 'docs/V4_RC10_AUDIT.json',
    'docs/V4_RC10_TEST_RESULTS.json'})
REQUIRED.update({'backend/asset_projection.py', 'backend/migration_readback.py',
    'tests/test_migration_v4rc11.py', 'database/RC_V4_RC11_migration_audit.sql', 'docs/V4_RC11_AUDIT.json',
    'docs/V4_RC11_TEST_RESULTS.json'})
REQUIRED.update({'tests/test_sage_sync_v4rc12.py', 'tests/smoke_sage_sync_v4rc12.py',
    'integrations/neutral/sage_return_v4.csv', 'docs/V4_RC12_AUDIT.json', 'docs/V4_RC12_TEST_RESULTS.json'})
REQUIRED.update({'backend/private_host.py', 'tests/test_private_host_v4rc13.py',
    'deployment/private-host.env.example', 'deployment/diavifin-private.service.example',
    'deployment/diavifin-private-backup.service.example', 'deployment/diavifin-private-backup.timer.example',
    'deployment/sshd-private.conf.example', 'docs/V4_RC13_AUDIT.json', 'docs/V4_RC13_TEST_RESULTS.json'})
REQUIRED.update({'backend/import_followup.py', 'tests/test_import_followup_v4rc16.py',
    'tests/smoke_import_followup_v4rc16.py', 'docs/V4_RC16_AUDIT.json', 'docs/V4_RC16_TEST_RESULTS.json'})
REQUIRED.update({'backend/migration_preservation.py', 'tests/test_migration_preservation_v4rc15.py',
    'docs/V4_RC15_AUDIT.json'})
REQUIRED.update({'tests/test_reception_v4rc14.py', 'docs/V4_RC14_AUDIT.json'})
REQUIRED.update({'backend/integration_readiness.py', 'backend/bi_bundle_verify.py',
    'tests/test_integrations_v4rc17.py', 'docs/V4_RC17_AUDIT.json'})
REQUIRED.update({'tests/test_advanced_import_v4rc18.py', 'tests/smoke_advanced_import_v4rc18.py',
    'docs/V4_RC18_AUDIT.json'})
REQUIRED.update({'tests/test_security_admin_v4rc19.py', 'tests/smoke_security_admin_v4rc19.py',
    'docs/V4_RC19_AUDIT.json'})
REQUIRED.update({'tools/final_reception.py', 'tests/test_final_reception_v4rc20.py',
    '.github/workflows/final-reception.yml'})
REQUIRED.update({'backend/import_projection.py', 'tests/test_import_projection_v4rc21.py'})
REQUIRED.update({'backend/scan_transcription.py', 'tests/test_scan_transcription_v4rc22.py',
    'tests/smoke_scan_transcription_v4rc22.py', 'backend/treasury_projection.py',
    'tests/test_treasury_projection_v4rc22.py', 'backend/analysis_projection.py',
    'tests/test_analysis_projection_v4rc22.py', 'tests/test_financial_projection_v4rc22.py',
    'tests/test_commercial_projection_v4rc22.py', 'tests/test_governance_projection_v4rc22.py',
    'tests/test_property_projection_v4rc22.py', 'tests/test_reporting_projection_v4rc22.py',
    'tests/test_accounting_projection_v4rc22.py', 'backend/reference_migration.py',
    'tests/test_reference_migration_v4rc22.py', 'tests/test_mission_projection_v4rc22.py',
    'backend/identity_migration.py', 'tests/test_identity_migration_v4rc22.py',
    'backend/document_migration.py', 'tests/test_document_migration_v4rc22.py'})
REQUIRED.update({'backend/review_migration.py','tests/test_review_migration_v4rc22.py'})
REQUIRED.update({'backend/accounting_cutover_preflight.py','tests/test_accounting_cutover_preflight_v4rc22.py'})
REQUIRED.update({'backend/intercompany_migration.py','tests/test_intercompany_migration_v4rc22.py'})
REQUIRED.update({'backend/report_snapshot_migration.py','tests/test_report_snapshot_migration_v4rc22.py'})
REQUIRED.update({'backend/normalized_journal_rehearsal.py','tests/test_normalized_journal_rehearsal_v4rc22.py','backend/analysis_basis_rehearsal.py','tests/test_analysis_basis_rehearsal_v4rc22.py','database/RC22_analysis_basis_rehearsal.sql'})
REQUIRED.update({'backend/combined_transaction_rehearsal.py',
    'tests/test_combined_transaction_rehearsal_v4rc22.py', 'backend/global_transaction_rehearsal.py',
    'tests/test_global_transaction_rehearsal_v4rc22.py'})
REQUIRED.update({'backend/federated_transaction_rehearsal.py','tests/test_federated_transaction_rehearsal_v4rc22.py'})
REQUIRED.add('integrations/neutral/cloud4_amendment.example.json')
REQUIRED.update({'backend/grid_query.py', 'tests/test_grid_structure_v4rc22.py',
    'tests/smoke_grid_structure_v4rc22.py'})
REQUIRED.update({'tests/test_grid_analysis_v4rc22.py', 'tests/smoke_grid_analysis_v4rc22.py'})
REQUIRED.update({'backend/grid_reconciliation.py', 'tests/test_grid_reconciliation_v4rc22.py',
    'tests/smoke_grid_reconciliation_v4rc22.py'})
REQUIRED.update({'backend/remote_grid.py', 'frontend/remote_grid.html', 'tests/test_remote_grid_v4rc22.py',
    'tests/smoke_remote_grid_v4rc22.py'})
REQUIRED.update({'backend/grid_preferences.py', 'tests/test_grid_preferences_v4rc22.py',
    'tests/smoke_grid_preferences_v4rc22.py', 'integrations/neutral/RC22_grid_preferences_rehearsal.sql'})
REQUIRED.update({'tests/test_remote_grid_typed_v4rc22.py', 'tests/smoke_remote_grid_typed_v4rc22.py'})
REQUIRED.update({'tools/reconcile_catalog_rc22.py', 'backend/preference_identity_preflight.py',
    'tests/test_catalog_reconciliation_v4rc22.py', 'tests/test_preference_identity_preflight_v4rc22.py',
    'integrations/neutral/rc22_catalogue/00_DIAGNOSTIC_CATALOGUE.sql',
    'integrations/neutral/rc22_catalogue/01_SIMULATION_CATALOGUE_ROLLBACK.sql',
    'integrations/neutral/rc22_catalogue/02_INSTALLATION_CATALOGUE_RECETTE.sql',
    'integrations/neutral/rc22_catalogue/03_CONTRAT_CATALOGUE.json'})
REQUIRED.update({'tools/v5_preflight.py', 'tools/v5_checklist.py', 'tests/test_v5_preflight.py',
    'docs/V5.0_PLAN.json', 'docs/V5.0_CHECKLIST.html',
    'integrations/neutral/v5_preflight/00_DIAGNOSTIC_PHYSIQUE_NEON.sql',
    'integrations/neutral/v5_preflight/01_INVENTAIRE_DROITS_RLS.sql',
    'integrations/neutral/v5_preflight/02_REFERENCE_STRUCTURE.json',
    'integrations/neutral/v5_preflight/03_RECETTE_115_FORMULAIRES.csv'})
REQUIRED.update({'backend/normalized_preferences.py', 'tests/test_normalized_preferences_v5alpha.py',
    'integrations/neutral/v5_preferences/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_preferences/02_EXEMPLE_SYNTHETIQUE.json'})
REQUIRED.update({'backend/normalized_references.py', 'tests/test_normalized_references_v5alpha.py',
    'integrations/neutral/v5_references/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_references/02_CREATION_ETABLISSEMENT.example.json',
    'integrations/neutral/v5_references/03_CREATION_PROJET.example.json',
    'integrations/neutral/v5_references/04_LISTE.example.json',
    'integrations/neutral/v5_references/05_MODIFICATION.example.json'})
REQUIRED.update({'backend/normalized_commercial_references.py',
    'tests/test_normalized_commercial_references_v5alpha.py',
    'integrations/neutral/v5_commercial_references/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_commercial_references/02_CREATION_DEPOT.example.json',
    'integrations/neutral/v5_commercial_references/03_CREATION_TIERS.example.json',
    'integrations/neutral/v5_commercial_references/04_CREATION_ARTICLE.example.json',
    'integrations/neutral/v5_commercial_references/05_LISTE.example.json',
    'integrations/neutral/v5_commercial_references/06_MODIFICATION.example.json'})
REQUIRED.update({'backend/normalized_accounting_setup.py',
    'tests/test_normalized_accounting_setup_v5alpha.py',
    'integrations/neutral/v5_accounting_setup/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_accounting_setup/02_COMPTE.example.json',
    'integrations/neutral/v5_accounting_setup/03_JOURNAL.example.json',
    'integrations/neutral/v5_accounting_setup/04_PERIODES.example.json',
    'integrations/neutral/v5_accounting_setup/05_CALENDRIER.example.json',
    'integrations/neutral/v5_accounting_setup/06_RENOMMER.example.json'})
REQUIRED.update({'backend/normalized_chart_batch.py', 'tests/test_normalized_chart_batch_v5alpha.py',
    'integrations/neutral/v5_chart_batch/01_PLAN_FICTIF.csv'})
REQUIRED.update({'backend/normalized_accounting_approval.py',
    'tests/test_normalized_accounting_approval_v5alpha.py',
    'integrations/neutral/v5_accounting_approval/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_accounting_approval/02_INSPECT.example.json',
    'integrations/neutral/v5_accounting_approval/03_APPROVE.example.json',
    'integrations/neutral/v5_accounting_approval/04_CALENDAR.example.json'})
REQUIRED.update({'backend/normalized_numbered_journal.py',
    'tests/test_normalized_numbered_journal_v5alpha.py',
    'integrations/neutral/v5_numbered_journal/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_numbered_journal/02_SAISIE.example.json'})
REQUIRED.update({'backend/normalized_ledger_report.py', 'backend/normalized_reversal.py',
    'backend/normalized_matching.py', 'tests/test_normalized_ledger_report_v5alpha.py',
    'tests/test_normalized_reversal_v5alpha.py', 'tests/test_normalized_matching_v5alpha.py',
    'integrations/neutral/v5_ledger_report/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_reversal/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_matching/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_matching/02_MATCH.example.json',
    'integrations/neutral/v5_matching/03_AGING.example.json'})
REQUIRED.update({'backend/normalized_bank_reconciliation.py',
    'tests/test_normalized_bank_reconciliation_v5alpha.py',
    'integrations/neutral/v5_bank_reconciliation/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_bank_reconciliation/02_MATCH.example.json',
    'integrations/neutral/v5_bank_reconciliation/03_REPORT.example.json'})
REQUIRED.update({'backend/normalized_closing.py', 'tests/test_normalized_closing_v5alpha.py',
    'integrations/neutral/v5_closure/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_closure/02_REQUEST.example.json',
    'integrations/neutral/v5_closure/03_ANNUAL.example.json'})
REQUIRED.update({'backend/normalized_opening.py', 'tests/test_normalized_opening_v5alpha.py',
    'integrations/neutral/v5_opening/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_opening/02_REQUEST.example.json',
    'integrations/neutral/v5_opening/03_DECIDE.example.json'})
REQUIRED.update({'tests/test_normalized_bank_continuity_v5alpha.py',
    'integrations/neutral/v5_bank_continuity/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_bank_continuity/02_REPORT.example.json',
    'integrations/neutral/v5_bank_continuity/03_MATCH.example.json',
    'integrations/neutral/v5_bank_continuity/04_LEDGER.example.json'})
REQUIRED.update({'backend/normalized_statements.py', 'tests/test_normalized_statements_v5alpha.py',
    'integrations/neutral/v5_statements/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_statements/02_REPORT.example.json',
    'integrations/neutral/v5_statements/03_COMPARISON.example.json'})
REQUIRED.update({'backend/normalized_result.py', 'backend/normalized_funding.py',
    'tests/test_normalized_result_v5alpha.py', 'tests/test_normalized_funding_v5alpha.py',
    'integrations/neutral/v5_result/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_funding/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_funding/02_CAF.example.json',
    'integrations/neutral/v5_funding/03_FINANCEMENT.example.json'})
REQUIRED.update({'backend/normalized_etic.py', 'tests/test_normalized_etic_v5alpha.py',
    'integrations/neutral/v5_etic/01_INSTALL_RECETTE.sql',
    'integrations/neutral/v5_etic/02_ETIC.example.json',
    'integrations/neutral/v5_etic/03_RESULTAT_FICTIF.json'})
# V5 RC01: explicit structural workbook and manifest; no generic spreadsheet allowlist.
RC01_ASSETS={'docs/patrimoine/Registre_Existant_2026-12-08.xlsx','docs/patrimoine/BASELINE_ALPHA.sha256','docs/patrimoine/MATRICE_RACCORDEMENT_115.csv'}
REQUIRED.update(RC01_ASSETS|{'docs/patrimoine/AUDIT_RC01.json', 'docs/patrimoine/TESTS_RC01.json',
    'tools/patrimoine_v5.py', 'backend/normalized_financial_package.py', 'tests/test_patrimoine_v5rc01.py',
    'tests/test_financial_package_v5rc01.py',
    'integrations/neutral/v5_financial_package/01_REQUETE_FICTIVE.json',
    'integrations/neutral/v5_financial_package/02_SOURCES_FICTIVES.json',
    'integrations/neutral/v5_financial_package/03_DOSSIER_FICTIF.json'})
# RC02.1: preserve the entire RC02 diagnostic and include the reviewed annual viewer.
REQUIRED.update({'tools/v5_rc02_audit.py', 'tests/test_v5_rc02_audit.py', 'docs/rc02/AUDIT_RC02.json',
    'docs/rc02/POSTGRES_STATUS.json', 'integrations/neutral/v5_rc02_audit/00_DIAGNOSTIC_CUMULATIF.sql',
    'integrations/neutral/v5_rc02_audit/01_DROITS_RLS_CUMULATIFS.sql',
    'integrations/neutral/v5_rc02_audit/02_REFERENCE_CUMULATIVE.json', 'tools/v5_financial_view.py',
    'tests/test_v5_financial_view.py', 'tests/smoke_v5_financial_view.py', 'docs/rc02_1/RECETTE_LOCALE.json',
    'docs/rc02_1/DOSSIER_FINANCIER_FICTIF.html'})
# RC02.2: field-level read-only diagnostics and strict offline result reconciliation.
REQUIRED.update({'tools/v5_form_contract.py', 'tests/test_v5_form_contract.py',
    'integrations/neutral/v5_rc022_forms/00_DIAGNOSTIC_FORMULAIRES.sql',
    'integrations/neutral/v5_rc022_forms/01_CONTRAT_FORMULAIRES.json'})
REQUIRED.update({'tools/v51_catalog_proof.py'})
# RC02.3: read-only commercial proposal component and fixtures.
REQUIRED.update({'backend/normalized_commercial_proposals.py',
    'tests/test_normalized_commercial_proposals_rc023.py', 'docs/rc02_3/RECETTE_LOCALE.json',
    'integrations/neutral/v5_rc023_commercial/01_REQUETE_FICTIVE.json',
    'integrations/neutral/v5_rc023_commercial/02_PREVISUALISATION_FICTIVE.json'})
# Preserve the RC04.4 cockpit in subsequent packaging.
REQUIRED.update({'backend/finance_center.py', 'frontend/finance_center.html',
    'tests/test_finance_center_rc044.py', 'tests/smoke_finance_center_rc044.py',
    'docs/v5_rc04_4/RECETTE_LOCALE.json'})
# RC04.5 personal workbench.
REQUIRED.update({'backend/workbench.py', 'frontend/workbench.html', 'tests/test_workbench_rc045.py',
    'tests/smoke_workbench_rc045.py', 'docs/v5_rc04_5/RECETTE_LOCALE.json'})
REQUIRED.update({'backend/governance_center.py','frontend/governance_center.html','tests/test_governance_center_v51.py','tests/smoke_governance_center_v51.py'})
REQUIRED.update({'backend/register_cockpit.py','backend/operations_center.py','tests/test_operations_center_v51.py','tests/smoke_operations_center_v51.py'})
REQUIRED.update({'backend/reporting_center.py','tests/test_reporting_center_v51.py','tests/smoke_reporting_center_v51.py'})
REQUIRED.update({'backend/analysis_data_center.py','tests/test_analysis_data_center_v51.py','tests/smoke_analysis_data_center_v51.py'})
# RC05.1: coordinated read-only project chain.
REQUIRED.update({'backend/normalized_project_chain.py', 'tools/v5_project_chain_view.py',
    'tests/test_normalized_project_chain_rc051.py', 'docs/v5_rc05_1/RECETTE_LOCALE.json',
    'docs/v5_rc05_1/RESULTAT_FICTIF.json', 'docs/v5_rc05_1/CHAINE_PROJET_FICTIVE.html'})
# RC05.2: guarded commercial/accounting evidence chain and local review sheet.
REQUIRED.update({'backend/normalized_trade_chain.py', 'tools/v5_trade_chain_view.py',
    'tests/test_normalized_trade_chain_rc052.py', 'docs/v5_rc05_2/RECETTE_LOCALE.json',
    'docs/v5_rc05_2/RESULTAT_FICTIF.json', 'docs/v5_rc05_2/CYCLE_COMMERCIAL_FICTIF.html'})
# RC05.3: annual-to-forecast review, offline only.
REQUIRED.update({'backend/normalized_finance_chain.py', 'tools/v5_finance_chain_view.py',
    'tests/test_normalized_finance_chain_rc053.py', 'docs/v5_rc05_3/RECETTE_LOCALE.json',
    'docs/v5_rc05_3/RESULTAT_FICTIF.json', 'docs/v5_rc05_3/CHAINE_FINANCIERE_FICTIVE.html'})
# RC05.4: isolated PostgreSQL report adapter and independent SQLite reference.
REQUIRED.update({'backend/normalized_pg_adapter.py', 'tests/test_normalized_pg_adapter_rc054.py',
    'integrations/neutral/v5_rc054_adapter/01_ROLE_RECETTE.sql',
    'integrations/neutral/v5_rc054_adapter/02_REQUETE_FICTIVE.json', 'docs/v5_rc05_4/RECETTE_LOCALE.json',
    'docs/v5_rc05_4/REFERENCE_SQLITE.json'})
# RC05.5: cross-module pilot review, annual source reconciliation and local recipe.
REQUIRED.update({'backend/integration_center.py', 'frontend/integration_center.html',
    'tests/test_integration_center_rc055.py', 'tests/smoke_integration_center_rc055.py',
    'docs/v5_rc05_5/RECETTE_LOCALE.json'})
REQUIRED.update({'tools/v5_rc061_migration.py', 'tools/v5_rc061_report.py',
    'tests/test_migration_map_rc061.py', 'tests/smoke_migration_map_rc061.py',
    'docs/v5_rc06_1/CARTOGRAPHIE.json', 'docs/v5_rc06_1/CARTOGRAPHIE.html',
    'docs/v5_rc06_1/00_DIAGNOSTIC_STRUCTURE.sql', 'docs/v5_rc06_1/01_DIAGNOSTIC_DROITS_RLS.sql',
    'docs/v5_rc06_1/02_DIAGNOSTIC_CATALOGUE.sql', 'docs/v5_rc06_1/RECETTE_LOCALE.json'})
REQUIRED.update({'tools/v5_rc062_transfer.py', 'tests/test_transfer_plan_rc062.py',
    'docs/v5_rc06_2/PLAN_TRANSFERT_FICTIF.json', 'docs/v5_rc06_2/DIAGNOSTIC_TRANSFERT_FICTIF.html',
    'docs/v5_rc06_2/RECETTE_LOCALE.json'})
REQUIRED.update({'tools/v5_rc063_special.py', 'tests/test_special_paths_rc063.py',
    'docs/v5_rc06_3/RECETTE_LOCALE.json', 'docs/v5_rc06_3/DIAGNOSTIC_PARCOURS_FICTIF.html',
    'docs/v5_rc06_3/SYNTHESE_FICTIVE.json'})
REQUIRED.update({'tools/v5_rc064_reconcile.py', 'tools/v5_rc064_recipe.py', 'tests/test_readback_rc064.py',
    'tests/test_recipe_rc064.py', 'docs/v5_rc06_4/RECETTE_LOCALE.json',
    'docs/v5_rc06_4/RECETTE_POSTGRESQL.json', 'docs/v5_rc06_4/DIAGNOSTIC.html'})
REQUIRED.update({'tools/v5_rc065_pg.py', 'tools/v5_rc065_remote.py', 'tools/v5_rc065_freeze.py',
    'tools/v5_rc065_documents.py', 'tests/test_backup_rc065.py', 'docs/v5_rc06_5/RECETTE_LOCALE.json',
    'docs/v5_rc06_5/DIAGNOSTIC.html', 'integrations/neutral/v5_rc065_setup/00_DIAGNOSTIC_NEON.sql',
    'integrations/neutral/v5_rc065_setup/01_INSTALLATION_CUMULATIVE_RECETTE.sql',
    'integrations/neutral/v5_rc065_setup/02_CONTROLE_STRUCTURE_162_TABLES.sql',
    'integrations/neutral/v5_rc065_setup/03_CONTROLE_DROITS_RLS.sql',
    'integrations/neutral/v5_rc065_setup/CONFIG_BACKUP.example',
    'integrations/neutral/v5_rc065_setup/RAPPORT_VERIFICATIONS.json'})
REGISTRY_PATH = 'docs/patrimoine/Registre_Existant_2026-12-08.xlsx'
REGISTRY_SHA256 = '424400a395b94c48eb8985850d31a58ee05af8ef17ecab3e347bbed83c2274de'
REQUIRED.update({'tools/prepare_public_recipe.py', 'tests/test_public_recipe_rc072.py'})

# The isolated allocation recipe must be present in both source packages.
REQUIRED.update({'database/recipe_v5_actual_allocation.sh',
                 'database/migrations/027_allocation_evidence_projection_TEST.sql',
                 'database/migrations/028_normalized_allocation_candidates_TEST.sql',
                 'tests/test_budget_actual_after_approval_v5.py'})
REQUIRED.update({'database/RC_V5_normalized_budget_lock_PROTOTYPE.sql', 'database/RC_V5_normalized_budget_lock_rehearsal.sql', 'tests/test_normalized_budget_lock_concurrency_v5.py'})
REQUIRED.update({'database/RC_V5_normalized_budget_approval_PROTOTYPE.sql'})
REQUIRED.add('backend/normalized_budget_api_recipe.py')
REQUIRED.add('database/RC_V5_normalized_budget_actual_PROTOTYPE.sql')
REQUIRED.update({'backend/budget_excel_recipe.py','tests/test_budget_import_http_excel.py','tests/test_budget_dossier_contract.py'})
REQUIRED.update({'.github/workflows/postgres18-compatibility.yml'})
# Portable hosted-Neon recipe must survive both source archive builds.
ROOT_NAMES.add('compose.neon-private.yaml')
REQUIRED.update(["compose.neon-private.yaml", "Dockerfile.cloud6", "backend/private_neon_host.py",
    "deployment/neon-host.env.example", "deployment/diavifin-neon-private.service.example"])

REQUIRED.update(["backend/modules/__init__.py", "backend/modules/accounting/__init__.py",
    "backend/modules/accounting/domain/__init__.py", "backend/modules/budgeting/__init__.py",
    "backend/modules/budgeting/domain/__init__.py", "backend/modules/procurement/__init__.py",
    "backend/modules/procurement/domain/__init__.py", "backend/modules/accounting/domain/frameworks.py",
    "backend/modules/procurement/domain/certificate.py",
    "backend/modules/accounting/domain/account_codes.py",
    "backend/modules/budgeting/domain/planning_rules.py", "tests/test_engineering_boundaries_v51.py"])
REQUIRED.update(["backend/infrastructure/__init__.py", "backend/infrastructure/providers/__init__.py",
    "backend/infrastructure/providers/cloudinary.py", "backend/infrastructure/providers/backblaze.py",
    "tests/test_provider_boundaries_v51.py", "backend/modules/procurement/application/__init__.py",
    "backend/modules/procurement/application/workpapers.py",
    "backend/modules/procurement/infrastructure/__init__.py",
    "backend/modules/procurement/infrastructure/postgres_preview.py",
    "backend/modules/procurement/infrastructure/postgres_transactions.py",
    "backend/modules/procurement/infrastructure/sqlite_workflow.py",
    "backend/modules/procurement/presentation/__init__.py",
    "backend/modules/procurement/presentation/router.py",
    "backend/modules/budgeting/application/__init__.py",
    "backend/modules/budgeting/application/recipe_contract.py",
    "backend/modules/budgeting/infrastructure/__init__.py",
    "backend/modules/budgeting/infrastructure/postgres_recipe.py",
    "backend/modules/budgeting/infrastructure/report_export.py",
    "backend/modules/budgeting/presentation/__init__.py",
    "backend/modules/budgeting/presentation/recipe_router.py"])
REQUIRED.update(["backend/modules/accounting/application/__init__.py",
    "backend/modules/accounting/infrastructure/__init__.py",
    "backend/modules/accounting/domain/journal_rules.py",
    "backend/modules/accounting/application/numbering_contract.py",
    "backend/modules/accounting/infrastructure/postgres_numbering.py",
    "backend/modules/accounting/application/ledger_contract.py",
    "backend/modules/accounting/infrastructure/postgres_ledger.py",
    "tests/test_accounting_boundaries_v51.py"])
REQUIRED.update(["backend/modules/treasury/__init__.py", "backend/modules/treasury/domain/__init__.py",
    "backend/modules/taxation/__init__.py", "backend/modules/taxation/domain/__init__.py",
    "backend/modules/treasury/domain/bank_rules.py", "backend/modules/taxation/domain/fiscal_rules.py",
    "tests/test_treasury_tax_boundaries_v51.py"])
REQUIRED.update(["backend/modules/financial_analysis/__init__.py",
    "backend/modules/financial_analysis/domain/__init__.py", "backend/modules/fpa/__init__.py",
    "backend/modules/fpa/domain/__init__.py", "backend/modules/financial_analysis/domain/metrics.py",
    "backend/modules/financial_analysis/domain/scoring.py",
    "backend/modules/financial_analysis/domain/valuation.py", "backend/modules/fpa/domain/projection.py",
    "backend/modules/fpa/domain/investment.py", "tests/test_finance_boundaries_v51.py"])
REQUIRED.update(["backend/modules/commercial/__init__.py", "backend/modules/commercial/domain/__init__.py",
    "backend/modules/real_estate/__init__.py", "backend/modules/real_estate/domain/__init__.py",
    "backend/modules/controlling/__init__.py", "backend/modules/controlling/domain/__init__.py",
    "backend/modules/reporting/__init__.py", "backend/modules/reporting/domain/__init__.py",
    "backend/modules/commercial/domain/cycle.py", "backend/modules/commercial/domain/exact_values.py",
    "backend/modules/real_estate/domain/register.py",
    "backend/modules/controlling/domain/cost_allocation.py",
    "backend/modules/reporting/domain/excel_precision.py", "tests/test_operations_boundaries_v51.py"])
REQUIRED.update(["backend/modules/identity/__init__.py", "backend/modules/identity/domain/__init__.py",
    "backend/modules/identity/domain/access_policies.py", "backend/modules/identity/domain/totp.py",
    "tests/test_identity_boundaries_v51.py"])
REQUIRED.update(["backend/modules/governance/__init__.py", "backend/modules/governance/domain/__init__.py",
    "backend/modules/risk/__init__.py", "backend/modules/risk/domain/__init__.py",
    "backend/modules/governance/domain/workflow.py", "backend/modules/risk/domain/review.py",
    "backend/modules/reporting/domain/capture_rules.py", "tests/test_governance_boundaries_v51.py"])
REQUIRED.update(["tools/frontend_sources.py", "tests/test_frontend_feature_sources_v51.py",
    "tests/smoke_frontend_feature_sources_v51.py", "frontend/features/financial_analysis/domain/engine.js",
    "frontend/features/financial_analysis/presentation/studio.js",
    "frontend/features/treasury/domain/engine.js", "frontend/features/treasury/presentation/studio.js",
    "frontend/features/fpa/domain/engine.js", "frontend/features/fpa/presentation/studio.js",
    "frontend/features/reporting/domain/engine.js", "frontend/features/reporting/presentation/studio.js",
    "frontend/features/risk/domain/engine.js", "frontend/features/risk/presentation/studio.js",
    "frontend/shared/domain/formula_engine.js"])
REQUIRED.update(["frontend/presentation/shell/app.js", "frontend/config/runtime-config.js",
    "frontend/shared/services/workspace.js", "frontend/features/preferences/presentation/customization.js",
    "frontend/features/missions/presentation/board.js",
    "frontend/features/data_entry/presentation/studio.js",
    "frontend/features/accounting/presentation/workspace.js",
    "frontend/features/accounting/presentation/proposals.js",
    "frontend/features/accounting/presentation/reference.js",
    "frontend/features/accounting/presentation/assets.js",
    "frontend/features/accounting/presentation/closing_review.js",
    "frontend/features/accounting/presentation/closing_operations.js",
    "frontend/features/integrations/presentation/sage_exchange.js",
    "frontend/features/business_cycle/presentation/review.js",
    "frontend/features/integrations/presentation/external_adapter.js",
    "frontend/features/financial_analysis/presentation/advanced.js"])
REQUIRED.update({'backend/b2_backup.py', 'backend/requirements-backup-b2.txt',
    'tests/test_b2_backup_recipe.py', 'deployment/b2-backup.env.example'})
REQUIRED.update({'tools/v51_prepare_private_recipe.py', 'tests/test_prepare_private_recipe_v51.py'})

REQUIRED.update({'tools/frontend_consumer_inventory.py','tests/test_frontend_consumer_inventory_v51.py'})

REQUIRED.update({'tools/sql_kit_inventory_v51.py', 'tests/test_sql_kit_inventory_v51.py',
    'tools/sql_cumulative_v51.py', 'tests/test_sql_cumulative_v51.py'})

REQUIRED.update({'database/recipe_v51_cumulative_ci.sh'})

DESKTOP_SOURCE_ASSETS={'desktop/windows/app/DIAVIFIN.csproj','desktop/windows/app/OriginPolicy.cs','desktop/windows/app/Program.cs','desktop/windows/app/MainForm.cs','desktop/windows/tests/OriginTests.csproj','desktop/windows/tests/Program.cs','desktop/windows/installer.iss','desktop/windows/server-origin.example'}
REQUIRED.update(DESKTOP_SOURCE_ASSETS | {'.github/workflows/windows-desktop.yml'})

REQUIRED.update({'tests/smoke_hosted_https_v51.py'})
REQUIRED.update({'tools/windows_package_v51.py'})
REQUIRED.update({'tools/v51_cumulative_recovery.py','tools/v5_rc065_pg_recovery_drill.py'})
REQUIRED.update({'tools/v51_cloud4_history.py','tests/test_v51_cloud4_history.py'})
REQUIRED.update({'tools/verify_budget_bi.py','tests/test_verify_budget_bi.py','integrations/powerbi/Normalized_Budget_Comparison.pq'})
REQUIRED.update({'tests/recipe_storage_v51.py', 'tests/test_sage_ten_digit_roundtrip_v51.py'})

REQUIRED.update({'backend/source_provenance.py', 'backend/code_policy_projection.py',
    'backend/modules/accounting/infrastructure/project_code_policy.sql',
    'tests/code_policy_projection_v51.py'})

REQUIRED.update({'database/V51_budget_reader_isolated.sql',
    'backend/modules/budgeting/application/monthly_readback.py',
    'backend/modules/budgeting/infrastructure/monthly_reader.py', 'tests/test_budget_readback_v51.py'})


REQUIRED.update({
    'backend/web/__init__.py', 'backend/web/navigation.py', 'backend/web/pages.py',
    'backend/web/features.py', 'backend/web/intake.py', 'backend/web/exports.py',
    'tests/test_web_routes_v51.py',
})


REQUIRED.update({'backend/production_check.py','backend/task_assignment.py','backend/commitment_limits.py',
                 'tools/candidate_integrity.py','docs/patrimoine/V51_delta.json','tools/migration_versions.py',
                 'database/v51_revisions.json','tests/test_assignment_v51.py','tests/test_release_guards_v51.py'})

REQUIRED.update({
    'backend/registry_privileges.py', 'backend/private_registry.py', 'backend/registry_onboarding.py',
    'tools/prepare_production_registry.py', 'tests/registry_https_pg18_v51.py',
    'backend/registry_setup.py', 'tests/test_registry_setup_v51.py',
})

def safe_files(public_recipe=False):
    files=[]
    for p in ROOT.rglob('*'):
        if not p.is_file() or p.is_symlink():continue
        r=p.relative_to(ROOT);parts=r.parts
        if public_recipe and r.as_posix()==REGISTRY_PATH:continue
        if any(x in EXCLUDED for x in parts):continue
        if any(x=='.env' or x.startswith('.env.') or x.endswith('.env') for x in parts) and r.as_posix() not in {'.env.example','.env.neon.example'}:continue
        if len(parts)==1:
            if p.name in ROOT_NAMES or p.suffix in {'.bat','.sh'}:files.append(r)
        elif r.as_posix() in DESKTOP_SOURCE_ASSETS:files.append(r)
        elif parts[0] in DIRS:
            if p.suffix in EXTS or r.as_posix() in RC01_ASSETS or r.as_posix() in {'integrations/neutral/sage_return_v4.csv','integrations/neutral/v5_preflight/03_RECETTE_115_FORMULAIRES.csv','integrations/neutral/v5_chart_batch/01_PLAN_FICTIF.csv'} or (parts[0]=='backend' and p.name in {'requirements.txt','requirements-postgres.txt','requirements-cloud.txt','requirements-backup-b2.txt'}) or (parts[0]=='database' and p.name in {'recipe_normalized.sh','recipe_pilot_rc12.sh','recipe_projection_rc13.sh','recipe_pilot_transfer_rc14.sh','recipe_commercial_rc21.sh','recipe_sage_rc25.sh','recipe_ledger_rc26.sh','recipe_v5_actual_allocation.sh','recipe_v51_cumulative_ci.sh'}):files.append(r)
    names={x.as_posix() for x in files};missing=(REQUIRED-({REGISTRY_PATH} if public_recipe else set()))-names
    if missing:raise RuntimeError('Missing release assets: '+', '.join(sorted(missing)))
    if not public_recipe and hashlib.sha256((ROOT/REGISTRY_PATH).read_bytes()).hexdigest()!=REGISTRY_SHA256:
        raise RuntimeError('Historical register checksum mismatch')
    return sorted(files,key=lambda p:p.as_posix())
PRIVATE_REQUIRED={'DIAVIFIN_MPI.html','private/mpi 2023.txt','private/mpi 2024.txt','private/mpi 2025.txt','private/mpi 2026.txt','private/mpi_rc24_load.sql','private/mpi_workspace.json'}
def private_files():
    paths=[Path(x) for x in sorted(PRIVATE_REQUIRED)]
    for p in paths:
        f=ROOT/p
        if not f.is_file() or any(q.is_symlink() for q in [f,*f.parents] if q==ROOT or ROOT in q.parents):raise RuntimeError('Missing or linked private asset: '+str(p))
    return paths
def package(output,include_private=False,public_recipe=False):
    if public_recipe and include_private:raise ValueError('Public recipe cannot contain private data')
    files=sorted(safe_files(public_recipe=public_recipe)+(private_files() if include_private else []),key=lambda p:p.as_posix());prefix='DIAVIFIN_V4_RC22'
    manifest=''.join(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()+'  '+p.as_posix()+'\n' for p in files)
    with ZipFile(output,'w',compression=ZIP_DEFLATED,compresslevel=6) as z:
        for p in files:z.write(ROOT/p,prefix+'/'+p.as_posix())
        z.writestr(prefix+'/SHA256SUMS.txt',manifest)
    with ZipFile(output) as z:
        if z.testzip():raise RuntimeError('CRC failure')
        for p in files:
            if z.read(prefix+'/'+p.as_posix())!=(ROOT/p).read_bytes():raise RuntimeError('Content mismatch: '+str(p))
        print(f'Archive verified: {len(z.namelist())} files, {output.stat().st_size} bytes; SHA256 manifest included')
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path);a.add_argument('--check-only',action='store_true');a.add_argument('--include-private',action='store_true',help='Include confidential MPI seed and exact source allowlist; never distribute publicly.');a.add_argument('--public-recipe',action='store_true',help='Neutral synthetic CI only; exclude historical workbook. Not full release.');p=a.parse_args()
    if p.public_recipe and p.include_private:a.error('Public recipe cannot contain private data')
    if p.check_only:print('Required assets present:',len(safe_files(public_recipe=p.public_recipe)+(private_files() if p.include_private else [])), '| scope:', 'public_recipe' if p.public_recipe else 'full_release')
    elif p.output:package(p.output,p.include_private,p.public_recipe)
    else:a.error('--output or --check-only required')


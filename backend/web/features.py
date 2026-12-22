"""Explicit business router registration in the historical API order.

Recipe-only routers stay out of the default application. Registration is
explicit so that importing a new module cannot expose it automatically.
"""
from fastapi import FastAPI


def register_features(app: FastAPI) -> None:
    # Financial routes are attached to the collaboration router on import.
    from backend import collaboration, financial_server  # noqa: F401
    app.include_router(collaboration.router)
    from backend import remote_grid
    app.include_router(remote_grid.router)
    from backend import integration_center
    app.include_router(integration_center.router)
    from backend import workbench
    app.include_router(workbench.router)
    from backend import form_center
    app.include_router(form_center.router)
    from backend import governance_center
    app.include_router(governance_center.router)
    from backend import operations_center
    app.include_router(operations_center.router)
    from backend import reporting_center
    app.include_router(reporting_center.router)
    from backend import analysis_data_center
    app.include_router(analysis_data_center.router)
    from backend import grid_preferences
    app.include_router(grid_preferences.router)
    from backend import write_access
    app.include_router(write_access.router)
    from backend import read_access
    app.include_router(read_access.router)
    from backend import access_matrix
    app.include_router(access_matrix.router)

    # Reviews, documents and source intake
    from backend import accounting_review
    app.include_router(accounting_review.router)
    from backend import document_vault
    app.include_router(document_vault.router)
    from backend import operations_status
    app.include_router(operations_status.router)
    from backend import team_work
    app.include_router(team_work.router)
    from backend import sage_intake
    app.include_router(sage_intake.router)
    from backend import import_center
    app.include_router(import_center.router)
    from backend import import_followup
    app.include_router(import_followup.router)
    from backend import normalized_read
    app.include_router(normalized_read.router)
    from backend import matching
    app.include_router(matching.router)

    # Operations, portfolios and workbenches
    from backend import business_cycle
    app.include_router(business_cycle.router)
    from backend import statement_builder
    app.include_router(statement_builder.router)
    from backend import financial_automation
    app.include_router(financial_automation.router)
    from backend import bi_portfolio
    app.include_router(bi_portfolio.router)
    from backend import real_estate
    app.include_router(real_estate.router)
    from backend import finance_center
    app.include_router(finance_center.router)
    from backend import management_center
    app.include_router(management_center.router)
    from backend import commercial_center
    app.include_router(commercial_center.router)
    from backend import accounting_center
    app.include_router(accounting_center.router)

    # Accounting, tax and period closing
    from backend import accounting_ledger
    app.include_router(accounting_ledger.router)
    from backend import ledger_bridge
    app.include_router(ledger_bridge.router)
    from backend import accounting_proposals
    app.include_router(accounting_proposals.router)
    from backend import accounting_reference
    app.include_router(accounting_reference.router)
    from backend import vat_reconciliation
    app.include_router(vat_reconciliation.router)
    from backend import vat_register
    app.include_router(vat_register.router)
    from backend import vat_timing
    app.include_router(vat_timing.router)
    from backend import vat_declaration_review
    app.include_router(vat_declaration_review.router)
    from backend import asset_register
    app.include_router(asset_register.router)
    from backend import closing_review
    app.include_router(closing_review.router)
    from backend import annual_close
    app.include_router(annual_close.router)
    from backend import chart_import
    app.include_router(chart_import.router)
    from backend import year_end_operations
    app.include_router(year_end_operations.router)
    from backend import closing_operations
    app.include_router(closing_operations.router)

    # Sage and budgeting
    from backend import sage_exchange
    app.include_router(sage_exchange.router)
    from backend import sage_supervision
    app.include_router(sage_supervision.router)
    from backend import fpa_review
    app.include_router(fpa_review.router)
    from backend import analytic_budget
    app.include_router(analytic_budget.router)
    from backend import actual_intake_preview
    app.include_router(actual_intake_preview.router)
    from backend import actual_allocation_store
    app.include_router(actual_allocation_store.router)
    from backend import budget_builder
    app.include_router(budget_builder.router)
    from backend import budget_dashboard
    app.include_router(budget_dashboard.router)
    from backend import budget_commitments
    app.include_router(budget_commitments.router)
    from backend import pilot_cost_price
    app.include_router(pilot_cost_price.router)
    from backend import pilot_project_forecast
    app.include_router(pilot_project_forecast.router)
    from backend import pilot_cash_forecast
    app.include_router(pilot_cash_forecast.router)
    from backend import pilot_budget_exports
    app.include_router(pilot_budget_exports.router)
    from backend import budget_approval
    app.include_router(budget_approval.router)

    # Account policies, receivables and budget design
    from backend import account_code_policy
    app.include_router(account_code_policy.router)
    from backend import party_account_links
    app.include_router(party_account_links.router)
    from backend import auxiliary_ledger
    app.include_router(auxiliary_ledger.router)
    from backend import budget_revision
    app.include_router(budget_revision.router)
    from backend import operational_budget
    app.include_router(operational_budget.router)
    from backend import capital_budget
    app.include_router(capital_budget.router)
    from backend import working_capital_budget
    app.include_router(working_capital_budget.router)
    from backend import budget_financial_statements
    app.include_router(budget_financial_statements.router)

    # Management reporting and group consolidation
    from backend import direction_cockpit
    app.include_router(direction_cockpit.router)
    from backend import operational_bi
    app.include_router(operational_bi.router)
    from backend import management_reporting
    app.include_router(management_reporting.router)
    from backend import group_review
    app.include_router(group_review.router)
    from backend import group_budget
    app.include_router(group_budget.router)

    # Financial analysis, funding and fiscal reviews
    from backend import financial_analysis
    app.include_router(financial_analysis.router)
    from backend import financial_diagnostic
    app.include_router(financial_diagnostic.router)
    from backend import financial_scoring
    app.include_router(financial_scoring.router)
    from backend import valuation_review
    app.include_router(valuation_review.router)
    from backend import advanced_finance
    app.include_router(advanced_finance.router)
    from backend import funding_table
    app.include_router(funding_table.router)
    from backend import etic_review
    app.include_router(etic_review.router)
    from backend import income_tax_review
    app.include_router(income_tax_review.router)
    from backend import withholding_review
    app.include_router(withholding_review.router)
    from backend import tax_calendar
    app.include_router(tax_calendar.router)
    from backend import fiscal_risk
    app.include_router(fiscal_risk.router)

    # Adapters, workflow and projections
    from backend import external_adapter
    app.include_router(external_adapter.router)
    from backend import cycle_trace
    app.include_router(cycle_trace.router)
    from backend import workflow_builder
    app.include_router(workflow_builder.router)
    from backend import legacy_normalization
    app.include_router(legacy_normalization.router)
    from backend import unified_projection
    app.include_router(unified_projection.router)

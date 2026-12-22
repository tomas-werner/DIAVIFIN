"""Static page catalogue shared by the Web server and the offline form audit.

A shell contains no workspace data. Every data API has its own authorization.
No request parameter is ever used to choose a file.
"""
from dataclasses import dataclass
from enum import Enum


class Access(Enum):
    SHELL = "shell"
    SIGNED_IN = "signed_in"
    MEMBER = "member"
    INDEXED = "indexed"


WORKSPACE = "/workspace/{workspace_id}"


@dataclass(frozen=True, slots=True)
class Page:
    path: str
    name: str
    asset: str
    access: Access
    in_schema: bool = False


PAGES = (
    Page(WORKSPACE + '/integration-center', 'integration_center_page', 'integration_center.html', Access.MEMBER),
    Page(WORKSPACE + '/workbench', 'workbench_page', 'workbench.html', Access.MEMBER),
    Page(WORKSPACE + '/form-center', 'form_center_page', 'form_center.html', Access.MEMBER),
    Page(WORKSPACE + '/governance-center', 'governance_center_page', 'governance_center.html', Access.INDEXED),
    Page(WORKSPACE + '/operations-center', 'operations_center_page', 'governance_center.html', Access.INDEXED),
    Page(WORKSPACE + '/reporting-center', 'reporting_center_page', 'governance_center.html', Access.INDEXED),
    Page(WORKSPACE + '/analysis-data-center', 'analysis_data_center_page', 'governance_center.html', Access.INDEXED),
    Page(WORKSPACE + '/remote-grid', 'remote_grid_page', 'remote_grid.html', Access.SHELL),
    Page('/access-matrix', 'access_matrix_page', 'access_matrix.html', Access.SHELL, in_schema=True),
    Page('/collaboration', 'collaboration_portal', 'collaboration.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/vault', 'vault_page', 'vault.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE, 'shared_workspace', 'DIAVIFIN.html', Access.SHELL, in_schema=True),
    Page('/operations', 'operations_page', 'operations.html', Access.SHELL, in_schema=True),
    Page('/permissions', 'permissions_page', 'permissions.html', Access.SHELL, in_schema=True),
    Page('/read-permissions', 'read_permissions_page', 'read_permissions.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/read', 'filtered_workspace_page', 'filtered_read.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/accounting-review', 'accounting_review_page', 'accounting_review.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/team', 'team_page', 'team_work.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/sage-intake', 'sage_intake_page', 'sage_intake.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/import-center', 'import_center_page', 'import_center.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/normalized', 'normalized_page', 'normalized.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/matching', 'matching_page', 'matching.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/business-cycle', 'business_cycle_page', 'business_cycle.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/statement-builder', 'statement_builder_page', 'statement_builder.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/financial-automation', 'financial_automation_page', 'financial_automation.html', Access.INDEXED, in_schema=True),
    Page('/bi', 'bi_page', 'bi_portfolio.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/real-estate', 'real_estate_page', 'real_estate.html', Access.MEMBER, in_schema=True),
    Page(WORKSPACE + '/finance-center', 'finance_center_page', 'finance_center.html', Access.MEMBER),
    Page(WORKSPACE + '/management-center', 'management_center_page', 'management_center.html', Access.MEMBER),
    Page(WORKSPACE + '/commercial-center', 'commercial_center_page', 'commercial_center.html', Access.MEMBER),
    Page(WORKSPACE + '/accounting-center', 'accounting_center_page', 'accounting_center.html', Access.MEMBER),
    Page(WORKSPACE + '/accounting-ledger', 'ledger_page', 'accounting_ledger.html', Access.MEMBER, in_schema=True),
    Page(WORKSPACE + '/ledger-projection', 'ledger_projection_page', 'ledger_projection.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/accounting-proposals', 'proposals_page', 'accounting_proposals.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/accounting-reference', 'reference_page', 'accounting_reference.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/asset-register', 'asset_register_page', 'asset_register.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/closing-review', 'closing_review_page', 'closing_review.html', Access.SHELL, in_schema=True),
    Page(WORKSPACE + '/annual-close', 'annual_close_page', 'annual_close.html', Access.SHELL),
    Page(WORKSPACE + '/year-end-operations', 'year_end_operations_page', 'year_end_operations.html', Access.SHELL),
    Page(WORKSPACE + '/closing-operations', 'closing_operations_page', 'closing_operations.html', Access.SHELL),
    Page(WORKSPACE + '/sage-exchange', 'sage_exchange_page', 'sage_exchange.html', Access.SHELL),
    Page(WORKSPACE + '/fpa-review', 'fpa_review_page', 'fpa_review.html', Access.MEMBER),
    Page(WORKSPACE + '/analytic-budget', 'analytic_budget_page', 'analytic_budget.html', Access.MEMBER),
    Page(WORKSPACE + '/budget-commitments', 'budget_commitments_page', 'budget_commitments.html', Access.INDEXED),
    Page(WORKSPACE + '/auxiliary-ledger', 'auxiliary_ledger_page', 'auxiliary_ledger.html', Access.INDEXED),
    Page(WORKSPACE + '/party-account-links', 'party_account_links_page', 'party_account_links.html', Access.INDEXED),
    Page(WORKSPACE + '/account-code-policy', 'account_code_policy_page', 'account_code_policy.html', Access.INDEXED),
    Page(WORKSPACE + '/budget-approval', 'budget_approval_page', 'budget_approval.html', Access.INDEXED),
    Page(WORKSPACE + '/cash-forecast', 'pilot_cash_forecast_page', 'cash_forecast.html', Access.INDEXED),
    Page(WORKSPACE + '/cost-price', 'pilot_cost_price_page', 'cost_price.html', Access.INDEXED),
    Page(WORKSPACE + '/budget-revision', 'budget_revision_page', 'budget_revision.html', Access.INDEXED),
    Page(WORKSPACE + '/budget-dashboard', 'budget_dashboard_page', 'budget_dashboard.html', Access.INDEXED),
    Page(WORKSPACE + '/budget-workbench', 'budget_workbench_page', 'budget_workbench.html', Access.INDEXED),
    Page(WORKSPACE + '/budget-builder', 'budget_builder_page', 'budget_builder.html', Access.INDEXED),
    Page('/direction-cockpit', 'direction_cockpit_page', 'direction_cockpit.html', Access.SHELL),
    Page('/operational-bi', 'operational_bi_page', 'operational_bi.html', Access.SHELL),
    Page('/management-reporting', 'management_reporting_page', 'management_reporting.html', Access.SHELL),
    Page('/group-budget', 'group_budget_page', 'group_budget.html', Access.SIGNED_IN),
    Page('/group-review', 'group_review_page', 'group_review.html', Access.SHELL),
    Page(WORKSPACE + '/financial-diagnostic', 'financial_diagnostic_page', 'financial_diagnostic.html', Access.INDEXED),
    Page(WORKSPACE + '/financial-scoring', 'financial_scoring_page', 'financial_scoring.html', Access.INDEXED),
    Page(WORKSPACE + '/valuation-review', 'valuation_review_page', 'valuation_review.html', Access.SHELL),
    Page(WORKSPACE + '/fiscal-risk', 'fiscal_risk_page', 'fiscal_risk.html', Access.INDEXED),
    Page(WORKSPACE + '/tax-calendar', 'tax_calendar_page', 'tax_calendar.html', Access.INDEXED),
    Page(WORKSPACE + '/withholding-review', 'withholding_review_page', 'withholding_review.html', Access.SHELL),
    Page(WORKSPACE + '/income-tax', 'income_tax_review_page', 'income_tax_review.html', Access.SHELL),
    Page(WORKSPACE + '/etic-review', 'etic_review_page', 'etic_review.html', Access.SHELL),
    Page(WORKSPACE + '/funding-table', 'funding_table_page', 'funding_table.html', Access.SHELL),
    Page(WORKSPACE + '/financial-analysis', 'financial_analysis_page', 'financial_analysis.html', Access.SHELL),
    Page(WORKSPACE + '/external-adapter', 'external_adapter_page', 'external_adapter.html', Access.SHELL),
    Page(WORKSPACE + '/cycle-trace', 'cycle_trace_page', 'cycle_trace.html', Access.SHELL),
    Page('/workflow-builder', 'workflow_builder_page', 'workflow_builder.html', Access.SHELL, in_schema=True),
)


def workspace_pages() -> set[str]:
    """Names of the navigation destinations linked to a workspace."""
    prefix = WORKSPACE + "/"
    return {p.path.removeprefix(prefix) for p in PAGES if p.path.startswith(prefix)}

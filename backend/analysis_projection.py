"""RC22: documentary legal, strategic, risk and financial projection on disposable SQL.

The contract is deliberately explicit. Unknown nonempty fields, unresolved users,
source documents and fiscal-year conflicts are preserved, not reinterpreted.
No conclusions about compliance, risk scores, provisions or approvals are inferred.
"""
from collections import Counter
from datetime import datetime, timezone
from fastapi import HTTPException
import re
from decimal import Decimal, InvalidOperation, localcontext
from sqlalchemy import text
from . import normalized_bridge as b, legacy_normalization as legacy
from . import analytic_projection as analytic, treasury_projection as t
from . import import_projection as ip, reporting_controls as rc

# Field kinds: exact text, ISO date, nonnegative money, signed money, ratio,
# fraction, bounded positive/zero integer, 1..5 scale, boolean, currency.
# ! marks required source values; SQL defaults are applied only when specified
# below, and counted as defaults (not source evidence).
SPECS = {
    'legal.agreement': 'reference:t! agreement_type:t! counterparty:t subject:t! signed_on:d start_date:d end_date:d amount:m currency_code:c renewal_terms:t status:t!',
    'legal.compliance_obligation': 'obligation_type:t! label:t! legal_reference:t authority:t issued_on:d due_on:d fulfilled_on:d frequency:t coverage_amount:m status:t!',
    'legal.assembly': 'assembly_type:t! meeting_date:d! resolution_reference:t decision_summary:t! filing_date:d',
    'legal.litigation': 'reference:t! counterparty:t subject:t! opened_on:d closed_on:d claim_amount:m probability:f estimated_loss:m provision_amount:m currency_code:c status:t!',
    'strategy.business_model': 'customer_segments:t value_propositions:t channels:t customer_relationships:t revenue_streams:t key_resources:t key_activities:t key_partners:t cost_structure:t version_no:i!',
    'strategy.market_observation': 'market_name:t! geography:t segment:t competitor_name:t market_size:m market_size_unit:t growth_rate:r market_share:f price_level:m positioning:t observed_on:d source_reference:t notes:t',
    'strategy.assessment': 'framework:t! category:t! factor:t! assessment:t importance:s probability:f financial_impact:a horizon:t source_reference:t',
    'strategy.objective': 'code:t! label:t! indicator_code:t baseline_value:a target_value:a unit:t due_on:d',
    'strategy.action_plan': 'action_label:t! start_on:d due_on:d estimated_cost:m expected_impact:t progress:f! status:t!',
    'risk.register': 'code:t! category:t! label:t! cause:t probability:f impact_amount:m impact_level:s residual_probability:f residual_impact_amount:m residual_impact_level:s appetite_threshold:m horizon:t status:t!',
    'risk.control': 'code:t! label:t! control_type:t frequency:t effectiveness:s active:b!',
    'risk.control_test': 'tested_on:d! result:t! sample_size:z finding:t severity:s recommendation:t',
    'risk.incident': 'occurred_on:d! label:t! cause:t loss_amount:m currency_code:c status:t!',
    'risk.mitigation': 'action_label:t! due_on:d budget:m progress:f! status:t!',
    'risk.scorecard': 'model_code:t! version_no:i! label:t! methodology:t!',
    'risk.score_criterion': 'indicator_code:t! weight:f! threshold_low:r threshold_high:r observed_value:r score_value:r comment:t',
}
# Financial assumptions and fiscal records are transferred as documentary drafts,
# never recomputed or represented as a filed return or approved valuation.
FINANCIAL_SPECS = {
    'tax.obligation': 'tax_code:t! regime:t! frequency:t! valid_from:d! valid_until:d exemption_note:t',
    'tax.return_header': 'reference:t filing_due_date:d! payment_due_date:d filed_on:d taxable_base:a tax_amount:a credit_carried_in:m credit_carried_out:m status:t!',
    'tax.vat_detail': 'direction:t! recognition_date:d recognition_basis:t net_base:a! vat_rate:f! vat_amount:a! deductible_ratio:f eligible_vat:a reason:t',
    'tax.income_tax_adjustment': 'adjustment_type:t! amount:m! reason:t! legal_reference:t',
    'tax.tax_payment': 'installment_no:i due_date:d! expected_amount:m! paid_on:d paid_amount:m payment_reference:t',
    'tax.tax_audit': 'opened_on:d closed_on:d audit_type:t! potential_assessment:m final_assessment:m state:t! notes:t',
    'planning.assumption': 'code:t! label:t! numeric_value:a text_value:t unit:t! source_reference:t justification:t! minimum_value:a maximum_value:a distribution_type:t',
    'planning.revenue_driver': 'segment:t volume:q unit_price:m discount_rate:f! growth_rate:r seasonality_factor:r currency_code:c!',
    'planning.cost_driver': 'label:t! cost_type:t! fixed_amount:m variable_unit_cost:m volume:q fte:q cost_per_fte:m inflation_rate:r currency_code:c!',
    'planning.working_capital_driver': 'dso_days:q dpo_days:q dio_days:q bad_debt_ratio:f',
    'planning.capex_plan': 'label:t! planned_date:d! commissioning_date:d amount:m! currency_code:c! useful_life_months:i priority:s funding_source:t',
    'planning.financing_plan': 'label:t! financing_type:t! draw_date:d! maturity_date:d amount:m! currency_code:c! annual_rate:r repayment_frequency:t amortization_method:t grace_months:z',
    'planning.cash_flow_plan': 'expected_date:d! flow_class:t! direction:t! label:t! amount:m! currency_code:c! fx_rate_to_base:x! confidence:f',
    'valuation.model': 'code:t! method:t! version_no:i! valuation_date:d! risk_free_rate:r beta:r equity_risk_premium:r specific_risk_premium:r cost_of_debt:r effective_tax_rate:f equity_weight:f debt_weight:f discount_rate:r terminal_growth_rate:r terminal_method:t net_debt:a non_operating_assets:a notes:t',
    'valuation.cash_flow': 'flow_date:d! flow_type:t! amount:a! currency_code:c! fx_rate_to_base:x! source_reference:t',
    'valuation.comparable': 'comparable_name:t! observed_on:d! currency_code:c! revenue:a ebitda:a net_income:a enterprise_value:a equity_value:a source_reference:t!',
    'valuation.adjustment': 'label:t! amount:a! reason:t!',
    'reporting.analysis_note': 'module_code:t! subject:t! finding:t! recommendation:t severity:t indicator_code:t source_reference:t due_on:d',
}
SPECS.update(FINANCIAL_SPECS)
# Commercial and inventory records: documentary drafts, not certified balances.
COMMERCIAL_SPECS = {
    'operations.item': 'code:t! name:t! item_type:t! category:t unit:t! standard_cost:m list_price:m active:b!',
    'operations.warehouse': 'code:t! name:t! location:t',
    'operations.contract': 'reference:t! contract_type:t! start_date:d! end_date:d amount:m currency_code:c! terms:t guarantee_note:t',
    'operations.order_header': 'order_number:t! direction:t! order_date:d! expected_delivery:d currency_code:c! status:t!',
    'operations.order_line': 'line_number:i! quantity:q! unit_price:m! discount_rate:f! expected_date:d',
    'operations.delivery': 'delivery_date:d! quantity:q! reference:t!',
    'operations.stock_movement': 'movement_date:d! movement_type:t! quantity:q! unit_cost:m! lot_reference:t reference:t transfer_reference:t',
    'operations.stock_count': 'count_date:d! lot_reference:t expected_quantity:q! actual_quantity:q! unit_cost:m! impairment:m! valuation_method:t! last_movement_date:d reason:t',
    'operations.receivable_issue': 'assessment_date:d! issue_type:t! exposure:m provision_rate:f provision_amount:m reason:t! status:t!',
}
SPECS.update(COMMERCIAL_SPECS)
# Documentary ownership and operational metrics. Inter-company and official
# journal identities require a later global mapping, not a guessed target ID.
GOVERNANCE_SPECS = {
    'core.shareholder': 'name:t! shareholder_type:t! shares:l nominal_value:m ownership_ratio:f voting_ratio:f valid_from:d! valid_until:d',
    'core.director': 'full_name:t! function_title:t! appointed_on:d end_date:d responsibilities:t',
    'core.participation': 'investee_name:t! ownership_ratio:f! voting_ratio:f investment_amount:m valid_from:d! valid_until:d consolidation_method:t',
    'operations.sales_detail': 'sale_date:d! channel:t region:t quantity:q! unit_price:m! net_revenue:a! direct_cost:m currency_code:c! fx_rate_to_base:x!',
    'operations.cost_detail': 'cost_date:d! cost_type:t! label:t! amount:a! currency_code:c! fx_rate_to_base:x! recurring:b allocation_driver:t driver_quantity:q',
    'operations.hr_metric': 'employee_category:t! headcount:z fte:q salary_gross:m bonuses:m employer_charges:m hours_worked:q billable_hours:q recruitments:z departures:z currency_code:c!',
    'sector.project_progress': 'label:t! measured_on:d! physical_progress:f certified_amount:m retention_amount:m subcontract_cost:m remaining_cost_estimate:m',
    'sector.production_metric': 'metric_date:d! capacity:q produced_quantity:q scrap_quantity:q material_cost:m labor_cost:m machine_hours:q',
    'sector.service_metric': 'hours_worked:q hours_billable:q revenue:a labor_cost:m other_cost:m',
}
SPECS.update(GOVERNANCE_SPECS)
# Property documents remain evidence, never verified receipts or accounting entries.
PROPERTY_SPECS = {
    'sector.property_program': 'program_code:t! name:t! location:t phase:t planned_units:z land_cost:m construction_budget:m progress:f expected_completion:d',
    'sector.property_unit': 'unit_code:t! land_title:t label:t! unit_type:t building:t floor_label:t surface_m2:q list_price:m estimated_cost:m state:t!',
    'sector.property_sale': 'agreed_price:m! reservation_on:d preliminary_contract_on:d final_deed_on:d expected_advance:m advance_due_on:d notary_name:t notary_reference:t state:t!',
    'sector.property_payment': 'payment_category:t! expected_amount:m expected_on:d received_amount:m received_on:d notary_received_amount:m notary_received_on:d notary_remitted_amount:m notary_remitted_on:d notary_reference:t notes:t',
}
SPECS.update(PROPERTY_SPECS)
# Preserve historical KPI evidence and simulation payloads, never execute a formula,
# rerun a simulation, or approve a captured report. Dashboard templates are
# immutable configuration (no status column); they stay in the disposable recipe.
REPORTING_SPECS = {
    'reporting.kpi_definition': 'code:t! label:t! unit:t! formula_description:t! source_dependencies:J! aggregation_rule:t engine_key:t version_no:i! valid_from:d valid_until:d',
    'reporting.kpi_result': 'value:a calculation_status:t! engine_version:t! input_manifest:O! calculated_at:D! explanation:t',
    'planning.simulation_run': 'method:t! parameters:O! iterations:i random_seed:L engine_version:t input_manifest:O results:j run_at:D state:t!',
    'reporting.dashboard_template': 'code:t! label:t! revision:i! config:O!',
}
SPECS.update(REPORTING_SPECS)
# Accounting mappings and adjustments remain documentary drafts. Official
# analysis selections, frozen mapping releases and bank matches are not replayed.
ACCOUNTING_SPECS = {
    'accounting.mapping_rule': 'statement_type:t! line_code:t! sign_multiplier:g! allocation_ratio:f! mapping_version:i! valid_from:d! valid_until:d',
    'accounting.adjustment': 'original_amount:a! adjusted_amount:a! reason:t! method:t impact_note:t',
}
SPECS.update(ACCOUNTING_SPECS)
SOURCE_DERIVED = {'accounting.adjustment': {'delta'}}
JSON_FIELDS = {'reporting.kpi_definition': {'source_dependencies'}, 'reporting.kpi_result': {'input_manifest'},
               'planning.simulation_run': {'parameters','input_manifest','results'}, 'reporting.dashboard_template': {'config'}}
IMMUTABLE_CONFIG = frozenset(('reporting.dashboard_template',))
PERMANENT = frozenset(('operations.item', 'operations.warehouse', 'core.shareholder', 'core.director', 'core.participation', 'reporting.kpi_definition', 'reporting.dashboard_template', 'accounting.mapping_rule'))
TABLES = tuple(SPECS)
CONTRACT = {form: dict(token.split(':') for token in spec.split()) for form, spec in SPECS.items()}
FIELDS = {form: set(fields) for form, fields in CONTRACT.items()}
REFERENCES = {form: {} for form in TABLES}
REFERENCES.update({
    'legal.agreement': {'party_id': 'operations.party'},
    **{form: {'period_id': 'core.period'} for form in ('strategy.business_model', 'strategy.market_observation', 'strategy.assessment', 'strategy.objective', 'risk.scorecard')},
    'strategy.action_plan': {'objective_id': 'strategy.objective'},
    'risk.register': {'period_id': 'core.period', 'project_id': 'core.project'},
    'risk.control': {'risk_id': 'risk.register'},
    'risk.control_test': {'control_id': 'risk.control', 'period_id': 'core.period'},
    'risk.incident': {'risk_id': 'risk.register'},
    'risk.mitigation': {'risk_id': 'risk.register', 'control_test_id': 'risk.control_test'},
    'risk.score_criterion': {'scorecard_id': 'risk.scorecard'},
})
REFERENCES.update({
    'tax.return_header': {'obligation_id': 'tax.obligation', 'period_id': 'core.period'},
    'tax.vat_detail': {'period_id': 'core.period', 'invoice_line_id': 'operations.invoice_line', 'payment_id': 'treasury.payment'},
    'tax.income_tax_adjustment': {'period_id': 'core.period', 'account_id': 'accounting.account'},
    'tax.tax_payment': {'obligation_id': 'tax.obligation', 'return_id': 'tax.return_header', 'payment_id': 'treasury.payment', 'period_id': 'core.period'},
    'tax.tax_audit': {'period_id': 'core.period'},
    **{form: {'scenario_id': 'planning.scenario', 'period_id': 'core.period'} for form in ('planning.assumption','planning.working_capital_driver')},
    'planning.revenue_driver': {'scenario_id': 'planning.scenario', 'period_id': 'core.period', 'project_id': 'core.project'},
    'planning.cost_driver': {'scenario_id': 'planning.scenario', 'period_id': 'core.period', 'account_id': 'accounting.account', 'cost_center_id': 'core.cost_center'},
    'planning.capex_plan': {'scenario_id': 'planning.scenario', 'project_id': 'core.project'},
    'planning.financing_plan': {'scenario_id': 'planning.scenario'},
    'planning.cash_flow_plan': {'scenario_id': 'planning.scenario', 'period_id': 'core.period', 'party_id': 'operations.party', 'invoice_due_id': 'operations.invoice_due', 'debt_schedule_id': 'treasury.debt_schedule'},
    'valuation.model': {'scenario_id': 'planning.scenario', 'period_id': 'core.period'},
    **{form: {'model_id': 'valuation.model'} for form in ('valuation.cash_flow', 'valuation.comparable', 'valuation.adjustment')},
    'reporting.analysis_note': {'period_id': 'core.period'},
})
REFERENCES.update({
    'operations.warehouse': {'establishment_id': 'core.establishment'},
    'operations.contract': {'party_id': 'operations.party', 'project_id': 'core.project'},
    'operations.order_header': {'party_id': 'operations.party', 'contract_id': 'operations.contract', 'project_id': 'core.project'},
    'operations.order_line': {'order_id': 'operations.order_header', 'item_id': 'operations.item'},
    'operations.delivery': {'order_line_id': 'operations.order_line'},
    'operations.stock_movement': {'item_id': 'operations.item', 'warehouse_id': 'operations.warehouse', 'period_id': 'core.period', 'project_id': 'core.project'},
    'operations.stock_count': {'item_id': 'operations.item', 'warehouse_id': 'operations.warehouse', 'period_id': 'core.period'},
    'operations.receivable_issue': {'invoice_id': 'operations.invoice'},
})
REFERENCES.update({
    'operations.sales_detail': {'period_id':'core.period','party_id':'operations.party','item_id':'operations.item','invoice_line_id':'operations.invoice_line','project_id':'core.project'},
    'operations.cost_detail': {'period_id':'core.period','account_id':'accounting.account','project_id':'core.project','cost_center_id':'core.cost_center','item_id':'operations.item'},
    'operations.hr_metric': {'period_id':'core.period','cost_center_id':'core.cost_center'},
    'sector.project_progress': {'project_id':'core.project','period_id':'core.period','contract_id':'operations.contract'},
    'sector.production_metric': {'period_id':'core.period','item_id':'operations.item','establishment_id':'core.establishment'},
    'sector.service_metric': {'project_id':'core.project','period_id':'core.period','party_id':'operations.party'},
})
REFERENCES.update({
    'sector.property_program': {'project_id':'core.project'},
    'sector.property_unit': {'program_id':'sector.property_program','item_id':'operations.item'},
    'sector.property_sale': {'unit_id':'sector.property_unit','buyer_party_id':'operations.party','contract_id':'operations.contract','invoice_id':'operations.invoice'},
    'sector.property_payment': {'sale_id':'sector.property_sale','payment_id':'treasury.payment'},
})
REFERENCES.update({'reporting.kpi_result': {'period_id':'core.period','kpi_definition_id':'reporting.kpi_definition','scenario_id':'planning.scenario'},
                   'planning.simulation_run': {'scenario_id':'planning.scenario'}})
REFERENCES.update({'accounting.mapping_rule': {'account_id':'accounting.account'},
                   'accounting.adjustment': {'period_id':'core.period','account_id':'accounting.account'}})
# These columns must remain NULL until their mapping and semantics are verified.
# Nonempty source values are rejected by the unknown-field check, not dropped.
NULL_TARGET = {'tax.obligation': {'rule_id'}, 'tax.vat_detail': {'tax_rule_id'},
               'planning.assumption': {'distribution_parameters'}, 'planning.revenue_driver': {'item_id'},
               'planning.working_capital_driver': {'collection_profile', 'payment_profile'},
               'valuation.comparable': {'sector_code'}, 'core.participation': {'investee_company_id'},
               'operations.cost_detail': {'journal_line_id'}}
OPTIONAL = {form: set() for form in TABLES}
OPTIONAL.update({'legal.agreement': {'party_id'}, 'risk.register': {'project_id'},
                 'risk.control': {'risk_id'}, 'risk.incident': {'risk_id'}, 'risk.mitigation': {'control_test_id'}})
OPTIONAL.update({'tax.vat_detail': {'invoice_line_id', 'payment_id'}, 'tax.income_tax_adjustment': {'account_id'},
                 'tax.tax_payment': {'return_id','payment_id'}, 'planning.assumption': {'period_id'},
                 'planning.revenue_driver': {'project_id'}, 'planning.cost_driver': {'account_id','cost_center_id'},
                 'planning.capex_plan': {'project_id'}, 'planning.cash_flow_plan': {'party_id','invoice_due_id','debt_schedule_id'},
                 'valuation.model': {'scenario_id'}})
OPTIONAL.update({'operations.warehouse': {'establishment_id'}, 'operations.contract': {'project_id'},
                 'operations.order_header': {'contract_id','project_id'}, 'operations.stock_movement': {'project_id'}})
OPTIONAL.update({'operations.sales_detail': {'party_id','item_id','invoice_line_id','project_id'},
                 'operations.cost_detail': {'account_id','project_id','cost_center_id','item_id'},
                 'operations.hr_metric': {'cost_center_id'}, 'sector.project_progress': {'contract_id'},
                 'sector.production_metric': {'establishment_id'}, 'sector.service_metric': {'party_id'}})
OPTIONAL.update({'sector.property_unit': {'item_id'}, 'sector.property_sale': {'contract_id','invoice_id'}, 'sector.property_payment': {'payment_id'}})
OPTIONAL.update({'reporting.kpi_result': {'scenario_id'}})
# User identifiers are not guessed or converted to collaborators.
USER_FIELDS = {form: set() for form in TABLES}
USER_FIELDS['legal.compliance_obligation'] = {'responsible_user_id'}
USER_FIELDS['tax.obligation'] = {'responsible_user_id'}
USER_FIELDS['reporting.analysis_note'] = {'owner_id'}
for _form in ('strategy.objective', 'strategy.action_plan', 'risk.register', 'risk.control', 'risk.mitigation'):
    USER_FIELDS[_form] = {'owner_id'}
USER_FIELDS['reporting.dashboard_template'] = {'created_by'}
USER_FIELDS['accounting.adjustment'] = {'approved_by'}
META = t.META | {'created_by', 'updated_by', 'deleted_at'}
DEFAULTS = {
    'legal.agreement': {'status': 'active'}, 'legal.compliance_obligation': {'status': 'pending'},
    'legal.litigation': {'status': 'open'}, 'strategy.business_model': {'version_no': 1},
    'strategy.action_plan': {'progress': '0', 'status': 'planned'}, 'risk.register': {'status': 'open'},
    'risk.control': {'active': True}, 'risk.incident': {'status': 'open'},
    'risk.mitigation': {'progress': '0', 'status': 'open'}, 'risk.scorecard': {'version_no': 1},
}
DEFAULTS.update({'tax.return_header': {'status':'pending'}, 'tax.tax_audit': {'state':'open'},
                 'planning.revenue_driver': {'discount_rate':'0'}, 'valuation.model': {'version_no':1},
                 'planning.cash_flow_plan': {'fx_rate_to_base':'1'}, 'valuation.cash_flow': {'fx_rate_to_base':'1'}})
DEFAULTS.update({'operations.item': {'unit':'unit','active':True}, 'operations.order_header': {'status':'open'},
                 'operations.order_line': {'discount_rate':'0'}, 'operations.stock_count': {'impairment':'0'},
                 'operations.receivable_issue': {'status':'open'}})
DEFAULTS.update({'operations.sales_detail': {'fx_rate_to_base':'1'}, 'operations.cost_detail': {'fx_rate_to_base':'1'}})
DEFAULTS.update({'reporting.kpi_definition': {'source_dependencies':'[]','version_no':1},
                 'reporting.kpi_result': {'input_manifest':'{}'}, 'planning.simulation_run': {'parameters':'{}'}})
DEFAULTS['accounting.mapping_rule'] = {'sign_multiplier':1, 'allocation_ratio':'1'}
# Require explicit unit/sale states: missing states must not become sales facts.
UNIQUE = {'legal.agreement': ('reference',), 'legal.litigation': ('reference',),
          'strategy.business_model': ('period_id', 'version_no'), 'strategy.objective': ('period_id', 'code'),
          'risk.register': ('period_id', 'code'), 'risk.control': ('code',),
          'risk.scorecard': ('period_id', 'model_code', 'version_no'),
          'risk.score_criterion': ('scorecard_id', 'indicator_code')}
UNIQUE.update({'planning.working_capital_driver': ('scenario_id','period_id'), 'valuation.model': ('code','version_no')})
UNIQUE.update({'operations.item': ('code',), 'operations.warehouse': ('code',), 'operations.contract': ('reference',),
               'operations.order_header': ('direction','order_number'), 'operations.order_line': ('order_id','line_number')})
UNIQUE.update({'sector.property_program': ('program_code',), 'sector.property_unit': ('program_id','unit_code')})
UNIQUE.update({'reporting.kpi_definition': ('code','version_no'), 'reporting.dashboard_template': ('code','revision')})
UNIQUE['accounting.mapping_rule'] = ('account_id','statement_type','line_code','mapping_version')
ENUMS = {('strategy.assessment', 'framework'): {'swot', 'pestel', 'porter', 'other'},
         ('risk.control_test', 'result'): {'pass', 'fail', 'partial', 'not_tested'}}
ENUMS.update({('tax.return_header','status'): {'pending','filed','corrected','closed'},
              ('tax.vat_detail','direction'): {'output','input'},
              ('tax.income_tax_adjustment','adjustment_type'): {'add_back','deduction','loss_carryforward','other'},
              ('planning.cost_driver','cost_type'): {'fixed','variable','mixed','payroll'},
              ('planning.cash_flow_plan','flow_class'): {'operating','investing','financing','internal_transfer'},
              ('planning.cash_flow_plan','direction'): {'incoming','outgoing'},
              ('valuation.model','method'): {'dcf','multiples','nav','investment','other'},
              ('valuation.cash_flow','flow_type'): {'fcff','fcfe','investment','terminal','other'},
              ('reporting.analysis_note','severity'): {'info','low','medium','high','critical'}})
ENUMS.update({('operations.item','item_type'): {'goods','service','property','material','other'},
              ('operations.contract','contract_type'): {'sale','purchase','other'},
              ('operations.order_header','direction'): {'sale','purchase'},
              ('operations.order_header','status'): {'open','partially_delivered','completed','cancelled'},
              ('operations.stock_movement','movement_type'): {'opening','receipt','issue','transfer_in','transfer_out','adjustment_in','adjustment_out'},
              ('operations.receivable_issue','issue_type'): {'dispute','provision','guarantee','other'}})
ENUMS.update({('core.shareholder','shareholder_type'): {'person','company','other'},
              ('operations.cost_detail','cost_type'): {'fixed','variable','mixed'}})
ENUMS.update({('sector.property_unit','state'): {'available','reserved','sold','blocked','cancelled'},
              ('sector.property_sale','state'): {'reserved','contracted','completed','cancelled'},
              ('sector.property_payment','payment_category'): {'advance','personal_contribution','daam_sakane','bank_credit','other'}})
ENUMS.update({('reporting.kpi_result','calculation_status'): {'calculated','estimated','insufficient_data','not_applicable','error'},
              ('planning.simulation_run','method'): {'sensitivity','stress','monte_carlo','custom'}})
ENUMS[('accounting.mapping_rule','statement_type')] = {'balance_sheet','income_statement','esg','funding_table','cash_flow','etic'}
DATE_PAIRS = {'legal.agreement': [('start_date', 'end_date')],
              'legal.compliance_obligation': [('issued_on', 'due_on'), ('issued_on', 'fulfilled_on')],
              'legal.assembly': [('meeting_date', 'filing_date')], 'legal.litigation': [('opened_on', 'closed_on')],
              'strategy.action_plan': [('start_on', 'due_on')]}

DATE_PAIRS.update({'tax.obligation': [('valid_from','valid_until')], 'tax.tax_audit': [('opened_on','closed_on')],
                   'planning.financing_plan': [('draw_date','maturity_date')], 'planning.capex_plan': [('planned_date','commissioning_date')]})

DATE_PAIRS.update({'operations.contract': [('start_date','end_date')],
                   'operations.order_header': [('order_date','expected_delivery')],
                   'operations.stock_count': [('last_movement_date','count_date')]})
DATE_PAIRS.update({'core.shareholder': [('valid_from','valid_until')], 'core.participation': [('valid_from','valid_until')],
                   'core.director': [('appointed_on','end_date')]})
DATE_PAIRS.update({'sector.property_sale': [('reservation_on','preliminary_contract_on'),('reservation_on','final_deed_on'),('preliminary_contract_on','final_deed_on')],
                   'sector.property_payment': [('notary_received_on','notary_remitted_on')]})

DATE_PAIRS.update({'reporting.kpi_definition': [('valid_from','valid_until')], 'accounting.mapping_rule': [('valid_from','valid_until')]})

def convert(v, key, kind):
    optional = not kind.endswith('!')
    kind = kind.rstrip('!')
    if optional and legacy.blank(v.get(key)): return None
    if kind in ('J','O','j'):
        raw = ip.json_text(v[key], object_required=kind=='O')
        if kind=='J' and ip.parsed(raw)[0]!='array': raise ValueError('JSON array required')
        return raw
    if kind=='D':
        raw=v.get(key)
        # Never turn an ambiguous local timestamp into an invented UTC instant.
        if not isinstance(raw,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)',raw) or raw.endswith('-00:00'):
            raise ValueError('Timestamp with explicit timezone required')
        return datetime.fromisoformat(raw.replace('Z','+00:00')).astimezone(timezone.utc)
    if kind=='g':
        raw=v.get(key)
        if isinstance(raw,bool) or str(raw) not in ('-1','1'): raise ValueError('Mapping sign')
        return int(raw)
    if kind=='L':
        raw=v.get(key)
        if isinstance(raw,bool) or not re.fullmatch(r'-?\d{1,19}',str(raw)) or not -9223372036854775808<=int(raw)<=9223372036854775807 or (isinstance(raw,int) and abs(raw)>9007199254740991):
            raise ValueError('Bigint precision')
        return int(raw)
    if kind == 't': return legacy.exact(v, key, 12000, optional)
    if kind == 'd': return t.day(v, key, optional)
    if kind in ('m', 'a'): return b.amt(v, key, optional=optional, positive=kind == 'm')
    if kind in ('r', 'f'):
        value = t.ratio(v, key, optional)
        if kind == 'f' and not Decimal(0) <= value <= Decimal(1): raise ValueError('Fraction range')
        return value
    if kind in ('q','x'):
        raw = v.get(key); digits = 6 if kind == 'q' else 10
        if isinstance(raw,bool) or not re.fullmatch(r'[+]?\d+(?:\.\d{1,'+str(digits)+r'})?',str(raw)):
            raise ValueError('Decimal precision')
        value = Decimal(str(raw))
        if value >= Decimal(10)**(20-digits) or (kind=='x' and value<=0): raise ValueError('Decimal range')
        return value
    if kind == 'l':
        raw = v.get(key)
        # JSON numbers above the JS exact-integer range need a textual source.
        if isinstance(raw,bool) or not re.fullmatch(r'\d{1,19}',str(raw)) or int(raw)>9223372036854775807 or (isinstance(raw,int) and raw>9007199254740991):
            raise ValueError('Bigint precision')
        return int(raw)
    if kind in ('i', 'z', 's'):
        value = t.integer(v, key, minimum=0 if kind == 'z' else 1, optional=optional)
        if kind == 's' and value > 5: raise ValueError('Scale range')
        return value
    if kind == 'b':
        if type(v.get(key)) is not bool: raise ValueError('Boolean')
        return v[key]
    if kind == 'c': return t.choice(v, key, b.CURRENCIES, optional)
    raise ValueError('Unsupported field contract')



def validate_financial(form, v, refs, known, records, cid, supplied):
    def fields(key): return known[refs[key]]['values']
    def linked(key): return known[refs[key]]['references']
    if 'scenario_id' in refs and 'period_id' in refs:
        a, b = fields('scenario_id'), fields('period_id')
        if not a['start_date'] <= b['start_date'] <= b['end_date'] <= a['end_date']: raise ValueError('Scenario horizon')
    if form.startswith('planning.') and 'scenario_id' in refs:
        a=fields('scenario_id')
        for k in ('planned_date','draw_date','expected_date'):
            if k in v and not a['start_date'] <= v[k] <= a['end_date']: raise ValueError('Scenario date')
    if 'fx_rate_to_base' in v:
        base_currency = records[cid][1]['values']['currency_code']
        if v['currency_code'] != base_currency and 'fx_rate_to_base' in supplied: raise ValueError('Foreign FX rate missing')
        if v['currency_code'] == base_currency and v['fx_rate_to_base'] != 1: raise ValueError('Base currency rate')
    if form == 'valuation.cash_flow':
        origin=fields('model_id')['valuation_date']
        if v['flow_date']<origin or (v['flow_type'] in ('fcff','fcfe','terminal') and v['flow_date']==origin): raise ValueError('Valuation flow date')
    if form == 'tax.return_header':
        obligation, period = fields('obligation_id'), fields('period_id')
        if period['end_date']<obligation['valid_from'] or (obligation['valid_until'] is not None and period['start_date']>obligation['valid_until']): raise ValueError('Obligation validity')
    if form == 'planning.assumption':
        if v['numeric_value'] is None and v['text_value'] is None: raise ValueError('Empty assumption')
        lo, hi, val = v['minimum_value'], v['maximum_value'], v['numeric_value']
        if lo is not None and hi is not None and lo>hi: raise ValueError('Inverted bounds')
        if val is not None and ((lo is not None and val<lo) or (hi is not None and val>hi)): raise ValueError('Value outside bounds')
        if v['distribution_type'] is not None: raise ValueError('Distribution not mapped')
    if form == 'valuation.model' and v['equity_weight'] is not None and v['debt_weight'] is not None and v['equity_weight']+v['debt_weight']!=1:
        raise ValueError('Capital weights')
    if form == 'tax.tax_payment' and 'return_id' in refs:
        parent=linked('return_id')
        if any(parent[k]!=refs[k] for k in ('obligation_id','period_id')): raise ValueError('Fiscal return linkage')
    if form == 'planning.cash_flow_plan':
        p=fields('period_id')
        if not p['start_date']<=v['expected_date']<=p['end_date']: raise ValueError('Expected date outside period')
        if 'invoice_due_id' in refs and 'debt_schedule_id' in refs: raise ValueError('Two forecast sources')
        if 'invoice_due_id' in refs and 'party_id' in refs:
            invoice=known[linked('invoice_due_id')['invoice_id']]
            if invoice['references'].get('party_id')!=refs['party_id']: raise ValueError('Forecast party linkage')

def validate_commercial(form, v, refs, known, year):
    def fields(key): return known[refs[key]]['values']
    def linked(key): return known[refs[key]]['references']
    # Reject contradictions instead of guessing commercial relationships.
    if form in ('operations.contract','operations.order_header'):
        direction = v.get('direction', v.get('contract_type'))
        party = fields('party_id')
        if direction == 'sale' and not party['is_customer'] or direction == 'purchase' and not party['is_supplier']:
            raise ValueError('Party role')
    if form == 'operations.order_header' and 'contract_id' in refs:
        parent = fields('contract_id'); pr = linked('contract_id')
        if (pr['party_id'] != refs['party_id'] or parent['currency_code'] != v['currency_code']
            or parent['contract_type'] not in ('other',v['direction'])
            or v['order_date'] < parent['start_date'] or (parent['end_date'] is not None and v['order_date'] > parent['end_date'])
            or ('project_id' in pr and 'project_id' in refs and pr['project_id'] != refs['project_id'])):
            raise ValueError('Order contract linkage')
    if form in ('operations.order_line','operations.delivery','operations.stock_movement') and v['quantity'] <= 0:
        raise ValueError('Positive quantity')
    if form == 'operations.order_line' and v['expected_date'] is not None and v['expected_date'] < fields('order_id')['order_date']:
        raise ValueError('Expected date before order')
    if form == 'operations.delivery':
        order = known[linked('order_line_id')['order_id']]['values']
        if order['status'] == 'cancelled' or v['delivery_date'] < order['order_date'] or v['quantity'] > fields('order_line_id')['quantity']:
            raise ValueError('Delivery linkage')
    if form in ('operations.stock_movement','operations.stock_count'):
        period=fields('period_id'); day=v['movement_date' if form.endswith('movement') else 'count_date']
        if not period['start_date'] <= day <= period['end_date'] or fields('item_id')['item_type'] == 'service':
            raise ValueError('Stock scope')
    if form == 'operations.stock_movement':
        if v['movement_type'] in ('transfer_in','transfer_out') and v['transfer_reference'] is None:
            raise ValueError('Missing transfer reference')
    if form == 'operations.stock_count':
        with localcontext() as ctx:
            ctx.prec=60
            if v['impairment'] > v['actual_quantity'] * v['unit_cost']:
                raise ValueError('Impairment exceeds gross inventory')
    if form == 'operations.receivable_issue':
        inv=fields('invoice_id')
        if inv['direction'] != 'sale' or inv['invoice_kind'] != 'invoice' or v['assessment_date'] < inv['invoice_date']:
            raise ValueError('Receivable linkage')
        if v['exposure'] is not None and v['provision_amount'] is not None and v['provision_amount'] > v['exposure']:
            raise ValueError('Provision exceeds stated exposure')
    dated = {'operations.contract':'start_date','operations.order_header':'order_date','operations.delivery':'delivery_date',
             'operations.stock_movement':'movement_date','operations.stock_count':'count_date','operations.receivable_issue':'assessment_date'}
    if form in dated and not year['start_date'] <= v[dated[form]] <= year['end_date']:
        raise ValueError('Date outside fiscal year')

def validate_governance(form, v, refs, known, records, cid, supplied):
    def fields(key): return known[refs[key]]['values']
    def linked(key): return known[refs[key]]['references']
    if form in ('operations.sales_detail','operations.cost_detail'):
        validate_financial(form,v,refs,known,records,cid,supplied)
    dated = {'operations.sales_detail':'sale_date','operations.cost_detail':'cost_date',
             'sector.project_progress':'measured_on','sector.production_metric':'metric_date'}
    if form in dated:
        p=fields('period_id')
        if not p['start_date'] <= v[dated[form]] <= p['end_date']:
            raise ValueError('Metric date outside period')
    if form in ('operations.sales_detail','sector.service_metric') and 'party_id' in refs and not fields('party_id')['is_customer']:
        raise ValueError('Customer role')
    if form == 'operations.sales_detail' and 'invoice_line_id' in refs:
        parent=known[linked('invoice_line_id')['invoice_id']]
        if (parent['values']['direction']!='sale' or parent['values']['currency_code']!=v['currency_code']
            or parent['references']['period_id']!=refs['period_id']
            or ('party_id' in refs and parent['references']['party_id']!=refs['party_id'])):
            raise ValueError('Sales invoice linkage')
        # Do not guess missing product/project on an imported invoice line.
        for key in ('project_id','item_id'):
            for sid in (refs['invoice_line_id'], linked('invoice_line_id')['invoice_id']):
                original=records[sid][1]['values'].get(key)
                if key in refs and not legacy.blank(original) and original!=refs[key]:
                    raise ValueError('Sales invoice dimension linkage')
    if form == 'sector.project_progress':
        if 'contract_id' in refs:
            contract=fields('contract_id'); pr=linked('contract_id')
            if ('project_id' in pr and pr['project_id']!=refs['project_id']) or v['measured_on']<contract['start_date'] or (contract['end_date'] is not None and v['measured_on']>contract['end_date']):
                raise ValueError('Project contract linkage')
        if v['certified_amount'] is not None and v['retention_amount'] is not None and v['retention_amount']>v['certified_amount']:
            raise ValueError('Retention exceeds stated certified amount')
    if form == 'sector.production_metric' and fields('item_id')['item_type']=='service':
        raise ValueError('Production item type')
    # No ownership consolidation, payroll, margin, productivity or accounting
    # result is calculated: these are exactly the documentary source metrics.

def validate_property(form, v, refs, known, records, cid):
    def linked(k): return known[refs[k]]['references']
    def fields(k): return known[refs[k]]['values']
    currency=records[cid][1]['values']['currency_code']
    if form == 'sector.property_unit' and 'item_id' in refs and fields('item_id')['item_type']!='property':
        raise ValueError('Property item type')
    if form == 'sector.property_sale':
        if not fields('buyer_party_id')['is_customer'] or (v['expected_advance'] is not None and v['expected_advance']>v['agreed_price']):
            raise ValueError('Buyer or advance')
        if 'invoice_id' in refs:
            invoice=fields('invoice_id')
            if invoice['direction']!='sale' or invoice['currency_code']!=currency or linked('invoice_id')['party_id']!=refs['buyer_party_id']:
                raise ValueError('Property invoice linkage')
        if 'contract_id' in refs:
            contract=fields('contract_id'); rel=linked('contract_id')
            program=known[linked('unit_id')['program_id']]
            if contract['contract_type']!='sale' or contract['currency_code']!=currency or rel['party_id']!=refs['buyer_party_id'] or ('project_id' in rel and rel['project_id']!=program['references']['project_id']):
                raise ValueError('Property contract linkage')
    if form == 'sector.property_payment':
        nr,nm=v['notary_received_amount'],v['notary_remitted_amount']
        if nr is not None and nm is not None and nm>nr:
            raise ValueError('Notary remittance exceeds receipt')
        if 'payment_id' in refs:
            p=fields('payment_id'); sale=linked('sale_id')
            if p['direction']!='incoming' or p['currency_code']!=currency or linked('payment_id')['party_id']!=sale['buyer_party_id']:
                raise ValueError('Property receipt linkage')
            if v['received_amount'] is not None and v['received_amount']!=p['amount']:
                raise ValueError('Property receipt amount')
            if v['received_on'] is not None and v['received_on']!=p['cleared_on']:
                raise ValueError('Property receipt date')
    # Missing title, advance, date or receipt is preserved as NULL, not zero.
    # No property receipt, notary balance, eligibility or aid is certified here.


def validate_reporting(form, v, refs, known):
    if form == 'reporting.kpi_result':
        status = v['calculation_status']
        if (status in ('calculated','estimated')) != (v['value'] is not None):
            raise ValueError('KPI status/value mismatch')
        definition=known[refs['kpi_definition_id']]['values']; period=known[refs['period_id']]['values']
        if ((definition['valid_from'] is not None and definition['valid_from']>period['end_date']) or
            (definition['valid_until'] is not None and definition['valid_until']<period['start_date'])):
            raise ValueError('KPI definition outside period')
        if 'scenario_id' in refs:
            scenario=known[refs['scenario_id']]['values']
            if not scenario['start_date']<=period['start_date']<=period['end_date']<=scenario['end_date']:
                raise ValueError('KPI scenario horizon')
    if form == 'reporting.dashboard_template':
        if not re.fullmatch(r'DASH_[A-Z0-9]{1,24}',v['code']) or not 1<=len(v['label'])<=150:
            raise ValueError('Dashboard identity')
        # Run the existing configuration validator but never evaluate an expression.
        rc.config(v['config'])
    # JSON identifiers remain documentary pilot IDs, not normalized foreign keys.


def prepare(state, base, dimensions, cid, additional=()):
    records = {r['id']: (form, r) for form, rows in state['rows'].items() for r in rows}
    known = {r['source_id']: r for r in base['rows'] + dimensions + list(additional)}
    rows = []; excluded = Counter(); metadata = Counter(); defaults = Counter(); seen = set()
    property_hard = set()
    if any(state['rows'].get(form) for form in PROPERTY_SPECS):
        # Reuse the pilot's full source graph, including rows not eligible for
        # projection. Do not select one side of duplicate sales/receipt links.
        from datetime import date
        from . import real_estate
        property_hard = {rid for _,rid in real_estate.analyze(records,date.max,False)['hard']}
    for form in TABLES:
        for r in state['rows'].get(form, []):
            if r.get('deleted'): continue
            v = r['values']; reason = None
            if r.get('company') != cid or (r.get('year') not in (None,'') if form in PERMANENT else known.get(r.get('year'), {}).get('table') != 'core.fiscal_year'): reason = 'scope'
            elif any(not legacy.blank(v.get(k)) for k in USER_FIELDS[form] | {'created_by', 'updated_by'}): reason = 'user_reference'
            elif not legacy.blank(v.get('source_document_id')): reason = 'document_reference'
            elif any(k not in FIELDS[form] | set(REFERENCES[form]) | USER_FIELDS[form] | META | SOURCE_DERIVED.get(form,set()) and not legacy.blank(x) for k, x in v.items()): reason = 'unmapped_field'
            if reason:
                excluded[form + '.' + reason] += 1; continue
            refs = {}
            for k, target in REFERENCES[form].items():
                rid = v.get(k)
                if legacy.blank(rid) and k in OPTIONAL[form]: continue
                if not isinstance(rid, str) or known.get(rid, {}).get('table') != target or records[rid][1].get('company') != cid:
                    reason = 'reference_not_projected'; break
                # Periods and documentary parents cannot silently move an exercise.
                if not (form in PROPERTY_SPECS and target in (*PROPERTY_SPECS,'operations.invoice','treasury.payment')) and target not in ('operations.party', 'core.project', 'accounting.account', 'core.cost_center', 'tax.obligation', 'core.establishment', *PERMANENT) and records[rid][1].get('year') != r.get('year'):
                    reason = 'reference_year'; break
                refs[k] = rid
            if reason:
                excluded[form + '.' + reason] += 1; continue
            proposed = dict(v); supplied = []
            for key, default in DEFAULTS.get(form, {}).items():
                if legacy.blank(v.get(key)):
                    proposed[key] = default; supplied.append(key)
            try:
                values = {k: convert(proposed, k, kind) for k, kind in CONTRACT[form].items()}
                for key in values:
                    if (form, key) in ENUMS and values[key] is not None and values[key] not in ENUMS[form, key]: raise ValueError('Enumeration')
                for a, z in DATE_PAIRS.get(form, ()):
                    if values[a] is not None and values[z] is not None and values[a] > values[z]: raise ValueError('Dates')
                if form in FINANCIAL_SPECS:
                    validate_financial(form, values, refs, known, records, cid, supplied)
                if form in COMMERCIAL_SPECS:
                    validate_commercial(form, values, refs, known, known[r['year']]['values'] if form not in PERMANENT else None)
                if form in GOVERNANCE_SPECS:
                    validate_governance(form, values, refs, known, records, cid, supplied)
                if form in PROPERTY_SPECS:
                    if r['id'] in property_hard: raise ValueError('Property source graph conflict')
                    validate_property(form, values, refs, known, records, cid)
                if form in REPORTING_SPECS:
                    validate_reporting(form, values, refs, known)
                if form == 'accounting.adjustment':
                    # PostgreSQL computes delta; verify its domain and any
                    # explicit historical delta without writing that column.
                    delta=values['adjusted_amount']-values['original_amount']
                    b.amt({'delta':str(delta)}, 'delta')
                    if not legacy.blank(v.get('delta')) and b.amt(v,'delta')!=delta:
                        raise ValueError('Adjustment delta mismatch')
                if form == 'risk.score_criterion' and values['threshold_low'] is not None and values['threshold_high'] is not None and values['threshold_low'] > values['threshold_high']: raise ValueError('Thresholds')
                if form == 'risk.mitigation' and 'control_test_id' in refs:
                    control = known[known[refs['control_test_id']]['references']['control_id']]
                    if control['references'].get('risk_id') != refs['risk_id']: raise ValueError('Risk linkage')
            except (ValueError, TypeError, KeyError, InvalidOperation, OverflowError, RecursionError, HTTPException):
                excluded[form + '.invalid_or_unsupported_value'] += 1; continue
            if form in UNIQUE:
                key = (form, *(refs[k] if k in refs else values[k] for k in UNIQUE[form]))
                if key in seen: raise ValueError('Analyse: identite cible ambigue')
                seen.add(key)
            if r['id'] in known: raise ValueError('Analyse: identifiant source duplique')
            for k in META:
                if not legacy.blank(v.get(k)): metadata[form + '.' + k] += 1
            for k in supplied: defaults[form + '.' + k] += 1
            if form not in IMMUTABLE_CONFIG:
                values.update(source_type='import', validation_status='draft')
            item = dict(table=form, source_id=r['id'], source_status=r['status'], sha256=legacy.sha(r), values=values, references=refs)
            rows.append(item); known[r['id']] = item
    # Reject excessive simultaneous allocations in a draft mapping version.
    # Inclusive effective dates: start events are applied before same-day ends.
    # Incomplete allocations can remain drafts; no mapping is certified.
    mapping_events = {}
    for item in rows:
        if item['table']=='accounting.mapping_rule':
            v=item['values']; key=(item['references']['account_id'],v['statement_type'],v['mapping_version'])
            events=mapping_events.setdefault(key,[])
            events.append((v['valid_from'],0,v['allocation_ratio']))
            if v['valid_until'] is not None: events.append((v['valid_until'],1,-v['allocation_ratio']))
    for events in mapping_events.values():
        total=Decimal(0)
        for _,_,change in sorted(events):
            total+=change
            if total>1: raise ValueError('Mapping: allocations simultanees superieures a 100%')
    delivered = Counter()
    for item in rows:
        if item['table']=='operations.delivery':
            delivered[item['references']['order_line_id']] += item['values']['quantity']
    if any(quantity > known[sid]['values']['quantity'] for sid,quantity in delivered.items()):
        raise ValueError('Livraisons cumulees superieures a la commande : conserver le dossier pilote.')
    return {'rows': rows, 'report': {'counts': dict(Counter(r['table'] for r in rows)), 'excluded': dict(excluded),
            'source_metadata_not_transferred': dict(metadata), 'sql_defaults_applied': dict(defaults),
            'source_year_retained_in_pilot': True, 'approvals_transferred': False,
            'risk_or_legal_certified': False, 'tax_or_valuation_certified': False, 'forecast_recalculated': False, 'stock_or_receivables_certified': False, 'ownership_or_operational_metrics_certified': False, 'property_receipts_certified': False, 'kpis_recalculated': False, 'simulations_executed': False, 'reporting_payload_identifiers': 'pilot_source_ids', 'dashboard_configuration_activated': False, 'mapping_certified': False, 'financial_adjustments_approved': False, 'official_posting': False, 'full_migration': False}}


def insert(conn, plan, ids, company, wid, revision):
    for r in plan['rows']:
        table = r['table']
        if table not in TABLES or set(r['values']) != FIELDS[table] | (set() if table in IMMUTABLE_CONFIG else {'source_type', 'validation_status'}) or not set(r['references']) <= set(REFERENCES[table]):
            raise ValueError('Analyse: contrat SQL invalide')
        v = {**r['values'], 'company_id': company, **{k: ids[sid] for k, sid in r['references'].items()}}
        params = [f'CAST(:{k} AS jsonb)' if k in JSON_FIELDS.get(table, ()) and conn.dialect.name=='postgresql' else ':'+k for k in v]
        target = conn.execute(text(f'INSERT INTO {table} ({",".join(v)}) VALUES ({",".join(params)}) RETURNING id'), analytic.bound(conn, v)).scalar_one()
        ids[r['source_id']] = target
        conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:w,:r,:s,:t,:i,:status,:sha)'),
                     dict(w=wid, r=revision, s=r['source_id'], t=table, i=target, status=r['source_status'], sha=r['sha256']))

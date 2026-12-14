"""Offline form inventory regression; no production authorization."""
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools import v5_form_readiness as m


def main():
    r=m.build();s=r['summary']
    assert (s['forms'],s['fields'],s['families'])==(115,1645,20)
    assert (s['declared_relation_fields'],s['relation_fields_without_static_fk'])==(308,1)
    assert s['polymorphic_reference_review']==1
    assert (s['historical_missing_forms'],s['historical_missing_fields'],s['historical_metadata_divergences'])==(8,52,2)
    assert s['historical_explicit_service_forms']==25
    assert s['dedicated_windows']==42
    assert s['declared_window_routes']<=s['dedicated_windows']
    assert (s['related_navigation_forms'],s['related_navigation_links'],s['declared_related_navigation_routes'])==(91,111,111)
    assert s['navigation_forms']==109
    assert s['pilot_grid_create_forms']<=6 and s['pilot_grid_edit_forms']<=6
    assert not r['production_authorized'] and not r['physical_postgresql_verified'] and not r['runtime_verified']
    assert s['runtime_verified_forms']==0
    forms={x['form_code']:x for x in r['forms']}
    assert {x['path'] for x in forms['planning.scenario']['related_windows']}=={'budget-workbench','budget-builder','budget-approval','budget-dashboard'}
    assert {x['path'] for x in forms['planning.budget_line']['related_windows']}=={'budget-builder','budget-approval','budget-dashboard','budget-commitments'}
    assert {x['path'] for x in forms['operations.contract']['related_windows']}=={'management-center','budget-commitments'}
    assert {x['path'] for x in forms['operations.party']['related_windows']}=={'party-account-links','auxiliary-ledger','commercial-center'}
    assert {x['path'] for x in forms['tax.tax_payment']['related_windows']}=={'tax-calendar','fiscal-risk'}
    assert {x['path'] for x in forms['accounting.statement_snapshot']['related_windows']}=={'finance-center','financial-diagnostic','financial-scoring'}
    assert {x['path'] for x in forms['reporting.report_snapshot']['related_windows']}=={'financial-automation','reporting-center'}
    assert all({x['path'] for x in forms[code]['related_windows']}=={'governance-center'} for code in ["core.shareholder","core.director","core.participation","legal.agreement","legal.compliance_obligation","legal.assembly","legal.litigation","risk.register","risk.control","risk.control_test","risk.incident","risk.mitigation","risk.scorecard","risk.score_criterion"])
    assert all({x['path'] for x in forms[code]['related_windows']}=={'operations-center'} for code in ["operations.item","operations.order_header","operations.order_line","operations.delivery","operations.warehouse","operations.stock_movement","operations.stock_count","treasury.bank_account","treasury.bank_statement","treasury.cash_account","treasury.financing","treasury.debt_schedule","treasury.debt_payment","treasury.guarantee","treasury.covenant"])
    assert 'review_navigation_and_required_workflow' not in forms['operations.stock_movement']['remaining_checks']
    assert 'review_navigation_and_required_workflow' not in forms['operations.hr_metric']['remaining_checks']
    assert (s['register_only_forms'],s['unclassified_navigation_forms'],s['navigation_reviewed_forms'])==(6,0,115)
    assert {code for code,f in forms.items() if f['navigation_mode']=='register_only'}==set(["core.company","reference.economic_observation","reference.exchange_rate","local.group","local.sector","local.collaborator"])
    assert all(f['register_only_reason'] and 'verify_reference_register_access_and_scope' in f['remaining_checks'] for f in forms.values() if f['navigation_mode']=='register_only')
    assert all({x['path'] for x in forms[code]['related_windows']}=={'reporting-center'} for code in ["strategy.market_observation","strategy.objective","strategy.action_plan","planning.simulation_run","reporting.analysis_note","reporting.kpi_definition","reporting.kpi_result","reporting.dashboard_template","sector.intercompany_transaction","local.group_package","local.group_elimination","workflow.review_event"])
    assert all({x['path'] for x in forms[code]['related_windows']}=={'analysis-data-center'} for code in ["core.establishment","accounting.adjustment","tax.vat_detail","tax.tax_audit","operations.sales_detail","operations.cost_detail","operations.hr_metric","sector.production_metric","sector.service_metric"])
    assert all(x['route_declared'] for f in forms.values() for x in f['related_windows'])
    review=next(x for x in forms['workflow.review_event']['fields'] if x['field_key']=='record_id')
    assert review['relation_state']=='polymorphic_reference_review' and not review['foreign_keys']
    assert 'verify_reference_integrity_and_scope' in forms['workflow.review_event']['remaining_checks']
    assert all(not x['runtime_verified'] and 'runtime_recipe' in x['remaining_checks'] for x in forms.values())
    assert all(not x['runtime_verified'] for f in forms.values() for x in f['fields'])
    assert sum(x['fields'] for x in r['families'])==1645
    assert sum(x['forms'] for x in r['families'])==115
    assert json.dumps(r,sort_keys=True)==json.dumps(m.build(),sort_keys=True)
    print('PASS 115 forms / 1645 fields, static foreign keys and scope, explicit navigation, bounded historical contracts; no runtime certification')


if __name__=='__main__':main()

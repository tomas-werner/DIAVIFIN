"""RC05.1: coordinated read-only project workpaper in one fixture transaction.
No production DB, HTTP route, postings, new DDL, or implied certification.
The engines keep distinct grains and accounting bases; never sum milestones,
HT invoices, TTC settlements, class 6 expenses and capital acquisitions.
"""
from . import normalized_commercial_drafts as guard
from . import normalized_commercial_proposals as p
from . import normalized_budget_actual as budget
from . import normalized_project_cost as operations
from . import normalized_cost_price as cost
from . import normalized_project_forecast as forecast
from . import normalized_inventory_margin as inventory


def _require(ok, message):
    if not ok:
        p.fail(message)


def prepare(c, company, login, scenario, periods, project, account_rules,
            *, include_inventory=False, **cost_options):
    """Fresh evidence from all engines in the same physical transaction.
    All identifiers are fixture scope from the trusted caller. The underlying
    engines authorize the analyst or reviewer and validate company boundaries.
    """
    guard._guard(c)
    _require(type(include_inventory) is bool, 'Choix stock explicite requis')
    co, sid, pid = map(p.ident, (company, scenario, project))
    _require(isinstance(periods, (list, tuple)) and 1 <= len(periods) <= 36,
             'Horizon de 1 a 36 periodes requis')
    calc = cost.calculate(c, co, login, sid, periods, account_rules, **cost_options)
    ids = calc['period_ids']
    ops = [operations.report(c, co, login, sid, pe, pid) for pe in ids]
    comps = [budget.compare(c, co, login, sid, pe) for pe in ids]
    fs = forecast.prepare(c, co, login, sid, ids, pid, account_rules, **cost_options)
    _require(fs['cost_report_sha256'] == calc['sha256'], 'Source cout divergente')
    _require(fs['operations_sha256'] == ops[-1]['sha256'], 'Arrete operationnel divergent')
    _require(fs['monthly_budget_sha256'] == p.digest([x['sha256'] for x in comps]),
             'Source budgetaire divergente')
    for pe, comp, op in zip(ids, comps, ops):
        rows = [r for r in comp['rows'] if r['project_id'] == pid and r['account_code'].startswith('6')]
        _require((comp['company_id'], comp['scenario_id'], comp['period_id']) == (co, sid, pe)
                 and (op['company_id'], op['project_id'], op['scenario_id'], op['period_id']) == (co, pid, sid, pe)
                 and op['cost_ledger']['rows'] == rows, 'Grain analytique divergent')
    inv = inventory.prepare(c, co, login, sid, ids, pid, account_rules, **cost_options) if include_inventory else None
    if inv is not None:
        _require(inv['source_forecast_sha256'] == fs['sha256'] and inv['cost'] == fs['actual'],
                 'Source inventaire divergente')
    source = dict(schema='diavifin.v5.rc051.project-chain-source.v1', company_id=co,
                  project_id=pid, scenario_id=sid, period_ids=ids, currency='MAD',
                  start_date=calc['start_date'], cutoff=calc['end_date'],
                  budget_comparisons=comps, operations_by_month=ops, cost_report=calc,
                  forecast_source=fs, inventory_source=inv,
                  scope='current validated fixture records, not historical approval status',
                  production_authorized=False, postgresql_runtime_verified=False)
    source['sha256'] = p.digest(source)
    return source


def report(c, company, login, scenario, periods, project, account_rules,
           *, expected_source_sha256, include_inventory=False,
           forecast_assumptions=None, inventory_review=None, **cost_options):
    """Bind both workpapers to one explicitly reviewed evidence bundle.
    Missing reviews produce null results, never synthetic estimates. No writes.
    """
    src = prepare(c, company, login, scenario, periods, project, account_rules,
                  include_inventory=include_inventory, **cost_options)
    _require(expected_source_sha256 == src['sha256'], 'Sources communes modifiees: revoir le dossier')
    _require(include_inventory or inventory_review is None, 'Inventaire non demande')
    ids = src['period_ids']
    fp = None
    inv = None
    if forecast_assumptions is not None:
        fp = forecast.calculate(c, company, login, scenario, ids, project, account_rules,
                                assumptions=forecast_assumptions, **cost_options)
        _require(fp['source']['sha256'] == src['forecast_source']['sha256'], 'Prevision hors source commune')
        _require(fp['metrics']['actual_selected_cost'] == src['forecast_source']['actual']['total_selected_cost'],
                 'Cout de prevision divergent')
    if inventory_review is not None:
        inv = inventory.calculate(c, company, login, scenario, ids, project, account_rules,
                                  review=inventory_review, **cost_options)
        _require(inv['source_sha256'] == src['inventory_source']['sha256'], 'Stock hors source commune')
        _require(inv['metrics']['period_selected_cost'] == src['forecast_source']['actual']['total_selected_cost'],
                 'Cout de stock divergent')
    fresh = prepare(c, company, login, scenario, ids, project, account_rules,
                    include_inventory=include_inventory, **cost_options)
    _require(fresh['sha256'] == src['sha256'], 'Sources changees pendant le calcul')
    op = src['operations_by_month'][-1]
    result = dict(schema='diavifin.v5.rc051.project-chain.v1', company_id=src['company_id'],
                  project_id=src['project_id'], scenario_id=src['scenario_id'], period_ids=ids,
                  start_date=src['start_date'], cutoff=src['cutoff'], currency='MAD',
                  source=src, source_sha256=src['sha256'],
                  monthly_ledger=[dict(period_id=o['period_id'], start=o['period_start'], end=o['period_end'],
                                      **o['cost_ledger']) for o in src['operations_by_month']],
                  commercial_at_cutoff=dict(net_invoiced_ht=op['net_invoiced_ht_to_period_end'],
                                           payment_allocated_ttc=op['payment_allocated_ttc_to_period_end'],
                                           open_invoice_ttc=op['open_invoice_ttc_to_period_end']),
                  selected_cost=src['forecast_source']['actual']['total_selected_cost'],
                  forecast=fp, inventory=inv,
                  review_status=dict(forecast='calculated_not_certified' if fp else 'review_required',
                                     inventory='calculated_not_certified' if inv else 'review_required' if include_inventory else 'not_requested'),
                  measures_are_non_additive=True, contract_progress_not_summed=True,
                  actual_completeness_confirmed=False, certified_inventory_valuation=False,
                  realized_margin_certified=False, production_authorized=False,
                  postgresql_runtime_verified=False)
    result['sha256'] = p.digest(result)
    return result

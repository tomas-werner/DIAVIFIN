"""V0.8 focused controls for native planning records in the pilot transaction.
No projection approval or tax validation is implied. Legacy rows are not rewritten.
"""
from collections import Counter
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from fastapi import HTTPException
from .entry_controls import active_ref
from .modules.budgeting.domain import planning_rules as _rules

OPEN = {'OPEN_FIXED':'money','OPEN_BFR':'signed','OPEN_CASH':'signed','OPEN_DEBT':'money','OPEN_EQUITY':'signed'}
DRIVERS = {'SALES':'money','CASH_COST':'money','DEPR':'money','INTEREST':'money','TAX_RATE':'rate','END_BFR':'signed','CAPEX':'money','DEBT_DRAW':'money','DEBT_REPAY':'money','EQUITY_IN':'money','DIVIDENDS':'money'}
PREFIX='DF_PLAN_'
SCENARIO_CHILDREN={'planning.assumption','planning.budget_line','planning.revenue_driver','planning.cost_driver','planning.working_capital_driver','planning.capex_plan','planning.financing_plan','planning.cash_flow_plan','planning.simulation_run'}

def fail(msg):raise HTTPException(422,msg)
def when(v):
    try:return _rules.when(v)
    except _rules.PlanningValidationError as exc:fail(str(exc))
def amount(v,kind='signed'):
    try:return _rules.amount(v,kind)
    except _rules.PlanningValidationError as exc:fail(str(exc))
closed=_rules.closed
locked=_rules.locked
def revision(v):
    try:return _rules.revision(v)
    except _rules.PlanningValidationError as exc:fail(str(exc))
def same_unit(v,company):
    try:return _rules.same_unit(v,company)
    except _rules.PlanningValidationError as exc:fail(str(exc))
def changed_values(old,r):return not old or old[1].get('values')!=r.get('values') or old[1].get('deleted')!=r.get('deleted')
def is_managed(code,r):return code=='planning.assumption' and str(r['values'].get('code','')).startswith(PREFIX)
def keys(records):
    for code,r in records.values():
        if r.get('deleted'):continue
        v=r['values'];c=r.get('company')
        if code=='planning.scenario':yield (code,c,str(v.get('code','')),str(v.get('revision','')))
        if is_managed(code,r):yield (code,c,str(v.get('scenario_id','')),str(v.get('period_id') or ''),str(v.get('code','')))
        if code=='planning.budget_line':yield (code,c,str(v.get('scenario_id')),str(v.get('period_id')),str(v.get('account_id')),str(v.get('cost_center_id') or ''),str(v.get('project_id') or ''),str(v.get('plan_type')))
        if code=='valuation.model':yield (code,c,str(v.get('code')),str(v.get('version_no')))

BUDGET_REFERENCES = {'account_id':'accounting.account',
                     'cost_center_id':'core.cost_center','project_id':'core.project'}


def _enabled(row):
    return not row.get('deleted') and row['values'].get('active', True) in (True, 'true', '1')


def _budget_references(previous, records):
    # Validate the resulting graph, including changes to just the parent.
    # An unrelated edit must not rewrite or revalidate untouched legacy rows.
    disabled = {rid for rid, (code, ref) in records.items()
                if code in BUDGET_REFERENCES.values() and rid in previous
                and _enabled(previous[rid][1]) and not _enabled(ref)}
    for rid, (code, line) in records.items():
        if code != 'planning.budget_line' or line.get('deleted'):
            continue
        changed = previous.get(rid) != (code, line)
        for key, target in BUDGET_REFERENCES.items():
            value = line['values'].get(key)
            if key != 'account_id' and value in (None, ''):
                continue
            if changed or (isinstance(value, str) and value in disabled):
                ref = active_ref(records, value, target, line, year=False)
                if not _enabled(ref):
                    fail('Un compte, centre ou projet inactif ne peut pas porter une ligne budgétaire.')


def validate_planning_controls(previous,records):
    _budget_references(previous, records)
    before=Counter(keys(previous));after=Counter(keys(records))
    if any(n>1 and n>before[k] for k,n in after.items()):fail('Clé de scénario, hypothèse, budget ou valorisation en double.')
    for rid,(code,r) in records.items():
        old=previous.get(rid);v=r['values']
        if code=='planning.scenario' and changed_values(old,r):
            children=[(c,x) for c,x in records.values() if c in SCENARIO_CHILDREN and not x.get('deleted') and x['values'].get('scenario_id')==rid]
            if r.get('deleted'):
                if children:fail('Scénario utilisé par des hypothèses ou prévisions : suppression interdite.')
                continue
            if not str(v.get('code','')).strip() or not str(v.get('label','')).strip() or v.get('scenario_type') not in ('base','optimistic','pessimistic','stress','custom'):fail('Code, libellé ou type de scénario invalide.')
            revision(v.get('revision'));start,end=when(v.get('start_date')),when(v.get('end_date'))
            if start>end:fail('Horizon de scénario inversé.')
            if old and children and any(v.get(k)!=old[1]['values'].get(k) for k in ('start_date','end_date','code','revision')):fail('Scénario utilisé : créer une nouvelle version plutôt que modifier son horizon ou son identité.')
        if code not in ('planning.assumption','planning.budget_line','planning.cash_flow_plan','valuation.model','valuation.cash_flow'):continue
        managed=is_managed(code,r) or bool(old and is_managed(code,old[1]));check=managed or code!='planning.assumption'
        if not check or not changed_values(old,r):continue
        # core.company itself has no company FK in this pilot.
        company_pair=records.get(r.get('company'));company=company_pair[1] if company_pair and company_pair[0]=='core.company' and not company_pair[1].get('deleted') else None
        if not company:fail('Société de prévision absente.')
        if code in ('planning.assumption','planning.budget_line','planning.cash_flow_plan','valuation.cash_flow'):
            parent_code='valuation.model' if code=='valuation.cash_flow' else 'planning.scenario';fk='model_id' if code=='valuation.cash_flow' else 'scenario_id'
            if old:
                op=previous.get(old[1]['values'].get(fk))
                if op and locked(op[1]):fail('Version de prévision d’origine verrouillée.')
                if code!='valuation.cash_flow':
                    old_period=previous.get(old[1]['values'].get('period_id'));old_year=previous.get(old[1].get('year'))
                    if old_period and closed(old_period[1]) or old_year and closed(old_year[1]):fail('Période ou exercice d’origine clôturé.')
            if r.get('deleted'):continue
            parent=active_ref(records,v.get(fk),parent_code,r,year=False)
            pp=previous.get(parent['id'])
            if locked(parent) or pp and locked(pp[1]):fail('Version de prévision verrouillée.')
            if code=='valuation.cash_flow':
                if v.get('flow_type') not in ('fcff','fcfe','investment','terminal','other'):fail('Type de flux de valorisation invalide.')
                dt=when(v.get('flow_date'));origin=when(parent['values'].get('valuation_date'))
                if dt<origin or v['flow_type'] in ('fcff','fcfe','terminal') and dt==origin:fail('Date de flux incompatible avec la valorisation.')
                same_unit(v,company);amount(v.get('amount'));continue
            start,end=when(parent['values'].get('start_date')),when(parent['values'].get('end_date'))
            p=None
            if v.get('period_id'):
                p=active_ref(records,v['period_id'],'core.period',r)
                if p['values'].get('fiscal_year_id')!=r.get('year') or when(p['values'].get('start_date'))<start or when(p['values'].get('end_date'))>end or when(p['values'].get('start_date'))>when(p['values'].get('end_date')):fail('Période incompatible avec le scénario.')
                if closed(p):fail('Période clôturée.')
            y=records.get(r.get('year'));sy=records.get(parent.get('year'))
            if not y or y[0]!='core.fiscal_year' or closed(y[1]) or sy and closed(sy[1]):fail('Exercice de prévision absent ou clôturé.')
            if code=='planning.assumption':
                k=str(v.get('code',''))[len(PREFIX):];kind=OPEN.get(k) or DRIVERS.get(k)
                if not kind or (k in OPEN and p) or (k in DRIVERS and not p) or (k in OPEN and r.get('year')!=parent.get('year')):fail('Code ou période de l’hypothèse intégrée invalide.')
                if v.get('unit')!=('fraction' if kind=='rate' else company['values'].get('currency_code')) or not str(v.get('justification') or '').strip():fail('Unité et justification de l’hypothèse obligatoires.')
                amount(v.get('numeric_value'),kind)
            elif code=='planning.budget_line':
                if not p or v.get('plan_type') not in ('budget','forecast'):fail('Période et type de budget obligatoires.')
                same_unit(v,company);amount(v.get('amount'))
            else:
                if not p or v.get('direction') not in ('incoming','outgoing') or v.get('flow_class') not in ('operating','investing','financing','internal_transfer') or not str(v.get('label') or '').strip():fail('Période, sens, classe et libellé du flux requis.')
                dt=when(v.get('expected_date'))
                if not when(p['values'].get('start_date'))<=dt<=when(p['values'].get('end_date')):fail('Date de flux hors période.')
                same_unit(v,company);amount(v.get('amount'),'money')
        elif code=='valuation.model':
            children=[x for c,x in records.values() if c in ('valuation.cash_flow','valuation.comparable','valuation.adjustment') and not x.get('deleted') and x['values'].get('model_id')==rid]
            if r.get('deleted'):
                if children:fail('Modèle de valorisation utilisé : suppression interdite.')
                continue
            if not str(v.get('code') or '').strip() or v.get('method') not in ('dcf','multiples','nav','investment','other'):fail('Code et méthode de valorisation requis.')
            revision(v.get('version_no'));when(v.get('valuation_date'))
            active_ref(records,v.get('period_id'),'core.period',r)
            if v.get('scenario_id'):active_ref(records,v['scenario_id'],'planning.scenario',r,year=False)
            if old and children and any(v.get(k)!=old[1]['values'].get(k) for k in ('code','method','version_no','valuation_date')):fail('Modèle utilisé : créer une nouvelle version pour changer son identité, sa date ou sa méthode.')

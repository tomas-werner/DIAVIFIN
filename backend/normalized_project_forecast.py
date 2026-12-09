"""RC03.2: scenario-based project EAC, remaining commitments and margins.
Read-only guarded local recipe. No assumed contract HT, no invoice-to-cost
substitution, no inferred zero, no certified inventory or realized margin.
"""
from decimal import Decimal, ROUND_HALF_UP
from . import normalized_cost_price as cost, normalized_project_cost as ops
from . import normalized_budget_actual as b, normalized_commercial_proposals as p
from . import normalized_commercial_allocations as a, normalized_auxiliary_reconciliation as r


def _mapping(x, keys, message):
    if not isinstance(x,dict) or set(x)!=set(keys):p.fail(message)
    return x


def _nullable(x):return None if x is None else p.money(x)


def _sum(xs):
    xs=list(xs)
    return None if any(x is None for x in xs) else sum(xs,p.ZERO)


def _percent(n,d):
    return b._fmt((n/d*100).quantize(p.CENT,rounding=ROUND_HALF_UP)) if n is not None and d is not None and d>0 else None


def prepare(c,company,login,scenario,periods,project,account_rules,**cost_options):
    """Recalculate authoritative local snapshot; includes future-start contracts
    visible now (not proof of signature or historical status at cutoff)."""
    pid=p.ident(project);co=p.ident(company)
    report=cost.calculate(c,co,login,scenario,periods,account_rules,**cost_options)
    cost._project(c,co,pid)
    found=next((x for x in report['projects'] if x['project_id']==pid),None)
    actual=found or dict(project_id=pid,total_selected_cost=None,categories={},source_line_ids=[],unit_result=None)
    operational=ops.report(c,co,login,scenario,report['period_ids'][-1],pid)
    cutoff=p.day(report['end_date']);contracts=[];future_evidence=[]
    for ct in operational['contracts']:
        raw=a._valid(b._one(c,'operations.contract',co,ct['contract_id']))
        net=ct['net_invoiced_ht_to_period_end']
        # Complete eligible commercial scan, not completeness of actual invoices.
        if net is None and not ct['invoice_rows']:net='0.00'
        contracts.append(dict(contract_id=ct['contract_id'],reference=ct['reference'],start_date=ct['start_date'],source_document_id=raw['source_document_id'],amount_recorded=ct['amount_recorded'],net_invoiced_ht=net,future_start=False,invoice_ids=[x['invoice_id'] for x in ct['invoice_rows']]))
    refs={x['reference'] for x in contracts}
    for raw in r._rows(c,"SELECT * FROM operations.contract WHERE company_id=:co AND project_id=:pid AND contract_type='purchase' AND validation_status='validated' AND deleted_at IS NULL ORDER BY id",dict(co=co,pid=pid)):
        if p.day(raw['start_date'])<=cutoff:continue
        a._valid(raw);ref=p.string(raw['reference']);cid=p.ident(raw['id'])
        if ref in refs or raw['currency_code']!='MAD':p.fail('Marche futur divergent')
        if raw['end_date'] is not None and p.day(raw['end_date'])<p.day(raw['start_date']):p.fail('Dates marche futur incoherentes')
        a._scope(c,co,p.ident(raw['party_id']),'purchase');refs.add(ref);future_evidence.append(raw)
        contracts.append(dict(contract_id=cid,reference=ref,start_date=raw['start_date'],source_document_id=raw['source_document_id'],amount_recorded=b._fmt(_nullable(raw['amount'])),net_invoiced_ht=None,future_start=True,invoice_ids=[]))
    contracts.sort(key=lambda x:x['contract_id'])
    products=[];expenses=[];period_budgets=[];comps=[]
    for pe in report['period_ids']:
        comp=b.compare(c,co,login,scenario,pe);comps.append(comp['sha256'])
        for row in comp['rows']:
            if row['project_id']!=pid:continue
            if row['actual'] is not None:
                (products if row['account_code'].startswith('7') else expenses).append((Decimal(row['actual']),row['actual_line_ids']))
            if row['budget'] is not None and row['account_code'].startswith('6'):period_budgets.append(Decimal(row['budget']))
    source=dict(schema='diavifin.v5.rc032.forecast-source.v1',company_id=co,project_id=pid,scenario_id=p.ident(scenario),period_ids=report['period_ids'],start_date=report['start_date'],cutoff=report['end_date'],currency='MAD',actual=actual,contracts=contracts,company_unassigned_cost=report['totals']['unassigned'],excluded_cost_lines={k:[z for z in v if z['project_id'] in (None,pid)] for k,v in report['excluded'].items()},operation_issues=operational['issues'],class7_net_credit=b._fmt(-sum((x[0] for x in products),p.ZERO)) if products else None,class6_net_debit=b._fmt(sum((x[0] for x in expenses),p.ZERO)) if expenses else None,class7_line_ids=sorted({lid for _,ids in products for lid in ids}),class6_line_ids=sorted({lid for _,ids in expenses for lid in ids}),period_class6_budget=b._fmt(sum(period_budgets,p.ZERO)) if period_budgets else None,cost_report_sha256=report['sha256'],operations_sha256=operational['sha256'],future_contracts_sha256=p.digest(future_evidence),monthly_budget_sha256=p.digest(comps),source_scope='current validated records, not historical status; selected months and cost policy, not full project life')
    source['sha256']=p.digest(source);return source


def calculate(c,company,login,scenario,periods,project,account_rules,assumptions,**cost_options):
    """Explicit estimates, bound to freshly calculated sources. Remaining cost
    means incremental cost not already in selected actual; never calculated
    by subtracting invoices from ledger. No writes or production authorisation.
    """
    src=prepare(c,company,login,scenario,periods,project,account_rules,**cost_options)
    _mapping(assumptions,{'source_sha256','revision','reference','completion_date','coverage_confirmed','contract_estimates','other_estimates','budget_total','project_revenue_ht','unit_revenue_ht'},'Hypotheses de prevision incompletes')
    if assumptions['source_sha256']!=src['sha256']:p.fail('Sources modifiees: actualiser les hypotheses')
    p.ident(assumptions['revision']);p.string(assumptions['reference'],500)
    end=p.day(assumptions['completion_date'])
    if end<p.day(src['cutoff']):p.fail('Date de terminaison avant arrete')
    if type(assumptions['coverage_confirmed']) is not bool:p.fail('Confirmation explicite requise')
    estimates=assumptions['contract_estimates'];other=assumptions['other_estimates']
    _mapping(estimates,{x['contract_id'] for x in src['contracts']},'Chaque marche eligible doit etre examine')
    for key in estimates:p.ident(key)
    _mapping(other,cost.CATEGORIES,'Chaque categorie doit etre examinee')
    rows=[];issues=[];contract_rem=[];uncommitted=[];other_rem=[];invoice_gaps=[]
    for ct in src['contracts']:
        spec=_mapping(estimates[ct['contract_id']],{'commitment_confirmed','amount_basis','remaining_cost','reason'},'Hypothese marche invalide')
        if type(spec['commitment_confirmed']) is not bool or spec['amount_basis'] not in ('HT','TTC','unknown'):p.fail('Engagement ou base marche invalide')
        reason=p.string(spec['reason'],500);remaining=_nullable(spec['remaining_cost']);contract_rem.append(remaining)
        if remaining is None:issues.append(dict(kind='contract_remaining_unknown',contract_id=ct['contract_id']))
        if not spec['commitment_confirmed']:issues.append(dict(kind='commitment_not_confirmed',contract_id=ct['contract_id']))
        if spec['amount_basis']=='HT' and ct['amount_recorded'] is not None and spec['commitment_confirmed'] and ct['source_document_id'] is not None and not ct['future_start'] and ct['net_invoiced_ht'] is not None:
            gap=p.money(ct['amount_recorded'])-b._signed(ct['net_invoiced_ht']);invoice_gaps.append(max(gap,p.ZERO))
            over=max(-gap,p.ZERO)
            if over:issues.append(dict(kind='net_invoiced_above_contract',contract_id=ct['contract_id'],amount=b._fmt(over)))
        else:
            gap=over=None;invoice_gaps.append(None);issues.append(dict(kind='contract_balance_not_comparable',contract_id=ct['contract_id']))
        if ct['future_start']:
            issues.append(dict(kind='future_start_contract',contract_id=ct['contract_id']))
            if p.day(ct['start_date'])>end and remaining is not None and remaining>0:p.fail('Cout futur sur marche demarrant apres la terminaison')
        rows.append(dict(**ct,commitment_confirmed=spec['commitment_confirmed'],amount_basis=spec['amount_basis'],remaining_cost=b._fmt(remaining),remaining_to_invoice_ht=b._fmt(max(gap,p.ZERO)) if gap is not None else None,over_invoiced_ht=b._fmt(over),reason=reason))
    categories=[]
    for cat in sorted(cost.CATEGORIES):
        spec=_mapping(other[cat],{'to_engage','other_remaining','reason'},'Hypothese hors marche invalide')
        eng=_nullable(spec['to_engage']);oth=_nullable(spec['other_remaining']);reason=p.string(spec['reason'],500)
        uncommitted.append(eng);other_rem.append(oth)
        if eng is None or oth is None:issues.append(dict(kind='remaining_category_unknown',category=cat))
        categories.append(dict(category=cat,to_engage=b._fmt(eng),other_remaining=b._fmt(oth),reason=reason))
    booked=b._signed(src['actual']['total_selected_cost']) if src['actual']['total_selected_cost'] is not None else None
    if booked is not None and booked<0:p.fail('Cout selectionne negatif: revue necessaire')
    if booked is None:issues.append(dict(kind='actual_cost_missing'))
    if not assumptions['coverage_confirmed']:issues.append(dict(kind='scope_not_confirmed'))
    if src['company_unassigned_cost'] is not None:issues.append(dict(kind='company_unassigned_cost_review',amount=src['company_unassigned_cost']))
    if any(src['excluded_cost_lines'].values()):issues.append(dict(kind='excluded_cost_lines_review'))
    committed=_sum(contract_rem);engage=_sum(uncommitted);oth=_sum(other_rem)
    remaining=_sum([committed,engage,oth]);eac=booked+remaining if booked is not None and remaining is not None and assumptions['coverage_confirmed'] else None
    # Unconfirmed commitments remain estimates, not signed commitments. Keep
    # separate totals; unknown values prevent a complete aggregate.
    confirmed=_sum([_nullable(x['remaining_cost']) for x in rows if x['commitment_confirmed']]);not_confirmed=_sum([_nullable(x['remaining_cost']) for x in rows if not x['commitment_confirmed']])
    budget=_nullable(assumptions['budget_total']);delta=eac-budget if eac is not None and budget is not None else None
    unit_plan=src['actual']['unit_result'];units=[];unit_rev=assumptions['unit_revenue_ht'];project_rev=assumptions['project_revenue_ht']
    if unit_plan is not None:
        if project_rev is not None:p.fail('Recettes projet et unitaires ne doivent pas se cumuler')
        _mapping(unit_rev,{x['key'] for x in unit_plan['units']},'Recette attendue pour chaque unite, meme inconnue')
        revenue=_sum(_nullable(v) for v in unit_rev.values())
        split=cost._split(remaining,{x['key']:x['weight'] for x in unit_plan['units']}) if eac is not None else {}
        for u in unit_plan['units']:
            rev=_nullable(unit_rev[u['key']]);actual=b._signed(u['allocated_cost']) if u['allocated_cost'] is not None else None
            total=actual+split[u['key']] if eac is not None else None
            margin=rev-total if rev is not None and total is not None else None
            units.append(dict(key=u['key'],label=u['label'],weight=u['weight'],actual_cost=b._fmt(actual),remaining_cost=b._fmt(split.get(u['key'])),eac=b._fmt(total),revenue_ht=b._fmt(rev),margin=b._fmt(margin),margin_pct=_percent(margin,rev)))
        if eac is not None and sum((Decimal(x['eac']) for x in units),p.ZERO)!=eac:p.fail('Ventilation EAC non conservee')
        if unit_plan['issues']:issues.append(dict(kind='unit_scope_review',issues=unit_plan['issues']))
    else:
        if unit_rev is not None:p.fail('Plan unitaire absent')
        revenue=_nullable(project_rev)
    if revenue is None:issues.append(dict(kind='revenue_forecast_incomplete'))
    margin=revenue-eac if revenue is not None and eac is not None else None
    if margin is not None and units and sum((Decimal(x['margin']) for x in units),p.ZERO)!=margin:p.fail('Marges unitaires non conservees')
    result=dict(schema='diavifin.v5.rc032.project-forecast.v1',company_id=src['company_id'],project_id=src['project_id'],scenario_id=src['scenario_id'],currency='MAD',cutoff=src['cutoff'],completion_date=end.isoformat(),revision=assumptions['revision'],reference=assumptions['reference'],coverage_confirmed_by_request=assumptions['coverage_confirmed'],source=src,contract_estimates=rows,other_estimates=categories,unit_estimates=units,metrics=dict(actual_selected_cost=b._fmt(booked),contract_remaining_cost=b._fmt(committed),confirmed_commitment_remaining_cost=b._fmt(confirmed),unconfirmed_contract_remaining_cost=b._fmt(not_confirmed),additional_to_engage=b._fmt(engage),other_remaining_cost=b._fmt(oth),remaining_cost=b._fmt(remaining),cost_at_completion=b._fmt(eac),budget_total_manual=b._fmt(budget),cost_variance=b._fmt(delta),cost_variance_pct=_percent(delta,budget),remaining_to_invoice_ht=b._fmt(_sum(invoice_gaps)) if rows else '0.00',known_remaining_to_invoice_ht=b._fmt(sum((x for x in invoice_gaps if x is not None),p.ZERO)) if any(x is not None for x in invoice_gaps) else None,revenue_at_completion_ht=b._fmt(revenue),forecast_margin=b._fmt(margin),forecast_margin_pct=_percent(margin,revenue),realized_margin=None),issues=issues,forecast_basis='manual incremental cost and HT revenue estimates, no certified full-life coverage',cost_scope_certified=False,realized_margin_certified=False,assumptions_persisted=False,production_authorized=False,postgresql_runtime_verified=False,assumptions_sha256=p.digest(assumptions))
    result['sha256']=p.digest(result);return result

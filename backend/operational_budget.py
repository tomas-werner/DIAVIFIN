"""V5 operational budgets: native sales/cost assumptions -> monthly budget.

No new register, no approval, no accounting entry or cash-flow generation.
Prices/costs are assumed to be accounting amounts excluding recoverable tax;
the source forms have no tax-basis field. No tax rate or stock policy inferred.
Each native driver is used at most once per proposal. Explicit mappings
respect existing source account/analytic references. Calculated contributions
are rounded to cents before aggregation at the existing budget-line grain.
"""
from collections import defaultdict, Counter
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, StrictStr
from . import budget_builder as b, collaboration as c, accounting_ledger as l
from . import planning_controls as pc, statement_builder as sb, analytic_budget as ab

router=APIRouter(prefix='/api/collab',tags=['operational-budget'])
ENGINE='diavifin.operational-budget.v5.design.v1'
SALES='planning.revenue_driver'
COST='planning.cost_driver'
MAX_DRIVERS=500
ZERO=Decimal(0)
ONE=Decimal(1)

class Mapping(b.StrictBody):
    source_id: b.ID
    account_id: b.ID
    project_id: b.ID | None=None
    cost_center_id: b.ID | None=None

class Proposal(b.Selection):
    mappings: Annotated[list[Mapping],Field(min_length=1,max_length=MAX_DRIVERS)]

class Apply(Proposal):
    digest: Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]

def number(v,key,default=None,signed=False):
    value=v.get(key)
    if value is None or value=='':
        if default is None:
            b.fail('Hypothèse manquante : '+key)
        return default
    return pc.amount(value,'signed' if signed else 'money')

def factor(v,key,default,low,high):
    n=number(v,key,default,signed=True)
    if not low<=n<=high:
        b.fail('Coefficient hors limites : '+key)
    return n

def cents(n):
    n=n.quantize(b.CENT,rounding=ROUND_HALF_UP)
    pc.amount(str(n))
    return n if n else ZERO.quantize(b.CENT)

def drivers(rec,co,scenario,year,periods):
    ids={p['id'] for _,_,p in periods}
    selected=[];outside=[]
    for form,r in rec.values():
        if form not in (SALES,COST) or r.get('deleted') or r['values'].get('scenario_id')!=scenario['id']:
            continue
        v=r['values']
        if r.get('company')!=co['id'] or r.get('year')!=year['id'] or r['status'] not in b.WORK:
            b.fail('Hypothèse hors société, exercice ou statut exploitable.')
        p=l.row(l.PERIOD,rec,v.get('period_id'),co['id'],year['id'])
        if p['id'] not in ids:
            outside.append(dict(id=r['id'],form=form,period_id=p['id'],reason='outside_monthly_horizon'))
            continue
        selected.append((form,r))
    if len(selected)+len(outside)>MAX_DRIVERS:
        b.fail('Trop d’hypothèses pour ce scénario.',413)
    return sorted(selected,key=lambda x:(x[0],x[1]['values']['period_id'],x[1]['id'])),sorted(outside,key=lambda x:x['id'])

def source_list(state,cid,body):
    rec,co,s,y,periods=b.horizon(state,cid,body.scenario_id)
    rows,outside=drivers(rec,co,s,y,periods)
    # Display raw assumptions, including incomplete ones. Refuse missing
    # inputs only when the corresponding source is selected for calculation.
    return dict(engine=ENGINE,revision=body.revision,scenario=ab.brief(s),year_id=y['id'],
                currency='MAD',plan_type=body.plan_type,
                periods=[ab.brief(p) for _,_,p in periods],
                sources=[dict(id=r['id'],form=form,status=r['status'],values=r['values']) for form,r in rows],
                outside=outside,production_authorized=False)

def mapped_value(v,key,choice):
    existing=v.get(key) or None
    if existing is not None and existing!=choice:
        b.fail('Affectation incompatible avec l’hypothèse : '+key)
    return choice

def calculate_driver(form,v):
    if v.get('currency_code')!='MAD':
        b.fail('Hypothèse en devise non comparable : MAD requis.')
    if form==SALES:
        volume=number(v,'volume')
        price=number(v,'unit_price')
        discount=factor(v,'discount_rate',ZERO,ZERO,ONE)
        growth=factor(v,'growth_rate',ZERO,-ONE,Decimal(10))
        season=factor(v,'seasonality_factor',ONE,ZERO,Decimal(10))
        effective=volume*(ONE+growth)*season
        base=effective*price
        net=base*(ONE-discount)
        return 'commercial',-cents(net),dict(volume=b.fmt(volume),unit_price=b.fmt(price),
            growth_rate=b.fmt(growth),seasonality_factor=b.fmt(season),discount_rate=b.fmt(discount),
            effective_volume=b.fmt(effective),gross_sales=b.fmt(cents(base)),
            net_sales=b.fmt(cents(net)))
    kind=v.get('cost_type')
    required={'fixed':('fixed_amount',),'variable':('variable_unit_cost','volume'),
              'mixed':('fixed_amount','variable_unit_cost','volume'),
              'payroll':('fte','cost_per_fte')}.get(kind)
    if required is None:
        b.fail('Type de charge inconnu.')
    all_fields=('fixed_amount','variable_unit_cost','volume','fte','cost_per_fte')
    values={}
    for key in all_fields:
        values[key]=number(v,key,None if key in required else ZERO)
        if key not in required and values[key]!=ZERO:
            b.fail('Composante incompatible avec le type de charge : '+key)
    fixed=values['fixed_amount']
    variable=values['variable_unit_cost']*values['volume']
    payroll=values['fte']*values['cost_per_fte']
    inflation=factor(v,'inflation_rate',ZERO,-ONE,Decimal(10))
    base=fixed+variable+payroll
    return kind,cents(base*(ONE+inflation)),dict(
        **{k:b.fmt(x) for k,x in values.items()},inflation_rate=b.fmt(inflation),
        fixed_component=b.fmt(cents(fixed)),variable_component=b.fmt(cents(variable)),
        payroll_component=b.fmt(cents(payroll)),base_cost=b.fmt(cents(base)))

def proposal(state,cid,body):
    rec,co,s,y,periods=b.horizon(state,cid,body.scenario_id)
    if s['status']!='draft' or pc.closed(y) or any(pc.closed(p) for _,_,p in periods):
        b.fail('Scénario de travail et périodes ouvertes requis.')
    rows,outside=drivers(rec,co,s,y,periods)
    known={r['id']:(form,r) for form,r in rows}
    native,other=b.native_rows(rec,co,s,y,periods,body.plan_type)
    seen=set();groups=defaultdict(list);evidence=[]
    for m in sorted(body.mappings,key=lambda x:x.source_id):
        if m.source_id in seen:
            b.fail('Hypothèse sélectionnée plusieurs fois.')
        seen.add(m.source_id)
        if m.source_id not in known:
            b.fail('Hypothèse absente ou hors horizon.')
        form,r=known[m.source_id];v=r['values']
        aid=mapped_value(v,'account_id',m.account_id) if form==COST else m.account_id
        pid=mapped_value(v,'project_id',m.project_id) if form==SALES else m.project_id
        center=mapped_value(v,'cost_center_id',m.cost_center_id) if form==COST else m.cost_center_id
        key,code=b.grain(rec,cid,aid,pid,center)
        l.line_axes(rec,{'project_id':pid,'cost_center_id':center},cid,new_assignment=True)
        if (form==SALES and not code.startswith(('711','712'))) or (form==COST and not code.startswith('6')):
            b.fail('Compte de ventes 711/712 ou compte de charges classe 6 requis selon la source.')
        if form==SALES and v.get('item_id'):
            l.row('operations.item',rec,v['item_id'],cid)
        kind,amount,details=calculate_driver(form,v)
        family='commercial' if form==SALES else 'personnel' if kind=='payroll' or code.startswith('617') else 'achats_consommes' if code.startswith(('611','612')) else 'charges'
        contribution=dict(source_id=r['id'],form=form,source_status=r['status'],source_sha256=sb.digest(r),
            period_id=v['period_id'],account_id=key[0],account_code=code,project_id=key[1] or None,
            cost_center_id=key[2] or None,family=family,method=kind,amount=b.fmt(amount),calculation=details)
        evidence.append(contribution);groups[(v['period_id'],*key)].append(contribution)
    lines=[];conflicts=[];family_totals=defaultdict(lambda:ZERO)
    for x in evidence:
        family_totals[x['family']]+=Decimal(x['amount'])
    for (period,aid,pid,center),sources in sorted(groups.items()):
        key=(period,aid,pid,center)
        if key in native:
            conflicts.append(dict(kind='existing_monthly_line',record_id=native[key][0]['id'],
                period_id=period,account_id=aid,project_id=pid or None,cost_center_id=center or None))
        overlapping=[r['id'] for r in other if (r['account_id'],r['project_id'] or '',r['cost_center_id'] or '')==(aid,pid,center)]
        if overlapping:
            conflicts.append(dict(kind='non_monthly_source',period_id=period,account_id=aid,record_ids=sorted(overlapping)))
        amount=cents(sum((Decimal(x['amount']) for x in sources),ZERO))
        # Persist an explicit source-ID list and a digest in the existing
        # justification. No hidden side table and no truncated provenance.
        trace='Budget opérationnel | '+sb.digest(sources)+' | Sources : '+','.join(x['source_id'] for x in sources)
        if len(trace)>4000:
            b.fail('Trop de sources sur une ligne : répartir les hypothèses par axes.',413)
        lines.append(dict(scenario_id=s['id'],period_id=period,account_id=aid,project_id=pid or None,
            cost_center_id=center or None,plan_type=body.plan_type,amount=b.fmt(amount),
            currency_code='MAD',fx_rate_to_base='1',justification=trace))
    omitted=sorted(set(known)-seen)
    # Empty family stays unknown, not zero. Result is only the selected
    # operating contribution, not a CPC or certified annual budget.
    expense_values=[v for k,v in family_totals.items() if k!='commercial']
    revenue=-family_totals['commercial'] if 'commercial' in family_totals else None
    expenses=sum(expense_values,ZERO) if expense_values else None
    totals=dict(products=b.fmt(revenue),charges=b.fmt(expenses),
                result=b.fmt(revenue-expenses if revenue is not None and expenses is not None else None),
                by_family={k:b.fmt(-v if k=='commercial' else v) for k,v in sorted(family_totals.items())})
    result=dict(engine=ENGINE,company_id=cid,scenario_id=s['id'],year_id=y['id'],revision=body.revision,
        plan_type=body.plan_type,currency='MAD',periods=[ab.brief(p) for _,_,p in periods],
        source_count=len(evidence),source_coverage=dict(selected=len(evidence),available=len(known),
            omitted_source_ids=omitted,outside=outside),contributions=evidence,lines=lines,totals=totals,
        conflicts=conflicts,can_create=not conflicts,workflow_status='draft',
        complete_budget_certified=False,production_authorized=False,
        note='Montants de gestion hors TVA récupérable supposés. Achats consommés, pas commandes ni paiements. Facteurs appliqués une seule fois à une base non ajustée. Pas de calcul de stocks ni de BFR.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/operational-budget/sources',dependencies=[Depends(c.write_guard)])
def sources(wid:str,body:b.Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return source_list(state,sp['company_id'],body)

@router.post('/workspaces/{wid}/operational-budget/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Proposal,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return proposal(state,sp['company_id'],body)

@router.post('/workspaces/{wid}/operational-budget/create-drafts',dependencies=[Depends(c.write_guard)])
def create(wid:str,body:Apply,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision)
        if role not in ('editor','reviewer'):
            b.fail('Lecture seule.',403)
        result=proposal(state,sp['company_id'],body)
        if result['digest']!=body.digest or not result['can_create']:
            b.fail('Hypothèses modifiées ou budget existant : actualiser.',409)
        stamp=datetime.now(timezone.utc).isoformat();ids=[]
        for values in result['lines']:
            rid=str(uuid4());ids.append(rid)
            state['rows'].setdefault(b.LINE,[]).append(dict(id=rid,company=sp['company_id'],year=result['year_id'],
                status='draft',version=1,created=stamp,updated=stamp,values=values))
        committed=c.commit_workspace(conn,sp,role,user,state)
        response.headers['Cache-Control']='no-store'
        return dict(revision=committed['revision'],created_count=len(ids),record_ids=ids,status='draft',
                    production_authorized=False)

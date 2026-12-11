"""Budget commitment design report, read-only on the authoritative pilot.

Contract amounts have no proven HT/TTC basis or year allocation. Neither
certifications, invoices nor payments are added to ledger actuals. Each
remaining commitment is a documented estimate in the budget cost basis,
net of costs already recognized through the cutoff. Not an accounting entry,
historical status reconstruction, or production-ready contract register.
"""
from collections import Counter
from decimal import Decimal
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, StrictBool, StrictInt, StrictStr
from . import budget_builder as b, analytic_budget as a, collaboration as c
from . import accounting_ledger as l, planning_controls as pc, statement_builder as sb
from . import market_commitment_evidence as me, market_detail_design as md

router=APIRouter(prefix='/api/collab', tags=['budget-commitments'])
ENGINE='diavifin.budget-commitments.v5.design.v1'
LIMIT=150
Money=Annotated[StrictStr,Field(pattern=r'^[0-9]{1,12}(\.[0-9]{1,4})?$',max_length=17)]
Reason=Annotated[StrictStr,Field(min_length=1,max_length=500)]

class Selection(b.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    scenario_id:b.ID
    project_id:b.ID
    cutoff_period_id:b.ID
    budget_scope:Literal['working','approved']='working'

class MarketDetail(Selection):
    contract_id:b.ID
    source_digest:Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}
    contract_id:b.ID
    remaining_cost:Money
    reason:Reason

class Calculation(Selection):
    source_digest:Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]
    estimates:list[Estimate]=Field(max_length=LIMIT)
    other_commitments:Money
    other_reason:Reason
    coverage_confirmed:StrictBool
    coverage_reason:Reason

def total(values):
    values=list(values)
    return sum(values,Decimal(0)) if values else None

def source(state,cid,body):
    rec,co,s,y,periods=b.horizon(state,cid,body.scenario_id)
    project=l.row('core.project',rec,body.project_id,cid)
    ids=[p['id'] for _,_,p in periods]
    if body.cutoff_period_id not in ids:b.fail('Arrêté hors horizon.')
    if body.budget_scope=='approved' and s['status']!='approved':
        b.fail('Scénario non approuvé : utiliser le périmètre de travail.')
    cutoff=ids.index(body.cutoff_period_id)
    native,other=b.native_rows(rec,co,s,y,periods,'budget')
    if any(r['project_id']==project['id'] and
           l.val(l.row(l.ACCOUNT,rec,r['account_id'],cid),'code').startswith('6') for r in other):
        b.fail('Isoler les lignes de charges non mensuelles du projet avant comparaison.')
    selected={(pid,aid,center):(r,amt) for (pid,aid,proj,center),(r,amt,code) in native.items()
              if proj==project['id'] and code.startswith('6') and
              (body.budget_scope=='working' or r['status']=='approved')}
    grains={(aid,center) for pid,aid,center in selected}
    monthly=[]
    for i,(_,_,p) in enumerate(periods):
        here=[(r,amt) for (pid,aid,center),(r,amt) in selected.items() if pid==p['id']]
        report=None
        if i<=cutoff:
            report=a.report(state,cid,a.Request(revision=body.revision,scenario_id=s['id'],period_id=p['id'],
                                               plan_type='budget',budget_scope=body.budget_scope))
        actual=[r for r in report['rows'] if r['project_id']==project['id'] and
                r['account_code'].startswith('6') and r['actual'] is not None] if report else []
        unassigned=[Decimal(r['actual']) for r in report['rows'] if not r['project_id'] and
                    r['account_code'].startswith('6') and r['actual'] is not None] if report else []
        monthly.append(dict(period=a.brief(p),budget=b.fmt(total(amt for _,amt in here)),
                            budget_ids=sorted(r['id'] for r,_ in here),
                            missing_budget_grains=len(grains)-len(here),
                            actual=b.fmt(total(Decimal(r['actual']) for r in actual)),
                            actual_line_ids=sorted(i for r in actual for i in r['actual_line_ids']),
                            unassigned_actual_company=b.fmt(total(unassigned)),
                            excluded_company=report['excluded'] if report else None,
                            actual_in_scope=report is not None))
    contracts=[];excluded=Counter();seen=set()
    linked={}
    for form,r in rec.values():
        if form not in ('operations.invoice','sector.project_progress') or not l.active(r) or r.get('company')!=cid:continue
        contract=l.val(r,'contract_id')
        if not isinstance(contract,str) or not contract:continue
        counts=linked.setdefault(contract,Counter())
        counts[form]+=1
    for r in a.live(rec,'operations.contract',cid):
        if l.val(r,'project_id')!=project['id']:continue
        if l.val(r,'contract_type')!='purchase':
            excluded['non_purchase']+=1;continue
        if r['status']!='approved':
            excluded['not_approved']+=1;continue
        ref=l.val(r,'reference')
        if not l.text(ref,250) or ref.strip().casefold() in seen:
            b.fail('Référence de marché absente ou dupliquée.')
        seen.add(ref.strip().casefold())
        start=pc.when(l.val(r,'start_date'))
        end=l.val(r,'end_date')
        if end and pc.when(end)<start:b.fail('Dates du marché incohérentes.')
        raw=l.val(r,'amount')
        recorded=pc.amount(raw,'money') if raw not in (None,'') else None
        counts=linked.get(r['id'],{})
        contracts.append(dict(id=r['id'],reference=ref,start_date=start.isoformat(),end_date=end or None,
                              recorded_amount=b.fmt(recorded),recorded_currency=l.val(r,'currency_code'),
                              amount_basis='unknown',source_document_id=l.val(r,'source_document_id'),
                              future_start=start>periods[cutoff][1],after_horizon=start>periods[-1][1],
                              invoice_records=counts.get('operations.invoice',0),
                              progress_records=counts.get('sector.project_progress',0),
                              record_digest=sb.digest(r)))
    if len(contracts)>LIMIT:b.fail('Trop de marchés pour cette simulation.',413)
    contracts.sort(key=lambda r:r['id'])
    evidence=me.evidence(rec,cid,project['id'],contracts,periods[cutoff][1])
    for ct in contracts:
        ct['documentary_evidence']=evidence[ct['id']]
    result=dict(engine=ENGINE,company_id=cid,year_id=y['id'],project=a.brief(project),
                scenario=a.brief(s),revision=body.revision,budget_scope=body.budget_scope,
                cutoff=periods[cutoff][1].isoformat(),horizon_start=periods[0][0].isoformat(),
                horizon_end=periods[-1][1].isoformat(),cutoff_period_id=body.cutoff_period_id,
                currency='MAD',monthly=monthly,contracts=contracts,excluded_contracts=dict(excluded),
                budget_entered=b.fmt(total(Decimal(r['budget']) for r in monthly if r['budget'] is not None)),
                actual_entered=b.fmt(total(Decimal(r['actual']) for r in monthly if r['actual'] is not None)),
                budget_missing_grains=sum(r['missing_budget_grains'] for r in monthly),
                actual_scope='approved_controlled_class_6_project_only',
                contract_scope='current_approved_purchase_contracts_all_dates',
                production_authorized=False,
                note='Charges de classe 6 du projet sur l’horizon sélectionné. Réalisé contrôlé jusqu’à l’arrêté, sans zéro implicite. Marchés approuvés actuels, toutes dates ; leurs montants ne sont pas assimilés à du HT. Les compteurs de pièces liées couvrent les fiches actives de tous statuts. Le détail documentaire à l’arrêté sépare factures, avoirs et règlements affectés ; il n’est pas ajouté au réalisé comptable.')
    result['digest']=sb.digest(result)
    return result

def metrics(budget,actual,remaining,other,confirmed):
    """Signed availability; retain overspend separately from available amount."""
    committed=remaining+other
    consumed=actual+committed if actual is not None else None
    available=budget-consumed if confirmed and budget is not None and consumed is not None else None
    return dict(remaining_contract_cost=b.fmt(remaining),other_commitments=b.fmt(other),
                remaining_commitments=b.fmt(committed),actual_plus_commitments=b.fmt(consumed),
                budget_available_signed=b.fmt(available),
                available_to_engage=b.fmt(max(available,Decimal(0))) if available is not None else None,
                overcommitted=b.fmt(max(-available,Decimal(0))) if available is not None else None)

def simulate(src,body):
    if src['digest']!=body.source_digest:b.fail('Sources modifiées : recalculer la situation.',409)
    estimates={x.contract_id:x for x in body.estimates}
    if len(estimates)!=len(body.estimates) or set(estimates)!={r['id'] for r in src['contracts']}:
        b.fail('Une estimation unique et justifiée pour chaque marché approuvé est requise.')
    def reason(v):
        if not v.strip():b.fail('Justification non vide obligatoire.')
        return v.strip()
    rows=[]
    for ct in src['contracts']:
        e=estimates[ct['id']];amount=pc.amount(e.remaining_cost,'money')
        if ct['after_horizon'] and amount!=0:
            b.fail('Marché commençant après l’horizon : aucun coût restant sur cet horizon.')
        rows.append(dict(contract_id=ct['id'],reference=ct['reference'],remaining_cost=b.fmt(amount),reason=reason(e.reason)))
    remaining=sum((Decimal(r['remaining_cost']) for r in rows),Decimal(0))
    other=pc.amount(body.other_commitments,'money')
    budget=Decimal(src['budget_entered']) if src['budget_entered'] is not None else None
    actual=Decimal(src['actual_entered']) if src['actual_entered'] is not None else None
    result=dict(source_digest=src['digest'],revision=src['revision'],estimates=rows,
                other_reason=reason(body.other_reason),coverage_confirmed_by_operator=body.coverage_confirmed,
                coverage_reason=reason(body.coverage_reason),
                metrics=metrics(budget,actual,remaining,other,body.coverage_confirmed),
                result_type='conditional_design_simulation',production_authorized=False,
                note='Hypothèses non enregistrées : coûts engagés restant à reconnaître sur l’horizon, en MAD et sur la même base que les charges comptables, nets du réalisé déjà inclus. Autres engagements hors marchés sans chevauchement. Le disponible ne vaut pas autorisation de dépense. Aucun coût de stock, CAPEX ou décaissement inféré.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/budget-commitments/source',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return source(state,sp['company_id'],body)

@router.post('/workspaces/{wid}/budget-commitments/simulate',dependencies=[Depends(c.write_guard)])
def calculate(wid:str,body:Calculation,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return simulate(source(state,sp['company_id'],body),body)
)]
    snapshot:md.Snapshot

class Estimate(b.StrictBody):
    contract_id:b.ID
    remaining_cost:Money
    reason:Reason

class Calculation(Selection):
    source_digest:Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]
    estimates:list[Estimate]=Field(max_length=LIMIT)
    other_commitments:Money
    other_reason:Reason
    coverage_confirmed:StrictBool
    coverage_reason:Reason

def total(values):
    values=list(values)
    return sum(values,Decimal(0)) if values else None

def source(state,cid,body):
    rec,co,s,y,periods=b.horizon(state,cid,body.scenario_id)
    project=l.row('core.project',rec,body.project_id,cid)
    ids=[p['id'] for _,_,p in periods]
    if body.cutoff_period_id not in ids:b.fail('Arrêté hors horizon.')
    if body.budget_scope=='approved' and s['status']!='approved':
        b.fail('Scénario non approuvé : utiliser le périmètre de travail.')
    cutoff=ids.index(body.cutoff_period_id)
    native,other=b.native_rows(rec,co,s,y,periods,'budget')
    if any(r['project_id']==project['id'] and
           l.val(l.row(l.ACCOUNT,rec,r['account_id'],cid),'code').startswith('6') for r in other):
        b.fail('Isoler les lignes de charges non mensuelles du projet avant comparaison.')
    selected={(pid,aid,center):(r,amt) for (pid,aid,proj,center),(r,amt,code) in native.items()
              if proj==project['id'] and code.startswith('6') and
              (body.budget_scope=='working' or r['status']=='approved')}
    grains={(aid,center) for pid,aid,center in selected}
    monthly=[]
    for i,(_,_,p) in enumerate(periods):
        here=[(r,amt) for (pid,aid,center),(r,amt) in selected.items() if pid==p['id']]
        report=None
        if i<=cutoff:
            report=a.report(state,cid,a.Request(revision=body.revision,scenario_id=s['id'],period_id=p['id'],
                                               plan_type='budget',budget_scope=body.budget_scope))
        actual=[r for r in report['rows'] if r['project_id']==project['id'] and
                r['account_code'].startswith('6') and r['actual'] is not None] if report else []
        unassigned=[Decimal(r['actual']) for r in report['rows'] if not r['project_id'] and
                    r['account_code'].startswith('6') and r['actual'] is not None] if report else []
        monthly.append(dict(period=a.brief(p),budget=b.fmt(total(amt for _,amt in here)),
                            budget_ids=sorted(r['id'] for r,_ in here),
                            missing_budget_grains=len(grains)-len(here),
                            actual=b.fmt(total(Decimal(r['actual']) for r in actual)),
                            actual_line_ids=sorted(i for r in actual for i in r['actual_line_ids']),
                            unassigned_actual_company=b.fmt(total(unassigned)),
                            excluded_company=report['excluded'] if report else None,
                            actual_in_scope=report is not None))
    contracts=[];excluded=Counter();seen=set()
    linked={}
    for form,r in rec.values():
        if form not in ('operations.invoice','sector.project_progress') or not l.active(r) or r.get('company')!=cid:continue
        contract=l.val(r,'contract_id')
        if not isinstance(contract,str) or not contract:continue
        counts=linked.setdefault(contract,Counter())
        counts[form]+=1
    for r in a.live(rec,'operations.contract',cid):
        if l.val(r,'project_id')!=project['id']:continue
        if l.val(r,'contract_type')!='purchase':
            excluded['non_purchase']+=1;continue
        if r['status']!='approved':
            excluded['not_approved']+=1;continue
        ref=l.val(r,'reference')
        if not l.text(ref,250) or ref.strip().casefold() in seen:
            b.fail('Référence de marché absente ou dupliquée.')
        seen.add(ref.strip().casefold())
        start=pc.when(l.val(r,'start_date'))
        end=l.val(r,'end_date')
        if end and pc.when(end)<start:b.fail('Dates du marché incohérentes.')
        raw=l.val(r,'amount')
        recorded=pc.amount(raw,'money') if raw not in (None,'') else None
        counts=linked.get(r['id'],{})
        contracts.append(dict(id=r['id'],reference=ref,start_date=start.isoformat(),end_date=end or None,
                              recorded_amount=b.fmt(recorded),recorded_currency=l.val(r,'currency_code'),
                              amount_basis='unknown',source_document_id=l.val(r,'source_document_id'),
                              future_start=start>periods[cutoff][1],after_horizon=start>periods[-1][1],
                              invoice_records=counts.get('operations.invoice',0),
                              progress_records=counts.get('sector.project_progress',0),
                              record_digest=sb.digest(r)))
    if len(contracts)>LIMIT:b.fail('Trop de marchés pour cette simulation.',413)
    contracts.sort(key=lambda r:r['id'])
    evidence=me.evidence(rec,cid,project['id'],contracts,periods[cutoff][1])
    for ct in contracts:
        ct['documentary_evidence']=evidence[ct['id']]
    result=dict(engine=ENGINE,company_id=cid,year_id=y['id'],project=a.brief(project),
                scenario=a.brief(s),revision=body.revision,budget_scope=body.budget_scope,
                cutoff=periods[cutoff][1].isoformat(),horizon_start=periods[0][0].isoformat(),
                horizon_end=periods[-1][1].isoformat(),cutoff_period_id=body.cutoff_period_id,
                currency='MAD',monthly=monthly,contracts=contracts,excluded_contracts=dict(excluded),
                budget_entered=b.fmt(total(Decimal(r['budget']) for r in monthly if r['budget'] is not None)),
                actual_entered=b.fmt(total(Decimal(r['actual']) for r in monthly if r['actual'] is not None)),
                budget_missing_grains=sum(r['missing_budget_grains'] for r in monthly),
                actual_scope='approved_controlled_class_6_project_only',
                contract_scope='current_approved_purchase_contracts_all_dates',
                production_authorized=False,
                note='Charges de classe 6 du projet sur l’horizon sélectionné. Réalisé contrôlé jusqu’à l’arrêté, sans zéro implicite. Marchés approuvés actuels, toutes dates ; leurs montants ne sont pas assimilés à du HT. Les compteurs de pièces liées couvrent les fiches actives de tous statuts. Le détail documentaire à l’arrêté sépare factures, avoirs et règlements affectés ; il n’est pas ajouté au réalisé comptable.')
    result['digest']=sb.digest(result)
    return result

def metrics(budget,actual,remaining,other,confirmed):
    """Signed availability; retain overspend separately from available amount."""
    committed=remaining+other
    consumed=actual+committed if actual is not None else None
    available=budget-consumed if confirmed and budget is not None and consumed is not None else None
    return dict(remaining_contract_cost=b.fmt(remaining),other_commitments=b.fmt(other),
                remaining_commitments=b.fmt(committed),actual_plus_commitments=b.fmt(consumed),
                budget_available_signed=b.fmt(available),
                available_to_engage=b.fmt(max(available,Decimal(0))) if available is not None else None,
                overcommitted=b.fmt(max(-available,Decimal(0))) if available is not None else None)

def simulate(src,body):
    if src['digest']!=body.source_digest:b.fail('Sources modifiées : recalculer la situation.',409)
    estimates={x.contract_id:x for x in body.estimates}
    if len(estimates)!=len(body.estimates) or set(estimates)!={r['id'] for r in src['contracts']}:
        b.fail('Une estimation unique et justifiée pour chaque marché approuvé est requise.')
    def reason(v):
        if not v.strip():b.fail('Justification non vide obligatoire.')
        return v.strip()
    rows=[]
    for ct in src['contracts']:
        e=estimates[ct['id']];amount=pc.amount(e.remaining_cost,'money')
        if ct['after_horizon'] and amount!=0:
            b.fail('Marché commençant après l’horizon : aucun coût restant sur cet horizon.')
        rows.append(dict(contract_id=ct['id'],reference=ct['reference'],remaining_cost=b.fmt(amount),reason=reason(e.reason)))
    remaining=sum((Decimal(r['remaining_cost']) for r in rows),Decimal(0))
    other=pc.amount(body.other_commitments,'money')
    budget=Decimal(src['budget_entered']) if src['budget_entered'] is not None else None
    actual=Decimal(src['actual_entered']) if src['actual_entered'] is not None else None
    result=dict(source_digest=src['digest'],revision=src['revision'],estimates=rows,
                other_reason=reason(body.other_reason),coverage_confirmed_by_operator=body.coverage_confirmed,
                coverage_reason=reason(body.coverage_reason),
                metrics=metrics(budget,actual,remaining,other,body.coverage_confirmed),
                result_type='conditional_design_simulation',production_authorized=False,
                note='Hypothèses non enregistrées : coûts engagés restant à reconnaître sur l’horizon, en MAD et sur la même base que les charges comptables, nets du réalisé déjà inclus. Autres engagements hors marchés sans chevauchement. Le disponible ne vaut pas autorisation de dépense. Aucun coût de stock, CAPEX ou décaissement inféré.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/budget-commitments/source',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return source(state,sp['company_id'],body)

@router.post('/workspaces/{wid}/budget-commitments/simulate',dependencies=[Depends(c.write_guard)])
def calculate(wid:str,body:Calculation,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return simulate(source(state,sp['company_id'],body),body)

@router.post('/workspaces/{wid}/budget-commitments/market-preview',dependencies=[Depends(c.write_guard)])
def market_preview(wid:str,body:MarketDetail,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return md.preview(source(state,sp['company_id'],body),body.contract_id,body.snapshot,body.source_digest)

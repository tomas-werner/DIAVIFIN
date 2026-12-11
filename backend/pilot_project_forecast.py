"""Conditional whole-project forecast from a freshly recalculated pilot cost.

Prior complementary cost and future estimates are explicit disjoint hypotheses.
A saved reconciliation is a reference, never automatically an additional cost.
No stock valuation, certified margin, approval, posting or production change.
"""
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Literal
from pydantic import Field, StrictStr, StrictBool, StrictInt
from fastapi import APIRouter, Depends, Request, Response
from . import pilot_cost_price as cost, budget_builder as b, statement_builder as sb
from . import budget_commitments as bc, budget_commitment_reconciliation as cr
from . import budget_reconciliation_store as rs, collaboration as c, planning_controls as pc
from . import project_forecast_store as store

Money=Annotated[StrictStr,Field(pattern=r'^[0-9]{1,12}(\.[0-9]{1,2})?$',max_length=15)]
Reason=Annotated[StrictStr,Field(min_length=1,max_length=500)]
ZERO=Decimal(0)
CENT=Decimal('0.01')

class DetailedUnitForecast(b.StrictBody):
    detail_digest:cost.HASH
    unit_assignments:list[cost.UnitAssignment]=Field(max_length=cost.MAX_LINES)
    category_bases:list[cost.CategoryBasis]=Field(max_length=8)
    future_basis:Literal['unit','m2']
    future_reason:Reason

class ForecastSource(b.StrictBody):
    cost_request:cost.Calculation
    cost_digest:cost.HASH
    detailed_units:DetailedUnitForecast|None=None

class ContractEstimate(b.StrictBody):
    contract_id:b.ID
    remaining_cost:Money|None
    reason:Reason

class OtherEstimate(b.StrictBody):
    category:cost.Category
    to_engage:Money|None
    other_remaining:Money|None
    reason:Reason

class UnitRevenue(b.StrictBody):
    unit_id:b.ID
    revenue_ht:Money|None

class Forecast(ForecastSource):
    source_digest:cost.HASH
    completion_date:Annotated[StrictStr,Field(pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')]
    reference:Reason
    complementary_incurred_cost:Money|None
    complementary_reason:Reason
    contracts:list[ContractEstimate]=Field(max_length=150)
    other:list[OtherEstimate]=Field(max_length=8)
    full_life_budget:Money|None
    budget_reason:Reason
    project_revenue_ht:Money|None
    unit_revenues:list[UnitRevenue]=Field(max_length=2000)
    coverage_confirmed:StrictBool

def nullable(v):
    return None if v is None else pc.amount(v,'money').quantize(CENT)

def complete_sum(values):
    seq=list(values)
    return None if any(v is None for v in seq) else sum(seq,ZERO)

def pct(n,d):
    return b.fmt((n/d*100).quantize(CENT,rounding=ROUND_HALF_UP)) if n is not None and d is not None and d>0 else None

def detailed_unit_plan(src,actual,body):
    """Recompute the selected costs; use a separate key only for additions."""
    spec=body.detailed_units
    if spec is None:return actual['unit_result']
    if not spec.future_reason.strip():b.fail('Justifier la cle des complements et couts futurs.')
    req=cost.DetailedCalculation(**body.cost_request.model_dump(),cost_digest=body.cost_digest,
        unit_assignments=spec.unit_assignments,category_bases=spec.category_bases)
    detail=cost.detailed_units(src,req)
    if detail['digest']!=spec.detail_digest:b.fail('Ventilation detaillee modifiee : recalculer.',409)
    if detail['project_cost']!=actual['project_cost'] or not detail['project_cost_conserved']:
        b.fail('Conservation des couts selectionnes non respectee.',503)
    units=[]
    for u in detail['units']:
        weight=Decimal(1) if spec.future_basis=='unit' else cost.weight(u['surface'])
        units.append(dict(id=u['unit_id'],code=u['code'],weight=b.fmt(weight),
            allocated_cost=u['allocated_cost'],direct_cost=u['direct_cost'],
            distributed_cost=u['distributed_cost'],program_id=u['program_id'],building=u['building']))
    return dict(basis=spec.future_basis,detail_digest=detail['digest'],
        future_reason=spec.future_reason.strip(),units=units,completeness_verified=False,
        issues=detail['property_issues'])

def source(state,cid,body):
    q=body.cost_request
    src=cost.source(state,cid,q)
    actual=cost.calculate(src,q)
    if actual['digest']!=body.cost_digest:b.fail('Calcul des couts modifie : recalculer.',409)
    selection=bc.Selection(revision=q.revision,scenario_id=q.scenario_id,project_id=q.project_id,
                           cutoff_period_id=q.cutoff_period_id,budget_scope='working')
    comm=bc.source(state,cid,selection)
    records=c.record_map(state)
    versions=rs.chain(records,rs.scope(comm))
    hints={};hint_status='no_saved_reconciliation'
    if versions:
        _,saved=versions[-1]
        inv=cr.actual_inventory(records,comm)
        hint_status='stale_reconciliation'
        if saved['comparison_digest']==rs.comparison(comm,inv):
            # All assigned actuals must be fully present in selected cost,
            # with the same signed value and project. A different cost policy
            # or redistributed common expense cannot be silently reconciled.
            allocated={x['line_id']:Decimal(x['amount']) for x in actual['allocations']
                       if x['project_id']==q.project_id and x['basis']=='direct_project'}
            amounts={x['id']:Decimal(x['amount']) for x in inv['lines']}
            compatible=all(allocated.get(x['line_id'])==amounts.get(x['line_id'])
                           and x['line_id'] in allocated and x['line_id'] in amounts
                           for x in saved['hypotheses']['assignments'])
            hint_status='compatible_reference_only' if compatible else 'cost_policy_mismatch'
            if compatible:
                hints={x['contract_id']:dict(remaining_cost=x['remaining_cost'],
                         version_no=saved['version_no'],receipt_digest=saved['receipt_digest'])
                       for x in saved['calculation']['rows']}
    contracts=[]
    for ct in comm['contracts']:
        contracts.append(dict(id=ct['id'],reference=ct['reference'],start_date=ct['start_date'],
            recorded_amount=ct['recorded_amount'],recorded_currency=ct['recorded_currency'],
            after_horizon=ct['after_horizon'],reference_hint=hints.get(ct['id'])))
    issues=[]
    if actual['unassigned']:issues.append('unassigned_cost_review')
    if actual['excluded']:issues.append('excluded_cost_review')
    if actual['capital_movements']:issues.append('stock_capex_review')
    if src['property_issues']:issues.append('property_coverage_review')
    if any(comm['excluded_contracts'].values()):issues.append('excluded_contracts_review')
    if any(src['excluded_sources'].values()):issues.append('excluded_sources_review')
    result=dict(engine='diavifin.project-forecast.pilot.v1',revision=q.revision,
        company_id=cid,project_id=q.project_id,scenario_id=q.scenario_id,year_id=src['year_id'],
        cutoff_period_id=q.cutoff_period_id,start=src['start'],
        cutoff=src['cutoff'],horizon_end=comm['horizon_end'],currency='MAD',
        actual_selected_cost=actual['project_cost'],cost_report_digest=actual['digest'],
        cost_source_digest=src['digest'],commitment_source_digest=comm['digest'],
        contracts=contracts,reconciliation_status=hint_status,
        annual_horizon_budget_reference=comm['budget_entered'],
        budget_missing_grains=comm['budget_missing_grains'],unit_plan=detailed_unit_plan(src,actual,body),
        review_issues=issues,cost_scope_certified=False,production_authorized=False)
    result['digest']=sb.digest(result)
    return result

def calculate(src,body):
    if body.source_digest!=src['digest']:b.fail('Sources de prevision modifiees.',409)
    end=pc.when(body.completion_date)
    if end<pc.when(src['cutoff']):b.fail('Terminaison avant arrete.')
    if any(not x.strip() for x in (body.reference,body.complementary_reason,body.budget_reason)):
        b.fail('Reference et justifications obligatoires.')
    contracts={x.contract_id:x for x in body.contracts}
    if len(contracts)!=len(body.contracts) or set(contracts)!={x['id'] for x in src['contracts']}:
        b.fail('Examiner chaque marche, sans doublon.')
    other={x.category:x for x in body.other}
    if len(other)!=len(body.other) or set(other)!=cost.CATEGORIES:
        b.fail('Examiner chaque categorie de cout hors marche.')
    if any(not x.reason.strip() for x in [*body.contracts,*body.other]):
        b.fail('Justifier chaque hypothese, meme inconnue ou nulle.')
    rows=[];categories=[]
    for ct in src['contracts']:
        x=contracts[ct['id']];remaining=nullable(x.remaining_cost)
        if pc.when(ct['start_date'])>end and remaining is not None and remaining>ZERO:
            b.fail('Marche demarrant apres la terminaison.')
        rows.append(dict(**ct,remaining_cost=b.fmt(remaining),reason=x.reason))
    for k in sorted(other):
        x=other[k]
        categories.append(dict(category=k,to_engage=b.fmt(nullable(x.to_engage)),
                               other_remaining=b.fmt(nullable(x.other_remaining)),reason=x.reason))
    contract_remaining=complete_sum(nullable(x.remaining_cost) for x in body.contracts)
    to_engage=complete_sum(nullable(x.to_engage) for x in body.other)
    other_remaining=complete_sum(nullable(x.other_remaining) for x in body.other)
    future=complete_sum([contract_remaining,to_engage,other_remaining])
    selected=None if src['actual_selected_cost'] is None else Decimal(src['actual_selected_cost'])
    if selected is not None and selected<ZERO:b.fail('Cout comptable net negatif : revue requise.')
    complementary=nullable(body.complementary_incurred_cost)
    incurred=complete_sum([selected,complementary])
    eac=complete_sum([incurred,future]) if body.coverage_confirmed else None
    budget=nullable(body.full_life_budget)
    variance=eac-budget if eac is not None and budget is not None else None
    unit_plan=src['unit_plan'];units=[]
    if unit_plan is None:
        if body.unit_revenues:b.fail('Aucun plan de repartition par bien.')
        revenue=nullable(body.project_revenue_ht)
    else:
        if body.project_revenue_ht is not None:b.fail('Recettes projet et biens non cumulables.')
        revs={x.unit_id:x for x in body.unit_revenues}
        keys={x['id']:x['weight'] for x in unit_plan['units']}
        if len(revs)!=len(body.unit_revenues) or set(revs)!=set(keys):
            b.fail('Examiner les recettes de chaque bien, meme inconnues.')
        revenue=complete_sum(nullable(x.revenue_ht) for x in body.unit_revenues)
        # Reuse actual allocation; allocate complementary past and future
        # separately at the exact cent so displayed components reconcile.
        past_parts=cost.split(complementary,keys) if complementary is not None else {}
        future_parts=cost.split(future,keys) if future is not None else {}
        if selected is not None and (any(u['allocated_cost'] is None for u in unit_plan['units'])
                or sum((Decimal(u['allocated_cost']) for u in unit_plan['units']),ZERO)!=selected):
            b.fail('Couts historiques par bien non reconcilies.',503)
        if selected is None and any(u['allocated_cost'] is not None for u in unit_plan['units']):
            b.fail('Couts historiques inconnus incoherents.',503)
        for u in unit_plan['units']:
            uid=u['id'];booked=None if u['allocated_cost'] is None else Decimal(u['allocated_cost'])
            comp=past_parts.get(uid);rem=future_parts.get(uid)
            uc=complete_sum([booked,comp,rem]) if eac is not None else None
            rev=nullable(revs[uid].revenue_ht);margin=rev-uc if rev is not None and uc is not None else None
            units.append(dict(id=uid,code=u['code'],selected_cost=b.fmt(booked),
                complementary_cost=b.fmt(comp),remaining_cost=b.fmt(rem),cost_at_completion=b.fmt(uc),
                revenue_ht=b.fmt(rev),margin=b.fmt(margin),margin_pct=pct(margin,rev)))
            if unit_plan.get('detail_digest'):
                units[-1].update(program_id=u['program_id'],building=u['building'],
                    direct_cost=u['direct_cost'],distributed_cost=u['distributed_cost'])
        if eac is not None and sum((Decimal(x['cost_at_completion']) for x in units),ZERO)!=eac:
            b.fail('Ventilation du cout a terminaison incoherente.',503)
    margin=revenue-eac if revenue is not None and eac is not None else None
    if margin is not None and units and sum((Decimal(x['margin']) for x in units),ZERO)!=margin:
        b.fail('Ventilation de marge incoherente.',503)
    building_estimates=[]
    if unit_plan and unit_plan.get('detail_digest'):
        from collections import defaultdict
        grouped=defaultdict(list)
        for u in units:grouped[(u['program_id'],u['building'])].append(u)
        fields=('selected_cost','complementary_cost','remaining_cost','cost_at_completion','revenue_ht','margin')
        for (pg,building),rows_by_building in sorted(grouped.items(),key=lambda kv:(kv[0][0],kv[0][1] or '')):
            totals={k:complete_sum(None if x[k] is None else Decimal(x[k]) for x in rows_by_building) for k in fields}
            building_estimates.append(dict(program_id=pg,building=building,unit_count=len(rows_by_building),
                **{k:b.fmt(v) for k,v in totals.items()},margin_pct=pct(totals['margin'],totals['revenue_ht'])))
        if eac is not None and sum((Decimal(x['cost_at_completion']) for x in building_estimates),ZERO)!=eac:
            b.fail('Consolidation immeubles incoherente.',503)
        if margin is not None and sum((Decimal(x['margin']) for x in building_estimates),ZERO)!=margin:
            b.fail('Consolidation des marges incoherente.',503)
    issues=list(src['review_issues'])
    for k,v in [('selected_cost_unknown',selected),('complementary_cost_unknown',complementary),
                ('future_cost_unknown',future),('revenue_unknown',revenue),('full_life_budget_unknown',budget)]:
        if v is None:issues.append(k)
    if not body.coverage_confirmed:issues.append('scope_not_confirmed')
    result=dict(engine='diavifin.project-forecast.pilot.v1',source_digest=src['digest'],
        project_id=src['project_id'],cutoff=src['cutoff'],completion_date=end.isoformat(),
        reference=body.reference,coverage_confirmed_by_operator=body.coverage_confirmed,
        contracts=rows,other=categories,unit_estimates=units,
        metrics=dict(selected_cost=b.fmt(selected),complementary_incurred_cost=b.fmt(complementary),
            incurred_cost_estimate=b.fmt(incurred),contract_remaining=b.fmt(contract_remaining),
            additional_to_engage=b.fmt(to_engage),other_remaining=b.fmt(other_remaining),
            remaining_cost=b.fmt(future),cost_at_completion=b.fmt(eac),full_life_budget=b.fmt(budget),
            cost_variance=b.fmt(variance),cost_variance_pct=pct(variance,budget),
            revenue_ht=b.fmt(revenue),forecast_margin=b.fmt(margin),forecast_margin_pct=pct(margin,revenue),
            realized_margin=None),
        complementary_reason=body.complementary_reason,budget_reason=body.budget_reason,
        assumptions_digest=sb.digest(body.model_dump()),issues=issues,
        cost_scope_certified=False,certified_inventory_valuation=False,realized_margin_certified=False,
        assumptions_persisted=False,production_authorized=False,
        note='Simulation conditionnelle sur toute la vie du projet. Les complements deja encourus sont des hypotheses documentees, non des ecritures verifiees. Les restes sont incrementaux et sans recouvrement. Le budget de vie est saisi explicitement, pas deduit du budget annuel. Les references de rapprochement ne sont jamais ajoutees automatiquement. Aucune validation ni marge realisee certifiee.')
    if unit_plan and unit_plan.get('detail_digest'):
        result.update(detail_digest=unit_plan['detail_digest'],historical_unit_costs_reused=True,
            additional_cost_basis=unit_plan['basis'],additional_cost_reason=unit_plan['future_reason'],
            building_estimates=building_estimates)
    result['digest']=sb.digest(result)
    return result

router=APIRouter(prefix='/api/collab',tags=['pilot-project-forecast'])
@router.post('/workspaces/{wid}/cost-price/forecast/source',dependencies=[Depends(c.write_guard)])
def forecast_source(wid:str,body:ForecastSource,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.cost_request.revision)
        c.ensure_record_index(conn,sp)
        response.headers['Cache-Control']='no-store'
        return source(state,sp['company_id'],body)

@router.post('/workspaces/{wid}/cost-price/forecast/calculate',dependencies=[Depends(c.write_guard)])
def forecast_compute(wid:str,body:Forecast,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.cost_request.revision)
        c.ensure_record_index(conn,sp)
        response.headers['Cache-Control']='no-store'
        return calculate(source(state,sp['company_id'],body),body)


class ForecastSave(b.StrictBody):
    forecast:Forecast
    expected_version:StrictInt=Field(ge=0,le=store.MAX_VERSIONS)
    preview_digest:cost.HASH

class ForecastLoad(cost.Selection):
    version_no:StrictInt=Field(ge=1,le=store.MAX_VERSIONS)

class ForecastCompare(cost.Selection):
    base_version:StrictInt=Field(ge=1,le=store.MAX_VERSIONS)
    target_version:StrictInt=Field(ge=1,le=store.MAX_VERSIONS)


@router.post('/workspaces/{wid}/cost-price/forecast/save',dependencies=[Depends(c.write_guard)])
def forecast_save(wid:str,body:ForecastSave,request:Request,response:Response,user=Depends(c.require_user)):
    q=body.forecast
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,q.cost_request.revision)
        if role not in ('editor','reviewer'):b.fail('Lecture seule.',403)
        c.ensure_record_index(conn,sp)
        src=source(state,sp['company_id'],q)
        result=calculate(src,q)
        row,receipt=store.create(state,src,q.model_dump(),result,body.expected_version,body.preview_digest,user['id'],c.record_map(state))
        committed=c.commit_workspace(conn,sp,role,user,state,server_project_forecast_id=row['id'])
        response.headers['Cache-Control']='no-store'
        return dict(receipt=receipt,revision=committed['revision'],production_authorized=False)


def historical_context(conn,wid,user,request,body):
    sp,_,state=b._space(conn,wid,user,request,body.revision)
    c.ensure_record_index(conn,sp)
    return c.record_map(state),store.scope(sp['company_id'],body.scenario_id,body.project_id,body.cutoff_period_id)


@router.post('/workspaces/{wid}/cost-price/forecast/history',dependencies=[Depends(c.write_guard)])
def forecast_history(wid:str,body:cost.Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        records,key=historical_context(conn,wid,user,request,body)
        response.headers['Cache-Control']='no-store'
        return store.history(records,key)


@router.post('/workspaces/{wid}/cost-price/forecast/load',dependencies=[Depends(c.write_guard)])
def forecast_load(wid:str,body:ForecastLoad,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        records,key=historical_context(conn,wid,user,request,body)
        response.headers['Cache-Control']='no-store'
        return store.load(records,key,body.version_no)


@router.post('/workspaces/{wid}/cost-price/forecast/compare',dependencies=[Depends(c.write_guard)])
def forecast_compare(wid:str,body:ForecastCompare,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        records,key=historical_context(conn,wid,user,request,body)
        response.headers['Cache-Control']='no-store'
        return store.compare(records,key,body.base_version,body.target_version)

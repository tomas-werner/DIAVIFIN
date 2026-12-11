"""Monthly budget / actual / forecast design dashboard, read-only.
Uses the existing controlled journal comparison; no new approval workflow.
Missing sources are never imputed as zero. Forecast is a separate plan;
rolling forecast selects actual through cutoff and forecast afterwards.
All comparisons retain exact account/axis grain.
"""
from collections import defaultdict
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter, Depends, Request, Response
from . import budget_builder as b, analytic_budget as a, collaboration as c
from . import statement_builder as sb

router=APIRouter(prefix='/api/collab',tags=['budget-dashboard'])
class Selection(b.StrictBody):
    revision: b.StrictInt
    budget_scenario_id: b.ID
    forecast_scenario_id: b.ID
    actual_through_period_id: b.ID
    budget_scope: Literal['working','approved']='working'

def aggregate(rows):
    out={}
    for name,prefix in [('charges','6'),('products','7')]:
        group=[r for r in rows if r['account_code'].startswith(prefix)]
        sign=Decimal(1) if prefix=='6' else Decimal(-1)
        result={}
        for key in ('budget','actual','forecast','rolling_forecast'):
            values=[Decimal(r[key])*sign for r in group if r.get(key) is not None]
            result[key+'_entered']=b.fmt(sum(values,Decimal(0))) if values else None
            result[key+'_count']=len(values)
        for key,left,right in [('actual_delta','actual','budget'),('forecast_delta','forecast','budget'),('rolling_delta','rolling_forecast','budget')]:
            pairs=[(Decimal(r[left]),Decimal(r[right])) for r in group if r.get(left) is not None and r.get(right) is not None]
            delta=sum((x-y for x,y in pairs),Decimal(0))
            base=sum((abs(y) for x,y in pairs),Decimal(0))
            result[key]=b.fmt(delta) if pairs else None
            result[key+'_pct']=b.fmt(delta/base*100) if pairs and base else None
            result[key+'_count']=len(pairs)
        result['rolling_missing_count']=len(group)-result['rolling_forecast_count']
        result['grain_count']=len(group)
        out[name]=result
    return out

def report(state,cid,body):
    rec,co,s,y,periods=b.horizon(state,cid,body.budget_scenario_id)
    _,_,fs,fy,fp=b.horizon(state,cid,body.forecast_scenario_id)
    if y['id']!=fy['id'] or [p['id'] for _,_,p in periods]!=[p['id'] for _,_,p in fp]:
        b.fail('Budget et forecast doivent partager le même horizon mensuel.')
    ids=[p['id'] for _,_,p in periods]
    if body.actual_through_period_id not in ids:b.fail('Arrêté du réalisé hors horizon.')
    cutoff=ids.index(body.actual_through_period_id)
    # Do not silently include annual or quarterly management rows.
    for scenario,kind in ((s,'budget'),(fs,'forecast')):
        _,other=b.native_rows(rec,co,scenario,y,periods,kind)
        if any(b.grain(rec,cid,r['account_id'],r['project_id'],r['cost_center_id'])[1][0] in '67' for r in other):
            b.fail('Isoler les lignes non mensuelles avant le comparatif.')
    rows=[];monthly=[]
    for i,(_,_,p) in enumerate(periods):
        def read(sid,kind,scope):
            return a.report(state,cid,a.Request(revision=body.revision,scenario_id=sid,period_id=p['id'],plan_type=kind,budget_scope=scope))
        budget=read(s['id'],'budget',body.budget_scope)
        forecast=read(fs['id'],'forecast','working')
        def key(r):return (r['account_id'],r['project_id'],r['cost_center_id'])
        bm={key(r):r for r in budget['rows']};fm={key(r):r for r in forecast['rows']}
        current=[]
        for k in sorted(set(bm)|set(fm)):
            x=bm.get(k);z=fm.get(k);meta=x or z
            actual=x['actual'] if x and i<=cutoff else None
            if x and z and x['actual']!=z['actual']:raise RuntimeError('Actual source mismatch')
            bv=x['budget'] if x else None;fv=z['budget'] if z else None
            if bv is None and fv is None and actual is None:continue
            r={k:meta[k] for k in ('account_id','account_code','account_name','project_id','project_code','cost_center_id','cost_center_code')}
            r.update(period_id=p['id'],budget=bv,forecast=fv,actual=actual,
                     rolling_forecast=actual if i<=cutoff else fv,
                     rolling_source='actual' if i<=cutoff else 'forecast',
                     budget_id=x['budget_id'] if x else None,forecast_id=z['budget_id'] if z else None,
                     actual_line_ids=x['actual_line_ids'] if x and i<=cutoff else [])
            for k,left in [('actual_delta',actual),('forecast_delta',fv),('rolling_delta',r['rolling_forecast'])]:
                delta=Decimal(left)-Decimal(bv) if left is not None and bv is not None else None
                r[k]=b.fmt(delta)
                r[k+'_pct']=b.fmt(delta/abs(Decimal(bv))*100) if delta is not None and Decimal(bv)!=0 else None
            current.append(r)
        rows.extend(current)
        monthly.append(dict(period=a.brief(p),actual_in_scope=i<=cutoff,summary=aggregate(current),
                            excluded=budget['excluded'] if i<=cutoff else None))
    groups={}
    for axis in ('account_id','project_id','cost_center_id'):
        buckets=defaultdict(list)
        for r in rows:buckets[r[axis]].append(r)
        groups[axis]=[dict(id=k,summary=aggregate(v)) for k,v in sorted(buckets.items())]
    result=dict(engine='diavifin.budget-dashboard.v5.design.v2',revision=body.revision,
        company_id=cid,currency='MAD',budget_scenario=a.brief(s),forecast_scenario=a.brief(fs),
        actual_through_period_id=body.actual_through_period_id,budget_scope=body.budget_scope,
        monthly=monthly,summary=aggregate(rows),year_to_date=aggregate([r for r in rows if ids.index(r['period_id'])<=cutoff]),
        groups=groups,rows=rows,complete_budget_certified=False,actual_completeness_confirmed=False,
        note='Montants saisis partiels ; écarts calculés uniquement sur paires comparables. Écart positif défavorable (débit moins crédit). Forecast autonome. Rolling forecast = réalisé jusqu’à l’arrêté + forecast des mois suivants, sans remplacement des données manquantes. Les totaux restent partiels et ne certifient pas la couverture de tous les mois ou axes. Réalisé limité aux écritures contrôlées approuvées et à la période d’arrêté. Aucun zéro implicite.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/budget-dashboard/report',dependencies=[Depends(c.write_guard)])
def dashboard(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return report(state,sp['company_id'],body)

"""V5 budget design workbench: monthly allocations and consolidated working budget.

Reuse native planning.scenario / planning.budget_line and the authoritative
pilot workspace transaction. No new tables, no approval workflow, no actual
ledger writes, no automatic cash-flow/financial-statement derivation.
The operating scope is one MAD fiscal year and one scenario/plan at a time.
"""
from collections import defaultdict, Counter
from datetime import datetime, timezone
from decimal import Decimal
import calendar
import json
import re
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr
from . import collaboration as c, accounting_ledger as l, planning_controls as pc
from . import analytic_budget as ab, statement_builder as sb

router=APIRouter(prefix='/api/collab',tags=['budget-builder'])
ENGINE='diavifin.budget-builder.v5.design.v1'
SCENARIO='planning.scenario'
LINE='planning.budget_line'
ID=Annotated[StrictStr,Field(min_length=1,max_length=128)]
WEIGHT=Annotated[StrictInt,Field(ge=0,le=1000000)]
CENT=Decimal('0.01')
MAX_ENVELOPES=100
MAX_LINES=1200
WORK={'draft','submitted','reviewed','approved'}


class StrictBody(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)


class Selection(StrictBody):
    revision: StrictInt=Field(ge=0,le=2147483646)
    scenario_id: ID
    plan_type: Literal['budget','forecast']='budget'


class Envelope(StrictBody):
    account_id: ID
    project_id: ID | None=None
    cost_center_id: ID | None=None
    # Positive charges, negative products under the native debit-credit
    # convention. Explicit zeros are legitimate budgeted amounts.
    amount: Annotated[StrictStr,Field(pattern=r'^-?[0-9]{1,12}(\.[0-9]{1,2})?$',max_length=16)]
    weights: Annotated[list[WEIGHT],Field(min_length=1,max_length=12)] | None=None
    justification: Annotated[StrictStr,Field(min_length=1,max_length=500)]


class Allocation(Selection):
    envelopes: Annotated[list[Envelope],Field(min_length=1,max_length=MAX_ENVELOPES)]


class Apply(Allocation):
    digest: Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]


def fail(message,status=422):
    raise HTTPException(status,message)


def fmt(value):
    return None if value is None else format(value,'f')


def distribute(amount,weights):
    """Integer largest-remainder allocation. Ties use chronological order.

    No binary float, no lost cent, no artificial residual month. Negative
    envelopes use the same allocation on absolute cents, then restore sign.
    """
    if type(amount) is not str or re.fullmatch(r'-?[0-9]{1,12}(\.[0-9]{1,2})?',amount) is None:
        fail('Montant annuel exact en centimes requis.')
    value=pc.amount(amount)
    if value!=value.quantize(CENT):
        fail('Deux décimales au maximum.')
    if type(weights) is not list or not 1<=len(weights)<=12 or any(
        type(w) is not int or not 0<=w<=1000000 for w in weights) or not sum(weights):
        fail('Pondérations mensuelles invalides.')
    units=int(abs(value)*100)
    total=sum(weights)
    pieces=[divmod(units*w,total) for w in weights]
    whole=[x[0] for x in pieces]
    remain=units-sum(whole)
    order=sorted(range(len(weights)),key=lambda i:(-pieces[i][1],i))
    for i in order[:remain]:
        whole[i]+=1
    sign=-1 if value<0 else 1
    result=[Decimal(sign*x).scaleb(-2) for x in whole]
    if sum(result,Decimal(0))!=value:
        raise RuntimeError('Allocation total mismatch')
    return result


def horizon(state,cid,scenario_id):
    rec=c.record_map(state)
    co=l.row(l.COMPANY,rec,cid,cid)
    if l.val(co,'currency_code')!='MAD':
        fail('Construction du budget en MAD uniquement.')
    scenario=l.row(SCENARIO,rec,scenario_id,cid)
    if scenario['status'] not in WORK:
        fail('Scénario non exploitable.')
    year=l.row(l.FY,rec,scenario.get('year'),cid)
    start,end=pc.when(l.val(scenario,'start_date')),pc.when(l.val(scenario,'end_date'))
    ys,ye=pc.when(l.val(year,'start_date')),pc.when(l.val(year,'end_date'))
    pc.revision(l.val(scenario,'revision'))
    if not ys<=start<=end<=ye:
        fail('Horizon du scénario hors exercice.')
    # This constructor uses whole calendar months, including non-calendar
    # fiscal years. It never silently prorates annual or quarterly rows.
    if start.day!=1 or end.day!=calendar.monthrange(end.year,end.month)[1]:
        fail('Un horizon composé de mois calendaires complets est requis.')
    periods=[]
    for p in ab.live(rec,l.PERIOD,cid):
        if p.get('year')!=year['id'] or l.val(p,'period_type')!='month':
            continue
        a,b=pc.when(l.val(p,'start_date')),pc.when(l.val(p,'end_date'))
        if b<start or a>end:
            continue
        if not start<=a<=b<=end or l.val(p,'fiscal_year_id')!=year['id'] or a.day!=1 or \
           (a.year,a.month)!=(b.year,b.month) or b.day!=calendar.monthrange(b.year,b.month)[1]:
            fail('Période mensuelle incohérente ou chevauchante.')
        periods.append((a,b,p))
    periods.sort(key=lambda t:(t[0],t[1],t[2]['id']))
    if not 1<=len(periods)<=12 or periods[0][0]!=start or periods[-1][1]!=end or any(
        a[1].toordinal()+1!=b[0].toordinal() for a,b in zip(periods,periods[1:])):
        fail('Créer les périodes mensuelles manquantes : horizon non couvert sans chevauchement.')
    return rec,co,scenario,year,periods


def grain(rec,cid,account_id,project_id=None,cost_center_id=None):
    account=l.row(l.ACCOUNT,rec,account_id,cid)
    code=l.val(account,'code')
    if not isinstance(code,str) or not re.fullmatch(r'[1-8][0-9]{3,15}',code) or \
       l.val(account,'account_class') not in (None,'',code[0]):
        fail('Compte CGNC incompatible.')
    axes=l.line_axes(rec,{'project_id':project_id,'cost_center_id':cost_center_id},cid)
    return (account_id,axes.get('project_id',''),axes.get('cost_center_id','')),code


def native_rows(rec,co,scenario,year,periods,plan_type):
    """Return exact monthly grain, plus separate non-monthly source rows."""
    period_ids={p['id'] for _,_,p in periods}
    rows={};other=[];seen=set()
    for form,r in rec.values():
        if form!=LINE or r.get('deleted'):
            continue
        v=r['values']
        if v.get('scenario_id')!=scenario['id'] or v.get('plan_type')!=plan_type:
            continue
        if r.get('company')!=co['id'] or r.get('year')!=year['id'] or r['status'] not in WORK:
            fail('Ligne budgétaire hors périmètre.')
        pc.same_unit(v,co)
        if v.get('currency_code')!='MAD' or Decimal(str(v.get('fx_rate_to_base')))!=1:
            fail('Budget non comparable en MAD.')
        k,code=grain(rec,co['id'],v.get('account_id'),v.get('project_id'),v.get('cost_center_id'))
        p=l.row(l.PERIOD,rec,v.get('period_id'),co['id'],year['id'])
        key=(p['id'],*k)
        if key in seen:
            fail('Grain budgétaire en double.')
        seen.add(key)
        amount=pc.amount(v.get('amount'))
        if p['id'] not in period_ids:
            a,b=pc.when(l.val(p,'start_date')),pc.when(l.val(p,'end_date'))
            if not pc.when(l.val(scenario,'start_date'))<=a<=b<=pc.when(l.val(scenario,'end_date')):
                fail('Ligne budgétaire hors horizon.')
            if l.val(p,'period_type')=='month':
                fail('Période mensuelle non intégrée à l’horizon.')
            other.append(dict(id=r['id'],period_id=p['id'],account_id=k[0],project_id=k[1] or None,
                              cost_center_id=k[2] or None,amount=fmt(amount),status=r['status']))
            continue
        rows[key]=(r,amount,code)
    if len(rows)+len(other)>20000:
        fail('Budget trop volumineux pour cette vue.',413)
    return rows,other


def allocation(state,cid,body):
    rec,co,scenario,year,periods=horizon(state,cid,body.scenario_id)
    if scenario['status']!='draft' or pc.closed(year) or any(pc.closed(p) for _,_,p in periods):
        fail('Un scénario et des périodes de travail non clôturés sont requis.')
    native,other=native_rows(rec,co,scenario,year,periods,body.plan_type)
    out=[];envelopes=[];conflicts=[];seen=set()
    for item in body.envelopes:
        key,code=grain(rec,cid,item.account_id,item.project_id,item.cost_center_id)
        if key in seen:
            fail('Enveloppe compte/projet/centre dupliquée.')
        seen.add(key)
        if not item.justification.strip():
            fail('Justification de l’enveloppe requise.')
        weights=item.weights if item.weights is not None else [1]*len(periods)
        if len(weights)!=len(periods):
            fail('Une pondération par mois de l’horizon.')
        amounts=distribute(item.amount,weights)
        # No double counting: an existing annual/quarterly budget at the
        # same grain must be resolved separately, never auto-deleted.
        non_monthly=[r['id'] for r in other if (r['account_id'],r['project_id'] or '',r['cost_center_id'] or '')==key]
        if non_monthly:
            conflicts.append(dict(kind='non_monthly_source',account_id=key[0],project_id=key[1] or None,
                                  cost_center_id=key[2] or None,record_ids=sorted(non_monthly)))
        envelopes.append(dict(account_id=key[0],account_code=code,project_id=key[1] or None,
                              cost_center_id=key[2] or None,amount=fmt(sum(amounts,Decimal(0))),
                              weights=weights,justification=item.justification))
        for (_,_,p),amount in zip(periods,amounts):
            existing=native.get((p['id'],*key))
            if existing:
                conflicts.append(dict(kind='existing_monthly_line',record_id=existing[0]['id'],
                                      period_id=p['id'],account_id=key[0],amount=fmt(existing[1])))
            out.append(dict(scenario_id=scenario['id'],period_id=p['id'],account_id=key[0],
                            project_id=key[1] or None,cost_center_id=key[2] or None,
                            plan_type=body.plan_type,amount=fmt(amount),currency_code='MAD',
                            fx_rate_to_base='1',justification=item.justification))
    if len(out)>MAX_LINES:
        fail('Trop de lignes à générer.',413)
    result=dict(engine=ENGINE,company_id=cid,year_id=year['id'],scenario_id=scenario['id'],
                scenario_version=l.val(scenario,'revision'),revision=body.revision,
                plan_type=body.plan_type,currency='MAD',periods=[ab.brief(p) for _,_,p in periods],
                envelopes=envelopes,lines=out,conflicts=conflicts,can_create=not conflicts,
                line_count=len(out),workflow_status='draft',production_authorized=False)
    result['digest']=sb.digest(result)
    return result


def consolidation(state,cid,body):
    rec,co,scenario,year,periods=horizon(state,cid,body.scenario_id)
    native,other=native_rows(rec,co,scenario,year,periods,body.plan_type)
    groups=defaultdict(dict)
    for (pid,aid,project,center),(r,amount,code) in native.items():
        groups[(aid,project,center,code)][pid]=(r,amount)
    ordered=[p['id'] for _,_,p in periods]
    rows=[]
    for (aid,project,center,code),values in sorted(groups.items(),key=lambda x:(x[0][3],x[0][:3])):
        monthly=[values.get(pid) for pid in ordered]
        known=[x[1] for x in monthly if x is not None]
        rows.append(dict(account_id=aid,account_code=code,account_name=l.val(rec[aid][1],'name'),
                         project_id=project or None,project_code=l.val(rec[project][1],'code') if project else None,
                         cost_center_id=center or None,cost_center_code=l.val(rec[center][1],'code') if center else None,
                         months=[dict(period_id=pid,amount=fmt(x[1]) if x else None,
                                      record_id=x[0]['id'] if x else None,status=x[0]['status'] if x else None)
                                 for pid,x in zip(ordered,monthly)],
                         entered_total=fmt(sum(known,Decimal(0))) if known else None,
                         horizon_total=fmt(sum(known,Decimal(0))) if len(known)==len(ordered) else None,
                         missing_months=[pid for pid,x in zip(ordered,monthly) if x is None]))
    def aggregate(items):
        # Totals are explicitly entered amounts, not a certification of
        # completeness. A missing row is not silently treated as zero.
        def total(cls,idx=None):
            selected=[r for r in items if r['account_code'][0]==cls]
            numbers=[Decimal(v) for r in selected for v in
                     [r['entered_total'] if idx is None else r['months'][idx]['amount']] if v is not None]
            return sum(numbers,Decimal(0)) if numbers else None
        def pack(idx=None):
            expenses=total('6',idx);revenue=total('7',idx)
            return dict(charges_entered=fmt(expenses),products_entered=fmt(-revenue if revenue is not None else None),
                        result_entered=fmt(-revenue-expenses if expenses is not None and revenue is not None else None))
        return dict(**pack(),months=[dict(period_id=pid,**pack(i)) for i,pid in enumerate(ordered)],
                    incomplete_grains=sum(bool(r['missing_months']) for r in items),grain_count=len(items))
    def grouped(field):
        result=defaultdict(list)
        for r in rows:result[r[field]].append(r)
        return [dict(id=k,**aggregate(v)) for k,v in sorted(result.items(),key=lambda x:x[0] or '')]
    return dict(engine=ENGINE,company_id=cid,year_id=year['id'],scenario=ab.brief(scenario),
                revision=body.revision,currency='MAD',plan_type=body.plan_type,periods=[ab.brief(p) for _,_,p in periods],
                matrix=rows,summary=aggregate(rows),by_project=grouped('project_id'),by_cost_center=grouped('cost_center_id'),
                by_account=grouped('account_id'),non_monthly_sources=other,
                balance_account_rows=[r for r in rows if r['account_code'][0] not in '67'],
                status_counts=dict(Counter(r['status'] for r,_,_ in native.values())),
                complete_budget_certified=False,production_authorized=False,
                note='Budget saisi uniquement. Les comptes de bilan ne sont pas inclus dans le résultat. Les lignes non mensuelles sont isolées ; aucun cumul ni prorata implicite.')


def _space(conn,wid,user,request,revision):
    sp,role=c.lock_workspace(conn,wid,user)
    c.lock_accounts(conn,user['id'])
    c.live_session(conn,request,user)
    if revision!=sp['revision']:
        fail('Révision modifiée : actualiser le budget.',409)
    return sp,role,json.loads(sp['state'])


@router.get('/workspaces/{wid}/budget-builder')
def options(wid:str,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(sp['state']));cid=sp['company_id']
        def choices(code):
            return [dict(id=r['id'],code=l.val(r,'code'),name=l.val(r,'name'),
                         label=l.val(r,'label'),status=r['status'])
                    for r in ab.live(rec,code,cid)]
        response.headers['Cache-Control']='no-store'
        return dict(revision=sp['revision'],label=sp['label'],role=role,
                    scenarios=[dict(ab.brief(r),year_id=r.get('year')) for r in ab.live(rec,SCENARIO,cid)],
                    periods=[dict(ab.brief(r),year_id=r.get('year')) for r in ab.live(rec,l.PERIOD,cid)],accounts=choices(l.ACCOUNT),
                    projects=choices('core.project'),cost_centers=choices('core.cost_center'))


@router.post('/workspaces/{wid}/budget-builder/allocate',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Allocation,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=_space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return allocation(state,sp['company_id'],body)


@router.post('/workspaces/{wid}/budget-builder/consolidate',dependencies=[Depends(c.write_guard)])
def report(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=_space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return consolidation(state,sp['company_id'],body)


@router.post('/workspaces/{wid}/budget-builder/create-drafts',dependencies=[Depends(c.write_guard)])
def create_drafts(wid:str,body:Apply,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=_space(conn,wid,user,request,body.revision)
        if role not in ('editor','reviewer'):
            fail('Lecture seule.',403)
        result=allocation(state,sp['company_id'],body)
        if result['digest']!=body.digest or not result['can_create']:
            fail('Enveloppe modifiée ou lignes déjà présentes : actualiser.',409)
        stamp=datetime.now(timezone.utc).isoformat()
        ids=[]
        for values in result['lines']:
            rid=str(uuid4());ids.append(rid)
            state['rows'].setdefault(LINE,[]).append(dict(id=rid,company=sp['company_id'],year=result['year_id'],
                status='draft',version=1,created=stamp,updated=stamp,values=values))
        # Reuse the native transaction, write policy, referential checks,
        # audit and optimistic version guard; no parallel storage or bypass.
        committed=c.commit_workspace(conn,sp,role,user,state)
        response.headers['Cache-Control']='no-store'
        return dict(revision=committed['revision'],created_count=len(ids),record_ids=ids,
                    status='draft',production_authorized=False)

# Exact monthly import: no redistribution of an externally prepared budget.
MONTHLY_ENGINE='diavifin.budget-monthly-import.v1'
MONEY=Annotated[StrictStr,Field(pattern=r'^[0-9]{1,12}(\.[0-9]{1,2})?$',max_length=15)]


class MonthlyLine(StrictBody):
    month: Annotated[StrictStr,Field(pattern=r'^[0-9]{4}-(0[1-9]|1[0-2])$')]
    account_code: Annotated[StrictStr,Field(pattern=r'^[67][0-9]{9}$')]
    project_code: ID
    cost_center_code: ID
    debit: MONEY
    credit: MONEY
    justification: Annotated[StrictStr,Field(min_length=1,max_length=500)]


class MonthlyBatch(Selection):
    lines: Annotated[list[MonthlyLine],Field(min_length=1,max_length=MAX_LINES)]


class MonthlyApply(MonthlyBatch):
    digest: Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]


def monthly_import(state,cid,body):
    rec,co,scenario,year,periods=horizon(state,cid,body.scenario_id)
    if scenario['status']!='draft' or pc.closed(year) or any(pc.closed(p) for _,_,p in periods):
        fail('Scénario brouillon et périodes non clôturées requis.')
    native,other=native_rows(rec,co,scenario,year,periods,body.plan_type)
    by_month={str(a)[:7]:p['id'] for a,_,p in periods}
    references={form:defaultdict(list) for form in (l.ACCOUNT,'core.project','core.cost_center')}
    for form in references:
        for r in ab.live(rec,form,cid):
            code=l.val(r,'code')
            if isinstance(code,str):references[form][code].append(r)
    def resolve(form,code):
        if not l.text(code,128) or code!=code.strip():fail('Code de référence exact requis.')
        matches=references[form].get(code,[])
        if len(matches)!=1:fail('Référence absente ou ambiguë dans la société.')
        r=matches[0]
        if l.val(r,'active') in (False,'false','0',0):fail('Référence inactive.')
        return r['id']
    out=[];source=[];conflicts=[];seen=set();debit_total=credit_total=Decimal(0)
    for n,item in enumerate(body.lines,1):
        pid=by_month.get(item.month)
        if not pid:fail('Mois hors horizon du scénario.')
        if not l.text(item.justification,500):fail('Justification explicite requise.')
        aid=resolve(l.ACCOUNT,item.account_code)
        project=resolve('core.project',item.project_code)
        center=resolve('core.cost_center',item.cost_center_code)
        axes=l.line_axes(rec,{'project_id':project,'cost_center_id':center},cid,new_assignment=True)
        key,code=grain(rec,cid,aid,project,center)
        if axes!={'project_id':project,'cost_center_id':center} or code!=item.account_code:
            fail('Référentiel incohérent.')
        k=(pid,*key)
        if k in seen:fail('Grain mensuel en double dans le lot.')
        seen.add(k)
        debit=pc.amount(item.debit,'money');credit=pc.amount(item.credit,'money')
        debit_total+=debit;credit_total+=credit
        if k in native:conflicts.append(dict(line=n,kind='existing_monthly_line',record_id=native[k][0]['id']))
        for r in other:
            if (r['account_id'],r['project_id'] or '',r['cost_center_id'] or '')==key:
                conflicts.append(dict(line=n,kind='non_monthly_source',record_id=r['id']))
        source.append(item.model_dump())
        out.append(dict(scenario_id=scenario['id'],period_id=pid,account_id=aid,
                        project_id=project,cost_center_id=center,plan_type=body.plan_type,
                        amount=fmt(debit-credit),currency_code='MAD',fx_rate_to_base='1',
                        justification=item.justification))
    result=dict(engine=MONTHLY_ENGINE,company_id=cid,year_id=year['id'],scenario_id=scenario['id'],
                scenario_version=l.val(scenario,'revision'),revision=body.revision,plan_type=body.plan_type,
                source=source,lines=out,line_count=len(out),conflicts=conflicts,can_create=not conflicts,
                debit_total=fmt(debit_total),credit_total=fmt(credit_total),net_total=fmt(debit_total-credit_total),
                workflow_status='draft',complete_budget_certified=False,production_authorized=False)
    result['digest']=sb.digest(result)
    return result


@router.post('/workspaces/{wid}/budget-builder/monthly-preview',dependencies=[Depends(c.write_guard)])
def monthly_preview(wid:str,body:MonthlyBatch,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=_space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return monthly_import(state,sp['company_id'],body)


@router.post('/workspaces/{wid}/budget-builder/monthly-create-drafts',dependencies=[Depends(c.write_guard)])
def monthly_create_drafts(wid:str,body:MonthlyApply,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=_space(conn,wid,user,request,body.revision)
        if role not in ('editor','reviewer'):fail('Lecture seule.',403)
        result=monthly_import(state,sp['company_id'],body)
        if not result['can_create'] or result['digest']!=body.digest:fail('Lot modifié ou conflit : actualiser.',409)
        stamp=datetime.now(timezone.utc).isoformat();ids=[]
        for values in result['lines']:
            rid=str(uuid4());ids.append(rid)
            state['rows'].setdefault(LINE,[]).append(dict(id=rid,company=sp['company_id'],year=result['year_id'],
                status='draft',version=1,created=stamp,updated=stamp,values=values))
        committed=c.commit_workspace(conn,sp,role,user,state)
        response.headers['Cache-Control']='no-store'
        return dict(revision=committed['revision'],created_count=len(ids),record_ids=ids,
                    status='draft',complete_budget_certified=False,production_authorized=False)

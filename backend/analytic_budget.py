"""RC32.1E: read-only exact-grain budget versus controlled journal, not a certified CPC.
The pilot is authoritative; no projection, allocation, FX conversion or accounting writes.
"""
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Literal
import csv, io, json, re
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field, StrictInt
from . import collaboration as c, accounting_ledger as l, planning_controls as pc, statement_builder as sb, fpa_review as f, accounting_reference as ar

router=APIRouter(prefix='/api/collab',tags=['analytic-budget'])
ENGINE='diavifin.analytic-budget.rc321e.v1'
AXES=('project_id','cost_center_id')
LIMIT=2000
NOTE=('Périmètre pilote partiel : écritures contrôlées approuvées, classes 6 et 7, en MAD, '
      'dates comptables incluses dans la période choisie. Budget signé débit − crédit sur cette seule période, '
      'sans prorata. Établissements agrégés ; axes vides distincts des axes renseignés. '
      'Aucune ventilation implicite. Une source absente reste inconnue, pas zéro. '
      'Écart = réalisé − budget ; écart positif défavorable, négatif favorable selon cette convention. '
      'Aucune conclusion sur l’exhaustivité du réalisé ni sur la conformité du budget.')

class Request(sb.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    scenario_id:str=Field(min_length=1,max_length=128)
    period_id:str=Field(min_length=1,max_length=128)
    plan_type:Literal['budget','forecast']='budget'
    budget_scope:Literal['approved','working']='approved'

class Export(Request):
    digest:str=Field(pattern='^[a-f0-9]{64}$')


def live(rec,code,cid):
    return [r for t,r in rec.values() if t==code and l.active(r) and r.get('company')==cid]

def brief(r):
    return {'id':r['id'],'status':r['status'],**{k:r['values'].get(k) for k in ('code','name','label','revision','start_date','end_date','period_type')}}

def key(rec,r,cid):
    v=r['values'];a=l.row(l.ACCOUNT,rec,v.get('account_id'),cid);code=l.val(a,'code')
    if not isinstance(code,str) or not re.fullmatch('[1-8][0-9]{3,15}',code) or l.val(a,'account_class') not in (None,'',code[0]):l.fail('Compte CGNC invalide pour le comparatif.')
    axes=l.line_axes(rec,{k:v.get(k) for k in AXES},cid)
    return (a['id'],*(axes.get(k,'') for k in AXES)),code

def report(state,cid,body):
    rec=c.record_map(state);co=l.row(l.COMPANY,rec,cid,cid)
    if l.val(co,'currency_code')!='MAD':l.fail('Comparatif du journal contrôlé disponible en MAD uniquement.')
    s=l.row('planning.scenario',rec,body.scenario_id,cid);p=l.row(l.PERIOD,rec,body.period_id,cid)
    y=l.row(l.FY,rec,p.get('year'),cid);sy=l.row(l.FY,rec,s.get('year'),cid)
    start,end=pc.when(l.val(p,'start_date')),pc.when(l.val(p,'end_date'))
    ss,se=pc.when(l.val(s,'start_date')),pc.when(l.val(s,'end_date'))
    if l.val(p,'fiscal_year_id')!=y['id'] or not pc.when(l.val(y,'start_date'))<=start<=end<=pc.when(l.val(y,'end_date')) or not ss<=start<=end<=se or not pc.when(l.val(sy,'start_date'))<=ss<=pc.when(l.val(sy,'end_date')):
        l.fail('Période, exercice ou horizon de scénario incompatible.')
    pc.revision(l.val(s,'revision'));ar.require_general_model(rec,cid,y['id'],start,end)
    if s['status'] not in ('draft','submitted','reviewed','approved'):l.fail('Scénario non exploitable.')
    if body.budget_scope=='approved' and s['status']!='approved':l.fail('Scénario non approuvé : sélectionner le périmètre de travail pour une simulation.')
    budgets={};actual=defaultdict(lambda:[l.ZERO,l.ZERO,[]]);seen=set();excluded=Counter();statuses=Counter()
    for t,r in rec.values():
        if t!='planning.budget_line' or not l.active(r):continue
        v=r['values']
        if v.get('scenario_id')!=s['id'] or v.get('period_id')!=p['id'] or v.get('plan_type')!=body.plan_type:continue
        if r.get('company')!=cid or r.get('year')!=y['id']:l.fail('Ligne budgétaire hors société ou exercice.')
        k,code=key(rec,r,cid)
        if k in seen:l.fail('Double ligne budgétaire sur les mêmes compte et axes.')
        seen.add(k)
        if code[0] not in '67':excluded['budget_outside_classes']+=1;continue
        statuses[r['status']]+=1
        if r['status'] not in ('draft','submitted','reviewed','approved') or body.budget_scope=='approved' and r['status']!='approved':excluded['budget_status']+=1;continue
        pc.same_unit(v,co)
        if v.get('currency_code')!='MAD' or Decimal(str(v.get('fx_rate_to_base')))!=1:l.fail('Budget en devise non comparable : aucune conversion automatique.')
        budgets[k]=(pc.amount(v.get('amount')),r)
    es,ls=l.group(rec);entry_count=0;line_count=0
    for e in live(rec,l.ENTRY,cid):
        if e.get('year')!=y['id']:continue
        dt=l.iso(l.val(e,'accounting_date'))
        if not dt:
            if l.managed(e):l.fail('Date d’écriture contrôlée invalide.')
            excluded['legacy_unknown_date']+=1;continue
        if not start<=dt<=end:continue
        if not l.managed(e):excluded['legacy_entries']+=1;continue
        if e['status']!='approved':excluded['unapproved_entries']+=1;continue
        l.validate_entry(rec,e,ls[e['id']]);entry_count+=1
        for line in ls[e['id']]:
            v=line['values'];k,code=key(rec,line,cid)
            if code[0] not in '67':continue
            bucket=actual[k];bucket[0]+=l.amount(v['debit']);bucket[1]+=l.amount(v['credit']);bucket[2].append(line['id']);line_count+=1
    keys=set(budgets)|set(actual)
    if len(keys)>LIMIT or line_count>100000:l.fail('Comparatif trop volumineux : sélectionner une période plus courte.',413)
    rows=[]
    for k in keys:
        aid,pid,cc=k;acc=rec[aid][1];ac=l.val(acc,'code');bv,br=budgets.get(k,(None,None));a=actual.get(k);av=a[0]-a[1] if a else None;delta=av-bv if av is not None and bv is not None else None
        state='comparable' if delta is not None else 'budget_only' if bv is not None else 'actual_only'
        def label(rid):return l.val(rec[rid][1],'code') if rid else ''
        rows.append(dict(account_id=aid,account_code=ac,account_name=l.val(acc,'name'),project_id=pid,project_code=label(pid),cost_center_id=cc,cost_center_code=label(cc),budget=f.fmt(bv),actual=f.fmt(av),actual_debit=f.fmt(a[0] if a else None),actual_credit=f.fmt(a[1] if a else None),delta=f.fmt(delta),delta_pct=f.fmt(delta/abs(bv)*100) if delta is not None and bv else None,assessment=('favorable' if delta<0 else 'unfavorable' if delta>0 else 'on_budget') if delta is not None else None,state=state,budget_id=br['id'] if br else None,budget_status=br['status'] if br else None,actual_line_ids=sorted(a[2]) if a else [],actual_line_count=len(a[2]) if a else 0))
    rows.sort(key=lambda r:(r['account_code'],r['account_id'],r['project_id'],r['cost_center_id']))
    counts=Counter(r['state'] for r in rows)
    return dict(engine=ENGINE,company_id=cid,currency='MAD',scenario=brief(s),period=brief(p),year_id=y['id'],request=body.model_dump(include=set(Request.model_fields)),rows=rows,counts={k:counts[k] for k in ('comparable','budget_only','actual_only')},budget_status_counts=dict(statuses),excluded={k:excluded[k] for k in ('budget_outside_classes','budget_status','legacy_entries','legacy_unknown_date','unapproved_entries')},approved_entry_count=entry_count,actual_line_count=line_count,note=NOTE,production_authorized=False)


def snapshot(conn,wid,user,body):
    sp,_=c.indexed_read(conn,wid,user)
    if sp['revision']!=body.revision:l.fail('Révision modifiée : actualiser les sources.',409)
    result=report(json.loads(sp['state']),sp['company_id'],body);result.update(workspace_id=wid,revision=sp['revision'],label=sp['label']);result['digest']=sb.digest(result);return result

@router.get('/workspaces/{wid}/analytic-budget')
def options(wid:str,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(sp['state']));cid=sp['company_id']
        response.headers['Cache-Control']='no-store'
        return dict(revision=sp['revision'],label=sp['label'],scenarios=[brief(r) for r in live(rec,'planning.scenario',cid)],periods=[brief(r) for r in live(rec,l.PERIOD,cid)])

@router.post('/workspaces/{wid}/analytic-budget/report',dependencies=[Depends(c.write_guard)])
def calculate(wid:str,body:Request,response:Response,user=Depends(c.require_user)):
    response.headers['Cache-Control']='no-store'
    with c.engine().begin() as conn:return snapshot(conn,wid,user,body)

@router.post('/workspaces/{wid}/analytic-budget/export',dependencies=[Depends(c.write_guard)])
def export(wid:str,body:Export,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        d=snapshot(conn,wid,user,body)
        if d['digest']!=body.digest:l.fail('Empreinte modifiée : recalculer avant export.',409)
        cols=['account_id','account_code','account_name','project_id','project_code','cost_center_id','cost_center_code','budget','actual','actual_debit','actual_credit','delta','delta_pct','assessment','state','budget_id','budget_status','actual_line_count','actual_line_ids']
        numeric={'budget','actual','actual_debit','actual_credit','delta','delta_pct','actual_line_count'}
        meta=['workspace_id','company_id','year_id','scenario_id','scenario_version','scenario_status','period_id','period_start','period_end','plan_type','budget_scope','currency','revision','digest','actual_scope','establishment_scope','actual_completeness_confirmed']
        out=io.StringIO(newline='');w=csv.writer(out,delimiter=';');w.writerow(meta+cols)
        def safe(v):
            t='' if v is None else str(v);return "'"+t if t[:1] in ('\t','\r','\n') or t.lstrip()[:1] in ('=','+','-','@') else t
        pre=[d['workspace_id'],d['company_id'],d['year_id'],body.scenario_id,d['scenario']['revision'],d['scenario']['status'],body.period_id,d['period']['start_date'],d['period']['end_date'],body.plan_type,body.budget_scope,d['currency'],d['revision'],d['digest'],'approved_controlled_classes_6_7','all_establishments','false']
        for r in d['rows']:
            w.writerow([safe(v) for v in pre]+[r[k] if k in numeric else safe(json.dumps(r[k],ensure_ascii=False,separators=(',',':')) if k=='actual_line_ids' else r[k]) for k in cols])
        return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="DIAVIFIN_budget_analytique.csv"','Cache-Control':'no-store'})

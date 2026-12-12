"""Server-owned analytical allocation receipts in the authoritative pilot.
No change to the original journal, Sage receipt, or native budget. A separate
approved overlay is available in read-only reports, not the statutory ledger.
"""
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4
import json
from fastapi import APIRouter, Depends, Request, Response, HTTPException
from pydantic import Field, StrictInt
from sqlalchemy import select
from . import collaboration as c, accounting_ledger as l, budget_builder as b
from . import actual_intake_preview as a, analytic_budget as budget, planning_controls as pc
from .write_access import get_policy

FORM='technical.actual_allocation'
FAMILY='17'
ENGINE='diavifin.actual-allocation-receipt.v1'
MAX_RECEIPTS=100
MAX_BYTES=512*1024
FIELDS={'engine','author_id','source_revision','selection','assignments','source_splits','preview_digest','receipt_digest'}
router=APIRouter(prefix='/api/collab',tags=['actual-allocation-store'])

class Save(a.Allocation):
    preview_digest:str=Field(pattern='^[a-f0-9]{64}$')

class Selection(b.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    record_id:str=Field(min_length=1,max_length=128)

class Period(b.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    period_id:str=Field(min_length=1,max_length=128)

class Action(Selection):
    action:Literal['submit','review','approve','return','cancel']
    receipt_digest:str=Field(pattern='^[a-f0-9]{64}$')


def seal(v):
    return a.digest({k:x for k,x in v.items() if k!='receipt_digest'})


def verify(row):
    try:
        v=row['values'];s=v['selection'];ass=v['assignments']
        if (set(v)!=FIELDS or v['engine']!=ENGINE or row['status'] not in c.STAGES or
            not row.get('company') or not row.get('year') or
            type(row.get('version')) is not int or row['version']<1 or
            (row.get('deleted') and row['status']!='draft') or
            not l.text(v['author_id'],128) or type(v['source_revision']) is not int or
            v['source_revision']<0 or set(s)!={'scenario_id','period_id','plan_type','budget_scope'} or
            s['budget_scope']!='approved' or v['receipt_digest']!=seal(v) or
            not isinstance(v['preview_digest'],str) or len(v['preview_digest'])!=64 or
            len(c.dumps(v).encode())>MAX_BYTES):raise ValueError('Receipt')
        model=a.Allocation.model_validate(dict(s,revision=v['source_revision'],assignments=ass))
        ids=[x.line_id for x in model.assignments]
        if len(set(ids))!=len(ids) or set(ids)!={x['source_line_id'] for x in v['source_splits']}:
            raise ValueError('Source inventory')
        if sum(len(x.splits) for x in model.assignments)!=len(v['source_splits']):raise ValueError('Split count')
        return v
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RecursionError):
        l.fail('Recu analytique incoherent : controle administrateur requis.',503)


def inventory(records):
    rows=[];seen=set();by_period={}
    for code,r in records.values():
        if code!=FORM:continue
        v=verify(r);rows.append((r,v))
        if r.get('deleted'):continue
        ids={x['line_id'] for x in v['assignments']}
        if seen.intersection(ids):l.fail('Double affectation analytique interdite.',409)
        seen.update(ids)
        period=v['selection']['period_id'];by_period[period]=by_period.get(period,0)+len(ids)
        if by_period[period]>500:l.fail('Limite des lignes affectees par periode.',413)
    if len(rows)>MAX_RECEIPTS:l.fail('Limite de recus analytiques atteinte.',413)
    return rows


def material(row):
    return {k:x for k,x in row.items() if k not in ('status','version','updated','deleted')}


def guard(previous,records,allowed=None):
    affected={rid for rid,(code,r) in previous.items() if code==FORM and records.get(rid)!=(code,r)}
    affected.update(rid for rid,(code,r) in records.items() if code==FORM and rid not in previous)
    if affected!=({allowed[0]} if allowed else set()):l.fail('Affectation reservee au service analytique.',403)
    if allowed:
        rid,action=allowed;pair=records.get(rid);old=previous.get(rid)
        if not pair or pair[0]!=FORM:l.fail('Operation analytique incoherente.',503)
        r=pair[1];verify(r)
        if action=='create':
            if old or r['status']!='draft' or r.get('deleted') or r['version']!=1:l.fail('Nouveau brouillon invalide.',409)
        else:
            if not old or old[0]!=FORM or old[1].get('deleted') or material(old[1])!=material(r) or r['version']!=old[1]['version']+1:
                l.fail('Contenu du recu immuable.',409)
            before=old[1]['status'];after=r['status']
            if action=='cancel':valid=before==after=='draft' and r.get('deleted') is True
            else:valid=not r.get('deleted') and (before,after) in {
                'submit':{('draft','submitted')},'review':{('submitted','reviewed')},
                'approve':{('reviewed','approved')},'return':{('submitted','draft'),('reviewed','draft')}
            }.get(action,set())
            if not valid:l.fail('Transition analytique interdite.',409)
    if affected or any(code==FORM for code,_ in records.values()):inventory(records)


def history(conn,wid,row):
    """Use the immutable native SQL event journal as the actor proof."""
    v=verify(row);ev=c.record_events
    events=list(conn.execute(select(ev).where(ev.c.workspace_id==wid,ev.c.record_id==row['id']).order_by(ev.c.revision)).mappings())
    try:
        if not events or len(events)!=row['version']:raise ValueError('Version')
        prior=None;reviewer=None;author=v['author_id'];out=[]
        for n,event in enumerate(events,1):
            rr=json.loads(event['payload']);actor=event['actor_id'];action=event['action']
            if event['form_code']!=FORM or rr['version']!=n or material(rr)!=material(row):raise ValueError('Payload')
            if n==1:
                valid=action=='create' and actor==author and rr['status']=='draft' and not rr.get('deleted')
            elif prior.get('deleted') or prior['status']=='approved':valid=False
            elif action=='submitted':valid=prior['status']=='draft' and rr['status']=='submitted' and actor==author and not rr.get('deleted');reviewer=None
            elif action=='reviewed':valid=prior['status']=='submitted' and rr['status']=='reviewed' and actor!=author and not rr.get('deleted');reviewer=actor
            elif action=='approved':valid=prior['status']=='reviewed' and rr['status']=='approved' and actor not in (author,reviewer) and reviewer is not None and not rr.get('deleted')
            elif action=='draft':valid=prior['status'] in ('submitted','reviewed') and rr['status']=='draft' and actor!=author and not rr.get('deleted');reviewer=None
            elif action=='archive':valid=prior['status']==rr['status']=='draft' and actor==author and rr.get('deleted') is True
            else:valid=False
            if not valid:raise ValueError('Transition')
            prior=rr;out.append(dict(action=action,actor_id=actor,revision=event['revision'],created=event['created']))
        if prior!=row:raise ValueError('Head')
        return out
    except (ValueError,TypeError,KeyError,AttributeError):
        l.fail('Historique analytique incoherent.',503)


def permission(conn,wid,user,role,action):
    if role not in ('editor','reviewer') or action in ('review','approve','return') and role!='reviewer':l.fail('Habilitation analytique requise.',403)
    policy=get_policy(conn,wid,user['id'])
    needed={'cancel':'delete'}.get(action,action)
    if policy is not None and (needed not in policy['families'].get(FAMILY,[]) or 'imports' not in policy['special']):
        l.fail('Action analytique hors habilitation.',403)


def month(state,cid,period_id,*,open_required):
    rec=c.record_map(state);p=l.row(l.PERIOD,rec,period_id,cid);y=l.row(l.FY,rec,p.get('year'),cid)
    if l.val(p,'period_type')!='month':l.fail('Periode mensuelle obligatoire.')
    start,end=pc.when(l.val(p,'start_date')),pc.when(l.val(p,'end_date'))
    from calendar import monthrange
    if start.day!=1 or start.year!=end.year or start.month!=end.month or end.day!=monthrange(start.year,start.month)[1]:l.fail('Mois complet obligatoire.')
    if not pc.when(l.val(y,'start_date'))<=start<=end<=pc.when(l.val(y,'end_date')):l.fail('Mois hors exercice.')
    overlap=[z for t,z in rec.values() if t==l.PERIOD and l.active(z) and z.get('company')==cid and z.get('year')==y['id'] and l.val(z,'period_type')=='month' and pc.when(l.val(z,'start_date'))<=end and pc.when(l.val(z,'end_date'))>=start]
    if len(overlap)!=1:l.fail('Periodes mensuelles chevauchantes.')
    if open_required and (pc.closed(y) or any(t==l.PERIOD and l.active(z) and z.get('company')==cid and z.get('year')==y['id'] and pc.closed(z) and pc.when(l.val(z,'start_date'))<=end and pc.when(l.val(z,'end_date'))>=start for t,z in rec.values())):
        l.fail('Periode ou exercice cloture.')
    return y['id']


def recalculate(state,cid,revision,v):
    model=a.Allocation.model_validate(dict(v['selection'],revision=revision,assignments=v['assignments']))
    report=a.allocation_report(state,cid,model)
    if report['splits']!=v['source_splits']:l.fail('Source ou ventilation modifiee : reprendre le dossier.',409)
    return report


def info(row,timeline):
    v=row['values']
    return dict(id=row['id'],status=row['status'],cancelled=bool(row.get('deleted')),receipt_digest=v['receipt_digest'],selection=v['selection'],assignments=v['assignments'],source_splits=v['source_splits'],timeline=timeline,official_ledger_modified=False,production_authorized=False)


@router.post('/workspaces/{wid}/analytic-budget/allocation-save',dependencies=[Depends(c.write_guard)])
def save(wid:str,body:Save,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision);cid=sp['company_id']
        permission(conn,wid,user,role,'create');year=month(state,cid,body.period_id,open_required=True)
        c.ensure_record_index(conn,sp)
        report=a.allocation_report(state,cid,body)
        if report['digest']!=body.preview_digest:l.fail('Previsualisation modifiee.',409)
        v=dict(engine=ENGINE,author_id=user['id'],source_revision=body.revision,
            selection={k:getattr(body,k) for k in ('scenario_id','period_id','plan_type','budget_scope')},
            assignments=[x.model_dump() for x in body.assignments],source_splits=report['splits'],preview_digest=report['digest'])
        v['receipt_digest']=seal(v)
        if len(c.dumps(v).encode())>MAX_BYTES:l.fail('Recu trop volumineux.',413)
        stamp=datetime.now(timezone.utc).isoformat();rid=str(uuid4());row=dict(id=rid,company=cid,year=year,status='draft',version=1,created=stamp,updated=stamp,values=v)
        state['rows'].setdefault(FORM,[]).append(row)
        result=c.commit_workspace(conn,sp,role,user,state,server_actual_allocation=(rid,'create'))
        timeline=history(conn,wid,row)
        response.headers['Cache-Control']='no-store'
        return dict(revision=result['revision'],receipt=info(row,timeline))


@router.post('/workspaces/{wid}/analytic-budget/allocation-action',dependencies=[Depends(c.write_guard)])
def transition(wid:str,body:Action,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision);cid=sp['company_id'];c.ensure_record_index(conn,sp)
        permission(conn,wid,user,role,body.action);row=l.row(FORM,c.record_map(state),body.record_id,cid)
        v=verify(row);events=history(conn,wid,row);actor=user['id'];action=body.action
        if v['receipt_digest']!=body.receipt_digest:l.fail('Recu modifie.',409)
        if row.get('deleted') or row['status'] not in {'submit':('draft',),'review':('submitted',),'approve':('reviewed',),'return':('submitted','reviewed'),'cancel':('draft',)}[action]:
            l.fail('Transition analytique interdite.',409)
        if action in ('submit','cancel') and actor!=v['author_id'] or action in ('review','approve','return') and actor==v['author_id']:
            l.fail('Separation des acteurs obligatoire.',403)
        if action=='approve' and (events[-1]['action']!='reviewed' or events[-1]['actor_id']==actor):l.fail('Troisieme acteur distinct obligatoire.',403)
        if action not in ('return','cancel'):
            month(state,cid,v['selection']['period_id'],open_required=True)
            recalculate(state,cid,body.revision,v)
        if action=='cancel':row['deleted']=True
        else:row['status']={'submit':'submitted','review':'reviewed','approve':'approved','return':'draft'}[action]
        row['version']+=1;row['updated']=datetime.now(timezone.utc).isoformat()
        result=c.commit_workspace(conn,sp,role,user,state,server_actual_allocation=(row['id'],action))
        response.headers['Cache-Control']='no-store'
        return dict(revision=result['revision'],receipt=info(row,history(conn,wid,row)))


@router.post('/workspaces/{wid}/analytic-budget/allocation-receipt',dependencies=[Depends(c.write_guard)])
def load(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision);c.ensure_record_index(conn,sp)
        rows=dict((r['id'],r) for r,v in inventory(c.record_map(state)) if r['company']==sp['company_id'])
        row=rows.get(body.record_id)
        if row is None:l.fail('Recu inconnu.',404)
        response.headers['Cache-Control']='no-store'
        return info(row,history(conn,wid,row))


@router.post('/workspaces/{wid}/analytic-budget/allocation-inventory',dependencies=[Depends(c.write_guard)])
def listing(wid:str,body:Period,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision);cid=sp['company_id'];c.ensure_record_index(conn,sp)
        month(state,cid,body.period_id,open_required=False);items=[]
        for row,v in inventory(c.record_map(state)):
            if v['selection']['period_id']!=body.period_id:continue
            if row['company']!=cid:l.fail('Recu hors societe.',503)
            history(conn,wid,row)
            items.append(dict(id=row['id'],status=row['status'],cancelled=bool(row.get('deleted')),receipt_digest=v['receipt_digest'],author_id=v['author_id'],assigned_source_lines=len(v['assignments']),created=row['created']))
        response.headers['Cache-Control']='no-store'
        return dict(revision=body.revision,period_id=body.period_id,receipts=sorted(items,key=lambda x:(x['created'],x['id'])),production_authorized=False)


@router.post('/workspaces/{wid}/analytic-budget/allocation-report',dependencies=[Depends(c.write_guard)])
def approved_report(wid:str,body:budget.Request,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision);cid=sp['company_id'];c.ensure_record_index(conn,sp)
        if body.budget_scope!='approved':l.fail('Budget approuve requis.')
        month(state,cid,body.period_id,open_required=False)
        selected=[];assignments=[];saved=[]
        for row,v in sorted(inventory(c.record_map(state)),key=lambda pair:pair[0]['id']):
            if row['status']!='approved' or row.get('deleted') or v['selection']['period_id']!=body.period_id:continue
            if row['company']!=cid:l.fail('Recu hors societe.',503)
            history(conn,wid,row);selected.append(row['id']);assignments.extend(v['assignments']);saved.extend(v['source_splits'])
        if assignments:
            model=a.Allocation.model_validate(dict(body.model_dump(),assignments=assignments))
            try:report=a.allocation_report(state,cid,model)
            except HTTPException as exc:
                if exc.status_code==422:l.fail('Comparatif ventile non exploitable : controle des sources requis.',409)
                raise
            if report['splits']!=saved:l.fail('Affectation approuvee devenue obsolete : controle requis.',409)
        else:report=budget.report(state,cid,body)
        response.headers['Cache-Control']='no-store'
        return dict(mode='approved_analytic_overlay',approved_receipts=selected,assigned_source_lines=len(assignments),report=report,official_ledger_modified=False,actual_completeness_confirmed=False,production_authorized=False)

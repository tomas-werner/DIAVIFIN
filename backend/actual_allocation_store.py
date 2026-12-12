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
WITHDRAWAL_FORM='technical.actual_allocation_withdrawal'
WITHDRAWAL_ENGINE='diavifin.actual-allocation-withdrawal.v1'
FORMS=(FORM,WITHDRAWAL_FORM)
FAMILY='17'
ENGINE='diavifin.actual-allocation-receipt.v1'
MAX_RECEIPTS=100
MAX_BYTES=512*1024
FIELDS={'engine','author_id','source_revision','selection','assignments','source_splits','preview_digest','receipt_digest'}
router=APIRouter(prefix='/api/collab',tags=['actual-allocation-store'])

class Options(budget.Request):
    offset:StrictInt=Field(default=0,ge=0,le=100000)


class Save(a.Allocation):
    preview_digest:str=Field(pattern='^[a-f0-9]{64}$')

class Withdrawal(b.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    record_id:str=Field(min_length=1,max_length=128)
    receipt_digest:str=Field(pattern='^[a-f0-9]{64}$')
    reason:str=Field(min_length=1,max_length=500)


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


def verify_withdrawal(row):
    try:
        v=row['values']
        if (set(v)!={'engine','author_id','source_revision','target_id','target_digest','period_id','reason','receipt_digest'}
            or v['engine']!=WITHDRAWAL_ENGINE or row['status'] not in c.STAGES
            or not row.get('company') or not row.get('year')
            or type(row.get('version')) is not int or row['version']<1
            or (row.get('deleted') and row['status']!='draft')
            or not l.text(v['author_id'],128) or type(v['source_revision']) is not int or v['source_revision']<0
            or not l.text(v['target_id'],128) or not l.text(v['period_id'],128)
            or not l.text(v['reason'],500) or not isinstance(v['target_digest'],str)
            or len(v['target_digest'])!=64 or v['receipt_digest']!=seal(v)):
            raise ValueError('Withdrawal')
        return v
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RecursionError):
        l.fail('Recu de retrait analytique incoherent.',503)


def withdrawals(records):
    rows=[];reserved=set();retired=set()
    for code,r in records.values():
        if code!=WITHDRAWAL_FORM:continue
        v=verify_withdrawal(r);pair=records.get(v['target_id'])
        if not pair or pair[0]!=FORM:l.fail('Affectation cible du retrait absente.',503)
        target=pair[1];old=verify(target)
        if (target.get('deleted') or target['status']!='approved'
            or target['company']!=r['company'] or target['year']!=r['year']
            or old['receipt_digest']!=v['target_digest'] or old['selection']['period_id']!=v['period_id']):
            l.fail('Affectation cible du retrait incoherente.',503)
        rows.append((r,v,target))
        if r.get('deleted'):continue
        if target['id'] in reserved:l.fail('Un retrait actif existe deja pour cette affectation.',409)
        reserved.add(target['id'])
        if r['status']=='approved':retired.add(target['id'])
    if len(rows)>MAX_RECEIPTS:l.fail('Limite de recus de retrait atteinte.',413)
    return rows,retired


def inventory(records):
    _,retired=withdrawals(records)
    rows=[];seen=set();by_period={}
    for code,r in records.values():
        if code!=FORM:continue
        v=verify(r);rows.append((r,v))
        if r.get('deleted') or r['id'] in retired:continue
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
    affected={rid for rid,(code,r) in previous.items() if code in FORMS and records.get(rid)!=(code,r)}
    affected.update(rid for rid,(code,r) in records.items() if code in FORMS and previous.get(rid)!=(code,r))
    if affected!=({allowed[0]} if allowed else set()):l.fail('Affectation reservee au service analytique.',403)
    if allowed:
        rid,action=allowed;pair=records.get(rid);old=previous.get(rid)
        if not pair or pair[0] not in FORMS:l.fail('Operation analytique incoherente.',503)
        code,r=pair;verify(r) if code==FORM else verify_withdrawal(r)
        if action=='create':
            if old or r['status']!='draft' or r.get('deleted') or r['version']!=1:l.fail('Nouveau brouillon invalide.',409)
        else:
            if not old or old[0]!=code or old[1].get('deleted') or material(old[1])!=material(r) or r['version']!=old[1]['version']+1:
                l.fail('Contenu du recu immuable.',409)
            before=old[1]['status'];after=r['status']
            if action=='cancel':valid=before==after=='draft' and r.get('deleted') is True
            else:valid=not r.get('deleted') and (before,after) in {
                'submit':{('draft','submitted')},'review':{('submitted','reviewed')},
                'approve':{('reviewed','approved')},'return':{('submitted','draft'),('reviewed','draft')}
            }.get(action,set())
            if not valid:l.fail('Transition analytique interdite.',409)
    if affected or any(code in FORMS for code,_ in records.values()):inventory(records)


def history(conn,wid,row,form=FORM):
    """Use the immutable native SQL event journal as the actor proof."""
    v=verify(row) if form==FORM else verify_withdrawal(row);ev=c.record_events
    events=list(conn.execute(select(ev).where(ev.c.workspace_id==wid,ev.c.record_id==row['id']).order_by(ev.c.revision)).mappings())
    try:
        if not events or len(events)!=row['version']:raise ValueError('Version')
        prior=None;reviewer=None;author=v['author_id'];out=[]
        for n,event in enumerate(events,1):
            rr=json.loads(event['payload']);actor=event['actor_id'];action=event['action']
            if event['form_code']!=form or rr['version']!=n or material(rr)!=material(row):raise ValueError('Payload')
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


def checked_withdrawals(conn,wid,records):
    rows,retired=withdrawals(records)
    for r,v,target in rows:
        history(conn,wid,r,WITHDRAWAL_FORM)
        history(conn,wid,target)
    return rows,retired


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
    if v['engine']==WITHDRAWAL_ENGINE:
        return dict(id=row['id'],status=row['status'],cancelled=bool(row.get('deleted')),receipt_digest=v['receipt_digest'],target_id=v['target_id'],target_digest=v['target_digest'],period_id=v['period_id'],reason=v['reason'],timeline=timeline,official_ledger_modified=False,production_authorized=False)
    return dict(id=row['id'],status=row['status'],cancelled=bool(row.get('deleted')),receipt_digest=v['receipt_digest'],selection=v['selection'],assignments=v['assignments'],source_splits=v['source_splits'],timeline=timeline,official_ledger_modified=False,production_authorized=False)


@router.post('/workspaces/{wid}/analytic-budget/allocation-options',dependencies=[Depends(c.write_guard)])
def creation_options(wid:str,body:Options,request:Request,response:Response,user=Depends(c.require_user)):
    """Read-only candidates for the selected approved monthly report."""
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision);cid=sp['company_id']
        permission(conn,wid,user,role,'create')
        month(state,cid,body.period_id,open_required=True)
        if body.budget_scope!='approved':l.fail('Budget approuve requis.')
        c.ensure_record_index(conn,sp)
        rec=c.record_map(state);_,retired=checked_withdrawals(conn,wid,rec)
        reserved=set();rows=inventory(rec)
        for row,v in rows:
            history(conn,wid,row)
            if not row.get('deleted') and row['id'] not in retired:
                reserved.update(x['line_id'] for x in v['assignments'])
        baseline=budget.report(state,cid,body)
        a.s.verify_journal_receipts(rec)
        es,_=l.group(rec)
        reversed_ids={e.get('ledger_reversal_of') for e in es.values()}
        eligible=[]
        for item in baseline['rows']:
            if item['project_id'] and item['cost_center_id']:continue
            for lid in item['actual_line_ids']:
                if lid in reserved:continue
                source=l.row(l.LINE,rec,lid,cid);v=source['values'];eid=v['entry_id'];e=es.get(eid)
                if not e or e['status']!='approved' or not e.get('sage_source') or e.get('ledger_reversal_of') or eid in reversed_ids:continue
                eligible.append(dict(id=lid,entry_id=eid,account_code=item['account_code'],account_name=item['account_name'],
                    label=v['label'],date=e['values']['accounting_date'],piece=e['values']['piece_reference'],
                    project_id=item['project_id'],cost_center_id=item['cost_center_id'],
                    debit=format(l.amount(v['debit']),'.2f'),credit=format(l.amount(v['credit']),'.2f')))
        eligible.sort(key=lambda x:(x['date'],x['piece'],x['account_code'],x['id']))
        def axes(field,form):
            result=[]
            for rid,(code,row) in rec.items():
                if code!=form or row.get('company')!=cid or not l.active(row):continue
                try:l.line_axes(rec,{field:rid},cid,new_assignment=True)
                except HTTPException as exc:
                    if exc.status_code!=422:raise
                    continue
                result.append(dict(id=rid,code=l.val(row,'code'),name=l.val(row,'name')))
            if len(result)>5000:l.fail('Referentiel analytique trop volumineux.',413)
            return sorted(result,key=lambda x:(x['code'],x['id']))
        end=body.offset+200
        response.headers['Cache-Control']='no-store'
        return dict(revision=body.revision,period_id=body.period_id,scenario_id=body.scenario_id,plan_type=body.plan_type,
            source_lines=eligible[body.offset:end],total=len(eligible),offset=body.offset,next_offset=end if end<len(eligible) else None,
            projects=axes('project_id','core.project'),cost_centers=axes('cost_center_id','core.cost_center'),
            remaining_receipts=max(0,MAX_RECEIPTS-len(rows)),production_authorized=False)


@router.post('/workspaces/{wid}/analytic-budget/allocation-save',dependencies=[Depends(c.write_guard)])
def save(wid:str,body:Save,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision);cid=sp['company_id']
        permission(conn,wid,user,role,'create');year=month(state,cid,body.period_id,open_required=True)
        c.ensure_record_index(conn,sp)
        checked_withdrawals(conn,wid,c.record_map(state))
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


@router.post('/workspaces/{wid}/analytic-budget/allocation-withdrawal-save',dependencies=[Depends(c.write_guard)])
def save_withdrawal(wid:str,body:Withdrawal,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision);cid=sp['company_id']
        permission(conn,wid,user,role,'create');c.ensure_record_index(conn,sp)
        rec=c.record_map(state);checked_withdrawals(conn,wid,rec)
        target=l.row(FORM,rec,body.record_id,cid);old=verify(target)
        if target['status']!='approved' or old['receipt_digest']!=body.receipt_digest:
            l.fail('Affectation approuvee et empreinte courante requises.',409)
        history(conn,wid,target)
        year=month(state,cid,old['selection']['period_id'],open_required=True)
        if year!=target['year'] or not l.text(body.reason.strip(),500):
            l.fail('Justification explicite et exercice correspondant requis.')
        v=dict(engine=WITHDRAWAL_ENGINE,author_id=user['id'],source_revision=body.revision,
            target_id=target['id'],target_digest=old['receipt_digest'],period_id=old['selection']['period_id'],reason=body.reason.strip())
        v['receipt_digest']=seal(v)
        stamp=datetime.now(timezone.utc).isoformat();rid=str(uuid4())
        row=dict(id=rid,company=cid,year=year,status='draft',version=1,created=stamp,updated=stamp,values=v)
        state['rows'].setdefault(WITHDRAWAL_FORM,[]).append(row)
        result=c.commit_workspace(conn,sp,role,user,state,server_actual_allocation=(rid,'create'))
        response.headers['Cache-Control']='no-store'
        return dict(revision=result['revision'],receipt=info(row,history(conn,wid,row,WITHDRAWAL_FORM)))


@router.post('/workspaces/{wid}/analytic-budget/allocation-action',dependencies=[Depends(c.write_guard)])
def transition(wid:str,body:Action,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision);cid=sp['company_id'];c.ensure_record_index(conn,sp)
        permission(conn,wid,user,role,body.action);rec=c.record_map(state)
        checked_withdrawals(conn,wid,rec)
        pair=rec.get(body.record_id)
        if not pair or pair[0] not in FORMS:l.fail('Recu inconnu.',404)
        form=pair[0];row=l.row(form,rec,body.record_id,cid)
        v=verify(row) if form==FORM else verify_withdrawal(row)
        events=history(conn,wid,row,form);actor=user['id'];action=body.action
        if v['receipt_digest']!=body.receipt_digest:l.fail('Recu modifie.',409)
        if row.get('deleted') or row['status'] not in {'submit':('draft',),'review':('submitted',),'approve':('reviewed',),'return':('submitted','reviewed'),'cancel':('draft',)}[action]:
            l.fail('Transition analytique interdite.',409)
        if action in ('submit','cancel') and actor!=v['author_id'] or action in ('review','approve','return') and actor==v['author_id']:
            l.fail('Separation des acteurs obligatoire.',403)
        if action=='approve' and (events[-1]['action']!='reviewed' or events[-1]['actor_id']==actor):l.fail('Troisieme acteur distinct obligatoire.',403)
        if action not in ('return','cancel'):
            if form==FORM:
                month(state,cid,v['selection']['period_id'],open_required=True)
                recalculate(state,cid,body.revision,v)
            else:
                month(state,cid,v['period_id'],open_required=True)
        if action=='cancel':row['deleted']=True
        else:row['status']={'submit':'submitted','review':'reviewed','approve':'approved','return':'draft'}[action]
        row['version']+=1;row['updated']=datetime.now(timezone.utc).isoformat()
        result=c.commit_workspace(conn,sp,role,user,state,server_actual_allocation=(row['id'],action))
        response.headers['Cache-Control']='no-store'
        return dict(revision=result['revision'],receipt=info(row,history(conn,wid,row,form)))


@router.post('/workspaces/{wid}/analytic-budget/allocation-receipt',dependencies=[Depends(c.write_guard)])
def load(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision);c.ensure_record_index(conn,sp)
        rec=c.record_map(state);inventory(rec)
        pair=rec.get(body.record_id)
        if not pair or pair[0] not in FORMS or pair[1]['company']!=sp['company_id']:l.fail('Recu inconnu.',404)
        form,row=pair
        if form==WITHDRAWAL_FORM:
            target=rec[verify_withdrawal(row)['target_id']][1]
            history(conn,wid,target)
        response.headers['Cache-Control']='no-store'
        return info(row,history(conn,wid,row,form))


@router.post('/workspaces/{wid}/analytic-budget/allocation-inventory',dependencies=[Depends(c.write_guard)])
def listing(wid:str,body:Period,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision);cid=sp['company_id'];c.ensure_record_index(conn,sp)
        month(state,cid,body.period_id,open_required=False);items=[]
        permitted=[]
        for action in ('create','submit','review','approve','return','cancel'):
            try:permission(conn,wid,user,role,action)
            except HTTPException as exc:
                if exc.status_code!=403:raise
            else:permitted.append(action)
        try:month(state,cid,body.period_id,open_required=True)
        except HTTPException as exc:
            if exc.status_code!=422:raise
            is_open=False
        else:is_open=True
        rec=c.record_map(state);requests,retired=checked_withdrawals(conn,wid,rec)
        for row,v in inventory(rec):
            if v['selection']['period_id']!=body.period_id:continue
            if row['company']!=cid:l.fail('Recu hors societe.',503)
            history(conn,wid,row)
            items.append(dict(id=row['id'],status=row['status'],cancelled=bool(row.get('deleted')),receipt_digest=v['receipt_digest'],author_id=v['author_id'],assigned_source_lines=len(v['assignments']),created=row['created'],withdrawn=row['id'] in retired))
        response.headers['Cache-Control']='no-store'
        return dict(revision=body.revision,period_id=body.period_id,actor_id=user['id'],permitted_actions=permitted,period_open=is_open,receipts=sorted(items,key=lambda x:(x['created'],x['id'])),withdrawals=[info(r,history(conn,wid,r,WITHDRAWAL_FORM)) for r,v,_ in requests if r['company']==cid and v['period_id']==body.period_id],production_authorized=False)


@router.post('/workspaces/{wid}/analytic-budget/allocation-report',dependencies=[Depends(c.write_guard)])
def approved_report(wid:str,body:budget.Request,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision);cid=sp['company_id'];c.ensure_record_index(conn,sp)
        if body.budget_scope!='approved':l.fail('Budget approuve requis.')
        month(state,cid,body.period_id,open_required=False)
        rec=c.record_map(state);requests,retired=checked_withdrawals(conn,wid,rec)
        selected=[];assignments=[];saved=[]
        for row,v in sorted(inventory(rec),key=lambda pair:pair[0]['id']):
            if row['status']!='approved' or row.get('deleted') or row['id'] in retired or v['selection']['period_id']!=body.period_id:continue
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
        return dict(mode='approved_analytic_overlay',approved_receipts=selected,withdrawn_receipts=sorted(r['id'] for w,v,r in requests if w['status']=='approved' and not w.get('deleted') and v['period_id']==body.period_id),assigned_source_lines=len(assignments),report=report,official_ledger_modified=False,actual_completeness_confirmed=False,production_authorized=False)

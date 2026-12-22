"""RC8 collaborative tasks. Independent work tracking, not a financial approval.
Full-read workspace members can see team tasks; only authorized actors mutate.
All mutations serialized with membership and policy changes on workspace lock.
"""
from datetime import date, datetime, timezone
import json
from typing import Literal
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import Column, ForeignKey, String, Text, Integer, Table, Index, ForeignKeyConstraint, select, insert, update, func
from . import collaboration as c, task_assignment
from .read_access import get_policy as read_policy
from .write_access import get_policy as write_policy, catalog

router=APIRouter(prefix='/api/collab/workspaces/{wid}/team')
STATES=('assigned','in_progress','submitted','returned','approved','cancelled')
TERMINAL={'approved','cancelled'}
tasks=c.team_tasks
events=c.team_events
FAMILY=catalog()[0]['workflow.task']

class Create(BaseModel):
    model_config=ConfigDict(extra='forbid')
    title:str=Field(min_length=1,max_length=160)
    mission:str=Field(default='',max_length=120)
    description:str=Field(default='',max_length=4000)
    assignee:str=Field(min_length=1,max_length=36)
    due_on:str=Field(min_length=10,max_length=10)
    priority:Literal['low','normal','high','urgent']='normal'

class Action(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision:StrictInt=Field(ge=1)
    action:Literal['start','submit','return','approve','cancel','comment','log','reassign']
    note:str=Field(default='',max_length=2000)
    assignee:str|None=Field(default=None,max_length=36)
    minutes:StrictInt|None=Field(default=None,ge=1,le=1440)
    work_date:str|None=Field(default=None,max_length=10)

def day(v):
    try:
        d=date.fromisoformat(v)
        if d.isoformat()!=v:raise ValueError()
        return d
    except (ValueError,TypeError):raise HTTPException(422,'Date ISO invalide.')

def today():return datetime.now(timezone.utc).date()
def right(conn,wid,uid,act):
    p=write_policy(conn,wid,uid)
    return p is None or act in p['families'].get(FAMILY,[])
def require_right(conn,wid,uid,act):
    if not right(conn,wid,uid,act):raise HTTPException(403,'Action hors habilitation de travail collaboratif.')
def eligible(conn,wid,uid):
    r=conn.execute(select(c.members.c.role,c.users.c.active).join(c.users,c.users.c.id==c.members.c.user_id).where(c.members.c.workspace_id==wid,c.members.c.user_id==uid)).first()
    return bool(r and r.active and r.role in ('editor','reviewer') and read_policy(conn,wid,uid)['mode']=='full' and right(conn,wid,uid,'edit') and right(conn,wid,uid,'submit'))
def require_assignee(conn,wid,uid):
    if not eligible(conn,wid,uid):raise HTTPException(422,'Responsable non habilité à réaliser et soumettre les tâches de ce dossier.')
def load(conn,wid,tid):
    r=conn.execute(select(tasks).where(tasks.c.workspace_id==wid,tasks.c.id==tid)).mappings().first()
    if not r:raise HTTPException(404,'Tâche introuvable.')
    return dict(r)
def emit(conn,row,user,action,note='',minutes=0,work_date=None):
    conn.execute(insert(events).values(workspace_id=row['workspace_id'],task_id=row['id'],revision=row['revision'],actor=user['id'],created=row['updated'],action=action,note=note,minutes=minutes,work_date=work_date,snapshot=c.dumps(row)))
def actions_for(conn,wid,row,user,role):
    uid=user['id'];s=row['status'];own=row['assignee']==uid;review=role=='reviewer';out=[]
    if s in TERMINAL:return out
    if role not in ('editor','reviewer'):return out
    if (own or review) and right(conn,wid,uid,'edit'):out.append('comment')
    if own and eligible(conn,wid,uid):
        if s in ('assigned','returned'):out.append('start')
        if s=='in_progress':out.extend(['log','submit'])
    if review:
        if s in ('assigned','in_progress','returned') and right(conn,wid,uid,'edit'):out.append('reassign')
        if s!='submitted' and right(conn,wid,uid,'delete'):out.append('cancel')
        if s=='submitted' and not own and row['submitted_by']!=uid:
            if right(conn,wid,uid,'return'):out.append('return')
            if right(conn,wid,uid,'approve'):out.append('approve')
    return out

@router.get('')
def board(wid:str,view:Literal['all','mine','review','late']='all',offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.lock_workspace(conn,wid,user)
        members=[dict(r) for r in conn.execute(select(c.users.c.id,c.users.c.name,c.members.c.role,c.users.c.active).join(c.members,c.members.c.user_id==c.users.c.id).where(c.members.c.workspace_id==wid)).mappings()]
        roster=[dict(r,eligible=eligible(conn,wid,r['id'])) for r in members]
        base=tasks.c.workspace_id==wid;open_=tasks.c.status.not_in(TERMINAL);late=tasks.c.due_on<today().isoformat()
        filters={'all':[], 'mine':[tasks.c.assignee==user['id']], 'review':[tasks.c.status=='submitted'],'late':[open_,late]}[view]
        rows=[dict(r) for r in conn.execute(select(tasks).where(base,*filters).order_by(tasks.c.due_on,tasks.c.id).offset(offset).limit(limit)).mappings()]
        names={r['id']:r['name'] for r in members}
        for r in rows:r['actions']=actions_for(conn,wid,r,user,role);r['assignee_name']=names.get(r['assignee'],'Compte retiré')
        counts={s:0 for s in STATES};team={}
        for uid,s,n in conn.execute(select(tasks.c.assignee,tasks.c.status,func.count()).where(base).group_by(tasks.c.assignee,tasks.c.status)):
            counts[s]+=n;t=team.setdefault(uid,{'name':names.get(uid,'Compte retiré'),'open':0,'review':0,'approved':0,'minutes':0,'late':0})
            if s not in TERMINAL:t['open']+=n
            if s=='submitted':t['review']+=n
            if s=='approved':t['approved']+=n
        for uid,n in conn.execute(select(tasks.c.assignee,func.count()).where(base,open_,late).group_by(tasks.c.assignee)):team[uid]['late']=n
        for uid,m in conn.execute(select(events.c.actor,func.sum(events.c.minutes)).where(events.c.workspace_id==wid,events.c.minutes>0).group_by(events.c.actor)):
            t=team.setdefault(uid,{'name':names.get(uid,'Compte retiré'),'open':0,'review':0,'approved':0,'minutes':0,'late':0});t['minutes']=m
        total=conn.execute(select(func.count()).select_from(tasks).where(base,*filters)).scalar_one()
        return {'workflow_tasks':task_assignment.pending(space),'revision':space['revision'],'label':space['label'],'role':role,'user_id':user['id'],'today':today().isoformat(),'can_create':role=='reviewer' and right(conn,wid,user['id'],'create'),'members':roster,'counts':counts,'late':sum(t['late'] for t in team.values()),'team':list(team.values()),'items':rows,'total':total,'offset':offset}

@router.post('',dependencies=[Depends(c.write_guard)])
def create_task(wid:str,body:Create,user=Depends(c.require_user)):
    day(body.due_on)
    if not body.title.strip():raise HTTPException(422,'Titre obligatoire.')
    with c.engine().begin() as conn:
        _,role=c.lock_workspace(conn,wid,user)
        if role!='reviewer':raise HTTPException(403,'Affectation réservée au contrôleur.')
        require_right(conn,wid,user['id'],'create');require_assignee(conn,wid,body.assignee)
        now=int(datetime.now(timezone.utc).timestamp());row=dict(workspace_id=wid,id=str(uuid4()),title=body.title.strip(),mission=body.mission.strip(),description=body.description.strip(),assignee=body.assignee,creator=user['id'],due_on=body.due_on,priority=body.priority,status='assigned',revision=1,submitted_by=None,approved_by=None,created=now,updated=now,minutes=0)
        conn.execute(insert(tasks).values(**row));emit(conn,row,user,'create')
        return {'id':row['id'],'revision':1}

@router.get('/{tid}/history')
def history(wid:str,tid:str,offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        c.lock_workspace(conn,wid,user);load(conn,wid,tid)
        return [dict(r) for r in conn.execute(select(events.c.revision,events.c.created,events.c.action,events.c.note,events.c.minutes,events.c.work_date,c.users.c.name.label('actor_name'),events.c.snapshot).join(c.users,c.users.c.id==events.c.actor).where(events.c.workspace_id==wid,events.c.task_id==tid).order_by(events.c.revision.desc()).offset(offset).limit(limit)).mappings()]

@router.post('/{tid}/actions',dependencies=[Depends(c.write_guard)])
def act(wid:str,tid:str,body:Action,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        _,role=c.lock_workspace(conn,wid,user);row=load(conn,wid,tid)
        if row['revision']!=body.revision:raise HTTPException(409,'Tâche modifiée. Actualiser avant de recommencer.')
        a=body.action;note=body.note.strip()
        if a not in actions_for(conn,wid,row,user,role):raise HTTPException(403,'Action non autorisée sur cette tâche.')
        if a in ('comment','return','cancel','reassign','log') and not note:raise HTTPException(422,'Commentaire ou motif obligatoire.')
        if (a=='reassign')!=(body.assignee is not None) or (a=='log')!=(body.minutes is not None) or (a=='log')!=(body.work_date is not None):raise HTTPException(422,'Paramètres incompatibles avec cette action.')
        if a=='log':
            d=day(body.work_date)
            if d>today():raise HTTPException(422,'Date de travail future.')
            used=conn.execute(select(func.coalesce(func.sum(events.c.minutes),0)).where(events.c.workspace_id==wid,events.c.actor==user['id'],events.c.work_date==body.work_date)).scalar_one()
            # Per-dossier daily cap only. Never use as a payroll system.
            if used+body.minutes>1440:raise HTTPException(422,'Durée journalière supérieure à 24 heures.')
            row['minutes']+=body.minutes
        if a=='reassign':
            require_assignee(conn,wid,body.assignee)
            if body.assignee==row['assignee']:raise HTTPException(422,'Responsable inchangé.')
            row.update(assignee=body.assignee,status='assigned',submitted_by=None)
        if a in ('start','submit','return','approve','cancel'):row['status']={'start':'in_progress','submit':'submitted','return':'returned','approve':'approved','cancel':'cancelled'}[a]
        if a=='submit':row['submitted_by']=user['id']
        if a=='return':row['submitted_by']=None
        if a=='approve':row['approved_by']=user['id']
        row['revision']+=1;row['updated']=int(datetime.now(timezone.utc).timestamp())
        changed=conn.execute(update(tasks).where(tasks.c.workspace_id==wid,tasks.c.id==tid,tasks.c.revision==body.revision).values(**row)).rowcount
        if changed!=1:raise HTTPException(409,'Conflit de version.')
        emit(conn,row,user,a,note,body.minutes or 0,body.work_date)
        return {'ok':True,'revision':row['revision']}


@router.post('/workflow', dependencies=[Depends(c.write_guard)])
def workflow(wid: str, body: task_assignment.Command, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        return task_assignment.execute(conn, wid, user, body)

"""Opt-in budget routing with atomic scenario/line transitions.

A dedicated monthly budget or forecast, not other planning registers. Existing
workspace transaction, permissions, history, and separation of duties apply.
"""
from collections import Counter
import json
import time
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field, StrictInt, StrictStr
from sqlalchemy import select
from . import collaboration as c, budget_builder as b, planning_controls as pc
from . import statement_builder as sb, accounting_ledger as l
from . import workflow_builder as wf
from .deployment import settings
from .modules.budgeting.application import monthly_readback, monthly_coverage
from .modules.budgeting.infrastructure import monthly_reader
from .modules.budgeting.application.recipe_contract import RecipeFailure
from .pilot_repository import verify_head

router=APIRouter(prefix='/api/collab',tags=['budget-approval'])
SCENARIO=b.SCENARIO
LINE=b.LINE
MAX_LINES=2000
STEPS={'submit':(('draft',),'submitted'),'review':(('submitted',),'reviewed'),
       'approve':(('reviewed',),'approved'),'return':(('submitted','reviewed'),'draft')}

class Selection(b.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    scenario_id:b.ID

class Action(Selection):
    action:Literal['submit','review','approve','return']
    digest:Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]

def children(records,sid):
    return {rid:(code,r) for rid,(code,r) in records.items()
            if code in pc.SCENARIO_CHILDREN and r['values'].get('scenario_id')==sid and not r.get('deleted')}

def has_budget(records,sid):
    return any(code==LINE for code,_ in children(records,sid).values())

def material(row):
    return {k:v for k,v in row.items() if k not in ('status','version','updated')}

def snapshot(state,cid,sid,require_open=True):
    rec,co,s,y,periods=b.horizon(state,cid,sid)
    items=children(rec,sid)
    if not items or not has_budget(rec,sid):b.fail('Scenario budget/forecast vide.')
    if any(code!=LINE for code,_ in items.values()):
        b.fail('Scenario mixte : isoler le budget/forecast mensuel des autres registres.')
    if len(items)>MAX_LINES:b.fail('Trop de lignes pour une validation atomique.',413)
    if require_open and (pc.closed(y) or any(pc.closed(p) for _,_,p in periods)):
        b.fail('Exercice ou periode cloturee : validation refusee.')
    if any(r['status']!=s['status'] for _,r in items.values()):
        b.fail('Statuts du scenario et de ses lignes divergents.',409)
    deps={co['id']:('core.company',co),y['id']:(l.FY,y)}
    deps.update({p['id']:(l.PERIOD,p) for _,_,p in periods})
    counts=Counter();totals=Counter();covered=set();line_ids=set()
    for kind in ('budget','forecast'):
        rows,other=b.native_rows(rec,co,s,y,periods,kind)
        if other:b.fail('Isoler les lignes annuelles ou trimestrielles.')
        for key,(row,amount,code) in rows.items():
            if row['id'] in line_ids:b.fail('Ligne budgetaire dupliquee.')
            line_ids.add(row['id']);counts[kind]+=1
            covered.add((kind,key[0]));totals[kind+':'+code[0]]+=amount
            for field,form in (('account_id',l.ACCOUNT),('project_id','core.project'),
                               ('cost_center_id','core.cost_center')):
                rid=l.val(row,field)
                if rid:deps[rid]=(form,l.row(form,rec,rid,cid))
    if line_ids!=set(items):b.fail('Ligne de plan inconnue ou non couverte.')
    base_period=l.val(s,'base_period_id')
    if base_period:deps[base_period]=(l.PERIOD,l.row(l.PERIOD,rec,base_period,cid))
    proof=dict(scenario=material(s),lines=[material(items[rid][1]) for rid in sorted(items)],
               references=[(code,r) for _,(code,r) in sorted(deps.items())])
    return dict(scenario=s,lines=[items[rid][1] for rid in sorted(items)],
        fingerprint=sb.digest(proof),line_counts=dict(counts),
        totals=[dict(plan_type=k.split(':')[0],account_class=k.split(':')[1],amount=b.fmt(v))
                for k,v in sorted(totals.items())],
        missing_months=[dict(plan_type=k,period_id=p['id']) for k in sorted(counts)
                        for _,_,p in periods if (k,p['id']) not in covered])

def submitted_proof(conn,wid,cid,sid,current):
    events=c.record_events.c
    event=conn.execute(select(events.revision).where(events.workspace_id==wid,
        events.record_id==sid,events.action=='submitted').order_by(events.revision.desc()).limit(1)).scalar_one_or_none()
    if event is None:b.fail('Soumission du budget non prouvee.',409)
    raw=conn.execute(select(c.versions.c.state).where(c.versions.c.workspace_id==wid,c.versions.c.revision==event)).scalar_one_or_none()
    if raw is None:b.fail('Version de soumission absente.',409)
    original=snapshot(json.loads(raw),cid,sid,require_open=False)
    if original['fingerprint']!=current['fingerprint']:
        b.fail('Sources du budget modifiees depuis soumission : retourner en brouillon.',409)

def guard(conn,wid,prior,records,state):
    """Common write-path guard, only when budget routing is enabled."""
    affected=set()
    for rid in prior.keys()|records.keys():
        old,new=prior.get(rid),records.get(rid)
        if old==new:continue
        for pair in (old,new):
            if not pair:continue
            code,row=pair
            if code==SCENARIO:affected.add(rid)
            elif code in pc.SCENARIO_CHILDREN:
                sid=row['values'].get('scenario_id')
                if isinstance(sid,str) and sid:affected.add(sid)
    for sid in sorted(affected):
        if not (has_budget(prior,sid) or has_budget(records,sid)):continue
        old,new=prior.get(sid),records.get(sid)
        if not new or new[0]!=SCENARIO or new[1].get('deleted'):
            b.fail('Scenario budgetaire actif requis.')
        before=old[1]['status'] if old else 'draft'
        after=new[1]['status']
        prior_children=children(prior,sid);now_children=children(records,sid)
        if before==after=='draft':
            if any(code==LINE and r['status']!='draft' and prior.get(r['id'])!=(code,r)
                   for code,r in now_children.values()):
                b.fail('Soumettre le scenario et ses lignes ensemble.',409)
            continue
        if not old or material(old[1])!=material(new[1]):
            b.fail('En-tete verrouille : retourner avant modification.',409)
        if set(prior_children)!=set(now_children) or any(
            prior_children[rid][0]!=code or material(prior_children[rid][1])!=material(r)
            for rid,(code,r) in now_children.items()):
            b.fail('Budget verrouille : aucune modification simultanee.',409)
        if before==after:
            if prior_children!=now_children:b.fail('Changer le statut du scenario et de ses lignes ensemble.',409)
            continue
        if any(code!=LINE or r['status']!=after or prior_children[rid][1]['status']!=before
               for rid,(code,r) in now_children.items()):
            b.fail('Transition atomique du scenario budget/forecast et de toutes ses lignes requise.',409)
        if after=='draft':continue
        current=snapshot(state,new[1]['company'],sid)
        if before in ('submitted','reviewed'):
            submitted_proof(conn,wid,new[1]['company'],sid,current)

def _coverage(state,cid,sid,lines):
    records,_,_,_,periods=b.horizon(state,cid,sid)
    months=[(p['id'],start.isoformat()[:7]) for start,_,p in periods]
    return monthly_coverage.build(months,lines,{rid:r['values'] for rid,(_,r) in records.items()})


def preview_data(conn,wid,state,cid,body,user,role):
    rule=wf.current(conn,wid);p=rule['rules'].get(SCENARIO)
    d=snapshot(state,cid,body.scenario_id,require_open=False)
    s=d['scenario']
    ev=c.record_events.c
    history=conn.execute(select(ev.action,ev.actor_id,ev.created,ev.revision).where(
            ev.workspace_id==wid,ev.record_id==s['id']).order_by(ev.revision.desc()).limit(30)).mappings()
    # A routing hint for this session only. commit_workspace still checks
    # rights, delegation, contributors and separation of duties on every write.
    routed_action=None
    route={'submitted':('review','reviewers'),'reviewed':('approve','approvers')}.get(s['status'])
    if route and p and role=='reviewer':
        action,slot=route
        if wf.routing_principal(conn,wid,user['id'],SCENARIO,p,slot,int(time.time())) is not None:
            routed_action=action
    result=dict(engine='diavifin.budget-approval.v1',revision=body.revision,routed_action=routed_action,
        scenario_id=s['id'],scenario_code=l.val(s,'code'),scenario_label=l.val(s,'label'),
        scenario_revision=int(l.val(s,'revision')),status=s['status'],role=role,
        policy_configured=p is not None,policy_version=rule['version'],
        fingerprint=d['fingerprint'],line_count=len(d['lines']),line_counts=d['line_counts'],
        totals=d['totals'],missing_months=d['missing_months'],history=[dict(x) for x in history],
        note='Validation des lignes saisies uniquement : pas de certification de couverture, stocks, engagements ou tresorerie. Les scenarios mixtes doivent etre separes.',
        production_authorized=False)
    result['monthly_coverage']=_coverage(state,cid,s['id'],d['lines'])
    if monthly_reader.enabled(settings):
        result['normalized_read_available'] = True
    result['digest']=sb.digest(result)
    return result


class ReadSelection(Selection):
    fingerprint: Annotated[StrictStr, Field(pattern=r'^[a-f0-9]{64}$')]


def _monthly_values(state, cid, dossier):
    rec = c.record_map(state)
    def values(rid):
        return rec[rid][1]['values']
    def axis(rid):
        return values(rid)['code'] if rid else None
    expected = {}
    for row in dossier['lines']:
        v = row['values']
        period = values(v['period_id'])
        key = (period['start_date'], period['end_date'], v['plan_type'],
               axis(v['account_id']), axis(v.get('project_id')), axis(v.get('cost_center_id')))
        if key in expected or v.get('source_document_id'):
            raise RecipeFailure(409)
        expected[key] = pc.amount(v['amount'])
    s = dossier['scenario']
    if s['values'].get('source_document_id') or s['values'].get('base_period_id'):
        raise RecipeFailure(409)
    return values(cid), s['values'], values(s['year']), expected


@router.post('/workspaces/{wid}/budget-approval/normalized-read',
             dependencies=[Depends(c.write_guard)], include_in_schema=False)
def normalized_read(wid:str,body:ReadSelection,request:Request,response:Response,user=Depends(c.require_user)):
    if not monthly_reader.enabled(settings):
        raise HTTPException(404, 'Consultation indisponible.')
    with c.engine().begin() as conn:
        sp,_,state = b._space(conn,wid,user,request,body.revision)
        verify_head(conn,sp)
        cid = sp['company_id']
        dossier = snapshot(state,cid,body.scenario_id,require_open=False)
        if body.fingerprint != dossier['fingerprint']:
            b.fail('Dossier modifié. Actualisez le budget.',409)
        try:
            expected = _monthly_values(state,cid,dossier)
            rows = monthly_reader.read(user['id'],wid,cid,body.scenario_id)
            report = monthly_readback.reconcile(*expected,rows)
        except RecipeFailure as exc:
            detail = {403:'Accès au budget normalisé refusé.',
                      409:'Le budget PostgreSQL et le dossier ne concordent pas. Vérifiez la version et les lignes.'}
            raise HTTPException(exc.status,detail.get(exc.status,'Lecture PostgreSQL indisponible.')) from None
        except (KeyError,TypeError,ValueError,ArithmeticError):
            b.fail('Dossier non comparable.',409)
        c.live_session(conn,request,user)
        response.headers['Cache-Control']='no-store'
        return dict(report,revision=body.revision,scenario_id=body.scenario_id,
                    fingerprint=body.fingerprint)


@router.post('/workspaces/{wid}/budget-approval/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        response.headers['Cache-Control']='no-store'
        return preview_data(conn,wid,state,sp['company_id'],body,user,role)

class CoverageExport(Selection):
    digest:Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]
    format:Literal['xlsx','csv']


@router.post('/workspaces/{wid}/budget-approval/export',dependencies=[Depends(c.write_guard)])
def coverage_export(wid:str,body:CoverageExport,request:Request,user=Depends(c.require_user)):
    from .review_exports import budget_download
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        cid=sp['company_id']
        preview=preview_data(conn,wid,state,cid,body,user,role)
        if body.digest!=preview['digest']:
            b.fail('Aperçu modifié. Rechargez le scénario avant l’export.',409)
    return budget_download(wid,cid,preview,body.format)


@router.post('/workspaces/{wid}/budget-approval/action',dependencies=[Depends(c.write_guard)])
def action(wid:str,body:Action,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision)
        if role not in ('editor','reviewer'):b.fail('Lecture seule.',403)
        c.ensure_record_index(conn,sp)
        d=preview_data(conn,wid,state,sp['company_id'],body,user,role)
        if not d['policy_configured']:b.fail('Configurer le circuit budgetaire distinct avant toute action.',409)
        if d['digest']!=body.digest:b.fail('Sources modifiees : actualiser.',409)
        before,after=STEPS[body.action]
        if d['status'] not in before:b.fail('Transition budgetaire invalide.',409)
        records=c.record_map(state)
        records[body.scenario_id][1]['status']=after
        for _,r in children(records,body.scenario_id).values():r['status']=after
        result=c.commit_workspace(conn,sp,role,user,state)
        response.headers['Cache-Control']='no-store'
        return dict(revision=result['revision'],scenario_id=body.scenario_id,status=after,
                    line_count=d['line_count'],production_authorized=False)


def approval_receipt(conn,wid,state,cid,sid):
    """Historical proof of the recorded approval, not current budget valuation.

    Resolve policy at each event from its immutable base revision. A legacy
    approval lacking the configured route is never upgraded to a V5 receipt.
    The canonical workspace/index verification is performed by the caller.
    """
    records=c.record_map(state)
    current=l.row(SCENARIO,records,sid,cid)
    if current['status']!='approved':
        b.fail('Un budget approuve est requis pour le justificatif.',409)
    wf.current(conn,wid)  # reconcile policy history against its admin events
    ev=c.record_events.c
    events=[dict(x) for x in conn.execute(select(ev.action,ev.actor_id,ev.revision,ev.created)
        .where(ev.workspace_id==wid,ev.record_id==sid,ev.action.in_(['submitted','reviewed','approved']))
        .order_by(ev.revision.desc()).limit(3)).mappings()]
    events.reverse()
    if [x['action'] for x in events]!=['submitted','reviewed','approved'] or len({x['actor_id'] for x in events})!=3:
        b.fail('Circuit independant historique non prouve.',409)
    if not events[0]['revision']<events[1]['revision']<events[2]['revision']:
        b.fail('Ordre des evenements budgetaires incoherent.',503)
    policies=[dict(x) for x in conn.execute(select(c.workflow_policies).where(
        c.workflow_policies.c.workspace_id==wid).order_by(c.workflow_policies.c.version)).mappings()]
    snapshots=[];timeline=[]
    for event in events:
        rev=event['revision'];stage=event['action']
        raw=conn.execute(select(c.versions.c.state).where(c.versions.c.workspace_id==wid,
            c.versions.c.revision==rev)).scalar_one_or_none()
        if raw is None:b.fail('Version historique budgetaire absente.',503)
        d=snapshot(json.loads(raw),cid,sid,require_open=False)
        if d['scenario']['status']!=stage:
            b.fail('Statut historique divergent.',503)
        versions=[p for p in policies if p['base_revision']<rev]
        p=versions[-1] if versions else None
        rule=json.loads(p['rules']).get(SCENARIO) if p else None
        if not rule or not rule['distinct']:
            b.fail('Approbation historique hors circuit configure.',409)
        # Each line must have been transitioned in the exact same transaction
        # and by the same actor as the header. No inferred approvals.
        expected={r['id'] for r in d['lines']}
        found=set()
        ids=sorted(expected)
        for start in range(0,len(ids),400):
            found.update(conn.execute(select(ev.record_id).where(ev.workspace_id==wid,
                ev.record_id.in_(ids[start:start+400]),ev.revision==rev,ev.action==stage,
                ev.actor_id==event['actor_id'],ev.form_code==LINE)).scalars())
        if found!=expected:
            b.fail('Preuve de transition atomique incomplete.',409)
        snapshots.append(d)
        timeline.append(dict(**event,policy_version=p['version'],
            policy_digest=wf.policy_digest(p),line_count=len(expected)))
    if len({x['fingerprint'] for x in snapshots})!=1:
        b.fail('Le contenu soumis et approuve diverge.',503)
    approved=snapshots[-1]
    # The current master data may change after approval. Reproduce the exact
    # historical budget; never recompute it using today's account labels.
    live=children(records,sid)
    if (material(current)!=material(approved['scenario']) or
        set(live)!={r['id'] for r in approved['lines']} or
        any(live[r['id']][0]!=LINE or live[r['id']][1]['status']!='approved'
            or material(live[r['id']][1])!=material(r) for r in approved['lines'])):
        b.fail('Budget courant divergent de la version approuvee.',503)
    result=dict(engine='diavifin.budget-approval-receipt.v1',workspace_id=wid,
        company_id=cid,scenario_id=sid,scenario_revision=int(l.val(approved['scenario'],'revision')),
        approved_workspace_revision=events[-1]['revision'],fingerprint=approved['fingerprint'],
        scenario=approved['scenario'],lines=approved['lines'],timeline=timeline,
        line_counts=approved['line_counts'],totals=approved['totals'],missing_months=approved['missing_months'],
        historical_approval_recorded=True,coverage_certified=False,production_authorized=False,
        note='Justificatif du circuit enregistre sur les lignes historiques. Pas de signature electronique, de certification de couverture, de validation des simulations ni de reconstitution des habilitations externes.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/budget-approval/receipt',dependencies=[Depends(c.write_guard)])
def receipt(wid:str,body:Selection,request:Request,user=Depends(c.require_user),format:Literal['json','xlsx']='json'):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        d=approval_receipt(conn,wid,state,sp['company_id'],body.scenario_id)
        if format=='xlsx':
            # Reconstruct the matrix from the exact version just verified above.
            raw=conn.execute(select(c.versions.c.state).where(c.versions.c.workspace_id==wid,
                c.versions.c.revision==d['approved_workspace_revision'])).scalar_one()
            grid=_coverage(json.loads(raw),d['company_id'],body.scenario_id,d['lines'])
    if format=='xlsx':
        from .review_exports import approval_download
        return approval_download(d,grid)
    return Response(json.dumps(d,ensure_ascii=False,indent=2),media_type='application/json',
        headers={'Cache-Control':'no-store','Content-Disposition':'attachment; filename="DIAVIFIN_budget_approuve_'+d['digest'][:12]+'.json"'})

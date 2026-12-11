"""Budget version preparation on native pilot records.

Copy only budget/forecast lines, never actuals, approvals, simulations or
payment schedules. Original scenario and lines are not changed. The new
version belongs to the same scenario code and fiscal year. No new SQL table.
"""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from typing import Literal, Annotated
from uuid import uuid4
from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, StrictStr
from . import budget_builder as b, collaboration as c, planning_controls as pc
from . import statement_builder as sb, accounting_ledger as l

router=APIRouter(prefix='/api/collab',tags=['budget-revision'])

class Revision(b.Selection):
    target_type: Literal['budget','forecast']
    label: Annotated[StrictStr,Field(min_length=1,max_length=200)]
    reason: Annotated[StrictStr,Field(min_length=1,max_length=500)]

class Apply(Revision):
    digest: Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]

def proposal(state,cid,body):
    rec,co,s,y,periods=b.horizon(state,cid,body.scenario_id)
    if pc.closed(y) or any(pc.closed(p) for _,_,p in periods):
        b.fail('Exercice ou période clôturée : copie non disponible dans ce périmètre.')
    if not body.label.strip() or not body.reason.strip():
        b.fail('Libellé et motif obligatoires.')
    code=l.val(s,'code')
    revisions=[]
    for form,r in rec.values():
        if form==b.SCENARIO and not r.get('deleted') and r.get('company')==cid and l.val(r,'code')==code:
            pc.revision(l.val(r,'revision'))
            revisions.append(int(l.val(r,'revision')))
    version=max(revisions)+1
    if version>2147483647:b.fail('Numéro de version hors limites.')
    native,other=b.native_rows(rec,co,s,y,periods,body.plan_type)
    if other:b.fail('Isoler les lignes non mensuelles avant duplication.')
    if not native:b.fail('Aucune ligne budgétaire à reprendre.')
    if len(native)>2000:b.fail('Version trop volumineuse pour une duplication unique.',413)
    lines=[]
    for key,(r,amount,account_code) in sorted(native.items()):
        v={k:deepcopy(r['values'].get(k)) for k in ('period_id','account_id','project_id','cost_center_id','amount','currency_code','fx_rate_to_base','justification')}
        v['plan_type']=body.target_type
        lines.append(dict(source_id=r['id'],source_digest=sb.digest(r),values=v))
    omitted=Counter(form for form,r in rec.values() if form in pc.SCENARIO_CHILDREN and form!=b.LINE
                    and not r.get('deleted') and r.get('company')==cid and r['values'].get('scenario_id')==s['id'])
    scenario=dict(code=code,label=body.label.strip(),scenario_type=l.val(s,'scenario_type'),
                  revision=version,start_date=l.val(s,'start_date'),end_date=l.val(s,'end_date'),
                  base_period_id=l.val(s,'base_period_id'),
                  notes='Version issue de '+s['id']+' / v'+str(l.val(s,'revision'))+' | '+body.reason.strip())
    result=dict(engine='diavifin.budget-revision.v5.design.v1',revision=body.revision,
                company_id=cid,year_id=y['id'],source_scenario_id=s['id'],source_plan=body.plan_type,
                source_digest=sb.digest(s),target_scenario=scenario,target_plan=body.target_type,
                line_count=len(lines),lines=lines,omitted_registers=dict(omitted),
                status='draft',production_authorized=False,
                note='Copie des lignes mensuelles uniquement. Hypothèses et échéanciers à reprendre séparément. La version d’origine est inchangée ; aucune approbation transférée.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/budget-revision/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Revision,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return proposal(state,sp['company_id'],body)

@router.post('/workspaces/{wid}/budget-revision/create',dependencies=[Depends(c.write_guard)])
def create(wid:str,body:Apply,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision)
        if role not in ('editor','reviewer'):b.fail('Lecture seule.',403)
        d=proposal(state,sp['company_id'],body)
        if d['digest']!=body.digest:b.fail('Sources modifiées : recalculer la proposition.',409)
        sid=str(uuid4());stamp=datetime.now(timezone.utc).isoformat()
        def add(form,rid,values):
            state['rows'].setdefault(form,[]).append(dict(id=rid,company=sp['company_id'],year=d['year_id'],
                status='draft',version=1,created=stamp,updated=stamp,values=values))
        add(b.SCENARIO,sid,d['target_scenario'])
        ids=[]
        for item in d['lines']:
            rid=str(uuid4());ids.append(rid)
            add(b.LINE,rid,dict(item['values'],scenario_id=sid))
        committed=c.commit_workspace(conn,sp,role,user,state)
        response.headers['Cache-Control']='no-store'
        return dict(revision=committed['revision'],scenario_id=sid,scenario_version=d['target_scenario']['revision'],
                    line_ids=ids,created_count=len(ids),status='draft',production_authorized=False)

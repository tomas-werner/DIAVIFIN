"""RC3: authoritative server calculation on saved, company-scoped financial rows.
No database changes from the Node process. Legacy captures remain unverified.
"""
from datetime import datetime, timezone, date
import hashlib, json, os, re, shutil, subprocess, threading
from pathlib import Path
from uuid import uuid4
from fastapi import HTTPException, Depends
from pydantic import BaseModel, Field
from sqlalchemy import Table, Column, String, Integer, ForeignKey, select, insert
from . import collaboration as c
from .reporting_controls import REPORT, SCHEMA, obj, config, capture

ROOT=Path(__file__).resolve().parent.parent
PROOF='diavifin.server-calculation.v1'
CAPACITY=threading.BoundedSemaphore(2)
MAX_INPUT=4*1024*1024
MAX_OUTPUT=2*1024*1024
MAX_LINES=2000
# Server-controlled receipt; a marker in old JSON alone is not authoritative.
proofs=Table('pilot_financial_proofs',c.meta,
    Column('workspace_id',ForeignKey(c.spaces.c.id),primary_key=True),
    Column('report_id',String(128),primary_key=True),
    Column('actor_id',ForeignKey(c.users.c.id),nullable=False),
    Column('source_revision',Integer,nullable=False),
    Column('source_digest',String(64),nullable=False),
    Column('payload_sha256',String(64),nullable=False),
    Column('created',String(48),nullable=False))

class Selection(BaseModel):
    snapshot_id:str=Field(min_length=1,max_length=128)
    mapping:dict[str,str]=Field(default_factory=dict,max_length=50)

class Calculation(BaseModel):
    revision:int=Field(ge=0,le=2147483646)
    selections:list[Selection]=Field(min_length=1,max_length=8)
    currency:str=Field(pattern=r'^[A-Z]{3}$')
    config:dict
    title:str=Field(default='Rapport financier',min_length=1,max_length=150)
    notes:str=Field(default='',max_length=2000)
    anchor_year:str=Field(default='',max_length=128)


def fail(message,status=422): raise HTTPException(status,message)

def canonical(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')

def date_value(v):
    try:
        d=date.fromisoformat(v)
        if d.isoformat()!=v:raise ValueError()
        return d
    except (TypeError,ValueError):fail('Dates financières invalides.')

def source_context(records,selections,currency,company_id):
    """Use stored rows only. Include complete selected row sets and metadata in digest.
    Sort by ID for reproducible hashing; record order is otherwise not significant.
    """
    def ref(rid,code):
        pair=records.get(rid) if isinstance(rid,str) else None
        if not pair or pair[0]!=code or pair[1].get('deleted') or (code!='core.company' and pair[1].get('company')!=company_id):fail('Version, exercice ou période absent du dossier.')
        return pair[1]
    company=ref(company_id,'core.company')
    from .statement_builder import require_current_sources
    require_current_sources(records,[x.snapshot_id for x in selections])
    selected=[]; years=set(); source_count=0; rowsets={x.snapshot_id:[] for x in selections}
    if len(rowsets)!=len(selections):fail('Versions dupliquées.')
    for code,r in records.values():
        sid=r['values'].get('snapshot_id')
        if code=='accounting.statement_line' and isinstance(sid,str) and sid in rowsets and not r.get('deleted') and r.get('company')==company_id:
            rowsets[sid].append(r);source_count+=1
            if source_count>MAX_LINES:fail('Plus de 2 000 rubriques sélectionnées.',413)
    for choice in selections:
        s=ref(choice.snapshot_id,'accounting.statement_snapshot');y=ref(s.get('year'),'core.fiscal_year');p=ref(s['values'].get('period_id'),'core.period')
        if y['id'] in years or p.get('year')!=y['id'] or p['values'].get('fiscal_year_id')!=y['id']:fail('Une version par exercice ; vérifier la période.')
        years.add(y['id'])
        period=p['values'];start,end=date_value(period.get('start_date')),date_value(period.get('end_date'));ys,ye=date_value(y['values'].get('start_date')),date_value(y['values'].get('end_date'))
        if not ys<=start<=end<=ye:fail('Période hors de son exercice.')
        lines=sorted(rowsets[s['id']],key=lambda r:r['id'])
        if any(r.get('year')!=y['id'] for r in lines):fail('Rubriques hors de leur exercice.')
        if any(len(k)>40 or len(v)>128 for k,v in choice.mapping.items()):fail('Association trop longue.')
        selected.append(dict(s=s,y=y,p=p,period=period,currency=currency,mapping=choice.mapping,all=lines,full=start==ys and end==ye))
    selected.sort(key=lambda x:x['period']['start_date'])
    if any(a['period']['end_date']>=b['period']['start_date'] for a,b in zip(selected,selected[1:])):fail('Périodes financières qui se chevauchent.')
    digest=hashlib.sha256(canonical(dict(company=company,selected=selected))).hexdigest()
    all_approved=all(x['s']['status']=='approved' and bool(x['all']) and all(r['status']=='approved' for r in x['all']) for x in selected)
    return company,selected,digest,all_approved

def run_calculation(records,company_id,body):
    cfg=config(body.config)
    if not body.title.strip():fail('Titre obligatoire.')
    company,selected,digest,approved=source_context(records,body.selections,body.currency,company_id)
    data=canonical(dict(company=company,selected=selected,config=cfg,title=body.title.strip(),notes=body.notes))
    if len(data)>MAX_INPUT:fail('Sources trop volumineuses pour le moteur pilote.',413)
    node=shutil.which('node')
    if not node:fail('Node.js est requis sur le serveur pour le calcul financier RC3.',503)
    if not CAPACITY.acquire(timeout=0.1):fail('Moteur financier occupé. Réessayer.',503)
    try:
        env={k:v for k,v in os.environ.items() if k not in ('NODE_OPTIONS','NODE_PATH')}
        p=subprocess.run([node,'--max-old-space-size=128',str(ROOT/'backend'/'financial_runner.cjs')],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=8,check=False,env=env,cwd=ROOT)
        if len(p.stdout)>MAX_OUTPUT:fail('Résultat trop volumineux.',413)
        try:result=json.loads(p.stdout)
        except (ValueError,UnicodeDecodeError):fail('Moteur de calcul indisponible.',503)
        if p.returncode!=0:fail('Calcul refusé : '+str(result.get('error','entrée invalide'))[:300])
    except (OSError,subprocess.TimeoutExpired):fail('Moteur de calcul indisponible ou délai dépassé.',503)
    finally:CAPACITY.release()
    checks=[dict(snapshot_id=x['snapshot_id'],**q) for x in result['diagnostics'] for q in x['checks'] if q['key'].startswith('CHK_') and q['state']=='alerte']
    unavailable=[dict(snapshot_id=x['snapshot_id'],key=q['key'],label=q['label']) for x in result['diagnostics'] for q in x['checks'] if q['key'].startswith('CHK_') and q['state']=='indisponible']
    missing=[dict(snapshot_id=f['snapshot_id'],key=f['key'],state=f['state']) for f in result['payload']['facts'] if f['state']!='ok']
    fingerprint=hashlib.sha256(b'\0'.join((ROOT/f).read_bytes() for f in ('backend/financial_runner.cjs','frontend/financial_engine.js','frontend/reporting_engine.js','frontend/formula_engine.js'))).hexdigest()
    result['proof']=dict(schema=PROOF,source_digest=digest,source_revision=body.revision,source_approved=approved,blocking_checks=checks,unavailable_checks=unavailable,missing_metrics=missing,computed_metrics=len(result['payload']['facts'])-len(missing),engine_sha256=fingerprint)
    return result

def marker(row):
    p=obj(row.get('values',{}).get('frozen_payload'))
    return p.get('server_calculation') if isinstance(p,dict) else None

def payload_digest(row):
    raw=row['values'].get('frozen_payload')
    if not isinstance(raw,str):return None
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()

def receipt(conn,wid,row):
    # A calculation uses revision n and creates the report at n+1.
    # Later reviews have their own authors and cannot authenticate the receipt.
    created = c.versions.c
    origin = select(created.revision).where(
        created.workspace_id == proofs.c.workspace_id,
        created.revision == proofs.c.source_revision + 1,
        created.actor_id == proofs.c.actor_id,
    ).exists()
    r=conn.execute(select(proofs).where(proofs.c.workspace_id==wid,
                   proofs.c.report_id==row['id'],origin)).mappings().first()
    m=marker(row)
    return bool(r and isinstance(m,dict) and m.get('schema')==PROOF and r['payload_sha256']==payload_digest(row) and r['source_digest']==m.get('source_digest') and r['source_revision']==m.get('source_revision'))

def report_dependency(records,row,verified):
    """Check saved source set; unrelated rows do not invalidate a report."""
    p=obj(row['values'].get('frozen_payload'));proof=marker(row)
    if not verified or not isinstance(proof,dict) or proof.get('schema')!=PROOF:return dict(state='legacy',message='Capture historique calculée côté client : non vérifiée par le serveur.')
    try:
        selections=[Selection(snapshot_id=g['snapshot_id'],mapping=g['mapping']) for g in p['manifest']['sources']]
        _,_,digest,approved=source_context(records,selections,p['periods'][0]['currency'],row['company'])
    except (HTTPException,ValueError,TypeError,KeyError,IndexError):return dict(state='stale',message='Version ou rubrique source indisponible ou modifiée.')
    fresh=digest==proof.get('source_digest')
    return dict(state='current' if fresh else 'stale',message='Sources identiques à la capture.' if fresh else 'Sources modifiées depuis la capture : créer une nouvelle révision.',source_approved=approved,blocking_checks=proof.get('blocking_checks',[]),source_revision=proof.get('source_revision'),source_digest=proof.get('source_digest'),unavailable_checks=proof.get('unavailable_checks',[]),missing_metrics=proof.get('missing_metrics',[]),computed_metrics=proof.get('computed_metrics',0))

def validate_server_reports(conn,wid,previous,records,server_report_id=None):
    for rid,(code,row) in records.items():
        if code!=REPORT:continue
        oldpair=previous.get(rid);old=oldpair[1] if oldpair else None
        if old==row:continue
        proof=marker(row);prior=marker(old) if old else None
        # Marker is created only by the authenticated server route. Frozen content
        # is independently guarded by reporting_controls, including legacy rows.
        if not old and capture(row) and rid!=server_report_id:fail('Nouveau rapport financier : utiliser le moteur serveur RC3.')
        if proof is not None and prior is None and (old is not None or rid!=server_report_id):fail('La preuve de calcul ne peut être créée que par le moteur serveur.')
        if old and capture(row) and row['status']=='approved' and old['status']!='approved' and not receipt(conn,wid,row):fail('Rapport historique sans reçu serveur : créer une nouvelle capture pour approbation.')
        if prior is not None and proof!=prior:fail('Preuve de calcul immuable.')
        if proof is not None and old and row['status']!=old['status'] and row['status'] in ('submitted','reviewed','approved'):
            status=report_dependency(records,row,receipt(conn,wid,row))
            if status['state']!='current':fail('Rapport obsolète : créer une nouvelle capture depuis les sources enregistrées.',409)
            if row['status']=='approved':
                if not status['source_approved'] or status['blocking_checks'] or not status['computed_metrics']:fail('Approbation impossible : sources approuvées, au moins un KPI calculable et aucun écart de cohérence détecté requis.')
                if (status['missing_metrics'] or status['unavailable_checks']) and not obj(row['values']['frozen_payload']).get('notes','').strip():fail('Rapport partiel : créer une capture avec réserves explicites avant approbation.')

@c.router.post('/workspaces/{wid}/financial-calculation',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Calculation,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user)
        if space['revision']!=body.revision:fail('Dossier modifié : recharger avant le calcul.',409)
        return run_calculation(c.record_map(json.loads(space['state'])),space['company_id'],body)

@c.router.post('/workspaces/{wid}/financial-reports',dependencies=[Depends(c.write_guard)])
def create_report(wid:str,body:Calculation,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.lock_workspace(conn,wid,user)
        if role not in ('editor','reviewer'):fail('Lecture seule.',403)
        if space['revision']!=body.revision:fail('Dossier modifié : recharger avant la capture.',409)
        state=json.loads(space['state']);records=c.record_map(state)
        calculation=run_calculation(records,space['company_id'],body);p=calculation['payload']
        anchor=next((x for x in p['periods'] if x['year_id']==body.anchor_year),None)
        if not anchor:fail('Choisir une version de l’exercice d’ancrage.')
        rid=str(uuid4());p['capture_id']=rid;p['server_calculation']=calculation['proof']
        for f in p['facts']:f['id']=rid+'::'+f['id']
        for l in p['lineage']:l['fact_id']=rid+'::'+l['fact_id']
        existing=state['rows'].setdefault(REPORT,[])
        rev=max([int(str(r['values']['revision'])) for r in existing if r['values'].get('period_id')==anchor['period_id'] and r['values'].get('report_code')=='DF_REPORT' and re.fullmatch(r'[1-9][0-9]{0,8}',str(r['values'].get('revision')))] or [0])+1
        stamp=datetime.now(timezone.utc).isoformat();row=dict(id=rid,company=space['company_id'],year=anchor['year_id'],status='draft',version=1,created=stamp,updated=stamp,values=dict(period_id=anchor['period_id'],report_code='DF_REPORT',revision=rev,label=p['title'],source_type='calculated',input_manifest=c.dumps(p['manifest']),frozen_payload=c.dumps(p)))
        existing.append(row)
        state['audit'].insert(0,dict(time=stamp,action='calcul financier serveur',target=REPORT,id=rid,detail='Capture calculée depuis la révision '+str(body.revision),company=space['company_id'],year=anchor['year_id']))
        res=c.commit_workspace(conn,space,role,user,state,server_report_id=rid)
        conn.execute(insert(proofs).values(workspace_id=wid,report_id=rid,actor_id=user['id'],source_revision=body.revision,source_digest=calculation['proof']['source_digest'],payload_sha256=payload_digest(row),created=stamp))
        return dict(report_id=rid,**res)

@c.router.get('/workspaces/{wid}/financial-reports/{rid}/dependency')
def dependency(wid:str,rid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user);records=c.record_map(json.loads(space['state']));pair=records.get(rid)
        if not pair or pair[0]!=REPORT or pair[1].get('deleted'):fail('Rapport introuvable.',404)
        return dict(revision=space['revision'],**report_dependency(records,pair[1],receipt(conn,wid,pair[1])))

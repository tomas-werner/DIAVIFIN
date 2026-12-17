"""RC28.3 / RC31.5: neutral reference events and atomic batch reception. No native connector.
Receipts are immutable; review only attests an exact comparison of selected fields.
Never writes a business row or journal, and never makes a network request.
"""
from typing import Literal
from decimal import Decimal, InvalidOperation
import json, re
from fastapi import APIRouter, Depends, HTTPException, Request as HttpRequest
from pydantic import Field, StrictBool, StrictInt, StrictStr
from . import collaboration as c, accounting_ledger as l, sage_exchange as sx
from .sage_intake import new_row
from .write_access import enforce_special, get_policy, catalog

router=APIRouter(prefix='/api/collab',tags=['external-adapter'])
SCHEMA='diavifin.neutral-reference-event.v1'; EVENT='integration.external_event.rc283'; DECISION='integration.external_review.rc283'; BATCH='imports.batch'
FIELDS={
 'accounting.account':('code','name'), 'accounting.journal':('code','name'),
 'operations.party':('code','legal_name','ice'),
 'operations.invoice':('invoice_number','invoice_date','direction','invoice_kind','currency_code'),
 'treasury.payment':('payment_reference','payment_date','currency_code','amount','direction','method'),
 'operations.fixed_asset':('asset_code','name','acquisition_cost'),
 'sector.property_unit':('unit_code','land_title'),
}
NUMERIC={'amount','acquisition_cost'}
MAX_EVENTS=1000
MAX_BATCH=50
IDENT=sx.ID
class Envelope(l.StrictModel):
    system:Literal['sage','avialux']
    dossier:StrictStr=Field(pattern=IDENT)
    event_id:StrictStr=Field(pattern=IDENT)
    entity:Literal['accounting.account','accounting.journal','operations.party','operations.invoice','treasury.payment','operations.fixed_asset','sector.property_unit']
    external_id:StrictStr=Field(pattern=IDENT)
    external_version:StrictInt=Field(ge=1,le=2147483646)
    local_id:StrictStr=Field(min_length=1,max_length=128)
    fields:dict[str,StrictStr|None]=Field(min_length=1,max_length=6)
    evidence:StrictStr=Field(min_length=1,max_length=500)
class Intake(l.StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646)
    year_id:StrictStr=Field(min_length=1,max_length=128)
    event:Envelope
class BatchPreview(l.StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646)
    year_id:StrictStr=Field(min_length=1,max_length=128)
    events:list[Envelope]=Field(min_length=1,max_length=MAX_BATCH)
class BatchCommit(BatchPreview):
    preview_sha256:StrictStr=Field(pattern=r'^[0-9a-f]{64}$')
    confirm_receipts:StrictBool
class Review(l.StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646)
    event_id:StrictStr=Field(min_length=1,max_length=128)
    event_sha256:StrictStr=Field(pattern=r'^[0-9a-f]{64}$')
    decision:Literal['attest_match','reject']
    evidence:StrictStr=Field(min_length=1,max_length=500)
    confirm_independent:bool=False

def fail(msg,status=422):l.fail(msg,status)
def normalized(k,v):
    if v is None or v=='':return None
    if k in NUMERIC:
        if isinstance(v,bool) or not re.fullmatch(r'\d{1,12}(?:\.\d{1,4})?',str(v)):fail('Montant neutre invalide : '+k)
        try:return format(Decimal(str(v)).normalize(),'f')
        except InvalidOperation:fail('Montant invalide.')
    if not isinstance(v,str) or not l.text(v,500):fail('Valeur textuelle invalide : '+k)
    return v

def clean(event):
    e=event.model_dump()
    if set(e['fields'])!=set(FIELDS[e['entity']]) or not l.text(e['evidence'],500):fail('Champs exacts du contrat et justificatif obligatoires.')
    e['fields']={k:normalized(k,v) for k,v in sorted(e['fields'].items())}
    if e['fields'][FIELDS[e['entity']][0]] is None:fail('Reference principale obligatoire.')
    return e

def key(e):return (e['system'],e['dossier'],e['entity'],e['external_id'])
def event_key(e):return (e['system'],e['dossier'],e['event_id'])
def snapshot(rec,cid,e):
    r=l.row(e['entity'],rec,e['local_id'],cid)
    data={k:normalized(k,r['values'].get(k)) for k in FIELDS[e['entity']]}
    return {'fields':data,'record_sha256':sx.digest(r),'year_id':r.get('year') or ''}

def compare(local,e):return [k for k in FIELDS[e['entity']] if local['fields'][k]!=e['fields'][k]]
def marker(r):
    if l.val(r,'target_code') in (EVENT,DECISION):return True
    try:
        m=l.val(r,'mapping');m=json.loads(m) if isinstance(m,str) else m
        return isinstance(m,dict) and m.get('schema')==SCHEMA
    except (ValueError,TypeError):return False

def receipts(rec):
    events={};decisions={};seen=set();versions=set();bindings={};reverse={};dossiers={};batches={}
    try:
        for rid,(code,r) in rec.items():
            if code!=BATCH or not marker(r):continue
            m=sx.receipt(r);kind=l.val(r,'target_code');cid=r['company'];yr=r['year']
            if kind not in (EVENT,DECISION) or m['kind']!=kind or m['schema']!=SCHEMA or m['sha256']!=sx.digest({k:v for k,v in m.items() if k!='sha256'}) or m['company_id']!=cid or m['year_id']!=yr or not l.active(r) or r['status']!='draft' or not l.text(m['actor_id'],128) or type(m['source_revision']) is not int or m['source_revision']<0:raise ValueError('Recu externe invalide.')
            if kind==EVENT:
                e=clean(Envelope.model_validate(m['event']));ek=(cid,*event_key(e));vk=(cid,*key(e),e['external_version']);dk=(cid,e['system'])
                if e!=m['event'] or ek in seen or vk in versions or dossiers.setdefault(dk,e['dossier'])!=e['dossier']:raise ValueError('Identite externe dupliquee ou dossier incoherent.')
                if set(m['local']['fields'])!=set(FIELDS[e['entity']]) or m['differences']!=compare(m['local'],e) or not re.fullmatch(r'[0-9a-f]{64}',m['local']['record_sha256']):raise ValueError('Comparaison externe incoherente.')
                if 'batch' in m:
                    b=m['batch']
                    if not isinstance(b,dict) or set(b)!={'sha256','position','new_count'} or not re.fullmatch(r'[0-9a-f]{64}',b['sha256']) or type(b['position']) is not int or type(b['new_count']) is not int or not 1<=b['position']<=b['new_count']<=MAX_BATCH:raise ValueError('Metadonnees de lot invalides.')
                    bk=(cid,b['sha256']);group=batches.setdefault(bk,{'context':(yr,m['source_revision'],m['actor_id'],e['system'],e['dossier'],b['new_count']),'positions':set()})
                    if group['context']!=(yr,m['source_revision'],m['actor_id'],e['system'],e['dossier'],b['new_count']) or b['position'] in group['positions']:raise ValueError('Lot externe incoherent.')
                    group['positions'].add(b['position'])
                seen.add(ek);versions.add(vk);events[rid]=m
            else:
                if m['event_receipt_id'] in decisions:raise ValueError('Double decision.')
                decisions[m['event_receipt_id']]=m
        if any(len(g['positions'])!=g['context'][-1] for g in batches.values()):raise ValueError('Lot externe incomplet.')
        for rid,m in decisions.items():
            e=events[rid];ev=e['event'];cid=e['company_id'];k=(cid,*key(ev));rev=(cid,ev['system'],ev['dossier'],ev['entity'],ev['local_id'])
            if m['company_id']!=cid or m['year_id']!=e['year_id'] or m['actor_id']==e['actor_id'] or m['event_sha256']!=e['sha256'] or m['source_revision']<=e['source_revision'] or m['decision'] not in ('attest_match','reject') or not l.text(m['evidence'],500):raise ValueError('Decision externe incoherente.')
            if m['decision']=='attest_match':
                if e['differences'] or m['reviewed_record_sha256']!=e['local']['record_sha256'] or bindings.setdefault(k,ev['local_id'])!=ev['local_id'] or reverse.setdefault(rev,ev['external_id'])!=ev['external_id']:raise ValueError('Attestation ou mapping ambigu.')
        histories={}
        for rid,m in sorted(events.items(),key=lambda x:x[1]['source_revision']):
            e=m['event'];k=(m['company_id'],*key(e));prior=histories.get(k)
            if prior:
                pid,pm=prior
                if pm['event']['external_version']>=e['external_version'] or pid not in decisions or decisions[pid]['source_revision']>=m['source_revision']:raise ValueError('Historique des versions incoherent.')
            histories[k]=(rid,m)
        if any(system=='sage' for _,system in dossiers):
            _,_,_,targets,_=sx.verify_receipts(rec)
            if any(system=='sage' and targets.get(cid,dest)!=dest for (cid,system),dest in dossiers.items()):raise ValueError('Dossier Sage incompatible avec RC28.1.')
        return events,decisions,bindings,reverse,dossiers
    except (KeyError,TypeError,ValueError) as exc:fail('Integrite du registre externe : '+str(exc),409)

def validate_receipts(previous,records,allowed=None):
    # Only the internal batch service supplies a frozen set; public state saves
    # have no capability to mint receipts. Require exact membership.
    permitted=allowed if isinstance(allowed,frozenset) else frozenset([allowed]) if allowed is not None else frozenset()
    added=set()
    for rid,(code,r) in previous.items():
        if code==BATCH and marker(r) and records.get(rid)!=(code,r):fail('Recu externe fige : modification interdite.')
    for rid,(code,r) in records.items():
        if code==BATCH and marker(r) and not (rid in previous and previous[rid][0]==BATCH and marker(previous[rid][1])):
            if rid not in permitted:fail('Recu reserve au service adaptateur.',403)
            added.add(rid)
    if added!=permitted:fail('Lot de recus incomplet ou inattendu.',409)
    receipts(records)

def permission(conn,wid,user,role,review=False):
    if role not in ('editor','reviewer') or review and role!='reviewer':fail('Action reservee aux utilisateurs habilites.',403)
    enforce_special(conn,wid,user,'imports')

def persist(conn,sp,role,user,state,m):
    m=sx.seal(m);r=new_row(m['company_id'],m['year_id'],{'format':'other','target_code':m['kind'],'mapping':c.dumps(m),'row_count':1,'error_count':0,'state':'completed','source_type':'manual'})
    state['rows'].setdefault(BATCH,[]).append(r)
    result=c.commit_workspace(conn,sp,role,user,state,server_external_batch_id=r['id'])
    return {'id':r['id'],'revision':result['revision'],'sha256':m['sha256'],'business_write':False,'native_transfer':False}

def metadata(sp,p,user,kind,yr):return {'schema':SCHEMA,'kind':kind,'company_id':sp['company_id'],'year_id':yr,'source_revision':p.revision,'actor_id':user['id']}

@router.get('/workspaces/{wid}/external-adapter')
def listing(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);permission(conn,wid,user,role);cid=sp['company_id'];rec=c.record_map(json.loads(sp['state']));ev,dec,_,_,_=receipts(rec)
        rows=[]
        for rid,m in ev.items():
            if m['company_id']!=cid:continue
            e=m['event'];d=dec.get(rid);r=rec.get(e['local_id']);fresh=bool(r and l.active(r[1]) and sx.digest(r[1])==m['local']['record_sha256'])
            rows.append({'id':rid,'sha256':m['sha256'],'actor_id':m['actor_id'],'event':e,'differences':m['differences'],'local':m['local']['fields'],'fresh':fresh,'state':d['decision'] if d else 'conflict' if m['differences'] else 'pending_review','decision_evidence':d['evidence'] if d else None,'batch':m.get('batch')})
        rows.sort(key=lambda x:(x['event']['system'],x['event']['dossier'],x['event']['entity'],x['event']['external_id'],x['event']['external_version']))
        years=[{'id':r['id'],'label':l.val(r,'label')} for code,r in rec.values() if code==l.FY and r['company']==cid and l.active(r)]
        candidates={code:[] for code in FIELDS}
        for code,r in rec.values():
            if code in FIELDS and r.get('company')==cid and l.active(r) and len(candidates[code])<1000:
                candidates[code].append({'id':r['id'],'year_id':r.get('year') or '', 'reference':l.val(r,FIELDS[code][0])})
        return {'revision':sp['revision'],'actor_id':user['id'],'role':role,'years':years,'fields':FIELDS,'candidates':candidates,'events':rows,'native_transfer':False,'business_write':False}

def plan_event(rec,cid,year_id,e,registry):
    ev,dec,bnd,rev,ds=registry
    for rid,m in ev.items():
        if m['company_id']==cid and event_key(m['event'])==event_key(e):
            if m['event']!=e or m['year_id']!=year_id:fail('Identifiant evenement reutilise avec un contenu different.',409)
            return {'replay_id':rid,'receipt_sha256':m['sha256'],'local':m['local'],'differences':m['differences'],'review_state':dec[rid]['decision'] if rid in dec else 'pending_review'}
    if len(ev)>=MAX_EVENTS:fail('Limite de recette atteinte : migration requise.',413)
    if ds.get((cid,e['system']),e['dossier'])!=e['dossier']:fail('Dossier externe different : migration a documenter.',409)
    if e['system']=='sage':
        _,_,_,targets,_=sx.verify_receipts(rec)
        if targets.get(cid,e['dossier'])!=e['dossier']:fail('Dossier Sage incompatible avec RC28.1.',409)
    past=[(rid,m) for rid,m in ev.items() if m['company_id']==cid and key(m['event'])==key(e)]
    if past:
        rid,last=max(past,key=lambda x:x[1]['event']['external_version'])
        if e['external_version']<=last['event']['external_version'] or rid not in dec:fail('Version obsolete ou evenement precedent non traite.',409)
    if bnd.get((cid,*key(e)),e['local_id'])!=e['local_id'] or rev.get((cid,e['system'],e['dossier'],e['entity'],e['local_id']),e['external_id'])!=e['external_id']:fail('Correspondance historique ambigue.',409)
    # Reserve identity across both single and batch reception, including pending
    # events. A rejected event does not reserve a new identity.
    for rid,m in ev.items():
        old=m['event'];d=dec.get(rid)
        if m['company_id']!=cid or (old['system'],old['dossier'],old['entity'])!=(e['system'],e['dossier'],e['entity']) or (d and d['decision']=='reject'):continue
        if (old['local_id']==e['local_id'])!=(old['external_id']==e['external_id']):fail('Correspondance externe historique ambigue.',409)
    local=snapshot(rec,cid,e)
    if local['year_id'] and local['year_id']!=year_id:fail('Piece hors exercice.')
    return {'replay_id':None,'local':local,'differences':compare(local,e)}

@router.post('/workspaces/{wid}/external-adapter/events',dependencies=[Depends(c.write_guard)])
def receive(wid:str,p:Intake,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,p.revision,request=request);permission(conn,wid,user,role);cid=sp['company_id'];e=clean(p.event);l.row(l.FY,rec,p.year_id,cid)
        plan=plan_event(rec,cid,p.year_id,e,receipts(rec))
        if plan['replay_id']:
            return {'id':plan['replay_id'],'revision':sp['revision'],'sha256':plan['receipt_sha256'],'replayed':True,'business_write':False,'native_transfer':False}
        return persist(conn,sp,role,user,state,{**metadata(sp,p,user,EVENT,p.year_id),'event':e,'local':plan['local'],'differences':plan['differences']})

def batch_plan(sp,p,user,rec):
    cid=sp['company_id'];l.row(l.FY,rec,p.year_id,cid);registry=receipts(rec)
    # One stream per lot. Reject duplicates even when payloads are identical.
    stream=(p.events[0].system,p.events[0].dossier);events=[];results=[];keys=set();event_ids=set();local_ids=set();new_count=0
    for i,raw in enumerate(p.events,1):
        r={'row':i,'event_id':raw.event_id,'external_id':raw.external_id,'entity':raw.entity,'local_id':raw.local_id}
        try:
            e=clean(raw);ek=event_key(e);k=key(e);lk=(e['entity'],e['local_id'])
            if (e['system'],e['dossier'])!=stream:fail('Un seul systeme et dossier par lot.')
            if ek in event_ids or k in keys or lk in local_ids:fail('Identite externe ou objet local repete dans le lot.',409)
            event_ids.add(ek);keys.add(k);local_ids.add(lk)
            q=plan_event(rec,cid,p.year_id,e,registry)
            if not q['replay_id']:
                new_count+=1
                if len(registry[0])+new_count>MAX_EVENTS:fail('Limite de recette du registre atteinte.',413)
            events.append({'row':i,'event':e,'plan':q})
            current=rec.get(e['local_id']);fresh=bool(current and l.active(current[1]) and sx.digest(current[1])==q['local']['record_sha256'])
            results.append({**r,'state':'replay' if q['replay_id'] else 'conflict' if q['differences'] else 'pending_review','differences':q['differences'],'local':q['local']['fields'],'external':e['fields'],'fresh':fresh,'receipt_id':q['replay_id'],'review_state':q.get('review_state')})
        except HTTPException as exc:
            results.append({**r,'state':'blocked','error':str(exc.detail)})
    ready=all(r['state']!='blocked' for r in results)
    report={'schema':'diavifin.neutral-batch-preview.v1','workspace_id':sp['id'],'company_id':cid,'year_id':p.year_id,'revision':sp['revision'],'actor_id':user['id'],'system':stream[0],'dossier':stream[1],'ready':ready,'rows':results,'counts':{k:sum(r['state']==k for r in results) for k in ('blocked','replay','conflict','pending_review')},'business_write':False,'native_transfer':False}
    report['preview_sha256']=sx.digest({'report':report,'events':events}) if ready else None
    return report,events

@router.post('/workspaces/{wid}/external-adapter/batches/preview',dependencies=[Depends(c.write_guard)])
def preview_batch(wid:str,p:BatchPreview,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,p.revision,request=request);permission(conn,wid,user,role)
        report,_=batch_plan(sp,p,user,rec)
        if report['counts']['conflict'] or report['counts']['pending_review']:
            policy=get_policy(conn,wid,user['id'])
            if policy is not None and 'create' not in policy['families'].get(catalog()[0][BATCH],[]):fail('Creation de recus non autorisee.',403)
        return report

@router.post('/workspaces/{wid}/external-adapter/batches',dependencies=[Depends(c.write_guard)])
def commit_batch(wid:str,p:BatchCommit,request: HttpRequest, user=Depends(c.require_user)):
    if not p.confirm_receipts:fail('Confirmation explicite obligatoire.')
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,p.revision,request=request);permission(conn,wid,user,role)
        report,events=batch_plan(sp,p,user,rec)
        if not report['ready'] or report['preview_sha256']!=p.preview_sha256:fail('Lot bloque ou apercu obsolete : refaire le controle.',409)
        new=[x for x in events if not x['plan']['replay_id']];ids=[];out=[];position=0
        for x in events:
            q=x['plan']
            if q['replay_id']:
                out.append({'row':x['row'],'id':q['replay_id'],'sha256':q['receipt_sha256'],'replayed':True});continue
            position+=1
            m=sx.seal({**metadata(sp,p,user,EVENT,p.year_id),'event':x['event'],'local':q['local'],'differences':q['differences'],'batch':{'sha256':p.preview_sha256,'position':position,'new_count':len(new)}})
            r=new_row(m['company_id'],m['year_id'],{'format':'other','target_code':EVENT,'mapping':c.dumps(m),'row_count':1,'error_count':0,'state':'completed','source_type':'manual'})
            state['rows'].setdefault(BATCH,[]).append(r);ids.append(r['id']);out.append({'row':x['row'],'id':r['id'],'sha256':m['sha256'],'replayed':False})
        revision=sp['revision']
        if ids:
            revision=c.commit_workspace(conn,sp,role,user,state,server_external_batch_id=frozenset(ids))['revision']
        return {'revision':revision,'preview_sha256':p.preview_sha256,'receipts':out,'created':len(ids),'replayed':len(out)-len(ids),'business_write':False,'native_transfer':False}

@router.post('/workspaces/{wid}/external-adapter/reviews',dependencies=[Depends(c.write_guard)])
def review(wid:str,p:Review,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,p.revision,request=request);permission(conn,wid,user,role,True);cid=sp['company_id'];ev,dec,bnd,rev,_=receipts(rec);m=ev.get(p.event_id)
        if not m or m['company_id']!=cid:fail('Evenement introuvable.',404)
        if p.event_id in dec or m['sha256']!=p.event_sha256:fail('Evenement deja traite ou empreinte differente.',409)
        if user['id']==m['actor_id'] or not p.confirm_independent or not l.text(p.evidence,500):fail('Controleur distinct et preuve independante requis.',403)
        e=m['event'];current=rec.get(e['local_id']);current_hash=sx.digest(current[1]) if current and l.active(current[1]) else None
        if p.decision=='attest_match':
            if m['differences'] or current_hash!=m['local']['record_sha256']:fail('Conflit ou source locale modifiee : rejeter et reprendre.',409)
            if bnd.get((cid,*key(e)),e['local_id'])!=e['local_id'] or rev.get((cid,e['system'],e['dossier'],e['entity'],e['local_id']),e['external_id'])!=e['external_id']:fail('Correspondance historique ambigue.',409)
        return persist(conn,sp,role,user,state,{**metadata(sp,p,user,DECISION,m['year_id']),'event_receipt_id':p.event_id,'event_sha256':m['sha256'],'decision':p.decision,'evidence':p.evidence,'reviewed_record_sha256':current_hash})

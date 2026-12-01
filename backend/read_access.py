"""RC7 filtered consultation and targeted amount editing. Explicit scalar whitelist.
The legacy full workspace API remains available only to full-read memberships.
Filtered members cannot run reports, read the vault or raw histories.
"""
import json, hashlib, math
from datetime import datetime, timezone
from cryptography.fernet import Fernet, InvalidToken
from functools import lru_cache
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool, StrictStr, ConfigDict
from typing import Literal
from sqlalchemy import select, update, delete, insert, func
from . import collaboration as c
from .deployment import settings

router=APIRouter(prefix='/api/collab')
ALLOWED_TYPES={'text','amount','decimal','number','date','select','checkbox'}
BLOCKED_PREFIXES=('reporting.','documents.')
EDIT_FORM='accounting.statement_line'
EDIT_FIELDS={'statement_type','line_code','line_label','side','unit','amount'}
# Random process key: capabilities are confidential, authenticated, short-lived.
# Restart or another process invalidates them; refresh the register.
_CAPABILITIES=Fernet(Fernet.generate_key())

@lru_cache(maxsize=1)
def catalog():
    raw=json.loads((c.ROOT/'frontend'/'catalog.json').read_text(encoding='utf-8'))
    result={}
    for f in raw['forms']:
        if f['code'].startswith(BLOCKED_PREFIXES):continue
        fields=[{'key':x['key'],'label':x['label'],'type':x['type']} for x in f['fields'] if x['type'] in ALLOWED_TYPES and not x.get('readonly')]
        if fields:result[f['code']]={'code':f['code'],'family':f['family'],'label':f['label'],'fields':fields}
    return result,raw['families']

class Policy(BaseModel):
    mode:Literal['full','filtered']='filtered'
    forms:dict[str,list[str]]=Field(default_factory=dict,max_length=115)
    approved_only:StrictBool=True
    edit_snapshot:str|None=Field(default=None,min_length=1,max_length=128)
    years:list[StrictStr]|None=Field(default=None,min_length=1,max_length=100)


def canonical(mode,forms,approved_only,edit_snapshot=None,years=None):
    if mode not in ('full','filtered') or not isinstance(forms,dict) or not isinstance(approved_only,bool):raise ValueError('Politique de lecture invalide.')
    if mode=='full' and forms:raise ValueError('Le mode complet ne contient pas de liste de champs.')
    out={};cat=catalog()[0]
    for code,fields in forms.items():
        if code not in cat or not isinstance(fields,list) or not fields or any(not isinstance(x,str) for x in fields):raise ValueError('Formulaire ou champs non autorisés.')
        known={x['key'] for x in cat[code]['fields']}
        if not set(fields)<=known:raise ValueError('Champ non éligible à la consultation filtrée.')
        out[code]=sorted(set(fields))
    if edit_snapshot is not None:
        if not isinstance(edit_snapshot,str) or not 1<=len(edit_snapshot)<=128 or mode!='filtered' or approved_only or not EDIT_FIELDS<=set(out.get(EDIT_FORM,[])):
            raise ValueError('Saisie partielle : version cible, brouillons visibles et six champs de rubrique obligatoires.')
    result={'mode':mode,'forms':dict(sorted(out.items())),'approved_only':approved_only,'edit_snapshot':edit_snapshot}
    if years is not None:
        if mode!='filtered' or not isinstance(years,list) or not 1<=len(years)<=100 or any(not isinstance(y,str) or not 1<=len(y)<=128 or not y.strip() for y in years) or len(set(years))!=len(years):raise ValueError('Exercices invalides ou incompatibles avec la lecture complete.')
        result['years']=sorted(years)
    return result


def get_policy(conn,wid,uid):
    raw=conn.execute(select(c.read_policies.c.policy).where(c.read_policies.c.workspace_id==wid,c.read_policies.c.user_id==uid)).scalar_one_or_none()
    if raw is None:return canonical('filtered' if settings.require_read_policy else 'full',{},True)
    try:
        p=json.loads(raw);return canonical(p['mode'],p['forms'],p['approved_only'],p.get('edit_snapshot'),p.get('years'))
    except (ValueError,TypeError,KeyError,AttributeError) as e:raise HTTPException(503,'Politique de lecture incohérente. Contrôle administrateur requis.') from e


@router.get('/admin/read-policies')
def list_admin(user=Depends(c.require_admin)):
    with c.engine().connect() as conn:
        rows=[dict(r) for r in conn.execute(select(c.members)).mappings()]
        for r in rows:
            r['policy']=get_policy(conn,r['workspace_id'],r['user_id'])
            r['explicit']=conn.execute(select(c.read_policies.c.user_id).where(c.read_policies.c.workspace_id==r['workspace_id'],c.read_policies.c.user_id==r['user_id'])).scalar_one_or_none() is not None
        forms,families=catalog()
        return {'memberships':rows,'forms':list(forms.values()),'families':families,'mandatory':settings.require_read_policy}

@router.put('/admin/workspaces/{wid}/members/{uid}/read-policy',dependencies=[Depends(c.write_guard)])
def set_policy(wid:str,uid:str,body:Policy,user=Depends(c.require_admin)):
    try:p=canonical(body.mode,body.forms,body.approved_only,body.edit_snapshot,body.years)
    except ValueError as e:raise HTTPException(422,str(e)) from e
    with c.engine().begin() as conn:
        if conn.execute(update(c.spaces).where(c.spaces.c.id==wid).values(revision=c.spaces.c.revision)).rowcount!=1:raise HTTPException(404,'Dossier inconnu.')
        role=conn.execute(select(c.members.c.role).where(c.members.c.workspace_id==wid,c.members.c.user_id==uid)).scalar_one_or_none()
        if not role:raise HTTPException(404,'Affectation inconnue.')
        # Legacy editor must not silently erase a restriction. Permit explicit
        # repair of a malformed policy through the existing admin API.
        raw_old=conn.execute(select(c.read_policies.c.policy).where(c.read_policies.c.workspace_id==wid,c.read_policies.c.user_id==uid)).scalar_one_or_none()
        try:old=json.loads(raw_old) if raw_old is not None else {}
        except (ValueError,TypeError):old=None
        if 'years' not in body.model_fields_set and (not isinstance(old,dict) or old.get('years') is not None):
            raise HTTPException(409,'Restriction par exercice existante ou politique invalide : fournir explicitement years dans la matrice.')
        space=conn.execute(select(c.spaces).where(c.spaces.c.id==wid)).mappings().one()
        validate_target(space,role,p)
        cond=(c.read_policies.c.workspace_id==wid,c.read_policies.c.user_id==uid)
        raw=c.dumps(p);conn.execute(delete(c.read_policies).where(*cond));conn.execute(insert(c.read_policies).values(workspace_id=wid,user_id=uid,policy=raw))
        c.admin_event(conn,user['id'],'read_policy_set',wid+':'+uid+':'+hashlib.sha256(raw.encode()).hexdigest())
    return {'ok':True,'mode':p['mode']}


def fiscal_years(space):
    state=json.loads(space['state'])
    return {r['id']:str(r['values'].get('label') or r['id']) for r in state['rows'].get('core.fiscal_year',[]) if not r.get('deleted') and r.get('company')==space['company_id']}


def validate_target(space,role,p,status=422):
    years=p.get('years')
    if years is not None and not set(years)<=set(fiscal_years(space)):
        raise HTTPException(status,'Exercice hors dossier ou indisponible.')
    if p.get('edit_snapshot'):
        snap=c.record_map(json.loads(space['state'])).get(p['edit_snapshot'])
        if (role not in ('editor','reviewer') or not snap or snap[0]!='accounting.statement_snapshot' or snap[1].get('deleted') or snap[1]['status']!='draft' or (years is not None and snap[1].get('year') not in years)):
            raise HTTPException(status,'Version cible de brouillon, exercice ou role incompatible.')


def filtered_context(conn,wid,user):
    # Same serialization boundary as workspace edits and ACL changes.
    c.membership(conn,wid,user)
    conn.execute(update(c.spaces).where(c.spaces.c.id==wid).values(revision=c.spaces.c.revision))
    space,_=c.membership(conn,wid,user);policy=get_policy(conn,wid,user['id'])
    if policy['mode']!='filtered':raise HTTPException(409,'Utiliser le dossier complet.')
    if policy.get('years') is not None and not set(policy['years'])<=set(fiscal_years(space)):
        raise HTTPException(503,'Restriction par exercice incoherente. Controle administrateur requis.')
    c.ensure_record_index(conn,space)
    return space,policy


def columns(code,policy):
    return [f for f in catalog()[0][code]['fields'] if f['key'] in policy['forms'][code]]


def scalar(v):
    # No nested objects, binary blobs, relations or raw payloads are exported.
    if v is None or isinstance(v,(bool,int)):return v
    if isinstance(v,float):return v if math.isfinite(v) else None
    if isinstance(v,str) and len(v)<=512:return v
    return None

@router.get('/workspaces/{wid}/filtered')
def filtered_forms(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,p=filtered_context(conn,wid,user)
        return {'label':space['label'],'approved_only':p['approved_only'],'edit_snapshot':p['edit_snapshot'] if can_edit(conn,wid,user,p) else None,'forms':[{'code':code,'label':catalog()[0][code]['label'],'family':catalog()[0][code]['family'],'columns':columns(code,p)} for code in p['forms']]}

@router.get('/workspaces/{wid}/filtered/records')
def filtered_rows(wid:str,form_code:str=Query(min_length=1,max_length=200),offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,p=filtered_context(conn,wid,user)
        if form_code not in p['forms']:raise HTTPException(404,'Formulaire non disponible.')
        cols=columns(form_code,p);t=c.record_index
        cond=[t.c.workspace_id==wid,t.c.form_code==form_code,t.c.deleted==False]
        if p['approved_only']:cond.append(t.c.status=='approved')
        # Unscoped rows are intentionally excluded: a year-specific grant never implies global access.
        if p.get('years') is not None:cond.append(t.c.fiscal_year_id.in_(p['years']))
        # When an edit target is specified, statement rows are narrowed to that
        # single snapshot, even if the user lacks write permission. Never expose
        # an internal row id or the full workspace revision.
        if form_code==EDIT_FORM and p['edit_snapshot']:
            data=list(conn.execute(select(t).where(*cond).order_by(t.c.record_id)).mappings())
            data=[r for r in data if json.loads(r['payload'])['values'].get('snapshot_id')==p['edit_snapshot']]
            allowed=can_edit(conn,wid,user,p);batch=data[offset:offset+limit]
            return {'columns':cols,'offset':offset,'limit':limit,'total':len(data),'rows':[{f['key']:scalar(json.loads(r['payload'])['values'].get(f['key'])) for f in cols} for r in batch],
                    'edit_tokens':[issue_token(space,wid,user,p,r) if allowed and r['status']=='draft' and all(isinstance(json.loads(r['payload'])['values'].get(k),str) and json.loads(r['payload'])['values'][k].strip() and len(json.loads(r['payload'])['values'][k])<=512 for k in EDIT_FIELDS-{'amount'}) else None for r in batch]}
        total=conn.execute(select(func.count()).select_from(t).where(*cond)).scalar_one()
        data=conn.execute(select(t.c.payload).where(*cond).order_by(t.c.record_id).offset(offset).limit(limit)).scalars()
        return {'columns':cols,'offset':offset,'limit':limit,'total':total,'rows':[{f['key']:scalar(json.loads(raw)['values'].get(f['key'])) for f in cols} for raw in data]}


# RC7: only an existing amount in one explicitly designated financial draft.
# No full payload, arbitrary columns, row creation, workflow, or hidden errors.
def can_edit(conn,wid,user,p):
    if not p.get('edit_snapshot'):return False
    _,role=c.membership(conn,wid,user)
    from .write_access import get_policy,catalog as write_catalog
    wp=get_policy(conn,wid,user['id'])
    if role not in ('editor','reviewer') or wp is None or 'edit' not in wp['families'].get(write_catalog()[0][EDIT_FORM],[]):return False
    state=json.loads(conn.execute(select(c.spaces.c.state).where(c.spaces.c.id==wid)).scalar_one())
    rows=c.record_map(state);snap=rows.get(p['edit_snapshot'])
    if not snap or snap[0]!='accounting.statement_snapshot' or snap[1].get('deleted') or snap[1]['status']!='draft':return False
    parent=snap[1]
    if p.get('years') is not None and parent.get('year') not in p['years']:return False
    period=rows.get(parent['values'].get('period_id')) if isinstance(parent['values'].get('period_id'),str) else None;year=rows.get(parent.get('year'))
    return bool(period and period[0]=='core.period' and not period[1].get('deleted') and period[1]['values'].get('closed') not in (True,'true','1') and year and year[0]=='core.fiscal_year' and not year[1].get('deleted') and year[1]['values'].get('closed') not in (True,'true','1'))


def issue_token(space,wid,user,p,row):
    return _CAPABILITIES.encrypt(c.dumps({'w':wid,'u':user['id'],'p':hashlib.sha256(c.dumps(p).encode()).hexdigest(),'r':row['record_id'],'v':row['revision'],'s':space['revision']}).encode()).decode()


class AmountEdit(BaseModel):
    model_config=ConfigDict(extra='forbid')
    token:str=Field(min_length=1,max_length=8192)
    amount:str=Field(min_length=1,max_length=32,pattern=r'^-?\d{1,12}(?:\.\d{1,4})?$')


@router.patch('/workspaces/{wid}/filtered/amount',dependencies=[Depends(c.write_guard)])
def edit_amount(wid:str,body:AmountEdit,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,p=filtered_context(conn,wid,user)
        if not can_edit(conn,wid,user,p):raise HTTPException(403,'Saisie partielle non autorisee.')
        try:
            token=json.loads(_CAPABILITIES.decrypt(body.token.encode(),ttl=900))
            if token['w']!=wid or token['u']!=user['id'] or token['p']!=hashlib.sha256(c.dumps(p).encode()).hexdigest() or token['s']!=space['revision']:raise ValueError()
        except (InvalidToken,ValueError,TypeError,KeyError):raise HTTPException(409,'Autorisation de saisie expiree ou contexte modifie. Actualiser.')
        state=json.loads(space['state']); records=c.record_map(state)
        pair=records.get(token['r']);snap=records.get(p['edit_snapshot'])
        if not pair or pair[0]!=EDIT_FORM or pair[1]['status']!='draft' or pair[1].get('deleted') or pair[1]['values'].get('snapshot_id')!=p['edit_snapshot'] or not snap or snap[0]!='accounting.statement_snapshot' or snap[1]['status']!='draft' or snap[1].get('deleted') or c.row_revisions(conn,wid).get(token['r'])!=token['v']:
            raise HTTPException(409,'Rubrique indisponible. Actualiser.')
        r=pair[1]
        if p.get('years') is not None and r.get('year') not in p['years']:raise HTTPException(409,'Rubrique hors exercice autorise.')
        # Only one scalar changes, under the existing write lock, with all
        # normal transaction guards. No raw exception details to filtered users.
        if r['values'].get('amount')==body.amount:return {'ok':True,'unchanged':True}
        r['values']['amount']=body.amount
        r['updated']=datetime.now(timezone.utc).isoformat()
        _,role=c.membership(conn,wid,user)
        try:c.commit_workspace(conn,space,role,user,state)
        except HTTPException as exc:
            raise HTTPException(409,'Montant non enregistre : contexte ou controle financier incompatible. Actualiser ou contacter le controleur.') from exc
        return {'ok':True}

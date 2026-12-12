"""RC5 write authorization by catalog family and action. Not read isolation.
Every workspace mutation goes through the same gate, including full snapshots,
record batches, generated reports and vault mutations. Existing role rules remain.
"""
import hashlib,json
from functools import lru_cache
from fastapi import APIRouter,Depends,HTTPException,Request
from pydantic import BaseModel,Field
from sqlalchemy import select,insert,delete
from . import collaboration as c
from .deployment import settings

ACTIONS=('create','edit','submit','review','approve','return','delete','restore')
SPECIAL=('imports','configuration','vault_deposit','vault_withdraw')
router=APIRouter(prefix='/api/collab')

@lru_cache(maxsize=1)
def catalog():
    cat=json.loads((c.ROOT/'frontend'/'catalog.json').read_text(encoding='utf-8'))
    return {f['code']:f['family'] for f in cat['forms']},cat['families']+[{'code':'custom','label':'Formulaires personnalisés'}]

class Policy(BaseModel):
    restricted:bool=True
    families:dict[str,list[str]]=Field(default_factory=dict,max_length=21)
    special:list[str]=Field(default_factory=list,max_length=4)


def canonical(families,special):
    known={x['code'] for x in catalog()[1]}
    if not isinstance(families,dict) or not set(families)<=known or not isinstance(special,list) or len(special)>len(SPECIAL) or any(x not in SPECIAL for x in special):raise ValueError('Politique de droits invalide.')
    normalized={}
    for family,acts in families.items():
        if not isinstance(acts,list) or len(acts)>len(ACTIONS) or any(x not in ACTIONS for x in acts):raise ValueError('Action de droit inconnue.')
        if acts:normalized[family]=sorted(set(acts))
    return {'families':dict(sorted(normalized.items())),'special':sorted(set(special))}


def get_policy(conn,wid,uid):
    raw=conn.execute(select(c.write_policies.c.policy).where(c.write_policies.c.workspace_id==wid,c.write_policies.c.user_id==uid)).scalar_one_or_none()
    if raw is None:return {'families':{},'special':[]} if settings.require_write_policy else None
    try:
        p=json.loads(raw);return canonical(p['families'],p['special'])
    except (ValueError,TypeError,KeyError) as e:raise HTTPException(503,'Politique de droits incohérente. Contrôle administrateur requis.') from e


def enforce_special(conn,wid,user,action):
    p=get_policy(conn,wid,user['id'])
    if p is not None and action not in p['special']:raise HTTPException(403,'Action hors habilitation : '+action)


def enforce_state(conn,wid,user,prev,state,records,ledger_operation=None):
    p=get_policy(conn,wid,user['id'])
    if p is None:return
    previous=c.record_map(prev);families,_=catalog()
    def require(code,act):
        from .market_draft_store import FORM as MARKET_DRAFT_FORM, FAMILY as MARKET_DRAFT_FAMILY
        from .budget_reconciliation_store import FORM as RECONCILIATION_FORM, FAMILY as RECONCILIATION_FAMILY
        from .project_forecast_store import FORM as FORECAST_FORM,FAMILY as FORECAST_FAMILY
        from .cash_forecast_store import FORM as CASH_FORECAST_FORM,FAMILY as CASH_FORECAST_FAMILY
        from .account_code_policy import FORM as CODE_POLICY_FORM,FAMILY as CODE_POLICY_FAMILY
        from .party_account_links import FORM as PARTY_LINK_FORM,FAMILY as PARTY_LINK_FAMILY
        from .actual_allocation_store import FORM as ALLOCATION_FORM,WITHDRAWAL_FORM as ALLOCATION_WITHDRAWAL_FORM,FAMILY as ALLOCATION_FAMILY
        family={MARKET_DRAFT_FORM:MARKET_DRAFT_FAMILY,RECONCILIATION_FORM:RECONCILIATION_FAMILY,FORECAST_FORM:FORECAST_FAMILY,CASH_FORECAST_FORM:CASH_FORECAST_FAMILY,CODE_POLICY_FORM:CODE_POLICY_FAMILY,PARTY_LINK_FORM:PARTY_LINK_FAMILY,ALLOCATION_FORM:ALLOCATION_FAMILY,ALLOCATION_WITHDRAWAL_FORM:ALLOCATION_FAMILY}.get(code,families.get(code,'custom'))
        if act not in p['families'].get(family,[]):raise HTTPException(403,f'Action {act} non autorisée pour la famille {family}.')
    for rid,(code,row) in records.items():
        old=previous.get(rid)
        if old is None:require(code,'create');continue
        oldcode,prior=old
        if old==(code,row):continue
        # Type changes are prohibited by core validation; both guards apply.
        if prior.get('status')!=row.get('status'):
            act={'submitted':'submit','reviewed':'review','approved':'approve','draft':'return'}.get(row.get('status'))
            if act:require(oldcode,act)
        if bool(prior.get('deleted'))!=bool(row.get('deleted')):require(oldcode,'delete' if row.get('deleted') else 'restore')
        # Submission cannot smuggle value edits without the edit permission.
        content=lambda r:{k:v for k,v in r.items() if k not in ('status','version','updated','deleted')}
        before,after=content(prior),content(row)
        if ledger_operation==(rid,'approve') and code=='accounting.journal_entry' and prior['status']=='reviewed' and row['status']=='approved' and prior['values'].get('posting_state')=='draft' and row['values'].get('posting_state')=='posted':
            after['values']={**after['values'],'posting_state':'draft'}
        if before!=after or (prior.get('status')==row.get('status') and bool(prior.get('deleted'))==bool(row.get('deleted'))):require(oldcode,'edit')
    for k in ('imports','customForms','customModules','customFields','formulas'):
        if prev[k]!=state[k]:
            action='imports' if k=='imports' else 'configuration'
            if action not in p['special']:raise HTTPException(403,'Action hors habilitation : '+action)


@router.get('/admin/write-policies')
def list_admin(user=Depends(c.require_admin)):
    with c.engine().connect() as conn:
        rows=[dict(r) for r in conn.execute(select(c.members)).mappings()]
        for r in rows:
            policy=get_policy(conn,r['workspace_id'],r['user_id'])
            r['policy']=policy
            r['explicit']=conn.execute(select(c.write_policies.c.user_id).where(c.write_policies.c.workspace_id==r['workspace_id'],c.write_policies.c.user_id==r['user_id'])).scalar_one_or_none() is not None
        return {'memberships':rows,'families':catalog()[1],'actions':ACTIONS,'special':SPECIAL,'mandatory':settings.require_write_policy}

@router.put('/admin/workspaces/{wid}/members/{uid}/write-policy',dependencies=[Depends(c.write_guard)])
def set_policy(wid:str,uid:str,body:Policy,request:Request,user=Depends(c.require_admin)):
    try:p=canonical(body.families,body.special)
    except ValueError as e:raise HTTPException(422,str(e)) from e
    with c.engine().begin() as conn:
        c.serialize_workspace(conn,wid)
        c.lock_accounts(conn,user['id'],uid)
        c.live_session(conn,request,user,admin=True)
        cond=(c.members.c.workspace_id==wid,c.members.c.user_id==uid)
        if not conn.execute(select(c.members.c.role).where(*cond)).scalar_one_or_none():raise HTTPException(404,'Affectation inconnue.')
        cond=(c.write_policies.c.workspace_id==wid,c.write_policies.c.user_id==uid)
        conn.execute(delete(c.write_policies).where(*cond))
        raw=c.dumps(p)
        if body.restricted:conn.execute(insert(c.write_policies).values(workspace_id=wid,user_id=uid,policy=raw))
        c.admin_event(conn,user['id'],'write_policy_set' if body.restricted else 'write_policy_remove',wid+':'+uid+':'+hashlib.sha256(raw.encode()).hexdigest())
    return {'ok':True,'restricted':body.restricted or settings.require_write_policy}

@router.get('/workspaces/{wid}/write-policy')
def get_own(wid:str,user=Depends(c.require_user)):
    with c.engine().connect() as conn:
        _,role=c.access(conn,wid,user)
        return {'role':role,'policy':get_policy(conn,wid,user['id']),'mandatory':settings.require_write_policy,'families':catalog()[1]}

"""Local collaborative pilot: versioned company workspaces, not the final relational ledger.
SQLAlchemy supports SQLite (tested) and PostgreSQL (adapter, not tested here).
All authorization is server-side. Run behind loopback-only server.py in this release.
"""
import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import threading
from getpass import getpass
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, Query
from pydantic import BaseModel, Field, StrictBool, StrictInt
from sqlalchemy import (Boolean, Column, ForeignKey, Integer, MetaData, String,
                        Table, Text, Index, LargeBinary, ForeignKeyConstraint, func, case, create_engine, delete, insert, select, update, event)
from sqlalchemy.exc import IntegrityError
from backend.deployment import settings

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / 'data' / 'collaboration.sqlite3'
COOKIE = 'diavifin_session'
TTL = 8 * 3600
MAX_STATE = 24 * 1024 * 1024
STAGES = ['draft', 'submitted', 'reviewed', 'approved']
ROLES = {'viewer', 'editor', 'reviewer'}
meta = MetaData()
users = Table('pilot_users', meta,
    Column('id', String(36), primary_key=True), Column('login', String(80), nullable=False, unique=True),
    Column('name', String(160), nullable=False), Column('password', String(256), nullable=False),
    Column('admin', Boolean, nullable=False), Column('active', Boolean, nullable=False))
sessions = Table('pilot_sessions', meta,
    Column('digest', String(64), primary_key=True), Column('user_id', ForeignKey(users.c.id), nullable=False),
    Column('expires', Integer, nullable=False))
spaces = Table('pilot_workspaces', meta,
    Column('id', String(36), primary_key=True), Column('label', String(160), nullable=False),
    Column('revision', Integer, nullable=False), Column('state', Text, nullable=False),
    Column('editors', Text, nullable=False), Column('company_id', String(128), nullable=True))
members = Table('pilot_memberships', meta,
    Column('workspace_id', ForeignKey(spaces.c.id), primary_key=True),
    Column('user_id', ForeignKey(users.c.id), primary_key=True), Column('role', String(16), nullable=False))
versions = Table('pilot_versions', meta,
    Column('workspace_id', ForeignKey(spaces.c.id), primary_key=True), Column('revision', Integer, primary_key=True),
    Column('actor_id', ForeignKey(users.c.id), nullable=False), Column('created', Integer, nullable=False),
    Column('state', Text, nullable=False), Column('summary', String(240), nullable=False))
actions = Table('pilot_admin_events', meta,
    Column('id', String(36), primary_key=True), Column('actor_id', ForeignKey(users.c.id), nullable=False),
    Column('created', Integer, nullable=False), Column('action', String(80), nullable=False), Column('target', String(200), nullable=False))
# Persistent login throttling, including nonexistent usernames.
attempts = Table('pilot_login_limits', meta, Column('login', String(80), primary_key=True),
    Column('window_start', Integer, nullable=False), Column('count', Integer, nullable=False))
# V0.4: indexed records with server-assigned revisions. The compatibility snapshot
# and record projection are committed atomically in the same transaction.
record_index = Table('pilot_records', meta,
    Column('workspace_id', ForeignKey(spaces.c.id), primary_key=True),
    Column('record_id', String(128), primary_key=True),
    Column('form_code', String(200), nullable=False),
    Column('company_id', String(128), nullable=True),
    Column('fiscal_year_id', String(128), nullable=True),
    Column('status', String(16), nullable=False),
    Column('deleted', Boolean, nullable=False),
    Column('revision', Integer, nullable=False),
    Column('payload', Text, nullable=False))
Index('ix_pilot_records_scope', record_index.c.workspace_id, record_index.c.form_code, record_index.c.fiscal_year_id, record_index.c.deleted, record_index.c.status)
record_events = Table('pilot_record_events', meta,
    Column('workspace_id', ForeignKey(spaces.c.id), primary_key=True),
    Column('record_id', String(128), primary_key=True),
    Column('revision', Integer, primary_key=True),
    Column('form_code', String(200), nullable=False),
    Column('actor_id', ForeignKey(users.c.id), nullable=False),
    Column('created', Integer, nullable=False),
    Column('action', String(32), nullable=False),
    Column('payload', Text, nullable=False))
index_checkpoints = Table('pilot_record_checkpoints', meta,
    Column('workspace_id', ForeignKey(spaces.c.id), primary_key=True),
    Column('revision', Integer, nullable=False))
mfa_credentials = Table('pilot_mfa_credentials', meta,
    Column('user_id', ForeignKey(users.c.id), primary_key=True),
    Column('nonce', LargeBinary, nullable=False), Column('ciphertext', LargeBinary, nullable=False),
    Column('last_counter', Integer, nullable=False), Column('created', Integer, nullable=False))
write_policies = Table('pilot_write_policies', meta,
    Column('workspace_id', String(36), primary_key=True), Column('user_id', String(36), primary_key=True),
    Column('policy', Text, nullable=False),
    ForeignKeyConstraint(['workspace_id','user_id'], ['pilot_memberships.workspace_id','pilot_memberships.user_id'], ondelete='CASCADE'))
# RC6: separate read policy; no full snapshot for filtered memberships.
read_policies = Table('pilot_read_policies', meta,
    Column('workspace_id', String(36), primary_key=True), Column('user_id', String(36), primary_key=True),
    Column('policy', Text, nullable=False),
    ForeignKeyConstraint(['workspace_id','user_id'], ['pilot_memberships.workspace_id','pilot_memberships.user_id'], ondelete='CASCADE'))
team_tasks=Table('pilot_team_tasks',meta,
    Column('workspace_id',ForeignKey(spaces.c.id),primary_key=True),Column('id',String(36),primary_key=True),
    Column('title',String(160),nullable=False),Column('mission',String(120),nullable=False),Column('description',Text,nullable=False),
    Column('assignee',ForeignKey(users.c.id),nullable=False),Column('creator',ForeignKey(users.c.id),nullable=False),
    Column('due_on',String(10),nullable=False),Column('priority',String(12),nullable=False),Column('status',String(16),nullable=False),
    Column('revision',Integer,nullable=False),Column('submitted_by',ForeignKey(users.c.id)),Column('approved_by',ForeignKey(users.c.id)),
    Column('created',Integer,nullable=False),Column('updated',Integer,nullable=False),Column('minutes',Integer,nullable=False))
Index('ix_pilot_team_tasks_scope',team_tasks.c.workspace_id,team_tasks.c.status,team_tasks.c.assignee,team_tasks.c.due_on)
team_events=Table('pilot_team_events',meta,
    Column('workspace_id',String(36),primary_key=True),Column('task_id',String(36),primary_key=True),Column('revision',Integer,primary_key=True),
    Column('actor',ForeignKey(users.c.id),nullable=False),Column('created',Integer,nullable=False),Column('action',String(16),nullable=False),
    Column('note',Text,nullable=False),Column('minutes',Integer,nullable=False),Column('work_date',String(10)),Column('snapshot',Text,nullable=False),
    ForeignKeyConstraint(['workspace_id','task_id'],['pilot_team_tasks.workspace_id','pilot_team_tasks.id']))
# RC30.2: immutable workspace-level workflow configuration versions.
workflow_policies=Table('pilot_workflow_policies',meta,
    Column('workspace_id',ForeignKey(spaces.c.id),primary_key=True),Column('version',Integer,primary_key=True),
    Column('base_revision',Integer,nullable=False),Column('actor_id',ForeignKey(users.c.id),nullable=False),
    Column('created',Integer,nullable=False),Column('rules',Text,nullable=False),Column('reason',String(500),nullable=False),
    ForeignKeyConstraint(['workspace_id','base_revision'],['pilot_versions.workspace_id','pilot_versions.revision']))
_engine = None
_engine_lock = threading.Lock()


def engine():
    with _engine_lock:
        return _initialize_engine()

def _initialize_engine():
    global _engine
    if settings.registry and _engine is None:
        from .private_registry import checked_engine
        _engine=checked_engine()
        return _engine
    if _engine is None:
        from .cloud_config import database_url
        url = database_url()
        local_default = url is None
        if not url:
            DB_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            url = 'sqlite:///' + DB_PATH.as_posix()
        if not (url.startswith('sqlite:') or url.startswith('postgresql+psycopg:')):
            raise RuntimeError('Utiliser SQLite ou postgresql+psycopg.')
        # Register the whole pilot schema even for standalone CLI commands.
        from . import document_vault, financial_server
        if len(meta.tables)!=19:raise RuntimeError('Incomplete pilot model.')
        from .db_runtime import runtime_limits
        limits=runtime_limits()
        if url.startswith('postgresql+psycopg:'):
            from .pg_recipe_url import recipe_url
            url=recipe_url(url)
        candidate=create_engine(url,**limits.engine_options(url))
        if candidate.dialect.name == 'sqlite':
            @event.listens_for(candidate, 'connect')
            def sqlite_setup(dbapi_connection, _):
                cur = dbapi_connection.cursor(); cur.execute('PRAGMA foreign_keys=ON'); cur.execute(f'PRAGMA busy_timeout={limits.lock_timeout_ms}'); cur.close()
        from .schema_guard import bootstrap
        try:
            bootstrap(candidate,meta)
        except Exception:
            candidate.dispose()
            raise
        _engine=candidate
        if local_default:
            try: DB_PATH.chmod(0o600)
            except OSError: pass
    return _engine


def dumps(value):
    try: return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    except (ValueError, TypeError, RecursionError): raise HTTPException(422, 'JSON invalide.')


def clean_login(login):
    s = login.strip().lower()
    if not re.fullmatch(r'[a-z0-9_.@+\-]{3,80}', s): raise HTTPException(422, 'Identifiant invalide.')
    return s


def password_hash(password):
    if not 12 <= len(password) <= 256: raise HTTPException(422, 'Mot de passe : 12 à 256 caractères.')
    salt = secrets.token_bytes(16)
    return '600000$'+salt.hex()+'$'+hashlib.pbkdf2_hmac('sha256',password.encode(),salt,600000).hex()


def check_password(password, encoded):
    iterations,salt,expected = encoded.split('$')
    result=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),int(iterations)).hex()
    return hmac.compare_digest(result,expected)


def account_values(login,name,password,admin=False):
    login=clean_login(login); name=name.strip()
    if not 1<=len(name)<=160: raise HTTPException(422,'Nom invalide.')
    return dict(id=str(uuid4()),login=login,name=name,password=password_hash(password),admin=admin,active=True)


def create_account(login,name,password,admin=False):
    values=account_values(login,name,password,admin)
    try:
        with engine().begin() as c:
            c.execute(insert(users).values(**values))
    except IntegrityError: raise HTTPException(409,'Identifiant déjà utilisé.')
    return values['id']


def token_digest(token): return hashlib.sha256(token.encode()).hexdigest()


def require_user(request: Request):
    token=request.cookies.get(COOKIE,'')
    if len(token)>128 or not token: raise HTTPException(401,'Connexion requise.')
    with engine().connect() as c:
        u=c.execute(select(users.c.id,users.c.login,users.c.name,users.c.admin).join(sessions,users.c.id==sessions.c.user_id).where(
            sessions.c.digest==token_digest(token),sessions.c.expires>int(time.time()),users.c.active==True)).mappings().first()
        if u:
            enabled=c.execute(select(mfa_credentials.c.user_id).where(mfa_credentials.c.user_id==u['id'])).scalar_one_or_none() is not None
        else:enabled=False
    if not u or (settings.require_mfa and not enabled): raise HTTPException(401,'Session expirée ou invalide.')
    return dict(u,mfa_enabled=enabled)


def lock_accounts(conn, *uids):
    """Lock accounts in deterministic order; callers retain the transaction.

    This is the same account-row serialization boundary used by login and MFA.
    For workspace operations acquire the workspace lock before account locks.
    """
    for uid in sorted(set(uids)):
        if conn.dialect.name=='postgresql':
            found=conn.execute(select(users.c.id).where(users.c.id==uid).with_for_update()).scalar_one_or_none()
        else:
            found=uid if conn.execute(update(users).where(users.c.id==uid).values(active=users.c.active)).rowcount==1 else None
        if found is None:raise HTTPException(404,'Compte inconnu.')


def live_session(conn, request, user, admin=False):
    """Recheck an authenticated request AFTER account locking, before mutation."""
    token=request.cookies.get(COOKIE,'')
    if not token or len(token)>128:raise HTTPException(401,'Session expirée ou invalide.')
    row=conn.execute(select(users.c.admin).join(sessions,users.c.id==sessions.c.user_id).where(
        users.c.id==user['id'],users.c.active==True,sessions.c.digest==token_digest(token),sessions.c.expires>int(time.time()))).first()
    if row is None or (settings.require_mfa and conn.execute(select(mfa_credentials.c.user_id).where(mfa_credentials.c.user_id==user['id'])).scalar_one_or_none() is None):
        raise HTTPException(401,'Session expirée ou invalide.')
    if admin and not row[0]:raise HTTPException(403,'Administration requise.')


def session_summary(conn, uid, now=None):
    now=int(time.time()) if now is None else now
    count,expiry=conn.execute(select(func.count(),func.max(sessions.c.expires)).where(sessions.c.user_id==uid,sessions.c.expires>now)).one()
    return {'active_sessions':count,'latest_expiry':expiry}


def require_admin(user=Depends(require_user)):
    if not user['admin']: raise HTTPException(403,'Administration requise.')
    return user


def write_guard(request: Request):
    # Cookie-authenticated writes require custom header; no CORS allowed by server.py.
    if request.headers.get('X-DIAVIFIN-Request')!='workspace': raise HTTPException(403,'Requête non autorisée.')


def membership(c, wid, user):
    row=c.execute(select(spaces).where(spaces.c.id==wid)).mappings().first()
    role=c.execute(select(members.c.role).where(members.c.workspace_id==wid,members.c.user_id==user['id'])).scalar_one_or_none()
    if not row or not role: raise HTTPException(404,'Dossier introuvable ou non affecté.')
    return row,role


def access(c, wid, user):
    row,role=membership(c,wid,user)
    from .read_access import get_policy
    if get_policy(c,wid,user['id'])['mode']!='full':
        raise HTTPException(403,'Consultation filtrée : utiliser le registre de lecture autorisé.')
    return row,role


def admin_event(c, actor, action, target):
    c.execute(insert(actions).values(id=str(uuid4()),actor_id=actor,created=int(time.time()),action=action,target=target))


def empty_state():
    return dict(version=1,rows={},imports=[],customForms=[],customModules=[],customFields={},formulas=[],workflow=STAGES,audit=[],prefs={},views={})


def normalize_state(s, company_id):
    if not isinstance(s,dict) or s.get('version')!=1 or isinstance(s.get('version'),bool): raise HTTPException(422,'Version du dossier invalide.')
    if not all(isinstance(s.get(k),dict) for k in ['rows','customFields','prefs','views']) or not all(isinstance(s.get(k),list) for k in ['imports','customForms','customModules','formulas','workflow','audit']): raise HTTPException(422,'Structure du dossier invalide.')
    if s['workflow']!=STAGES: raise HTTPException(422,'Circuit standard obligatoire dans le pilote partagé.')
    if len(s['rows'])>500 or len(s['imports'])>300: raise HTTPException(413,'Dossier trop volumineux.')
    company_rows=s['rows'].get('core.company',[])
    if not isinstance(company_rows,list) or len(company_rows)>1: raise HTTPException(422,'Un dossier partagé correspond à une seule société.')
    if company_rows and (not isinstance(company_rows[0],dict) or company_rows[0].get('deleted')): raise HTTPException(422,'La société du dossier ne peut pas être supprimée.')
    new_company=company_rows[0].get('id') if company_rows else None
    if company_id and new_company!=company_id: raise HTTPException(422,'Identité de la société verrouillée.')
    records={}
    count=0
    for code,items in s['rows'].items():
        if not isinstance(code,str) or len(code)>200 or not isinstance(items,list): raise HTTPException(422,'Table invalide.')
        for r in items:
            count+=1
            if count>150000: raise HTTPException(413,'Trop de lignes.')
            if not isinstance(r,dict) or not isinstance(r.get('id'),str) or not 1<=len(r['id'])<=128 or not isinstance(r.get('values'),dict) or r.get('status') not in STAGES:
                raise HTTPException(422,'Enregistrement invalide.')
            if r.get('company') not in ('',None,new_company): raise HTTPException(422,'Enregistrement hors de la société du dossier.')
            if r['id'] in records: raise HTTPException(422,'Identifiant de ligne dupliqué.')
            records[r['id']]=(code,r)
    years={r['id'] for r in s['rows'].get('core.fiscal_year',[]) if r.get('company')==new_company and not r.get('deleted')}
    for _,r in records.values():
        if r.get('year') not in ('',None) and r['year'] not in years and not r.get('deleted'): raise HTTPException(422,'Exercice hors dossier ou supprimé.')
    seen=set()
    for b in s['imports']:
        if not isinstance(b,dict) or not isinstance(b.get('id'),str) or b['id'] in seen or not new_company or b.get('company')!=new_company or b.get('year') not in years or not isinstance(b.get('lines'),list): raise HTTPException(422,'Import Sage hors dossier ou invalide.')
        seen.add(b['id'])
    # Presentation preferences are not shared. Client selects its own company/year on load.
    s={k:s[k] for k in empty_state()};s['prefs']={};s['views']={}
    # Client history is informative only; immutable server version history is authoritative.
    s['audit']=s['audit'][:5000]
    serialized=dumps(s)
    if len(serialized.encode())>MAX_STATE: raise HTTPException(413,'Dossier supérieur à 24 Mio.')
    return s,serialized,new_company,records


def validate_transitions(old, records, last_editors, role, actor, ledger_operation=None):
    old_records={r['id']:(code,r) for code,rs in old['rows'].items() for r in rs}
    # Never allow row removal by snapshot replacement; use soft deletion for drafts.
    if set(old_records)-set(records): raise HTTPException(422,'Suppression physique interdite dans le pilote partagé.')
    changes=0
    for rid,(code,r) in records.items():
        previous=old_records.get(rid)
        if not previous:
            if r['status']!='draft' or r.get('deleted'): raise HTTPException(422,'Une nouvelle ligne doit être un brouillon actif.')
            last_editors[rid]=actor; changes+=1; continue
        oldcode,p=previous
        if oldcode!=code: raise HTTPException(422,'Type de ligne immuable.')
        if r==p: continue
        changes+=1
        a,b=p['status'],r['status']
        if a=='approved': raise HTTPException(422,'Ligne approuvée verrouillée.')
        if p.get('company')!=r.get('company') or p.get('year')!=r.get('year'): raise HTTPException(422,'Contexte de ligne immuable.')
        if a=='draft' and b in ('draft','submitted'):
            if b=='submitted' and r.get('deleted'): raise HTTPException(422,'Brouillon supprimé non soumettable.')
            last_editors[rid]=actor; continue
        # Review can change status/version/time only, never financial data.
        if role!='reviewer' or last_editors.get(rid)==actor: raise HTTPException(403,'Contrôle par un autre utilisateur habilité requis.')
        allowed=(a,b) in [('submitted','reviewed'),('reviewed','approved'),('submitted','draft'),('reviewed','draft')]
        immutable=lambda x:{k:v for k,v in x.items() if k not in ('status','version','updated')}
        # Only the dedicated ledger approval may set posting_state atomically.
        rr=immutable(r);pp=immutable(p)
        if ledger_operation==(rid,'approve') and code=='accounting.journal_entry' and a=='reviewed' and b=='approved' and p['values'].get('posting_state')=='draft' and r['values'].get('posting_state')=='posted':
            rr['values']={**rr['values'],'posting_state':'draft'}
        if not allowed or rr!=pp: raise HTTPException(422,'Transition ou modification de ligne contrôlée interdite.')
    return changes


router=APIRouter(prefix='/api/collab',tags=['collaboration'])

class Login(BaseModel):
    login: str=Field(min_length=3,max_length=80)
    password: str=Field(min_length=1,max_length=256)
    otp: str=Field(default='',max_length=16)
class Account(Login):
    name: str=Field(min_length=1,max_length=160)
class Space(BaseModel):
    label: str=Field(min_length=1,max_length=160)
class Member(BaseModel):
    user_id: str=Field(max_length=36)
    role: Literal['viewer','editor','reviewer','none']
class PasswordChange(BaseModel):
    current_password: str=Field(min_length=1,max_length=256)
    new_password: str=Field(min_length=12,max_length=256)
class ActiveChange(BaseModel):
    active: bool
class SessionRevocation(BaseModel):
    confirm: StrictBool
class Save(BaseModel):
    model_config = {'extra': 'forbid'}
    revision: StrictInt=Field(ge=0,le=2147483646)
    state: dict

@router.post('/login',dependencies=[Depends(write_guard)])
def login(body: Login,response: Response):
    key=clean_login(body.login); now=int(time.time())
    with engine().begin() as c:
        # Atomic per-login reservation, also for unknown logins. A concurrent
        # first attempt must not produce a duplicate-key exception or lost count.
        if c.dialect.name=='sqlite':from sqlalchemy.dialects.sqlite import insert as atomic_insert
        else:from sqlalchemy.dialects.postgresql import insert as atomic_insert
        expired=attempts.c.window_start<=now-900
        reservation=atomic_insert(attempts).values(login=key,count=1,window_start=now).on_conflict_do_update(
            index_elements=[attempts.c.login],set_={'count':case((expired,1),else_=attempts.c.count+1),'window_start':case((expired,now),else_=attempts.c.window_start)}).returning(attempts.c.count)
        if c.execute(reservation).scalar_one()>8:raise HTTPException(429,'Trop de tentatives. Réessayer plus tard.')
        u=c.execute(select(users).where(users.c.login==key)).mappings().first()
    encoded=u['password'] if u else '600000$'+'00'*16+'$'+'00'*32
    if not check_password(body.password,encoded) or not u or not u['active']: raise HTTPException(401,'Identifiant ou mot de passe invalide.')
    token=secrets.token_urlsafe(32)
    with engine().begin() as c:
        # Serialize against password rotation and account deactivation.
        checked=c.execute(update(users).where(users.c.id==u['id'],users.c.active==True,users.c.password==encoded).values(active=users.c.active))
        if checked.rowcount!=1:raise HTTPException(401,'Identifiant ou mot de passe invalide.')
        from .mfa import verify_login
        verify_login(c,u['id'],body.otp,int(time.time()),settings.require_mfa)
        c.execute(delete(attempts).where(attempts.c.login==key));c.execute(delete(sessions).where(sessions.c.expires<=now))
        c.execute(insert(sessions).values(digest=token_digest(token),user_id=u['id'],expires=now+TTL))
    response.set_cookie(COOKIE,token,max_age=TTL,httponly=True,samesite='strict',secure=settings.tls,path='/')
    return {'id':u['id'],'name':u['name'],'admin':u['admin']}

@router.post('/logout',dependencies=[Depends(write_guard)])
def logout(request: Request,response: Response):
    token=request.cookies.get(COOKIE,'')
    with engine().begin() as c: c.execute(delete(sessions).where(sessions.c.digest==token_digest(token)))
    response.delete_cookie(COOKIE,path='/',secure=settings.tls,httponly=True,samesite='strict');return {'ok':True}

@router.get('/me')
def me(user=Depends(require_user)): return user

@router.post('/me/password',dependencies=[Depends(write_guard)])
def change_password(body: PasswordChange,response:Response,request:Request,user=Depends(require_user)):
    with engine().begin() as c:
        lock_accounts(c,user['id'])
        live_session(c,request,user)
        old=c.execute(select(users.c.password).where(users.c.id==user['id'])).scalar_one()
        if not check_password(body.current_password,old): raise HTTPException(403,'Mot de passe actuel incorrect.')
        replacement=password_hash(body.new_password)
        result=c.execute(update(users).where(users.c.id==user['id'],users.c.password==old).values(password=replacement))
        if result.rowcount!=1: raise HTTPException(409,'Mot de passe déjà modifié.')
        c.execute(delete(sessions).where(sessions.c.user_id==user['id']))
        admin_event(c,user['id'],'change_password',user['id'])
    response.delete_cookie(COOKIE,path='/',secure=settings.tls,httponly=True,samesite='strict');return {'ok':True}

@router.put('/admin/users/{uid}/active',dependencies=[Depends(write_guard)])
def change_active(uid:str,body:ActiveChange,request:Request,user=Depends(require_admin)):
    if uid==user['id']: raise HTTPException(422,'Impossible de désactiver votre propre compte.')
    with engine().begin() as c:
        lock_accounts(c,user['id'],uid)
        live_session(c,request,user,admin=True)
        target=c.execute(select(users.c.id,users.c.admin).where(users.c.id==uid)).mappings().first()
        if not target: raise HTTPException(404,'Compte inconnu.')
        if target['admin']: raise HTTPException(403,'Administrateur protégé dans ce pilote.')
        c.execute(update(users).where(users.c.id==uid).values(active=body.active))
        if not body.active:c.execute(delete(sessions).where(sessions.c.user_id==uid))
        admin_event(c,user['id'],'activate_user' if body.active else 'deactivate_user',uid)
    return {'ok':True}

@router.get('/me/sessions')
def my_sessions(request:Request,user=Depends(require_user)):
    with engine().connect() as conn:
        live_session(conn,request,user)
        return session_summary(conn,user['id'])


@router.post('/me/sessions/revoke',dependencies=[Depends(write_guard)])
def revoke_my_sessions(body:SessionRevocation,request:Request,response:Response,user=Depends(require_user)):
    if not body.confirm:raise HTTPException(422,'Confirmation explicite requise.')
    with engine().begin() as conn:
        lock_accounts(conn,user['id'])
        live_session(conn,request,user)
        count=conn.execute(delete(sessions).where(sessions.c.user_id==user['id'])).rowcount
        admin_event(conn,user['id'],'revoke_own_sessions',user['id'])
    response.delete_cookie(COOKIE,path='/',secure=settings.tls,httponly=True,samesite='strict')
    return {'revoked_sessions':count}


@router.post('/admin/users/{uid}/sessions/revoke',dependencies=[Depends(write_guard)])
def revoke_user_sessions(uid:str,body:SessionRevocation,request:Request,user=Depends(require_admin)):
    if not body.confirm:raise HTTPException(422,'Confirmation explicite requise.')
    if uid==user['id']:raise HTTPException(422,'Utiliser la révocation de vos propres sessions.')
    with engine().begin() as conn:
        lock_accounts(conn,user['id'],uid)
        live_session(conn,request,user,admin=True)
        if conn.execute(select(users.c.admin).where(users.c.id==uid)).scalar_one():
            raise HTTPException(403,'Administrateur protégé dans ce pilote.')
        count=conn.execute(delete(sessions).where(sessions.c.user_id==uid)).rowcount
        admin_event(conn,user['id'],'revoke_user_sessions',uid)
    return {'revoked_sessions':count}


@router.get('/admin/events')
def admin_events(request:Request,offset:int=Query(0,ge=0,le=1000000),limit:int=Query(50,ge=1,le=100),user=Depends(require_admin)):
    with engine().connect() as conn:
        live_session(conn,request,user,admin=True)
        q=select(actions.c.id,actions.c.created,actions.c.action,actions.c.target,actions.c.actor_id,users.c.login.label('actor_login')).join(users,users.c.id==actions.c.actor_id)
        rows=[dict(row) for row in conn.execute(q.order_by(actions.c.created.desc(),actions.c.id.desc()).offset(offset).limit(limit+1)).mappings()]
        return {'offset':offset,'limit':limit,'has_more':len(rows)>limit,'events':rows[:limit]}


@router.get('/workspaces')
def list_workspaces(user=Depends(require_user)):
    with engine().connect() as c:
        q=select(spaces.c.id,spaces.c.label,spaces.c.revision,members.c.role).join(members,spaces.c.id==members.c.workspace_id).where(members.c.user_id==user['id']).order_by(spaces.c.label)
        from .read_access import get_policy
        rows=[dict(r) for r in c.execute(q).mappings()]
        for r in rows:
            r['read_mode']=get_policy(c,r['id'],user['id'])['mode']
            if r['read_mode']!='full':
                r['revision']=None; r['role']='viewer'
        return rows

@router.get('/admin')
def admin_panel(user=Depends(require_admin)):
    with engine().connect() as c:
        enrolled=set(c.execute(select(mfa_credentials.c.user_id)).scalars())
        counts=dict(c.execute(select(sessions.c.user_id,func.count()).where(sessions.c.expires>int(time.time())).group_by(sessions.c.user_id)).all())
        return {'users':[dict(r,mfa_enabled=r['id'] in enrolled,active_sessions=counts.get(r['id'],0) if r['active'] else 0) for r in c.execute(select(users.c.id,users.c.name,users.c.login,users.c.admin,users.c.active)).mappings()],
                'workspaces':[dict(r) for r in c.execute(select(spaces.c.id,spaces.c.label,spaces.c.revision)).mappings()],
                'memberships':[dict(r) for r in c.execute(select(members)).mappings()]}

@router.post('/admin/users',dependencies=[Depends(write_guard)])
def add_account(body: Account,request:Request,user=Depends(require_admin)):
    values=account_values(body.login,body.name,body.password)
    try:
        with engine().begin() as c:
            lock_accounts(c,user['id'])
            live_session(c,request,user,admin=True)
            c.execute(insert(users).values(**values))
            admin_event(c,user['id'],'create_user',values['id'])
    except IntegrityError:raise HTTPException(409,'Création du compte impossible ou identifiant déjà utilisé.')
    return {'id':values['id']}

def initialize_workspace(conn, label, actor):
    """Create revision zero in the caller's transaction. Membership is explicit."""
    label = label.strip()
    if not 1 <= len(label) <= 160:
        raise HTTPException(422, 'Libellé de dossier invalide.')
    wid = str(uuid4())
    initial = dumps(empty_state())
    conn.execute(insert(spaces).values(id=wid, label=label, revision=0, state=initial,
                                       editors='{}', company_id=None))
    conn.execute(insert(versions).values(workspace_id=wid, revision=0, actor_id=actor,
                                        created=int(time.time()), state=initial, summary='Création du dossier'))
    conn.execute(insert(index_checkpoints).values(workspace_id=wid, revision=0))
    admin_event(conn, actor, 'create_workspace', wid)
    return wid


@router.post('/admin/workspaces',dependencies=[Depends(write_guard)])
def add_space(body: Space,request:Request,user=Depends(require_admin)):
    with engine().begin() as c:
        lock_accounts(c,user['id'])
        live_session(c,request,user,admin=True)
        wid=initialize_workspace(c,body.label,user['id'])
        c.execute(insert(members).values(workspace_id=wid,user_id=user['id'],role='reviewer'))
    return {'id':wid}

@router.put('/admin/workspaces/{wid}/members',dependencies=[Depends(write_guard)])
def set_member(wid: str,body: Member,request:Request,user=Depends(require_admin)):
    with engine().begin() as c:
        serialize_workspace(c,wid)
        lock_accounts(c,user['id'],body.user_id)
        live_session(c,request,user,admin=True)
        if body.role!='none' and not c.execute(select(users.c.id).where(users.c.id==body.user_id,users.c.active==True)).scalar():raise HTTPException(404,'Utilisateur inactif ou inconnu.')
        cond=(members.c.workspace_id==wid,members.c.user_id==body.user_id)
        if body.role=='none': c.execute(delete(members).where(*cond))
        elif c.execute(update(members).where(*cond).values(role=body.role)).rowcount==0:
            c.execute(insert(members).values(workspace_id=wid,user_id=body.user_id,role=body.role))
        admin_event(c,user['id'],'membership',wid+':'+body.user_id+':'+body.role)
    return {'ok':True}

def record_map(state):
    return {r['id']:(code,r) for code, rows in state['rows'].items() for r in rows}


def serialize_workspace(c, wid):
    """One serialization boundary for data, policies and migration.

    PostgreSQL NO KEY UPDATE row lock avoids generating a new MVCC tuple for a read.
    SQLite retains the no-op UPDATE to acquire its database writer lock.
    All callers must retain the transaction until their checks are finished.
    """
    if c.dialect.name=='postgresql':
        found=c.execute(select(spaces.c.id).where(spaces.c.id==wid).with_for_update(key_share=True)).scalar_one_or_none()
        exists=found is not None
    else:
        exists=c.execute(update(spaces).where(spaces.c.id==wid).values(revision=spaces.c.revision)).rowcount==1
    if not exists:raise HTTPException(404,'Dossier inconnu.')


def lock_workspace(c, wid, user):
    # Precheck without fetching the potentially 24 MiB snapshot. Re-read all
    # authorization and data after locking, never trust the first check.
    if c.execute(select(members.c.role).where(members.c.workspace_id==wid,members.c.user_id==user['id'])).scalar_one_or_none() is None:
        raise HTTPException(404,'Dossier introuvable ou non affecté.')
    from .read_access import get_policy
    if get_policy(c,wid,user['id'])['mode']!='full':
        raise HTTPException(403,'Consultation filtrée : utiliser le registre de lecture autorisé.')
    serialize_workspace(c,wid)
    return access(c,wid,user)


def record_columns(wid, code, row, revision):
    return dict(workspace_id=wid,record_id=row['id'],form_code=code,
        company_id=row.get('company') or None,fiscal_year_id=row.get('year') or None,
        status=row['status'],deleted=bool(row.get('deleted')),revision=revision,payload=dumps(row))


def ensure_record_index(c, space):
    """Lazy, idempotent V0.3b -> V0.4 backfill; call with workspace write lock."""
    wid=space['id']; revision=space['revision']
    checkpoint=c.execute(select(index_checkpoints.c.revision).where(index_checkpoints.c.workspace_id==wid)).scalar_one_or_none()
    from .pilot_repository import verify_head
    if checkpoint is not None:
        return verify_head(c,space)
    if any(c.execute(select(func.count()).select_from(t).where(t.c.workspace_id==wid)).scalar_one() for t in (record_index,record_events)):
        raise HTTPException(503,'Index ou historique sans point de migration : ne pas écraser les données.')
    baseline=c.execute(select(versions.c.actor_id,versions.c.created).where(versions.c.workspace_id==wid,versions.c.revision==revision)).mappings().first()
    if baseline is None:raise HTTPException(503,'Historique de reprise absent : contrôle administrateur requis.')
    items=record_map(json.loads(space['state']))
    batch=[];events=[]
    for code,row in items.values():
        data=record_columns(wid,code,row,revision)
        batch.append(data)
        events.append(dict(workspace_id=wid,record_id=row['id'],revision=revision,form_code=code,actor_id=baseline['actor_id'],created=baseline['created'],action='baseline',payload=data['payload']))
        if len(batch)>=RECORD_BATCH_SIZE:
            flush_record_batch(c,batch,events)
    flush_record_batch(c,batch,events)
    c.execute(insert(index_checkpoints).values(workspace_id=wid,revision=revision))
    return verify_head(c,space)


def row_revisions(c,wid):
    return dict(c.execute(select(record_index.c.record_id,record_index.c.revision).where(record_index.c.workspace_id==wid)).all())


# Limit parameter memory while using DBAPI executemany for new rows and events.
RECORD_BATCH_SIZE=128


def flush_record_batch(c, records, events):
    if records:c.execute(insert(record_index),records);records.clear()
    if events:c.execute(insert(record_events),events);events.clear()


def index_changes(c,wid,old_records,new_records,revision,actor,now=None,previous_revisions=None):
    now=int(time.time()) if now is None else now
    batch=[];events=[]
    for rid,(code,row) in new_records.items():
        previous=old_records.get(rid)
        if previous and previous==(code,row):continue
        data=record_columns(wid,code,row,revision)
        if previous:
            # Preserve individual optimistic compare-and-swap and rowcount checks.
            res=c.execute(update(record_index).where(record_index.c.workspace_id==wid,record_index.c.record_id==rid,record_index.c.revision==previous_revisions[rid]).values(**{k:v for k,v in data.items() if k not in ('workspace_id','record_id')}))
            if res.rowcount!=1: raise HTTPException(503,'Index incomplet : contrôle administrateur requis.')
            p=previous[1]
            action=('archive' if row.get('deleted') and not p.get('deleted') else 'restore' if p.get('deleted') and not row.get('deleted') else row['status'] if row['status']!=p['status'] else 'update')
        else:
            batch.append(data);action='create'
        events.append(dict(workspace_id=wid,record_id=rid,revision=revision,form_code=code,actor_id=actor,created=now,action=action,payload=data['payload']))
        if len(events)>=RECORD_BATCH_SIZE:flush_record_batch(c,batch,events)
    flush_record_batch(c,batch,events)
    checkpoint=c.execute(update(index_checkpoints).where(index_checkpoints.c.workspace_id==wid,index_checkpoints.c.revision==revision-1).values(revision=revision))
    if checkpoint.rowcount!=1:raise HTTPException(503,'Point de migration incohérent : transaction annulée.')


PERMANENT_FORMS={'core.company','local.group','local.sector','core.fiscal_year','core.establishment','core.cost_center','core.project','core.shareholder','core.director','core.participation','accounting.account','accounting.journal','accounting.mapping_rule','operations.party','operations.item','operations.warehouse','treasury.bank_account','treasury.cash_account','operations.fixed_asset','reference.economic_observation','reference.exchange_rate','reporting.kpi_definition','reporting.dashboard_template','technical.account_code_policy','technical.party_account_link'}


def validate_record_scope(state, previous, records, company):
    catalog=json.loads((ROOT/'frontend'/'catalog.json').read_text(encoding='utf-8'))
    forms={f['code']:f for f in catalog['forms']}
    from .market_draft_store import FORM as MARKET_DRAFT_FORM
    # Internal technical record; not exposed as a generic editable form.
    forms[MARKET_DRAFT_FORM]={'code':MARKET_DRAFT_FORM,'company':True}
    from .budget_reconciliation_store import FORM as RECONCILIATION_FORM
    forms[RECONCILIATION_FORM]={'code':RECONCILIATION_FORM,'company':True}
    from .actual_allocation_store import FORMS as ACTUAL_ALLOCATION_FORMS
    for form in ACTUAL_ALLOCATION_FORMS:forms[form]={'code':form,'company':True}
    from .project_forecast_store import FORM as FORECAST_FORM
    forms[FORECAST_FORM]={'code':FORECAST_FORM,'company':True}
    from .cash_forecast_store import FORM as CASH_FORECAST_FORM
    forms[CASH_FORECAST_FORM]={'code':CASH_FORECAST_FORM,'company':True}
    from .account_code_policy import FORM as CODE_POLICY_FORM
    forms[CODE_POLICY_FORM]={'code':CODE_POLICY_FORM,'company':True}
    from .party_account_links import FORM as PARTY_LINK_FORM
    forms[PARTY_LINK_FORM]={'code':PARTY_LINK_FORM,'company':True}
    for f in state['customForms']:
        if not isinstance(f,dict) or not isinstance(f.get('code'),str) or f['code'] in forms:raise HTTPException(422,'Définition de formulaire personnalisée invalide.')
        forms[f['code']]=f
    for rid,(code,row) in records.items():
        if previous.get(rid)==(code,row):continue
        f=forms.get(code)
        if not f:raise HTTPException(422,'Formulaire inconnu.')
        if f.get('company'):
            if not company or row.get('company')!=company:raise HTTPException(422,'Société obligatoire pour ce formulaire.')
            if code not in PERMANENT_FORMS and not row.get('year'):raise HTTPException(422,'Exercice obligatoire pour ce formulaire.')
        elif row.get('company') or row.get('year'):
            raise HTTPException(422,'Ce formulaire ne porte pas de contexte société/exercice.')


def commit_workspace(c,old,role,user,state,server_report_id=None,server_sage_batch_id=None,server_statement_batch_id=None,ledger_operation=None,server_reference_batch_id=None,server_closing_batch_id=None,server_exchange_batch_id=None,server_external_batch_id=None,server_annual_batch_id=None,server_chart_batch_id=None,server_import_center_batch_id=None,server_market_draft_id=None,server_budget_reconciliation_id=None,server_account_code_policy_id=None,server_party_account_link_id=None,server_project_forecast_id=None,server_cash_forecast_id=None,server_actual_allocation=None,server_task_id=None):
    wid=old['id']
    if role not in ('editor','reviewer'): raise HTTPException(403,'Lecture seule.')
    verified_revisions=ensure_record_index(c,old)
    state,serialized,company,records=normalize_state(state,old['company_id'])
    prev=json.loads(old['state']); editors=json.loads(old['editors'])
    previous_records=record_map(prev)
    from .task_assignment import guard as task_guard
    task_guard(previous_records,records,server_task_id)
    from .write_access import enforce_state
    enforce_state(c,wid,user,prev,state,records,ledger_operation)
    from .entry_controls import validate_entry_controls, validate_record_authors
    validate_record_authors(previous_records, records)
    if role!='reviewer' and any(state[k]!=prev[k] for k in ['customFields','customForms','customModules','formulas']): raise HTTPException(403,'Configuration réservée au contrôleur.')
    from .customization_controls import validate_configuration
    validate_configuration(prev,state,previous_records,records)
    validate_record_scope(state,previous_records,records,company)
    from .accounting_ledger import validate_guard
    validate_guard(previous_records,records,ledger_operation)
    from .sage_intake import validate_receipts
    validate_receipts(previous_records,records,server_sage_batch_id)
    from .statement_builder import validate_receipts as validate_statement_receipts
    validate_statement_receipts(previous_records,records,server_statement_batch_id)
    from .accounting_reference import validate_receipts as validate_reference_receipts
    validate_reference_receipts(previous_records,records,server_reference_batch_id)
    from .closing_review import validate_receipts as validate_closing_receipts
    validate_closing_receipts(previous_records,records,server_closing_batch_id)
    from .sage_exchange import validate_receipts as validate_exchange_receipts
    validate_exchange_receipts(previous_records,records,server_exchange_batch_id)
    from .external_adapter import validate_receipts as validate_external_receipts
    validate_external_receipts(previous_records,records,server_external_batch_id)
    from .annual_close import validate_receipts as validate_annual_receipts
    validate_annual_receipts(previous_records,records,server_annual_batch_id)
    from .chart_import import validate_receipts as validate_chart_receipts
    validate_chart_receipts(previous_records,records,server_chart_batch_id)
    from .import_center import validate_receipts as validate_import_center_receipts
    validate_import_center_receipts(previous_records,records,server_import_center_batch_id)
    from .market_draft_store import guard as market_draft_guard
    market_draft_guard(previous_records,records,server_market_draft_id)
    from .budget_reconciliation_store import guard as budget_reconciliation_guard
    budget_reconciliation_guard(previous_records,records,server_budget_reconciliation_id)
    from .actual_allocation_store import guard as actual_allocation_guard
    actual_allocation_guard(previous_records,records,server_actual_allocation)
    from .project_forecast_store import guard as forecast_guard
    forecast_guard(previous_records,records,server_project_forecast_id)
    from .cash_forecast_store import guard as cash_forecast_guard
    cash_forecast_guard(previous_records,records,server_cash_forecast_id)
    from .account_code_policy import guard as account_code_policy_guard
    from .party_account_links import guard as party_link_guard
    party_link_guard(previous_records,records,company,server_party_account_link_id)
    account_code_policy_guard(previous_records,records,company,server_account_code_policy_id)
    validate_entry_controls(previous_records,records)
    from .reporting_controls import validate_reporting
    validate_reporting(previous_records,records,role)
    from .financial_server import validate_server_reports
    validate_server_reports(c,wid,previous_records,records,server_report_id)
    from .review_controls import validate_review
    validate_review(previous_records,records)
    changed=validate_transitions(prev,records,editors,role,user['id'],ledger_operation)
    from .workflow_builder import enforce as enforce_workflow
    workflow_at=int(time.time())
    enforce_workflow(c,wid,user,prev,records,at=workflow_at)
    if serialized==old['state']: return {'revision':old['revision'],'unchanged':True,'row_revisions':verified_revisions,'state':state}
    if old['revision']>=2147483646:raise HTTPException(409,'Limite de révisions atteinte.')
    revision=old['revision']+1
    res=c.execute(update(spaces).where(spaces.c.id==wid,spaces.c.revision==old['revision']).values(revision=revision,state=serialized,company_id=company,editors=dumps(editors)))
    if res.rowcount!=1: raise HTTPException(409,'Conflit de version : recharger le dossier.')
    index_changes(c,wid,previous_records,records,revision,user['id'],now=workflow_at,previous_revisions=verified_revisions)
    c.execute(insert(versions).values(workspace_id=wid,revision=revision,actor_id=user['id'],created=int(time.time()),state=serialized,summary=f'{changed} ligne(s) créée(s) ou modifiée(s); '+('configuration RC9 modifiée' if any(state[k]!=prev[k] for k in ('customFields','customForms','customModules','formulas')) else 'transaction registre')))
    from .pilot_repository import verify_head
    persisted=c.execute(select(spaces).where(spaces.c.id==wid)).mappings().one()
    if persisted['revision']!=revision or persisted['state']!=serialized or persisted['company_id']!=company or persisted['editors']!=dumps(editors):
        raise HTTPException(503,'Etat transactionnel incohérent : transaction annulée.')
    return {'revision':revision,'row_revisions':verify_head(c,persisted),'state':state}


class RecordChange(BaseModel):
    model_config = {'extra': 'forbid'}
    form_code:str=Field(min_length=1,max_length=200)
    expected_revision:StrictInt|None=Field(default=None,ge=0,le=2147483646)
    record:dict


class RecordBatch(BaseModel):
    model_config = {'extra': 'forbid'}
    base_revision:StrictInt=Field(ge=0,le=2147483646)
    changes:list[RecordChange]=Field(min_length=1,max_length=500)


def indexed_read(c,wid,user):
    # A lock also gives a consistent multi-statement read across both engines.
    # This is deliberately conservative: optimize and load-test before deployment.
    space,role=lock_workspace(c,wid,user)
    ensure_record_index(c,space)
    return space,role


@router.get('/workspaces/{wid}')
def get_workspace(wid: str,user=Depends(require_user)):
    with engine().begin() as c:
        row,role=indexed_read(c,wid,user)
        return {'id':wid,'label':row['label'],'revision':row['revision'],'role':role,'user_id':user['id'],'state':json.loads(row['state']),'row_revisions':row_revisions(c,wid)}


@router.get('/workspaces/{wid}/review-summary')
def saved_review_summary(wid: str,year_id: str=Query(min_length=1,max_length=128),period_id: str=Query(min_length=1,max_length=128),group_code: str=Query(default='',max_length=40),user=Depends(require_user)):
    from .review_controls import review_summary
    with engine().begin() as c:
        space,_=indexed_read(c,wid,user)
        return dict(revision=space['revision'],**review_summary(json.loads(space['state']),year_id,period_id,group_code))

@router.put('/workspaces/{wid}',dependencies=[Depends(write_guard)])
def save_workspace(wid: str,body: Save,request:Request,user=Depends(require_user)):
    with engine().begin() as c:
        old,role=lock_workspace(c,wid,user)
        lock_accounts(c,user['id'])
        live_session(c,request,user)
        if role not in ('editor','reviewer'): raise HTTPException(403,'Lecture seule.')
        if old['revision']!=body.revision: raise HTTPException(409,'Conflit de version : recharger le dossier avant de poursuivre.')
        result=commit_workspace(c,old,role,user,body.state)
        result.pop('state',None) # keep legacy response lightweight
        return result


@router.patch('/workspaces/{wid}/records',dependencies=[Depends(write_guard)])
def patch_records(wid:str,body:RecordBatch,request:Request,user=Depends(require_user)):
    with engine().begin() as c:
        old,role=lock_workspace(c,wid,user)
        lock_accounts(c,user['id'])
        live_session(c,request,user)
        if role not in ('editor','reviewer'):raise HTTPException(403,'Lecture seule.')
        indexed=ensure_record_index(c,old)
        if body.base_revision>old['revision']:raise HTTPException(409,'Version de départ inconnue.')
        state=json.loads(old['state']);current=record_map(state)
        if body.base_revision!=old['revision']:
            base=c.execute(select(versions.c.state).where(versions.c.workspace_id==wid,versions.c.revision==body.base_revision)).scalar_one_or_none()
            if base is None:raise HTTPException(409,'Version de départ inconnue.')
            base=json.loads(base)
            # Never silently rebase a batch across configuration, source import,
            # or accounting-context changes, even if its individual rows differ.
            if any(state[k]!=base[k] for k in ('imports','customForms','customFields','customModules','formulas','workflow')) or any(state['rows'].get(k,[])!=base['rows'].get(k,[]) for k in ('core.company','core.fiscal_year')):
                raise HTTPException(409,'Le contexte ou la configuration a changé : recharger le dossier.')
        catalog=json.loads((ROOT/'frontend'/'catalog.json').read_text(encoding='utf-8'))
        allowed={f['code'] for f in catalog['forms']}
        allowed.update(f.get('code') for f in state['customForms'] if isinstance(f,dict))
        seen=set(); conflicts=[]
        for change in body.changes:
            row=change.record;rid=row.get('id');code=change.form_code
            if not isinstance(rid,str) or not 1<=len(rid)<=128 or rid in seen:raise HTTPException(422,'Identifiant de ligne invalide ou dupliqué dans le lot.')
            seen.add(rid)
            if code not in allowed:raise HTTPException(422,'Formulaire inconnu.')
            if code in ('core.company','core.fiscal_year'):raise HTTPException(422,'Modifier le contexte par sauvegarde complète.')
            actual=indexed.get(rid)
            if actual!=change.expected_revision or (actual is not None and actual>body.base_revision):conflicts.append(rid)
            if rid in current and current[rid][0]!=code:raise HTTPException(422,'Type de ligne immuable.')
        if conflicts:
            raise HTTPException(409,{'message':'Conflit sur une ou plusieurs lignes. Aucun changement enregistré.','record_ids':conflicts,'current_revision':old['revision']})
        # All rows checked before changes. Cross-row checks and transitions run
        # on the merged latest state, not on the stale client snapshot.
        positions={}
        for change in body.changes:
            row=change.record;code=change.form_code;rid=row['id'];items=state['rows'].setdefault(code,[])
            if code not in positions:positions[code]={item['id']:i for i,item in enumerate(items)}
            index=positions[code].get(rid)
            if index is None:items.append(row)
            else:items[index]=row
        # The server record audit is authoritative; preserve older informative
        # client audit entries, add a server-generated summary for each change.
        from datetime import datetime,timezone
        stamp=datetime.now(timezone.utc).isoformat()
        for change in body.changes:
            r=change.record
            state['audit'].insert(0,dict(time=stamp,action='transaction serveur',target=change.form_code,id=r['id'],detail='Sauvegarde différentielle',company=r.get('company',''),year=r.get('year','')))
        return commit_workspace(c,old,role,user,state)


class GridFilter(BaseModel):
    model_config={'extra':'forbid'}
    field:str=Field(min_length=1,max_length=100)
    operator:str=Field(min_length=1,max_length=20)
    value:str|None=Field(None,max_length=500)


class GridQuery(BaseModel):
    model_config = {'extra': 'forbid'}
    form_code: str | None = Field(None, max_length=200)
    year_id: str | None = Field(None, max_length=128)
    status: str | None = Field(None, max_length=16)
    include_deleted: StrictBool = False
    offset: int = Field(0, ge=0, le=150000)
    limit: int = Field(30, ge=1, le=200)
    expected_workspace_revision: int | None = Field(None, ge=0, le=2147483646)
    field: str | None = Field(None, max_length=100)
    operator: str | None = Field(None, max_length=20)
    value: str | None = Field(None, max_length=500)
    sort_field: str | None = Field(None, max_length=100)
    descending: StrictBool = False
    details: StrictBool = False
    filters: list[GridFilter] = Field(default_factory=list,max_length=8)
    filter_mode: Literal['all','any']='all'


class GridPivot(BaseModel):
    model_config={'extra':'forbid'}
    form_code:str=Field(min_length=1,max_length=200)
    year_id:str|None=Field(None,max_length=128)
    status:str|None=Field(None,max_length=16)
    expected_workspace_revision:int=Field(ge=0,le=2147483646)
    row_field:str=Field(min_length=1,max_length=100)
    column_field:str|None=Field(None,max_length=100)
    measure:str|None=Field(None,max_length=100)
    metric:Literal['count','sum','min','max']='count'
    filters:list[GridFilter]=Field(default_factory=list,max_length=8)
    filter_mode:Literal['all','any']='all'
    confirm_comparable:StrictBool=False


@router.post('/workspaces/{wid}/records/pivot',dependencies=[Depends(write_guard)])
def pivot_records(wid:str,body:GridPivot,user=Depends(require_user)):
    from . import grid_query
    with engine().begin() as c:
        space,_=indexed_read(c,wid,user)
        if body.expected_workspace_revision!=space['revision']:
            raise HTTPException(409,'Le registre a changé : actualiser les critères.')
        state=json.loads(space['state'])
        fields=grid_query.form_fields(state,body.form_code)
        form=next(f for f in [*grid_query.catalog()['forms'],*state.get('customForms',[])] if f['code']==body.form_code)
        if form.get('company') and body.form_code not in PERMANENT_FORMS and not body.year_id:
            raise HTTPException(422,'Sélectionner un exercice pour ce formulaire périodique.')
        cond=[record_index.c.workspace_id==wid,record_index.c.form_code==body.form_code,record_index.c.deleted==False]
        if body.year_id:cond.append(record_index.c.fiscal_year_id==body.year_id)
        if body.status is not None:
            if body.status not in STAGES:raise HTTPException(422,'Statut inconnu.')
            cond.append(record_index.c.status==body.status)
        p=body.model_dump(exclude={'form_code','year_id','status','expected_workspace_revision'})
        return {'workspace_revision':space['revision'],**grid_query.pivot(c,record_index,cond,fields=fields,**p)}


class GridCompareSide(BaseModel):
    model_config={'extra':'forbid'}
    form_code:str=Field(min_length=1,max_length=200)
    status:Literal['draft','submitted','reviewed','approved']|None=None
    filters:list[GridFilter]=Field(default_factory=list,max_length=8)
    filter_mode:Literal['all','any']='all'


class GridCompareKey(BaseModel):
    model_config={'extra':'forbid'}
    left:str=Field(min_length=1,max_length=100)
    right:str=Field(min_length=1,max_length=100)


class GridCompare(BaseModel):
    model_config={'extra':'forbid'}
    left:GridCompareSide
    right:GridCompareSide
    keys:list[GridCompareKey]=Field(min_length=1,max_length=3)
    year_id:str|None=Field(None,max_length=128)
    left_measure:str|None=Field(None,max_length=100)
    right_measure:str|None=Field(None,max_length=100)
    left_currency:str|None=Field(None,max_length=100)
    right_currency:str|None=Field(None,max_length=100)
    tolerance:str=Field('0',max_length=61)
    confirm_comparable:StrictBool=False
    expected_workspace_revision:int=Field(ge=0,le=2147483646)
    status:str|None=Field(None,max_length=30)
    offset:int=Field(0,ge=0,le=60000)
    limit:int=Field(50,ge=1,le=100)


@router.post('/workspaces/{wid}/records/compare',dependencies=[Depends(write_guard)])
def compare_records(wid:str,body:GridCompare,request:Request,user=Depends(require_user)):
    from . import grid_query as g, grid_reconciliation as gr
    with engine().begin() as c:
        space,_=indexed_read(c,wid,user)
        lock_accounts(c,user['id']);live_session(c,request,user)
        if body.expected_workspace_revision!=space['revision']:
            raise HTTPException(409,'Le registre a change : actualiser les criteres.')
        if body.left.form_code==body.right.form_code:
            raise HTTPException(422,'Choisir deux formulaires distincts.')
        state=json.loads(space['state'])
        forms={f['code']:f for f in [*g.catalog()['forms'],*state.get('customForms',[])]}
        def side(q):
            f=forms.get(q.form_code)
            if not f or not f.get('company') or not space['company_id']:
                raise HTTPException(422,'Formulaire rattache a la societe obligatoire.')
            cond=[record_index.c.workspace_id==wid,record_index.c.company_id==space['company_id'],record_index.c.form_code==q.form_code,record_index.c.deleted==False]
            if q.form_code not in PERMANENT_FORMS:
                if not body.year_id or not any(r['id']==body.year_id and not r.get('deleted') and r.get('company')==space['company_id'] for r in state['rows'].get('core.fiscal_year',[])):
                    raise HTTPException(422,'Choisir un exercice actif de la societe.')
                cond.append(record_index.c.fiscal_year_id==body.year_id)
            # Permanent forms follow the existing UI scope: all active rows
            # of the company, including legacy rows carrying a year. Duplicate
            # keys across those rows remain ambiguous, never silently excluded.
            if q.status:cond.append(record_index.c.status==q.status)
            return cond,g.form_fields(state,q.form_code)
        lc,lf=side(body.left);rc,rf=side(body.right)
        p=body.model_dump(exclude={'left','right','year_id','expected_workspace_revision'})
        return {'workspace_revision':space['revision'],**gr.reconcile(c,record_index,lc,rc,left_fields=lf,right_fields=rf,left_filters=body.left.model_dump()['filters'],right_filters=body.right.model_dump()['filters'],left_mode=body.left.filter_mode,right_mode=body.right.filter_mode,**p)}


@router.get('/workspaces/{wid}/records')
def list_records(wid:str,form_code:str|None=None,year_id:str|None=None,status:str|None=None,include_deleted:bool=False,offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=200),expected_workspace_revision:int|None=Query(None,ge=0,le=2147483646),user=Depends(require_user)):
    return _records_page(wid,user,form_code=form_code,year_id=year_id,status=status,include_deleted=include_deleted,offset=offset,limit=limit,expected_workspace_revision=expected_workspace_revision)


@router.post('/workspaces/{wid}/records/query',dependencies=[Depends(write_guard)])
def query_records(wid: str, body: GridQuery, user=Depends(require_user)):
    # Read only: POST keeps financial filter values out of normal URL access logs.
    return _records_page(wid,user,**body.model_dump())


def _records_page(wid,user,*,form_code=None,year_id=None,status=None,include_deleted=False,offset=0,limit=30,expected_workspace_revision=None,field=None,operator=None,value=None,sort_field=None,descending=False,details=False,filters=None,filter_mode='all'):
    with engine().begin() as c:
        space,_=indexed_read(c,wid,user)
        if expected_workspace_revision is not None and expected_workspace_revision!=space['revision']:
            raise HTTPException(409,'Le registre a changé : actualiser la première page.')
        cond=[record_index.c.workspace_id==wid]
        if form_code is not None:cond.append(record_index.c.form_code==form_code)
        if year_id is not None:cond.append(record_index.c.fiscal_year_id==year_id)
        if status is not None:
            if status not in STAGES:raise HTTPException(422,'Statut inconnu.')
            cond.append(record_index.c.status==status)
        if not include_deleted:cond.append(record_index.c.deleted==False)
        from . import grid_query
        typed_query=any(x is not None for x in (field,operator,value,sort_field)) or descending or bool(filters)
        fields=None
        if typed_query or details:
            if not form_code:raise HTTPException(422,'Sélectionner un formulaire pour les colonnes détaillées, le filtre ou le tri.')
            state=json.loads(space['state'])
            fields=grid_query.form_fields(state,form_code)
        if descending and not sort_field:raise HTTPException(422,'Sélectionner une colonne de tri.')
        if typed_query:
            total,result=grid_query.select_page(c,record_index,cond,fields=fields,field=field,operator=operator,value=value,sort_field=sort_field,descending=descending,offset=offset,limit=limit,filters=filters,filter_mode=filter_mode)
        else:
            total=c.execute(select(func.count()).select_from(record_index).where(*cond)).scalar_one()
            result=c.execute(select(record_index).where(*cond).order_by(record_index.c.form_code,record_index.c.record_id).offset(offset).limit(limit)).mappings()
        page=[grid_query.serialize_record(r,fields if details else None) for r in result]
        if details and form_code == 'operations.party':
            # Only project the referenced code for this authorized page. Keep
            # the stored relation ID and all record fields byte-for-byte intact.
            from .modules.accounting.domain.account_codes import exact
            codes={a['id']:a['values']['code'] for a in state['rows'].get('accounting.account', [])
                   if a.get('company') == space['company_id'] and not a.get('year') and not a.get('deleted')
                   and exact(a['values'].get('code'), 10)}
            for item in page:
                aid=item['record']['values'].get('account_id')
                if isinstance(aid,str) and aid in codes:
                    item['collective_code']=codes[aid]
        return {'workspace_revision':space['revision'],'total':total,'offset':offset,'limit':limit,'records':page}


class GridRelated(BaseModel):
    model_config={'extra':'forbid'}
    record_id:str=Field(min_length=1,max_length=128)
    expected_workspace_revision:int=Field(ge=0,le=2147483646)


@router.post('/workspaces/{wid}/records/related',dependencies=[Depends(write_guard)])
def related_records(wid:str,body:GridRelated,user=Depends(require_user)):
    from . import grid_query
    with engine().begin() as c:
        space,_=indexed_read(c,wid,user)
        if body.expected_workspace_revision!=space['revision']:
            raise HTTPException(409,'Le registre a changé : actualiser les critères.')
        return {'workspace_revision':space['revision'],**grid_query.related(c,record_index,wid,body.record_id,json.loads(space['state']))}


@router.get('/workspaces/{wid}/records/{rid}/history')
def record_history(wid:str,rid:str,offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),user=Depends(require_user)):
    with engine().begin() as c:
        indexed_read(c,wid,user)
        if not c.execute(select(record_index.c.record_id).where(record_index.c.workspace_id==wid,record_index.c.record_id==rid)).scalar_one_or_none():raise HTTPException(404,'Ligne introuvable.')
        q=select(record_events,users.c.name.label('actor')).join(users,record_events.c.actor_id==users.c.id).where(record_events.c.workspace_id==wid,record_events.c.record_id==rid).order_by(record_events.c.revision.desc()).offset(offset).limit(limit)
        from .pilot_repository import read_revision
        page = c.execute(q).mappings().all()
        for event in page:
            read_revision(c, wid, event['revision'], [event])
        return [{'revision':r['revision'],'created':r['created'],'action':r['action'],'actor':r['actor'],'form_code':r['form_code'],'record':json.loads(r['payload'])} for r in page]


@router.get('/workspaces/{wid}/history')
def history(wid: str,user=Depends(require_user)):
    with engine().begin() as c:
        indexed_read(c,wid,user)
        q=select(versions.c.revision,versions.c.created,versions.c.summary,users.c.name.label('actor')).join(users,versions.c.actor_id==users.c.id).where(versions.c.workspace_id==wid).order_by(versions.c.revision.desc()).limit(100)
        return [dict(r) for r in c.execute(q).mappings()]

@router.get('/workspaces/{wid}/history/{revision}')
def historical_snapshot(wid: str,revision:int,user=Depends(require_user)):
    with engine().begin() as c:
        indexed_read(c,wid,user)
        from .pilot_repository import read_revision
        return {'revision':revision,'state':read_revision(c,wid,revision)}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Initialiser un administrateur local DIAVIFIN')
    parser.add_argument('command',choices=['init-admin']); parser.add_argument('--login',required=True);parser.add_argument('--name',required=True)
    args=parser.parse_args()
    from backend import collaboration as canonical
    with canonical.engine().connect() as c:
        if c.execute(select(canonical.users.c.id).where(canonical.users.c.admin==True).limit(1)).scalar(): raise SystemExit('Administrateur déjà configuré.')
    pw=getpass('Mot de passe (12 caractères minimum) : ')
    if pw!=getpass('Confirmer : '): raise SystemExit('Mots de passe différents.')
    canonical.create_account(args.login,args.name,pw,admin=True)
    print('Administrateur créé. Aucun mot de passe par défaut.')

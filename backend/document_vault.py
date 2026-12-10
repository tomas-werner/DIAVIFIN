"""RC2 local encrypted document vault. Blob + metadata + event in one DB transaction.
No automatic trust in an uploaded document. No inline rendering or automatic OCR.
"""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import hmac, json, os, re, secrets, time
from urllib.parse import quote, unquote
from uuid import uuid4
from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import (Boolean, Column, ForeignKey, ForeignKeyConstraint, Integer, LargeBinary, String, Table, Text, UniqueConstraint, func, select, insert, update)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from . import collaboration as c
from .archive_key import load_key
from .document_limits import DEFAULT_DOCUMENT_BYTES, MIB, deposit_limit

MAX_BYTES=DEFAULT_DOCUMENT_BYTES
MAX_TOTAL=250*1024*1024
MAX_DOCS=500
TYPES={'invoice','bank','financial','contract','other'}
SCOPES={'team','reviewers'}
router=APIRouter(prefix='/api/collab/workspaces')
documents=Table('pilot_vault_documents',c.meta,
    Column('workspace_id',ForeignKey(c.spaces.c.id),primary_key=True),
    Column('id',String(36),primary_key=True),Column('name',String(180),nullable=False),
    Column('category',String(24),nullable=False),Column('scope',String(16),nullable=False),
    Column('reference',String(180),nullable=False),Column('record_id',String(128),nullable=False),Column('year_id',String(128),nullable=False),
    Column('sha256',String(64),nullable=False),Column('size',Integer,nullable=False),
    Column('media_type',String(64),nullable=False),Column('key_id',String(64),nullable=False),
    Column('nonce',LargeBinary,nullable=False),Column('ciphertext',LargeBinary,nullable=False),
    Column('created',Integer,nullable=False),Column('actor_id',ForeignKey(c.users.c.id),nullable=False),
    Column('withdrawn',Boolean,nullable=False,default=False),
    UniqueConstraint('workspace_id','scope','sha256',name='uq_pilot_vault_hash'))
events=Table('pilot_vault_events',c.meta,
    Column('id',String(36),primary_key=True),Column('workspace_id',String(36),nullable=False),
    Column('document_id',String(36),nullable=False),Column('actor_id',ForeignKey(c.users.c.id),nullable=False),
    Column('created',Integer,nullable=False),Column('action',String(24),nullable=False),Column('reason',String(300),nullable=False),
    ForeignKeyConstraint(['workspace_id','document_id'],['pilot_vault_documents.workspace_id','pilot_vault_documents.id']))
# AAD binds immutable metadata and content to their exact document/dossier.
AAD_FIELDS=('workspace_id','id','name','category','scope','reference','record_id','year_id','sha256','size','media_type','key_id','created','actor_id')
PUBLIC_FIELDS=tuple(x for x in AAD_FIELDS if x!='key_id')+('withdrawn',)

def aad(row):return json.dumps([row[k] for k in AAD_FIELDS],ensure_ascii=False,separators=(',',':')).encode('utf-8')

def upload_limit():
    try:return deposit_limit()
    except ValueError as e:raise HTTPException(503,str(e)) from None


def size_error(limit):
    return HTTPException(413,f'{limit//MIB} Mio maximum par document.')


def get_key():
    try:return load_key()
    except ValueError as e:raise HTTPException(503,str(e)) from e

def decrypt(row,key):
    if not hmac.compare_digest(sha256(key).hexdigest(),row['key_id']):raise ValueError('Cle documentaire incorrecte.')
    try:data=AESGCM(key).decrypt(bytes(row['nonce']),bytes(row['ciphertext']),aad(row))
    except InvalidTag as e:raise ValueError('Authentification cryptographique du document echouee.') from e
    if len(data)!=row['size'] or not hmac.compare_digest(sha256(data).hexdigest(),row['sha256']):raise ValueError('Empreinte documentaire incoherente.')
    return data

def safe_name(name):
    name=(name or '').replace('\\','/').rsplit('/',1)[-1].strip()
    if not 1<=len(name)<=180 or any(ord(x)<32 or ord(x)==127 for x in name) or name in {'.','..'}:raise HTTPException(422,'Nom de fichier invalide.')
    return name

def detect_format(data,name):
    # Extension and signature match; this is NOT antivirus scanning.
    ext=Path(name).suffix.lower()
    if ext=='.pdf' and data.startswith(b'%PDF-'):return 'application/pdf'
    if ext=='.png' and data.startswith(b'\x89PNG\r\n\x1a\n'):return 'image/png'
    if ext in {'.jpg','.jpeg'} and data.startswith(b'\xff\xd8\xff'):return 'image/jpeg'
    if ext in {'.tif','.tiff'} and data[:4] in {b'II*\x00',b'MM\x00*'}:return 'image/tiff'
    raise HTTPException(415,'Formats admis : PDF, PNG, JPEG, TIFF (signature et extension concordantes).')

def event(conn,wid,did,user,action,reason=''):
    conn.execute(insert(events).values(id=str(uuid4()),workspace_id=wid,document_id=did,actor_id=user['id'],created=int(time.time()),action=action,reason=reason))

def visible(role):return documents.c.scope.in_(SCOPES if role=='reviewer' else ['team'])

def find(conn,wid,did,role,include_withdrawn=False):
    q=select(documents).where(documents.c.workspace_id==wid,documents.c.id==did,visible(role))
    if not include_withdrawn:q=q.where(documents.c.withdrawn==False)
    r=conn.execute(q).mappings().first()
    if not r:raise HTTPException(404,'Document indisponible.')
    return r

def public(row):return {k:row[k] for k in PUBLIC_FIELDS}

def store_document(conn,space,role,user,data,name,category,scope,reference,year_id,record_id,media,did=None):
    """Caller holds the workspace lock and transaction; media already validated.
    Never contacts the cloud before the database transaction is committed.
    """
    wid=space['id']
    if not 1<=len(media)<=64:
        raise HTTPException(422,'Type documentaire hors limite SQL.')
    if role not in ('editor','reviewer') or (scope=='reviewers' and role!='reviewer'):
        raise HTTPException(403,'Droit de depot insuffisant.')
    from .write_access import enforce_special
    enforce_special(conn,wid,user,'vault_deposit')
    limit=upload_limit()
    if not data:raise HTTPException(422,'Fichier vide.')
    if len(data)>limit:raise size_error(limit)
    key=get_key();digest=sha256(data).hexdigest();did=did or str(uuid4());nonce=secrets.token_bytes(12)
    state=json.loads(space['state'])
    if year_id and not any(r['id']==year_id and not r.get('deleted') and r.get('company')==space['company_id'] for r in state['rows'].get('core.fiscal_year',[])):
        raise HTTPException(422,'Exercice hors dossier.')
    if record_id:
        linked=c.record_map(state).get(record_id)
        if not linked or linked[1].get('deleted') or linked[1].get('company')!=space['company_id'] or (year_id and linked[1].get('year')!=year_id):
            raise HTTPException(422,'Enregistrement lie hors dossier, hors exercice ou supprime.')
    count,total=conn.execute(select(func.count(),func.coalesce(func.sum(documents.c.size),0)).where(documents.c.workspace_id==wid)).one()
    if count>=MAX_DOCS or total+len(data)>MAX_TOTAL:
        raise HTTPException(413,'Quota du coffre atteint (500 documents / 250 Mio).')
    keys=set(conn.execute(select(documents.c.key_id).distinct()).scalars())
    key_id=sha256(key).hexdigest()
    if keys and keys!={key_id}:
        raise HTTPException(503,'La cle ne correspond pas au coffre existant.')
    existing=conn.execute(select(documents.c.id).where(documents.c.workspace_id==wid,documents.c.scope==scope,documents.c.sha256==digest)).scalar_one_or_none()
    if existing:
        raise HTTPException(409,'Depot refuse : doublon ou document non disponible.')
    row=dict(workspace_id=wid,id=did,name=safe_name(name),category=category,scope=scope,reference=reference.strip(),record_id=record_id,year_id=year_id,sha256=digest,size=len(data),media_type=media,key_id=key_id,created=int(time.time()),actor_id=user['id'],withdrawn=False)
    ciphertext=AESGCM(key).encrypt(nonce,data,aad(row))
    conn.execute(insert(documents).values(**row,nonce=nonce,ciphertext=ciphertext));event(conn,wid,did,user,'deposit')
    return row,nonce,ciphertext

@router.get('/{wid}/vault')
def listing(wid:str,offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=100),include_withdrawn:bool=False,user=Depends(c.require_user)):
    with c.engine().connect() as conn:
        space,role=c.access(conn,wid,user)
        q=select(*(documents.c[k] for k in PUBLIC_FIELDS)).where(documents.c.workspace_id==wid,visible(role))
        if not (include_withdrawn and role=='reviewer'):q=q.where(documents.c.withdrawn==False)
        total=conn.execute(select(func.count()).select_from(q.subquery())).scalar_one()
        rows=[dict(x) for x in conn.execute(q.order_by(documents.c.created.desc(),documents.c.id).offset(offset).limit(limit)).mappings()]
        keys=set(conn.execute(select(documents.c.key_id).distinct()).scalars())
        state=json.loads(space['state'])
        years=[{'id':r['id'],'label':str(r['values'].get('label') or r['id'])} for r in state['rows'].get('core.fiscal_year',[]) if not r.get('deleted') and r.get('company')==space['company_id']]
    try:key=load_key();ready=not keys or keys=={sha256(key).hexdigest()}
    except ValueError:ready=False
    return {'workspace':space['label'],'role':role,'key_ready':ready,'total':total,'rows':rows,'years':years,'max_document_bytes':upload_limit()}

@router.post('/{wid}/vault',dependencies=[Depends(c.write_guard)],status_code=201)
async def upload(wid:str,request:Request,user=Depends(c.require_user)):
    # Raw body avoids multipart spooling of a plaintext document to a temp file.
    with c.engine().connect() as conn:
        _,role=c.access(conn,wid,user)
        if role=='viewer':raise HTTPException(403,'Droit de depot insuffisant.')
    if request.headers.get('content-type','').split(';',1)[0].lower()!='application/octet-stream':raise HTTPException(415,'Utiliser application/octet-stream.')
    meta=request.headers.get('X-DIAVIFIN-Metadata','')
    if not meta or len(meta)>8192:raise HTTPException(422,'Metadonnees invalides.')
    try:fields=json.loads(unquote(meta,errors='strict'))
    except (ValueError,UnicodeError,RecursionError):raise HTTPException(422,'Metadonnees invalides.')
    if not isinstance(fields,dict) or not all(isinstance(v,str) for v in fields.values()) or set(fields)-{'name','category','scope','reference','year_id','record_id'}:raise HTTPException(422,'Metadonnees invalides.')
    name=safe_name(fields.get('name',''));category=fields.get('category','other');scope=fields.get('scope','team');reference=fields.get('reference','');year_id=fields.get('year_id','');record_id=fields.get('record_id','')
    if category not in TYPES or scope not in SCOPES or len(reference)>180 or len(year_id)>128 or len(record_id)>128:raise HTTPException(422,'Metadonnees invalides.')
    if scope=='reviewers' and role!='reviewer':raise HTTPException(403,'Droit de depot insuffisant.')
    # Bounded streaming, even without a Content-Length header.
    limit=upload_limit()
    raw=bytearray()
    async for chunk in request.stream():
        if len(raw)+len(chunk)>limit:raise size_error(limit)
        raw.extend(chunk)
    if not raw:raise HTTPException(422,'Fichier vide.')
    data=bytes(raw)
    media=detect_format(data,name)
    with c.engine().begin() as conn:
        space,role=c.lock_workspace(conn,wid,user)
        row,nonce,ciphertext=store_document(conn,space,role,user,data,name,category,scope,reference,year_id,record_id,media)
    # SQL already committed. A failed external copy must not roll back or obscure the deposit.
    from starlette.concurrency import run_in_threadpool
    from .cloudinary_storage import mirror_document
    mirror_status=await run_in_threadpool(mirror_document,nonce,ciphertext)
    return {**public(row),'cloud_mirror':mirror_status}

@router.get('/{wid}/vault/{did}/download')
def download(wid:str,did:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        _,role=c.lock_workspace(conn,wid,user);r=find(conn,wid,did,role)
        try:data=decrypt(r,get_key())
        except ValueError as e:raise HTTPException(409,'Integrite du document non verifiee.') from e
        event(conn,wid,did,user,'download')
    return Response(data,media_type='application/octet-stream',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(r['name'],safe=''),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

@router.post('/{wid}/vault/{did}/withdraw',dependencies=[Depends(c.write_guard)])
def withdraw(wid:str,did:str,reason:str=Form(...,min_length=3,max_length=300),user=Depends(c.require_user)):
    if not reason.strip() or len(reason.strip())<3:raise HTTPException(422,'Motif obligatoire.')
    with c.engine().begin() as conn:
        _,role=c.lock_workspace(conn,wid,user)
        if role!='reviewer':raise HTTPException(403,'Controleur requis.')
        from .write_access import enforce_special
        enforce_special(conn,wid,user,'vault_withdraw')
        r=find(conn,wid,did,role);conn.execute(update(documents).where(documents.c.workspace_id==wid,documents.c.id==did).values(withdrawn=True));event(conn,wid,did,user,'withdraw',reason.strip())
    return {'ok':True}

@router.get('/{wid}/vault/{did}/history')
def history(wid:str,did:str,offset:int=Query(0,ge=0),user=Depends(c.require_user)):
    with c.engine().connect() as conn:
        _,role=c.access(conn,wid,user)
        if role!='reviewer':raise HTTPException(403,'Controleur requis.')
        find(conn,wid,did,role,True)
        q=select(events.c.created,events.c.action,events.c.reason,c.users.c.name.label('actor')).join(c.users,events.c.actor_id==c.users.c.id).where(events.c.workspace_id==wid,events.c.document_id==did).order_by(events.c.created.desc(),events.c.id).offset(offset).limit(100)
        return [dict(r) for r in conn.execute(q).mappings()]

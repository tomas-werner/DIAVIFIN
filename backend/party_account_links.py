"""Additive, documented tier-to-general-account configuration.

The main account_id remains the default. Extra links are immutable server
records. No inferred links, automatic postings or native Sage transfer.
"""
from collections import defaultdict
import json
from typing import Annotated,Literal
from fastapi import APIRouter,Depends,Request,Response
from pydantic import Field,StrictInt,StrictStr
from . import collaboration as c,accounting_ledger as l,budget_builder as b
from . import statement_builder as sb

FORM='technical.party_account_link'
FAMILY='02'
ENGINE='diavifin.party-account-link.v1'
PARTY='operations.party'
ROLES={'customer_receivable':('3421','customer'),
       'supplier_payable':('4411','supplier'),
       'customer_advance':('4421','customer'),
       'supplier_advance':('3411','supplier')}
FIELDS={'engine','party_id','account_id','party_code','account_code','purpose',
        'source_reference','author_id','source_revision','digest'}
router=APIRouter(prefix='/api/collab',tags=['party-account-links'])

class Selection(b.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    party_id:b.ID
    account_id:b.ID
    purpose:Literal['customer_receivable','supplier_payable','customer_advance','supplier_advance']
    source_reference:Annotated[StrictStr,Field(min_length=1,max_length=500)]

class Apply(Selection):
    preview_digest:Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]

def check_pair(records,cid,pid,aid,purpose):
    p=l.row(PARTY,records,pid,cid);a=l.row(l.ACCOUNT,records,aid,cid)
    prefix,role=ROLES[purpose];code=l.val(a,'code');aux=l.val(p,'code')
    if (p.get('year') not in ('',None) or a.get('year') not in ('',None)
        or not l.text(aux,80) or not isinstance(code,str) or not code.startswith(prefix)
        or not l.truth(l.val(a,'active')) or not l.truth(l.val(p,'is_'+role))
        or l.val(a,'auxiliary_type') not in (None,'',role) or l.val(p,'account_id')==aid):
        b.fail('Rattachement supplementaire incompatible ou deja principal.')
    if any(form==l.ACCOUNT and l.active(r) and r.get('company')==cid and r['id']!=aid and
           (l.val(r,'parent_id')==aid or isinstance(l.val(r,'code'),str) and
            l.val(r,'code').startswith(code) and len(l.val(r,'code'))>len(code))
           for form,r in records.values()):
        b.fail('Compte de regroupement non imputable.')
    return p,a

def seal(v):return sb.digest({k:x for k,x in v.items() if k!='digest'})

def links(records,cid):
    found=defaultdict(dict)
    for form,r in records.values():
        if form!=FORM:continue
        v=r['values']
        if (set(v)!=FIELDS or v['engine']!=ENGINE or r.get('company')!=cid or not cid
            or r.get('year') not in ('',None) or r.get('deleted') or r.get('status')!='draft'
            or r.get('version')!=1 or not isinstance(v['party_id'],str)
            or not isinstance(v['account_id'],str) or not isinstance(v['purpose'],str)
            or v['purpose'] not in ROLES or not l.text(v['source_reference'],500)
            or not l.text(v['author_id'],128) or type(v['source_revision']) is not int
            or v['source_revision']<0 or v['digest']!=seal(v)):
            b.fail('Rattachement technique incoherent.',503)
        p,a=check_pair(records,cid,v['party_id'],v['account_id'],v['purpose'])
        if l.val(p,'code')!=v['party_code'] or l.val(a,'code')!=v['account_code']:
            b.fail('Identite du rattachement verrouillee.',409)
        if v['account_id'] in found[v['party_id']]:b.fail('Rattachement duplique.',409)
        found[v['party_id']][v['account_id']]=r
    return dict(found)

def guard(previous,records,cid,authorized=None):
    old={rid:r for rid,(code,r) in previous.items() if code==FORM}
    new={rid:r for rid,(code,r) in records.items() if code==FORM}
    if any(new.get(rid)!=r for rid,r in old.items()):
        b.fail('Rattachement historique immuable : migration explicite requise.',409)
    if set(new)-set(old)!=({authorized} if authorized else set()):
        b.fail('Rattachements reserves au service de configuration.',403)
    if authorized and {rid:pair for rid,pair in records.items() if rid!=authorized}!=previous:
        b.fail('Creation du rattachement dans une transaction separee.',409)
    if new:links(records,cid)

def allowed_ids(records,cid,party):
    return {l.val(party,'account_id'),*links(records,cid).get(party['id'],{})}

def propose(records,cid,body,actor):
    p,a=check_pair(records,cid,body.party_id,body.account_id,body.purpose)
    if body.account_id in links(records,cid).get(body.party_id,{}):
        b.fail('Rattachement deja enregistre.',409)
    if not l.text(body.source_reference,500):b.fail('Source documentee obligatoire.')
    v=dict(engine=ENGINE,party_id=p['id'],account_id=a['id'],party_code=l.val(p,'code'),
           account_code=l.val(a,'code'),purpose=body.purpose,source_reference=body.source_reference,
           author_id=actor,source_revision=body.revision)
    v['digest']=seal(v)
    return v

@router.get('/workspaces/{wid}/party-account-links')
def options(wid:str,response:Response,user=Depends(c.require_user)):
    from .account_code_policy import allowed,current
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(sp['state']));cid=sp['company_id']
        extra=links(rec,cid)
        parties=[dict(id=r['id'],code=l.val(r,'code'),name=l.val(r,'legal_name'),default_account_id=l.val(r,'account_id'))
                 for form,r in rec.values() if form==PARTY and l.active(r) and r.get('company')==cid]
        accounts=[dict(id=r['id'],code=l.val(r,'code'),name=l.val(r,'name'))
                  for form,r in rec.values() if form==l.ACCOUNT and l.active(r) and r.get('company')==cid and l.truth(l.val(r,'active'))]
        response.headers['Cache-Control']='no-store'
        return dict(revision=sp['revision'],label=sp['label'],can_configure=allowed(conn,wid,user,role),
            policy_active=current(rec,cid) is not None,parties=parties,accounts=accounts,
            links=[dict(id=r['id'],**r['values']) for d in extra.values() for r in d.values()],
            purposes=list(ROLES),production_authorized=False)

def locked(conn,wid,body,request,user):
    from .account_code_policy import allowed
    sp,role,state=b._space(conn,wid,user,request,body.revision)
    c.live_session(conn,request,user,admin=True)
    if not allowed(conn,wid,user,role):b.fail('Configuration administrateur requise.',403)
    c.ensure_record_index(conn,sp)
    return sp,role,state

@router.post('/workspaces/{wid}/party-account-links/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Selection,request:Request,user=Depends(c.require_admin)):
    with c.engine().begin() as conn:
        sp,role,state=locked(conn,wid,body,request,user)
        return propose(c.record_map(state),sp['company_id'],body,user['id'])

@router.post('/workspaces/{wid}/party-account-links/create',dependencies=[Depends(c.write_guard)])
def create(wid:str,body:Apply,request:Request,user=Depends(c.require_admin)):
    from .account_code_policy import current,assert_compatible
    with c.engine().begin() as conn:
        sp,role,state=locked(conn,wid,body,request,user);rec=c.record_map(state);cid=sp['company_id']
        v=propose(rec,cid,body,user['id'])
        if v['digest']!=body.preview_digest:b.fail('Apercu obsolete.',409)
        r=l.mk(cid,'',v);state['rows'].setdefault(FORM,[]).append(r)
        p=current(rec,cid)
        if p:assert_compatible(c.record_map(state),cid,p['values']['general_length'],p['values']['party_length'])
        result=c.commit_workspace(conn,sp,role,user,state,server_party_account_link_id=r['id'])
        c.admin_event(conn,user['id'],'party_account_link_create',wid+':'+v['digest'])
        return dict(id=r['id'],revision=result['revision'],link=v,production_authorized=False)

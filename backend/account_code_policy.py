"""Opt-in company code policy on the pilot authoritative transaction.

No renumbering, padding, native Sage certification or normalized SQL activation.
"""
from collections import Counter
import json,re
from typing import Annotated
from fastapi import APIRouter,Depends,Request,Response
from pydantic import Field,StrictInt,StrictStr,StrictBool
from . import collaboration as c,accounting_ledger as l,budget_builder as b
from . import statement_builder as sb,write_access as wa
from .modules.accounting.domain.account_codes import digits, exact

FORM='technical.account_code_policy'
FAMILY='02'
ENGINE='diavifin.account-code-policy.pilot.v1'
ACCOUNT=l.ACCOUNT
PARTY='operations.party'
FIELDS={'engine','general_length','party_length','source_reference','author_id','source_revision','preview_digest','receipt_digest'}
router=APIRouter(prefix='/api/collab',tags=['account-code-policy'])

class Selection(b.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    general_length:StrictInt=Field(default=10,ge=4,le=16)
    party_length:StrictInt=Field(default=10,ge=1,le=80)
    source_reference:Annotated[StrictStr,Field(min_length=1,max_length=500)]

class Activate(Selection):
    preview_digest:Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]
    confirm:StrictBool

def seal(v):
    return sb.digest({k:x for k,x in v.items() if k!='receipt_digest'})

def current(records,cid):
    rows=[r for code,r in records.values() if code==FORM]
    if not rows:return None
    if len(rows)!=1:b.fail('Politique de numerotation multiple.',503)
    r=rows[0];v=r['values']
    if (set(v)!=FIELDS or v['engine']!=ENGINE or not cid or r.get('company')!=cid
        or r.get('year') not in ('',None) or r.get('deleted') or r['status']!='draft'
        or type(r.get('version')) is not int or r['version']!=1
        or type(v['general_length']) is not int or not 4<=v['general_length']<=16
        or type(v['party_length']) is not int or not 1<=v['party_length']<=80
        or not l.text(v['source_reference'],500) or not l.text(v['author_id'],128)
        or type(v['source_revision']) is not int or v['source_revision']<0
        or not isinstance(v['preview_digest'],str) or not re.fullmatch('[a-f0-9]{64}',v['preview_digest'])
        or v['receipt_digest']!=seal(v)):
        b.fail('Politique de numerotation incoherente.',503)
    return r

def collective_role(account, cid):
    """Use the existing CGNC mapping. Never choose an account for the user."""
    from .party_account_links import ROLES
    code = l.val(account, 'code')
    if (not cid or account.get('company') != cid or account.get('year') not in ('', None)
            or not l.active(account) or not l.truth(l.val(account, 'active')) or not exact(code, 10)):
        return None
    for prefix, role in ROLES.values():
        if code.startswith(prefix) and l.val(account, 'auxiliary_type') in (None, '', role):
            return role
    return None


def inspect(records,cid,g,t):
    accounts={};parties={};counts=Counter();lengths=Counter();issues=[]
    def issue(form,r,why):
        counts[why]+=1
        if len(issues)<200:
            v=l.val(r,'code')
            issues.append(dict(form=form,record_id=r['id'],code=v if isinstance(v,str) and len(v)<=80 else None,reason=why))
    for code,r in sorted(records.values(),key=lambda x:(x[0],x[1]['id'])):
        if code not in (ACCOUNT,PARTY) or not l.active(r):continue
        if r.get('company')!=cid or not cid:
            issue(code,r,'outside_company');continue
        (accounts if code==ACCOUNT else parties)[r['id']]=r
        if r.get('year') not in ('',None):issue(code,r,'nonpermanent_reference')
    valid={rid:l.val(r,'code') for rid,r in accounts.items() if digits(l.val(r,'code'),16)}
    codes=sorted(set(valid.values()))
    prefixes={a for a,z in zip(codes,codes[1:]) if z.startswith(a)}
    groups={rid for rid,code in valid.items() if code in prefixes}
    # A numeric prefix is non-postable under the ledger rules, but this
    # alone must never turn a mistyped short posting account into a valid
    # grouping. Require an explicit valid child-to-parent relation.
    explicit_groups=set()
    for rid,child in accounts.items():
        pid=l.val(child,'parent_id')
        if isinstance(pid,str) and pid in valid and rid in valid:
            parent,leaf=valid[pid],valid[rid]
            if len(parent)<len(leaf) and leaf.startswith(parent):
                explicit_groups.add(pid)
    duplicates=Counter(valid.values())
    for rid,r in accounts.items():
        v=l.val(r,'code');group=rid in groups
        lengths[('general_group' if group else 'general_leaf',len(v) if isinstance(v,str) else None)]+=1
        if rid not in valid:
            issue(ACCOUNT,r,'general_non_ascii_or_non_text')
        else:
            if duplicates[v]>1:issue(ACCOUNT,r,'general_duplicate')
            if group and rid not in explicit_groups:issue(ACCOUNT,r,'group_without_explicit_child')
            if group and len(v)>=g or not group and len(v)!=g:
                issue(ACCOUNT,r,'general_group_length' if group else 'general_leaf_length')
            if v[0] not in '12345678' or l.val(r,'account_class') not in (None,'',v[0]):
                issue(ACCOUNT,r,'general_class_incompatible')
        pid=l.val(r,'parent_id')
        if pid not in (None,''):
            parent=valid.get(pid) if isinstance(pid,str) else None
            if rid not in valid or not parent or len(parent)>=len(valid[rid]) or not valid[rid].startswith(parent):
                issue(ACCOUNT,r,'invalid_parent_prefix')
    duplicates=Counter(l.val(r,'code') for r in parties.values() if digits(l.val(r,'code')))
    by_party={l.val(r,'code'):r for r in parties.values()
              if exact(l.val(r,'code'),t) and duplicates[l.val(r,'code')]==1}
    for rid,r in parties.items():
        v=l.val(r,'code');lengths[('party',len(v) if isinstance(v,str) else None)]+=1
        if not exact(v,t):issue(PARTY,r,'party_code_format')
        if digits(v) and duplicates[v]>1:issue(PARTY,r,'party_duplicate')
        aid=l.val(r,'account_id');a=accounts.get(aid) if isinstance(aid,str) else None
        if not a or aid in groups or not exact(l.val(a,'code'),g) or not l.truth(l.val(a,'active')):
            issue(PARTY,r,'party_collective_account_invalid')
        else:
            role = collective_role(a, cid) if g == t == 10 else l.val(a, 'auxiliary_type')
            if g == t == 10 and not role:
                issue(PARTY,r,'party_collective_account_invalid')
            elif role in ('customer','supplier') and not l.truth(l.val(r, 'is_' + role)):
                issue(PARTY,r,'party_role_incompatible')
    from .party_account_links import links
    extra=links(records,cid)
    for pid,items in extra.items():
        for aid in items:
            a=accounts.get(aid)
            if not a or aid in groups or not exact(l.val(a,'code'),g):
                issue(PARTY,parties[pid],'party_collective_account_invalid')
    postings=0
    for form,r in sorted(records.values(),key=lambda x:(x[0],x[1]['id'])):
        if form!=l.LINE or not l.active(r):continue
        postings+=1
        aid=l.val(r,'account_id');a=accounts.get(aid) if isinstance(aid,str) else None
        if r.get('company')!=cid or not a or aid in groups or not exact(l.val(a,'code'),g):
            issue(l.LINE,r,'journal_account_not_leaf')
            continue
        # No deduction from a general account, label or document number.
        aux=l.val(r,'auxiliary_code')
        if aux in (None,''):
            if l.val(a,'auxiliary_type') in ('customer','supplier'):
                issue(l.LINE,r,'journal_auxiliary_required')
            continue
        if not exact(aux,t):
            issue(l.LINE,r,'journal_auxiliary_format')
            continue
        party=by_party.get(aux)
        if not party:
            issue(l.LINE,r,'journal_auxiliary_unknown')
        elif l.val(party,'account_id')!=aid and aid not in extra.get(party['id'],{}):
            issue(l.LINE,r,'journal_auxiliary_account_mismatch')
    return dict(general_count=len(accounts),group_count=len(groups),leaf_count=len(accounts)-len(groups),
        party_count=len(parties),journal_line_count=postings,issue_count=sum(counts.values()),
        issues_by_reason=dict(sorted(counts.items())),issues=issues,
        lengths=[dict(kind=k,length=n,count=v) for (k,n),v in sorted(lengths.items(),key=lambda x:(x[0][0],-1 if x[0][1] is None else x[0][1]))],
        compatible=not counts)

def assert_compatible(records,cid,g,t):
    d=inspect(records,cid,g,t)
    if not d['compatible']:
        b.fail('Numerotation incompatible : '+', '.join(d['issues_by_reason'])+'. Consulter le diagnostic.')

def guard(previous,records,cid,authorized=None):
    old={rid:r for rid,(code,r) in previous.items() if code==FORM}
    new={rid:r for rid,(code,r) in records.items() if code==FORM}
    if any(new.get(rid)!=r for rid,r in old.items()):
        b.fail('Politique de numerotation immuable ; migration explicite requise.',409)
    if set(new)-set(old)!=({authorized} if authorized else set()):
        b.fail('Politique reservee au service administrateur.',403)
    p=current(records,cid)
    if not p:return
    if authorized:
        if old or {rid:pair for rid,pair in records.items() if rid!=authorized}!=previous:
            b.fail('Activation separee sans autre modification.',409)
    else:
        changed=False
        for rid in previous.keys()|records.keys():
            prior=previous.get(rid);now=records.get(rid)
            if prior==now:continue
            if not any(x and x[0] in (ACCOUNT,PARTY,l.LINE) for x in (prior,now)):continue
            changed=True
            if prior and now and prior[0] in (ACCOUNT,PARTY) and l.val(prior[1],'code')!=l.val(now[1],'code'):
                b.fail('Code historique immuable : reprise explicite requise.',409)
            if (prior and now and prior[0] == PARTY and p['values']['general_length'] == p['values']['party_length'] == 10
                    and l.val(prior[1], 'account_id') != l.val(now[1], 'account_id')):
                b.fail('Compte principal du tiers immuable. Utiliser le service de rattachement complémentaire.',409)
        if not changed:return
    v=p['values'];assert_compatible(records,cid,v['general_length'],v['party_length'])

def check_import_preview(records,cid,rows):
    p=current(records,cid)
    if not p:return
    proposed=dict(records);n=0
    for item in rows:
        if item['action']!='create' or item['form'] not in (ACCOUNT,PARTY):continue
        while True:
            n+=1;rid='account-policy-preview-'+str(n)
            if rid not in proposed:break
        proposed[rid]=(item['form'],dict(id=rid,company=cid,year='',status='draft',values=item['values']))
    if n:assert_compatible(proposed,cid,p['values']['general_length'],p['values']['party_length'])

def allowed(conn,wid,user,role):
    if not user.get('admin') or role!='reviewer':return False
    p=wa.get_policy(conn,wid,user['id'])
    return p is None or 'configuration' in p['special'] and 'create' in p['families'].get(FAMILY,[])

def diagnostic(conn,wid,sp,role,state,body,user):
    cid=sp['company_id']
    if not cid or not l.text(body.source_reference,500):b.fail('Societe et source documentee requises.')
    records=c.record_map(state);p=current(records,cid)
    if p and (body.general_length!=p['values']['general_length'] or body.party_length!=p['values']['party_length']):
        b.fail('Longueurs deja configurees : migration explicite requise.',409)
    d=inspect(records,cid,body.general_length,body.party_length)
    result=dict(engine=ENGINE,revision=sp['revision'],company_id=cid,
        general_length=body.general_length,party_length=body.party_length,source_reference=body.source_reference,
        policy=p['values'] if p else None,diagnostic=d,legacy_import_count=len(state.get('imports',[])),
        can_activate=not p and d['compatible'] and allowed(conn,wid,user,role),
        native_sage_roundtrip_verified=False,normalized_sql_policy_active=False,production_authorized=False)
    result['digest']=sb.digest(result)
    return result

@router.get('/workspaces/{wid}/account-code-policy')
def options(wid:str,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user)
        p=current(c.record_map(json.loads(sp['state'])),sp['company_id'])
        response.headers['Cache-Control']='no-store'
        return dict(revision=sp['revision'],label=sp['label'],company_id=sp['company_id'],role=role,
            policy=p['values'] if p else None,general_length=p['values']['general_length'] if p else 10,
            party_length=p['values']['party_length'] if p else 10,
            admin_can_configure=allowed(conn,wid,user,role),production_authorized=False)

@router.post('/workspaces/{wid}/account-code-policy/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        response.headers['Cache-Control']='no-store'
        return diagnostic(conn,wid,sp,role,state,body,user)

@router.post('/workspaces/{wid}/account-code-policy/activate',dependencies=[Depends(c.write_guard)])
def activate(wid:str,body:Activate,request:Request,response:Response,user=Depends(c.require_admin)):
    if not body.confirm:b.fail('Confirmation explicite obligatoire.')
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision)
        c.live_session(conn,request,user,admin=True)
        if not allowed(conn,wid,user,role):b.fail('Droits administration et configuration requis.',403)
        c.ensure_record_index(conn,sp)
        d=diagnostic(conn,wid,sp,role,state,body,user)
        if d['digest']!=body.preview_digest:b.fail('Diagnostic obsolete.',409)
        if not d['can_activate']:b.fail('Politique deja active ou diagnostic incompatible.',409)
        v=dict(engine=ENGINE,general_length=body.general_length,party_length=body.party_length,
            source_reference=body.source_reference,author_id=user['id'],source_revision=body.revision,
            preview_digest=d['digest'])
        v['receipt_digest']=seal(v)
        row=l.mk(sp['company_id'],'',v);state['rows'].setdefault(FORM,[]).append(row)
        result=c.commit_workspace(conn,sp,role,user,state,server_account_code_policy_id=row['id'])
        c.admin_event(conn,user['id'],'account_code_policy_activate',wid+':'+v['receipt_digest'])
        response.headers['Cache-Control']='no-store'
        return dict(revision=result['revision'],policy=v,production_authorized=False)

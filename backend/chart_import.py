"""RC31.3 controlled additive CGNC-family chart import; no official chart supplied.
Existing accounts are never overwritten. The receipt is historical, not a certificate.
"""
from collections import defaultdict
from typing import Literal
import csv,io,re,json
from fastapi import APIRouter,Depends, Request as HttpRequest
from pydantic import Field,StrictInt
from . import collaboration as c, accounting_ledger as l, accounting_reference as ref
from .statement_builder import digest
from .write_access import enforce_special
router=APIRouter(prefix='/api/collab',tags=['chart-import'])
TARGET='accounting.chart_import.rc313'; ENGINE='diavifin.chart-import.rc313.v1'; BATCH='imports.batch'
HEADER=['code','name','nature','expected_side','parent_code']
NATURES={'asset','liability','equity','expense','income','other'}
SIDES={'debit','credit','mixed'}
class Preview(l.StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646)
    profile_id:str=Field(min_length=1,max_length=128)
    source_reference:str=Field(min_length=1,max_length=500)
    csv_text:str=Field(min_length=1,max_length=500000)
    confirm_documented:bool=False
class Commit(Preview):
    preview_sha256:str=Field(pattern='^[a-f0-9]{64}$')

def parse(raw):
    try:
        f=csv.reader(io.StringIO(raw.lstrip('\ufeff'),newline=''),delimiter=';',strict=True)
        if next(f,None)!=HEADER:l.fail('Entete CSV exacte requise : '+ ';'.join(HEADER))
        rows={}
        for fields in f:
            if not fields or all(not x.strip() for x in fields):continue
            if len(fields)!=5:l.fail('Cinq colonnes obligatoires par compte.')
            code,name,nature,side,parent=[x.strip() for x in fields]
            if not re.fullmatch('[0-9]{1,16}',code) or code in rows or not l.text(name,160) or nature not in NATURES or side not in SIDES or (parent and (not re.fullmatch('[0-9]{1,15}',parent) or not code.startswith(parent) or len(parent)>=len(code))):l.fail('Compte invalide, duplique, ou parent non prefixe : '+code[:16])
            rows[code]=dict(code=code,name=name,nature=nature,expected_side=side,parent_code=parent,account_class=code[0])
            if len(rows)>1500:l.fail('Maximum 1500 comptes par lot.',413)
        if not rows:l.fail('Plan vide.')
        return rows
    except (csv.Error,UnicodeError):l.fail('CSV invalide.')

def plan(state,cid,b):
    rec=c.record_map(state);p=ref.record(rec,b.profile_id,BATCH,cid)
    if l.val(p,'target_code')!=ref.TARGET:l.fail('Profil comptable absent.')
    m=ref.receipt(p);body=m['profile'];fy=l.row(l.FY,rec,p['year'],cid)
    chosen=ref.require_general_model(rec,cid,p['year'],l.val(fy,'start_date'),l.val(fy,'end_date'),required=True)
    if chosen[0]['id']!=p['id']:l.fail('Profil annuel applicable le plus recent requis.',409)
    from .annual_close import locks
    if locks(rec,cid,p['year']) or l.truth(l.val(fy,'closed')):l.fail('Exercice verrouille : choisir un exercice ouvert.',409)
    if not b.confirm_documented or not l.text(b.source_reference,500):l.fail('Source du plan et confirmation documentaire obligatoires.')
    rows=parse(b.csv_text);existing=defaultdict(list)
    for code,r in rec.values():
        if code==l.ACCOUNT and r.get('company')==cid and l.active(r):
            k=l.val(r,'code')
            if not isinstance(k,str) or not re.fullmatch('[0-9]{1,16}',k):l.fail('Code existant invalide : fiabiliser le plan avant import.')
            existing[k].append(r)
    all_codes=set(existing)|set(rows)
    if len(all_codes)>3000:l.fail('Plan cumule superieur a 3000 comptes.',413)
    issues=[];result=[]
    for code,x in sorted(rows.items()):
        matches=existing.get(code,[]);parent=x['parent_code'];status='create';detail=''
        if parent and (parent not in all_codes or len(existing.get(parent,[]))>1):detail='Parent absent ou ambigu.'
        elif len(code)<4 and not any(y!=code and isinstance(y,str) and y.startswith(code) for y in all_codes):detail='Compte court sans subdivision.'
        elif len(matches)>1:detail='Code existant ambigu.'
        elif matches:
            r=matches[0];v=r['values'];pid=v.get('parent_id');pr=rec.get(pid) if pid else None
            actual_parent=l.val(pr[1],'code') if pr and pr[0]==l.ACCOUNT and l.active(pr[1]) and pr[1].get('company')==cid else '' if not pid else None
            if any(v.get(k)!=x[k] for k in ('name','nature','expected_side','account_class')) or actual_parent!=parent or v.get('active') in (False,'false','0',0):detail='Compte existant divergent : aucune modification automatique.'
            else:status='match'
        if detail:status='conflict';issues.append(code+': '+detail)
        result.append({**x,'status':status,'detail':detail,'account_id':matches[0]['id'] if len(matches)==1 else None})
    counts={k:sum(r['status']==k for r in result) for k in ('create','match','conflict')}
    out={'profile_id':p['id'],'profile_sha256':m['sha256'],'standard':body['standard'],'year_id':p['year'],'source_reference':b.source_reference,'revision':b.revision,'csv_sha256':digest(b.csv_text),'rows':result,'counts':counts,'issues':issues,'eligible':not issues and counts['create']>0}
    out['preview_sha256']=digest(out);return out

def marker(r):
    if l.val(r,'target_code')==TARGET:return True
    try:return json.loads(l.val(r,'mapping') or '{}').get('engine')==ENGINE
    except (ValueError,TypeError,AttributeError):return False

def receipt(r):
    try:
        m=json.loads(l.val(r,'mapping'))
        if not isinstance(m,dict) or m.get('engine')!=ENGINE:raise ValueError()
    except (ValueError,TypeError,KeyError):l.fail('Recu de plan invalide.',409)
    return m

def verify_receipts(rec):
    for code,r in rec.values():
        if code!=BATCH or not marker(r):continue
        m=receipt(r)
        try:
            pc,pr=rec[m['profile_id']];pm=ref.receipt(pr)
            if l.val(r,'target_code')!=TARGET or r.get('deleted') or r['status']!='draft' or m['company_id']!=r['company'] or m['year_id']!=r['year'] or pc!=BATCH or l.val(pr,'target_code')!=ref.TARGET or pr['company']!=r['company'] or pr['year']!=r['year'] or pm['sha256']!=m['profile_sha256'] or m['sha256']!=digest({k:v for k,v in m.items() if k!='sha256'}) or type(m['source_revision']) is not int or m['source_revision']<0 or not isinstance(m['created_hashes'],dict) or not m['created_hashes'] or any(i not in rec or rec[i][0]!=l.ACCOUNT or rec[i][1]['company']!=r['company'] for i in m['created_hashes']):raise ValueError()
        except (ValueError,KeyError,TypeError):l.fail('Recu d import de plan incoherent.',409)

def validate_receipts(previous,rec,authorized=None):
    for rid,(code,r) in previous.items():
        if code==BATCH and marker(r) and rec.get(rid)!=(code,r):l.fail('Recu d import de plan immuable.',409)
    for rid,(code,r) in rec.items():
        if code==BATCH and marker(r) and (rid not in previous or not marker(previous[rid][1])) and rid!=authorized:l.fail('Recu d import de plan reserve au serveur.',403)
    verify_receipts(rec)

@router.post('/workspaces/{wid}/accounting-reference/chart-preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,b:Preview,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user)
        if role!='reviewer':l.fail('Import de plan reserve au controleur.',403)
        enforce_special(conn,wid,user,'configuration');enforce_special(conn,wid,user,'imports')
        if sp['revision']!=b.revision:l.fail('Revision obsolete.',409)
        return plan(json.loads(sp['state']),sp['company_id'],b)

@router.post('/workspaces/{wid}/accounting-reference/chart-commit',dependencies=[Depends(c.write_guard)])
def commit(wid:str,b:Commit,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,b.revision,request=request);c.indexed_read(conn,wid,user)
        if role!='reviewer':l.fail('Import de plan reserve au controleur.',403)
        enforce_special(conn,wid,user,'configuration');enforce_special(conn,wid,user,'imports')
        cid=sp['company_id'];p=plan(state,cid,b)
        if b.preview_sha256!=p['preview_sha256']:l.fail('Previsualisation obsolete.',409)
        if not p['eligible']:l.fail('Lot sans nouveau compte ou conflit : aucune modification.')
        ids={l.val(r,'code'):r['id'] for code,r in rec.values() if code==l.ACCOUNT and r.get('company')==cid and l.active(r)};created={}
        for x in sorted(p['rows'],key=lambda x:(len(x['code']),x['code'])):
            if x['status']!='create':continue
            v={k:x[k] for k in ('code','name','nature','expected_side','account_class')};v.update(active=True,source_type='manual')
            if x['parent_code']:v['parent_id']=ids[x['parent_code']]
            r=l.mk(cid,'',v);state['rows'].setdefault(l.ACCOUNT,[]).append(r);ids[x['code']]=r['id'];created[r['id']]=digest(r)
        m={'engine':ENGINE,'company_id':cid,'year_id':p['year_id'],'profile_id':p['profile_id'],'profile_sha256':p['profile_sha256'],'source_revision':b.revision,'actor_id':user['id'],'preview_sha256':p['preview_sha256'],'request':b.model_dump(exclude={'preview_sha256'}),'created_hashes':created};m['sha256']=digest(m)
        r=l.mk(cid,p['year_id'],dict(target_code=TARGET,format='csv',row_count=len(created),error_count=0,state='completed',mapping=c.dumps(m),source_type='manual'));state['rows'].setdefault(BATCH,[]).append(r)
        saved=c.commit_workspace(conn,sp,role,user,state,server_chart_batch_id=r['id']);return {'id':r['id'],'created':len(created),'matched':p['counts']['match'],'revision':saved['revision'],'sha256':m['sha256']}

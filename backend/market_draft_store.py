"""Server-owned immutable simulation versions in the authoritative pilot.

Use the existing workspace transaction, indexed records and actor history.
No second SQL source, no transfer of approvals, no document authentication.
The technical form is not a generic input form nor a normalized SQL table.
"""
from datetime import datetime, timezone
from uuid import uuid4
import json
from fastapi import HTTPException
from . import statement_builder as sb

FORM='technical.market_draft_snapshot'
FAMILY='17'
ENGINE='diavifin.market-draft.pilot.v1'
MAX_BYTES=1000000
MAX_DRAFTS=500
SCOPE_FIELDS=('company_id','project_id','scenario_id','cutoff_period_id','budget_scope','contract_id')
VALUE_FIELDS={'engine','scope','version_no','previous_id','author_id','source_revision',
              'source_digest','comparison_digest','snapshot','calculation','receipt_digest'}

def fail(message,status=422):
    raise HTTPException(status,message)

def scope(src,contract_id):
    return dict(company_id=src['company_id'],project_id=src['project']['id'],
                scenario_id=src['scenario']['id'],cutoff_period_id=src['cutoff_period_id'],
                budget_scope=src['budget_scope'],contract_id=contract_id)

def comparison_digest(src):
    # Report-level comparison, not a seal of every ledger/document source.
    # A save increments workspace revision without changing this report.
    return sb.digest({k:v for k,v in src.items() if k not in ('revision','digest')})

def payload_digest(v):
    return sb.digest({k:x for k,x in v.items() if k!='receipt_digest'})

def valid_hash(value):
    return isinstance(value,str) and len(value)==64 and all(x in '0123456789abcdef' for x in value)

def verify(row):
    try:
        v=row['values'];s=v['scope'];calc=v['calculation'];snap=v['snapshot']
        if (set(v)!=VALUE_FIELDS or v['engine']!=ENGINE or row['status']!='draft' or row.get('deleted')
            or row.get('version')!=1 or set(s)!=set(SCOPE_FIELDS) or s['company_id']!=row.get('company')
            or any(not isinstance(s[k],str) or not s[k] for k in SCOPE_FIELDS)
            or s['budget_scope'] not in ('working','approved') or type(v['version_no']) is not int
            or v['version_no']<1 or (v['previous_id'] is None)!=(v['version_no']==1)
            or (v['previous_id'] is not None and not isinstance(v['previous_id'],str))
            or not isinstance(v['author_id'],str) or not v['author_id']
            or type(v['source_revision']) is not int or v['source_revision']<0
            or not all(valid_hash(v[k]) for k in ('source_digest','comparison_digest','receipt_digest'))
            or v['receipt_digest']!=payload_digest(v)
            or not isinstance(snap,dict) or not isinstance(snap.get('reference'),str)
            or calc['snapshot_digest']!=sb.digest(snap)
            or calc['digest']!=sb.digest({k:x for k,x in calc.items() if k!='digest'})
            or calc['source_digest']!=v['source_digest'] or calc['revision']!=v['source_revision']
            or calc['contract_id']!=s['contract_id'] or calc['simulation_only'] is not True
            or any(calc[k] is not False for k in ('approval_authorized','posting_authorized','production_authorized'))):
            raise ValueError()
        return v
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        fail('Historique des simulations incoherent : controle administrateur requis.',503)

def chain(records,key):
    result=[]
    for form,r in records.values():
        if form!=FORM:continue
        v=verify(r)
        if v['scope']==key:result.append((r,v))
    result.sort(key=lambda pair:pair[1]['version_no'])
    previous=None
    for i,(r,v) in enumerate(result,1):
        if v['version_no']!=i or v['previous_id']!=previous:
            fail('Chaine de versions incoherente.',503)
        previous=r['id']
    return result

def guard(previous,records,allowed=None):
    """Called for every canonical write, not only the dedicated route."""
    for rid,(code,row) in previous.items():
        if code==FORM and records.get(rid)!=(code,row):
            fail('Une version de simulation enregistree est immuable.',409)
    added={rid for rid,(code,row) in records.items() if code==FORM and rid not in previous}
    if added!=({allowed} if allowed else set()):
        fail('Simulation reservee au service serveur.',403)
    if allowed:
        r=records[allowed][1];v=verify(r)
        if len([1 for code,_ in records.values() if code==FORM])>MAX_DRAFTS:
            fail('Limite de versions de simulation atteinte.',413)
        if chain(records,v['scope'])[-1][0]['id']!=allowed:
            fail('Nouvelle version hors sequence.',409)

def metadata(row,v,current_digest):
    return dict(id=row['id'],version_no=v['version_no'],previous_id=v['previous_id'],
                author_id=v['author_id'],created_at=row['created'],reference=v['snapshot']['reference'],
                receipt_digest=v['receipt_digest'],comparison_current=v['comparison_digest']==current_digest,
                status='draft')

def create(state,src,body,actor,calculation,records):
    key=scope(src,body.contract_id);current=chain(records,key)
    if len(current)!=body.expected_version:
        fail('Historique modifie : recharger les versions.',409)
    if calculation['digest']!=body.preview_digest:
        fail('Calcul modifie : recalculer la simulation.',409)
    v=dict(engine=ENGINE,scope=key,version_no=len(current)+1,
           previous_id=current[-1][0]['id'] if current else None,author_id=actor,
           source_revision=src['revision'],source_digest=src['digest'],
           comparison_digest=comparison_digest(src),snapshot=body.snapshot.model_dump(),
           calculation=calculation)
    v['receipt_digest']=payload_digest(v)
    if len(json.dumps(v,ensure_ascii=False,allow_nan=False).encode())>MAX_BYTES:
        fail('Version de simulation superieure a 1 Mo.',413)
    rid=str(uuid4());stamp=datetime.now(timezone.utc).isoformat()
    row=dict(id=rid,company=src['company_id'],year=src['year_id'],status='draft',
             version=1,created=stamp,updated=stamp,values=v)
    verify(row)
    state['rows'].setdefault(FORM,[]).append(row)
    return row,metadata(row,v,v['comparison_digest'])

def history(records,src,contract_id,before=None,limit=25):
    rows=chain(records,scope(src,contract_id))
    current=comparison_digest(src)
    filtered=[(r,v) for r,v in reversed(rows) if before is None or v['version_no']<before]
    page=filtered[:limit]
    return dict(head_version=len(rows),versions=[metadata(r,v,current) for r,v in page],
                next_before=page[-1][1]['version_no'] if len(filtered)>limit else None,
                comparison_digest=current,simulation_only=True,production_authorized=False)

def load(records,src,contract_id,version_no):
    rows=chain(records,scope(src,contract_id))
    if not 1<=version_no<=len(rows):
        fail('Version de simulation introuvable.',404)
    r,v=rows[version_no-1]
    return dict(receipt=metadata(r,v,comparison_digest(src)),snapshot=v['snapshot'],
                saved_calculation=v['calculation'],simulation_only=True,production_authorized=False)

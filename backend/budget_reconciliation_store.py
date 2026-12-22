"""Versioned server-owned reconciliation hypotheses, not approved commitments."""
from datetime import datetime, timezone
from uuid import uuid4
import json
from . import statement_builder as sb, market_draft_store as ds
from . import budget_commitment_reconciliation as cr

FORM='technical.budget_reconciliation_snapshot'
FAMILY='17'
ENGINE='diavifin.budget-reconciliation.pilot.v1'
MAX_VERSIONS=100
SCOPE_FIELDS=('company_id','project_id','scenario_id','cutoff_period_id','budget_scope')
FIELDS={'engine','scope','version_no','previous_id','author_id','source_revision',
        'source_digest','comparison_digest','inventory','hypotheses','calculation','receipt_digest'}

def scope(src):
    return dict(company_id=src['company_id'],project_id=src['project']['id'],
                scenario_id=src['scenario']['id'],cutoff_period_id=src['cutoff_period_id'],
                budget_scope=src['budget_scope'])

def comparison(src,inventory):
    return sb.digest(dict(source=ds.comparison_digest(src),
                          inventory={k:v for k,v in inventory.items() if k not in ('source_digest','digest')}))

def verify(row):
    try:
        v=row['values'];key=v['scope'];inv=v['inventory'];hyp=v['hypotheses'];calc=v['calculation']
        if (set(v)!=FIELDS or v['engine']!=ENGINE or row['status']!='draft' or row.get('deleted')
            or type(row.get('version')) is not int or row['version']!=1
            or set(key)!=set(SCOPE_FIELDS) or key['company_id']!=row.get('company')
            or any(not isinstance(key[k],str) or not key[k] for k in SCOPE_FIELDS)
            or key['budget_scope'] not in ('working','approved')
            or type(v['version_no']) is not int or not 1<=v['version_no']<=MAX_VERSIONS
            or (v['previous_id'] is None)!=(v['version_no']==1)
            or (v['previous_id'] is not None and not isinstance(v['previous_id'],str))
            or not isinstance(v['author_id'],str) or not v['author_id']
            or type(v['source_revision']) is not int or v['source_revision']<0
            or not all(ds.valid_hash(v[k]) for k in ('source_digest','comparison_digest','receipt_digest'))
            or v['receipt_digest']!=ds.payload_digest(v)
            or inv['source_digest']!=v['source_digest']
            or inv['digest']!=sb.digest({k:x for k,x in inv.items() if k!='digest'})
            or calc['source_digest']!=v['source_digest'] or calc['inventory_digest']!=inv['digest']
            or calc['digest']!=sb.digest({k:x for k,x in calc.items() if k!='digest'})
            or calc['conditional'] is not True or calc['production_authorized'] is not False
            or inv['production_authorized'] is not False
            or set(hyp)!= {'envelopes','assignments'}):
            raise ValueError()
        for x in hyp['envelopes']:cr.Envelope.model_validate(x)
        for x in hyp['assignments']:cr.Assignment.model_validate(x)
        return v
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        ds.fail('Historique des engagements incoherent : controle administrateur requis.',503)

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
            ds.fail('Chaine de rapprochements incoherente.',503)
        previous=r['id']
    return result

def guard(previous,records,allowed=None):
    for rid,(code,row) in previous.items():
        if code==FORM and records.get(rid)!=(code,row):
            ds.fail('Une version de rapprochement est immuable.',409)
    added={rid for rid,(code,row) in records.items() if code==FORM and rid not in previous}
    if added!=({allowed} if allowed else set()):
        ds.fail('Rapprochement reserve au service serveur.',403)
    if allowed:
        r=records[allowed][1];v=verify(r)
        if sum(code==FORM for code,_ in records.values())>MAX_VERSIONS:
            ds.fail('Limite de versions de rapprochement atteinte.',413)
        if chain(records,v['scope'])[-1][0]['id']!=allowed:
            ds.fail('Nouvelle version hors sequence.',409)

def metadata(row,v,current):
    return dict(id=row['id'],version_no=v['version_no'],previous_id=v['previous_id'],
                author_id=v['author_id'],created_at=row['created'],receipt_digest=v['receipt_digest'],
                comparison_current=v['comparison_digest']==current,status='draft',
                remaining_commitments=v['calculation']['remaining_commitments'],
                unassigned_count=v['calculation']['unassigned_count'])

def preview(src,inventory,body):
    from .commitment_limits import evaluate
    calculation=cr.calculate(inventory,body)
    del calculation['digest']
    calculation['limit']=evaluate(src,calculation['remaining_commitments'])
    calculation['digest']=sb.digest(calculation)
    return calculation

def create(state,src,inventory,body,actor,records):
    key=scope(src);history=chain(records,key)
    if len(history)!=body.expected_version:
        ds.fail('Historique modifie : recharger les versions.',409)
    calculation=preview(src,inventory,body)
    if calculation['digest']!=body.preview_digest:
        ds.fail('Calcul modifie : recalculer le rapprochement.',409)
    v=dict(engine=ENGINE,scope=key,version_no=len(history)+1,
           previous_id=history[-1][0]['id'] if history else None,author_id=actor,
           source_revision=src['revision'],source_digest=src['digest'],
           comparison_digest=comparison(src,inventory),inventory=inventory,
           hypotheses=dict(envelopes=[x.model_dump() for x in body.envelopes],
                           assignments=[x.model_dump() for x in body.assignments]),calculation=calculation)
    v['receipt_digest']=ds.payload_digest(v)
    if len(json.dumps(v,ensure_ascii=False,allow_nan=False).encode())>ds.MAX_BYTES:
        ds.fail('Version de rapprochement superieure a 1 Mo.',413)
    rid=str(uuid4());stamp=datetime.now(timezone.utc).isoformat()
    row=dict(id=rid,company=src['company_id'],year=src['year_id'],status='draft',
             version=1,created=stamp,updated=stamp,values=v)
    verify(row)
    state['rows'].setdefault(FORM,[]).append(row)
    return row,metadata(row,v,v['comparison_digest'])

def history(records,src,inventory):
    rows=chain(records,scope(src));current=comparison(src,inventory)
    return dict(head_version=len(rows),versions=[metadata(r,v,current) for r,v in reversed(rows)],
                production_authorized=False)

def load(records,src,inventory,version):
    rows=chain(records,scope(src))
    if not 1<=version<=len(rows):ds.fail('Version de rapprochement introuvable.',404)
    r,v=rows[version-1]
    return dict(receipt=metadata(r,v,comparison(src,inventory)),hypotheses=v['hypotheses'],
                saved_inventory=v['inventory'],saved_calculation=v['calculation'],
                source_revision=v['source_revision'],production_authorized=False)

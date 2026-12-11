"""Immutable conditional project forecasts in the canonical pilot register.

Historical snapshots, not approval or accounting posting. Source freshness
is not established by comparing saved versions.
"""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4
import json
from . import market_draft_store as ds, statement_builder as sb

FORM='technical.project_forecast_snapshot'
FAMILY='17'
ENGINE='diavifin.project-forecast.snapshot.v1'
MAX_VERSIONS=100
SCOPE_FIELDS=('company_id','scenario_id','project_id','cutoff_period_id')
FIELDS={'engine','scope','version_no','previous_id','author_id','source','assumptions','calculation','receipt_digest'}
METRICS=('selected_cost','complementary_incurred_cost','remaining_cost','cost_at_completion','full_life_budget','cost_variance','revenue_ht','forecast_margin','forecast_margin_pct')


def scope(company_id,scenario_id,project_id,cutoff_period_id):
    return dict(company_id=company_id,scenario_id=scenario_id,project_id=project_id,cutoff_period_id=cutoff_period_id)


def verify(row):
    try:
        v=row['values'];key=v['scope'];src=v['source'];hyp=v['assumptions'];calc=v['calculation'];q=hyp['cost_request']
        if (set(v)!=FIELDS or v['engine']!=ENGINE or row['status']!='draft' or row.get('deleted')
            or type(row.get('version')) is not int or row['version']!=1
            or set(key)!=set(SCOPE_FIELDS) or any(not isinstance(key[k],str) or not key[k] for k in SCOPE_FIELDS)
            or key['company_id']!=row.get('company') or src['year_id']!=row.get('year')
            or any(src[k]!=key[k] for k in SCOPE_FIELDS)
            or any(q[k]!=key[k] for k in SCOPE_FIELDS if k!='company_id')
            or type(v['version_no']) is not int or not 1<=v['version_no']<=MAX_VERSIONS
            or (v['previous_id'] is None)!=(v['version_no']==1)
            or (v['previous_id'] is not None and not isinstance(v['previous_id'],str))
            or not isinstance(v['author_id'],str) or not v['author_id']
            or type(src['revision']) is not int or src['revision']<0 or src['revision']!=q['revision']
            or not all(ds.valid_hash(x) for x in (v['receipt_digest'],src['digest'],calc['digest'],calc['assumptions_digest']))
            or v['receipt_digest']!=ds.payload_digest(v)
            or src['digest']!=sb.digest({k:x for k,x in src.items() if k!='digest'})
            or calc['digest']!=sb.digest({k:x for k,x in calc.items() if k!='digest'})
            or calc['source_digest']!=src['digest'] or hyp['source_digest']!=src['digest']
            or calc['assumptions_digest']!=sb.digest(hyp) or calc['project_id']!=key['project_id']
            or hyp['cost_digest']!=src['cost_report_digest'] or q['source_digest']!=src['cost_source_digest']
            or calc['production_authorized'] is not False or src['production_authorized'] is not False
            or calc['realized_margin_certified'] is not False or calc['assumptions_persisted'] is not False
            or not all(k in calc['metrics'] for k in METRICS)):
            raise ValueError()
        return v
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        ds.fail('Historique des previsions incoherent : controle administrateur requis.',503)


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
            ds.fail('Chaine de previsions incoherente.',503)
        previous=r['id']
    return result


def guard(previous,records,allowed=None):
    for rid,(code,row) in previous.items():
        if code==FORM and records.get(rid)!=(code,row):
            ds.fail('Une prevision enregistree est immuable.',409)
    added={rid for rid,(code,row) in records.items() if code==FORM and rid not in previous}
    if added!=({allowed} if allowed else set()):
        ds.fail('Prevision reservee au service serveur.',403)
    if allowed:
        r=records[allowed][1];v=verify(r)
        if sum(code==FORM for code,_ in records.values())>MAX_VERSIONS:
            ds.fail('Limite de previsions du dossier atteinte.',413)
        if chain(records,v['scope'])[-1][0]['id']!=allowed:
            ds.fail('Nouvelle prevision hors sequence.',409)


def metadata(row,v):
    return dict(id=row['id'],version_no=v['version_no'],previous_id=v['previous_id'],
                author_id=v['author_id'],created_at=row['created'],reference=v['assumptions']['reference'],
                receipt_digest=v['receipt_digest'],source_revision=v['source']['revision'],source_digest=v['source']['digest'],
                metrics={k:v['calculation']['metrics'][k] for k in METRICS},
                status='draft',historical=True,source_freshness_verified=False)


def create(state,src,hyp,calc,expected,preview_digest,actor,records):
    key={k:src[k] for k in SCOPE_FIELDS};history=chain(records,key)
    if len(history)!=expected:ds.fail('Historique modifie : recharger les versions.',409)
    if calc['digest']!=preview_digest:ds.fail('Calcul modifie : recalculer la prevision.',409)
    if len(history)>=MAX_VERSIONS:ds.fail('Limite de versions atteinte.',413)
    v=dict(engine=ENGINE,scope=key,version_no=len(history)+1,previous_id=history[-1][0]['id'] if history else None,
           author_id=actor,source=src,assumptions=hyp,calculation=calc)
    v['receipt_digest']=ds.payload_digest(v)
    if len(json.dumps(v,ensure_ascii=False,allow_nan=False).encode())>ds.MAX_BYTES:
        ds.fail('Prevision superieure a 1 Mo.',413)
    rid=str(uuid4());stamp=datetime.now(timezone.utc).isoformat()
    row=dict(id=rid,company=src['company_id'],year=src['year_id'],status='draft',version=1,
             created=stamp,updated=stamp,values=v)
    verify(row)
    state['rows'].setdefault(FORM,[]).append(row)
    return row,metadata(row,v)


def history(records,key):
    rows=chain(records,key)
    return dict(head_version=len(rows),versions=[metadata(r,v) for r,v in reversed(rows)],production_authorized=False)


def _version(rows,version):
    if not 1<=version<=len(rows):ds.fail('Version de prevision introuvable.',404)
    return rows[version-1]


def load(records,key,version):
    r,v=_version(chain(records,key),version)
    return dict(receipt=metadata(r,v),source=v['source'],assumptions=v['assumptions'],
                calculation=v['calculation'],snapshot_persisted=True,production_authorized=False)


def compare(records,key,base,target):
    rows=chain(records,key);r1,v1=_version(rows,base);r2,v2=_version(rows,target)
    m1=metadata(r1,v1);m2=metadata(r2,v2);deltas={}
    for k in METRICS:
        x,y=m1['metrics'][k],m2['metrics'][k]
        deltas[k]=None if x is None or y is None else format(Decimal(y)-Decimal(x),'f')
    return dict(base=m1,target=m2,deltas=deltas,same_source_digest=m1['source_digest']==m2['source_digest'],
                comparison_scope='historical_snapshots',source_freshness_verified=False,
                note='Ecarts version cible moins version de base. Taux en points de pourcentage. Les sources et hypotheses peuvent differer.',
                production_authorized=False)

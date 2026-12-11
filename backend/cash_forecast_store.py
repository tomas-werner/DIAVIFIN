"""Immutable conditional cash forecasts in the canonical pilot register.

Historical snapshots, not approval or accounting posting. Source freshness
is not established by comparing saved versions.
"""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4
import json
from . import market_draft_store as ds, statement_builder as sb

FORM='technical.cash_forecast_snapshot'
FAMILY='17'
ENGINE='diavifin.cash-forecast.snapshot.v1'
MAX_VERSIONS=100
SCOPE_FIELDS=('company_id','scenario_id','cutoff_period_id','scope')
FIELDS={'engine','scope','version_no','previous_id','author_id','reference','source','assumptions','calculation','receipt_digest'}
METRICS=('opening_cash','minimum_cash','total_incoming','total_outgoing','closing_cash','peak_funding_gap','lowest_daily_cash','peak_daily_funding_gap')
DATES=('lowest_daily_cash_date','peak_daily_funding_gap_date','first_daily_shortfall_date')


def scope(company_id,scenario_id,cutoff_period_id,scope):
    return dict(company_id=company_id,scenario_id=scenario_id,cutoff_period_id=cutoff_period_id,scope=scope)


def source_scope(src):
    return scope(src['company_id'],src['scenario']['id'],src['cutoff_period_id'],src['scope'])


def report_metrics(calc):
    return {k:calc[k] if k in ('opening_cash','minimum_cash') else calc['metrics'][k] for k in METRICS}


def verify(row):
    try:
        v=row['values'];key=v['scope'];src=v['source'];hyp=v['assumptions'];calc=v['calculation']
        if (set(v)!=FIELDS or v['engine']!=ENGINE or row['status']!='draft' or row.get('deleted')
            or type(row.get('version')) is not int or row['version']!=1
            or set(key)!=set(SCOPE_FIELDS) or any(not isinstance(key[k],str) or not key[k] for k in SCOPE_FIELDS)
            or key['scope'] not in ('working','approved') or key!=source_scope(src)
            or key['company_id']!=row.get('company') or src['year_id']!=row.get('year')
            or any(hyp[k]!=key[k] for k in SCOPE_FIELDS if k!='company_id')
            or type(v['version_no']) is not int or not 1<=v['version_no']<=MAX_VERSIONS
            or (v['previous_id'] is None)!=(v['version_no']==1)
            or (v['previous_id'] is not None and not isinstance(v['previous_id'],str))
            or not isinstance(v['author_id'],str) or not v['author_id']
            or not isinstance(v['reference'],str) or not 1<=len(v['reference'].strip())<=200
            or type(src['revision']) is not int or src['revision']<0 or hyp['revision']!=src['revision']
            or not all(ds.valid_hash(x) for x in (v['receipt_digest'],src['digest'],calc['digest'],calc['assumptions_digest']))
            or v['receipt_digest']!=ds.payload_digest(v)
            or src['digest']!=sb.digest({k:x for k,x in src.items() if k!='digest'})
            or calc['digest']!=sb.digest({k:x for k,x in calc.items() if k!='digest'})
            or calc['source_digest']!=src['digest'] or hyp['source_digest']!=src['digest']
            or calc['assumptions_digest']!=sb.digest(hyp) or calc['cutoff']!=src['cutoff']
            or calc['opening_review_digest']!=src['opening_review']['digest']
            or calc['currency']!='MAD' or src['currency']!='MAD'
            or any(x['production_authorized'] is not False or x['cash_balance_certified'] is not False for x in (src,calc))
            or calc['assumptions_persisted'] is not False
            or not all(k in calc['metrics'] for k in DATES)):
            raise ValueError()
        report_metrics(calc)
        return v
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        ds.fail('Historique de tresorerie incoherent : controle administrateur requis.',503)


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
                author_id=v['author_id'],created_at=row['created'],reference=v['reference'],
                receipt_digest=v['receipt_digest'],source_revision=v['source']['revision'],source_digest=v['source']['digest'],
                metrics=report_metrics(v['calculation']),
                dates={k:v['calculation']['metrics'][k] for k in DATES},
                daily_trajectory_complete=v['calculation']['metrics']['daily_trajectory_complete'],
                status='draft',historical=True,source_freshness_verified=False)


def create(state,src,hyp,calc,reference,expected,preview_digest,actor,records):
    key=source_scope(src);history=chain(records,key)
    if not isinstance(reference,str) or not 1<=len(reference.strip())<=200:ds.fail('Reference de simulation obligatoire.')
    if len(history)!=expected:ds.fail('Historique modifie : recharger les versions.',409)
    if calc['digest']!=preview_digest:ds.fail('Calcul modifie : recalculer la prevision.',409)
    if len(history)>=MAX_VERSIONS:ds.fail('Limite de versions atteinte.',413)
    v=dict(engine=ENGINE,scope=key,version_no=len(history)+1,previous_id=history[-1][0]['id'] if history else None,
           author_id=actor,reference=reference.strip(),source=src,assumptions=hyp,calculation=calc)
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


def delta(x,y):
    return None if x is None or y is None else format(Decimal(y)-Decimal(x),'f')


def compare(records,key,base,target):
    if base==target:ds.fail('Choisir deux versions distinctes.')
    rows=chain(records,key);r1,v1=_version(rows,base);r2,v2=_version(rows,target)
    m1=metadata(r1,v1);m2=metadata(r2,v2)
    def months(v):
        return {(m['period']['start_date'],m['period']['end_date']):m for m in v['calculation']['months']}
    a,z=months(v1),months(v2);details=[]
    for start,end in sorted(set(a)|set(z)):
        p=a.get((start,end));q=z.get((start,end))
        left=p['closing_cash'] if p is not None else None
        right=q['closing_cash'] if q is not None else None
        details.append(dict(start_date=start,end_date=end,base_closing=left,target_closing=right,
                            delta=delta(left,right),both_periods_present=p is not None and q is not None))
    return dict(base=m1,target=m2,deltas={k:delta(m1['metrics'][k],m2['metrics'][k]) for k in METRICS},
                months=details,same_month_horizon=set(a)==set(z),same_source_digest=m1['source_digest']==m2['source_digest'],
                comparison_scope='historical_snapshots',source_freshness_verified=False,
                note='Ecarts version cible moins version de base. Sources, seuil et hypotheses peuvent differer. Les soldes de plusieurs dates ne sont pas additifs.',
                production_authorized=False)

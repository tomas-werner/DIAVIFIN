"""Isolated recipe for immutable multisociety budget history.

Do not register against the runtime metadata until the schema, grants,
transfer and restore contracts have been upgraded together.
"""
from datetime import datetime, timezone
from decimal import Decimal
import json
from sqlalchemy import Table, Column, String, Integer, Text, ForeignKey, select, insert
from . import collaboration as c, statement_builder as sb, budget_builder as b, write_access as wa

TABLE='pilot_group_budget_snapshots'
MAX_VERSIONS=50
MAX_BYTES=2*1024*1024
MEMBER_KEYS=('workspace_id','company_id','budget_scenario_id','forecast_scenario_id','actual_through_period_id','budget_scope')
METRICS=('budget_entered','actual_entered','forecast_entered','rolling_forecast_entered','actual_delta','forecast_delta','rolling_delta')


def register(metadata):
    return Table(TABLE,metadata,Column('scope_key',String(64),primary_key=True),
        Column('version_no',Integer,primary_key=True),Column('receipt_digest',String(64),nullable=False,unique=True),
        Column('previous_digest',String(64)),Column('actor_id',ForeignKey(metadata.tables['pilot_users'].c.id),nullable=False),
        Column('created',String(40),nullable=False),Column('payload',Text,nullable=False))


def key_of(scope):
    if (not isinstance(scope,list) or not 2<=len(scope)<=6
        or any(not isinstance(x,dict) or set(x)!=set(MEMBER_KEYS) or any(not isinstance(x[k],str) or not x[k] or len(x[k])>128 for k in MEMBER_KEYS) for x in scope)
        or len({x['workspace_id'] for x in scope})!=len(scope)
        or len({x['budget_scope'] for x in scope})!=1
        or any(x['budget_scope'] not in ('working','approved') for x in scope)
        or scope!=sorted(scope,key=lambda x:x['workspace_id'])):
        b.fail('Perimetre historique invalide.')
    return sb.digest(scope)


def authorize(conn,scope,user,request,write=False):
    key_of(scope)
    for m in scope:
        sp,role=c.lock_workspace(conn,m['workspace_id'],user)
        if sp['company_id']!=m['company_id']:b.fail('Perimetre historique indisponible.',404)
        if write:
            if role not in ('editor','reviewer'):b.fail('Lecture seule sur une societe.',403)
            policy=wa.get_policy(conn,m['workspace_id'],user['id'])
            if policy is not None and 'create' not in policy['families'].get('17',[]):
                b.fail('Creation famille 17 requise sur toutes les societes.',403)
    c.lock_accounts(conn,user['id'])
    c.live_session(conn,request,user)


def report_scope(assumptions,report):
    if (report['kind']!='group_budget_adjusted' or report['production_authorized'] is not False
        or report['digest']!=sb.digest({k:v for k,v in report.items() if k!='digest'})
        or report['tables']['Source'][0]['gross_digest']!=assumptions['gross_digest']
        or report['tables']['Source'][0]['reciprocity_declared']!=assumptions['confirm_reciprocity']
        or len(report['tables']['Matches'])!=len(assumptions['matches'])):raise ValueError('Report mismatch')
    selected=assumptions['portfolio']['members'];actual=report['tables']['Members']
    by_id={x['workspace_id']:x for x in actual}
    if len(by_id)!=len(actual) or len(selected)!=len(actual):raise ValueError('Members mismatch')
    out=[]
    for m in selected:
        x=by_id[m['workspace_id']]
        if any(m[k]!=x[k] for k in ('budget_scenario_id','forecast_scenario_id','revision')):raise ValueError('Source mismatch')
        out.append({k:x['company_id'] if k=='company_id' else m[k] for k in MEMBER_KEYS})
    return sorted(out,key=lambda x:x['workspace_id'])


def verify(row):
    from fastapi import HTTPException
    try:
        if len(row['payload'].encode('utf-8'))>MAX_BYTES:raise ValueError('Size')
        v=json.loads(row['payload'])
        if set(v)!={'scope','version_no','previous_digest','actor_id','created','reference','assumptions','report'}:raise ValueError('Fields')
        if (key_of(v['scope'])!=row['scope_key'] or report_scope(v['assumptions'],v['report'])!=v['scope']
            or type(v['version_no']) is not int or not 1<=v['version_no']<=MAX_VERSIONS
            or any(v[k]!=row[k] for k in ('version_no','previous_digest','actor_id','created'))
            or (v['previous_digest'] is None)!=(v['version_no']==1)
            or not isinstance(v['reference'],str) or not 1<=len(v['reference'].strip())<=200
            or sb.digest(v)!=row['receipt_digest']):raise ValueError('Receipt mismatch')
        stamp=datetime.fromisoformat(v['created'])
        if stamp.tzinfo is None:raise ValueError('Timestamp')
        return v
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RecursionError,HTTPException):
        b.fail('Historique intragroupe incoherent.',503)


def _stream(conn,table,scope):
    stmt=select(table).where(table.c.scope_key==key_of(scope)).order_by(table.c.version_no)
    with conn.execute(stmt.execution_options(stream_results=True,max_row_buffer=1)).mappings() as rows:
        previous=None
        for i,r in enumerate(rows,1):
            if i>MAX_VERSIONS:b.fail('Historique hors limite.',503)
            v=verify(r)
            if v['scope']!=scope or r['version_no']!=i or r['previous_digest']!=previous:b.fail('Chaine incoherente.',503)
            previous=r['receipt_digest']
            yield r,v


def chain(conn,table,scope):
    return list(_stream(conn,table,scope))


def metadata(r,v):
    return dict(scope_key=r['scope_key'],version_no=r['version_no'],receipt_digest=r['receipt_digest'],
        previous_digest=r['previous_digest'],actor_id=r['actor_id'],created_at=r['created'],
        reference=v['reference'],report_digest=v['report']['digest'],historical=True,
        source_freshness_verified=False,production_authorized=False)


def append_locked(conn,table,assumptions,report,reference,expected_version,preview_digest,actor):
    """Internal service; callers must retain all source and account locks."""
    if not isinstance(reference,str) or not 1<=len(reference.strip())<=200:b.fail('Reference obligatoire.')
    if type(expected_version) is not int or not 0<=expected_version<=MAX_VERSIONS:b.fail('Version attendue invalide.')
    if report['digest']!=preview_digest:b.fail('Resultat modifie.',409)
    scope=report_scope(assumptions,report)
    history=[r['receipt_digest'] for r,_ in _stream(conn,table,scope)]
    if len(history)!=expected_version:b.fail('Historique modifie.',409)
    if len(history)>=MAX_VERSIONS:b.fail('Limite historique atteinte.',413)
    previous=history[-1] if history else None
    v=dict(scope=scope,version_no=len(history)+1,previous_digest=previous,actor_id=actor,
           created=datetime.now(timezone.utc).isoformat(),reference=reference.strip(),assumptions=assumptions,report=report)
    payload=json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    if len(payload.encode('utf-8'))>MAX_BYTES:b.fail('Historique superieur a 2 Mio.',413)
    row=dict(scope_key=key_of(scope),version_no=v['version_no'],receipt_digest=sb.digest(v),
        previous_digest=previous,actor_id=actor,created=v['created'],payload=payload)
    verify(row);conn.execute(insert(table).values(**row))
    return metadata(row,v)


def history(conn,table,scope,user,request):
    authorize(conn,scope,user,request)
    rows=chain(conn,table,scope)
    return dict(head_version=len(rows),versions=[metadata(r,v) for r,v in reversed(rows)],production_authorized=False)


def version(rows,n):
    if type(n) is not int or not 1<=n<=len(rows):b.fail('Version introuvable.',404)
    return rows[n-1]


def load(conn,table,scope,n,user,request):
    authorize(conn,scope,user,request)
    r,v=version(chain(conn,table,scope),n)
    return dict(receipt=metadata(r,v),assumptions=v['assumptions'],report=v['report'],production_authorized=False)


def compare(conn,table,scope,base,target,user,request):
    authorize(conn,scope,user,request)
    if base==target:b.fail('Choisir deux versions distinctes.')
    rows=chain(conn,table,scope)
    return compare_versions(version(rows,base),version(rows,target))


def compare_versions(left_version,right_version):
    r1,v1=left_version
    r2,v2=right_version
    out=[]
    for name in ('GrossGroupTotals','NetGroupTotals'):
        a={(x['horizon'],x['category']):x for x in v1['report']['tables'][name]}
        z={(x['horizon'],x['category']):x for x in v2['report']['tables'][name]}
        for h,cat in sorted(set(a)|set(z)):
            for metric in METRICS:
                left=a.get((h,cat),{}).get(metric);right=z.get((h,cat),{}).get(metric)
                out.append(dict(table=name,horizon=h,category=cat,metric=metric,base=left,target=right,
                    delta=None if left is None or right is None else b.fmt(Decimal(right)-Decimal(left))))
    return dict(base=metadata(r1,v1),target=metadata(r2,v2),rows=out,
        source_freshness_verified=False,production_authorized=False)


# Cross-company receipt journal. Only the opaque scope and receipt hashes
# are written to the administrative log; no financial payload is exposed.
AUDIT_ACTION='group_budget_snapshot_created'


def audit_target(row):
    return row['scope_key']+':'+str(row['version_no'])+':'+row['receipt_digest']


def verify_inventory(rows,markers,*,visit=None):
    """Streaming integrity verification including missing head/tail versions."""
    from fastapi import HTTPException
    expected={}
    for m in markers:
        if m['target'] in expected:raise ValueError('Duplicate group history audit marker')
        expected[m['target']]=m['actor_id']
    count=0;scope_key=None;scope=None;previous=None;number=0
    for r in rows:
        try:v=verify(r)
        except HTTPException as exc:raise ValueError('Invalid group history receipt') from exc
        if r['scope_key']!=scope_key:
            scope_key=r['scope_key'];scope=v['scope'];previous=None;number=0
        number+=1
        if v['scope']!=scope or r['version_no']!=number or r['previous_digest']!=previous:
            raise ValueError('Invalid group history chain')
        target=audit_target(r)
        if expected.pop(target,None)!=r['actor_id']:raise ValueError('Missing or inconsistent group history audit marker')
        if visit is not None:visit(r,v)
        previous=r['receipt_digest'];count+=1
    if expected:raise ValueError('Missing group history versions')
    return count


def verify_audit(conn,table,scope,*,visit=None):
    key=key_of(scope)
    markers=conn.execute(select(c.actions.c.target,c.actions.c.actor_id).where(
        c.actions.c.action==AUDIT_ACTION,c.actions.c.target.like(key+':%'))).mappings()
    markers=list(markers)
    stmt=select(table).where(table.c.scope_key==key).order_by(table.c.version_no)
    with conn.execute(stmt.execution_options(stream_results=True,max_row_buffer=1)).mappings() as rows:
        return verify_inventory(rows,markers,visit=visit)


def read_versions(conn,table,scope,requested=()):
    # Callers hold all source locks. Consume the entire audited chain even
    # when the caller only requests the first item. Never return partial data.
    summaries=[]
    selected={}
    def keep(row,value):
        if value['scope']!=scope:raise ValueError('Unexpected group scope')
        summaries.append(metadata(row,value))
        if row['version_no'] in requested:selected[row['version_no']]=(row,value)
    try:verify_audit(conn,table,scope,visit=keep)
    except ValueError:b.fail('Journal historique intragroupe incoherent.',503)
    if set(selected)!=set(requested):b.fail('Version introuvable.',404)
    return summaries,selected


def append_audited(conn,table,assumptions,report,reference,expected_version,preview_digest,actor):
    # Caller must hold the source and account locks and recheck live session.
    scope=report_scope(assumptions,report);verify_audit(conn,table,scope)
    receipt=append_locked(conn,table,assumptions,report,reference,expected_version,preview_digest,actor)
    c.admin_event(conn,actor,AUDIT_ACTION,audit_target(receipt))
    verify_audit(conn,table,scope)
    return receipt

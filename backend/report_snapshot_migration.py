"""RC22: historical server-report evidence and disposable SQL readback.
The pilot retains the original JSON bytes, receipt, local IDs and approvals.
No runtime read model, certification, production write or approval replay.
"""
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
import hashlib
import json
import os
import re
from fastapi import HTTPException
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from . import financial_server as fs, reporting_controls as rc
from . import legacy_normalization as legacy, migration_readback as rb
from .intercompany_migration import _insert
from .reference_migration import fixture_values

FORM = rc.REPORT
COLS = ('company_id','period_id','scenario_id','report_code','revision','label','status',
        'input_manifest','frozen_payload','export_document_id','approved_by','approved_at','created_at')
JSON_COLS = {'input_manifest','frozen_payload'}
FIELDS = {'period_id','report_code','revision','label','source_type','input_manifest','frozen_payload',
          'scenario_id','export_document_id','approved_by','approved_at','status','created_at'}
STATUSES = {'draft','submitted','reviewed','approved','rejected'}
HEX = re.compile(r'[0-9a-f]{64}')


def strict_json(raw):
    """SQL jsonb equivalence without a binary64 conversion or duplicate keys."""
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>2*1024*1024:raise ValueError('Invalid report JSON')
    def pairs(items):
        out={}
        for k,v in items:
            if k in out:raise ValueError('Duplicate JSON key')
            out[k]=v
        return out
    def invalid(value):raise ValueError('Nonfinite JSON number')
    obj=json.loads(raw,parse_int=Decimal,parse_float=Decimal,parse_constant=invalid,object_pairs_hook=pairs)
    def check(v):
        if isinstance(v,str):
            if '\x00' in v:raise ValueError('Invalid JSONB text')
            v.encode('utf-8')
        elif isinstance(v,dict):
            for k,x in v.items():check(k);check(x)
        elif isinstance(v,list):
            for x in v:check(x)
        elif isinstance(v,Decimal):
            if not v.is_finite() or abs(v.adjusted())>1000 or abs(v.as_tuple().exponent)>1000:raise ValueError('JSON number out of recipe bounds')
    check(obj)
    if not isinstance(obj,dict):raise ValueError('Report JSON object required')
    return obj


def json_equal(a,b):
    if type(a) is not type(b):return False
    if isinstance(a,dict):return a.keys()==b.keys() and all(json_equal(v,b[k]) for k,v in a.items())
    if isinstance(a,list):return len(a)==len(b) and all(json_equal(x,y) for x,y in zip(a,b))
    return a==b


def _records(state):
    out={}
    for form,rows in state['rows'].items():
        for row in rows:
            if row['id'] in out:raise ValueError('Duplicate historical record ID')
            out[row['id']]=(form,row)
    return out


def _stamp(value):
    d=datetime.fromisoformat(value)
    if d.tzinfo is None or d.utcoffset() is None:raise ValueError('Timestamp without timezone')
    return d


def _report_values(row):
    v=row['values']
    if row.get('status') not in STATUSES or any(k not in FIELDS and not legacy.blank(x) for k,x in v.items()):raise ValueError('Unsupported report metadata')
    if v.get('report_code')!='DF_REPORT' or v.get('source_type')!='calculated' or not rc.positive_int(v.get('revision')):raise ValueError('Not a server financial report')
    if any(not legacy.blank(v.get(k)) for k in ('scenario_id','export_document_id','approved_by','approved_at','status','created_at')):raise ValueError('Unmapped report relationship or metadata')
    for key in ('label','period_id'):legacy.exact(v,key,150 if key=='label' else 128)
    p=strict_json(v['frozen_payload']);m=strict_json(v['input_manifest'])
    if not json_equal(p.get('manifest'),m) or p.get('capture_id')!=row['id'] or p.get('company_id')!=row['company'] or p.get('title')!=v['label']:raise ValueError('Report identity or manifest mismatch')
    return p,m


def capture(conn,workspaces):
    """Read verified receipt and both historical revisions in the frozen DB.
    The historical source digest is recomputed, but financial results are not.
    Invalid histories are counted as unproven; original rows remain preserved.
    """
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pilot_financial_proofs'").fetchone():return {'receipts_total':0,'verified':[]}
    evidence=[];total=0
    for wid,item in sorted(workspaces.items()):
        current=_records(item['state'])
        for receipt in conn.execute('SELECT * FROM pilot_financial_proofs WHERE workspace_id=? ORDER BY report_id',(wid,)):
            total+=1
            try:
                rid=receipt['report_id'];form,row=current[rid]
                if form!=FORM or type(receipt['source_revision']) is not int or not 0<=receipt['source_revision']<item['revision']:raise ValueError('Invalid report proof revision')
                p,m=_report_values(row);proof=p['server_calculation'];rev=receipt['source_revision']
                if proof.get('schema')!=fs.PROOF or proof.get('source_revision')!=rev or proof.get('source_digest')!=receipt['source_digest'] or not HEX.fullmatch(receipt['source_digest']) or not HEX.fullmatch(proof.get('engine_sha256','')) or fs.payload_digest(row)!=receipt['payload_sha256']:raise ValueError('Invalid report receipt')
                stamp=_stamp(receipt['created'])
                before=conn.execute('SELECT state FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,rev)).fetchone()
                after=conn.execute('SELECT state,actor_id FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,rev+1)).fetchone()
                if before is None or after is None or after['actor_id']!=receipt['actor_id']:raise ValueError('Missing report creation revision or actor')
                historical=_records(json.loads(before['state']));created=_records(json.loads(after['state']))
                if rid in historical or created[rid][0]!=FORM:raise ValueError('Report not newly captured')
                original=created[rid][1]
                if original.get('status')!='draft' or original.get('deleted') or original['values']!=row['values'] or original['company']!=row['company'] or original['year']!=row['year'] or _stamp(original['created'])!=stamp or _stamp(row['created'])!=stamp:raise ValueError('Report creation mismatch')
                # Check complete historical source sets, including rows that later changed.
                rc.validate_capture(original,historical)
                raw=json.loads(row['values']['frozen_payload'])
                selections=[fs.Selection(snapshot_id=g['snapshot_id'],mapping=g['mapping']) for g in raw['manifest']['sources']]
                _,_,digest,approved=fs.source_context(historical,selections,raw['periods'][0]['currency'],row['company'])
                if digest!=receipt['source_digest'] or type(proof.get('source_approved')) is not bool or proof['source_approved']!=approved:raise ValueError('Historical source digest mismatch')
                anchors=[x for x in raw['periods'] if x['period_id']==row['values']['period_id'] and x['year_id']==row['year']]
                if len(anchors)!=1:raise ValueError('Historical report anchor mismatch')
                period=historical[row['values']['period_id']][1];year=historical[row['year']][1]
                company=historical[row['company']][1]
                evidence.append({'workspace_id':wid,'report_id':rid,'source_revision':rev,'payload_sha256':receipt['payload_sha256'],
                                 'row_sha256':legacy.sha(row),'source_digest':digest,'created_at':stamp.isoformat(),
                                 'period_sha256':legacy.sha(period),'year_sha256':legacy.sha(year),
                                 'company_identity':{k:company['values'].get(k) for k in ('code','currency_code','country_code','accounting_standard')}})
            except (ValueError,TypeError,KeyError,IndexError,ArithmeticError,HTTPException,AttributeError,RecursionError):
                continue
    return {'receipts_total':total,'verified':evidence}


def prepare(snap,wid):
    item=snap['workspaces'][wid];state=item['state'];records=_records(state)
    proof_inventory=snap['report_inventory'];proofs={}
    for ev in proof_inventory['verified']:
        k=(ev['workspace_id'],ev['report_id'])
        if k in proofs:raise ValueError('Duplicate report evidence')
        proofs[k]=ev
    if len(proofs)>proof_inventory['receipts_total']:raise ValueError('Report evidence cardinality')
    counts=Counter();candidates=[];groups=defaultdict(list);reasons={}
    rows=state['rows'].get(FORM,[])
    base=None
    if rows:
        try:base=legacy.prepare(state,wid,item['revision'])['base']['rows']
        except (ValueError,TypeError,KeyError,ArithmeticError):pass
    for row in rows:
        rid=row['id'];v=row['values'];counts['source_rows']+=1
        # Check duplicates including archived and invalid rows with an identifiable key.
        if isinstance(v.get('period_id'),str) and isinstance(v.get('report_code'),str) and rc.positive_int(v.get('revision')):
            groups[row.get('company'),v['period_id'],v['report_code'],int(v['revision'])].append(rid)
        if row.get('deleted'):reasons[rid]='archived_preserve';continue
        try:p,m=_report_values(row)
        except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError,RecursionError):reasons[rid]='unsupported_preserve';continue
        ev=proofs.get((wid,rid))
        if not ev or ev['row_sha256']!=legacy.sha(row) or ev['payload_sha256']!=fs.payload_digest(row) or ev['source_revision']!=p.get('server_calculation',{}).get('source_revision') or ev['source_digest']!=p.get('server_calculation',{}).get('source_digest'):
            reasons[rid]='unproven_preserve';continue
        try:
            if base is None:raise ValueError('Base plan blocked')
            base_index={r['source_id']:r for r in base}
            co,year,period=(base_index[row['company']],base_index[row['year']],base_index[v['period_id']])
            if [r['table'] for r in (co,year,period)]!=['core.company','core.fiscal_year','core.period'] or period['references']['fiscal_year_id']!=year['source_id'] or not co['values']['active']:raise ValueError('Report anchor outside scope')
            if legacy.sha(records[period['source_id']][1])!=ev['period_sha256'] or legacy.sha(records[year['source_id']][1])!=ev['year_sha256'] or {k:records[co['source_id']][1]['values'].get(k) for k in ev['company_identity']}!=ev['company_identity']:raise ValueError('Historical anchor changed')
            if _stamp(row['created'])!=_stamp(ev['created_at']):raise ValueError('Report timestamp mismatch')
        except (ValueError,TypeError,KeyError,ArithmeticError):reasons[rid]='dependency_preserve';continue
        reasons[rid]='candidate_rows'
        candidates.append({'source_id':rid,'source_status':row['status'],'source_revision':ev['source_revision'],
                           'period_id':period['source_id'],'year_id':year['source_id'],'payload_sha256':ev['payload_sha256'],
                           'values':{'report_code':v['report_code'],'revision':int(v['revision']),'label':v['label'],
                                     'input_manifest':v['input_manifest'],'frozen_payload':v['frozen_payload'],'created_at':_stamp(ev['created_at'])}})
    for ids in groups.values():
        if len(ids)>1:
            for rid in ids:reasons[rid]='duplicate_revision_preserve'
    candidates=[r for r in candidates if reasons[r['source_id']]=='candidate_rows'];counts.update(reasons.values())
    if counts['source_rows']!=sum(v for k,v in counts.items() if k!='source_rows'):raise ValueError('Unreconciled report rows')
    return {'rows':candidates,'base':base or [],'report':{'scope':'historical_report_recipe','counts':dict(counts),'rows_migrated':0,
            'original_bytes_preserved_in_pilot':True,'historical_results_recomputed':False,'approvals_transferred':False,
            'embedded_local_ids_remapped':False,'source_of_truth':'pilot_register','production_authorized':False}}


def inventory(snap):
    counts=Counter()
    for wid in snap['workspaces']:counts.update(prepare(snap,wid)['report']['counts'])
    return {'counts':dict(counts),'receipts_total':snap['report_inventory']['receipts_total'],
            'historical_receipts_checked':len(snap['report_inventory']['verified']), 'normalized_rows_written':0,
            'approvals_transferred':False,'embedded_local_ids_remapped':False,'production_authorized':False}


def synthetic_target(conn,plan):
    """Create isolated anchor entities with no existing company reuse."""
    org=_insert(conn,'core.organization',{'code':'RC22_REPORT_RECIPE','name':'Synthetic report recipe'})
    if not plan['rows']:return org,None,{}
    base=plan['base'];co=next(r for r in base if r['table']=='core.company')['values']
    company=_insert(conn,'core.company',{'organization_id':org,'code':'REPORT_FIXTURE','legal_name':'Synthetic report company','currency_code':co['currency_code'],'country_code':co['country_code'],'accounting_standard':co['accounting_standard'],'active':True})
    years={};periods={}
    for r in base:
        if r['table']=='core.fiscal_year':years[r['source_id']]=_insert(conn,'core.fiscal_year',{'company_id':company,**r['values']})
        if r['table']=='core.period':periods[r['source_id']]=_insert(conn,'core.period',{'company_id':company,'fiscal_year_id':years[r['references']['fiscal_year_id']],**r['values']})
    return org,company,periods


def expected_values(conn,plan,org,company,periods):
    return _expected_values(conn,plan,org,company,periods,'REPORT_FIXTURE')


def _expected_values(conn,plan,org,company,periods,fixture_code,*,sealed_anchor=False):
    # Standalone recipes use only the two known synthetic namespaces. The
    # federated recipe can reuse the exact code of its already sealed company.
    if not sealed_anchor and fixture_code!='REPORT_FIXTURE' and not re.fullmatch(r'INTERCO_FIXTURE_[1-9][0-9]*',fixture_code):
        raise ValueError('Invalid report fixture code')
    if not plan['rows']:return []
    base={r['source_id']:r for r in plan['base']};co=next(r['values'] for r in base.values() if r['table']=='core.company')
    if sealed_anchor and fixture_code!=co['code']:raise ValueError('Sealed company code differs from source')
    actual=conn.execute(text('SELECT organization_id,code,currency_code,country_code,accounting_standard,active FROM core.company WHERE id=:c'),{'c':company}).mappings().one()
    if actual['organization_id']!=org or actual['code']!=fixture_code or not actual['active'] or any(actual[k]!=co[k] for k in ('currency_code','country_code','accounting_standard')):raise ValueError('Wrong report target company')
    if len(set(periods.values()))!=len(periods):raise ValueError('Aliased target periods')
    values=[]
    for r in plan['rows']:
        pid=periods[r['period_id']];period=base[r['period_id']]['values'];year=base[r['year_id']]['values']
        actual=conn.execute(text('SELECT p.company_id,p.label,p.period_type,p.start_date,p.end_date,p.closed,y.company_id AS year_company,y.label AS year_label,y.start_date AS year_start,y.end_date AS year_end,y.closed AS year_closed FROM core.period p JOIN core.fiscal_year y ON y.id=p.fiscal_year_id WHERE p.id=:p'),{'p':pid}).mappings().one()
        if actual['company_id']!=company or actual['year_company']!=company or actual['closed'] or actual['year_closed'] or any(not rb.equal(actual[k],period[k]) for k in ('label','period_type','start_date','end_date')) or any(not rb.equal(actual['year_'+a],year[b]) for a,b in (('label','label'),('start','start_date'),('end','end_date'))):raise ValueError('Wrong report target period')
        values.append({'company_id':company,'period_id':pid,'scenario_id':None,**r['values'],'status':'draft','export_document_id':None,'approved_by':None,'approved_at':None})
    return values


def insert_reports(conn,company,values):
    if company is None:return {}
    if conn.execute(text(f'SELECT count(*) FROM {FORM} WHERE company_id=:c'),{'c':company}).scalar_one():raise ValueError('Report recipe target not empty')
    placeholders=','.join(f'CAST(:{k} AS jsonb)' if conn.dialect.name=='postgresql' and k in JSON_COLS else ':'+k for k in COLS)
    return {conn.execute(text(f'INSERT INTO {FORM} ({",".join(COLS)}) VALUES ({placeholders}) RETURNING id'),fixture_values(v,conn.dialect.name)).scalar_one():v for v in values}


def verify(conn,org,expected):
    select_cols=','.join(f'CAST(r.{k} AS TEXT) AS {k}' if k in JSON_COLS else 'r.'+k for k in COLS)
    rows=conn.execute(text(f'SELECT r.id,{select_cols} FROM {FORM} r JOIN core.company c ON c.id=r.company_id WHERE c.organization_id=:org'),{'org':org}).mappings().all()
    if len(rows)!=len(expected) or {r['id'] for r in rows}!=set(expected):raise ValueError('Report SQL cardinality mismatch')
    for row in rows:
        for k,v in expected[row['id']].items():
            match=json_equal(strict_json(row[k]),strict_json(v)) if k in JSON_COLS else rb.equal(row[k],v)
            if not match:raise ValueError('Report SQL readback mismatch: '+k)
    return {'rows_checked':len(rows),'fields_checked':len(rows)*len(COLS)}


def postgres_synthetic(plan,url):
    u=make_url(url)
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or u.drivername!='postgresql+psycopg' or not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}',u.database or '') or u.host!='127.0.0.1' or u.query:raise ValueError('Local disposable PostgreSQL recipe required')
    engine=create_engine(u,hide_parameters=True)
    try:
        with engine.connect() as conn:
            tx=conn.begin()
            try:
                if conn.execute(text('SELECT current_database()')).scalar_one()!=u.database or any(n.startswith('pilot_') for n in inspect(conn).get_table_names(schema='public')):raise ValueError('Invalid synthetic target')
                org,company,periods=synthetic_target(conn,plan)
                proof=verify(conn,org,insert_reports(conn,company,expected_values(conn,plan,org,company,periods)))
            finally:tx.rollback()
        return {**proof,'rolled_back':True,'postgresql_executed':True,'production_authorized':False}
    finally:engine.dispose()


# V5.1. A single authenticated report batch on the dedicated local recipe.
# The historical capture revision is distinct from the workspace head.
REPORT_MAP = 'pilot_bridge.report_snapshot_identity'
REPORT_GUARD = 'pilot_bridge.reject_report_snapshot_identity_mutation'
LINK_FIELDS = ('workspace_id', 'company_id', 'head_revision', 'state_sha256',
               'source_report_id', 'capture_source_revision', 'payload_sha256',
               'target_report_id', 'target_period_id', 'report_revision')


def _complete_plan(snap, workspace):
    plan = prepare(snap, workspace)
    counts = plan['report']['counts']
    if not plan['rows'] or len(plan['rows']) + counts.get('archived_preserve', 0) != counts['source_rows']:
        raise ValueError('Every active report must have a verified receipt and unambiguous period')
    return plan


def _report_context(conn, snap, workspace):
    from . import unified_read, normalized_bridge
    item = snap['workspaces'][workspace]
    state, revision = item['state'], item['revision']
    plan = _complete_plan(snap, workspace)
    unified_read.read_verified(conn, state, workspace, revision)
    company_row = next(r for r in plan['base'] if r['table'] == 'core.company')
    org, company = conn.execute(text(
        'SELECT c.organization_id,c.id FROM core.company c JOIN pilot_bridge.projection_manifest m '
        'ON m.company_id=c.id WHERE m.workspace_id=:w AND m.source_revision=:r'),
        {'w': workspace, 'r': revision}).one()
    periods = dict(conn.execute(text(
        "SELECT source_id,target_id FROM pilot_bridge.source_map WHERE workspace_id=:w "
        "AND source_revision=:r AND target_table='core.period'"),
        {'w': workspace, 'r': revision}).all())
    values = _expected_values(conn, plan, org, company, periods, company_row['values']['code'],
                              sealed_anchor=True)
    context = dict(workspace_id=workspace, company_id=company, head_revision=revision,
                   state_sha256=normalized_bridge.state_digest(state))
    return org, context, plan['rows'], values


def _links(conn, prepared):
    """Recover SQL identity by the unique business key, never by insertion order."""
    org, context, sources, values = prepared
    targets = conn.execute(text(
        'SELECT id,period_id,report_code,revision FROM reporting.report_snapshot '
        'WHERE company_id=:company'), {'company': context['company_id']}).all()
    ids = {(period, code, rev): rid for rid, period, code, rev in targets}
    if len(ids) != len(targets) or len(ids) != len(sources):
        raise ValueError('Unexpected stored report inventory')
    expected, links = {}, []
    for source, value in zip(sources, values, strict=True):
        target = ids.pop((value['period_id'], value['report_code'], value['revision']), None)
        if target is None:
            raise ValueError('Missing stored report revision')
        expected[target] = value
        links.append(dict(**context, source_report_id=source['source_id'],
            capture_source_revision=source['source_revision'], payload_sha256=source['payload_sha256'],
            target_report_id=target, target_period_id=value['period_id'], report_revision=value['revision']))
    verify(conn, org, expected)
    return sorted(links, key=lambda row: row['source_report_id'])


def _verify_links(conn, prepared):
    from .normalized_bridge import state_digest
    expected = _links(conn, prepared)
    actual = conn.execute(text('SELECT ' + ','.join(LINK_FIELDS) + ' FROM ' + REPORT_MAP)).mappings()
    if sorted((dict(row) for row in actual), key=lambda row: row['source_report_id']) != expected:
        raise ValueError('Historical report link mismatch')
    guarded = conn.execute(text(
        "SELECT count(*) FROM pg_catalog.pg_trigger WHERE tgrelid=to_regclass(:t) "
        "AND tgname='report_snapshot_identity_immutable' AND tgfoid=to_regprocedure(:f) "
        "AND tgenabled='O' AND tgtype=62 AND NOT tgisinternal"),
        {'t': REPORT_MAP, 'f': REPORT_GUARD+'()'}).scalar_one()
    if guarded != 1:
        raise ValueError('Missing historical report identity protection')
    return dict(reports_verified=len(expected), fields_verified=len(expected)*len(COLS),
                mapping_sha256=state_digest(expected), approvals_transferred=False,
                historical_results_recomputed=False, production_authorized=False)


def _write_reports(conn, prepared):
    org, context, _, values = prepared
    verify(conn, org, insert_reports(conn, context['company_id'], values))
    links = _links(conn, prepared)
    conn.execute(text(f"""CREATE TABLE {REPORT_MAP} (
        workspace_id text NOT NULL, company_id bigint NOT NULL, head_revision integer NOT NULL,
        state_sha256 text NOT NULL CHECK (length(state_sha256)=64),
        source_report_id text NOT NULL CHECK(length(source_report_id)>0),
        capture_source_revision integer NOT NULL CHECK(capture_source_revision>=0 AND capture_source_revision<head_revision),
        payload_sha256 text NOT NULL CHECK(length(payload_sha256)=64),
        target_report_id bigint NOT NULL, target_period_id bigint NOT NULL,
        report_revision integer NOT NULL CHECK(report_revision>0),
        PRIMARY KEY(workspace_id,source_report_id), UNIQUE(company_id,target_report_id),
        FOREIGN KEY(workspace_id,company_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id),
        FOREIGN KEY(company_id,target_report_id) REFERENCES reporting.report_snapshot(company_id,id),
        FOREIGN KEY(company_id,target_period_id) REFERENCES core.period(company_id,id))"""))
    conn.execute(text('REVOKE ALL ON ' + REPORT_MAP + ' FROM PUBLIC'))
    conn.execute(text('INSERT INTO ' + REPORT_MAP + ' (' + ','.join(LINK_FIELDS) +
                      ') VALUES (' + ','.join(':'+k for k in LINK_FIELDS) + ')'), links)
    conn.execute(text("CREATE FUNCTION " + REPORT_GUARD + "() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS "
                      "'BEGIN RAISE EXCEPTION ''Historical report identity sealed'' USING ERRCODE=''55000''; END;'"))
    conn.execute(text('REVOKE ALL ON FUNCTION ' + REPORT_GUARD + '() FROM PUBLIC'))
    conn.execute(text('CREATE TRIGGER report_snapshot_identity_immutable BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE '
                      'ON ' + REPORT_MAP + ' FOR EACH STATEMENT EXECUTE FUNCTION ' + REPORT_GUARD + '()'))
    conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
    return _verify_links(conn, prepared)


def _archive_batch(conn, archive, scratch, source, workspace, revision, *, write=False):
    from . import normalized_journal_rehearsal as journal
    from .migration_preservation import verified_journal_snapshot
    journal._guard(conn)
    if conn.dialect.name != 'postgresql' or conn.in_nested_transaction():
        raise ValueError('Dedicated local PostgreSQL transaction required')
    if (conn.engine.url.drivername != 'postgresql+psycopg'
            or conn.connection.driver_connection.info.hostaddr != '127.0.0.1'
            or conn.execute(text('SELECT current_user,session_user')).one() != ('diavifin_test','diavifin_test')):
        raise ValueError('Unexpected report recipe connection')
    mode = conn.execute(text("SELECT current_setting('transaction_read_only')")).scalar_one()
    if mode != ('off' if write else 'on'):
        raise ValueError('Invalid report transaction mode')
    if write:
        if not conn.execute(text('SELECT pg_try_advisory_xact_lock(17462108, 501)')).scalar_one():
            raise ValueError('Another publication is in progress')
        conn.execute(text('LOCK TABLE pilot_bridge.projection_manifest, pilot_bridge.source_map, '
                          'core.company, core.fiscal_year, core.period, reporting.report_snapshot '
                          'IN SHARE ROW EXCLUSIVE MODE NOWAIT'))
        if conn.execute(text('SELECT to_regclass(:t) IS NOT NULL'), {'t': REPORT_MAP}).scalar_one():
            raise ValueError('Report identity registry already exists')
    with verified_journal_snapshot(archive, scratch, source, workspace, revision) as (snap, _, evidence):
        prepared = _report_context(conn, snap, workspace)
        result = _write_reports(conn, prepared) if write else _verify_links(conn, prepared)
        return dict(**result, archive_sha256=evidence['archive_sha256'],
                    source_sha256=evidence['source_sha256'], source_revision=revision)


def _recipe_engine(engine):
    """Refuse other endpoints before opening a database connection."""
    url = engine.url
    if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1'
            or url.drivername != 'postgresql+psycopg' or url.host != '127.0.0.1'
            or url.database != 'diavifin_test_rc301_v4_migration' or url.query
            or url.username != 'diavifin_test' or not url.port or not 1024 <= url.port <= 65535
            or any(os.getenv(k) for k in ('PGHOSTADDR','PGSERVICE','PGOPTIONS'))):
        raise ValueError('Dedicated local report recipe required')


def verify_from_archive(engine, archive, scratch, source, workspace, expected_revision):
    """Rebuild the expected draft set from a verified private copy, without writes."""
    _recipe_engine(engine)
    with engine.begin() as conn:
        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        return _archive_batch(conn, archive, scratch, source, workspace, expected_revision)


def publish_from_archive(engine, archive, scratch, source, workspace, expected_revision, *,
                         confirm_disposable=False):
    """Single synthetic PostgreSQL batch after unified projection, before journal drafts."""
    if confirm_disposable is not True or engine.dialect.name != 'postgresql':
        raise ValueError('Explicit disposable PostgreSQL recipe confirmation required')
    args = (archive, scratch, source, workspace, expected_revision)
    _recipe_engine(engine)
    with engine.begin() as conn:
        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
        written = _archive_batch(conn, *args, write=True)
    engine.dispose()
    try:
        checked = verify_from_archive(engine, *args)
        if checked != written:
            raise ValueError('Reopened report batch differs from committed proof')
    except Exception as exc:
        raise RuntimeError('Report batch committed but unverified. Quarantine the disposable target. Do not retry.') from exc
    return dict(**checked, publication_committed=True, fresh_connection_verified=True,
                source_of_truth='pilot_register')

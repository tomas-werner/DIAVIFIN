"""Draft-only normalized analytical candidates in a dedicated disposable PG recipe.

A source lock and independent native audit are mandatory before writing. The
original ledger and approval history remain authoritative; no production writes.
"""
import os
from decimal import Decimal
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from . import collaboration as c, normalized_allocation_links as links
from . import allocation_migration as migration, actual_intake_preview as a
from . import normalized_bridge as bridge

DB='diavifin_test_allocation_normalized'
TABLES=('manifest','receipt','line')
ORDER={'manifest':'revision','receipt':'source_receipt_id','line':'source_receipt_id,split_number'}


def guard(conn):
    if conn.dialect.name!='postgresql' or conn.execute(text('SELECT current_database()')).scalar_one()!=DB:
        raise ValueError('Dedicated normalized candidate recipe required')
    if not conn.execute(text("""SELECT to_regclass('allocation_candidate.manifest') IS NOT NULL
        AND to_regclass('public.pilot_records') IS NULL""")).scalar_one():
        raise ValueError('Candidate migration or isolated target missing')


def expected(conn,state,wid,revision,company,cid,audit):
    guard(conn)
    inventory=migration.prepare(state,cid,revision)
    if (audit.get('history_verified') is not True or inventory['status']!='inventory_prepared'
        or any(audit.get(k)!=inventory[k] for k in ('source_revision','source_state_sha256','receipt_manifest_sha256'))):
        raise ValueError('Candidate audit proof differs from source')
    rec=c.record_map(state)
    resolved=[]
    proof=links.verify(conn,state,wid,revision,company,cid,collect=resolved)
    if proof['status'] not in ('verified_candidate','no_active_receipts'):
        raise ValueError('Candidate mapping is blocked')
    scope=dict(workspace_id=wid,company_id=company,revision=revision)
    receipts={};lines=[]
    for rid,n,lid,eid,ids,debit,credit in resolved:
        v=rec[rid][1]['values'];split=v['source_splits'][n-1]
        r=dict(scope,source_receipt_id=rid,receipt_digest=v['receipt_digest'],
            fiscal_year_id=ids['source_year_id'],period_id=ids['source_period_id'],
            scenario_id=ids['source_scenario_id'],plan_type=v['selection']['plan_type'],validation_status='draft')
        if rid in receipts and receipts[rid]!=r:raise ValueError('Candidate receipt scope mismatch')
        receipts[rid]=r
        lines.append(dict(scope,source_receipt_id=rid,split_number=n,source_line_id=lid,source_entry_id=eid,
            account_id=ids['account_id'],project_id=ids['project_id'],cost_center_id=ids['cost_center_id'],
            batch_id=ids['source_batch_id'],debit=Decimal(debit),credit=Decimal(credit),
            source_line_sha256=split['source_sha256'],justification=split['justification']))
    if len(receipts)!=inventory['active_approved_receipts']:raise ValueError('Candidate receipt coverage mismatch')
    manifest=dict(scope,source_state_sha256=bridge.state_digest(state),
        receipt_manifest_sha256=inventory['receipt_manifest_sha256'],
        audit_chain_sha256=audit['audit_chain_sha256'],mapping_sha256=a.digest(resolved),
        audit_events_verified=audit['audit_events_verified'],receipt_count=len(receipts),line_count=len(lines),
        active_debit=sum((x['debit'] for x in lines),Decimal('0.00')),
        active_credit=sum((x['credit'] for x in lines),Decimal('0.00')))
    return dict(manifest=[manifest],receipt=list(receipts.values()),line=lines)


def verify(conn,bundle):
    guard(conn)
    h=bundle['manifest'][0];scope={k:h[k] for k in ('workspace_id','company_id','revision')}
    for table in TABLES:
        rows=bundle[table];cols=tuple(rows[0]) if rows else ('source_receipt_id',)
        got=[dict(x) for x in conn.execute(text('SELECT '+','.join(cols)+' FROM allocation_candidate.'+table+
            ' WHERE workspace_id=:workspace_id AND company_id=:company_id AND revision=:revision ORDER BY '+ORDER[table]),scope).mappings()]
        keys=ORDER[table].split(',')
        if got!=sorted(rows,key=lambda x:tuple(x[k] for k in keys)):raise ValueError('Candidate exact readback mismatch: '+table)
    return dict(receipt_count=h['receipt_count'],line_count=h['line_count'],active_debit=format(h['active_debit'],'.2f'),
        active_credit=format(h['active_credit'],'.2f'),audit_events_verified=h['audit_events_verified'],
        mapping_sha256=h['mapping_sha256'],exact_readback=True,validation_status='draft',
        official_posting=False,approvals_transferred=False,production_authorized=False)


def rehearse(source_conn,state,wid,revision,cid,target_url):
    """Caller holds source workspace lock. Target publication is one transaction."""
    url=make_url(target_url)
    if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or url.drivername!='postgresql+psycopg'
        or url.host!='127.0.0.1' or url.database!=DB or url.query):
        raise ValueError('Explicit dedicated loopback PostgreSQL recipe required')
    audit=migration.audit(source_conn,wid,state,cid,revision)
    engine=create_engine(url,hide_parameters=True)
    try:
        with engine.begin() as conn:
            guard(conn)
            company=conn.execute(text('SELECT company_id FROM ledger_projection.binding WHERE workspace_id=:w AND source_company_id=:s'),dict(w=wid,s=cid)).scalar_one()
            bundle=expected(conn,state,wid,revision,company,cid,audit)
            for table in TABLES:
                rows=bundle[table]
                if rows:
                    cols=tuple(rows[0])
                    conn.execute(text('INSERT INTO allocation_candidate.'+table+' ('+','.join(cols)+') VALUES ('+','.join(':'+k for k in cols)+')'),rows)
            proof=verify(conn,bundle)
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            result=verify(conn,expected(conn,state,wid,revision,company,cid,audit))
            if proof!=result:raise ValueError('Candidate post-commit readback differs')
        return dict(proof,post_commit_readback=True)
    finally:
        engine.dispose()

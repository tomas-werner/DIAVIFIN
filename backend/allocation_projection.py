"""Isolated PostgreSQL evidence transfer, not official normalized accounting.

The caller captures a consistent synthetic pilot transaction. Source identity,
historical status and audit payloads are preserved; native approval, identity
mapping, source-map FKs and production reporting remain separate work.
"""
import json
import os
from collections import defaultdict
from decimal import Decimal
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from . import collaboration as c, actual_allocation_store as store
from . import actual_intake_preview as a, allocation_migration as migration

DB='diavifin_test_allocation_projection'
TABLES=('snapshot','receipt','split','event')


def amount(value):
    q=Decimal(str(value))
    if not q.is_finite() or not 0<=q<10**20 or q!=q.quantize(Decimal('.01')):
        raise ValueError('Non exact analytical amount')
    return q.quantize(Decimal('.01'))


def capture(conn,wid,state,cid,revision):
    """Call inside the same source lock used by the migration audit."""
    report=migration.audit(conn,wid,state,cid,revision)
    if report['status']!='inventory_prepared':
        raise ValueError('Active analytical source is blocked')
    rec=c.record_map(state)
    _,retired=store.withdrawals(rec)
    scope=dict(workspace_id=wid,revision=revision)
    receipts=[];splits=[];events=[]
    active=defaultdict(lambda:[Decimal('0.00'),Decimal('0.00')])
    for rid,(form,row) in sorted(rec.items()):
        if form not in store.FORMS:continue
        v=row['values']
        status='cancelled' if row.get('deleted') else 'withdrawn' if rid in retired else row['status']
        is_allocation=form==store.FORM
        receipts.append(dict(scope,receipt_id=rid,form_code=form,source_status=status,
            source_year_id=row['year'],source_period_id=v['selection']['period_id'] if is_allocation else v['period_id'],
            receipt_digest=v['receipt_digest'],source_version=row['version'],
            target_receipt_id=None if is_allocation else v['target_id'],
            target_receipt_digest=None if is_allocation else v['target_digest'],payload=c.dumps(row)))
        if not is_allocation:continue
        for n,s in enumerate(v['source_splits'],1):
            db,cr=amount(s['debit']),amount(s['credit'])
            if (db>0)==(cr>0):raise ValueError('Invalid split side')
            splits.append(dict(scope,receipt_id=rid,split_number=n,source_line_id=s['source_line_id'],
                source_entry_id=s['entry_id'],source_batch_id=s['source_batch_id'],
                source_account_id=s['account_id'],source_project_id=s['project_id'],source_cost_center_id=s['cost_center_id'],
                debit=db,credit=cr,source_sha256=s['source_sha256'],payload=c.dumps(s)))
            if status=='approved':
                active[s['source_line_id']][0]+=db;active[s['source_line_id']][1]+=cr
    for lid,totals in active.items():
        v=rec[lid][1]['values']
        if totals!=[amount(v['debit']),amount(v['credit'])]:
            raise ValueError('Active split does not reconcile to source line')
    ev=c.record_events
    for x in conn.execute(select(ev).where(ev.c.workspace_id==wid,ev.c.form_code.in_(store.FORMS))
                          .order_by(ev.c.record_id,ev.c.revision)).mappings():
        events.append(dict(scope,receipt_id=x['record_id'],event_revision=x['revision'],
            actor_id=x['actor_id'],event_action=x['action'],event_created=x['created'],payload=x['payload']))
    if (len(receipts),len(splits),len(events),len(active))!=(report['receipt_count'],report['historical_split_count'],report['audit_events_verified'],report['active_source_lines']):
        raise ValueError('Capture differs from verified inventory')
    snapshot=dict(scope,source_company_id=cid,source_state_sha256=report['source_state_sha256'],
        receipt_manifest_sha256=report['receipt_manifest_sha256'],audit_chain_sha256=report['audit_chain_sha256'],
        receipt_count=len(receipts),split_count=len(splits),event_count=len(events),
        active_debit=sum((v[0] for v in active.values()),Decimal('0.00')),
        active_credit=sum((v[1] for v in active.values()),Decimal('0.00')))
    return dict(snapshot=[snapshot],receipt=receipts,split=splits,event=events)


def target_engine(value):
    url=make_url(value)
    if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or url.drivername!='postgresql+psycopg'
        or url.host!='127.0.0.1' or url.database!=DB or url.query):
        raise ValueError('Explicit dedicated loopback PostgreSQL recipe required')
    return create_engine(url,hide_parameters=True)


def guard(conn):
    if conn.dialect.name!='postgresql' or conn.execute(text('SELECT current_database()')).scalar_one()!=DB:
        raise ValueError('Target database identity mismatch')
    ok=conn.execute(text("""SELECT to_regclass('allocation_projection.snapshot') IS NOT NULL
        AND to_regclass('public.pilot_records') IS NULL AND to_regnamespace('core') IS NULL""")).scalar_one()
    if not ok:raise ValueError('Dedicated evidence schema required')


def insert_rows(conn,table,rows):
    if table not in TABLES:raise ValueError('Unknown projection table')
    if not rows:return
    # All identifiers derive exclusively from the private capture implementation.
    cols=tuple(rows[0])
    sql=text('INSERT INTO allocation_projection.'+table+' ('+','.join(cols)+') VALUES ('+','.join(':'+k for k in cols)+')')
    conn.execute(sql,rows)


def verify(conn,bundle):
    """Exact readback of every transferred field, including historic payloads."""
    guard(conn)
    h=bundle['snapshot'][0];scope={k:h[k] for k in ('workspace_id','revision')}
    order={'snapshot':'revision','receipt':'receipt_id','split':'receipt_id,split_number','event':'receipt_id,event_revision'}
    for table in TABLES:
        expected=bundle[table]
        cols=tuple(expected[0]) if expected else ()
        fields=','.join(cols) if cols else 'receipt_id'
        actual=[dict(x) for x in conn.execute(text('SELECT '+fields+' FROM allocation_projection.'+table+' WHERE workspace_id=:workspace_id AND revision=:revision ORDER BY '+order[table]),scope).mappings()]
        keycols=order[table].split(',')
        if actual!=sorted(expected,key=lambda row:tuple(row[k] for k in keycols)):
            raise ValueError('Analytical projection exact readback mismatch: '+table)
    return dict(receipt_count=h['receipt_count'],split_count=h['split_count'],event_count=h['event_count'],
        active_debit=format(h['active_debit'],'.2f'),active_credit=format(h['active_credit'],'.2f'),
        exact_readback=True,source_identities_preserved=True,mapping_checked=False,
        normalized_business_rows_written=0,approvals_transferred=False,production_authorized=False)


def rehearse(source_conn,wid,state,cid,revision,target_url):
    """Capture verified evidence and write/read all rows in one disposable transaction."""
    bundle=capture(source_conn,wid,state,cid,revision)
    engine=target_engine(target_url)
    try:
        with engine.begin() as conn:
            guard(conn)
            for table in TABLES:insert_rows(conn,table,bundle[table])
            proof=verify(conn,bundle)
        # Re-read after the commit in a separate read-only transaction.
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            result=verify(conn,bundle)
            if result!=proof:raise ValueError('Committed projection diverges')
        return dict(proof,post_commit_readback=True)
    finally:
        engine.dispose()

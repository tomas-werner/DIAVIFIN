"""V5 analytical allocation migration preflight. Evidence only, no target writes.

Historical receipts (including cancelled and withdrawn ones) are preserved even
when their accounting source is no longer eligible for analytical reporting.
Never promote a pilot approval into the normalized database.
"""
from collections import Counter
import json
from fastapi import HTTPException
from sqlalchemy import select
from . import collaboration as c, accounting_ledger as l
from . import actual_allocation_store as store, actual_intake_preview as a

MAX_EVENTS=10000


def prepare(state,company,revision,*,mapped=None,ledger_lines=None):
    """Classify every receipt and check current active allocations separately."""
    if type(revision) is not int or revision<0:
        raise ValueError('Invalid source revision')
    if (mapped is None)!=(ledger_lines is None):raise ValueError('Incomplete mapping inventory')
    rec=c.record_map(state)
    if len(rec)!=sum(len(rows) for rows in state['rows'].values()):
        raise ValueError('Duplicate source identity')
    try:
        allocations=store.inventory(rec)
        withdrawals,retired=store.withdrawals(rec)
        rows=[(store.FORM,r,v) for r,v in allocations]+[(store.WITHDRAWAL_FORM,r,v) for r,v,_ in withdrawals]
        counts=Counter();active=0;valid=0;stale=0;unmapped=0;split_count=0;active_sources=set()
        manifest=[]
        for form,row,v in sorted(rows,key=lambda x:(x[0],x[1]['id'])):
            if row.get('company')!=company or v['source_revision']>revision:
                raise ValueError('Allocation outside source company or revision')
            status='cancelled' if row.get('deleted') else 'withdrawn' if row['id'] in retired else row['status']
            counts[form+'.'+status]+=1
            manifest.append([form,row['id'],status,a.digest(row),v['receipt_digest']])
            if form!=store.FORM:continue
            split_count+=len(v['source_splits'])
            if status!='approved':continue
            active+=1
            active_sources.update(x['line_id'] for x in v['assignments'])
            try:
                store.month(state,company,v['selection']['period_id'],open_required=False)
                store.recalculate(state,company,revision,v)
            except HTTPException as exc:
                if exc.status_code not in (404,409,422):raise
                stale+=1
                continue
            valid+=1
            if mapped is not None and ledger_lines is not None:
                refs={row['year'],v['selection']['scenario_id'],v['selection']['period_id']}
                for split in v['source_splits']:
                    refs.update(split[k] for k in ('account_id','project_id','cost_center_id'))
                sources={x['line_id'] for x in v['assignments']}
                if not refs<=mapped or not sources<=ledger_lines:unmapped+=1
    except HTTPException as exc:
        raise ValueError('Invalid analytical allocation evidence') from exc
    return dict(status='blocked_source' if stale else 'blocked_mapping' if unmapped else 'inventory_prepared',
                source_revision=revision,source_state_sha256=a.digest(state),
                receipt_count=len(rows),allocation_count=len(allocations),withdrawal_count=len(withdrawals),
                counts=dict(sorted(counts.items())),historical_split_count=split_count,
                active_approved_receipts=active,current_valid_receipts=valid,stale_active_receipts=stale,
                active_source_lines=len(active_sources),unmapped_active_receipts=unmapped if mapped is not None and ledger_lines is not None else None,
                mapping_checked=mapped is not None and ledger_lines is not None,
                receipt_manifest_sha256=a.digest(manifest),history_verified=False,
                target_rows_written=0,approvals_transferred=False,production_authorized=False)


def audit(conn,wid,state,company,revision):
    """Verify native event history and the independent source revision snapshots.

    Caller must hold a consistent workspace transaction, and must not expose
    this function to a restricted or cross-company reader.
    """
    head=conn.execute(select(c.spaces.c.revision,c.spaces.c.company_id,c.spaces.c.state).where(c.spaces.c.id==wid)).mappings().one_or_none()
    if head is None or head['revision']!=revision or head['company_id']!=company or json.loads(head['state'])!=state:
        raise ValueError('Allocation audit requires current locked source')
    report=prepare(state,company,revision)
    rec=c.record_map(state)
    rows={rid:(form,r) for rid,(form,r) in rec.items() if form in store.FORMS}
    ev=c.record_events;idx=c.record_index;ver=c.versions
    events=list(conn.execute(select(ev).where(ev.c.workspace_id==wid,ev.c.form_code.in_(store.FORMS))
                  .order_by(ev.c.revision,ev.c.record_id).limit(MAX_EVENTS+1)).mappings())
    if len(events)>MAX_EVENTS or {e['record_id'] for e in events}!=set(rows):
        raise ValueError('Incomplete or oversized allocation event inventory')
    if len(events)!=sum(r['version'] for _,r in rows.values()):
        raise ValueError('Allocation event count mismatch')
    index={r['record_id']:r for r in conn.execute(select(idx).where(idx.c.workspace_id==wid,idx.c.form_code.in_(store.FORMS))).mappings()}
    if set(index)!=set(rows):
        raise ValueError('Allocation index inventory mismatch')
    version_count=0;prior_rev=None;historic={};last={};chain=[]
    for event in events:
        rid=event['record_id'];form,row=rows[rid];rev=event['revision']
        if not 0<=rev<=revision or event['form_code']!=form:
            raise ValueError('Allocation event revision or form mismatch')
        if rev!=prior_rev:
            version=conn.execute(select(ver.c.actor_id,ver.c.state).where(ver.c.workspace_id==wid,ver.c.revision==rev)).mappings().one_or_none()
            if version is None:raise ValueError('Missing source revision')
            historic=c.record_map(json.loads(version['state']))
            actor=version['actor_id'];prior_rev=rev;version_count+=1
        payload=json.loads(event['payload'])
        # Event and version clocks are sampled separately by commit_workspace.
        # Compare actor and exact payload; do not assume equal timestamps.
        if actor!=event['actor_id'] or historic.get(rid)!=(form,payload):
            raise ValueError('Allocation event differs from source revision')
        if rid not in last and (event['action']!='create' or rev!=row['values']['source_revision']+1):
            raise ValueError('Allocation creation revision mismatch')
        last[rid]=rev
        chain.append([rid,rev,event['action'],event['actor_id'],event['created'],a.digest(payload)])
    for rid,(form,row) in rows.items():
        ix=index[rid]
        if (ix['form_code']!=form or ix['revision']!=last[rid] or ix['company_id']!=company
            or ix['fiscal_year_id']!=row['year'] or ix['status']!=row['status']
            or bool(ix['deleted'])!=bool(row.get('deleted')) or json.loads(ix['payload'])!=row):
            raise ValueError('Allocation index differs from canonical receipt')
        try:store.history(conn,wid,row,form)
        except HTTPException as exc:raise ValueError('Allocation approval history invalid') from exc
    return {**report,'history_verified':True,'audit_events_verified':len(events),
            'audit_chain_sha256':a.digest(chain),'independent_revisions_verified':version_count}

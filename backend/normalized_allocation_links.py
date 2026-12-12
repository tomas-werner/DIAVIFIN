"""Read-only mapping proof for active analytical receipts on a combined recipe.

The normalized journal projection is evidence, not statutory posting.
Historical or withdrawn receipts are excluded from active mapping, not erased.
Call only after the combined projection's exact readback in the same transaction.
"""
from collections import defaultdict
from decimal import Decimal
from sqlalchemy import text
from . import collaboration as c, actual_allocation_store as store
from . import allocation_migration as migration, actual_intake_preview as a
from . import normalized_bridge as bridge

REFS={'source_year_id':'core.fiscal_year','source_period_id':'core.period',
      'source_scenario_id':'planning.scenario','account_id':'accounting.account',
      'project_id':'core.project','cost_center_id':'core.cost_center',
      'source_batch_id':'imports.batch'}


def verify(conn,state,workspace,revision,company,source_company,*,collect=None):
    rec=c.record_map(state)
    inventory=migration.prepare(state,source_company,revision)
    if inventory['status']!='inventory_prepared':
        return dict(status='blocked_source',active_receipts=inventory['active_approved_receipts'],
                    links_verified=0,production_authorized=False)
    if inventory['active_approved_receipts']==0:
        return dict(status='no_active_receipts',active_receipts=0,links_verified=0,
                    history_verified=False,production_authorized=False)
    scope=dict(w=workspace,r=revision,c=company)
    snapshot=conn.execute(text('''SELECT s.company_id,s.source_sha256,b.source_company_id
      FROM ledger_projection.snapshot s JOIN ledger_projection.binding b
        ON (s.workspace_id,s.company_id)=(b.workspace_id,b.company_id)
      JOIN ledger_projection.seal z ON (s.workspace_id,s.company_id,s.revision)=(z.workspace_id,z.company_id,z.revision)
      WHERE s.workspace_id=:w AND s.revision=:r'''),scope).mappings().one_or_none()
    if snapshot is None or (snapshot['company_id'],snapshot['source_company_id'],snapshot['source_sha256'])!=(company,source_company,bridge.state_digest(state)):
        raise ValueError('Analytical mapping snapshot identity mismatch')
    rows=conn.execute(text('''SELECT source_id,target_id,target_table,source_revision,source_status,row_sha256
        FROM pilot_bridge.source_map WHERE workspace_id=:w'''),scope).mappings().all()
    mapped={r['source_id']:r for r in rows}
    if len(mapped)!=len(rows) or any(r['source_revision']!=revision for r in rows):
        raise ValueError('Analytical mapping revision mismatch')
    _,retired=store.withdrawals(rec)
    active=[(row,v) for row,v in store.inventory(rec) if row['status']=='approved' and not row.get('deleted') and row['id'] not in retired]
    cache={};missing=set();links=[];totals=defaultdict(lambda:[Decimal(0),Decimal(0)])
    def target(sid,table):
        key=(sid,table)
        if key in cache:return cache[key]
        m=mapped.get(sid)
        if m is None:
            missing.add(key);return None
        if m['target_table']!=table or rec.get(sid,(None,None))[0]!=table:
            raise ValueError('Analytical mapping reference type mismatch')
        source=rec[sid][1]
        if source.get('deleted') or source.get('company')!=source_company or m['source_status']!=source['status'] or m['row_sha256'].strip()!=bridge.state_digest(source):
            raise ValueError('Analytical mapping reference proof mismatch')
        # table is from the fixed REFS dictionary, never an input identifier.
        got=conn.execute(text('SELECT id FROM '+table+' WHERE company_id=:c AND id=:i'),dict(c=company,i=m['target_id'])).scalar_one_or_none()
        if got is None:raise ValueError('Analytical mapping reference outside company')
        cache[key]=got
        return got
    journal=conn.execute(text('''SELECT l.source_line_id,l.source_entry_id,l.account_id,l.debit,l.credit,e.accounting_date,e.period_id
       FROM ledger_projection.line l JOIN ledger_projection.entry e
         ON (l.workspace_id,l.company_id,l.revision,l.source_entry_id)=(e.workspace_id,e.company_id,e.revision,e.source_entry_id)
       WHERE l.workspace_id=:w AND l.company_id=:c AND l.revision=:r'''),scope).mappings().all() if active else []
    by_line={x['source_line_id']:x for x in journal}
    if len(by_line)!=len(journal):raise ValueError('Duplicate projected journal line')
    for row,v in sorted(active,key=lambda pair:pair[0]['id']):
        s=v['selection'];p=rec[s['period_id']][1]['values']
        common={'source_year_id':row['year'],'source_period_id':s['period_id'],'source_scenario_id':s['scenario_id']}
        resolved={k:target(sid,REFS[k]) for k,sid in common.items()}
        for n,x in enumerate(v['source_splits'],1):
            ids={**resolved,**{k:target(x[k],REFS[k]) for k in ('account_id','project_id','cost_center_id','source_batch_id')}}
            line=by_line.get(x['source_line_id'])
            if line is None:
                missing.add((x['source_line_id'],'ledger_projection.line'));continue
            if (line['source_entry_id']!=x['entry_id'] or (ids['account_id'] is not None and line['account_id']!=ids['account_id'])
                or (ids['source_period_id'] is not None and line['period_id']!=ids['source_period_id'])
                or not p['start_date']<=str(line['accounting_date'])<=p['end_date']):
                raise ValueError('Analytical mapping journal identity mismatch')
            source=rec[x['source_line_id']][1]
            if a.digest(source)!=x['source_sha256']:
                raise ValueError('Analytical mapping source proof mismatch')
            db,cr=Decimal(x['debit']),Decimal(x['credit'])
            totals[x['source_line_id']][0]+=db;totals[x['source_line_id']][1]+=cr
            links.append([row['id'],n,x['source_line_id'],x['entry_id'],ids,format(db,'.2f'),format(cr,'.2f')])
    for lid,(debit,credit) in totals.items():
        line=by_line[lid]
        if (debit,credit)!=(Decimal(str(line['debit'])),Decimal(str(line['credit']))):
            raise ValueError('Analytical mapping amount mismatch')
    if collect is not None and not missing:collect.extend(links)
    # Never present a partially linked report as ready; historical proof remains in pilot.
    return dict(status='blocked_mapping' if missing else 'verified_candidate',
                active_receipts=len(active),links_verified=0 if missing else len(links),
                unresolved_references=len(missing),active_source_lines=len(totals),
                active_debit=format(sum((v[0] for v in totals.values()),Decimal(0)),'.2f'),
                active_credit=format(sum((v[1] for v in totals.values()),Decimal(0)),'.2f'),
                mapping_sha256=None if missing else a.digest(links),
                history_verified=False,historical_approvals_transferred=False,normalized_business_rows_written=0,
                production_authorized=False)

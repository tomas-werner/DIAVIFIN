"""Offline transformation evidence, not an executable SQL migration or a backup.
Rebuild from a private frozen SQLite copy. No database target or HTTP access.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext, ROUND_HALF_UP
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
from contextlib import closing

from backend import (unified_projection as unified, migration_readback as readback,
                     legacy_normalization as legacy, normalized_bridge as bridge,
                     migration_preservation as preservation, accounting_ledger as ledger)
from backend.cloud_backup import private_dir
from backend.cutover_readiness import write_private_report
from backend.recovery_drill import fingerprint
from tools.v5_rc061_migration import mapping

VERSION = 'diavifin.v5.rc062.transfer-plan.v1'


def canonical(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(x):
    return hashlib.sha256(canonical(x).encode('utf-8')).hexdigest()


def encoded(x):
    # Tagged scalars avoid loss of exact decimals, date types and leading zeros.
    if x is None: return ['null']
    if type(x) is bool: return ['boolean', x]
    if type(x) is int: return ['integer', str(x)]
    if isinstance(x, Decimal):
        if not x.is_finite(): raise ValueError('Nonfinite decimal')
        return ['decimal', str(x)]
    if isinstance(x, datetime): return ['datetime', x.isoformat()]
    if isinstance(x, date): return ['date', x.isoformat()]
    if type(x) is float:
        if not math.isfinite(x): raise ValueError('Nonfinite float')
        return ['binary64', x.hex()]
    if isinstance(x, str): return ['text', x]
    if isinstance(x, dict):
        if any(not isinstance(k, str) for k in x): raise ValueError('Nontext JSON key')
        return ['object', {k: encoded(v) for k, v in sorted(x.items())}]
    if isinstance(x, (list, tuple)): return ['array', [encoded(v) for v in x]]
    raise TypeError('Unsupported transformation type')


def same_value(raw, prepared):
    if encoded(raw) == encoded(prepared): return 'exact_value'
    if isinstance(prepared, Decimal) and type(raw) in (int, float, str):
        try:
            if Decimal(str(raw)) == prepared: return 'exact_normalization'
        except (InvalidOperation, ValueError): pass
    if isinstance(prepared, (date, datetime)) and type(raw) is str and raw == prepared.isoformat():
        return 'exact_normalization'
    if type(prepared) is int and type(raw) is str and raw == str(prepared):
        return 'exact_normalization'
    return 'changed_preserve_original'


def token(wid, rev, table, sid):
    # Logical key, not a SQL id; revision and dossier are part of identity.
    return digest([VERSION, wid, rev, table, sid])


def index_source(state):
    result = {}
    for form, records in state['rows'].items():
        for row in records:
            sid = row['id']
            if not isinstance(sid, str) or not sid or sid in result or not isinstance(row['values'], dict):
                raise ValueError('Invalid or duplicate source identity')
            result[sid] = (form, row)
    return result


def stage_check(nodes, edges):
    """Generic in-memory SQLite identity graph. NOT a model of target SQL tables.
    Enforce composite dossier/revision/table/token references and rollback on error.
    """
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript('''CREATE TABLE identities(w TEXT NOT NULL,r INTEGER NOT NULL,t TEXT NOT NULL,k TEXT NOT NULL,
           PRIMARY KEY(w,r,t,k),UNIQUE(k));
           CREATE TABLE refs(w TEXT NOT NULL,r INTEGER NOT NULL,t TEXT NOT NULL,k TEXT NOT NULL,field TEXT NOT NULL,pt TEXT NOT NULL,pk TEXT NOT NULL,
           PRIMARY KEY(w,r,t,k,field),
           FOREIGN KEY(w,r,t,k) REFERENCES identities(w,r,t,k),
           FOREIGN KEY(w,r,pt,pk) REFERENCES identities(w,r,t,k));''')
        with db:
            db.executemany('INSERT INTO identities VALUES(?,?,?,?)', nodes)
            db.executemany('INSERT INTO refs VALUES(?,?,?,?,?,?,?)', edges)
            if db.execute('PRAGMA foreign_key_check').fetchall(): raise ValueError('Staging FK mismatch')
            counts = (db.execute('SELECT count(*) FROM identities').fetchone()[0],
                      db.execute('SELECT count(*) FROM refs').fetchone()[0])
        if counts != (len(nodes), len(edges)): raise ValueError('Staging count mismatch')
        return {'identity_rows': counts[0], 'reference_edges': counts[1], 'foreign_key_check': 'passed',
                'scope': 'generic_sqlite_identity_graph_only'}


def dependency_order(records):
    # A frontier for staged business rows only; cycles and downstream rows wait.
    parents = {r['token']: {x['token'] for x in r['references'].values()} for r in records}
    children = defaultdict(set)
    for child, refs in parents.items():
        for ref in refs:
            if ref not in parents: raise ValueError('Unknown dependency')
            children[ref].add(child)
    pending = set(parents); layers = []
    ready = sorted(k for k, refs in parents.items() if not refs)
    while ready:
        layers.append(ready); pending.difference_update(ready); next_ready=set()
        for parent in ready:
            for child in children[parent]:
                parents[child].remove(parent)
                if not parents[child]: next_ready.add(child)
        ready=sorted(next_ready)
    return {'layers': layers, 'blocked_by_cycle_or_dependency': sorted(pending),
            'actual_insert_order_verified': False}


def monetary_controls(index, payload):
    """Check exact per-row arithmetic against ORIGINAL values, not SQL execution.
    Never mix currencies or treat an unbalanced imported snapshot as certified.
    """
    counts=Counter()
    with localcontext() as ctx:
        ctx.prec=60
        for sid,item in payload.items():
            t,v=item['target'],item['values']; raw=index[sid][1]['values']
            if t=='accounting.balance_line':
                keys=('opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit')
                if any(Decimal(str(raw[k]))!=v[k] for k in keys):raise ValueError('Balance amount changed')
                counts['balance_lines']+=1
            elif t=='operations.invoice_line':
                q,price,disc,tax=(Decimal(str(raw[k])) for k in ('quantity','unit_price','discount_rate','tax_rate'))
                net=(q*price*(1-disc)).quantize(Decimal('0.0001'),rounding=ROUND_HALF_UP)
                vat=(net*tax).quantize(Decimal('0.0001'),rounding=ROUND_HALF_UP)
                if (v['net_amount'],v['tax_amount'],v['gross_amount'])!=(net,vat,net+vat):raise ValueError('Invoice amount changed')
                counts['invoice_lines']+=1
            elif t in ('treasury.payment','operations.invoice_due','planning.budget_line'):
                if Decimal(str(raw['amount']))!=v['amount']:raise ValueError('Amount changed')
                counts[t]+=1
            elif t=='treasury.bank_transaction':
                for k in ('debit','credit'):
                    if Decimal(str(raw[k]))!=v[k]:raise ValueError('Bank amount changed')
                counts['bank_transactions']+=1
            elif t=='ledger_projection.line':
                if any(ledger.amount(raw[k])!=v[k] for k in ('debit','credit')):raise ValueError('Journal amount changed')
                counts['approved_ledger_lines']+=1
    return {'rows_by_kind':dict(counts),'rows_checked':sum(counts.values()),'sql_readback_verified':False}

def payloads(state, plan):
    """Reuse existing transformations. Explicitly expose late invoice axes and
    company links, ledger references and generated monetary values separately.
    """
    result = {}
    index = index_source(state)
    q = plan['legacy']; cid = q['company_links']['company_source_id']
    def add(sid, table, values, references, source_sha=None):
        if sid in result or sid not in index: raise ValueError('Duplicate or missing projection identity')
        form, row = index[sid]
        if row.get('deleted') or (source_sha is not None and legacy.sha(row) != source_sha):
            raise ValueError('Archived or changed candidate')
        result[sid] = {'target': table, 'values': dict(values), 'refs': dict(references)}
    for r in readback.mapped_rows(plan):
        add(r['source_id'], r['table'], r['values'], r['references'], r['sha256'])
    for key, col in [('group_source_id', 'group_id'), ('local_sector_source_id', 'local_sector_id')]:
        if q['company_links'][key]: result[cid]['refs'][col] = q['company_links'][key]
    # These are applied by the historical extension, not the base insert.
    for link in plan['analytic']['links']:
        item = result[link['source_id']]
        for k, v in link['references'].items():
            if v is not None:
                if k in item['refs'] and item['refs'][k] != v: raise ValueError('Analytic reference mismatch')
                item['refs'][k] = v
    for r in result.values():
        t, v = r['target'], r['values']
        if t == 'operations.invoice_line': v.update(bridge.invoice_totals(v))
        if t == 'accounting.balance_line':
            net = v['opening_debit'] - v['opening_credit'] + v['movement_debit'] - v['movement_credit']
            v.update(closing_debit=max(net, Decimal(0)), closing_credit=max(-net, Decimal(0)))
        if t == 'accounting.adjustment': v['delta'] = v['adjusted_amount'] - v['original_amount']
    # The ledger is the APPROVED PROJECTION only, never official journal_entry/line.
    entries = plan['ledger']['entries']; lines = plan['ledger']['lines']
    for e in entries:
        sid = e['source_entry_id']; source = index[sid][1]['values']
        refs = {k: source[k] for k in ('journal_id', 'period_id')}
        if e['reversal_of']: refs['reversal_of'] = e['reversal_of']
        v = {k: x for k, x in e.items() if k not in ('year_start','year_end','period_start','period_end','period_type','reversal_of')}
        if not e['reversal_of']: v['reversal_of'] = None
        add(sid, 'ledger_projection.entry', v, refs)
    for line in lines:
        sid = line['source_line_id']; source = index[sid][1]['values']
        refs = {'account_id': source['account_id'], 'source_entry_id': line['source_entry_id']}
        refs.update({k: line[k] for k in ledger.AXES if line.get(k)})
        v = {k: x for k, x in line.items() if k not in refs and k not in ledger.AXES}
        add(sid, 'ledger_projection.line', v, refs)
    # Company is a scoped dependency even when inserted as an implicit column.
    return cid, result


def prepare_workspace(state, wid, rev, schema):
    index = index_source(state)
    plan = unified.prepare(state, wid, rev)
    cid, payload = payloads(state, plan)
    forms = {f['form']: f for f in schema['forms']}
    fields = {(f['form'], f['field']): f['target_column'] for f in schema['fields']}
    columns = {(t, c) for t, c, *_ in schema['target_columns']}
    allowed = defaultdict(set)
    for t, cols, parent, pcols in schema['foreign_keys']:
        for col, pcol in zip(cols, pcols):
            if pcol == 'id' or (parent.startswith('ledger_projection.') and pcol == 'source_entry_id'):
                allowed[t,col].add(parent)
    # The projected journal's company scope is enforced through binding/snapshot.
    for t in ('ledger_projection.entry', 'ledger_projection.line'):
        allowed[t,'company_id'].add('core.company')
    records = []; preserved = []; field_counts = Counter(); row_counts = Counter()
    for sid, (form, row) in sorted(index.items()):
        item = payload.get(sid)
        status = ('projection_candidate' if item else 'archived_preserve' if row.get('deleted') else
                  'ledger_excluded_preserve' if form in (ledger.ENTRY, ledger.LINE) else 'unmapped_preserve')
        row_counts[status] += 1
        if item is not None:
            t, values, rawrefs = item['target'], item['values'], item['refs']
            if form not in forms or forms[form]['projection_destination'] != t:
                raise ValueError('Unexpected target')
            if t not in ('core.company','core.company_group') and (t, 'company_id') in columns:
                if rawrefs.get('company_id', cid) != cid: raise ValueError('Wrong company scope')
                rawrefs['company_id'] = cid
            refs = {}
            for k, parent in sorted(rawrefs.items()):
                if parent not in payload: raise ValueError('Unresolved source reference')
                pt = payload[parent]['target']
                if (t,k) not in columns or pt not in allowed[t,k]: raise ValueError('Reference target type mismatch: '+t+'.'+k+' -> '+pt)
                refs[k] = {'source_id': parent, 'target_table': pt, 'token': token(wid,rev,pt,parent),
                           'key_kind': 'source_entry_key' if k in ('source_entry_id','reversal_of') and t.startswith('ledger_projection.') else 'future_sql_id'}
            if any((t,k) not in columns for k in values) or set(values) & set(refs):
                raise ValueError('Unexpected payload field')
        else:
            t, values, refs = None, {}, {}
        classifications = {}
        for k, v in sorted(row['values'].items()):
            col = fields.get((form,k))
            if t == 'ledger_projection.line' and k == 'entry_id': col = 'source_entry_id'
            if v is None or v == '': action = 'empty_source'
            elif not item: action = 'retained_unprojected_row'
            elif col in refs:
                action = 'reference_prepared' if type(v) is str and refs[col]['source_id'] == v else 'changed_preserve_original'
            elif col in values: action = same_value(v, values[col])
            else: action = 'retained_unmapped_field'
            classifications[k] = {'action': action, 'target_column': col if item and (col in values or col in refs) else None}
            field_counts[action] += 1
        common = {'source_id': sid, 'source_form': form, 'source_sha256': legacy.sha(row),
                  'source_status': row['status'], 'field_dispositions': classifications}
        if item:
            records.append({**common, 'target_table': t, 'token': token(wid,rev,t,sid),
                            'target_values': {k: encoded(v) for k,v in sorted(values.items())},
                            'references': refs, 'target_id': None,
                            'organization_binding_required': t in ('core.company','core.company_group'),
                            'ledger_scope_binding_required': t.startswith('ledger_projection.')})
        else: preserved.append({**common,'disposition':status})
    expected = plan['report']['coverage']
    if len(records)!=expected['projected'] or row_counts['archived_preserve']!=expected['archived'] or row_counts['ledger_excluded_preserve']+row_counts['unmapped_preserve']!=expected['unmapped']:
        raise ValueError('Source row coverage mismatch')
    if sum(field_counts.values()) != sum(len(r['values']) for _,r in index.values()): raise ValueError('Source field coverage mismatch')
    # Recompute approved projected journal amounts from the original controlled rows.
    totals = {k:sum((ledger.amount(index[x['source_line_id']][1]['values'][k]) for x in plan['ledger']['lines']), Decimal(0)) for k in ('debit','credit')}
    if totals['debit'] != totals['credit'] or any(totals[k]!=plan['ledger']['total_'+k] for k in totals):
        raise ValueError('Ledger totals mismatch')
    nodes = [(wid,rev,r['target_table'],r['token']) for r in records]
    edges = [(wid,rev,r['target_table'],r['token'],k,v['target_table'],v['token']) for r in records for k,v in r['references'].items()]
    staged = stage_check(nodes,edges)
    return {'workspace_id':wid,'revision':rev,'state_sha256':bridge.state_digest(state),
            'status':'prepared_not_migrated','row_counts':dict(row_counts),'field_counts':dict(field_counts),
            'records':records,'preserved_rows':preserved,'staging':staged,'dependencies':dependency_order(records),
            'monetary_controls':monetary_controls(index,payload),
            'ledger':{'entries':plan['ledger']['entry_count'],'lines':plan['ledger']['line_count'],
                      'debit':str(totals['debit']),'credit':str(totals['credit']),'official_posting':False},
            'state_sections_to_preserve':{k:digest(v) for k,v in state.items() if k!='rows'},
            'complete_sql_insert_payload':False,'target_defaults_and_global_references_pending':True,
            'source_approvals_transferred':False}


def frozen_source(path):
    source = Path(path)
    if not source.is_absolute() or source.is_symlink() or not source.is_file(): raise ValueError('Absolute private frozen source required')
    source = private_dir(source.parent)/source.name
    if os.name=='posix' and (source.stat().st_mode & 0o077 or source.stat().st_uid != os.geteuid()):
        raise ValueError('Private source required')
    return source


def prepare(source):
    source = frozen_source(source); before = fingerprint(source)
    snap = preservation.full_snapshot(source); schema = mapping(); dossiers=[]
    rows=Counter(); fields=Counter()
    for wid, item in sorted(snap['workspaces'].items()):
        state,rev=item['state'],item['revision']; index=index_source(state)
        try:
            d=prepare_workspace(state,wid,rev,schema)
        except (ValueError,TypeError,KeyError,ArithmeticError,sqlite3.IntegrityError) as exc:
            # A failed plan never exports a partial set of transformed rows.
            d={'workspace_id':wid,'revision':rev,'state_sha256':bridge.state_digest(state),
               'status':'blocked_preserve','error_type':type(exc).__name__, 'row_counts':{'blocked_preserve':len(index)},
               'field_counts':{'retained_blocked_workspace':sum(len(r['values']) for _,r in index.values())},
               'records':[], 'preserved_rows':[{'source_id':sid,'source_form':form,'source_sha256':legacy.sha(r),
                   'source_status':r['status'],'disposition':'blocked_preserve',
                   'field_dispositions':{k:{'action':'retained_blocked_workspace','target_column':None} for k in sorted(r['values'])}}
                   for sid,(form,r) in sorted(index.items())],
               'state_sections_to_preserve':{k:digest(v) for k,v in state.items() if k!='rows'}}
        rows.update(d['row_counts']);fields.update(d['field_counts']);dossiers.append(d)
    if sum(rows.values())!=snap['integrity']['records'] or fingerprint(source)!=before:
        raise ValueError('Frozen source changed or coverage mismatch')
    all_tokens=[r['token'] for d in dossiers for r in d['records']]
    if len(all_tokens)!=len(set(all_tokens)):raise ValueError('Duplicate plan token across dossiers')
    body={'contract':VERSION,'scope':'private_offline_transformation_evidence','source_sha256':before,
          'catalog_sha256':schema['source_catalog_sha256'],'static_contract_sha256':digest(schema),
          'source_unchanged':True,'workspace_count':len(dossiers),'row_counts':dict(rows),'field_counts':dict(fields),
          'workspaces':dossiers,'preserved_table_hashes':snap['tables'],'sessions_to_revoke':snap['sessions'],
          'source_backup_verified':False,'source_of_truth':'pilot_register','normalized_rows_written':0,
          'postgresql_executed':False,'production_authorized':False,'cutover_authorized':False}
    return {**body,'plan_sha256':digest(body)}


def verify(source, candidate):
    # Hash alone is not trust: regenerate against the unchanged source and code.
    if not isinstance(candidate,dict) or candidate.get('plan_sha256')!=digest({k:v for k,v in candidate.items() if k!='plan_sha256'}):
        raise ValueError('Invalid plan digest')
    expected=prepare(source)
    if canonical(expected)!=canonical(candidate):raise ValueError('Plan does not match frozen source')
    return {'verified':True,'plan_sha256':expected['plan_sha256'],'production_authorized':False,'normalized_rows_written':0}


def summary(plan):
    # No row IDs, raw field values or exceptions; only aggregate monetary controls.
    ds=plan['workspaces']; candidates=[d for d in ds if d['status']=='prepared_not_migrated']
    return {'contract':VERSION,'workspace_count':len(ds),'prepared_workspaces':len(candidates),
            'blocked_workspaces':len(ds)-len(candidates),'row_counts':plan['row_counts'],'field_counts':plan['field_counts'],
            'staged_identities':sum(d['staging']['identity_rows'] for d in candidates),
            'staged_references':sum(d['staging']['reference_edges'] for d in candidates),
            'dependency_blocked_rows':sum(len(d['dependencies']['blocked_by_cycle_or_dependency']) for d in candidates),
            'ledger_by_workspace':[d['ledger'] for d in candidates],
            'monetary_rows_checked':sum(d['monetary_controls']['rows_checked'] for d in candidates),
            'preserved_storage_tables':len(plan['preserved_table_hashes']), 'source_unchanged':True,
            'normalized_rows_written':0,'postgresql_executed':False,'production_authorized':False}


def private_file(path):
    p=Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():raise ValueError('Private plan required')
    p=private_dir(p.parent)/p.name
    if os.name=='posix' and (p.stat().st_mode & 0o077 or p.stat().st_uid!=os.geteuid()):raise ValueError('Private plan mode required')
    return p


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('prepare','verify'))
    parser.add_argument('--source',type=Path,required=True);parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--offline-copy',action='store_true');parser.add_argument('--confidential-plan',action='store_true')
    args=parser.parse_args()
    try:
        if not args.offline_copy or not args.confidential_plan:raise ValueError('Explicit offline and confidential acknowledgements required')
        if args.mode=='prepare':
            if not args.plan.is_absolute() or args.plan.exists() or args.plan.is_symlink():raise ValueError('New private output required')
            path=private_dir(args.plan.parent)/args.plan.name
            result=prepare(args.source);write_private_report(path,result)
            print(canonical({'status':'prepared_not_migrated','workspaces':result['workspace_count'],'rows':result['row_counts'],'production_authorized':False}))
            return 2 if any(d['status']=='blocked_preserve' for d in result['workspaces']) else 0
        print(canonical(verify(args.source,json.loads(private_file(args.plan).read_text(encoding='utf-8')))));return 0
    except Exception as exc:
        print(canonical({'status':'blocked','error_type':type(exc).__name__,'production_authorized':False}));return 1


if __name__=='__main__':raise SystemExit(main())

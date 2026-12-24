"""RC32.1: independent, exact readback of a combined synthetic projection.
Called inside the existing disposable target transaction before commit. Not a
production migration, not an HTTP write path, not a reconciliation of unmapped data.
"""
from datetime import date
from decimal import Decimal
from sqlalchemy import text
from .accounting_ledger import AXES
from .migration_readback import mapped_rows
from . import code_policy_projection as codes


ENTRY_FIELDS = ('source_entry_id','journal_code','fiscal_year_label','accounting_date',
                'entry_number','piece_reference','label','reversal_of')
LINE_FIELDS = ('source_entry_id','source_line_id','line_number','account_code',
               'account_name','label','debit','credit','auxiliary_code','cheque_number','matching_code')
MAP_FIELDS = ('source_revision','source_id','target_table','target_id','source_status','row_sha256')


def equivalent(actual, expected):
    # PostgreSQL returns dates and Decimal; the synthetic SQLite adapter returns
    # ISO dates and numeric primitives. Never compare monetary floats by tolerance.
    if isinstance(expected, Decimal):
        try:
            return Decimal(str(actual)) == expected
        except (ValueError, ArithmeticError):
            return False
    if isinstance(actual, date) and isinstance(expected, str):
        return actual.isoformat() == expected
    return actual == expected


def compare_rows(actual, expected, key, fields, category):
    wanted = {r[key]:r for r in expected}
    got = {r[key]:r for r in actual}
    if len(wanted) != len(expected) or len(got) != len(actual) or set(wanted) != set(got):
        raise ValueError('RC32.1 : identifiants non réconciliés — '+category)
    for rid, row in wanted.items():
        for field in fields:
            if not equivalent(got[rid][field], row[field]):
                # No source identifier or confidential value in exception messages.
                raise ValueError('RC32.1 : contenu non réconcilié — '+category+'.'+field)


def verify(conn, plan, records, ids, workspace, revision, company):
    q=plan['legacy']; ledger=plan['ledger']; report=plan['report']
    mapped=mapped_rows(plan)
    expected_map=[dict(source_revision=revision,source_id=r['source_id'],target_table=r['table'],
                       target_id=ids[r['source_id']],source_status=r['source_status'],row_sha256=r['sha256']) for r in mapped]
    if len({(r['target_table'],r['target_id']) for r in expected_map})!=len(expected_map):
        raise ValueError('RC32.1 : cible SQL dupliquée')
    params={'w':workspace,'r':revision,'c':company}
    # Read all revisions of this workspace, not just the current revision.
    actual=conn.execute(text('SELECT '+','.join(MAP_FIELDS)+' FROM pilot_bridge.source_map WHERE workspace_id=:w'),params).mappings().all()
    compare_rows(actual,expected_map,'source_id',MAP_FIELDS,'source_map')
    expected_entries=[];expected_lines=[]
    for e in ledger['entries']:
        v=records[e['source_entry_id']][1]['values']
        expected_entries.append({**{k:e[k] for k in ENTRY_FIELDS},'journal_id':ids[v['journal_id']],'period_id':ids[v['period_id']]})
    for line in ledger['lines']:
        v=records[line['source_line_id']][1]['values']
        expected_lines.append({**{k:line[k] for k in LINE_FIELDS},'account_id':ids[v['account_id']],**{k:ids[v[k]] if v.get(k) else None for k in AXES}})
    for table,key,fields,expected in [('entry','source_entry_id',ENTRY_FIELDS+('journal_id','period_id'),expected_entries),('line','source_line_id',LINE_FIELDS+('account_id',)+tuple(AXES),expected_lines)]:
        # Workspace-wide checks also detect unexpected revisions or company IDs.
        actual=conn.execute(text('SELECT company_id,revision,'+','.join(fields)+' FROM ledger_projection.'+table+' WHERE workspace_id=:w'),params).mappings().all()
        if any(r['company_id']!=company or r['revision']!=revision for r in actual):
            raise ValueError('RC32.1 : périmètre journal non réconcilié')
        compare_rows(actual,expected,key,fields,table)
    snapshot=conn.execute(text('SELECT company_id,revision,source_sha256,entry_count,line_count,total_debit,total_credit FROM ledger_projection.snapshot WHERE workspace_id=:w'),params).mappings().all()
    fields=('company_id','revision','source_sha256','entry_count','line_count','total_debit','total_credit')
    expected={'company_id':company,'revision':revision,'source_sha256':report['source_state_sha256'],**{k:ledger[k] for k in fields[3:]}}
    if len(snapshot)!=1 or any(not equivalent(snapshot[0][k],expected[k]) for k in fields):
        raise ValueError('RC32.1 : manifeste comptable non réconcilié')
    seals=conn.execute(text('SELECT company_id,revision FROM ledger_projection.seal WHERE workspace_id=:w'),params).all()
    if len(seals)!=1 or tuple(seals[0])!=(company,revision):
        raise ValueError('RC32.1 : scellement non réconcilié')
    binding=conn.execute(text('SELECT company_id,source_company_id FROM ledger_projection.binding WHERE workspace_id=:w'),params).all()
    if len(binding)!=1 or tuple(binding[0])!=(company,q['company_links']['company_source_id']):
        raise ValueError('RC32.1 : liaison société non réconciliée')
    evidence = {'source_map_rows':len(expected_map),'entry_rows':len(expected_entries),'line_rows':len(expected_lines),'journal_analytic_links_verified':sum(row[k] is not None for row in expected_lines for k in AXES),'snapshot_verified':True,'seal_verified':True,'binding_verified':True}
    proof = codes.verify(conn, plan.get('code_policy_rows', []), ids, company, workspace, revision)
    if proof is not None:
        evidence['account_code_policy'] = proof
    from . import source_provenance
    origin = source_provenance.verify(conn, records, q['base']['rows'] + plan['journals'],
                                      q['company_links']['company_source_id'],
                                      ids, company, workspace, revision)
    if origin is not None:
        evidence['source_provenance'] = origin
    return evidence

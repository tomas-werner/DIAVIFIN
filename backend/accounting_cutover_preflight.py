"""RC22: read-only dependency inventory for official sources and bank matching.
No insert, approval, mapping freeze, or promotion of the projected ledger.
Counts describe source consistency, never readiness to migrate or post.
"""
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from sqlalchemy import text
from . import normalized_bridge as b, legacy_normalization as legacy
from . import migration_readback as readback, unified_projection as unified

BASIS = 'accounting.analysis_basis'
RECON = 'treasury.reconciliation'
BASIS_FIELDS = frozenset(('period_id','balance_snapshot_id','statement_snapshot_id','mapping_version','selected_by','selected_at'))
RECON_FIELDS = frozenset(('bank_transaction_id','journal_line_id','matched_on','matched_amount_base','method','comment','source_type','source_document_id','validation_status','row_version','created_at','updated_at'))


def _id(x):
    if not isinstance(x,str) or not x or x.strip()!=x or '\x00' in x:
        raise ValueError('Invalid source identifier')
    return x


def _nonempty(x):
    return not legacy.blank(x)


def _counts(rows, reasons):
    c=Counter(reason for reason in reasons.values())
    if sum(c.values())!=len(rows):
        raise ValueError('Unreconciled accounting dependency inventory')
    return {'source_rows':len(rows),'counts':dict(sorted(c.items())),
            'rows_migrated':0,'all_rows_preserved':True}


def inspect(state, workspace, revision, *, plan=None):
    """Use a complete, validated combined plan; emit aggregate counts only."""
    if type(revision) is not int or revision<0 or not isinstance(workspace,str) or not workspace:
        raise ValueError('Invalid source context')
    plan=unified.prepare(state,workspace,revision) if plan is None else plan
    if (plan['report']['workspace_id'],plan['report']['source_revision'],plan['report']['source_state_sha256'])!=(workspace,revision,b.state_digest(state)):
        raise ValueError('Source plan mismatch')
    rows=state['rows']; source={}
    for form,records in rows.items():
        for r in records:
            if _id(r['id']) in source:raise ValueError('Duplicate source identity')
            source[r['id']]=(form,r)
    cid=plan['legacy']['company_links']['company_source_id']
    projected={r['source_id']:r for r in readback.mapped_rows(plan)}
    entries={r['source_entry_id']:r for r in plan['ledger']['entries']}
    lines={r['source_line_id']:r for r in plan['ledger']['lines']}
    currency=plan['ledger']['currency']

    def get(rid,form,year=None):
        _id(rid)
        q=projected.get(rid); p=source.get(rid)
        if not q or q['table']!=form or not p or p[0]!=form or p[1].get('deleted') or p[1].get('company')!=cid or (year is not None and p[1].get('year')!=year):
            raise ValueError('Dependency absent or outside scope')
        return q,p[1]

    def row_scope(r):
        if r.get('company')!=cid or not isinstance(r.get('year'),str) or not r['year']:
            raise ValueError('Invalid company or exercise')
        get(r['year'],'core.fiscal_year')
        return r['year']

    snapshot_lines=defaultdict(list)
    for r in projected.values():
        if r['table'] in ('accounting.balance_line','accounting.statement_line'):
            snapshot_lines[r['references']['snapshot_id']].append(r)
    basis=rows.get(BASIS,[]); basis_reasons={}; periods=defaultdict(list)
    for r in basis:
        v=r['values'];rid=r['id']
        if r.get('deleted'):
            basis_reasons[rid]='archived_preserve';continue
        # All active declarations count for uniqueness, even malformed ones.
        if isinstance(v.get('period_id'),str):periods[v['period_id']].append(rid)
        try:
            if any(k not in BASIS_FIELDS and _nonempty(x) for k,x in v.items()):raise ValueError('Unknown field')
            year=row_scope(r); period,_=get(v['period_id'],'core.period',year)
            if period['references']['fiscal_year_id']!=year:raise ValueError('Period year mismatch')
            balance=_nonempty(v.get('balance_snapshot_id')); statement=_nonempty(v.get('statement_snapshot_id'))
            if balance==statement:raise ValueError('Exactly one source required')
            if balance:
                version=b.posint(v,'mapping_version'); sid=v['balance_snapshot_id']; form='accounting.balance_snapshot'
            else:
                if _nonempty(v.get('mapping_version')):raise ValueError('Mapping forbidden with statement source')
                version=None;sid=v['statement_snapshot_id'];form='accounting.statement_snapshot'
            snap,original=get(sid,form,year)
            if snap['references']['period_id']!=v['period_id']:raise ValueError('Snapshot period mismatch')
            if _nonempty(v.get('selected_by')):_id(v['selected_by'])
            if _nonempty(v.get('selected_at')):
                raw=v['selected_at']
                if not isinstance(raw,str) or datetime.fromisoformat(raw.replace('Z','+00:00')).tzinfo is None:raise ValueError('Unqualified selection timestamp')
        except (ValueError,TypeError,KeyError,OverflowError,ArithmeticError):
            basis_reasons[rid]='invalid_or_unmapped_preserve';continue
        if original.get('status')!='approved' or original['values'].get('status') not in (None,'','approved'):
            basis_reasons[rid]='source_snapshot_not_approved_preserve';continue
        children=snapshot_lines[sid]
        child_form='accounting.balance_line' if balance else 'accounting.statement_line'
        all_active={x['id'] for x in rows.get(child_form,[]) if not x.get('deleted') and x['values'].get('snapshot_id')==sid}
        if all_active!={x['source_id'] for x in children}:
            basis_reasons[rid]='snapshot_lines_incomplete_preserve';continue
        if not children or any(source[x['source_id']][1].get('status')!='approved' for x in children):
            basis_reasons[rid]='snapshot_lines_not_approved_or_empty_preserve';continue
        if balance and any(sum((x['values'][k+'_debit']-x['values'][k+'_credit'] for x in children),Decimal(0))!=0 for k in ('opening','movement')):
            basis_reasons[rid]='balance_not_balanced_preserve';continue
        if version is not None:
            all_rules=[]; bad_version=False
            for rule in rows.get('accounting.mapping_rule',[]):
                if rule.get('deleted') or rule.get('company')!=cid:continue
                try:rv=b.posint(rule['values'],'mapping_version')
                except ValueError:
                    bad_version=True;continue
                if rv==version:all_rules.append(rule)
            if bad_version or not all_rules or any(rule['id'] not in projected or projected[rule['id']]['table']!='accounting.mapping_rule' for rule in all_rules):
                basis_reasons[rid]='mapping_version_incomplete_preserve';continue
            end=period['values']['end_date']
            if not any(projected[x['id']]['values']['valid_from']<=end and (projected[x['id']]['values'].get('valid_until') is None or projected[x['id']]['values']['valid_until']>=end) for x in all_rules):
                basis_reasons[rid]='mapping_version_outside_period_preserve';continue
        basis_reasons[rid]='source_dependencies_consistent_target_approval_required'
    for ids in periods.values():
        if len(ids)>1:
            for rid in ids:basis_reasons[rid]='duplicate_period_preserve'

    # Verify each projected bank statement independently, not only the aggregate.
    transactions=defaultdict(list)
    for p in projected.values():
        if p['table']=='treasury.bank_transaction':transactions[p['references']['statement_id']].append(p['values'])
    bad_statements=set()
    for sid,sp in projected.items():
        if sp['table']!='treasury.bank_statement':continue
        balance=sp['values']['opening_balance'];last=None
        for v in sorted(transactions[sid],key=lambda x:x['line_number']):
            if last is not None and v['operation_date']<last:bad_statements.add(sid)
            last=v['operation_date'];balance+=v['credit']-v['debit']
            if v.get('reported_balance') is not None and v['reported_balance']!=balance:bad_statements.add(sid)
        if balance!=sp['values']['closing_balance']:bad_statements.add(sid)

    recs=rows.get(RECON,[]);reasons={}; valid={}; bank_groups=defaultdict(list);book_groups=defaultdict(list)
    for r in recs:
        rid=r['id'];v=r['values'];bid=v.get('bank_transaction_id');jid=v.get('journal_line_id')
        if r.get('deleted'):reasons[rid]='archived_preserve';continue
        # Include every active allocation in the capacity check, even if its
        # other dependency or metadata is invalid. No selective overbooking.
        if isinstance(bid,str):bank_groups[bid].append(rid)
        if isinstance(jid,str):book_groups[jid].append(rid)
        try:
            if any(k not in RECON_FIELDS and _nonempty(x) for k,x in v.items()):raise ValueError('Unknown field')
            year=row_scope(r);tx,_=get(bid,'treasury.bank_transaction',year)
            sid=tx['references']['statement_id'];stmt,_=get(sid,'treasury.bank_statement',year)
            bank,_=get(stmt['references']['bank_account_id'],'treasury.bank_account')
            _id(jid);pair=source.get(jid);line=lines.get(jid)
            if not pair or pair[0]!='accounting.journal_line' or pair[1].get('deleted') or pair[1].get('company')!=cid or pair[1].get('year')!=year:raise ValueError('Journal line outside scope')
            if not line:
                reasons[rid]='controlled_approved_journal_line_missing_preserve';continue
            jv=pair[1]['values'];entry=entries[line['source_entry_id']]
            if bank['values']['currency_code']!=currency or jv.get('foreign_currency_code') not in (None,'',currency) or not bank['references'].get('account_id') or bank['references']['account_id']!=jv.get('account_id'):
                raise ValueError('Bank currency or account mismatch')
            get(jv['account_id'],'accounting.account')
            bank_net=tx['values']['credit']-tx['values']['debit'];book_net=line['debit']-line['credit']
            amount=b.amt(v,'matched_amount_base',positive=True);when=b.dt(v,'matched_on')
            if bank_net*book_net<=0 or amount<=0 or when<tx['values']['operation_date'] or when<b.dt(entry,'accounting_date'):
                raise ValueError('Incompatible direction, amount or date')
            if v.get('method') not in (None,'','manual','automatic','suggested') or (_nonempty(v.get('comment')) and not isinstance(v['comment'],str)):
                raise ValueError('Invalid matching metadata')
            if sid in bad_statements:
                reasons[rid]='bank_statement_inconsistent_preserve';continue
            if _nonempty(v.get('source_document_id')):
                reasons[rid]='document_not_migrated_preserve';continue
            valid[rid]=(amount,abs(bank_net),abs(book_net))
            reasons[rid]='source_dependencies_consistent_normalized_journal_required'
        except (ValueError,TypeError,KeyError,OverflowError,ArithmeticError):reasons[rid]='invalid_or_unmapped_preserve'
    for groups,index in ((bank_groups,1),(book_groups,2)):
        for ids in groups.values():
            if any(rid not in valid for rid in ids):
                for rid in ids:
                    if rid in valid:reasons[rid]='linked_allocation_unresolved_preserve'
            elif sum((valid[rid][0] for rid in ids),Decimal(0))>min(valid[rid][index] for rid in ids):
                for rid in ids:reasons[rid]='overallocated_preserve'
    # Propagate unresolved/overallocated groups through both endpoints. A
    # connected component containing one unresolved match is not clear.
    from collections import deque
    queue=deque(rid for rid in reasons if reasons[rid]!='source_dependencies_consistent_normalized_journal_required' and reasons[rid]!='archived_preserve')
    visited=set(); endpoints={r['id']:(r['values'].get('bank_transaction_id'),r['values'].get('journal_line_id')) for r in recs}
    while queue:
        rid=queue.popleft()
        for idx,(key,groups) in enumerate(zip(endpoints[rid],(bank_groups,book_groups))):
            if not isinstance(key,str) or (idx,key) in visited:continue
            visited.add((idx,key))
            for other in groups[key]:
                if reasons[other]=='source_dependencies_consistent_normalized_journal_required':
                    reasons[other]='linked_allocation_unresolved_preserve';queue.append(other)
    return {'scope':'read_only_accounting_dependency_preflight','source_revision':revision,
            'source_state_sha256':b.state_digest(state),'analysis_basis':_counts(basis,basis_reasons),
            'bank_reconciliation':_counts(recs,reasons),'source_of_truth':'pilot_register',
            'normalized_rows_written':0,'mapping_frozen':False,'mapping_certified':False,'approval_transferred':False,
            'official_posting':False,'historical_identity_verified':False,
            'production_authorized':False,'migration_complete':False}


def verify_recipe(conn,state,workspace,revision):
    """Read-only inspection of the existing disposable combined SQL recipe.
    Fail closed if official journal or selections have already been populated.
    The caller supplies a consistent read-only target transaction.
    """
    from .unified_read import read_verified
    report=inspect(state,workspace,revision)
    proof=read_verified(conn,state,workspace,revision)
    company=conn.execute(text('SELECT company_id FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),{'w':workspace}).scalar_one()
    empty={}
    for table in (BASIS,RECON,'accounting.journal_entry','accounting.journal_line'):
        n=conn.execute(text('SELECT count(*) FROM '+table+' WHERE company_id=:c'),{'c':company}).scalar_one()
        if n:raise ValueError('Official target unexpectedly populated')
        empty[table]=n
    return {**report,'verified_recipe_readback':True,'target_rows':empty,
            'verified_projected_journal_lines':proof['journal_total'],
            'postgresql_executed':conn.dialect.name=='postgresql'}

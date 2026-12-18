"""RC22: source selection inventory and independent SQL rehearsal readback.

No source approval, actor, mapping release or financial selection is imported.
Only the synthetic recipe in tests may exercise the official SQL transition.
"""
from collections import Counter, defaultdict
from decimal import Decimal
from sqlalchemy import text
from . import accounting_cutover_preflight as preflight
from . import migration_readback as rb, unified_projection as unified

BASIS=preflight.BASIS
RELEASE='accounting.mapping_release'
COLS=('company_id','period_id','balance_snapshot_id','statement_snapshot_id','mapping_version','selected_by','selected_at')
READY='source_dependencies_consistent_target_approval_required'


def prepare(state,workspace,revision,*,plan=None):
    """Conservative all-active selection inventory; no SQL writes or approval.

    Mirror the account nature and period rules of v_mapping_basis_control.
    A mapping which exists but omits an account or allocates less than 100%
    is not a ready source. Historical authorizations remain unresolved.
    """
    plan=unified.prepare(state,workspace,revision) if plan is None else plan
    source=preflight.inspect(state,workspace,revision,plan=plan)['analysis_basis']
    rows=state['rows'];active=[r for r in rows.get(BASIS,[]) if not r.get('deleted')]
    refs={r['source_id']:r for r in rb.mapped_rows(plan)}
    by_snapshot=defaultdict(list);by_account=defaultdict(list)
    for r in refs.values():
        if r['table'] in ('accounting.balance_line','accounting.statement_line'):
            by_snapshot[r['references']['snapshot_id']].append(r)
        elif r['table']=='accounting.mapping_rule':by_account[r['references']['account_id']].append(r)
    candidates=[];issues=Counter();mapping_counts=Counter()
    if source['counts'].get(READY,0)==len(active):
        for r in active:
            v=r['values'];sid=v.get('balance_snapshot_id') or v['statement_snapshot_id'];snap=refs[sid]
            children=by_snapshot[sid];form=snap['table'];version=v.get('mapping_version');rule_ids=[];bad=False
            if form=='accounting.balance_snapshot':
                version=int(version);end=refs[v['period_id']]['values']['end_date']
                rule_ids=[x['source_id'] for x in refs.values() if x['table']=='accounting.mapping_rule' and x['values']['mapping_version']==version]
                for child in children:
                    aid=child['references']['account_id'];nature=refs[aid]['values']['nature'];val=child['values']
                    movement=val['movement_debit']-val['movement_credit']
                    closing=val['opening_debit']-val['opening_credit']+movement
                    if nature in ('income','expense'):statement,amount='income_statement',movement
                    elif nature in ('asset','liability','equity'):statement,amount='balance_sheet',closing
                    else:
                        mapping_counts['manual_review']+=1;bad=True;continue
                    rules=[x for x in by_account[aid] if x['values']['mapping_version']==version and x['values']['valid_from']<=end and (x['values'].get('valid_until') is None or x['values']['valid_until']>=end)]
                    # Cross-statement rules can pollute the official financial view.
                    if any(x['values']['statement_type'] in ('balance_sheet','income_statement') and x['values']['statement_type']!=statement for x in rules):
                        mapping_counts['wrong_statement']+=1;bad=True;continue
                    matching=[x for x in rules if x['values']['statement_type']==statement]
                    if amount==0:control='zero_net_basis'
                    elif not matching:control='unmapped'
                    elif sum((x['values']['allocation_ratio'] for x in matching),Decimal(0))!=1:control='allocation_error'
                    else:control='mapped'
                    mapping_counts[control]+=1
                    if control not in ('mapped','zero_net_basis'):bad=True
            else:version=None
            if bad:issues['mapping_coverage_unresolved_preserve']+=1;continue
            candidates.append({'source_id':r['id'],'period_id':v['period_id'],'snapshot_id':sid,'snapshot_table':form,'line_ids':sorted(x['source_id'] for x in children),'mapping_version':version,'rule_ids':sorted(rule_ids)})
    else:issues['source_dependencies_unresolved_preserve']=len(active)
    if issues and candidates:
        issues['linked_selection_preserve']=len(candidates);candidates=[]
    return {'candidates':candidates,'report':{'source_rows':len(rows.get(BASIS,[])),'active_rows':len(active),'candidate_rows':len(candidates),'preserved_active_rows':len(active)-len(candidates),'archived_rows':len(rows.get(BASIS,[]))-len(active),'source_preflight_counts':source['counts'],'mapping_controls':dict(sorted(mapping_counts.items())),'preservation_reasons':dict(sorted(issues.items())),'source_revision':revision,'source_state_sha256':plan['report']['source_state_sha256'],'historical_approval_verified':False,'mapping_certified':False,'selection_migrated':False,'production_authorized':False}}


def verify(conn,company,expected,releases):
    """Verify a disposable SQL selection and its mapping freeze exactly.
    Caller owns the transaction and has built expected values independently.
    """
    actual=conn.execute(text('SELECT id,'+','.join(COLS)+' FROM '+BASIS+' WHERE company_id=:c'),{'c':company}).mappings().all()
    if len(actual)!=len(expected) or {r['id'] for r in actual}!=set(expected):raise ValueError('Analysis selection cardinality mismatch')
    for r in actual:
        if any(not rb.equal(r[k],expected[r['id']][k]) for k in COLS):raise ValueError('Analysis selection field mismatch')
        balance=r['balance_snapshot_id'] is not None
        if balance==(r['statement_snapshot_id'] is not None) or balance!=(r['mapping_version'] is not None):raise ValueError('Invalid selected source')
        tab='accounting.balance_snapshot' if balance else 'accounting.statement_snapshot'
        sid=r['balance_snapshot_id'] if balance else r['statement_snapshot_id']
        snap=conn.execute(text('SELECT status,approved_by,approved_at FROM '+tab+' WHERE company_id=:c AND period_id=:p AND id=:i'),{'c':company,'p':r['period_id'],'i':sid}).mappings().one_or_none()
        if not snap or snap['status']!='approved' or snap['approved_by'] is None or snap['approved_at'] is None:raise ValueError('Selected snapshot not approved in recipe')
        line_table='accounting.balance_line' if balance else 'accounting.statement_line'
        statuses=conn.execute(text('SELECT validation_status FROM '+line_table+' WHERE company_id=:c AND snapshot_id=:i AND deleted_at IS NULL'),{'c':company,'i':sid}).scalars().all()
        if not statuses or any(x!='validated' for x in statuses):raise ValueError('Selected snapshot lines not validated in recipe')
    actual_releases=conn.execute(text('SELECT mapping_version FROM '+RELEASE+' WHERE company_id=:c'),{'c':company}).scalars().all()
    if len(actual_releases)!=len(releases) or set(actual_releases)!=set(releases):raise ValueError('Mapping freeze mismatch')
    return {'rows_verified':len(actual),'fields_verified':len(actual)*len(COLS),'mapping_releases_verified':len(actual_releases)}


# Historical choices stay separate from the official financial views. The
# archive stores only the dependency graph, never a signer or a validation.
_CANDIDATE = """workspace_id text NOT NULL, company_id bigint NOT NULL, source_revision bigint NOT NULL,
    state_sha256 text NOT NULL CHECK(length(state_sha256)=64),
    source_token text PRIMARY KEY CHECK(length(source_token)=64),
    source_sha256 text NOT NULL CHECK(length(source_sha256)=64),
    period_id bigint NOT NULL, balance_snapshot_id bigint, statement_snapshot_id bigint,
    mapping_version integer, line_ids bigint[] NOT NULL CHECK(cardinality(line_ids)>0),
    rule_ids bigint[] NOT NULL, UNIQUE(company_id,period_id),
    CHECK ((balance_snapshot_id IS NOT NULL AND statement_snapshot_id IS NULL
            AND mapping_version IS NOT NULL AND mapping_version>0 AND cardinality(rule_ids)>0)
        OR (balance_snapshot_id IS NULL AND statement_snapshot_id IS NOT NULL
            AND mapping_version IS NULL AND cardinality(rule_ids)=0)),
    FOREIGN KEY(workspace_id,company_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id),
    FOREIGN KEY(company_id,period_id) REFERENCES core.period(company_id,id),
    FOREIGN KEY(company_id,balance_snapshot_id) REFERENCES accounting.balance_snapshot(company_id,id),
    FOREIGN KEY(company_id,statement_snapshot_id) REFERENCES accounting.statement_snapshot(company_id,id)"""


def _complete_plan(state, workspace, revision):
    plan = prepare(state, workspace, revision)
    if not plan['candidates'] or plan['report']['preserved_active_rows']:
        raise ValueError('Every active selection requires complete, consistent dependencies')
    return plan['candidates']


def _unselected(conn, company):
    for table in (BASIS, RELEASE):
        if conn.execute(text('SELECT count(*) FROM '+table+' WHERE company_id=:c'), {'c':company}).scalar_one():
            raise ValueError('An official selection or mapping release already exists')


def _project(conn, snap, workspace, write):
    from . import archive_projection, unified_read, normalized_bridge as bridge
    item = snap['workspaces'][workspace]
    state, revision = item['state'], item['revision']
    candidates = _complete_plan(state, workspace, revision)
    unified_read.read_verified(conn, state, workspace, revision)
    company = conn.execute(text('SELECT company_id FROM pilot_bridge.projection_manifest '
                                'WHERE workspace_id=:w'), {'w':workspace}).scalar_one()
    _unselected(conn, company)
    ids = dict(conn.execute(text('SELECT source_id,target_id FROM pilot_bridge.source_map '
        'WHERE workspace_id=:w AND source_revision=:r'), {'w':workspace,'r':revision}).all())
    sources = {r['id']:r for r in state['rows'][BASIS]}
    rows = []
    sha = bridge.state_digest(state)
    for candidate in candidates:
        source_id = candidate['source_id']
        period, snapshot = ids[candidate['period_id']], ids[candidate['snapshot_id']]
        balance = candidate['snapshot_table']=='accounting.balance_snapshot'
        line_table = 'accounting.balance_line' if balance else 'accounting.statement_line'
        lines = sorted(ids[k] for k in candidate['line_ids'])
        rules = sorted(ids[k] for k in candidate['rule_ids'])
        actual = conn.execute(text('SELECT id FROM '+line_table+
            ' WHERE company_id=:c AND snapshot_id=:s ORDER BY id'), {'c':company,'s':snapshot}).scalars().all()
        if actual != lines:
            raise ValueError('Snapshot line coverage mismatch')
        if balance:
            actual = conn.execute(text('SELECT id FROM accounting.mapping_rule WHERE company_id=:c '
                'AND mapping_version=:v ORDER BY id'), {'c':company,'v':candidate['mapping_version']}).scalars().all()
            if actual != rules:
                raise ValueError('Mapping rule coverage mismatch')
        rows.append(dict(workspace_id=workspace, company_id=company, source_revision=revision, state_sha256=sha,
            source_token=bridge.state_digest([workspace, BASIS, source_id]),
            source_sha256=bridge.state_digest(sources[source_id]), period_id=period,
            balance_snapshot_id=snapshot if balance else None,
            statement_snapshot_id=None if balance else snapshot,
            mapping_version=candidate['mapping_version'], line_ids=lines, rule_ids=rules))
    if write:
        archive_projection.seal_rows(conn, 'basis', _CANDIDATE, rows)
        _unselected(conn, company)
    digest = archive_projection.verify_seal(conn, 'basis', rows)
    return dict(candidates_verified=len(rows), lines_verified=sum(len(r['line_ids']) for r in rows),
                rules_verified=sum(len(r['rule_ids']) for r in rows), mapping_sha256=digest,
                mapping_certified=False, historical_approval_verified=False,
                official_selection_activated=False, production_authorized=False)


def verify_from_archive(engine, archive, scratch, source, workspace, expected_revision):
    from . import archive_projection
    return archive_projection.verify(engine, 'basis', _project, archive, scratch, source,
                                     workspace, expected_revision)


def preserve_from_archive(engine, archive, scratch, source, workspace, expected_revision, *,
                          confirm_disposable=False):
    """Preserve historical candidates only. No official selection is issued."""
    from . import archive_projection
    return archive_projection.publish(engine, 'basis', _project, archive, scratch, source,
                                      workspace, expected_revision, confirm_disposable=confirm_disposable)

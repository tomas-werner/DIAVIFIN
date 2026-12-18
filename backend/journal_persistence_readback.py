"""Independent readback of a persisted journal recipe, never a publisher.

Requires the existing disposable local PostgreSQL profile and an explicit
repeatable-read READ ONLY transaction. No production API or target writes.
"""
import json
from sqlalchemy import text
from . import (normalized_journal_rehearsal as j, unified_projection as unified,
               projection_reconciliation as projection, migration_readback as rb,
               analytic_projection as analytic, budget_projection as budget,
               collaboration as c)


def _guard(conn):
    j._guard(conn)
    if conn.dialect.name!='postgresql' or conn.execute(text(
            "SELECT current_setting('transaction_read_only')")).scalar_one()!='on':
        raise ValueError('Dedicated PostgreSQL read-only transaction required')


BANK_MAP = 'pilot_bridge.reconciliation_identity'
BANK_COLS = (*j.MAP_CONTEXT, 'source_reconciliation_id', 'target_reconciliation_id',
             'source_transaction_id', 'target_transaction_id', 'source_line_id', 'target_line_id')


def _bank_sources(state, plan):
    """Match by full source allocation key, never by order or amount alone."""
    inventory = plan['report']['bank_reconciliation']
    if inventory['active_rows_preserved']:
        raise ValueError('Unresolved active bank allocations prevent durable publication')
    sources = {}
    for record in state['rows'].get(j.RECON, []):
        if record.get('deleted'):
            continue
        v = record['values']
        key = (v['bank_transaction_id'], v['journal_line_id'], j.b.dt(v, 'matched_on'),
               j.b.amt(v, 'matched_amount_base', positive=True), v['method'])
        if key in sources:
            raise ValueError('Ambiguous bank allocation source')
        sources[key] = record['id']
    if (len(sources) != len(plan['bank_rows']) or len(sources) != inventory['candidate_rows']
            or len(set(sources.values())) != len(sources)):
        raise ValueError('Incomplete bank allocation inventory')
    return sources


def _bank_identities(conn, state, plan, company, ids, line_map):
    """Resolve source IDs against freshly read SQL rows and the verified ledger map."""
    sources = _bank_sources(state, plan)
    by_line = {r['source_line_id']: r['target_line_id'] for r in line_map}

    def key(r):
        return tuple(r[k] for k in ('bank_transaction_id', 'journal_line_id', 'matched_on',
                                    'matched_amount_base', 'method'))

    expected = {}
    for bank in plan['bank_rows']:
        source_id = sources.pop(key(bank), None)
        row = {**bank, 'company_id': company, 'bank_transaction_id': ids[bank['bank_transaction_id']],
               'journal_line_id': by_line[bank['journal_line_id']]}
        if not source_id or key(row) in expected:
            raise ValueError('Ambiguous bank allocation mapping')
        expected[key(row)] = (row, bank, source_id)
    actual = conn.execute(text('SELECT id,' + ','.join(j.RECON_COLS) + ' FROM ' + j.RECON)).mappings()
    resolved = []
    for row in actual:
        match = expected.pop(key(row), None)
        if match is None or any(not rb.equal(row[k], match[0][k]) for k in j.RECON_COLS):
            raise ValueError('Persisted bank allocation mismatch')
        _, bank, source_id = match
        resolved.append(dict(workspace_id=plan['workspace_id'], company_id=company,
            source_revision=plan['revision'], source_sha256=plan['source_sha256'],
            source_reconciliation_id=source_id, target_reconciliation_id=row['id'],
            source_transaction_id=bank['bank_transaction_id'], target_transaction_id=row['bank_transaction_id'],
            source_line_id=bank['journal_line_id'], target_line_id=row['journal_line_id']))
    if expected or sources:
        raise ValueError('Missing persisted bank allocation')
    return sorted(resolved, key=lambda x: x['source_reconciliation_id'])


def _verify_bank_map(conn, expected):
    actual = [dict(row) for row in conn.execute(
        text('SELECT ' + ','.join(BANK_COLS) + ' FROM ' + BANK_MAP)).mappings()]
    if sorted(actual, key=lambda x: x['source_reconciliation_id']) != expected:
        raise ValueError('Bank allocation identity registry mismatch')
    return j.b.state_digest(expected)


def verify_persisted(conn,state,workspace,revision,manifest):
    """Rebuild the expected state; no INSERT results, caller IDs or SQL writes.

    A caller-supplied history manifest proves consistency only, not provenance.
    This checks the single-workspace disposable draft, not a live ledger.
    """
    _guard(conn)
    history=j.validate_history_manifest(manifest,state,workspace,revision)
    plan=j.prepare(state,workspace,revision)
    base=unified.prepare(state,workspace,revision)
    bound=conn.execute(text('SELECT company_id,source_revision,source_state_sha256,summary '
        'FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),{'w':workspace}).mappings().one_or_none()
    if not bound or (bound['source_revision'],bound['source_state_sha256'])!=(revision,plan['source_sha256']):
        raise ValueError('Persisted projection stale or absent')
    summary=json.loads(bound['summary']) if isinstance(bound['summary'],str) else bound['summary']
    marker=summary.get('rc312_unified') if isinstance(summary,dict) else None
    if not isinstance(marker,dict) or (marker.get('workspace_id'),marker.get('source_revision'),
        marker.get('source_state_sha256'))!=(workspace,revision,plan['source_sha256']) or any(
        marker.get(k) is not False for k in ('production_authorized','official_posting')):
        raise ValueError('Persisted recipe marker mismatch')
    company=bound['company_id']
    pairs=conn.execute(text('SELECT source_id,target_id FROM pilot_bridge.source_map WHERE workspace_id=:w'),
        {'w':workspace}).all()
    ids=dict(pairs)
    expected=rb.mapped_rows(base)
    if len(ids)!=len(pairs) or len(expected)!=len(ids) or set(ids)!={r['source_id'] for r in expected}:
        raise ValueError('Persisted reference coverage mismatch')
    if ids[base['legacy']['company_links']['company_source_id']]!=company:
        raise ValueError('Persisted company mismatch')
    # Reuse the projection checks without the empty-journal assertion of the
    # standard pre-migration reader. The staged journal is checked separately.
    projection.verify(conn,base,c.record_map(state),ids,workspace,revision,company)
    analytic.verify(conn,base['analytic'],ids,company)
    budget.verify(conn,base['budget'],ids,company,workspace,revision)
    base_proof=rb.verify(conn,base,ids,company)
    with conn.begin_nested():
        em,lm=j._resolve_source_mapping(conn,plan,company,ids)
        j._verify_mapping_registry(conn,em,lm)
        seal=dict(singleton=1,workspace_id=workspace,company_id=company,source_revision=revision,
            source_sha256=plan['source_sha256'],entry_count=len(em),line_count=len(lm),
            mapping_sha256=j._registry_digest(em,lm))
        j._verify_registry_seal(conn,seal)
        j._verify_history_rows(conn,[dict(workspace_id=workspace,company_id=company,
            manifest_sha256=manifest['manifest_sha256'],**r) for r in history])
        binding=j._verify_history_mapping_binding(conn,manifest,workspace,revision)
        bank_map = _bank_identities(conn, state, plan, company, ids, lm)
        bank_digest = _verify_bank_map(conn, bank_map)
    for table,trigger,func in ((j.ENTRY_MAP,'journal_identity_immutable',j.MAP_GUARD),
            (j.LINE_MAP,'journal_identity_immutable',j.MAP_GUARD),
            (j.MAP_SEAL,'journal_identity_immutable',j.MAP_GUARD),
            (BANK_MAP,'journal_identity_immutable',j.MAP_GUARD),
            (j.HISTORY_TABLE,'journal_history_immutable',j.HISTORY_GUARD)):
        if conn.execute(text("SELECT count(*) FROM pg_trigger WHERE tgrelid=to_regclass(:t) "
                "AND tgname=:n AND tgfoid=to_regprocedure(:f) AND tgenabled='O' AND tgtype=62 AND NOT tgisinternal"),
                {'t':table,'n':trigger,'f':func+'()'}).scalar_one()!=1:
            raise ValueError('Persisted seal trigger absent')
    return dict(scope='persisted_draft_readback_disposable_postgresql',source_revision=revision,
        source_state_sha256=plan['source_sha256'],history_manifest_sha256=manifest['manifest_sha256'],
        history_revisions_verified=len(history),entry_rows_verified=len(em),line_rows_verified=len(lm),
        bank_rows_verified=len(bank_map),bank_mapping_sha256=bank_digest,
        bank_source_ids_verified=len(bank_map),base_rows_verified=base_proof['rows_checked'],
        mapping_sha256=seal['mapping_sha256'],history_mapping_fk_verified=binding['history_mapping_fk_verified'],
        seal_triggers_present=5,source_mapping_verified=True,read_only=True,
        historical_actor_signatures_verified=False,archive_authenticated=False,
        historical_target_ids_verified=False,write_authorized=False,production_authorized=False)


def verify_from_archive(conn,archive,scratch,source,workspace,expected_revision,*,start_revision=0):
    """Authenticate an archive before independently checking persisted drafts."""
    from .migration_preservation import verified_journal_snapshot
    _guard(conn)
    with verified_journal_snapshot(archive,scratch,source,workspace,expected_revision,
            start_revision=start_revision) as (snap,manifest,evidence):
        result=verify_persisted(conn,snap['workspaces'][workspace]['state'],workspace,expected_revision,manifest)
        if any(result[k]!=evidence[k] for k in ('source_revision','source_state_sha256',
                'history_manifest_sha256','history_revisions_verified')):
            raise ValueError('Persisted archive readback mismatch')
    return {**result,'archive_authenticated':True,'archive_handoff':{**evidence,
        'source_unchanged':True,'archive_unchanged':True,'temporary_restore_removed':True}}

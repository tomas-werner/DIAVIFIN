"""RC22: combined, rollback-only rehearsal on an already sealed disposable target.

No production API, identity creation, approval, file transfer, or cutover.
The existing one-company projection stays unchanged. Global references,
intercompany, frozen reports and official source selection remain separate.
"""
from sqlalchemy import text
from . import (identity_migration as identity, document_migration as documents,
               review_migration as reviews, normalized_journal_rehearsal as journal,
               unified_read as reader, normalized_bridge as bridge)

COMPONENTS = {'work_log': (identity, 'workflow.work_log'),
              'document_metadata': (documents, 'documents.document'),
              'review_history': (reviews, 'workflow.review_event')}
TABLES = tuple(t for _,t in COMPONENTS.values()) + (journal.ENTRY,journal.LINE,journal.RECON)
ACL_TABLES = ('core.app_user','core.organization_member','core.company_access')


def prepare(snap, workspace, bindings):
    if not isinstance(bindings,dict) or set(bindings)!=set(COMPONENTS):
        raise ValueError('Explicit bindings required for all three components')
    item=snap['workspaces'][workspace];state=item['state'];revision=item['revision']
    digest=bridge.state_digest(state)
    plans={key:module.prepare(snap,workspace,bindings[key]) for key,(module,_) in COMPONENTS.items()}
    for p in plans.values():
        if (p['workspace_id'],p['revision'],p['source_state_sha256'])!=(workspace,revision,digest):
            raise ValueError('Mixed source revisions')
    check_identity_pairs(plans)
    return plans,journal.prepare(state,workspace,revision)


def check_identity_pairs(plans):
    # A source actor must never be associated with conflicting subjects across
    # separately authored explicit bindings, nor two actors with one subject.
    by_user={};by_subject={}
    pairs=[(v['pilot_user_id'],v['external_subject']) for v in plans['work_log']['links'].values()]
    pairs+=list(plans['review_history']['links'].items())
    for uid,subject in pairs:
        if by_user.get(uid,subject)!=subject or by_subject.get(subject,uid)!=uid:
            raise ValueError('Inconsistent cross-component identity binding')
        by_user[uid]=subject;by_subject[subject]=uid


def _empty(conn):
    for table in TABLES:
        if conn.execute(text('SELECT count(*) FROM '+table)).scalar_one():
            raise ValueError('Combined recipe target not empty: '+table)


def _acl(conn):
    # Compare logical rows in memory only. Do not return identity data.
    return {t: frozenset(tuple(r) for r in conn.execute(text('SELECT * FROM '+t))) for t in ACL_TABLES}


def _prepare_target(conn,snap,workspace,bindings):
    journal._guard(conn)
    item=snap['workspaces'][workspace];state=item['state'];revision=item['revision']
    plans,jplan=prepare(snap,workspace,bindings)
    baseline=reader.read_verified(conn,state,workspace,revision)
    _empty(conn);acl=_acl(conn)
    company=conn.execute(text('SELECT company_id FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),{'w':workspace}).scalar_one()
    ids=dict(conn.execute(text('SELECT source_id,target_id FROM pilot_bridge.source_map WHERE workspace_id=:w AND source_revision=:r'),{'w':workspace,'r':revision}).all())
    resolved={}
    for key,(module,_) in COMPONENTS.items():
        co,values=module.target_values(conn,plans[key])
        if co!=company:raise ValueError('Combined target company mismatch')
        resolved[key]=values
    work=plans['work_log']
    if work['report']['deferred_assignments']:
        raise ValueError('Unresolved pilot task identity')
    assignments={}
    if work['assignments']:
        co,task_ids,users=identity._resolve(conn,work)
        if co!=company or any(ids[k]!=v for k,v in task_ids.items()):
            raise ValueError('Task assignment scope mismatch')
        for task in work['assignments']:
            local=task['directory_id']
            key=ids[task['task_id']]
            if key in assignments:raise ValueError('Duplicate assignment')
            assignments[key]=(ids[task['fiscal_year_id']],ids[local],users[local],'draft')
    return dict(assignments=assignments,plans=plans,jplan=jplan,baseline=baseline,acl=acl,company=company,ids=ids,resolved=resolved)


def _stage(conn,target):
    journal._guard(conn)
    if not conn.in_nested_transaction():raise ValueError('Rollback-only savepoint required')
    if target['assignments']:
        if identity._assign_synthetic(conn,target['plans']['work_log'])!=len(target['assignments']):
            raise ValueError('Task assignment count mismatch')
    expected={key:module._insert_synthetic(conn,target['company'],target['resolved'][key]) for key,(module,_) in COMPONENTS.items()}
    entries,lines,bank=journal._stage(conn,target['jplan'],target['company'],target['ids'])
    return expected,entries,lines,bank


def _verify(conn,target,staged):
    expected,entries,lines,bank=staged
    proof={key:module.verify(conn,target['company'],expected[key]) for key,(module,_) in COMPONENTS.items()}
    proof['journal']={**journal.verify(conn,entries,lines),**journal.verify_bank(conn,bank),
                      **journal.verify_source_mapping(conn,target['jplan'],target['company'],target['ids'])}
    actual=conn.execute(text('''SELECT id,fiscal_year_id,collaborator_id,assigned_to,validation_status
        FROM workflow.task WHERE company_id=:company AND assigned_to IS NOT NULL'''),
        {'company':target['company']}).all()
    if len(actual)!=len(target['assignments']) or {r[0]:tuple(r[1:]) for r in actual}!=target['assignments']:
        raise ValueError('Task assignment readback mismatch')
    proof['work_log']['assignments_verified']=len(actual)
    if _acl(conn)!=target['acl']:raise ValueError('Unexpected identity or ACL mutation')
    for key,(_,table) in COMPONENTS.items():
        if conn.execute(text('SELECT count(*) FROM '+table)).scalar_one()!=len(expected[key]):raise ValueError('Unexpected out-of-scope row: '+table)
    return proof


def _verify_rollback(conn,target,state,workspace,revision):
    _empty(conn)
    if _acl(conn)!=target['acl'] or reader.read_verified(conn,state,workspace,revision)!=target['baseline']:
        raise ValueError('Combined rollback diverges from baseline')


def rehearse(conn,snap,workspace,bindings,*,history_manifest=None,matching_selection=None):
    """Stage six target tables and optionally the four sealed registry tables.

    All staged objects are rolled back together. The optional history manifest
    is checked against the exact selected source head; it does not authenticate
    past snapshots or transfer historical approvals. No production authorization.
    Caller supplies the isolated target and explicitly mapped existing users.
    """
    item=snap['workspaces'][workspace];state=item['state'];revision=item['revision']
    if matching_selection is not None and history_manifest is None:
        raise ValueError('Matching handoff requires a history manifest')
    target=_prepare_target(conn,snap,workspace,bindings)
    journal._mapping_registry_absent(conn);journal._history_registry_absent(conn)
    sp=conn.begin_nested()
    try:
        history_proof={} if history_manifest is None else journal._stage_history_manifest(conn,state,workspace,revision,history_manifest)
        staged=_stage(conn,target)
        if conn.dialect.name=='postgresql':conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
        proof=_verify(conn,target,staged)
        if history_manifest is not None:
            jproof=journal._rehearse_mapping_registry(conn,target['jplan'],target['company'],target['ids'],bind_history=True)
            jproof.update(journal._verify_history_mapping_binding(conn,history_manifest,workspace,revision))
            if matching_selection is not None:
                jproof.update(journal._verify_matching_handoff(conn,state,target['jplan'],target['company'],target['ids'],matching_selection))
            proof['journal'].update(history_proof)
            proof['journal'].update(jproof)
            # All six staged tables must still reconcile after the registry
            # tests; do not silently accept side effects of schema preparation.
            reread=_verify(conn,target,staged)
            for name,expected in reread.items():
                if any(proof[name].get(k)!=v for k,v in expected.items()):
                    raise ValueError('Combined readback changed during registry rehearsal')
    finally:
        sp.rollback()
        journal._mapping_registry_absent(conn);journal._history_registry_absent(conn)
        _verify_rollback(conn,target,state,workspace,revision)
    return {'scope':'combined_rollback_only_rehearsal','source_revision':revision,
            'source_state_sha256':bridge.state_digest(state),'components':proof,
            'source_inventories':{key:p['report'] for key,p in target['plans'].items()},'journal_inventory':target['jplan']['report'],
            'staged_tables':len(TABLES),'staged_registry_tables':4 if history_manifest is not None else 0,
            'history_registry_included':history_manifest is not None,
            'matching_handoff_included':matching_selection is not None,
            'rollback_verified':True,'normalized_rows_persisted':0,
            'postgresql_executed':conn.dialect.name=='postgresql','source_of_truth':'pilot_register',
            'global_components_included':False,'historical_approval_transferred':False,
            'official_posting':False,'production_authorized':False}



def rehearse_from_archive(conn,archive,scratch,source,workspace,expected_revision,bindings,*,start_revision=0,matching_selection=None):
    """Authenticate one frozen source before the combined rollback-only recipe.

    Explicit bindings remain mandatory, including their component digests.
    No externally supplied snapshot or historical manifest is accepted here.
    The existing isolated target guard and rollback guarantees are unchanged.
    """
    from .migration_preservation import verified_journal_snapshot
    journal._guard(conn)
    with verified_journal_snapshot(archive,scratch,source,workspace,expected_revision,
            start_revision=start_revision) as (snap,manifest,evidence):
        result=rehearse(conn,snap,workspace,bindings,history_manifest=manifest,
                        matching_selection=matching_selection)
        jp=result['components']['journal']
        if (result['source_revision']!=evidence['source_revision'] or
                result['source_state_sha256']!=evidence['source_state_sha256'] or
                jp['history_manifest_sha256']!=evidence['history_manifest_sha256'] or
                jp['history_revisions_verified']!=evidence['history_revisions_verified'] or
                not jp['history_mapping_head_bound'] or result['staged_tables']!=len(TABLES) or
                result['staged_registry_tables']!=4 or not result['history_registry_included'] or
                result['matching_handoff_included']!=(matching_selection is not None) or
                result['rollback_verified'] is not True or result['normalized_rows_persisted']!=0 or
                result['historical_approval_transferred'] is not False or
                result['official_posting'] is not False or result['production_authorized'] is not False):
            raise ValueError('Combined archive and SQL rehearsal evidence mismatch')
        _empty(conn)
        journal._mapping_registry_absent(conn);journal._history_registry_absent(conn)
    return {**result,'archive_handoff':{**evidence,'source_unchanged':True,
        'archive_unchanged':True,'temporary_restore_removed':True,
        'production_authorized':False}}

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
    # A source actor must never be associated with conflicting subjects across
    # separately authored explicit bindings, nor two actors with one subject.
    by_user={};by_subject={}
    pairs=[(v['pilot_user_id'],v['external_subject']) for v in plans['work_log']['links'].values()]
    pairs+=list(plans['review_history']['links'].items())
    for uid,subject in pairs:
        if by_user.get(uid,subject)!=subject or by_subject.get(subject,uid)!=uid:
            raise ValueError('Inconsistent cross-component identity binding')
        by_user[uid]=subject;by_subject[subject]=uid
    return plans,journal.prepare(state,workspace,revision)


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
    return dict(plans=plans,jplan=jplan,baseline=baseline,acl=acl,company=company,ids=ids,resolved=resolved)


def _stage(conn,target):
    journal._guard(conn)
    if not conn.in_nested_transaction():raise ValueError('Rollback-only savepoint required')
    expected={key:module._insert_synthetic(conn,target['company'],target['resolved'][key]) for key,(module,_) in COMPONENTS.items()}
    entries,lines,bank=journal._stage(conn,target['jplan'],target['company'],target['ids'])
    return expected,entries,lines,bank


def _verify(conn,target,staged):
    expected,entries,lines,bank=staged
    proof={key:module.verify(conn,target['company'],expected[key]) for key,(module,_) in COMPONENTS.items()}
    proof['journal']={**journal.verify(conn,entries,lines),**journal.verify_bank(conn,bank),
                      **journal.verify_source_mapping(conn,target['jplan'],target['company'],target['ids'])}
    if _acl(conn)!=target['acl']:raise ValueError('Unexpected identity or ACL mutation')
    for key,(_,table) in COMPONENTS.items():
        if conn.execute(text('SELECT count(*) FROM '+table)).scalar_one()!=len(expected[key]):raise ValueError('Unexpected out-of-scope row: '+table)
    return proof


def _verify_rollback(conn,target,state,workspace,revision):
    _empty(conn)
    if _acl(conn)!=target['acl'] or reader.read_verified(conn,state,workspace,revision)!=target['baseline']:
        raise ValueError('Combined rollback diverges from baseline')


def rehearse(conn,snap,workspace,bindings):
    """All six target tables staged under one savepoint, then always rolled back.

    Caller supplies an already verified isolated target and explicitly mapped
    existing users. The caller's outer transaction is never committed here.
    """
    item=snap['workspaces'][workspace];state=item['state'];revision=item['revision']
    target=_prepare_target(conn,snap,workspace,bindings)
    sp=conn.begin_nested()
    try:
        staged=_stage(conn,target)
        if conn.dialect.name=='postgresql':conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
        proof=_verify(conn,target,staged)
    finally:
        sp.rollback()
        _verify_rollback(conn,target,state,workspace,revision)
    return {'scope':'combined_rollback_only_rehearsal','source_revision':revision,
            'source_state_sha256':bridge.state_digest(state),'components':proof,
            'source_inventories':{key:p['report'] for key,p in target['plans'].items()},'journal_inventory':target['jplan']['report'],
            'staged_tables':len(TABLES),'rollback_verified':True,'normalized_rows_persisted':0,
            'postgresql_executed':conn.dialect.name=='postgresql','source_of_truth':'pilot_register',
            'global_components_included':False,'historical_approval_transferred':False,
            'official_posting':False,'production_authorized':False}

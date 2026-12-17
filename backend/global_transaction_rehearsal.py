"""RC22 phase 2: four global/company tables share one disposable savepoint.

Uses synthetic company anchors for all participating workspaces, not the live
pilot or the phase-1 projected target. All writes, including the anchors,
are rolled back. No production writes, approvals, consolidation or ACL grants.
"""
from collections import Counter
from sqlalchemy import text
from . import (reference_migration as ref, intercompany_migration as interco,
               report_snapshot_migration as reports,
               normalized_journal_rehearsal as journal)

TABLES = (*ref.TABLES, interco.FORM, reports.FORM)
ANCHORS = ('core.organization','core.company','core.fiscal_year','core.period')


def _baseline(conn, tables=(*ANCHORS,*TABLES)):
    return {t: [tuple(r) for r in conn.execute(text('SELECT * FROM '+t+' ORDER BY id'))] for t in tables}


def _check_empty(conn):
    for t in TABLES:
        if conn.execute(text('SELECT count(*) FROM '+t)).scalar_one():
            raise ValueError('Global combined recipe target not empty: '+t)


def rehearse(conn,snap,binding):
    """Stage refs, intragroup and reports under one rollback-only savepoint.

    The binding is scoped to the complete workspace inventory. The caller
    must supply a dedicated local recipe transaction (see journal._guard).
    """
    journal._guard(conn)
    workspaces=snap['workspaces']
    if not workspaces or binding is None:
        raise ValueError('Complete workspace inventory and explicit binding required')
    digest=interco.digest(workspaces)
    if conn.dialect.name=='postgresql':
        conn.execute(text('LOCK TABLE '+','.join((*ANCHORS,*TABLES))+' IN ACCESS EXCLUSIVE MODE'))
    _check_empty(conn); baseline=_baseline(conn)
    ref_plan=ref.prepare(workspaces)
    inter_plan=interco.prepare(workspaces,binding)
    report_plans={w:reports.prepare(snap,w) for w in sorted(workspaces)}
    report_counts=Counter()
    for p in report_plans.values():report_counts.update(p['report']['counts'])
    participants={w for w,p in report_plans.items() if p['rows']}
    if not participants <= set(inter_plan['companies']):
        raise ValueError('A report anchor is absent or ambiguous in the global company inventory')
    inter_used={r[k] for r in inter_plan['rows'] for k in ('workspace_id','counterparty_workspace_id')}
    order=sorted(inter_used)+sorted(participants-inter_used)
    codes={w:f'INTERCO_FIXTURE_{i}' for i,w in enumerate(order,1)}
    sp=conn.begin_nested()
    try:
        org,companies,periods=interco._synthetic_targets(conn,inter_plan,additional_workspaces=participants)
        if set(companies)!=set(order) or len(set(companies.values()))!=len(companies):
            raise ValueError('Global anchor coverage mismatch')
        # The rollback check alone cannot catch a late change that leaves
        # foreign keys intact. Freeze all four shared tables before staging
        # dependent rows, including existing anchors outside this fixture.
        anchors=_baseline(conn, ANCHORS)
        ref_ids=ref._insert_synthetic(conn,ref_plan)
        inter_vals=interco._expected(conn,inter_plan,org,{w:companies[w] for w in inter_used},periods)
        inter_expected={interco._insert(conn,interco.FORM,v):v for v in inter_vals}
        report_expected={}
        for w in sorted(participants):
            per={sid:pid for (workspace,sid),pid in periods.items() if workspace==w}
            values=reports._expected_values(conn,report_plans[w],org,companies[w],per,codes[w])
            expected=reports.insert_reports(conn,companies[w],values)
            if set(expected)&set(report_expected):raise ValueError('Duplicate report SQL identity')
            report_expected.update(expected)
        if conn.dialect.name=='postgresql':conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
        # Perform all readbacks only after all four tables coexist.
        proof={'references':ref.verify(conn,ref_plan,ref_ids),
               'intercompany':interco.verify(conn,org,inter_expected),
               'reports':reports.verify(conn,org,report_expected)}
        for t,expected in ((interco.FORM,inter_expected),(reports.FORM,report_expected)):
            if conn.execute(text('SELECT count(*) FROM '+t)).scalar_one()!=len(expected):
                raise ValueError('Unexpected rows outside synthetic organization')
        for table,rows in _baseline(conn, ANCHORS).items():
            if rows!=anchors[table]:
                raise ValueError('Shared anchor changed: '+table)
        if interco.digest(workspaces)!=digest:
            raise ValueError('Global source inventory changed')
    finally:
        sp.rollback()
        if _baseline(conn)!=baseline:raise ValueError('Global rollback differs from initial rows')
    return {'scope':'global_multicompany_rollback_rehearsal','source_sha256':digest,
            'workspace_count':len(workspaces),'companies_staged':len(companies),
            'staged_tables':len(TABLES),'anchor_tables':len(ANCHORS),
            'components':proof,'source_inventories':{'references':ref_plan['report'],
            'intercompany':inter_plan['report'],'reports':dict(report_counts)},
            'rollback_verified':True,'normalized_rows_persisted':0,
            'postgresql_executed':conn.dialect.name=='postgresql',
            'phase1_combined_included':False,'official_selection_included':False,
            'global_visibility_authorized':False,'historical_approval_transferred':False,
            'eliminations_generated':False,'source_of_truth':'pilot_register',
            'production_authorized':False}

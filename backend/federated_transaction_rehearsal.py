"""RC22 phase 3: both recipe engines coexist under one rollback-only savepoint.

One already sealed company uses its exact SQL IDs; other company anchors are
synthetic and transient. Never use this module as a migration/production API.
No historical approvals, real ACL grants or official selection are imported.
"""
from contextlib import contextmanager
from sqlalchemy import text
from . import (combined_transaction_rehearsal as local,
               global_transaction_rehearsal as global_recipe,
               intercompany_migration as interco, reference_migration as ref,
               report_snapshot_migration as reports, normalized_journal_rehearsal as journal,
               normalized_bridge as bridge, migration_readback as rb,
               analysis_basis_rehearsal as basis)

TABLES = (*local.TABLES,*global_recipe.TABLES)
ANCHORS = global_recipe.ANCHORS
SELECTION_TABLES = (basis.BASIS, basis.RELEASE)
SELECTION_DEPENDENCIES = ('accounting.balance_snapshot', 'accounting.balance_line',
                          'accounting.statement_snapshot', 'accounting.statement_line',
                          'accounting.mapping_rule', 'accounting.account')


def _selection_empty(conn):
    for table in SELECTION_TABLES:
        if conn.execute(text('SELECT count(*) FROM '+table)).scalar_one():
            raise ValueError('Official selection target must be empty: '+table)


def _selection_inventory(snap,workspace):
    item=snap['workspaces'][workspace]
    p=basis.prepare(item['state'],workspace,item['revision'])['report']
    # Only the primary map has been independently verified. Secondary
    # selections must remain preserved, even if their source looks complete.
    others=[r for w,x in snap['workspaces'].items() if w!=workspace
            for r in x['state']['rows'].get(basis.BASIS,[])]
    return {'primary':p,'secondary_source_rows':len(others),
            'secondary_active_preserved':sum(not r.get('deleted') for r in others),
            'official_rows_written':0,'historical_approval_verified':False}


def _global_plan(snap,binding,workspace):
    if binding is None:raise ValueError('Explicit global binding required')
    workspaces=snap['workspaces']
    ip=interco.prepare(workspaces,binding);rp={w:reports.prepare(snap,w) for w in sorted(workspaces)}
    used={r[k] for r in ip['rows'] for k in ('workspace_id','counterparty_workspace_id')}
    participants={w for w,p in rp.items() if p['rows']}
    if not ({workspace}|participants|used)<=set(ip['companies']):raise ValueError('Absent or ambiguous company anchor')
    order=sorted(used)+sorted(participants-used)
    return ip,rp,used,participants,order,ref.prepare(workspaces)


def _anchors(conn,workspace,target,ip,order):
    company=target['company'];ids=target['ids'];p=ip['companies'][workspace]
    org=conn.execute(text('SELECT organization_id FROM core.company WHERE id=:c'),{'c':company}).scalar_one()
    if ids[p['company']['source_id']]!=company:raise ValueError('Sealed company ID mismatch')
    companies={workspace:company};periods={(workspace,s):ids[s] for s in p['periods']}
    codes={w:f'INTERCO_FIXTURE_{i}' for i,w in enumerate(order,1)}
    codes[workspace]=p['company']['values']['code']
    if len({v.casefold() for v in codes.values()})!=len(codes):raise ValueError('Synthetic anchor code collision')
    new={t:{} for t in ANCHORS}
    def insert(t,v):
        i=interco._insert(conn,t,v);new[t][i]=v;return i
    for w in order:
        if w==workspace:continue
        p=ip['companies'][w];co=p['company']['values']
        c=insert('core.company',{'organization_id':org,'code':codes[w],'legal_name':'Synthetic shared recipe company','currency_code':co['currency_code'],'country_code':co['country_code'],'accounting_standard':co['accounting_standard'],'active':True})
        companies[w]=c;years={sid:insert('core.fiscal_year',{'company_id':c,**y['values']}) for sid,y in p['years'].items()}
        for sid,period in p['periods'].items():
            periods[w,sid]=insert('core.period',{'company_id':c,'fiscal_year_id':years[period['references']['fiscal_year_id']],**period['values']})
    if len(set(companies.values()))!=len(companies) or len(set(periods.values()))!=len(periods):raise ValueError('Aliased shared anchors')
    return org,companies,periods,codes,new


@contextmanager
def _transaction(conn,snap,workspace,bindings,global_binding):
    """Single savepoint across ten tables, exact re-read, always rollback.

    Internal rollback-only context; not a production write interface.
    Tests may exercise synthetic SQL inside the savepoint.
    Caller owns a disposable outer transaction. Only the primary company's
    source map is sealed; other companies are temporary test anchors, not a
    migration of their complete records. Official selection remains separate.
    """
    journal._guard(conn)
    if conn.dialect.name=='postgresql':
        conn.execute(text('LOCK TABLE '+','.join(sorted(set((*TABLES,*ANCHORS,*local.ACL_TABLES,*SELECTION_TABLES,*SELECTION_DEPENDENCIES))))+' IN ACCESS EXCLUSIVE MODE'))
    item=snap['workspaces'][workspace];state=item['state'];revision=item['revision']
    digest=bridge.state_digest(snap['workspaces'])
    target=local._prepare_target(conn,snap,workspace,bindings)
    ip,rp,used,participants,order,refs=_global_plan(snap,global_binding,workspace)
    global_recipe._check_empty(conn);_selection_empty(conn);baseline=global_recipe._baseline(conn)
    selection=_selection_inventory(snap,workspace)
    if selection['primary']['source_state_sha256']!=bridge.state_digest(state):raise ValueError('Selection revision mismatch')
    sp=conn.begin_nested()
    try:
        local_staged=local._stage(conn,target)
        org,companies,periods,codes,new=_anchors(conn,workspace,target,ip,order)
        ref_ids=ref._insert_synthetic(conn,refs)
        inter_vals=interco._expected(conn,ip,org,{w:companies[w] for w in used},periods,sealed_workspace=workspace)
        inter_expected={interco._insert(conn,interco.FORM,v):v for v in inter_vals}
        report_expected={}
        for w in sorted(participants):
            per={sid:pid for (wid,sid),pid in periods.items() if w==wid}
            values=reports._expected_values(conn,rp[w],org,companies[w],per,codes[w],sealed_anchor=w==workspace)
            expected=reports.insert_reports(conn,companies[w],values)
            if set(expected)&set(report_expected):raise ValueError('Duplicate shared report identity')
            report_expected.update(expected)
        context={'company':target['company'],'ids':target['ids'],'selection_inventory':selection}
        yield context
        if conn.dialect.name=='postgresql':conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
        # All ten tables coexist here. Neither standalone recipe may roll back
        # before the other component is independently checked.
        proof={'local':local._verify(conn,target,local_staged),
               'references':ref.verify(conn,refs,ref_ids),
               'intercompany':interco.verify(conn,org,inter_expected),
               'reports':reports.verify(conn,org,report_expected)}
        for t,expected in ((interco.FORM,inter_expected),(reports.FORM,report_expected)):
            if conn.execute(text('SELECT count(*) FROM '+t)).scalar_one()!=len(expected):raise ValueError('Unexpected global row')
        after=global_recipe._baseline(conn)
        for t in ANCHORS:
            current={r[0]:r for r in after[t]}
            if any(current.get(r[0])!=r for r in baseline[t]):raise ValueError('Sealed anchor changed')
            if set(current)!={r[0] for r in baseline[t]}|set(new[t]):raise ValueError('Unexpected anchor cardinality: '+t)
            for aid,values in new[t].items():
                actual=conn.execute(text('SELECT '+','.join(values)+' FROM '+t+' WHERE id=:i'),{'i':aid}).mappings().one()
                if any(not rb.equal(actual[k],v) for k,v in values.items()):raise ValueError('Secondary anchor mismatch: '+t)
        if {r['id'] for r in conn.execute(text('SELECT id FROM core.company')).mappings()}!=set(companies.values()):raise ValueError('Unexpected company anchor')
        if local._acl(conn)!=target['acl'] or bridge.state_digest(snap['workspaces'])!=digest:raise ValueError('Shared source or ACL changed')
    finally:
        sp.rollback()
        if global_recipe._baseline(conn)!=baseline:raise ValueError('Global rollback differs from baseline')
        local._verify_rollback(conn,target,state,workspace,revision)
        _selection_empty(conn)
    context['result']={'scope':'federated_rollback_only_rehearsal','source_sha256':digest,'workspace_count':len(snap['workspaces']),
            'staged_tables':len(TABLES),'companies_checked':len(companies),'sealed_companies':1,
            'synthetic_secondary_anchors':len(companies)-1,'secondary_anchor_rows_verified':sum(map(len,new.values())),'components':proof,
            'rollback_verified':True,'normalized_rows_persisted':0,'postgresql_executed':conn.dialect.name=='postgresql',
            'official_selection_included':False,'analysis_selection_inventory':selection,
            'historical_approval_transferred':False,'official_posting':False,
            'source_of_truth':'pilot_register','production_authorized':False}


def rehearse(conn,snap,workspace,bindings,global_binding):
    """Production data is never approved or selected by this recipe.

    The official source inventory participates in the same verified revision,
    but its actual selection remains explicitly blocked.
    """
    with _transaction(conn,snap,workspace,bindings,global_binding) as context:
        _selection_empty(conn)
    return context['result']

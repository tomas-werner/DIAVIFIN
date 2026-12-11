"""Bind an explicit auxiliary simulation to persisted SQL drafts in recipe.

Never create a Cloud4 matching request, expose target IDs, certify residuals
or post entries. The target must be the existing disposable local PG profile.
"""
from decimal import Decimal
from sqlalchemy import text
from fastapi import HTTPException
from . import (auxiliary_ledger as auxiliary, collaboration as c,
               statement_builder as sb, normalized_journal_rehearsal as j,
               journal_persistence_readback as persisted)


def _bind_pairs(simulation,mappings):
    """Classify explicit source pairs using independently verified mappings."""
    by_source={r['source_line_id']:r for r in mappings}
    if len(by_source)!=len(mappings) or len({r['target_line_id'] for r in mappings})!=len(mappings):
        raise ValueError('Ambiguous persisted line mapping')
    rows=[];mapped=Decimal(0);preserved=Decimal(0)
    for i,pair in enumerate(simulation['pairs'],1):
        left=by_source.get(pair['debit_line_id']);right=by_source.get(pair['credit_line_id'])
        amount=Decimal(pair['amount'])
        if left is not None and right is not None:
            if left['target_entry_id']==right['target_entry_id']:
                raise ValueError('Mapped pair must use distinct entries')
            status='mapped_draft_pair';mapped+=amount
        else:
            status='preserved_source_pair';preserved+=amount
        rows.append(dict(pair_number=i,amount=pair['amount'],status=status,
            debit_mapped=left is not None,credit_mapped=right is not None))
    if mapped+preserved!=Decimal(simulation['total_proposed']):
        raise ValueError('Simulation handoff amount mismatch')
    return dict(pairs=rows,mapped_draft_pairs=sum(r['status']=='mapped_draft_pair' for r in rows),
        preserved_source_pairs=sum(r['status']=='preserved_source_pair' for r in rows),
        mapped_gross_amount=format(mapped,'.2f'),preserved_gross_amount=format(preserved,'.2f'),
        executable_requests=0,residuals_verified=False,write_authorized=False,production_authorized=False)


def _preview(conn,state,workspace,revision,manifest,request,simulation_digest):
    persisted._guard(conn)
    body=auxiliary.MatchingPreview.model_validate(request)
    if body.revision!=revision:raise ValueError('Stale simulation revision')
    selection=auxiliary.Selection.model_validate(body.model_dump(include=set(auxiliary.Selection.model_fields)))
    companies=[r['id'] for r in state['rows'].get('core.company',[]) if not r.get('deleted')]
    if len(companies)!=1:raise ValueError('Ambiguous source company')
    try:
        report=auxiliary.report(c.record_map(state),companies[0],selection)
        report['workspace_id']=workspace;report['digest']=sb.digest(report)
        if report['digest']!=body.report_digest:raise ValueError('Stale source report')
        simulation=auxiliary.simulate_pairs(report['matching_preflight'],body.pairs)
    except HTTPException as exc:
        raise ValueError('Source simulation refused') from exc
    simulation.update(workspace_id=workspace,revision=revision,year_id=selection.year_id,
        as_of=selection.end_date,report_digest=report['digest'])
    if sb.digest(simulation)!=simulation_digest:raise ValueError('Simulation digest mismatch')
    proof=persisted.verify_persisted(conn,state,workspace,revision,manifest)
    plan=j.prepare(state,workspace,revision)
    company=conn.execute(text('SELECT company_id FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),
        {'w':workspace}).scalar_one()
    ids=dict(conn.execute(text('SELECT source_id,target_id FROM pilot_bridge.source_map WHERE workspace_id=:w AND source_revision=:r'),
        {'w':workspace,'r':revision}).all())
    with conn.begin_nested():
        handoff=j._verify_matching_handoff(conn,state,plan,company,ids,selection.model_dump())['matching_handoff']
        mappings=conn.execute(text('SELECT source_line_id,target_line_id,target_entry_id FROM '+j.LINE_MAP+
            ' WHERE workspace_id=:w AND company_id=:c AND source_revision=:r'),
            {'w':workspace,'c':company,'r':revision}).mappings().all()
        if len(mappings)!=proof['line_rows_verified']:raise ValueError('Persisted mapping count mismatch')
        bound=_bind_pairs(simulation,mappings)
    return dict(scope='persisted_matching_simulation_readonly',workspace_id=workspace,revision=revision,
        simulation_digest=simulation_digest,report_digest=report['digest'],mapping_sha256=proof['mapping_sha256'],
        source_mapping_verified=handoff['source_mapping_verified'],archive_authenticated=False,
        source_of_truth='pilot_register',read_only=True,request_created=False,
        official_posting=False,**bound)


def preview_from_archive(conn,archive,scratch,source,workspace,expected_revision,request,simulation_digest,*,start_revision=0):
    """Recompute from an authenticated frozen archive, never the browser data."""
    from .migration_preservation import verified_journal_snapshot
    persisted._guard(conn)
    with verified_journal_snapshot(archive,scratch,source,workspace,expected_revision,
            start_revision=start_revision) as (snap,manifest,evidence):
        result=_preview(conn,snap['workspaces'][workspace]['state'],workspace,expected_revision,
            manifest,request,simulation_digest)
    return {**result,'archive_authenticated':True,'archive_handoff':{**evidence,
        'source_unchanged':True,'archive_unchanged':True,'temporary_restore_removed':True}}

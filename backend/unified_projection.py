"""RC31.2: shared source, atomic disposable SQL recipe, no production posting.
The canonical pilot is not changed. Documentary subsets are projected; excluded data remain in the pilot.
"""
import collections, json, os
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from . import collaboration as c, normalized_bridge as b, legacy_normalization as legacy, accounting_ledger as l, ledger_bridge as ledger, accounting_proposals as ap

from . import code_policy_projection as code_rules, source_provenance
from . import projection_reconciliation as reconciliation, analytic_projection as analytic, budget_projection as budget, migration_readback as migration, asset_projection as assets, import_projection as imports, treasury_projection as treasury, analysis_projection as analysis, market_projection as markets

router=APIRouter(prefix='/api/collab',tags=['unified-projection'])
JOURNAL_TYPES={'purchase','sale','bank','cash','general','opening'}


def prepare(state,wid,revision):
    p=legacy.prepare(state,wid,revision)
    cid=p['company_links']['company_source_id']; rec=c.record_map(state)
    analytic_plan=analytic.prepare(state,p['base'],cid)
    budget_plan=budget.prepare(state,p['base'],analytic_plan['dimensions'],cid,revision)
    asset_plan=assets.prepare(state,p['base'],analytic_plan['dimensions'],cid)
    import_plan=imports.prepare(state,p['base'],cid)
    policy_rows=code_rules.prepare(rec,cid,revision,import_plan['rows'])
    treasury_plan=treasury.prepare(state,p['base'],cid)
    analysis_plan=analysis.prepare(state,p['base'],analytic_plan['dimensions'],cid,budget_plan['rows']+treasury_plan['rows'])
    market_plan=markets.prepare(state,p['base'],analysis_plan,cid)
    try: lp=ledger.approved_plan(state,cid)
    except HTTPException as exc: raise ValueError('Écriture contrôlée invalide : '+str(exc.detail)) from None
    analytic.extend_journal(analytic_plan,lp)
    refs={r['source_id']:r for r in p['base']['rows']}; journals=[]
    journal_counts=collections.Counter(r['values'].get('code') for form,r in rec.values() if form==l.JOURNAL and l.active(r) and r.get('company')==cid and isinstance(r['values'].get('code'),str))
    # Migrate valid company-level references even without approved entries.
    # Unusable unused references remain in the pilot; no ambiguous code is picked.
    es,ls=l.group(rec)
    required={es[x['source_entry_id']]['values']['journal_id'] for x in lp['entries']}
    preserved=collections.Counter(); journal_omitted=collections.Counter()
    for jid,(form,j) in sorted(rec.items()):
        if form!=l.JOURNAL or not l.active(j):continue
        jv=j['values'];code=jv.get('code');kind=jv.get('journal_type');origin=jv.get('source_type')
        reason=None
        if j.get('company')!=cid or j.get('year') not in (None,''):
            reason='scope'
        elif not l.valid_journal_code(code) or not l.text(jv.get('name'),160) or not isinstance(kind,str) or kind not in JOURNAL_TYPES:
            reason='invalid_reference'
        elif journal_counts[code]!=1:
            reason='ambiguous_code'
        elif jv.get('source_document_id') not in (None,''):
            reason='document_not_migrated'
        elif origin not in (None,'') and (not isinstance(origin,str) or origin not in source_provenance.KINDS):
            reason='invalid_origin'
        if reason:
            if jid in required:raise ValueError('Journal utilisé non conforme ou référence non projetable.')
            preserved[reason]+=1;continue
        r={'table':l.JOURNAL,'source_id':jid,'source_status':j['status'],'sha256':legacy.sha(j),
           'values':{k:jv[k] for k in ('code','name','journal_type')},'references':{'company_id':cid}}
        journals.append(r);refs[jid]=r
        for k,value in jv.items():
            if k not in r['values'] and value not in (None,''):
                journal_omitted[l.JOURNAL+'.'+k]+=1
    if not required<=refs.keys():raise ValueError('Journal utilisé non couvert par la projection.')
    history=imports.prepare_historical(state,p['base'],journals,cid,revision)
    origins=source_provenance.prepare(rec,p['base']['rows']+journals,cid)
    for eid in sorted(x['source_entry_id'] for x in lp['entries']):
        e=es[eid];v=e['values']
        for rid,kind in [(v['period_id'],l.PERIOD),(e['year'],l.FY),*( (x['values']['account_id'],l.ACCOUNT) for x in ls[eid])]:
            if rid not in refs or refs[rid]['table']!=kind:raise ValueError('Référence du journal non couverte par la passerelle commerciale.')
    # Reconcile the exact source IDs, not labels, across every plan. A proposal link
    # is evidence only; it is not another entry and must never add to ledger totals.
    projected={r['source_id'] for r in p['base']['rows']+p['extra']+journals+analytic_plan['dimensions']+budget_plan['rows']+asset_plan['rows']+import_plan['rows']+treasury_plan['rows']+analysis_plan['rows']+policy_rows}
    book_ids={x['source_entry_id'] for x in lp['entries']}|{x['source_line_id'] for x in lp['lines']}
    if projected&book_ids:raise ValueError('Double comptage des identifiants source.')
    links=[];seen=set()
    for eid in sorted(x['source_entry_id'] for x in lp['entries']):
        marker=es[eid].get(ap.MARK)
        if marker is None:continue
        if not isinstance(marker,dict) or marker.get('schema')!=ap.VERSION or marker.get('sha256')!=ap.digest({k:v for k,v in marker.items() if k!='sha256'}) or marker.get('source_kind') not in ('invoice','payment'):raise ValueError('Provenance proposition invalide.')
        kind=marker['source_kind'];rid=marker.get('source_id');form={'invoice':'operations.invoice','payment':'treasury.payment'}[kind]
        if rid not in refs or refs[rid]['table']!=form or (kind,rid) in seen:raise ValueError('Pièce source non projetée ou liée plusieurs fois.')
        seen.add((kind,rid));links.append({'source_id':rid,'source_form':form,'entry_id':eid})
    coverage=legacy.coverage(state,p['base'],p['extra']+journals+analytic_plan['dimensions']+budget_plan['rows']+asset_plan['rows']+import_plan['rows']+treasury_plan['rows']+analysis_plan['rows']+policy_rows+[{'source_id':rid,'table':rec[rid][0]} for rid in sorted(book_ids)])
    coverage['excluded_import_batches']=history['report']['preserved_batches']
    # The source record hash identifies one complete revision, not official balances.
    report={'status':'dry_run_completed','workspace_id':wid,'source_revision':revision,'source_state_sha256':b.state_digest(state),'coverage':coverage,'commercial_and_directory_rows':len(p['base']['rows'])+len(p['extra'])+len(analytic_plan['dimensions']),'journal_references':len(journals),'approved_entries':lp['entry_count'],'approved_lines':lp['line_count'],'total_debit':str(lp['total_debit']),'total_credit':str(lp['total_credit']),'explicit_proposal_links':len(links),'ledger_excluded_entries':sum(1 for code,r in rec.values() if code==l.ENTRY and l.active(r))-lp['entry_count'],'ledger_excluded_lines':sum(1 for code,r in rec.values() if code==l.LINE and l.active(r))-lp['line_count'],'official_posting':False,'production_authorized':False,'full_migration':False}
    # Coverage is not migration readiness: preserve the omitted-field inventory and
    # never present a dry run as a successful transfer or production clearance.
    omitted=dict(p['report']['base_nonempty_fields_not_projected'])
    omitted.update(journal_omitted)
    report['journal_reference_coverage']={'projected':len(journals),'used_by_approved_entries':len(required),
        'preserved':dict(preserved),'source_metadata_kept_separately':dict(journal_omitted),
        'target_validation_status':'draft','official_posting':False}
    for field,count in analytic_plan['report']['recovered_base_fields'].items():
        if omitted.get(field)!=count:raise ValueError('Couverture des champs analytiques incoherente.')
        del omitted[field]
    for field,count in market_plan['report']['recovered_base_fields'].items():
        if omitted.get(field,0)<count:raise ValueError('Couverture des liens marchés incohérente.')
        omitted[field]-=count
        if not omitted[field]:del omitted[field]
    origin_fields=source_provenance.counts(origins)
    if any(omitted.get(field)!=count for field,count in origin_fields.items()):
        raise ValueError('Couverture des origines de saisie incohérente.')
    from . import allocation_migration
    report['allocation_migration']=allocation_migration.prepare(state,cid,revision,mapped=projected,ledger_lines={x['source_line_id'] for x in lp['lines']})
    if policy_rows:report['account_code_policy']=code_rules.summary(policy_rows)
    report['markets']=market_plan['report']
    report['mission_projection']=p['report']['mission_projection']
    report['analytic']=analytic_plan['report']
    report['budget']=budget_plan['report']
    report['assets']=asset_plan['report']
    report['import_history']=import_plan['report']
    report['historical_sage']=history['report']
    report['treasury_history']=treasury_plan['report']
    report['analysis_history']=analysis_plan['report']
    report['cutover']={'source_of_truth':'pilot_register','status':'blocked',
        'unmapped_active_rows':coverage['unmapped'],'archived_rows':coverage['archived'],
        'excluded_import_batches':coverage['excluded_import_batches'],
        'import_receipt_rows_outside_projection':coverage['import_receipt_rows_outside_projection'],
        'base_nonempty_fields_not_projected':omitted,
        'base_nonempty_field_occurrences':sum(omitted.values()),
        'source_provenance_candidates':origin_fields,
        'base_fields_without_preservation':{k:v for k,v in omitted.items() if k not in origin_fields},
        'ledger_excluded_entries':report['ledger_excluded_entries'],
        'ledger_excluded_lines':report['ledger_excluded_lines'],
        'journal_dimension_fields_not_projected':analytic_plan['report']['journal_dimension_fields_not_projected'],
        'approvals_transferred':False,'postgresql_validated':False,
        'production_cutover':False,'exact_readback':'required_on_disposable_target'}
    owners=sum(bool(r.get('pilot_assignee')) and not r.get('deleted') for r in state['rows'].get('workflow.task',[]))
    if owners:
        report['cutover']['task_assignments_requiring_explicit_identity']=owners
    p['base']['summary']['sage_import_batches_excluded']=history['report']['preserved_batches']
    p['base']['summary']['rc312_unified']=report
    p['base']['summary']['rc312_lineage']=links
    return {'legacy':p,'provenance_rows':origins,'code_policy_rows':policy_rows,'journals':journals,'ledger':lp,'links':links,'analytic':analytic_plan,'budget':budget_plan,'assets':asset_plan,'import_history':import_plan,'historical_sage':history,'treasury_history':treasury_plan,'analysis_history':analysis_plan,'markets':market_plan,'report':report}


def apply_synthetic(state,wid,revision,url,org_code='RC312_RECIPE'):
    """One disposable transaction. Failed journal/reference/readback rolls back all inserts.
    The SQL backend is tested separately; this must never be called by HTTP.
    """
    p=prepare(state,wid,revision);q=p['legacy'];report=p['report'];cid=q['company_links']['company_source_id']
    def extension(conn,base,ids,org,company):
        legacy.insert_extension(conn,q,ids,org,company)
        analytic.insert(conn,p['analytic'],ids,company,wid,revision)
        budget.insert(conn,p['budget'],ids,company,wid,revision)
        assets.insert(conn,p['assets'],ids,company,wid,revision)
        imports.insert(conn,p['import_history'],ids,company,wid,revision)
        treasury.insert(conn,p['treasury_history'],ids,company,wid,revision)
        analysis.insert(conn,p['analysis_history'],ids,company,wid,revision)
        markets.attach_invoice_links(conn,p['markets'],ids,company)
        for r in p['journals']:
            v={**r['values'],'company_id':company,'source_type':'import','validation_status':'draft'}
            out=conn.execute(text('INSERT INTO accounting.journal(company_id,code,name,journal_type,source_type,validation_status) VALUES(:company_id,:code,:name,:journal_type,:source_type,:validation_status) RETURNING id,company_id,code,name,journal_type,source_type,validation_status'),v).mappings().one()
            if any(out[k]!=x for k,x in v.items()):raise ValueError('Journal cible différent.')
            ids[r['source_id']]=out['id']
            conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:wid,:rev,:sid,:tab,:tid,:status,:sha)'),{'wid':wid,'rev':revision,'sid':r['source_id'],'tab':l.JOURNAL,'tid':out['id'],'status':r['source_status'],'sha':r['sha256']})
        imports.insert_historical(conn,p['historical_sage'],ids,company)
        conn.execute(text('INSERT INTO ledger_projection.binding(workspace_id,source_company_id,company_id) VALUES (:w,:s,:c)'),{'w':wid,'s':cid,'c':company})
        source_provenance.insert(conn,p['provenance_rows'],ids,company,wid,revision)
        ledger.publish(conn,wid,cid,revision,report['source_state_sha256'],p['ledger'],dimension_ids=ids)
        code_rules.insert(conn,p['code_policy_rows'],ids,company,wid,revision)
        # Exact independent readback, still in the target transaction.
        rec=c.record_map(state)
        result=reconciliation.verify(conn,p,rec,ids,wid,revision,company)
        report['exact_readback']=result
        report['analytic_readback']=analytic.verify(conn,p['analytic'],ids,company)
        report['budget_readback']=budget.verify(conn,p['budget'],ids,company,wid,revision)
        report['historical_sage_readback']=imports.verify_historical(conn,p['historical_sage'],ids,company)
        report['migration_readback']=migration.verify(conn,p,ids,company,organization=org)
        from . import normalized_allocation_links
        report['allocation_link_readback']=normalized_allocation_links.verify(conn,state,wid,revision,company,cid)
        expected_e={x['source_entry_id'] for x in p['ledger']['entries']}
        for link in p['links']:
            actual=conn.execute(text('SELECT target_table,target_id FROM pilot_bridge.source_map WHERE workspace_id=:w AND source_revision=:r AND source_id=:s'),{'w':wid,'r':revision,'s':link['source_id']}).one()
            if tuple(actual)!=(link['source_form'],ids[link['source_id']]) or link['entry_id'] not in expected_e:raise ValueError('Provenance métier non réconciliée.')
        if conn.execute(text('SELECT count(*) FROM accounting.journal_entry WHERE company_id=:c'),{'c':company}).scalar_one():raise ValueError('Écriture officielle inattendue.')
    result=b.apply_many_test([q['base']],url,org_code,_extension=extension)[0]
    return {'status':result['status'],'report':report,'production_authorized':False}


@router.get('/workspaces/{wid}/unified-projection')
def diagnostic(wid:str,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user)
        if role!='reviewer':raise HTTPException(403,'Diagnostic réservé au contrôleur.')
        rev=space['revision'];state=json.loads(space['state'])
    digest=b.state_digest(state)
    try:result=prepare(state,wid,rev)['report']
    except (ValueError,TypeError,KeyError,OverflowError) as exc:
        result={'status':'blocked_source','source_revision':rev,'source_state_sha256':digest,'reason':str(exc)[:240] if isinstance(exc,ValueError) else 'Données sources incomplètes ou format invalide.','production_authorized':False}
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user)
        if role!='reviewer':raise HTTPException(403,'Diagnostic réservé au contrôleur.')
        if space['revision']!=rev or b.state_digest(json.loads(space['state']))!=digest:raise HTTPException(409,'Dossier modifié pendant le diagnostic. Actualiser.')
    response.headers['Cache-Control']='no-store'
    return result


@router.get('/workspaces/{wid}/allocation-migration-audit')
def allocation_audit(wid:str,response:Response,user=Depends(c.require_user)):
    """Read-only preflight; approval history is checked in one source transaction."""
    from . import allocation_migration
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user)
        if role!='reviewer':raise HTTPException(403,'Diagnostic reserve au controleur.')
        state=json.loads(space['state'])
        try:
            result=allocation_migration.audit(conn,wid,state,space['company_id'],space['revision'])
        except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
            raise HTTPException(503,'Preuves de migration analytique incoherentes.') from exc
    response.headers['Cache-Control']='no-store'
    return result

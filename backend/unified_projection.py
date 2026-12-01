"""RC31.2: shared source, atomic disposable SQL recipe, no production posting.
The canonical pilot is not changed. Legacy and Sage histories remain excluded.
"""
import collections, json, os, re
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from . import collaboration as c, normalized_bridge as b, legacy_normalization as legacy, accounting_ledger as l, ledger_bridge as ledger, accounting_proposals as ap

router=APIRouter(prefix='/api/collab',tags=['unified-projection'])
JOURNAL_TYPES={'purchase','sale','bank','cash','general','opening'}


def prepare(state,wid,revision):
    p=legacy.prepare(state,wid,revision)
    cid=p['company_links']['company_source_id']; rec=c.record_map(state)
    try: lp=ledger.approved_plan(state,cid)
    except HTTPException as exc: raise ValueError('Écriture contrôlée invalide : '+str(exc.detail)) from None
    refs={r['source_id']:r for r in p['base']['rows']}; journals=[]; codes=set()
    journal_counts=collections.Counter(r['values'].get('code') for form,r in rec.values() if form==l.JOURNAL and l.active(r) and r.get('company')==cid and isinstance(r['values'].get('code'),str))
    # Only journals actually used by approved controlled entries. Others remain outside.
    es,ls=l.group(rec)
    for eid in sorted(x['source_entry_id'] for x in lp['entries']):
        e=es[eid];v=e['values'];jid=v['journal_id']; j=rec[jid][1];jv=j['values']
        if jid not in refs:
            if not isinstance(jv.get('code'),str) or not re.fullmatch('[A-Z0-9_-]{1,16}',jv['code']) or not l.text(jv.get('name'),160) or jv.get('journal_type') not in JOURNAL_TYPES or jv['code'] in codes or journal_counts[jv['code']]!=1:
                raise ValueError('Journal utilisé non conforme ou code ambigu.')
            # Never silently transfer a document reference or metadata as an official approval.
            if jv.get('source_document_id') not in (None,''):raise ValueError('Journal avec document source non projetable.')
            codes.add(jv['code']);r={'table':l.JOURNAL,'source_id':jid,'source_status':j['status'],'sha256':legacy.sha(j),'values':{k:jv[k] for k in ('code','name','journal_type')},'references':{'company_id':cid}};journals.append(r);refs[jid]=r
        for rid,kind in [(v['period_id'],l.PERIOD),(e['year'],l.FY),*( (x['values']['account_id'],l.ACCOUNT) for x in ls[eid])]:
            if rid not in refs or refs[rid]['table']!=kind:raise ValueError('Référence du journal non couverte par la passerelle commerciale.')
    # Reconcile the exact source IDs, not labels, across every plan. A proposal link
    # is evidence only; it is not another entry and must never add to ledger totals.
    projected={r['source_id'] for r in p['base']['rows']+p['extra']+journals}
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
    coverage=legacy.coverage(state,p['base'],p['extra']+journals+[{'source_id':rid,'table':rec[rid][0]} for rid in sorted(book_ids)])
    # The source record hash identifies one complete revision, not official balances.
    report={'status':'dry_run_completed','workspace_id':wid,'source_revision':revision,'source_state_sha256':b.state_digest(state),'coverage':coverage,'commercial_and_directory_rows':len(p['base']['rows'])+len(p['extra']),'journal_references':len(journals),'approved_entries':lp['entry_count'],'approved_lines':lp['line_count'],'total_debit':str(lp['total_debit']),'total_credit':str(lp['total_credit']),'explicit_proposal_links':len(links),'ledger_excluded_entries':sum(1 for code,r in rec.values() if code==l.ENTRY and l.active(r))-lp['entry_count'],'ledger_excluded_lines':sum(1 for code,r in rec.values() if code==l.LINE and l.active(r))-lp['line_count'],'official_posting':False,'production_authorized':False,'full_migration':False}
    p['base']['summary']['rc312_unified']=report
    p['base']['summary']['rc312_lineage']=links
    return {'legacy':p,'journals':journals,'ledger':lp,'links':links,'report':report}


def apply_synthetic(state,wid,revision,url,org_code='RC312_RECIPE'):
    """One disposable transaction. Failed journal/reference/readback rolls back all inserts.
    The SQL backend is tested separately; this must never be called by HTTP.
    """
    p=prepare(state,wid,revision);q=p['legacy'];report=p['report'];cid=q['company_links']['company_source_id']
    def extension(conn,base,ids,org,company):
        legacy.insert_extension(conn,q,ids,org,company)
        for r in p['journals']:
            v={**r['values'],'company_id':company,'source_type':'import','validation_status':'draft'}
            out=conn.execute(text('INSERT INTO accounting.journal(company_id,code,name,journal_type,source_type,validation_status) VALUES(:company_id,:code,:name,:journal_type,:source_type,:validation_status) RETURNING id,company_id,code,name,journal_type,source_type,validation_status'),v).mappings().one()
            if any(out[k]!=x for k,x in v.items()):raise ValueError('Journal cible différent.')
            ids[r['source_id']]=out['id']
            conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:wid,:rev,:sid,:tab,:tid,:status,:sha)'),{'wid':wid,'rev':revision,'sid':r['source_id'],'tab':l.JOURNAL,'tid':out['id'],'status':r['source_status'],'sha':r['sha256']})
        conn.execute(text('INSERT INTO ledger_projection.binding(workspace_id,source_company_id,company_id) VALUES (:w,:s,:c)'),{'w':wid,'s':cid,'c':company})
        ledger.publish(conn,wid,cid,revision,report['source_state_sha256'],p['ledger'])
        # Verify the journal, period, and account target IDs against the same source map.
        rec=c.record_map(state); params={'w':wid,'r':revision,'c':company}
        er=conn.execute(text('SELECT source_entry_id,journal_id,period_id FROM ledger_projection.entry WHERE workspace_id=:w AND revision=:r AND company_id=:c'),params).mappings().all()
        lr=conn.execute(text('SELECT source_line_id,source_entry_id,account_id,debit,credit FROM ledger_projection.line WHERE workspace_id=:w AND revision=:r AND company_id=:c'),params).mappings().all()
        expected_e={x['source_entry_id'] for x in p['ledger']['entries']};expected_l={x['source_line_id']:x for x in p['ledger']['lines']}
        if {x['source_entry_id'] for x in er}!=expected_e or {x['source_line_id'] for x in lr}!=set(expected_l):raise ValueError('Identifiants de projection comptable non réconciliés.')
        for x in er:
            v=rec[x['source_entry_id']][1]['values']
            if (x['journal_id'],x['period_id'])!=(ids[v['journal_id']],ids[v['period_id']]):raise ValueError('Correspondance journal/période non réconciliée.')
        for x in lr:
            v=rec[x['source_line_id']][1]['values'];e=expected_l[x['source_line_id']]
            if (x['source_entry_id'],x['account_id'],x['debit'],x['credit'])!=(e['source_entry_id'],ids[v['account_id']],e['debit'],e['credit']):raise ValueError('Correspondance compte/montant non réconciliée.')
        count=conn.execute(text('SELECT count(*) FROM pilot_bridge.source_map WHERE workspace_id=:w AND source_revision=:r'),{'w':wid,'r':revision}).scalar_one()
        if count!=report['commercial_and_directory_rows']+report['journal_references']:raise ValueError('Couverture commerciale non réconciliée.')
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

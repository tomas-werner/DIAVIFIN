"""Synthetic neutral return CSV, identity parity and exact receipt provenance."""
import copy,csv,io,json,sys,tempfile
from hashlib import sha256
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_closing_review_rc274 import setup_closing
from backend import sage_exchange as sx, sage_supervision as ss, collaboration as c
from backend.restore_copy import restore_copy


def return_csv(pkg,ext='000012',changes=None,cols=ss.RETURN_COLUMNS):
    out=io.StringIO(newline='');w=csv.DictWriter(out,fieldnames=cols,delimiter=';');w.writeheader()
    for i,x in enumerate(pkg['lines'],1):
        data={k:x[k] for k in ('source_line_id',*ss.RETURN_FIELDS)}
        data.update(external_entry_id=ext,external_line_id=f'{i:05d}')
        if changes and i in changes:data.update(changes[i])
        w.writerow(data)
    return '\ufeff'+out.getvalue()


def prepare(e,base,rev,post):
    cand=e.get(base).json()['candidates'][0]
    body=dict(revision=rev(),year_id=cand['year_id'],target_dossier='SAGE-FICTIF',mapping_reference='Plan fictif RC12',entry_ids=[cand['id']],accounts=[dict(source_id=x['id'],external_code=x['code']) for x in cand['accounts']],journals=[dict(source_id=cand['journal_id'],external_code=cand['journal_code'])],confirm_checked_no_duplicate=True)
    p=post(e,base+'/preview',body);saved=post(e,base+'/packages',{**body,'preview_sha256':p['sha256']})
    return saved['id'],p


def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,cl,wid,url,adm,ac,add,approve,post,update,state,rev=setup_closing(td)
        a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/sage-exchange';ext=url+'/external-adapter'
        # Single/batch identity collision parity; identical replay remains idempotent.
        acc=ac['5141'];r=next(x for x in state()['state']['rows']['accounting.account'] if x['id']==acc)
        ev=dict(system='sage',dossier='SAGE-FICTIF',event_id='S1',entity='accounting.account',external_id='ACC-001',external_version=1,local_id=acc,fields={k:r['values'][k] for k in ('code','name')},evidence='Export fictif independant')
        def receive(event,code=200):return post(e,ext+'/events',dict(revision=rev(),year_id='fy',event=event),code)
        first=receive(ev);old=rev();assert receive(ev)['replayed'] and rev()==old
        collision={**ev,'event_id':'S2','external_id':'ACC-002'}
        receive(collision,409)
        receive({**ev,'event_id':'S3','external_version':2,'local_id':ac['7111']},409)
        blocked=post(e,ext+'/batches/preview',dict(revision=rev(),year_id='fy',events=[collision]));assert not blocked['ready'] and rev()==old
        post(a,ext+'/reviews',dict(revision=rev(),event_id=first['id'],event_sha256=first['sha256'],decision='reject',evidence='Rejet fictif',confirm_independent=True))
        receive(collision)
        # Return file exact round trip, with zero-padded external identifiers.
        pid,p=prepare(e,base,rev,post);text=return_csv(p,cols=tuple(reversed(ss.RETURN_COLUMNS)))
        def req(**kw):return dict(revision=rev(),package_id=pid,package_sha256=p['sha256'],file_text=text)|kw
        def preview(**kw):return post(a,base+'/return-file-preview',req(**kw))
        def commit(report,code=200,**kw):return post(a,base+'/return-file-reconcile',req(preview_sha256=report['preview_sha256'],evidence_reference='Retour fictif independant',confirm_independent_return=True)|kw,code)
        before=rev();before_journal=copy.deepcopy(state()['state']['rows']['accounting.journal_entry']);good=preview();assert good['ready_for_independent_attestation'] and good['text_sha256']==sha256(text.encode()).hexdigest() and rev()==before
        for client,code in [(e,403),(v,403),(o,404)]:post(client,base+'/return-file-preview',req(),code)
        post(a,base+'/return-file-preview',req(file_text='source_line_id;source_line_id\na;b\n'),422)
        post(a,base+'/return-file-preview',req(file_text=return_csv(p,changes={1:{'debit':'1,00'}})),422)
        post(a,base+'/return-file-preview',req(file_text=text+';\n'),422)
        post(a,base+'/return-file-preview',req(file_text=text.replace('000012','000012\x00')),422)
        wrong=preview(file_text=return_csv(p,changes={1:{'debit':'999'}}));assert not wrong['ready_for_independent_attestation'] and 'field_mismatch' in {x['code'] for x in wrong['issues']}
        incomplete=preview(file_text='\n'.join(text.splitlines()[:-1])+'\n');assert 'missing_source_line' in {x['code'] for x in incomplete['issues']}
        duplicate=preview(file_text=return_csv(p,changes={2:{'external_line_id':'00001'}}));assert 'duplicate_external_line' in {x['code'] for x in duplicate['issues']}
        commit(good,409,file_text=text.replace('000012','000013'));commit(good,422,confirm_independent_return=False);assert rev()==before
        # Any other committed operation invalidates the diagnostic, including nonaccounting events.
        receive({**ev,'event_id':'S4','external_id':'ACC-003','local_id':ac['7111'],'fields':{'code':'7111','name':'Vente'}})
        commit(good,409);good=preview();saved=commit(good);assert not saved['official_posting']
        current=state()['state'];assert current['rows']['accounting.journal_entry']==before_journal
        rec=c.record_map(current);packages,acks,*_=sx.verify_receipts(rec);m=acks[pid][1]
        assert m['return_file']=={'format':'neutral-csv-v1','text_sha256':good['text_sha256'],'rows_sha256':sx.digest(m['lines']),'row_count':2}
        assert {x['external_entry_id'] for x in m['lines']}=={'000012'} and {x['external_line_id'] for x in m['lines']}=={'00001','00002'}
        post(a,base+'/return-file-preview',req(),409)
        # Even with a recomputed outer receipt seal, invalid canonical row proof is refused.
        bad=copy.deepcopy(current);r=next(x for x in bad['rows']['imports.batch'] if x['id']==saved['id']);m2=json.loads(r['values']['mapping']);m2['return_file']['rows_sha256']='0'*64;m2.pop('sha256');r['values']['mapping']=c.dumps(sx.seal(m2))
        try:sx.verify_receipts(c.record_map(bad));raise AssertionError('Altered proof accepted')
        except ValueError:pass
        # External entry ID reuse across packages, independent of file spelling.
        eid=add('VENTE2','2026-04-02','20');approve(eid);pid,p=prepare(e,base,rev,post);text=return_csv(p);again=preview();assert 'external_entry_already_used' in {x['code'] for x in again['issues']}
        # Classification agrees with actual available list, not the raw count.
        y=next(x for x in e.get(base+'/supervision').json()['years'] if x['id']=='fy');assert y['reconciled']==1 and y['waiting_return']==1 and y['exportable']==0
        # A reversal may not be sent on its own while the original is reserved.
        ledger=url+'/accounting-ledger';od=next(x['id'] for x in e.get(ledger).json()['journals'] if x['code']=='OD')
        rid=post(e,ledger+'/entries/'+eid+'/reverse',dict(revision=rev(),year_id='fy',period_id='period',journal_id=od,accounting_date='2026-04-03',entry_number='OD-RC12',piece_reference='R-RC12',label='Correction fictive'))['id'];approve(rid)
        y=next(x for x in e.get(base+'/supervision').json()['years'] if x['id']=='fy');assert y['blocked_reversal']==1 and y['exportable']==0 and e.get(base).json()['candidate_count']==0
        text=return_csv(p,ext='000013');commit(preview());d=e.get(base).json();assert d['candidate_count']==1 and d['candidates'][0]['id']==rid
        y=next(x for x in e.get(base+'/supervision').json()['years'] if x['id']=='fy');assert y['blocked_reversal']==0 and y['exportable']==1
        assert restore_copy(db,Path(td)/'rc12-copy.sqlite3')['status']=='verified_isolated_candidate'
        print('PASS RC12: single/batch identity conflict, idempotent replay, CSV exact columns, cents, incomplete/duplicate rows, stale file and revision, independent approval, 2 zero-padded IDs, immutable proof, no journal mutation, reused external entry refusal, reversal blocked until original reconciled, restore.')

if __name__=='__main__':main()

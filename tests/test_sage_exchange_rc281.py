"""Synthetic RC28.1 exchange: mappings, reservation, independent acknowledgement and restoration."""
import tempfile,sys,json,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_closing_review_rc274 import setup_closing
from tests.test_business_integration_rc7 import H,grant
from backend import sage_exchange as sx,accounting_ledger as l
from backend.restore_copy import restore_copy

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,ac,add,approve,post,update,state,rev=setup_closing(td)
    a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/sage-exchange';d=e.get(base).json();candidate=d['candidates'][0];eid=candidate['id'];assert d['candidate_count']==1
    assert o.get(base).status_code==404
    def body(cand=candidate,**kw):
        return {**dict(revision=rev(),year_id=cand['year_id'],target_dossier='SAGE-FICTIF',mapping_reference='Plan fictif v1',entry_ids=[cand['id']],accounts=[dict(source_id=x['id'],external_code=x['code']) for x in cand['accounts']],journals=[dict(source_id=cand['journal_id'],external_code=cand['journal_code'])],confirm_checked_no_duplicate=True),**kw}
    def send(t,b,path='/preview',status=200):return post(t,base+path,b,status)
    send(v,body(),status=403);send(o,body(),status=404);send(e,body(confirm_checked_no_duplicate=False),status=422);send(e,body(accounts=body()['accounts'][:1]),status=422);send(e,body(entry_ids=[eid,eid]),status=422)
    draft=add('VENTE-DRAFT','2026-03-05','30');send(e,body(entry_ids=[draft]),status=422)
    req=body();p=send(e,req);assert len(p['lines'])==2 and not e.get(base).json()['packages'];send(e,{**req,'preview_sha256':'0'*64},'/packages',409)
    # Revision mismatch after independent edit.
    draft2=add('VENTE-DRAFT2','2026-04-05','40');send(e,{**req,'preview_sha256':p['sha256']},'/packages',409)
    req=body();p=send(e,req);saved=send(e,{**req,'preview_sha256':p['sha256']},'/packages');pid=saved['id'];assert not saved['official_posting'];send(e,body(),status=409);assert e.get(base).json()['candidate_count']==0
    path=base+'/packages/'+pid;doc=e.get(path).json();assert doc['package_id']==pid and doc['sha256']==p['sha256'];assert o.get(path).status_code==404 and v.get(path).status_code==403;assert 'source_line_id' in e.get(path,params={'format':'csv'}).text
    from io import BytesIO
    from openpyxl import load_workbook
    wb=load_workbook(BytesIO(e.get(path,params={'format':'xlsx'}).content))
    ws=wb['Ecritures'];columns={cell.value:cell.column for cell in ws[1]}
    assert ws.cell(2,columns['account']).data_type=='s'
    assert ws.cell(2,columns['account']).value==p['lines'][0]['account']
    assert ws.cell(2,columns['debit']).value==p['lines'][0]['debit']
    assert o.get(path,params={'format':'xlsx'}).status_code==404
    def returns(pkg,ext='EXT-1'):
        fields=('source_line_id','date','journal','account','piece','debit','credit','auxiliary_code','cheque_number','matching_code','piece_date')
        return [{**{k:x[k] for k in fields},'external_entry_id':ext,'external_line_id':str(i+1)} for i,x in enumerate(pkg['lines'])]
    def ack(**kw):return {**dict(revision=rev(),package_id=pid,package_sha256=p['sha256'],evidence_reference='Retour independant fictif',confirm_independent_return=True,lines=returns(p)),**kw}
    send(e,ack(),'/reconcile',403);send(v,ack(),'/reconcile',403);send(a,ack(confirm_independent_return=False),'/reconcile',422);send(a,ack(package_sha256='0'*64),'/reconcile',409);send(a,ack(lines=returns(p)[:1]),'/reconcile',409)
    wrong=returns(p);wrong[0]['debit']='9';send(a,ack(lines=wrong),'/reconcile',409)
    wrong=returns(p);wrong[1]['external_line_id']=wrong[0]['external_line_id'];send(a,ack(lines=wrong),'/reconcile',409)
    good=send(a,ack(),'/reconcile');assert not good['official_posting'];send(a,ack(),'/reconcile',409);assert e.get(base).json()['packages'][0]['state']=='reconciled_attested'
    # Neither a modified receipt nor a forged receipt may enter generic write path.
    raw=state();r=next(r for r in raw['state']['rows']['imports.batch'] if r['id']==pid);r['values']['target_code']='other';assert a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).status_code==422
    raw=state();r=copy.deepcopy(next(r for r in raw['state']['rows']['imports.batch'] if r['id']==pid));r['id']='forged';raw['state']['rows']['imports.batch'].append(r);assert a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).status_code==403
    approve(draft2);cand=e.get(base).json()['candidates'][0];send(e,body(cand,target_dossier='OTHER'),status=409)
    wrong=body(cand);wrong['accounts'][0]['external_code']='DIFFERENT';send(e,wrong,status=409)
    req=body(cand);p2=send(e,req);s2=send(e,{**req,'preview_sha256':p2['sha256']},'/packages');send(a,ack(package_id=s2['id'],package_sha256=p2['sha256'],lines=returns(p2)), '/reconcile',409)
    send(a,ack(package_id=s2['id'],package_sha256=p2['sha256'],lines=returns(p2,'EXT-2')), '/reconcile')
    assert a.get(url+'/accounting-ledger').json()['posted_count']==2
    assert restore_copy(db,Path(td)/'exchange-copy.sqlite3')['status']=='verified_isolated_candidate'
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403
    print('PASS RC28.1: controlled mapping, duplicate reservation, stale revision, exact reconciliation, distinct reviewer, immutable receipt, external ID uniqueness, restore, permissions.')
if __name__=='__main__':main()

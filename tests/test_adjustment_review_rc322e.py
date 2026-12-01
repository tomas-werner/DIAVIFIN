"""Synthetic RC32.2E tests; use only temporary workspaces."""
import copy,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_closing_operations_rc275 import setup_ops
from tests.test_opening_continuity_rc322a import setup_locked
from tests.test_business_integration_rc7 import H
from tests.test_records import row
from backend import adjustment_review as ar, annual_close as ac, closing_operations as op, collaboration as c, accounting_ledger as l, statement_builder as s


def setup_review(td):
    db,ids,cl,wid,url,adm,accounts,journals,approve,post,update,state,rev=setup_ops(td)
    a,e=cl['admin'],cl['editor']
    profile=post(a,url+'/accounting-reference/profiles',dict(revision=rev(),year_id='fy',standard='CGNC',valid_from='2026-01-01',valid_until='2026-12-31',source_reference='CGNC fictif de recette',confirm_documented=True))['id']
    def body():return dict(revision=rev(),snapshot_id='bal',profile_id=profile,external_reference='Balance annuelle fictive',confirm_independent=True,confirm_irreversible=True,checklist={k:'Justificatif fictif' for k in ac.CHECKS})
    def proposal(sid='adjust-1'):
        req=dict(revision=rev(),kind='adjustment',source_id=sid,year_id='fy',period_id='period',journal_id=journals['OD'],accounting_date='2026-12-31',entry_number='REG-'+sid,piece_reference='JUST-'+sid,convention_reference='Convention fictive et controle Sage',adjustment_type='accrual',counterpart_account_id=accounts['4411'],confirm_documented=True,confirm_no_sage_duplicate=True)
        p=post(e,url+'/closing-operations/preview',req)
        return post(e,url+'/closing-operations/proposals',{**req,'preview_sha256':p['proof']['sha256']})['id']
    return cl,wid,url,accounts,journals,approve,post,update,state,rev,body,proposal


def main():
 with tempfile.TemporaryDirectory() as td:
    cl,wid,url,accounts,journals,approve,post,update,state,rev,body,proposal=setup_review(td)
    a,e,o=cl['admin'],cl['editor'],cl['outside'];base=url+'/annual-close';ledger=url+'/accounting-ledger'
    def read():
        p=post(a,base+'/preview',body());return p,{r['source_id']:r for r in p['adjustment_review']['rows']}
    p,r=read();assert p['adjustment_review']['blocking_count']==2 and r['adjust-1']['state']=='missing' and r['analytical']['state']=='out_of_scope';assert any('RC27.5 non rapprochees' in x for x in p['issues'])
    assert not p['eligible'];post(a,base+'/commit',{**body(),'preview_sha256':p['preview_sha256']},422);post(o,base+'/preview',body(),404)
    eid=proposal();assert read()[1]['adjust-1']['state']=='entry_pending'
    approve(eid);p,r=read();assert r['adjust-1']['state']=='matched' and r['adjust-1']['delta']=='75.5000' and p['adjustment_review']['blocking_count']==1
    eid2=proposal('adjust-2');approve(eid2);p,r=read();assert r['adjust-2']['state']=='matched' and r['adjust-2']['delta']=='-100.0000' and p['adjustment_review']['blocking_count']==0
    # Tamper only isolated copies, never persistent storage.
    rec=c.record_map(state()['state']);assert ar.report(rec,'co','fy')['blocking_count']==0
    for change in ('source','line','proof','orphan','pending','zero','foreign'):
        t=copy.deepcopy(rec);src=t['adjust-1'][1];entry=t[eid][1]
        if change=='source':src['values']['reason']='Justificatif modifie'
        if change=='line':next(x for code,x in t.values() if code==l.LINE and l.val(x,'entry_id')==eid)['values']['debit']='75.51'
        if change=='proof':entry[op.MARK]['sha256']='0'*64
        if change=='orphan':src['deleted']=True
        if change=='pending':src['status']='reviewed'
        if change=='zero':src['values'].update(adjusted_amount='200',delta='0')
        if change=='foreign':src['company']='another'
        rep=ar.report(t,'co','fy');assert rep['blocking_count']==1,(change,rep)
    # Zero with no linked journal entry is not falsely classified as missing.
    t=copy.deepcopy(rec);z=copy.deepcopy(t['adjust-1'][1]);z['id']='zero';z['values'].update(adjusted_amount='200',delta='0');t['zero']=(op.ADJ,z)
    f=copy.deepcopy(z);f['id']='foreign';f['company']='other';t['foreign']=(op.ADJ,f)
    zz=ar.report(t,'co','fy');assert zz['blocking_count']==0 and zz['counts']['zero']==1 and len(zz['rows'])==4
    revbody=dict(revision=rev(),year_id='fy',period_id='period',journal_id=journals['OD'],accounting_date='2026-12-31',piece_reference='REV-REG',entry_number='REV-REG',label='Contrepassation fictive')
    rid=post(e,ledger+'/entries/'+eid+'/reverse',revbody)['id'];assert read()[1]['adjust-1']['state']=='reversal_pending';approve(rid);assert read()[1]['adjust-1']['state']=='reversed'
 print('PASS RC32.2E: missing/pending/approved/zero/out-of-scope, seven tampered copies, same-year reversals.')
if __name__=='__main__':main()

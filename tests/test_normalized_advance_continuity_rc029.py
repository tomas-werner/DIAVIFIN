"""Synthetic continuity regression: prior RC02.8 approvals + later allocations."""
import json,sys,tempfile
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_advance_continuity as n, normalized_advance_workflow as m, normalized_auxiliary_reconciliation as r, normalized_commercial_allocations as a, normalized_commercial_drafts as d, normalized_commercial_workflow as w, normalized_commercial_proposals as p
from test_normalized_advance_workflow_rc028 import setup
from test_normalized_commercial_allocations_rc026 import request
from test_normalized_commercial_proposals_rc023 import req


def main():
    checks=0;examples={};e=create_engine('sqlite://')
    def ck(x):
        nonlocal checks
        assert x;checks+=1
    with e.begin() as c:
        c.exec_driver_sql('PRAGMA foreign_keys=ON');setup(c,multiple=True)
        def report(pid=1,direction='sale',login='alice',company=1):return n.reconcile(c,company,login,pid,direction)
        def create(rep=None,login='alice',company=1,jid=5):
            rep=rep or report();return n.create_batch(c,company,login,rep['party_id'],rep['direction'],jid,rep['sha256'])
        def trans(x,action,login=None,version=None,sha=None):return n.transition(c,1,login or ('alice' if action=='submit' else 'reviewer'),x['batch_id'],version if version is not None else (1 if action=='submit' else 2),sha or x['report_sha256'],action,'Controle fictif')
        def approve(x):return trans(trans(x,'submit'),'approve')
        def allocation(key,q):
            x=a.create_allocation(c,1,'alice',key,q);return a.decide_allocation(c,1,'reviewer',key,x['request_sha256'],'approve','Test')
        tables=(d.ENTRY,d.LINE,d.LINK,w.EVENT,a.REQ,*a.TABLES.values(),m.BATCH,m.ITEM,m.EVENT)
        def snap():return tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in tables)
        def reject(fn,sqls=(),exc=(ValueError,IntegrityError)):
            before=snap()
            with c.begin_nested() as sp:
                for sql in sqls:c.exec_driver_sql(sql)
                pre=snap()
                try:fn()
                except exc:ck(snap()==pre)
                else:raise AssertionError(('accepted invalid operation',sqls))
                sp.rollback()
            assert snap()==before
        def review_required(sqls):
            before=snap()
            with c.begin_nested() as sp:
                for sql in sqls:c.exec_driver_sql(sql)
                rep=report();ck(rep['state']=='review_required' and not rep['proposals'] and bool(rep['issues']))
                sp.rollback()
            assert snap()==before
        first=report();ck(first==r.reconcile(c,1,'alice',1,'sale') and first['state']=='matched_in_recipe' and len(first['proposals'])==2)
        # Prove compatibility with a lot actually approved by the old service.
        x=m.create_batch(c,1,'alice',1,'sale',5,first['sha256'])
        ck(x['amount']=='110.00' and create(first)['replayed']);ck(report()==first)
        m.transition(c,1,'alice',x['batch_id'],1,x['report_sha256'],'submit','Test')
        m.transition(c,1,'reviewer',x['batch_id'],2,x['report_sha256'],'approve','Test')
        post1=report();ck(post1['state']=='matched_in_recipe' and not post1['issues'] and not post1['proposals']);ck(len(post1['verified_reclassifications'])==2)
        ck(post1['ledger_normal']=='184.00' and post1['ledger_advance']=='-10.00' and post1['ledger_net']=='174.00');ck(post1['projected_normal']==post1['ledger_normal'])
        ck(r.reconcile(c,1,'alice',1,'sale')['state']=='review_required');reject(create);reject(lambda:create(first));reject(lambda:trans(x,'approve'))
        # Remaining 10 DH from the same payment is allocated to another due date.
        allocation('RC029_SECOND_0001',request(inv=4,amount='10',due=2))
        second=report();ck(second['state']=='matched_in_recipe' and len(second['proposals'])==1 and second['proposals'][0]['amount']=='10.00');ck(second['verified_reclassifications']==post1['verified_reclassifications']);ck(second['projected_normal']=='174.00' and second['projected_advance']=='0.00')
        for login in ('unknown','other','inactive','reviewer'):reject(lambda login=login:create(second,login=login))
        reject(lambda:create(second,company=2));reject(lambda:create(second,jid=1));reject(lambda:create(first));reject(lambda:create(second),['CREATE TRIGGER cloud4.fail_item BEFORE INSERT ON advance_reclass_item BEGIN SELECT RAISE(ABORT,\'fail\'); END'])
        y=create(second);ck(y['batch_id']!=x['batch_id'] and y['amount']=='10.00' and len(y['entry_ids'])==1);ck(set(x['entry_ids']).isdisjoint(y['entry_ids']));ck(create(second)['replayed']);ck(report()==second)
        reject(lambda:create(second,login='bob'));reject(lambda:trans(y,'submit',login='bob'));reject(lambda:trans(y,'submit',sha='0'*64));reject(lambda:trans(y,'approve'));reject(lambda:trans(y,'submit'),[f"UPDATE accounting.journal_line SET label='altered' WHERE entry_id={x['entry_ids'][0]}"])
        s=trans(y,'submit');ck(s['state']=='submitted' and report()==second);reject(lambda:create(second));reject(lambda:trans(s,'approve',login='alice'));reject(lambda:trans(s,'approve',login='other'));reject(lambda:trans(s,'approve',version=3));reject(lambda:trans(s,'approve'),['CREATE TRIGGER cloud4.fail_decision BEFORE INSERT ON advance_reclass_event BEGIN SELECT RAISE(ABORT,\'fail\'); END'])
        v=trans(s,'approve');ck(v['entry_ids']==y['entry_ids'] and v['state']=='validated')
        post2=report();ck(post2['state']=='matched_in_recipe' and not post2['proposals'] and len(post2['verified_reclassifications'])==3);ck(post2['ledger_net']=='174.00' and post2['ledger_normal']=='174.00' and post2['ledger_advance']=='0.00');ck(post2['verified_reclassifications'][:2]==post1['verified_reclassifications'])
        ck(report()==post2);reject(create);reject(lambda:trans(v,'approve'));reject(lambda:report(login='other'))
        # Source tampering, lines, event and item identities all fail closed.
        eid=x['entry_ids'][0]
        for sql in [f"UPDATE accounting.journal_line SET label='altered' WHERE entry_id={eid}",f"UPDATE accounting.journal_line SET debit='999.00' WHERE entry_id={eid} AND line_number=1",f"UPDATE accounting.journal_entry SET validation_status='draft' WHERE id={eid}","UPDATE operations.payment_allocation SET invoice_amount='59.00',payment_amount='59.00' WHERE id=1","UPDATE operations.invoice_line SET row_version=2 WHERE id=1",'UPDATE core.period SET closed=1']:
            review_required([sql])
        review_required(['DROP TRIGGER cloud4.immutable_advance_reclass_event_update',f"UPDATE cloud4.advance_reclass_event SET actor_id=10 WHERE batch_id={x['batch_id']} AND version=3"])
        review_required(['DROP TRIGGER cloud4.immutable_advance_reclass_item_update',f"UPDATE cloud4.advance_reclass_item SET plan_sha256='{ '0'*64 }' WHERE batch_id={x['batch_id']}"])
        review_required(['DROP TRIGGER cloud4.immutable_advance_reclass_batch_update',f"UPDATE cloud4.advance_reclass_batch SET payload='{{}}' WHERE id={x['batch_id']}"])
        # Add an unrelated balanced manual OD; identical net does not imply proof.
        before=snap()
        with c.begin_nested() as sp:
            h=dict(c.exec_driver_sql(f'SELECT * FROM accounting.journal_entry WHERE id={eid}').mappings().one());h.pop('id');h.update(entry_number='MANUAL-1',piece_reference='MANUAL-1');other=d._insert(c,d.ENTRY,h)
            for z in c.exec_driver_sql(f'SELECT * FROM accounting.journal_line WHERE entry_id={eid}').mappings().all():
                row=dict(z);row.pop('id');row['entry_id']=other;d._insert(c,d.LINE,row)
            bad=report();ck(bad['state']=='review_required' and bad['difference']=='0.00' and len(bad['issues'])==2 and all(i['entry_id']==other for i in bad['issues']));reject(create)
            sp.rollback()
        ck(snap()==before)
        # Independent supplier history, terminal refusal remains conservative.
        sup=report(2,'purchase');z=create(sup);s2=trans(z,'submit');rejected=trans(s2,'reject');ck(rejected['state']=='rejected' and report(2,'purchase')==sup);reject(lambda:create(sup));reject(lambda:trans(s2,'approve'));ck(report()==post2)
        # Test that old approved allocations stay unique in physical schema.
        reject(lambda:c.exec_driver_sql(f"INSERT INTO cloud4.advance_reclass_item(company_id,batch_id,allocation_id,entry_id,plan_sha256,line_ids) SELECT company_id,batch_id,allocation_id,entry_id,plan_sha256,line_ids FROM cloud4.advance_reclass_item WHERE batch_id={x['batch_id']} LIMIT 1"))
        # Test rollback across a full new source/approval cycle, with new payment.
        before=snap()
        with c.begin_nested() as sp:
            cols=p.COLS['treasury.payment'].split(',');expr=['5' if k=='id' else "'RC-5'" if k=='payment_reference' else "'25.00'" if k=='amount' else k for k in cols]
            c.exec_driver_sql(f"INSERT INTO treasury.payment({','.join(cols)}) SELECT {','.join(expr)} FROM treasury.payment WHERE id=1")
            q=req('payment',5,3,10,None,'advance');dr=d.create_draft(c,1,'alice',q,p.preview(c,1,q)['sha256']);w.transition(c,1,'alice',dr['entry_id'],1,dr['preview_sha256'],'submit','Test');w.transition(c,1,'reviewer',dr['entry_id'],2,dr['preview_sha256'],'approve','Test')
            allocation('RC029_THIRD_0001',request(amount='25',src=5))
            third=report();ck(third['ledger_net']=='149.00' and third['proposals'][0]['amount']=='25.00');third_receipt=approve(create(third));final=report();ck(final['state']=='matched_in_recipe' and len(final['verified_reclassifications'])==4 and final['ledger_normal']=='149.00' and final['ledger_advance']=='0.00' and final['ledger_net']=='149.00');ck(len(set(x['batch_id'] for x in final['verified_reclassifications']))==3)
            examples=dict(before=first,after_legacy=post1,before_second=second,after_second=post2,before_third=third,after_third=final,third_receipt=third_receipt,supplier_rejected=rejected)
            sp.rollback()
        ck(snap()==before and report()==post2)
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        e=create_engine('sqlite:///'+str(Path(tmp)/'outside.db'))
        with e.begin() as c:
            try:n.reconcile(c,1,'alice',1,'sale')
            except ValueError:ck(True)
            else:raise AssertionError('Persistent DB accepted')
        e.dispose()
    print(json.dumps(dict(status='PASS',checks=checks,examples=examples,postgresql_runtime_verified=False,production_authorized=False),ensure_ascii=False))

if __name__=='__main__':main()

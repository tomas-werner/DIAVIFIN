"""RC02.7 current-scope local reconciliation acceptance; synthetic MAD."""
import json,sys,tempfile
from pathlib import Path
from sqlalchemy import create_engine
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_auxiliary_reconciliation as r, normalized_commercial_proposals as p, normalized_commercial_drafts as d, normalized_commercial_workflow as w, normalized_commercial_allocations as a
from test_normalized_commercial_allocations_rc026 import setup,request
from test_normalized_commercial_proposals_rc023 import req

def main():
    n=0;e=create_engine('sqlite://');examples={}
    def ck(condition):
        nonlocal n
        assert condition;n+=1
    with e.begin() as c:
        setup(c)
        def report(party=1,direction='sale',login='alice',company=1):return r.reconcile(c,company,login,party,direction)
        def snap():return tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in (d.ENTRY,d.LINE,d.LINK,w.EVENT,a.REQ,*a.TABLES.values()))
        def read(party=1,direction='sale',login='alice',company=1):
            before=snap();out=report(party,direction,login,company);assert snap()==before;return out
        def fail(fn):
            before=snap()
            try:fn()
            except ValueError:ck(snap()==before)
            else:raise AssertionError('Expected rejection')
        def issue(code,sql,party=1,direction='sale'):
            before=snap()
            with c.begin_nested() as sp:
                c.exec_driver_sql(sql);out=read(party,direction)
                ck(out['state']=='review_required' and not out['proposals'] and code in [i['code'] for i in out['issues']]);sp.rollback()
            ck(snap()==before)
        def post(q,approve=True):
            dr=d.create_draft(c,1,'alice',q,p.preview(c,1,q)['sha256'])
            w.transition(c,1,'alice',dr['entry_id'],1,dr['preview_sha256'],'submit','Test')
            if approve:w.transition(c,1,'reviewer',dr['entry_id'],2,dr['preview_sha256'],'approve','Test')
            return dr
        def allocate(i,q,approve=True):
            key=f'RC027_TEST_KEY_{i:04d}';rec=a.create_allocation(c,1,'alice',key,q)
            if approve:a.decide_allocation(c,1,'reviewer',key,rec['request_sha256'],'approve','Test')
            return rec
        empty=read();ck(empty['commercial_net']=='174.00' and empty['ledger_net']=='0.00' and empty['difference']=='-174.00' and not empty['proposals']);ck(sum(x['code']=='MISSING_OR_AMBIGUOUS_LINK' for x in empty['issues'])==5)
        for login in ('unknown','inactive','other'):fail(lambda:report(login=login))
        fail(lambda:report(company=2));fail(lambda:report(2,'sale'))
        f1=post(req());f4=post(req(source=4));av=post(req(source=3));pa=post(req('payment',1,3,10,None,'advance'));p4=post(req('payment',4,3,1,None));fs=post(req(source=2,journal=2,party=2,tax=7));ps=post(req('payment',2,4,11,None,'advance'))
        b=read();ck(b['state']=='matched_in_recipe' and not b['issues']);ck(b['ledger_normal']=='294.00' and b['ledger_advance']=='-120.00' and b['ledger_net']==b['commercial_net']=='174.00');ck(len(b['sources'])==5 and all(x['state']=='verified' for x in b['sources']));ck(b['proposals']==[]);ck(b==read(login='reviewer'));ck(b['sha256']==p.digest({k:v for k,v in b.items() if k!='sha256'}))
        s=read(2,'purchase');ck(s['ledger_normal']=='96.00' and s['ledger_advance']=='-120.00' and s['commercial_net']==s['ledger_net']=='-24.00');ck(s['state']=='matched_in_recipe')
        reserve=allocate(1,request(amount='60'),False);ck(not read()['proposals'])
        a.decide_allocation(c,1,'reviewer',reserve['request_key'],reserve['request_sha256'],'approve','Test')
        allocate(2,request(inv=4,amount='50',due=1));allocate(3,request(src=4,amount='100'));allocate(4,request('credit',1,3,'36'));allocate(5,request(inv=2,src=2,amount='96'))
        b=read();ck(b['state']=='matched_in_recipe' and len(b['proposals'])==2);ck([z['amount'] for z in b['proposals']]==['60.00','50.00']);ck(b['projected_normal']=='184.00' and b['projected_advance']=='-10.00' and b['projected_net']=='174.00');ck(all(z['lines'][0]['account_code']=='4421' and z['lines'][0]['debit']==z['amount'] and z['lines'][1]['account_code']=='3421' and z['lines'][1]['credit']==z['amount'] for z in b['proposals']));ck(all(z['sha256']==p.digest({k:v for k,v in z.items() if k!='sha256'}) for z in b['proposals']));ck(b==read());ck(not b['posting_authorized'] and not b['production_authorized']);examples['customer']=b
        s=read(2,'purchase');ck(len(s['proposals'])==1 and s['projected_normal']=='0.00' and s['projected_advance']=='-24.00');ck(s['proposals'][0]['lines'][0]['account_code']=='4411' and s['proposals'][0]['lines'][0]['debit']=='96.00' and s['proposals'][0]['lines'][1]['account_code']=='3411' and s['proposals'][0]['lines'][1]['credit']=='96.00');examples['supplier']=s
        # All positive cases are read only, including replay. Tampering is reported.
        issue('LINK_NOT_VERIFIED',f"UPDATE accounting.journal_line SET label='altered' WHERE entry_id={pa['entry_id']} AND line_number=2")
        issue('LINK_NOT_VERIFIED',f"UPDATE accounting.journal_entry SET posting_state='draft' WHERE id={pa['entry_id']}")
        issue('LINK_NOT_VERIFIED',f"UPDATE cloud4.commercial_draft_link SET payload='{{}}' WHERE entry_id={pa['entry_id']}")
        issue('LINK_NOT_VERIFIED','UPDATE core.period SET closed=1')
        issue('LINK_NOT_VERIFIED','UPDATE operations.invoice_line SET row_version=2 WHERE id=1')
        issue('ALLOCATION_NOT_VERIFIED',"UPDATE operations.payment_allocation SET invoice_amount='59.00',payment_amount='59.00' WHERE id=1")
        issue('LINK_NOT_VERIFIED','UPDATE accounting.account SET active=0 WHERE id=10')
        issue('LEDGER_STATUS_CONFLICT',f"UPDATE accounting.journal_line SET deleted_at='2026-03-20' WHERE entry_id={pa['entry_id']} AND line_number=2")
        issue('UNASSIGNED_CONTROL_ACCOUNT',f"UPDATE accounting.journal_line SET auxiliary_code=NULL WHERE entry_id={pa['entry_id']} AND line_number=2")
        issue('MISSING_OR_AMBIGUOUS_LINK',f"DELETE FROM cloud4.commercial_draft_link WHERE entry_id={pa['entry_id']}")
        issue('UNEXPECTED_AUXILIARY_ACCOUNT',f"UPDATE accounting.journal_line SET account_id=3 WHERE entry_id={pa['entry_id']} AND line_number=2")
        issue('ALLOCATION_NOT_VERIFIED',"INSERT INTO operations.payment_allocation(company_id,invoice_id,payment_id,invoice_due_id,allocated_on,invoice_amount,payment_amount,created_by,updated_by,source_type) VALUES(1,1,1,NULL,'2026-03-16','5.00','5.00',10,12,'manual')")
        # A foreign currency source excluded from the commercial scope blocks proposals.
        with c.begin_nested() as sp:
            cols=p.COLS['treasury.payment'].split(',');expr=['5' if k=='id' else "'FOREIGN-5'" if k=='payment_reference' else "'EUR'" if k=='currency_code' else k for k in cols]
            c.exec_driver_sql(f"INSERT INTO treasury.payment({','.join(cols)}) SELECT {','.join(expr)} FROM treasury.payment WHERE id=1")
            foreign=read();ck(foreign['state']=='review_required' and not foreign['proposals'] and any(i['code']=='CURRENCY_EXCLUDED' for i in foreign['issues']));sp.rollback()
        # Equal-net manual transfer must still block a repeated proposal.
        before=snap()
        with c.begin_nested() as sp:
            c.exec_driver_sql("INSERT INTO accounting.journal_entry SELECT 99,company_id,journal_id,period_id,'MANUAL-99',accounting_date,piece_date,'MANUAL-99',label,posting_state,source_type,NULL,validation_status,created_by,updated_by,row_version,deleted_at FROM accounting.journal_entry WHERE id=1")
            cols='company_id,entry_id,line_number,account_id,auxiliary_code,label,debit,credit,value_date,project_id,cost_center_id,payment_reference,cheque_number,source_type,source_document_id,validation_status,created_by,updated_by,row_version,deleted_at'
            c.exec_driver_sql(f"INSERT INTO accounting.journal_line({cols}) VALUES (1,99,1,10,'C001','Manual transfer','60.00','0.00',NULL,NULL,NULL,NULL,NULL,'manual',NULL,'validated',10,12,3,NULL),(1,99,2,1,'C001','Manual transfer','0.00','60.00',NULL,NULL,NULL,NULL,NULL,'manual',NULL,'validated',10,12,3,NULL)")
            out=read();ck(out['difference']=='0.00' and not out['proposals'] and out['state']=='review_required');ck(sum(i['code']=='UNLINKED_POSTED_LINE' for i in out['issues'])==2);examples['manual_transfer_blocked']=out;sp.rollback()
        ck(snap()==before)
        # Duplicate code and unsupported target guard fail closed.
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE operations.party SET code='C001' WHERE id=2");fail(lambda:report());sp.rollback()
        ck(read()==examples['customer']);ck(read(2,'purchase')==examples['supplier'])
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        e=create_engine('sqlite:///'+str(Path(tmp)/'outside.db'))
        with e.begin() as c:
            try:r.reconcile(c,1,'alice',1,'sale')
            except ValueError:ck(True)
            else:raise AssertionError('Persistent target accepted')
        e.dispose()
    print(json.dumps(dict(status='PASS',checks=n,examples=examples,postgresql_runtime_verified=False,production_authorized=False),ensure_ascii=False))

if __name__=='__main__':main()

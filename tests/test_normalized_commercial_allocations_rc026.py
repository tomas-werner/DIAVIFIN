"""RC02.6 isolated lifecycle, existing allocation names, exact text amounts."""
import json,sys,tempfile
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_commercial_allocations as a, normalized_commercial_proposals as p
from test_normalized_commercial_workflow_rc025 import setup as base


def setup(c):
    base(c)
    common='id INTEGER PRIMARY KEY,company_id INTEGER NOT NULL,row_version INTEGER NOT NULL DEFAULT 1,validation_status TEXT NOT NULL DEFAULT \'validated\',deleted_at TEXT,source_document_id INTEGER'
    c.exec_driver_sql(f'CREATE TABLE operations.invoice_due({common},invoice_id INTEGER NOT NULL,due_date TEXT NOT NULL,amount TEXT NOT NULL,sequence_no INTEGER NOT NULL)')
    for kind,table in a.TABLES.items():
        extra='payment_id INTEGER NOT NULL,invoice_due_id INTEGER,invoice_amount TEXT NOT NULL,payment_amount TEXT NOT NULL' if kind=='payment' else 'credit_note_id INTEGER NOT NULL,amount TEXT NOT NULL'
        c.exec_driver_sql(f'CREATE TABLE {table}({common},invoice_id INTEGER NOT NULL,allocated_on TEXT NOT NULL,created_by INTEGER NOT NULL,updated_by INTEGER NOT NULL,source_type TEXT NOT NULL,{extra})')
    c.exec_driver_sql('''CREATE TABLE cloud4.commercial_allocation_request(id INTEGER PRIMARY KEY,company_id INTEGER NOT NULL,request_key TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('payment','credit')),allocation_id INTEGER NOT NULL,author_id INTEGER NOT NULL,request_sha256 TEXT NOT NULL,source_sha256 TEXT NOT NULL,payload TEXT NOT NULL CHECK(json_valid(payload)),decision TEXT,reviewer_id INTEGER,reason TEXT,UNIQUE(company_id,request_key),UNIQUE(company_id,kind,allocation_id),CHECK((decision IS NULL AND reviewer_id IS NULL AND reason IS NULL) OR (decision IN ('approve','reject') AND reviewer_id IS NOT NULL AND reviewer_id<>author_id AND reason IS NOT NULL)))''')
    c.exec_driver_sql("CREATE TRIGGER cloud4.no_delete_alloc_request BEFORE DELETE ON commercial_allocation_request BEGIN SELECT RAISE(ABORT,'immutable'); END")
    c.exec_driver_sql("CREATE TRIGGER cloud4.no_edit_alloc_request BEFORE UPDATE ON commercial_allocation_request WHEN OLD.decision IS NOT NULL OR NEW.decision IS NULL OR NEW.id<>OLD.id OR NEW.company_id<>OLD.company_id OR NEW.kind<>OLD.kind OR NEW.allocation_id<>OLD.allocation_id OR NEW.request_key<>OLD.request_key OR NEW.author_id<>OLD.author_id OR NEW.request_sha256<>OLD.request_sha256 OR NEW.source_sha256<>OLD.source_sha256 OR NEW.payload<>OLD.payload BEGIN SELECT RAISE(ABORT,'immutable'); END")
    # Additional sales invoice with two due dates; payment 4 is an unallocated receipt.
    cols=p.COLS['operations.invoice'].split(','); expr=['4' if k=='id' else "'FV-4'" if k=='invoice_number' else 'NULL' if k=='source_document_id' else k for k in cols]
    c.exec_driver_sql(f"INSERT INTO operations.invoice({','.join(cols)}) SELECT {','.join(expr)} FROM operations.invoice WHERE id=1")
    cols=p.COLS['operations.invoice_line'].split(','); expr=['5' if k=='id' else '4' if k=='invoice_id' else k for k in cols]
    c.exec_driver_sql(f"INSERT INTO operations.invoice_line({','.join(cols)}) SELECT {','.join(expr)} FROM operations.invoice_line WHERE id=1")
    c.exec_driver_sql("INSERT INTO operations.invoice_due(id,company_id,invoice_id,due_date,amount,sequence_no) VALUES(1,1,4,'2026-03-20','50.00',1),(2,1,4,'2026-04-20','70.00',2)")
    cols=p.COLS['treasury.payment'].split(',');expr=['4' if k=='id' else "'RC-4'" if k=='payment_reference' else "'150.00'" if k=='amount' else k for k in cols]
    c.exec_driver_sql(f"INSERT INTO treasury.payment({','.join(cols)}) SELECT {','.join(expr)} FROM treasury.payment WHERE id=1")


def request(kind='payment',inv=1,src=1,amount='60.00',due=None,date='2026-03-15'):
    return dict(kind=kind,invoice_id=inv,source_id=src,invoice_due_id=due,allocated_on=date,amount=amount)


def main():
    count=0;engine=create_engine('sqlite://')
    with engine.begin() as c:
        setup(c)
        # setup performs fixture DML so the physical transaction is active.
        def key(n):return f'RC026_TEST_KEY_{n:04d}'
        def create(n,r=None,login='alice',co=1):return a.create_allocation(c,co,login,key(n),r or request())
        def decide(n,r,action='approve',login='reviewer',co=1,sha=None):return a.decide_allocation(c,co,login,key(n),sha if sha is not None else r['request_sha256'],action,'Controle humain fictif')
        def balance(party=1,direction='sale',login='alice',co=1):return a.party_balance(c,co,login,party,direction)
        def snapshot():return tuple(tuple(tuple(r) for r in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in (*a.TABLES.values(),a.REQ,'accounting.journal_entry','accounting.journal_line'))
        def check(cond):
            nonlocal count
            assert cond;count+=1
        def reject(fn,sql=None,exc=(ValueError,IntegrityError)):
            before=snapshot()
            with c.begin_nested() as sp:
                if sql:c.exec_driver_sql(sql)
                pre=snapshot()
                try:fn()
                except exc:pass
                else:raise AssertionError(('accepted invalid operation',sql))
                assert snapshot()==pre;sp.rollback()
            check(snapshot()==before)
        b=balance();check(b['outstanding_invoices']=='480.00' and b['unallocated_payments']=='270.00' and b['unallocated_credit_notes']=='36.00' and b['commercial_net']=='174.00')
        check(balance(2,'purchase')['commercial_net']=='-24.00')
        for login in ('unknown','inactive','other','reviewer'):reject(lambda:create(1,login=login))
        reject(lambda:balance(login='other'));reject(lambda:create(1,co=2));reject(lambda:balance(2,'sale'))
        for r in [request(amount='0'),request(amount='-1'),request(amount='1.001'),request(amount=0.1),request(src=True),request(src=2),request(src=3),request(inv=3),request(due=1),request(date='2026-03-11'),request(date='2026-04-01'),request(amount='120.01'),request(inv=4),request(inv=4,due=99),request(inv=4,due=1,amount='50.01'),request('credit',1,3,'36.01'),request('credit',4,3,'10',1)]:reject(lambda:create(1,r))
        for sql in ["UPDATE operations.invoice_line SET gross_amount='121.00' WHERE id=1","UPDATE operations.invoice_line SET validation_status='draft' WHERE id=1","UPDATE treasury.payment SET payment_state='rejected' WHERE id=1","UPDATE treasury.payment SET currency_code='EUR' WHERE id=1","UPDATE core.period SET closed=1","UPDATE core.fiscal_year SET closed=1","UPDATE treasury.cash_account SET currency_code='EUR' WHERE id=1"]:reject(lambda:create(1),sql)
        reject(lambda:create(1),"CREATE TRIGGER cloud4.fail_req BEFORE INSERT ON commercial_allocation_request BEGIN SELECT RAISE(ABORT,'fail'); END",IntegrityError)
        before=snapshot()
        with c.begin_nested() as sp:
            check(create(1)['state']=='draft');sp.rollback()
        check(snapshot()==before)
        r=create(1);check(r['state']=='draft' and r['allocation_id']==1 and not r['ledger_posted']);check(create(1)['replayed']);reject(lambda:create(1,request(amount='61')));reject(lambda:create(1,login='bob'));reject(lambda:create(99,request()))
        b=balance();check(b['invoices'][0]['open_confirmed']=='360.00' and b['invoices'][0]['available']=='300.00' and b['payments'][0]['available']=='60.00')
        reject(lambda:create(2,request(amount='60.01')))
        for login in ('alice','bob','inactive','other'):reject(lambda:decide(1,r,login=login))
        reject(lambda:decide(1,r,sha='0'*64));reject(lambda:decide(1,r,co=2));reject(lambda:decide(1,r,'post'))
        c.exec_driver_sql("INSERT INTO core.organization_member VALUES(1,10,'reviewer',1)");c.exec_driver_sql("INSERT INTO core.company_access VALUES(1,1,10,'reviewer')")
        reject(lambda:decide(1,r,login='alice'))
        reject(lambda:decide(1,r),"UPDATE operations.invoice_line SET row_version=2 WHERE id=1")
        reject(lambda:decide(1,r),"UPDATE operations.payment_allocation SET invoice_amount='61.00' WHERE id=1")
        reject(lambda:decide(1,r),"UPDATE core.period SET closed=1")
        reject(lambda:decide(1,r),"CREATE TRIGGER cloud4.fail_review BEFORE UPDATE ON commercial_allocation_request BEGIN SELECT RAISE(ABORT,'fail'); END",IntegrityError)
        check(decide(1,r)['state']=='validated');check(create(1)['state']=='validated');reject(lambda:decide(1,r))
        b=balance();check(b['invoices'][0]['open_confirmed']=='300.00' and b['payments'][0]['open_confirmed']=='60.00')
        s=create(2,request(inv=4,amount='50',due=1));check(balance()['invoices'][1]['dues'][0]['available']=='0.00');reject(lambda:create(3,request(inv=4,amount='1',due=1,src=4)))
        check(decide(2,s)['state']=='validated')
        t=create(3,request(inv=4,amount='10',due=2));check(decide(3,t)['state']=='validated');check(balance()['payments'][0]['available']=='0.00')
        reject(lambda:create(4,request(amount='0.01')))
        cr=create(4,request('credit',1,3,'36'));check(decide(4,cr)['state']=='validated');reject(lambda:create(5,request('credit',1,3,'1')))
        u=create(5,request(src=4,amount='100'));check(balance()['payments'][1]['reserved']=='100.00')
        # Reject after closure/source change: reservation releases without posting.
        c.exec_driver_sql('UPDATE core.period SET closed=1');check(decide(5,u,'reject')['state']=='rejected');c.exec_driver_sql('UPDATE core.period SET closed=0');check(balance()['payments'][1]['available']=='150.00')
        f=create(6,request(inv=2,src=2,amount='96'));check(decide(6,f)['state']=='validated');b2=balance(2,'purchase');check(b2['outstanding_invoices']=='0.00' and b2['unallocated_payments']=='24.00')
        check(balance()['commercial_net']=='174.00');check(balance()['outstanding_invoices']=='324.00' and balance()['unallocated_payments']=='150.00' and balance()['unallocated_credit_notes']=='0.00')
        # Cross-party and over-allocation already present are diagnosed, not hidden.
        reject(lambda:balance(),"UPDATE operations.payment_allocation SET payment_id=2 WHERE id=1")
        reject(lambda:balance(),"UPDATE operations.payment_allocation SET invoice_amount='61.00',payment_amount='61.00' WHERE id=1")
        reject(lambda:balance(),"UPDATE operations.invoice SET deleted_at='2026-03-15' WHERE id=1")
        check(c.exec_driver_sql('SELECT count(*) FROM accounting.journal_entry').scalar_one()==0 and c.exec_driver_sql('SELECT count(*) FROM accounting.journal_line').scalar_one()==0)
        check(c.exec_driver_sql('SELECT count(*) FROM cloud4.commercial_allocation_request').scalar_one()==6)
        report={'customer':balance(),'supplier':b2}
        # Actual normalized schema column names, except candidate request table.
        from tools.v5_rc02_audit import inventory
        cols={(t,k) for t,k,*_ in inventory()['columns']};check(all((t,k) in cols for t,keys in a.COLS.items() for k in keys.split(',')))
    engine.dispose()
    # Full local chain from RC02.3-5 approved entries through commercial allocation.
    from backend import normalized_commercial_drafts as d, normalized_commercial_workflow as w
    from test_normalized_commercial_proposals_rc023 import req
    e=create_engine('sqlite://')
    with e.begin() as c:
        setup(c)
        for config in (req(),req('payment',1,3,1,None),req(source=3)):
            dr=d.create_draft(c,1,'alice',config,p.preview(c,1,config)['sha256'])
            w.transition(c,1,'alice',dr['entry_id'],1,dr['preview_sha256'],'submit','Test')
            w.transition(c,1,'reviewer',dr['entry_id'],2,dr['preview_sha256'],'approve','Test')
        def ledger():return [list(c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in (d.ENTRY,d.LINE)]
        original=ledger();assert len(original[0])==3;count+=1
        for n,rq in enumerate((request(amount='120'),request('credit',1,3,'36'))):
            key=f'RC026_CHAIN_KEY_{n:04d}';r=a.create_allocation(c,1,'alice',key,rq)
            assert a.decide_allocation(c,1,'reviewer',key,r['request_sha256'],'approve','Revue')['state']=='validated';count+=1
        assert ledger()==original;count+=1
        assert a.party_balance(c,1,'alice',1,'sale')['invoices'][0]['open_confirmed']=='204.00';count+=1
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        e=create_engine('sqlite:///'+str(Path(tmp)/'outside.db'))
        with e.begin() as c:
            try:a.party_balance(c,1,'alice',1,'sale')
            except ValueError:count+=1
            else:raise AssertionError('Persistent DB accepted')
        e.dispose()
    print(json.dumps({'status':'PASS','checks':count,'requests':6,'approved':5,'rejected':1,'ledger_entries_created':0,'postgresql_runtime_verified':False,'production_authorized':False,'example':report},ensure_ascii=False))

if __name__=='__main__':main()

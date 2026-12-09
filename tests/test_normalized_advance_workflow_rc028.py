"""RC02.8 synthetic atomic advance workflow. No external database."""
import json,sys,tempfile
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_advance_workflow as m, normalized_auxiliary_reconciliation as r, normalized_commercial_proposals as p, normalized_commercial_drafts as d, normalized_commercial_workflow as w, normalized_commercial_allocations as a
from test_normalized_commercial_allocations_rc026 import setup as base,request
from test_normalized_commercial_proposals_rc023 import req


def setup(c, multiple=False):
    base(c)
    c.exec_driver_sql("INSERT INTO accounting.journal SELECT 5,company_id,row_version,validation_status,deleted_at,source_document_id,'general' FROM accounting.journal WHERE id=1")
    batch_key='company_id,party_id,direction,report_sha256' if multiple else 'company_id,party_id,direction'
    c.exec_driver_sql(f'''CREATE TABLE cloud4.advance_reclass_batch(id INTEGER PRIMARY KEY,company_id INTEGER NOT NULL,party_id INTEGER NOT NULL,direction TEXT NOT NULL CHECK(direction IN ('sale','purchase')),journal_id INTEGER NOT NULL,author_id INTEGER NOT NULL,report_sha256 TEXT NOT NULL CHECK(length(report_sha256)=64),payload TEXT NOT NULL CHECK(json_valid(payload)),UNIQUE(company_id,id),UNIQUE({batch_key}))''')
    c.exec_driver_sql('''CREATE TABLE cloud4.advance_reclass_item(id INTEGER PRIMARY KEY,company_id INTEGER NOT NULL,batch_id INTEGER NOT NULL,allocation_id INTEGER NOT NULL,entry_id INTEGER NOT NULL,plan_sha256 TEXT NOT NULL CHECK(length(plan_sha256)=64),line_ids TEXT NOT NULL CHECK(json_valid(line_ids)),UNIQUE(company_id,allocation_id),UNIQUE(company_id,entry_id),FOREIGN KEY(company_id,batch_id) REFERENCES advance_reclass_batch(company_id,id))''')
    c.exec_driver_sql('''CREATE TABLE cloud4.advance_reclass_event(id INTEGER PRIMARY KEY,company_id INTEGER NOT NULL,batch_id INTEGER NOT NULL,version INTEGER NOT NULL,action TEXT NOT NULL,actor_id INTEGER NOT NULL,reason TEXT NOT NULL,report_sha256 TEXT NOT NULL,numbers TEXT NOT NULL CHECK(json_valid(numbers)),UNIQUE(company_id,batch_id,version),CHECK((version=2 AND action='submit') OR (version=3 AND action IN ('approve','reject'))),FOREIGN KEY(company_id,batch_id) REFERENCES advance_reclass_batch(company_id,id))''')
    for t in (m.BATCH,m.ITEM,m.EVENT):
        name=t.split('.')[1]
        for verb in ('UPDATE','DELETE'):c.exec_driver_sql(f"CREATE TRIGGER cloud4.immutable_{name}_{verb.lower()} BEFORE {verb} ON {name} BEGIN SELECT RAISE(ABORT,'immutable'); END")
    def post(q):
        x=d.create_draft(c,1,'alice',q,p.preview(c,1,q)['sha256']);w.transition(c,1,'alice',x['entry_id'],1,x['preview_sha256'],'submit','Test');w.transition(c,1,'reviewer',x['entry_id'],2,x['preview_sha256'],'approve','Test')
    for q in (req(),req(source=4),req(source=3),req('payment',1,3,10,None,'advance'),req('payment',4,3,1,None),req(source=2,journal=2,party=2,tax=7),req('payment',2,4,11,None,'advance')):post(q)
    for i,q in enumerate([request(amount='60'),request(inv=4,amount='50',due=1),request(src=4,amount='100'),request('credit',1,3,'36'),request(inv=2,src=2,amount='96')]):
        key=f'RC028_TEST_KEY_{i:04d}';x=a.create_allocation(c,1,'alice',key,q);a.decide_allocation(c,1,'reviewer',key,x['request_sha256'],'approve','Test')


def main():
    e=create_engine('sqlite://');n=0;examples={}
    def ck(x):
        nonlocal n
        assert x;n+=1
    with e.begin() as c:
        c.exec_driver_sql('PRAGMA foreign_keys=ON');setup(c)
        def report(pid=1,direction='sale'):return r.reconcile(c,1,'alice',pid,direction)
        customer=report();supplier=report(2,'purchase')
        def create(pid=1,direction='sale',sha=None,login='alice',company=1,jid=5):return m.create_batch(c,company,login,pid,direction,jid,sha if sha is not None else (customer if pid==1 else supplier)['sha256'])
        def trans(x,action,login=None,version=None,sha=None,company=1,reason='Revue fictive'):
            return m.transition(c,company,login or ('alice' if action=='submit' else 'reviewer'),x['batch_id'],version if version is not None else (1 if action=='submit' else 2),sha or x['report_sha256'],action,reason)
        tables=(d.ENTRY,d.LINE,d.LINK,w.EVENT,a.REQ,*a.TABLES.values(),m.BATCH,m.ITEM,m.EVENT)
        def snap():return tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in tables)
        def reject(fn,sql=None,exc=(ValueError,IntegrityError)):
            before=snap()
            with c.begin_nested() as sp:
                if sql:c.exec_driver_sql(sql)
                pre=snap()
                try:fn()
                except exc:ck(snap()==pre)
                else:raise AssertionError(('accepted invalid operation',sql))
                sp.rollback()
            assert snap()==before
        for login in ('unknown','inactive','other','reviewer'):reject(lambda:create(login=login))
        reject(lambda:create(company=2));reject(lambda:create(jid=1));reject(lambda:create(jid=99));reject(lambda:create(sha='0'*64));reject(lambda:create(pid=2,direction='sale'))
        reject(create,"CREATE TRIGGER cloud4.fail_item BEFORE INSERT ON advance_reclass_item WHEN NEW.allocation_id=2 BEGIN SELECT RAISE(ABORT,'fail'); END",IntegrityError)
        reject(create,"UPDATE core.period SET closed=1")
        reject(create,"UPDATE accounting.journal SET validation_status='draft' WHERE id=5")
        before=snap()
        with c.begin_nested() as sp:
            ck(create()['amount']=='110.00');sp.rollback()
        ck(snap()==before)
        x=create();ck(x['state']=='draft' and x['allocation_ids']==[1,2] and len(x['entry_ids'])==2 and x['amount']=='110.00');ck(create()['replayed']);ck(report()==customer)
        reject(lambda:create(login='bob'));reject(lambda:create(jid=4));reject(lambda:trans(x,'approve'));reject(lambda:trans(x,'submit',login='bob'));reject(lambda:trans(x,'submit',version=2));reject(lambda:trans(x,'submit',sha='0'*64));reject(lambda:trans(x,'submit',company=2));reject(lambda:trans(x,'submit',reason=''))
        reject(lambda:trans(x,'submit'),f"UPDATE accounting.journal_line SET label='altered' WHERE entry_id={x['entry_ids'][0]}")
        reject(lambda:trans(x,'submit'),"UPDATE operations.invoice_line SET row_version=2 WHERE id=1")
        reject(lambda:trans(x,'submit'),"CREATE TRIGGER cloud4.fail_event BEFORE INSERT ON advance_reclass_event BEGIN SELECT RAISE(ABORT,'fail'); END",IntegrityError)
        s=trans(x,'submit');ck(s['version']==2 and s['state']=='submitted');ck(s['entry_ids']==x['entry_ids']);ck(report()==customer)
        ck(c.exec_driver_sql("SELECT count(DISTINCT entry_number) FROM accounting.journal_entry WHERE journal_id=5 AND validation_status='submitted'").scalar_one()==2)
        reject(lambda:trans(x,'submit'));reject(create);reject(lambda:trans(s,'approve',login='alice'));reject(lambda:trans(s,'approve',login='bob'));reject(lambda:trans(s,'approve',login='other'));reject(lambda:trans(s,'approve',version=3))
        c.exec_driver_sql("INSERT INTO core.organization_member VALUES(1,10,'reviewer',1)");c.exec_driver_sql("INSERT INTO core.company_access VALUES(1,1,10,'reviewer')")
        reject(lambda:trans(s,'approve',login='alice'))
        reject(lambda:trans(s,'approve'),"UPDATE accounting.account SET active=0 WHERE id=10")
        reject(lambda:trans(s,'approve'),f"CREATE TRIGGER accounting.fail_line BEFORE UPDATE ON journal_line WHEN NEW.entry_id={x['entry_ids'][1]} BEGIN SELECT RAISE(ABORT,'fail second entry'); END",IntegrityError)
        reject(lambda:trans(s,'approve'),"UPDATE operations.payment_allocation SET invoice_amount='59.00' WHERE id=1")
        # Terminal refusal is also atomic, without posting, on a separate supplier batch.
        z=create(2,'purchase');ck(z['amount']=='96.00');z2=trans(z,'submit');before=snap()
        with c.begin_nested() as sp:
            zz=trans(z2,'reject');ck(zz['state']=='rejected' and report(2,'purchase')==supplier);reject(lambda:trans(z2,'approve'));sp.rollback()
        ck(snap()==before)
        z3=trans(z2,'approve');ck(z3['state']=='validated');after_s=report(2,'purchase');ck(after_s['ledger_normal']=='0.00' and after_s['ledger_advance']=='-24.00' and after_s['ledger_net']=='-24.00')
        before_alloc=tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in (a.REQ,*a.TABLES.values()))
        y=trans(s,'approve');ck(y['state']=='validated' and y['version']==3 and y['entry_ids']==x['entry_ids']);after=report();ck(after['ledger_normal']=='184.00' and after['ledger_advance']=='-10.00' and after['ledger_net']=='174.00');ck(after['state']=='review_required' and not after['proposals']);ck(tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in (a.REQ,*a.TABLES.values()))==before_alloc)
        ck(c.exec_driver_sql("SELECT count(*) FROM accounting.journal_line WHERE entry_id IN (SELECT entry_id FROM cloud4.advance_reclass_item) AND validation_status='validated'").scalar_one()==6)
        ck(c.exec_driver_sql('SELECT count(*) FROM cloud4.advance_reclass_event').scalar_one()==4)
        reject(lambda:trans(y,'approve'));reject(create);reject(lambda:create(2,'purchase'))
        for t in (m.BATCH,m.ITEM,m.EVENT):reject(lambda t=t:c.exec_driver_sql('DELETE FROM '+t),exc=IntegrityError)
        examples={'client':{'before':customer,'after':after,'receipt':y},'supplier':{'before':supplier,'after':after_s,'receipt':z3}}
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        e=create_engine('sqlite:///'+str(Path(tmp)/'outside.db'))
        with e.begin() as c:
            try:m.create_batch(c,1,'alice',1,'sale',5,'0'*64)
            except ValueError:ck(True)
            else:raise AssertionError('Persistent DB accepted')
        e.dispose()
    print(json.dumps(dict(status='PASS',checks=n,examples=examples,postgresql_runtime_verified=False,production_authorized=False),ensure_ascii=False))

if __name__=='__main__':main()

"""Atomic commercial draft recipe on attached SQLite memory schemas."""
import json,sys,tempfile
from pathlib import Path
from sqlalchemy import create_engine,text
from sqlalchemy.exc import IntegrityError
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_commercial_proposals as p,normalized_commercial_drafts as d
from test_normalized_commercial_proposals_rc023 import fixture,req


def setup(conn):
    conn.exec_driver_sql('PRAGMA foreign_keys=ON')
    fixture(conn)
    conn.exec_driver_sql("ATTACH DATABASE ':memory:' AS cloud4")
    conn.exec_driver_sql('ALTER TABLE core.company ADD COLUMN organization_id INTEGER NOT NULL DEFAULT 1')
    conn.exec_driver_sql('UPDATE core.company SET organization_id=2 WHERE id=2')
    conn.exec_driver_sql('CREATE TABLE core.app_user(id INTEGER PRIMARY KEY,active INTEGER NOT NULL)')
    conn.exec_driver_sql('CREATE TABLE core.company_access(organization_id INTEGER,company_id INTEGER,user_id INTEGER,role_code TEXT,PRIMARY KEY(company_id,user_id,role_code))')
    conn.exec_driver_sql('CREATE TABLE core.organization_member(organization_id INTEGER,user_id INTEGER,role_code TEXT,active INTEGER,PRIMARY KEY(organization_id,user_id,role_code))')
    conn.exec_driver_sql('CREATE TABLE cloud4.login_scope(login_name TEXT PRIMARY KEY,user_id INTEGER UNIQUE NOT NULL)')
    conn.exec_driver_sql("INSERT INTO core.app_user VALUES (10,1),(11,1),(12,1),(13,0),(14,1)")
    conn.exec_driver_sql("INSERT INTO cloud4.login_scope VALUES ('alice',10),('bob',11),('reviewer',12),('inactive',13),('other',14)")
    conn.exec_driver_sql("INSERT INTO core.organization_member VALUES (1,10,'analyst',1),(1,11,'analyst',1),(1,12,'reviewer',1),(1,13,'analyst',1),(2,14,'analyst',1)")
    conn.exec_driver_sql("INSERT INTO core.company_access VALUES (1,1,10,'analyst'),(1,1,11,'analyst'),(1,1,12,'reviewer'),(1,1,13,'analyst'),(2,2,14,'analyst')")
    conn.exec_driver_sql('DROP TABLE accounting.journal_entry')
    conn.exec_driver_sql('''CREATE TABLE accounting.journal_entry(id INTEGER PRIMARY KEY,company_id INTEGER NOT NULL,journal_id INTEGER NOT NULL,period_id INTEGER NOT NULL,entry_number TEXT NOT NULL,accounting_date TEXT NOT NULL,piece_date TEXT,piece_reference TEXT,label TEXT NOT NULL,posting_state TEXT NOT NULL CHECK(posting_state='draft'),source_type TEXT NOT NULL,source_document_id INTEGER,validation_status TEXT NOT NULL CHECK(validation_status='draft'),created_by INTEGER NOT NULL,updated_by INTEGER NOT NULL,row_version INTEGER NOT NULL,deleted_at TEXT,UNIQUE(company_id,id),UNIQUE(company_id,journal_id,period_id,entry_number))''')
    conn.exec_driver_sql('''CREATE TABLE accounting.journal_line(id INTEGER PRIMARY KEY,company_id INTEGER NOT NULL,entry_id INTEGER NOT NULL,line_number INTEGER NOT NULL CHECK(line_number>0),account_id INTEGER NOT NULL,auxiliary_code TEXT,label TEXT NOT NULL,debit TEXT NOT NULL,credit TEXT NOT NULL,value_date TEXT,project_id INTEGER,cost_center_id INTEGER,payment_reference TEXT,cheque_number TEXT,source_type TEXT NOT NULL,source_document_id INTEGER,validation_status TEXT NOT NULL CHECK(validation_status='draft'),created_by INTEGER NOT NULL,updated_by INTEGER NOT NULL,row_version INTEGER NOT NULL,deleted_at TEXT,UNIQUE(company_id,entry_id,line_number),FOREIGN KEY(company_id,entry_id) REFERENCES journal_entry(company_id,id),CHECK((CAST(debit AS NUMERIC)>0 AND CAST(credit AS NUMERIC)=0) OR (CAST(credit AS NUMERIC)>0 AND CAST(debit AS NUMERIC)=0)))''')
    # SQLite cannot enforce FKs across attached schemas. The PG candidate does.
    conn.exec_driver_sql('''CREATE TABLE cloud4.commercial_draft_link(id INTEGER PRIMARY KEY,company_id INTEGER NOT NULL,invoice_id INTEGER,payment_id INTEGER,entry_id INTEGER NOT NULL,author_id INTEGER NOT NULL,preview_sha256 TEXT NOT NULL CHECK(length(preview_sha256)=64),source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),source_revision INTEGER NOT NULL CHECK(source_revision>0),payload TEXT NOT NULL CHECK(json_valid(payload)),CHECK((invoice_id IS NULL)<>(payment_id IS NULL)),UNIQUE(company_id,invoice_id),UNIQUE(company_id,payment_id),UNIQUE(company_id,entry_id))''')


def main():
    engine=create_engine('sqlite://');checks=0
    with engine.begin() as conn:
        setup(conn)
        def counts():return tuple(conn.execute(text('SELECT count(*) FROM '+t)).scalar_one() for t in (d.ENTRY,d.LINE,d.LINK))
        def preview(r=None):return p.preview(conn,1,r or req())
        def create(r=None,h=None,login='alice',company=1):return d.create_draft(conn,company,login,r or req(),h if h is not None else p.preview(conn,company,r or req())['sha256'])
        def reject(r=None,h=None,login='alice',company=1,sql=None,exc=(ValueError,IntegrityError)):
            nonlocal checks
            before=counts()
            with conn.begin_nested() as sp:
                if sql:conn.exec_driver_sql(sql)
                pre=counts()
                try:create(r,h,login,company)
                except exc:pass
                else:raise AssertionError(('accepted invalid request',r,h,login,company,sql))
                assert counts()==pre,'Partial writes survived failed savepoint'
                sp.rollback()
            assert counts()==before;checks+=1
        a=preview();h=a['sha256']
        for login in ('unknown','reviewer','inactive','other'):reject(h=h,login=login)
        reject(h=h,company=2);reject(h='0'*64);reject(h='invalid');reject(h=h,r=dict(req(),actor_id=10));reject(h=h,sql='UPDATE core.organization_member SET active=0 WHERE user_id=10');reject(h=h,sql='DELETE FROM core.company_access WHERE user_id=10');reject(h=h,sql='UPDATE operations.invoice_line SET row_version=2 WHERE id=1');reject(h=h,sql='UPDATE core.period SET closed=1');reject(h=h,sql='UPDATE accounting.account SET active=0 WHERE id=3')
        # Failure AFTER two inserts: outer counts must remain exactly unchanged.
        reject(h=h,sql="CREATE TRIGGER accounting.fail_line BEFORE INSERT ON journal_line WHEN NEW.line_number=3 BEGIN SELECT RAISE(ABORT,'forced failure'); END",exc=IntegrityError)
        reject(h=h,sql="CREATE TRIGGER cloud4.fail_link BEFORE INSERT ON commercial_draft_link BEGIN SELECT RAISE(ABORT,'forced link failure'); END",exc=IntegrityError)
        # Tampering in an AFTER trigger must fail readback and roll everything back.
        reject(h=h,sql="CREATE TRIGGER accounting.corrupt_line AFTER INSERT ON journal_line WHEN NEW.line_number=3 BEGIN UPDATE journal_line SET label='tampered' WHERE id=NEW.id; END",exc=ValueError)
        reject(h=h,sql="CREATE TRIGGER cloud4.corrupt_link AFTER INSERT ON commercial_draft_link BEGIN UPDATE commercial_draft_link SET payload='{}' WHERE id=NEW.id; END",exc=ValueError)
        before=counts();assert before==(0,0,0);checks+=1
        # A caller rollback must also remove a successfully created draft and link.
        with conn.begin_nested() as sp:
            result=create(h=h);assert counts()==(1,5,1);sp.rollback()
        assert counts()==before;checks+=1
        result=create(h=h);assert result['state']=='draft' and result['entry_number']=='V5D-I-1' and result['total_debit']==result['total_credit']=='360.00' and not result['replayed'] and not result['posting_authorized'];assert counts()==(1,5,1);checks+=1
        replay=create(h=h);assert replay=={**result,'replayed':True} and counts()==(1,5,1);checks+=1
        link=conn.execute(text('SELECT * FROM cloud4.commercial_draft_link')).mappings().one();assert link['invoice_id']==1 and link['payment_id'] is None and json.loads(link['payload'])==a and link['source_sha256']==a['source_digest'];checks+=1
        rows=conn.execute(text('SELECT * FROM accounting.journal_line ORDER BY line_number')).mappings().all();assert rows[0]['auxiliary_code']=='C001' and [r['project_id'] for r in rows[1:]]==[1,2,1,2] and all(r['validation_status']=='draft' for r in rows);checks+=1
        for sql in ('UPDATE operations.invoice SET row_version=2 WHERE id=1','UPDATE operations.invoice_line SET row_version=2 WHERE id=2',"UPDATE accounting.journal_line SET label='altered' WHERE line_number=2",'UPDATE accounting.journal_entry SET row_version=2',"UPDATE cloud4.commercial_draft_link SET payload='{}'",'DELETE FROM accounting.journal_line WHERE line_number=5','UPDATE core.period SET closed=1'):
            reject(h=h,sql=sql)
        reject(h=h,login='bob');reject(h='0'*64)
        try:preview()
        except ValueError:checks+=1
        else:raise AssertionError('Public preview ignored journal collision')
        for r in (req(source=2,journal=2,party=2,tax=7),req(source=3),req('payment',1,3,1,None),req('payment',2,4,2,None)):
            ph=preview(r)['sha256'];x=create(r,ph);assert x['state']=='draft' and x['total_debit']==x['total_credit'];assert create(r,ph)['replayed'];checks+=1
        assert counts()==(5,15,5);checks+=1
        payment=conn.execute(text("SELECT * FROM accounting.journal_entry WHERE entry_number='V5D-P-2'")).mappings().one();assert payment['piece_date']=='2026-03-11' and payment['accounting_date']=='2026-03-12';assert conn.execute(text("SELECT count(*) FROM accounting.journal_line WHERE entry_id=:id AND payment_reference='RP-2' AND cheque_number='000123' AND value_date='2026-03-12'"),{'id':payment['id']}).scalar_one()==2;checks+=1
        # A source cannot become a second journal draft under a different purpose.
        reject(req('payment',1,3,10,None,'advance'),h='0'*64)
        # Direct fixture uniqueness, without relying on the service.
        with conn.begin_nested() as sp:
            try:conn.exec_driver_sql('INSERT INTO cloud4.commercial_draft_link(company_id,invoice_id,entry_id,author_id,preview_sha256,source_sha256,source_revision,payload) SELECT company_id,invoice_id,999,author_id,preview_sha256,source_sha256,source_revision,payload FROM cloud4.commercial_draft_link WHERE invoice_id=1')
            except IntegrityError:checks+=1
            else:raise AssertionError('Duplicate source accepted')
            sp.rollback()
        receipt=result
    # Commit and repeat across distinct outer transactions on the same memory DB.
    with engine.begin() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        assert conn.execute(text('SELECT count(*) FROM cloud4.commercial_draft_link')).scalar_one()==5
        replay=d.create_draft(conn,1,'alice',req(),receipt['preview_sha256'])
        assert replay=={**receipt,'replayed':True};checks+=1
    engine.dispose()
    # No write to a real SQLite file, and no savepoint masquerading as outer txn.
    with tempfile.TemporaryDirectory() as tmp:
        for url in ('sqlite://','sqlite:///'+str(Path(tmp)/'rc024_guard_fixture.db')):
            e=create_engine(url)
            with e.connect() as c:
                with c.begin():
                    try:d.create_draft(c,1,'alice',req(),'0'*64)
                    except ValueError:checks+=1
                    else:raise AssertionError('Unsafe transaction or target accepted')
            e.dispose()
    print(json.dumps({'status':'PASS','checks':checks,'fixture_counts':{'drafts':5,'lines':15,'links':5},'example_receipt':receipt,'postgresql_runtime_verified':False,'production_authorized':False}))

if __name__=='__main__':main()

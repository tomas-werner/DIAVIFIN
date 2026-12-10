"""RC07.3 relational workflow rehearsal; SQLite memory only, no external DB."""
import sys
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import market_workflow_rc073 as w
from test_normalized_commercial_drafts_rc024 import setup as base_setup


def setup(c):
    base_setup(c)
    c.exec_driver_sql("ATTACH DATABASE ':memory:' AS market_rc073")
    c.exec_driver_sql("ATTACH DATABASE ':memory:' AS documents")
    c.exec_driver_sql("ATTACH DATABASE ':memory:' AS sector")
    statements=[
        "ALTER TABLE core.period ADD COLUMN period_type TEXT DEFAULT 'month'",
        "CREATE TABLE operations.contract(id INTEGER,company_id INTEGER,project_id INTEGER,party_id INTEGER,contract_type TEXT,currency_code TEXT,start_date TEXT,validation_status TEXT,deleted_at TEXT,row_version INTEGER,PRIMARY KEY(company_id,id))",
        "INSERT INTO operations.contract VALUES(1,1,1,2,'purchase','MAD','2026-01-01','validated',NULL,1),(1,2,1,2,'purchase','MAD','2026-01-01','validated',NULL,1)",
        "CREATE TABLE documents.document(id INTEGER,company_id INTEGER,sha256 TEXT,deleted_at TEXT,PRIMARY KEY(company_id,id))",
        "CREATE TABLE sector.project_progress(id INTEGER,company_id INTEGER,project_id INTEGER,contract_id INTEGER,period_id INTEGER,measured_on TEXT,validation_status TEXT,deleted_at TEXT)",
        "CREATE TABLE market_rc073.item(company_id INTEGER,contract_id INTEGER,item_code TEXT,label TEXT,unit_code TEXT,PRIMARY KEY(company_id,contract_id,item_code))",
        "CREATE TABLE market_rc073.revision(company_id INTEGER,contract_id INTEGER,revision_no INTEGER,previous_revision_no INTEGER,effective_on TEXT,reference TEXT,document_id INTEGER,state TEXT,row_version INTEGER,PRIMARY KEY(company_id,contract_id,revision_no))",
        "CREATE TABLE market_rc073.revision_item(company_id INTEGER,contract_id INTEGER,revision_no INTEGER,item_code TEXT,contracted_quantity TEXT,unit_price_ht TEXT,tax_fraction TEXT,PRIMARY KEY(company_id,contract_id,revision_no,item_code))",
        "CREATE TABLE market_rc073.certificate(company_id INTEGER,contract_id INTEGER,certificate_no INTEGER,revision_no INTEGER,period_id INTEGER,measured_on TEXT,reference TEXT,document_id INTEGER,legacy_progress_id INTEGER,physical_fraction TEXT,state TEXT,row_version INTEGER,PRIMARY KEY(company_id,contract_id,certificate_no))",
        "CREATE TABLE market_rc073.certificate_line(company_id INTEGER,contract_id INTEGER,certificate_no INTEGER,revision_no INTEGER,item_code TEXT,period_quantity TEXT,PRIMARY KEY(company_id,contract_id,certificate_no,item_code))",
        "CREATE TABLE market_rc073.advance(company_id INTEGER,contract_id INTEGER,advance_no INTEGER,payment_id INTEGER,document_id INTEGER,amount_ttc TEXT,PRIMARY KEY(company_id,contract_id,advance_no),UNIQUE(company_id,payment_id))",
        "CREATE TABLE market_rc073.adjustment(company_id INTEGER,contract_id INTEGER,certificate_no INTEGER,line_no INTEGER,kind TEXT,advance_no INTEGER,amount_ht TEXT,amount_tax TEXT,settlement_ttc TEXT,reason TEXT,document_id INTEGER,PRIMARY KEY(company_id,contract_id,certificate_no,line_no))",
        "CREATE TABLE market_rc073.certificate_review(company_id INTEGER,contract_id INTEGER,certificate_no INTEGER,author_id INTEGER,submitted_sha256 TEXT,PRIMARY KEY(company_id,contract_id,certificate_no),FOREIGN KEY(company_id,contract_id,certificate_no) REFERENCES certificate(company_id,contract_id,certificate_no))",
        "CREATE TABLE market_rc073.certificate_event(company_id INTEGER,contract_id INTEGER,certificate_no INTEGER,version INTEGER,action TEXT,actor_id INTEGER,reason TEXT,source_sha256 TEXT,PRIMARY KEY(company_id,contract_id,certificate_no,version),FOREIGN KEY(company_id,contract_id,certificate_no) REFERENCES certificate_review(company_id,contract_id,certificate_no),CHECK((version=2 AND action='submit') OR (version=3 AND action IN ('approve','reject'))))",
        "CREATE TRIGGER market_rc073.event_no_update BEFORE UPDATE ON certificate_event BEGIN SELECT RAISE(ABORT,'immutable event'); END",
        "CREATE TRIGGER market_rc073.event_no_delete BEFORE DELETE ON certificate_event BEGIN SELECT RAISE(ABORT,'immutable event'); END",
        "INSERT INTO market_rc073.item VALUES(1,1,'A','Synthetic works','m2')",
        "INSERT INTO market_rc073.revision VALUES(1,1,1,NULL,'2026-01-01','M-1',101,'validated',1)",
        "INSERT INTO market_rc073.revision_item VALUES(1,1,1,'A','1000','1000','0.2')",
        "INSERT INTO market_rc073.certificate VALUES(1,1,1,1,1,'2026-03-31','D-1',102,NULL,'0.2','draft',1)",
        "INSERT INTO market_rc073.certificate_line VALUES(1,1,1,1,'A','200')",
        "INSERT INTO market_rc073.advance VALUES(1,1,1,2,103,'120.00')",
        "INSERT INTO market_rc073.adjustment VALUES(1,1,1,1,'advance_recovery',1,NULL,NULL,'100','Synthetic recovery',104)",
        "INSERT INTO market_rc073.adjustment VALUES(1,1,1,2,'retention_withheld',NULL,NULL,NULL,'10000','Synthetic retention',104)",
        "INSERT INTO market_rc073.certificate_review VALUES(1,1,1,10,NULL)",
    ]
    for sql in statements:c.exec_driver_sql(sql)
    for did in (101,102,103,104):
        c.exec_driver_sql("INSERT INTO documents.document VALUES(?,1,?,NULL)",(did,'a'*64))
    c.exec_driver_sql("INSERT INTO documents.document VALUES(102,2,?,NULL)",('b'*64,))
    assert c.connection.driver_connection.in_transaction


def main():
    eng=create_engine('sqlite://');checks=0
    with eng.begin() as c:
        setup(c)
        tables=('market_rc073.certificate','market_rc073.certificate_review','market_rc073.certificate_event','accounting.journal_entry','accounting.journal_line')
        def snap():
            return tuple(tuple(tuple(row) for row in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY rowid')) for t in tables)
        def ck(ok):
            nonlocal checks
            assert ok;checks+=1
        before=snap();preview=w.preview(c,1,'alice',1,1);sha=preview['source_sha256']
        ck(preview==w.preview(c,1,'alice',1,1) and snap()==before)
        ck(preview['report']['certificates'][0]['net_to_pay']=='229900.00')
        ck(preview['report']['advance_outstanding']=='20.00' and not preview['production_authorized'])
        def action(kind='submit',login='alice',company=1,version=None,expected_sha=None):
            return w.transition(c,company,login,1,1,(1 if kind=='submit' else 2) if version is None else version,
                                sha if expected_sha is None else expected_sha,kind,'Synthetic controlled review')
        def reject(fn,sql=None,exc=(ValueError,IntegrityError)):
            original=snap()
            with c.begin_nested() as sp:
                if sql:c.exec_driver_sql(sql)
                pre=snap()
                try:fn()
                except exc:ck(snap()==pre)
                else:raise AssertionError(('Invalid workflow accepted',sql))
                sp.rollback()
            assert snap()==original
        for login in ('unknown','bob','reviewer','inactive','other'):
            reject(lambda login=login:action(login=login))
        reject(lambda:action(company=2))
        reject(lambda:action(version=True))
        reject(lambda:action(expected_sha='0'*64))
        reject(lambda:action('approve','reviewer'))
        for sql in (
            "UPDATE documents.document SET deleted_at='2026-03-01' WHERE company_id=1 AND id=102",
            "UPDATE documents.document SET sha256='invalid' WHERE company_id=1 AND id=102",
            "UPDATE operations.contract SET project_id=99 WHERE company_id=1",
            "UPDATE operations.contract SET party_id=1 WHERE company_id=1",
            "UPDATE core.period SET closed=1 WHERE id=1",
            "UPDATE core.fiscal_year SET closed=1 WHERE id=1",
            "UPDATE treasury.payment SET payment_state='pending' WHERE id=2",
            "UPDATE market_rc073.certificate_line SET period_quantity='1001'",
            "UPDATE market_rc073.revision SET state='draft'",
        ):reject(action,sql)
        reject(action,"CREATE TRIGGER market_rc073.fail_event BEFORE INSERT ON certificate_event BEGIN SELECT RAISE(ABORT,'forced audit failure'); END")
        ck(snap()==before)
        submitted=action();ck(submitted['state']=='submitted' and submitted['version']==2)
        reject(action)
        reject(lambda:action('approve','alice'))
        c.exec_driver_sql("INSERT INTO core.organization_member VALUES(1,10,'reviewer',1)")
        c.exec_driver_sql("INSERT INTO core.company_access VALUES(1,1,10,'reviewer')")
        reject(lambda:action('approve','alice'))
        reject(lambda:action('approve','other'))
        reject(lambda:action('approve','reviewer',version=1))
        for sql in (
            "UPDATE market_rc073.certificate_line SET period_quantity='201'",
            "UPDATE market_rc073.revision_item SET unit_price_ht='1001'",
            "UPDATE documents.document SET sha256=printf('%064d',1) WHERE company_id=1 AND id=102",
            "UPDATE market_rc073.adjustment SET settlement_ttc='101' WHERE line_no=1",
            "UPDATE core.organization_member SET active=0 WHERE user_id=12",
            "UPDATE market_rc073.certificate_review SET submitted_sha256='different'",
        ):reject(lambda:action('approve','reviewer'),sql)
        with c.begin_nested() as sp:
            denied=action('reject','reviewer');ck(denied['state']=='rejected' and denied['version']==3)
            reject(lambda:action('approve','reviewer'))
            sp.rollback()
        approved=action('approve','reviewer');ck(approved['state']=='validated' and approved['version']==3)
        ck(approved['report']==preview['report'])
        ck(c.exec_driver_sql("SELECT version,action,actor_id FROM market_rc073.certificate_event ORDER BY version").all()==[(2,'submit',10),(3,'approve',12)])
        reject(lambda:action('approve','reviewer'))
        reject(lambda:c.exec_driver_sql("UPDATE market_rc073.certificate_event SET reason='changed'"))
        reject(lambda:c.exec_driver_sql("DELETE FROM market_rc073.certificate_event"))
        ck(c.exec_driver_sql('SELECT count(*) FROM accounting.journal_entry').scalar_one()==0)
    eng.dispose()
    print(f'PASS RC07.3 relational certificate workflow: {checks} checks; no accounting postings')

if __name__=='__main__':main()

"""Offline lifecycle acceptance; no persistent databases or external services."""
import json,sys,tempfile
from pathlib import Path
from sqlalchemy import create_engine,text
from sqlalchemy.exc import IntegrityError
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_commercial_proposals as p, normalized_commercial_drafts as d, normalized_commercial_workflow as w
from test_normalized_commercial_drafts_rc024 import setup as base_setup
from test_normalized_commercial_proposals_rc023 import req


def setup(conn):
    base_setup(conn)
    # Extend only the synthetic schema, leaving historical fixtures unchanged.
    ddl={name:conn.exec_driver_sql("SELECT sql FROM accounting.sqlite_master WHERE name=?",(name,)).scalar_one() for name in ('journal_entry','journal_line')}
    conn.exec_driver_sql('DROP TABLE accounting.journal_line');conn.exec_driver_sql('DROP TABLE accounting.journal_entry')
    for name in ('journal_entry','journal_line'):
        q=ddl[name].replace('CREATE TABLE '+name,'CREATE TABLE accounting.'+name,1).replace("CHECK(validation_status='draft')","CHECK(validation_status IN ('draft','submitted','validated','rejected'))").replace("CHECK(posting_state='draft')","CHECK(posting_state IN ('draft','posted'))")
        conn.exec_driver_sql(q)
    conn.exec_driver_sql("ALTER TABLE core.period ADD COLUMN period_type TEXT NOT NULL DEFAULT 'month'")
    conn.exec_driver_sql('''CREATE TABLE cloud4.commercial_workflow_event(id INTEGER PRIMARY KEY,company_id INTEGER NOT NULL,entry_id INTEGER NOT NULL,version INTEGER NOT NULL,action TEXT NOT NULL,actor_id INTEGER NOT NULL,reason TEXT NOT NULL,entry_number TEXT NOT NULL,preview_sha256 TEXT NOT NULL,line_ids TEXT NOT NULL CHECK(json_valid(line_ids)),UNIQUE(company_id,entry_id,version),CHECK((version=2 AND action='submit') OR (version=3 AND action IN ('approve','reject'))))''')
    for verb in ('UPDATE','DELETE'):
        conn.exec_driver_sql(f"CREATE TRIGGER cloud4.immutable_event_{verb.lower()} BEFORE {verb} ON commercial_workflow_event BEGIN SELECT RAISE(ABORT,'immutable event'); END")


def main():
    checks=0;engine=create_engine('sqlite://')
    with engine.begin() as conn:
        setup(conn)
        def create(r):return d.create_draft(conn,1,'alice',r,p.preview(conn,1,r)['sha256'])
        def transition(r,action='submit',login='alice',version=None,sha=None,company=1,reason='Revue de la piece'):
            return w.transition(conn,company,login,r['entry_id'],(1 if action=='submit' else 2) if version is None else version,r['preview_sha256'] if sha is None else sha,action,reason)
        def snapshot():return tuple(tuple(tuple(r) for r in conn.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in (d.ENTRY,d.LINE,d.LINK,w.EVENT))
        def reject(r,action='submit',login='alice',sql=None,exc=(ValueError,IntegrityError),**kwargs):
            nonlocal checks
            before=snapshot()
            with conn.begin_nested() as sp:
                if sql:conn.exec_driver_sql(sql)
                pre=snapshot()
                try:transition(r,action,login,**kwargs)
                except exc:pass
                else:raise AssertionError(('accepted invalid transition',action,login,sql,kwargs))
                assert snapshot()==pre,'Partial write survived';sp.rollback()
            assert snapshot()==before;checks+=1
        a=create(req());assert a['state']=='draft';checks+=1
        for login in ('unknown','bob','reviewer','inactive','other'):reject(a,login=login)
        reject(a,action='approve',login='reviewer');reject(a,company=2);reject(a,version=True);reject(a,version=2);reject(a,sha='0'*64);reject(a,reason='');reject(a,action='post');reject(a,reason='a'*501)
        for sql in ("UPDATE operations.invoice SET row_version=2 WHERE id=1","UPDATE accounting.journal_line SET label='tampered' WHERE line_number=2","UPDATE accounting.journal_entry SET row_version=2","UPDATE core.period SET closed=1","UPDATE core.fiscal_year SET closed=1","UPDATE accounting.account SET active=0 WHERE id=3","UPDATE core.period SET period_type='opening'","INSERT INTO core.period SELECT 2,company_id,fiscal_year_id,start_date,end_date,closed,period_type FROM core.period WHERE id=1","UPDATE cloud4.commercial_draft_link SET payload='{}'","DELETE FROM core.company_access WHERE user_id=10"):
            reject(a,sql=sql)
        reject(a,sql="CREATE TRIGGER accounting.fail_update BEFORE UPDATE ON journal_line WHEN NEW.line_number=3 BEGIN SELECT RAISE(ABORT,'failure'); END",exc=IntegrityError)
        reject(a,sql="CREATE TRIGGER cloud4.fail_event BEFORE INSERT ON commercial_workflow_event BEGIN SELECT RAISE(ABORT,'failure'); END",exc=IntegrityError)
        reject(a,sql="CREATE TRIGGER accounting.bad_update AFTER UPDATE ON journal_line WHEN NEW.line_number=3 BEGIN UPDATE journal_line SET label='bad' WHERE id=NEW.id; END",exc=ValueError)
        before=snapshot()
        with conn.begin_nested() as sp:
            x=transition(a);assert x['state']=='submitted';sp.rollback()
        assert snapshot()==before;checks+=1
        s=transition(a);assert s['entry_id']==a['entry_id'] and s['entry_number']=='V5A-000000000001' and s['version']==2 and s['posting_state']=='draft';checks+=1
        assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==1;checks+=1
        reject(a);reject(a,action='approve',login='alice');reject(a,action='approve',login='bob');reject(a,action='approve',login='other');reject(a,action='approve',login='reviewer',version=1)
        # Even with an extra reviewer role, the author cannot approve their own entry.
        conn.exec_driver_sql("INSERT INTO core.organization_member VALUES(1,10,'reviewer',1)");conn.exec_driver_sql("INSERT INTO core.company_access VALUES(1,1,10,'reviewer')")
        reject(a,action='approve',login='alice');
        for sql in ("UPDATE operations.invoice_line SET row_version=2 WHERE id=1","UPDATE accounting.journal_line SET project_id=2 WHERE line_number=2","UPDATE accounting.journal_line SET debit='361.00' WHERE line_number=1","UPDATE core.period SET closed=1","UPDATE core.organization_member SET active=0 WHERE user_id=12","DELETE FROM core.company_access WHERE user_id=12","UPDATE accounting.journal_entry SET entry_number='V5A-000000000009'"):
            reject(a,action='approve',login='reviewer',sql=sql)
        reject(a,action='approve',login='reviewer',sql="CREATE TRIGGER cloud4.fail_decision BEFORE INSERT ON commercial_workflow_event WHEN NEW.version=3 BEGIN SELECT RAISE(ABORT,'failure'); END",exc=IntegrityError)
        approved=transition(a,'approve','reviewer');assert approved['state']=='validated' and approved['posting_state']=='posted' and approved['entry_number']==s['entry_number'] and approved['line_ids']==s['line_ids'] and approved['version']==3 and approved['actor_id']==12;checks+=1
        assert conn.exec_driver_sql("SELECT count(*) FROM accounting.journal_line WHERE entry_id=1 AND validation_status='validated' AND row_version=3 AND updated_by=12").scalar_one()==5;checks+=1
        reject(a,action='approve',login='reviewer');reject(a,action='reject',login='reviewer');reject(a)
        # Credit note same journal/month receives next number; rejected number stays reserved.
        b=create(req(source=3));bs=transition(b);assert bs['entry_number']=='V5A-000000000002';checks+=1
        br=transition(b,'reject','reviewer',reason='Refus motive');assert br['state']=='rejected' and br['posting_state']=='draft' and br['line_ids']==bs['line_ids'];checks+=1
        reject(b,action='approve',login='reviewer');reject(b)
        # Independent journals may use same sequence; original payment details survive.
        c=create(req('payment',2,4,2,None));cs=transition(c);ca=transition(c,'approve','reviewer');assert ca['entry_number']=='V5A-000000000001' and ca['line_ids']==cs['line_ids'];checks+=1
        assert conn.exec_driver_sql("SELECT count(*) FROM accounting.journal_line WHERE entry_id=3 AND cheque_number='000123' AND payment_reference='RP-2' AND value_date='2026-03-12' AND validation_status='validated'").scalar_one()==2;checks+=1
        # Number allocator includes rejected and soft-deleted records.
        assert w._number(conn,dict(company_id=1,journal_id=1,period_id=1))=='V5A-000000000003';checks+=1
        conn.exec_driver_sql("UPDATE accounting.journal_entry SET deleted_at='2026-03-31' WHERE id=2");assert w._number(conn,dict(company_id=1,journal_id=1,period_id=1))=='V5A-000000000003';checks+=1
        for verb in ('UPDATE cloud4.commercial_workflow_event SET reason=\'x\' WHERE id=1','DELETE FROM cloud4.commercial_workflow_event WHERE id=1'):
            try:conn.exec_driver_sql(verb)
            except IntegrityError:checks+=1
            else:raise AssertionError('Mutable event')
        assert conn.exec_driver_sql("SELECT count(*) FROM cloud4.commercial_workflow_event").scalar_one()==6;checks+=1
        assert conn.exec_driver_sql("SELECT count(*) FROM accounting.journal_entry WHERE posting_state='posted' AND validation_status='validated'").scalar_one()==2;checks+=1
        assert conn.exec_driver_sql("SELECT count(*) FROM accounting.journal_entry").scalar_one()==3;checks+=1
    engine.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        bad=create_engine('sqlite:///'+str(Path(tmp)/'persistent.db'))
        with bad.begin() as conn:
            try:w.transition(conn,1,'alice',1,1,'0'*64,'submit','test')
            except ValueError:checks+=1
            else:raise AssertionError('Persistent DB accepted')
        bad.dispose()
    print(json.dumps({'status':'PASS','checks':checks,'fixture_entries':3,'approved':2,'rejected':1,'events':6,'example_approval':approved,'postgresql_runtime_verified':False,'production_authorized':False}))

if __name__=='__main__':main()

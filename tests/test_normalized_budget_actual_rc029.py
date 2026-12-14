"""Exact monthly normalized grain over actual RC02.5 posted entries."""
import json,sys,tempfile
from pathlib import Path
from sqlalchemy import create_engine
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_budget_actual as m, normalized_commercial_drafts as d, normalized_commercial_workflow as w, normalized_commercial_proposals as p
from test_normalized_advance_workflow_rc028 import setup
from backend import normalized_advance_continuity as continuity

def main():
    e=create_engine('sqlite://');checks=0
    def ck(x):
        nonlocal checks
        assert x;checks+=1
    with e.begin() as c:
        setup(c,multiple=True)
        c.exec_driver_sql('ALTER TABLE accounting.account ADD COLUMN account_class TEXT');c.exec_driver_sql('UPDATE accounting.account SET account_class=substr(code,1,1)')
        c.exec_driver_sql("ATTACH DATABASE ':memory:' AS planning")
        c.exec_driver_sql('CREATE TABLE planning.scenario(id INTEGER PRIMARY KEY,company_id INTEGER,revision INTEGER,start_date TEXT,end_date TEXT,validation_status TEXT,deleted_at TEXT,row_version INTEGER)')
        c.exec_driver_sql('CREATE TABLE planning.budget_line(id INTEGER PRIMARY KEY,company_id INTEGER,scenario_id INTEGER,period_id INTEGER,account_id INTEGER,project_id INTEGER,cost_center_id INTEGER,plan_type TEXT,amount TEXT,currency_code TEXT,fx_rate_to_base TEXT,validation_status TEXT,deleted_at TEXT,row_version INTEGER)')
        c.exec_driver_sql("INSERT INTO planning.scenario VALUES(1,1,1,'2026-01-01','2026-12-31','validated',NULL,1),(2,2,1,'2026-01-01','2026-12-31','validated',NULL,1)")
        c.exec_driver_sql("INSERT INTO planning.budget_line VALUES(1,1,1,1,3,1,1,'budget','-150.00','MAD','1','validated',NULL,1),(2,1,1,1,4,2,1,'budget','-250.00','MAD','1','validated',NULL,1),(3,1,1,1,5,1,1,'budget','75.00','MAD','1','validated',NULL,1),(4,1,1,1,5,2,1,'budget','50.00','MAD','1','validated',NULL,1),(5,1,1,1,3,NULL,1,'budget','-10.00','MAD','1','draft',NULL,1),(6,1,1,1,1,1,1,'budget','20.00','MAD','1','validated',NULL,1),(7,1,1,1,3,1,1,'forecast','-200.00','MAD','1','validated',NULL,1),(8,2,2,1,99,1,1,'budget','-999.00','MAD','1','validated',NULL,1)")
        def report(login='alice',company=1,scenario=1,period=1,typ='budget'):return m.compare(c,company,login,scenario,period,typ)
        def snap():return tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in (d.ENTRY,d.LINE,'planning.budget_line','planning.scenario'))
        def reject(fn=report,sql=None):
            before=snap()
            with c.begin_nested() as sp:
                if sql:c.exec_driver_sql(sql)
                pre=snap()
                try:fn()
                except ValueError:ck(snap()==pre)
                else:raise AssertionError(('accepted invalid operation',sql))
                sp.rollback()
            assert snap()==before
        before=snap();rep=report();ck(report()==rep and report('reviewer')==rep and snap()==before);ck(rep['counts']=={'comparable':3,'budget_only':1,'actual_only':0});ck(rep['actual_line_count']==5 and rep['posted_entry_count']==7)
        by={z['budget_id']:z for z in rep['rows']};ck(by[1]['actual']=='-170.00' and by[1]['delta']=='-20.00' and by[1]['assessment']=='favorable');ck(by[2]['actual']=='-200.00' and by[2]['delta']=='50.00' and by[2]['assessment']=='unfavorable');ck(by[3]['actual']=='80.00' and by[3]['delta']=='5.00');ck(by[4]['actual'] is None and by[4]['delta'] is None);ck(rep['comparable_totals']=={'budget':'-325.00','actual':'-290.00','delta':'35.00'});ck(rep['excluded']['budget_not_validated']==1 and rep['excluded']['budget_outside_classes']==1);ck(rep['sha256']==p.digest({k:v for k,v in rep.items() if k!='sha256'}));ck(not rep['production_authorized'] and not rep['actual_completeness_confirmed'])
        f=report(typ='forecast');ck(f['counts']=={'comparable':1,'budget_only':0,'actual_only':2} and f['comparable_totals']['delta']=='30.00')
        for login in ('unknown','inactive','other'):reject(lambda login=login:report(login))
        reject(lambda:report(company=2));reject(lambda:report(scenario=2));reject(lambda:report(period=99));reject(lambda:report(typ='invalid'))
        for sql in ["UPDATE planning.scenario SET validation_status='draft' WHERE id=1","UPDATE planning.scenario SET end_date='2026-02-28' WHERE id=1","UPDATE planning.budget_line SET amount='1.001' WHERE id=1","UPDATE planning.budget_line SET currency_code='EUR' WHERE id=1","UPDATE planning.budget_line SET account_id=99 WHERE id=1","UPDATE planning.budget_line SET project_id=99 WHERE id=1","UPDATE planning.budget_line SET cost_center_id=99 WHERE id=1","UPDATE planning.budget_line SET project_id=1 WHERE id=4","UPDATE accounting.account SET account_class='7' WHERE id=5","UPDATE accounting.journal_entry SET validation_status='draft' WHERE id=1","UPDATE accounting.journal_line SET validation_status='draft' WHERE entry_id=1 AND line_number=2","UPDATE accounting.journal_line SET credit='99.00' WHERE entry_id=1 AND line_number=2","UPDATE accounting.journal_line SET project_id=99 WHERE entry_id=1 AND line_number=2","UPDATE accounting.journal_entry SET accounting_date='2026-04-01' WHERE id=1","UPDATE accounting.journal_entry SET deleted_at='2026-03-20' WHERE id=1","UPDATE accounting.journal SET journal_type='unknown' WHERE id=1"]:reject(sql=sql)
        reject(sql="UPDATE accounting.journal_line SET line_number=99 WHERE entry_id=1 AND line_number=2")
        reject(sql="UPDATE accounting.journal_line SET line_number=99 WHERE entry_id=1 AND line_number=1")
        # Full calendar months only; all fixture ledger dates still fit these malformed periods.
        reject(sql="UPDATE core.period SET start_date='2026-03-02' WHERE id=1")
        reject(sql="UPDATE core.period SET end_date='2026-03-30' WHERE id=1")
        reject(sql="INSERT INTO core.period SELECT 999,company_id,fiscal_year_id,start_date,end_date,closed,period_type FROM core.period WHERE id=1")
        with c.begin_nested() as sp:
            c.exec_driver_sql("INSERT INTO core.fiscal_year SELECT 999,company_id,start_date,end_date,closed FROM core.fiscal_year WHERE id=1")
            reject(sql="INSERT INTO core.period SELECT 999,company_id,999,start_date,end_date,closed,period_type FROM core.period WHERE id=1")
            sp.rollback()
        with c.begin_nested() as sp:
            # An unrelated company may use the same calendar month.
            c.exec_driver_sql("INSERT INTO core.period SELECT 999,999,fiscal_year_id,start_date,end_date,closed,period_type FROM core.period WHERE id=1")
            ck(report()==rep);sp.rollback()
        with c.begin_nested() as sp:
            # Reclassifying sales journal as closing excludes its balanced rows.
            c.exec_driver_sql("UPDATE accounting.journal SET journal_type='result_closing' WHERE id=1");closed=report();ck(closed['excluded']['opening_closing_entries']==3 and closed['counts']['budget_only']==3);sp.rollback()
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE planning.budget_line SET amount='0' WHERE id=1");zero=report();ck(next(z for z in zero['rows'] if z['budget_id']==1)['delta_pct'] is None);sp.rollback()
        with c.begin_nested() as sp:
            c.exec_driver_sql('UPDATE accounting.journal_line SET row_version=row_version+1 WHERE id=2');ck(report()['source_sha256']!=rep['source_sha256']);sp.rollback()
        with c.begin_nested() as sp:
            # A missing dimension is not a wildcard for another grain.
            c.exec_driver_sql('UPDATE planning.budget_line SET project_id=NULL,cost_center_id=NULL WHERE id=1');res=report();ck(res['counts']['actual_only']==1 and res['counts']['budget_only']==2);sp.rollback()
        # The commercial advance approval service produces actual journal rows,
        # but class 3/4 reclassification cannot change the class 6/7 comparator.
        with c.begin_nested() as sp:
            source=continuity.reconcile(c,1,'alice',1,'sale')
            draft=continuity.create_batch(c,1,'alice',1,'sale',5,source['sha256'])
            preview=report();ck(preview['rows']==rep['rows'] and preview['excluded']['unposted_entries']==2)
            continuity.transition(c,1,'alice',draft['batch_id'],1,draft['report_sha256'],'submit','Test')
            ck(report()['rows']==rep['rows'])
            continuity.transition(c,1,'reviewer',draft['batch_id'],2,draft['report_sha256'],'approve','Test')
            after=report();ck(after['rows']==rep['rows'] and after['posted_entry_count']==rep['posted_entry_count']+2)
            ck(after['source_sha256']!=rep['source_sha256'] and after['actual_line_count']==rep['actual_line_count'])
            sp.rollback()
        ck(report()==rep and snap()==before)
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        bad=create_engine('sqlite:///'+str(Path(tmp)/'outside.db'))
        with bad.begin() as conn:
            try:m.compare(conn,1,'alice',1,1)
            except ValueError:ck(True)
            else:raise AssertionError('Persistent DB accepted')
        bad.dispose()
    print(json.dumps(dict(status='PASS',checks=checks,example=rep,production_authorized=False,postgresql_runtime_verified=False),ensure_ascii=False))
if __name__=='__main__':main()

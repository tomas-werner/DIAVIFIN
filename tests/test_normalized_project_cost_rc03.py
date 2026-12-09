"""RC03 project-cost cockpit recipe using posted RC02.5 and RC02.6 allocations."""
import json,sys,tempfile,os
from pathlib import Path
from sqlalchemy import create_engine
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_project_cost as m, normalized_commercial_proposals as p, normalized_commercial_drafts as d, normalized_commercial_allocations as a, normalized_commercial_workflow as w
from test_normalized_advance_workflow_rc028 import setup as base


def setup(c):
    base(c,multiple=True)
    c.exec_driver_sql('ALTER TABLE accounting.account ADD COLUMN account_class TEXT');c.exec_driver_sql('UPDATE accounting.account SET account_class=substr(code,1,1)')
    c.exec_driver_sql("ATTACH DATABASE ':memory:' AS planning")
    c.exec_driver_sql("ATTACH DATABASE ':memory:' AS sector")
    c.exec_driver_sql('CREATE TABLE planning.scenario(id INTEGER PRIMARY KEY,company_id INTEGER,revision INTEGER,start_date TEXT,end_date TEXT,validation_status TEXT,deleted_at TEXT,row_version INTEGER)')
    c.exec_driver_sql('CREATE TABLE planning.budget_line(id INTEGER PRIMARY KEY,company_id INTEGER,scenario_id INTEGER,period_id INTEGER,account_id INTEGER,project_id INTEGER,cost_center_id INTEGER,plan_type TEXT,amount TEXT,currency_code TEXT,fx_rate_to_base TEXT,validation_status TEXT,deleted_at TEXT,row_version INTEGER)')
    c.exec_driver_sql("INSERT INTO planning.scenario VALUES(1,1,1,'2026-01-01','2026-12-31','validated',NULL,1),(2,2,1,'2026-01-01','2026-12-31','validated',NULL,1)")
    c.exec_driver_sql("INSERT INTO planning.budget_line VALUES(1,1,1,1,5,1,1,'budget','75.00','MAD','1','validated',NULL,1),(2,1,1,1,5,2,1,'budget','50.00','MAD','1','validated',NULL,1),(3,1,1,1,5,1,1,'forecast','90.00','MAD','1','validated',NULL,1),(4,1,1,1,3,1,1,'budget','-150.00','MAD','1','validated',NULL,1)")
    c.exec_driver_sql('ALTER TABLE operations.invoice ADD COLUMN contract_id INTEGER')
    c.exec_driver_sql('CREATE TABLE operations.contract(id INTEGER PRIMARY KEY,company_id INTEGER,party_id INTEGER,project_id INTEGER,reference TEXT,contract_type TEXT,start_date TEXT,end_date TEXT,amount TEXT,currency_code TEXT,validation_status TEXT,deleted_at TEXT,row_version INTEGER,source_document_id INTEGER)')
    c.exec_driver_sql("INSERT INTO operations.contract VALUES(1,1,2,1,'M-001','purchase','2026-01-01',NULL,'500.00','MAD','validated',NULL,1,101),(2,1,2,1,'M-002','purchase','2026-02-01',NULL,NULL,'MAD','validated',NULL,1,102),(3,1,2,1,'M-DRAFT','purchase','2026-01-01',NULL,'700.00','MAD','draft',NULL,1,NULL),(4,1,2,1,'M-FUTURE','purchase','2026-04-01',NULL,'800.00','MAD','validated',NULL,1,NULL),(5,2,2,1,'M-001','purchase','2026-01-01',NULL,'999999.00','MAD','validated',NULL,1,NULL),(6,1,1,1,'VENTE','sale','2026-01-01',NULL,'400.00','MAD','validated',NULL,1,NULL)")
    c.exec_driver_sql('UPDATE operations.invoice SET contract_id=1 WHERE id=2')
    c.exec_driver_sql('UPDATE operations.invoice SET contract_id=6 WHERE id IN (1,3,4)')
    c.exec_driver_sql('CREATE TABLE sector.project_progress(id INTEGER PRIMARY KEY,company_id INTEGER,project_id INTEGER,period_id INTEGER,contract_id INTEGER,label TEXT,measured_on TEXT,physical_progress TEXT,certified_amount TEXT,retention_amount TEXT,subcontract_cost TEXT,remaining_cost_estimate TEXT,validation_status TEXT,deleted_at TEXT,row_version INTEGER,source_document_id INTEGER)')
    c.exec_driver_sql("INSERT INTO sector.project_progress VALUES(1,1,1,1,1,'Decompte 1','2026-03-10','0.2','100.00','5.00',NULL,'400.00','validated',NULL,1,201),(2,1,1,1,1,'Decompte 2','2026-03-25','0.4','200.00','10.00',NULL,'300.00','validated',NULL,1,202),(3,1,1,1,NULL,'Situation non rattachee','2026-03-25',NULL,NULL,NULL,NULL,NULL,'validated',NULL,1,NULL),(4,1,1,1,1,'Projet brouillon','2026-03-26','0.5','300.00',NULL,NULL,NULL,'draft',NULL,1,NULL),(5,2,1,1,1,'Autre societe','2026-03-26','0.7','999999.00',NULL,NULL,NULL,'validated',NULL,1,NULL)")


def main():
    engine=create_engine('sqlite://');n=0
    def ck(x):
        nonlocal n
        assert x;n+=1
    with engine.begin() as c:
        setup(c)
        def report(login='alice',company=1,scenario=1,period=1,project=1,typ='budget'):return m.report(c,company,login,scenario,period,project,typ)
        tables=(d.ENTRY,d.LINE,'planning.budget_line','operations.contract','operations.invoice','operations.invoice_line','operations.payment_allocation','operations.credit_allocation','sector.project_progress')
        def snap():return tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id')) for t in tables)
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
        before=snap();rep=report();ck(report()==rep and report('reviewer')==rep and snap()==before)
        cost=rep['cost_ledger'];ck(cost['budget_recorded']=='75.00' and cost['actual_recorded']=='80.00' and cost['matched_delta']=='5.00');ck(cost['matched_count']==1 and cost['budget_only_count']==0 and cost['actual_only_count']==0)
        ck(len(rep['contracts'])==2 and rep['contracts'][0]['amount_recorded']=='500.00' and rep['contracts'][1]['amount_recorded'] is None)
        ck(rep['net_invoiced_ht_month']=='80.00' and rep['net_invoiced_ht_to_period_end']=='80.00');ck(rep['payment_allocated_ttc_to_period_end']=='96.00' and rep['open_invoice_ttc_to_period_end']=='0.00')
        ck(rep['contracts'][0]['invoice_rows'][0]['gross_ttc']=='96.00' and len(rep['contracts'][0]['invoice_rows'][0]['allocation_ids'])==1)
        ck(len(rep['progress_records'])==3 and len(rep['contracts'][0]['progress_rows'])==2 and [x['certified_amount'] for x in rep['contracts'][0]['progress_rows']]==['100.00','200.00']);ck(not rep['certified_amount_aggregation_authorized'] and not rep['contract_amount_basis_confirmed'] and not rep['full_cost_price_calculated'] and not rep['production_authorized'])
        ck(rep['excluded']=={'contract_not_validated':1,'contract_after_period':1,'contract_not_purchase':1,'progress_not_validated':1});ck({x['kind'] for x in rep['issues']}=={'missing_contract_amount','progress_without_contract'});ck(rep['sha256']==p.digest({k:v for k,v in rep.items() if k!='sha256'}))
        f=report(typ='forecast');ck(f['cost_ledger']['budget_recorded']=='90.00' and f['cost_ledger']['matched_delta']=='-10.00')
        other=report(project=2);ck(other['cost_ledger']['budget_recorded']=='50.00' and other['cost_ledger']['actual_recorded'] is None and other['cost_ledger']['matched_delta'] is None and other['contracts']==[] and other['net_invoiced_ht_month'] is None)
        for login in ('unknown','inactive','other'):reject(lambda login=login:report(login))
        for kw in [dict(company=2),dict(scenario=2),dict(period=99),dict(project=99),dict(project=True),dict(typ='invalid')]:reject(lambda kw=kw:report(**kw))
        for sql in ["UPDATE operations.contract SET currency_code='EUR' WHERE id=1","UPDATE operations.contract SET reference='M-001' WHERE id=2","UPDATE operations.contract SET amount='100.001' WHERE id=1","UPDATE operations.contract SET end_date='2025-01-01' WHERE id=1","UPDATE operations.contract SET party_id=1 WHERE id=1","UPDATE operations.contract SET validation_status='draft' WHERE id=1","UPDATE operations.invoice SET project_id=2 WHERE id=2","UPDATE operations.invoice_line SET project_id=2 WHERE id=3","UPDATE operations.invoice_line SET gross_amount='97.00' WHERE id=3","UPDATE operations.invoice SET currency_code='EUR' WHERE id=2","UPDATE operations.invoice SET contract_id=99 WHERE id=2","UPDATE operations.invoice SET invoice_date='2026-02-28' WHERE id=2","UPDATE operations.payment_allocation SET invoice_amount='97.00',payment_amount='97.00' WHERE invoice_id=2","UPDATE sector.project_progress SET physical_progress='1.1' WHERE id=1","UPDATE sector.project_progress SET certified_amount='-1.00' WHERE id=1","UPDATE sector.project_progress SET measured_on='2026-04-01' WHERE id=1","UPDATE sector.project_progress SET project_id=2 WHERE id=1","UPDATE sector.project_progress SET contract_id=99 WHERE id=1","UPDATE sector.project_progress SET period_id=99 WHERE id=1"]:reject(sql=sql)
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE operations.payment_allocation SET allocated_on='2026-04-01' WHERE invoice_id=2")
            f=report();ck(f['payment_allocated_ttc_to_period_end']=='0.00' and f['open_invoice_ttc_to_period_end']=='96.00');sp.rollback()
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE operations.invoice SET contract_id=NULL WHERE id=2")
            f=report();ck(len(f['invoices_without_contract'])==1 and f['net_invoiced_ht_month']=='80.00' and f['cost_ledger']==cost);sp.rollback()
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE accounting.journal_line SET project_id=NULL WHERE account_id=5")
            f=report();ck(f['cost_ledger']['actual_recorded'] is None and f['cost_ledger']['company_unassigned_actual']=='80.00');sp.rollback()
        with c.begin_nested() as sp:
            c.exec_driver_sql('UPDATE sector.project_progress SET row_version=2 WHERE id=1')
            ck(report()['source_sha256']!=rep['source_sha256']);sp.rollback()
        with c.begin_nested() as sp:
            # Reserved allocations never reduce the confirmed open amount.
            c.exec_driver_sql("UPDATE operations.payment_allocation SET validation_status='draft' WHERE invoice_id=2")
            f=report();item=f['contracts'][0]['invoice_rows'][0]
            ck(item['reserved_ttc']=='96.00' and item['payment_allocated_ttc']=='0.00' and item['open_ttc']=='96.00');sp.rollback()
        with c.begin_nested() as sp:
            # An independently validated purchase credit note is commercial evidence,
            # not a posting: class 6 remains unchanged until actual ledger posting.
            cols=p.COLS['operations.invoice'].split(',')+['contract_id'];expr=['7' if k=='id' else "'credit_note'" if k=='invoice_kind' else "'AVF-7'" if k=='invoice_number' else '2' if k=='original_invoice_id' else 'NULL' if k=='source_document_id' else k for k in cols]
            c.exec_driver_sql(f"INSERT INTO operations.invoice({','.join(cols)}) SELECT {','.join(expr)} FROM operations.invoice WHERE id=2")
            cols=p.COLS['operations.invoice_line'].split(',');expr=['7' if k=='id' else '7' if k=='invoice_id' else "'20.00'" if k=='net_amount' else "'4.00'" if k=='tax_amount' else "'24.00'" if k=='gross_amount' else k for k in cols]
            c.exec_driver_sql(f"INSERT INTO operations.invoice_line({','.join(cols)}) SELECT {','.join(expr)} FROM operations.invoice_line WHERE id=3")
            f=report();ck(f['net_invoiced_ht_month']=='60.00' and f['cost_ledger']==cost and f['open_invoice_ttc_to_period_end']=='0.00');ck(f['contracts'][0]['invoice_rows'][1]['net_ht']=='-20.00' and f['contracts'][0]['invoice_rows'][1]['payment_allocated_ttc'] is None);sp.rollback()
        from tools.v5_project_cost_view import render
        page=render(c,1,'alice',1,1,1);ck('Suivi financier des projets' in page and '80.00 MAD' in page and '96.00 MAD' in page and 'M-001' in page and 'Decompte 2' in page and 'coût de revient complet' in page)
        ck('<script' not in page and '<form' not in page and 'default-src' in page and rep['sha256'] in page and snap()==before)
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE sector.project_progress SET label='<script>alert(1)</script>' WHERE id=1")
            safe=render(c,1,'alice',1,1,1);ck('<script>' not in safe and '&lt;script&gt;' in safe);sp.rollback()
        if os.getenv('DIAVIFIN_RC03_FIXTURE_HTML'):
            Path(os.environ['DIAVIFIN_RC03_FIXTURE_HTML']).write_text(page,encoding='utf-8')
        ck(report()==rep and snap()==before)
    engine.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        bad=create_engine('sqlite:///'+str(Path(tmp)/'outside.db'))
        with bad.begin() as c:
            try:m.report(c,1,'alice',1,1,1)
            except ValueError:ck(True)
            else:raise AssertionError('Persistent DB accepted')
        bad.dispose()
    print(json.dumps(dict(status='PASS',checks=n,example=rep,production_authorized=False,postgresql_runtime_verified=False),ensure_ascii=False))
if __name__=='__main__':main()

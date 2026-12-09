"""Synthetic normalized FP&A and preservation tests."""
import copy,json,sys,tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import create_engine
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_fpa as m,normalized_commercial_proposals as p
from test_normalized_cost_price_rc031 import setup

def main():
    checks=0
    def ck(value):
        nonlocal checks
        assert value;checks+=1
    e=create_engine('sqlite://')
    with e.begin() as c:
        setup(c)
        c.exec_driver_sql("ALTER TABLE planning.scenario ADD COLUMN scenario_type TEXT DEFAULT 'base'")
        c.exec_driver_sql("UPDATE planning.scenario SET start_date='2026-03-01',end_date='2026-04-30' WHERE id=1")
        c.exec_driver_sql('CREATE TABLE planning.assumption(id INTEGER PRIMARY KEY,company_id INTEGER,scenario_id INTEGER,period_id INTEGER,code TEXT,numeric_value TEXT,unit TEXT,justification TEXT,validation_status TEXT,deleted_at TEXT,row_version INTEGER)')
        opening=dict(OPEN_FIXED='500',OPEN_BFR='100',OPEN_CASH='100',OPEN_DEBT='200',OPEN_EQUITY='500')
        drivers=dict(SALES='1000',CASH_COST='400',DEPR='100',INTEREST='20',TAX_RATE='0.2',END_BFR='150',CAPEX='80',DEBT_DRAW='0',DEBT_REPAY='100',EQUITY_IN='0',DIVIDENDS='50')
        for period,values in [(None,opening),(1,drivers),(2,drivers)]:
            for k,v in values.items():
                c.exec_driver_sql("INSERT INTO planning.assumption(company_id,scenario_id,period_id,code,numeric_value,unit,justification,validation_status,row_version) VALUES(1,1,?,?,?,?, 'Hypothese fictive','validated',1)",(period,'DF_PLAN_'+k,v,'fraction' if k=='TAX_RATE' else 'MAD'))
        for i in (1,2):c.exec_driver_sql("INSERT INTO planning.assumption(company_id,scenario_id,period_id,code,numeric_value,unit,justification,validation_status,row_version) VALUES(1,1,?,?,'200','MAD','Couts fixes fictifs','validated',1)",(i,m.FIXED))
        def prep(login='alice',company=1,sid=1,periods=(1,2)):return m.prepare(c,company,login,sid,periods)
        src=prep();q=dict(source_sha256=src['sha'],favorable=dict(sales_pct='10',cost_pct='-5'),adverse=dict(sales_pct='-20',cost_pct='10'),actual_period_ids=[1],investment=dict(initial_outlay='500',annual_discount_rate='0.10',reference='Investissement fictif externe aux CAPEX futurs',outside_forecast_capex_confirmed=True))
        def report(q=q,login='alice',company=1,sid=1,periods=(1,2)):return m.report(c,company,login,sid,periods,q)
        tables=['planning.scenario','planning.assumption','planning.budget_line','accounting.journal_entry','accounting.journal_line']
        def snapshot():return [c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id').all() for t in tables]
        before=snapshot();r=report();base,fav,adv=r['cases'];x,y=base['periods']
        ck(r==report(login='reviewer'));ck(r==report(periods=(2,1)));ck(snapshot()==before);ck(len(r['assumption_ids'])==29);ck(r['sha256']==p.digest({k:v for k,v in r.items() if k!='sha256'}));ck(x['net']=='384.0000');ck(x['cash']=='304.0000');ck(y['cash_open']==x['cash']);ck(y['cash']=='558.0000');ck(y['debt']=='0.0000');ck(x['fcff']=='370.0000' and y['fcff']=='420.0000');ck(x['break_even_revenue_cash']=='250.00');ck(all(z['gap']=='0.0000' for case in r['cases'] for z in case['periods']));ck(Decimal(fav['summary']['cash_end'])>Decimal(base['summary']['cash_end'])>Decimal(adv['summary']['cash_end']));ck(base['investment']['payback_month_end']==2);ck(Decimal(base['investment']['npv'])>0);ck(Decimal(base['investment']['annual_irr_pct'])>0);ck(len(r['actual_budget_comparisons'])==1);ck(r['actual_budget_comparisons'][0]['period_id']==1);ck(not r['production_authorized']);ck(not r['postgresql_runtime_verified'])
        def reject(fn):
            pre=snapshot()
            try:fn()
            except ValueError:ck(snapshot()==pre)
            else:raise AssertionError('Invalid input accepted')
        for args in [dict(login='unknown'),dict(login='inactive'),dict(login='other'),dict(company=2),dict(sid=99),dict(periods=(1,)),dict(periods=(1,1)),dict(periods=(1,3)),dict(periods=(True,2))]:reject(lambda args=args:report(**args))
        for change in [lambda v:v.update(source_sha256='0'*64),lambda v:v['favorable'].update(sales_pct='-1'),lambda v:v['adverse'].update(cost_pct='-1'),lambda v:v['adverse'].update(sales_pct='-101'),lambda v:v['adverse'].update(sales_pct=0.5),lambda v:v['favorable'].update(cost_pct='NaN'),lambda v:v.update(actual_period_ids=[3]),lambda v:v.update(actual_period_ids=[1,1]),lambda v:v.update(actual_period_ids=None),lambda v:v['investment'].update(initial_outlay='0'),lambda v:v['investment'].update(annual_discount_rate='1.01'),lambda v:v['investment'].update(outside_forecast_capex_confirmed=False),lambda v:v['investment'].update(reference=''),lambda v:v.update(extra=True)]:
            z=copy.deepcopy(q);change(z);reject(lambda:report(z))
        for sql in ["UPDATE planning.assumption SET row_version=2 WHERE id=1","UPDATE planning.assumption SET validation_status='draft' WHERE id=1","UPDATE planning.assumption SET deleted_at='2026-03-01' WHERE id=1","UPDATE planning.assumption SET unit='EUR' WHERE id=1","UPDATE planning.assumption SET justification='' WHERE id=1","UPDATE planning.assumption SET numeric_value='999' WHERE code='DF_FPA_FIXED_CASH_COST'","UPDATE planning.assumption SET code='DF_PLAN_UNKNOWN' WHERE id=1","UPDATE planning.assumption SET numeric_value='NaN' WHERE id=1","UPDATE planning.assumption SET period_id=3 WHERE id=6","INSERT INTO planning.assumption SELECT 100,company_id,scenario_id,period_id,code,numeric_value,unit,justification,validation_status,deleted_at,row_version FROM planning.assumption WHERE id=1","UPDATE planning.scenario SET validation_status='draft' WHERE id=1","UPDATE planning.scenario SET scenario_type='stress' WHERE id=1","UPDATE core.period SET end_date='2026-04-29' WHERE id=2"]:
            with c.begin_nested() as sp:
                c.exec_driver_sql(sql);reject(report);sp.rollback()
        # Stale-source rejection even for an otherwise valid modified hypothesis.
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE planning.assumption SET numeric_value='101' WHERE code='DF_PLAN_OPEN_CASH'")
            new=prep();reject(lambda:report({**q,'source_sha256':new['sha']}));sp.rollback() # unbalanced opening
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE planning.assumption SET numeric_value='500' WHERE code='DF_PLAN_DEBT_REPAY'")
            new=prep();reject(lambda:report({**q,'source_sha256':new['sha']}));sp.rollback()
        with c.begin_nested() as sp:
            c.exec_driver_sql("DELETE FROM planning.assumption WHERE code='DF_FPA_FIXED_CASH_COST'")
            new=prep();z=report({**q,'source_sha256':new['sha'],'investment':None,'actual_period_ids':[]});ck(z['cases'][0]['periods'][0]['break_even_revenue_cash'] is None);ck(z['cases'][0]['investment'] is None and not z['actual_budget_comparisons']);sp.rollback()
        z=m.investment([Decimal('100'),Decimal('-100'),Decimal('100')],Decimal('50'),Decimal('.01'));ck(z['annual_irr_pct'] is None and z['sign_changes']==3)
        z=m.investment([Decimal('10'),Decimal('10')],Decimal('100'),Decimal('.01'));ck(z['payback_month_end'] is None and z['annual_irr_pct'] is not None) # unique negative IRR
        with c.begin_nested() as sp:
            # A negative cash trajectory must not create implicit financing.
            c.exec_driver_sql("UPDATE planning.assumption SET numeric_value='2000' WHERE code='DF_PLAN_CAPEX' AND period_id=2")
            new=prep();z=report({**q,'source_sha256':new['sha']});zz=z['cases'][0]['summary'];ck(Decimal(zz['cash_end'])<0);ck(Decimal(zz['peak_need'])==-Decimal(zz['cash_end']));ck(z['cases'][0]['periods'][1]['gap']=='0.0000');sp.rollback()
        with c.begin_nested() as sp:
            # Cross-year monthly continuity; budget actuals deliberately excluded.
            c.exec_driver_sql("INSERT INTO core.fiscal_year(id,company_id,start_date,end_date,closed) VALUES(2,1,'2027-01-01','2027-12-31',0)")
            c.exec_driver_sql("UPDATE core.period SET start_date='2026-12-01',end_date='2026-12-31' WHERE id=1")
            c.exec_driver_sql("UPDATE core.period SET fiscal_year_id=2,start_date='2027-01-01',end_date='2027-01-31' WHERE id=2")
            c.exec_driver_sql("UPDATE planning.scenario SET start_date='2026-12-01',end_date='2027-01-31' WHERE id=1")
            new=prep();z=report({**q,'source_sha256':new['sha'],'actual_period_ids':[]});ck(z['cases'][0]['periods'][1]['start']=='2027-01-01');ck(z['cases'][0]['periods'][1]['cash_open']==z['cases'][0]['periods'][0]['cash']);sp.rollback()
        ck(snapshot()==before and report()==r)
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        e=create_engine('sqlite:///'+str(Path(tmp)/'bad.db'))
        with e.begin() as c:
            try:m.prepare(c,1,'alice',1,[1])
            except ValueError:ck(True)
            else:raise AssertionError('Persistent DB accepted')
        e.dispose()
    print(json.dumps(dict(status='PASS',checks=checks,example=r,production_authorized=False,postgresql_runtime_verified=False),ensure_ascii=False))
if __name__=='__main__':main()

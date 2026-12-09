"""RC05.3: synthetic annual workpapers + following-year forecast in one review."""
from copy import deepcopy
from pathlib import Path
import json,sys,tempfile
from decimal import Decimal
from sqlalchemy import create_engine
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_finance_chain as m, normalized_financial_package as a, normalized_fpa as fpa
from backend import normalized_statements as st
from test_normalized_cost_price_rc031 import setup
from test_normalized_etic_v5alpha import make_fixture
from test_normalized_funding_v5alpha import fixture


def example():
    scope,_=fixture();eq,raw=make_fixture();prior,prior_raw=fixture(2024)
    cap=next(z for z in raw['annual']['result']['plan']['source']['ledger']['ledger'] if z['account_code']=='2351' and z['debit']!='0.00')
    req={'funding':{'current':scope,'previous':prior,'funding':{'comparability_evidence':'Synthetic comparable classifications, independent years', 'completeness_evidence':'Synthetic partial documented flows','flows':[{'line_id':cap['line_id'],'category':'fixed_acquisition','evidence_ref':'Synthetic acquisition'}]}},'etic':eq}
    sources={'current':raw,'previous':prior_raw};bundle=a.build(req,sources)
    return req,sources,bundle


def forecast_setup(c,opening):
    setup(c)
    # Retain prior fixture ledger, but use distinct Jan/Feb periods for forecast.
    c.exec_driver_sql("ALTER TABLE planning.scenario ADD COLUMN scenario_type TEXT DEFAULT 'base'")
    c.exec_driver_sql("UPDATE planning.scenario SET start_date='2026-01-01',end_date='2026-02-28' WHERE id=1")
    c.exec_driver_sql("INSERT INTO core.period(id,company_id,fiscal_year_id,start_date,end_date,closed,period_type) VALUES(11,1,1,'2026-01-01','2026-01-31',0,'month'),(12,1,1,'2026-02-01','2026-02-28',0,'month')")
    c.exec_driver_sql('CREATE TABLE planning.assumption(id INTEGER PRIMARY KEY,company_id INTEGER,scenario_id INTEGER,period_id INTEGER,code TEXT,numeric_value TEXT,unit TEXT,justification TEXT,validation_status TEXT,deleted_at TEXT,row_version INTEGER)')
    drivers=dict(SALES='10000',CASH_COST='4000',DEPR='1000',INTEREST='0',TAX_RATE='0.2',END_BFR='5500',CAPEX='800',DEBT_DRAW='0',DEBT_REPAY='0',EQUITY_IN='0',DIVIDENDS='0')
    for period,values in [(None,opening),(11,drivers),(12,drivers)]:
        for k,v in values.items():c.exec_driver_sql("INSERT INTO planning.assumption(company_id,scenario_id,period_id,code,numeric_value,unit,justification,validation_status,row_version) VALUES(1,1,?,?,?,?, 'Synthetic reviewed hypothesis','validated',1)",(period,'DF_PLAN_'+k,v,'fraction' if k=='TAX_RATE' else 'MAD'))
    for pid in (11,12):c.exec_driver_sql("INSERT INTO planning.assumption(company_id,scenario_id,period_id,code,numeric_value,unit,justification,validation_status,row_version) VALUES(1,1,?,?,'2000','MAD','Synthetic fixed costs','validated',1)",(pid,fpa.FIXED))


def main():
    labels=[]
    def ck(ok,label):
        assert ok,label;labels.append(label)
    req,sources,bundle=example();opening=m.opening_bridge(bundle['reports']['statements']);e=create_engine('sqlite://')
    with e.begin() as c:
        forecast_setup(c,opening)
        def fq():return dict(source_sha256=fpa.prepare(c,1,'alice',1,[11,12])['sha'],favorable=dict(sales_pct='10',cost_pct='-5'),adverse=dict(sales_pct='-20',cost_pct='10'),actual_period_ids=[],investment=None)
        q=fq();args=dict(request=req,sources=sources,bundle=bundle,forecast_request=q)
        def run(login='alice',company=1,sid=1,periods=(11,12),**kwargs):return m.build(c,company,login,sid,periods,**(args|kwargs))
        tables=('planning.assumption','planning.scenario','accounting.journal_entry','accounting.journal_line','planning.budget_line')
        def snap():return [c.exec_driver_sql('SELECT * FROM '+t+' ORDER BY id').all() for t in tables]
        before=snap();r=run();i=r['historical_indicators'];h=r['annual_reports'];base,fav,adv=r['forecast']['cases']
        ck(snap()==before,'Read only');ck(r==run('reviewer'),'Reviewer parity');ck(r==run(periods=(12,11)),'Period ordering');ck(r==run(),'Deterministic replay');ck(m.verify(r,c,1,'alice',1,[11,12],**args),'Full replay');ck(r['sha256']==st.digest({k:v for k,v in r.items() if k!='sha256'}),'Digest')
        ck(r['annual_source_sha256']==h['statements']['source_sha256']==h['caf']['source_sha256']==h['etic']['source_sha256'],'Same annual snapshot')
        ck(r['ledger_control']['entries']==13 and r['ledger_control']['lines']==26,'Ledger entries and lines')
        ck(r['ledger_control']['totals']['movement_debit']==r['ledger_control']['totals']['movement_credit'],'Journal balance')
        ck(h['statements']['bilan']['total_assets']==h['statements']['bilan']['total_liabilities']=='159000.00','Balance sheet')
        ck(i['sales']=='80000.00' and i['net_result']=='34000.00','CPC');ck(i['ebe']=='45000.00','ESG');ck(h['caf']['caf']=='39000.00','CAF');ck(h['caf']['autofinancement']=='39000.00','Autofinancement');ck(h['funding'] is not None and h['funding']['unexplained_difference']!='0.00','Funding residual retained')
        ck(i['FRNG']=='109000.00' and i['BFR']=='5000.00' and i['TN']=='104000.00','Financial masses');ck(i['net_margin_pct']=='42.50' and i['ebe_margin_pct']=='56.25','Margins');ck(i['current_ratio']=='5.36' and i['quick_ratio']=='5.36','Liquidity');ck(i['financial_expenses_coverage']=='20.00','Financial expenses coverage');ck(i['debt_equity_pct']=='0.00','Debt ratio');ck(r['comparison']['sales']['difference']=='0.00','Comparative amount');ck(r['comparison']['sales']['variation_pct']=='0.00','Comparative percent');ck(r['continuity']['differences'] and 'OPENING_CONTINUITY_REVIEW' in r['diagnostic_flags'],'Independent years not silently continuous')
        ck(r['forecast_opening']['values']==opening,'Exact opening mapping');ck(base['periods'][0]['cash_open']=='104000.0000','Cash opening');ck(base['periods'][0]['net']=='4000.0000','Forecast net');ck(base['summary']['cash_end']=='111900.0000','Forecast closing cash');ck(Decimal(fav['summary']['cash_end'])>Decimal(base['summary']['cash_end'])>Decimal(adv['summary']['cash_end']),'Scenario sensitivity');ck(all(p['gap']=='0.0000' for case in r['forecast']['cases'] for p in case['periods']),'Forecast balances');ck(r['forecast']['actual_budget_comparisons']==[],'No inferred actuals');ck(not r['production_authorized'] and not r['published'] and not r['postgresql_runtime_verified'],'No go');ck(m.ratio(100,0) is None and m.ratio(100,-1) is None,'Invalid ratio denominators')
        def reject(fn,label):
            old=snap()
            try:fn()
            except (ValueError,TypeError,KeyError,ArithmeticError):ck(snap()==old,label);return
            raise AssertionError('Unexpected acceptance: '+label)
        for login in ('unknown','inactive','other'):reject(lambda:run(login=login),'Denied '+login)
        reject(lambda:run(company=2),'Wrong company');reject(lambda:run(sid=999),'Unknown scenario');reject(lambda:run(periods=(11,)),'Incomplete periods');reject(lambda:run(periods=(11,11)),'Duplicate period')
        bad=deepcopy(bundle);bad['reports']['caf']['caf']='1.00';reject(lambda:run(bundle=bad),'Changed annual report');bad['package_sha256']=a.seal(bad);reject(lambda:run(bundle=bad),'Re-signed annual report')
        bad=deepcopy(sources);bad['current']['annual']['company_id']=2;reject(lambda:run(sources=bad),'Changed annual company')
        bad=deepcopy(req);bad['etic']['company_id']=2;reject(lambda:run(request=bad),'Cross-company annual request')
        reject(lambda:run(forecast_request={**q,'source_sha256':'0'*64}),'Stale forecast hash')
        for code in ('OPEN_CASH','OPEN_FIXED','OPEN_BFR','OPEN_DEBT','OPEN_EQUITY'):
            with c.begin_nested() as sp:
                c.exec_driver_sql("UPDATE planning.assumption SET numeric_value=CAST(numeric_value AS INTEGER)+1 WHERE code=?",('DF_PLAN_'+code,));reject(lambda:run(forecast_request=fq()),'Opening mismatch '+code);sp.rollback()
        # Balanced but wrong opening cannot pass, even with freshly prepared source.
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE planning.assumption SET numeric_value=CAST(numeric_value AS INTEGER)+1 WHERE code IN ('DF_PLAN_OPEN_CASH','DF_PLAN_OPEN_EQUITY')")
            reject(lambda:run(forecast_request=fq()),'Balanced mismatched opening');sp.rollback()
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE core.period SET start_date='2026-05-01',end_date='2026-05-31' WHERE id=11")
            c.exec_driver_sql("UPDATE core.period SET start_date='2026-06-01',end_date='2026-06-30' WHERE id=12")
            c.exec_driver_sql("UPDATE core.period SET start_date='2026-07-01',end_date='2026-07-31' WHERE id=3")
            c.exec_driver_sql("UPDATE planning.scenario SET start_date='2026-05-01',end_date='2026-06-30' WHERE id=1")
            reject(lambda:run(forecast_request=fq()),'Forecast gap after cutoff');sp.rollback()
        for k in ('STABLE_OTHER','CASH_L'):
            altered=deepcopy(h['statements']);altered['buckets'][k]='1.00';reject(lambda:m.opening_bridge(altered),'Unsupported opening '+k)
        bad=deepcopy(r);bad['historical_indicators']['TN']='0.00';reject(lambda:m.verify(bad,c,1,'alice',1,[11,12],**args),'Modified report');bad['sha256']=st.digest({k:v for k,v in bad.items() if k!='sha256'});reject(lambda:m.verify(bad,c,1,'alice',1,[11,12],**args),'Re-signed report')
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE planning.assumption SET numeric_value='11000' WHERE code='DF_PLAN_SALES' AND period_id=11")
            reject(lambda:m.verify(r,c,1,'alice',1,[11,12],**args),'Changed assumptions stale');ck(run(forecast_request=fq())['sha256']!=r['sha256'],'New forecast digest');sp.rollback()
        single_req={'funding':{'current':req['funding']['current']},'etic':req['etic']};single_src={'current':sources['current']};single=a.build(single_req,single_src)
        z=run(request=single_req,sources=single_src,bundle=single)
        ck(z['continuity'] is None and z['comparison'] is None and z['annual_reports']['funding'] is None,'No comparative year: null')
        second=a.build(req,sources,bundle)
        reject(lambda:run(bundle=second),'Revision needs predecessor')
        z=run(bundle=second,parent=bundle);ck(z['annual_package_sha256']==second['package_sha256'],'Revision lineage replay')
        ck(snap()==before and run()==r,'Final unchanged database')
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        bad_db=create_engine('sqlite:///'+str(Path(tmp)/'persistent.db'))
        with bad_db.begin() as c:
            try:m.build(c,1,'alice',1,[11,12],**args)
            except ValueError:ck(True,'Persistent database refused')
            else:raise AssertionError('Persistent database accepted')
        bad_db.dispose()
    print(json.dumps({'status':'PASS','checks':len(labels),'check_labels':labels,'example':r},ensure_ascii=False))

if __name__=='__main__':main()

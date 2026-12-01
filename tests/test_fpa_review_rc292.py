"""Synthetic end-to-end FP&A recipe; no production data."""
import copy,csv,io,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate,add_year
from tests.test_records import row
from tests.test_business_integration_rc7 import H,grant
from backend import fpa_review as f, collaboration as c

def prepare(a,url):
    s=a.get(url).json();rows=s['state']['rows'];
    def rr(i,v,y='fy'):return row(i,v,'co',y)
    rows['planning.scenario']=[rr('bp',{'code':'BP','label':'Scénario fictif','revision':1,'scenario_type':'base','start_date':'2026-01-01','end_date':'2026-12-31'})]
    opening={'OPEN_FIXED':'500','OPEN_BFR':'100','OPEN_CASH':'100','OPEN_DEBT':'200','OPEN_EQUITY':'500'}
    drivers={'SALES':'1000','CASH_COST':'400','DEPR':'100','INTEREST':'20','TAX_RATE':'0.2','END_BFR':'150','CAPEX':'80','DEBT_DRAW':'0','DEBT_REPAY':'100','EQUITY_IN':'0','DIVIDENDS':'50'}
    rows['planning.assumption']=[rr('a-'+k,{'scenario_id':'bp','period_id':'','code':'DF_PLAN_'+k,'label':k,'numeric_value':v,'unit':'MAD','justification':'Fictif'}) for k,v in opening.items()]+[rr('a-'+k,{'scenario_id':'bp','period_id':'period','code':'DF_PLAN_'+k,'label':k,'numeric_value':v,'unit':'fraction' if k=='TAX_RATE' else 'MAD','justification':'Fictif'}) for k,v in drivers.items()]
    rows['planning.budget_line']=[rr('budget-sales',{'scenario_id':'bp','period_id':'period','account_id':'sales','plan_type':'budget','amount':'-900','currency_code':'MAD','fx_rate_to_base':'1'}),rr('budget-personnel',{'scenario_id':'bp','period_id':'period','account_id':'personnel','plan_type':'budget','amount':'500','currency_code':'MAD','fx_rate_to_base':'1'})]
    a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status()
    return dict(revision=a.get(url).json()['revision'],scenario_id='bp',period_ids=['period'],favorable={'sales_pct':'10','cost_pct':'-5'},adverse={'sales_pct':'-20','cost_pct':'10'})

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm=fixture(td);a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/fpa-review'
    rec=generate(a,e,url);prior=generate(a,e,url,add_year(a,url,2025,'2025-12-31',800,300));q={**prepare(a,url),'actual_receipt_id':rec}
    def post(data,expected=200,client=v,path='/report'):
        r=client.post(base+path,headers=H,json=data);assert r.status_code==expected,(r.status_code,r.text[:1000]);return r
    assert o.get(base).status_code==404 and v.get(base).json()['scenarios'][0]['id']=='bp'
    d=post(q).json();assert a.get(url).json()['revision']==q['revision'] and len(d['sources'])==16
    cases={r['case']:r for r in d['cases']};p=cases['base']['periods'][0]
    assert p['net']=='384.0000' and p['cfo']=='434.0000' and p['cash']=='304.0000' and p['fixed']=='480.0000' and p['debt']=='100.0000' and p['equity']=='834.0000' and p['gap']=='0.0000',p
    assert cases['favorable']['periods'][0]['sales']=='1100.0000' and cases['adverse']['periods'][0]['sales']=='800.0000' and cases['adverse']['periods'][0]['cash_cost']=='440.0000'
    assert Decimal(cases['favorable']['summary']['cash_end'])>Decimal(cases['base']['summary']['cash_end'])>Decimal(cases['adverse']['summary']['cash_end'])
    r={r['account_id']:r for r in d['variance']['rows']};assert r['sales']['actual']=='-1000.0000' and r['sales']['delta']=='-100.0000' and r['personnel']['delta']=='-100.0000' and r['cash']['budget'] is None and r['cash']['delta'] is None
    for view,n in [('forecast',3),('variance',4)]:
        x=post({**q,'digest':d['digest'],'view':view},path='/export');rows=list(csv.DictReader(io.StringIO(x.text.lstrip('\ufeff')),delimiter=';'));assert len(rows)==n and all(r['digest']==d['digest'] for r in rows)
    post({**q,'digest':'0'*64,'view':'forecast'},409,path='/export');post({**q,'actual_receipt_id':prior},422);post({**q,'period_ids':['period','period']},422);post({**q,'favorable':{'sales_pct':'-1','cost_pct':'0'}},422);post({**q,'adverse':{'sales_pct':'-101','cost_pct':'0'}},422);post(q,404,client=o)
    state=a.get(url).json()['state'];bad=copy.deepcopy(state);bad['rows']['planning.assumption'].pop();
    from fastapi import HTTPException
    try:f.report(bad,'co',f.Request(**q));assert False
    except HTTPException as ex:assert ex.status_code==422
    # Multi-period roll-forward, negative liquidity, and no debt below zero.
    recs,s,currency,opening,periods,proof=f.context(state,'co',f.Request(**q));a0,b0,p0,x=periods[0]
    v2={**x,'SALES':Decimal('0'),'CASH_COST':Decimal('200'),'DEPR':Decimal('0'),'DEBT_REPAY':Decimal('0'),'CAPEX':Decimal('300'),'DIVIDENDS':Decimal('0')}
    two=f.run(opening,[periods[0],(a0,b0,{**p0,'id':'p2'},v2)],('base',Decimal(0),Decimal(0)));assert two['periods'][1]['cash_open']==p['cash'] and Decimal(two['summary']['peak_need'])>0
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403;post(q,403,client=e)
    t=a.get(url).json();t['state']['rows']['planning.assumption'][0]['values']['justification']='Modifiée';a.put(url,headers=H,json={'revision':t['revision'],'state':t['state']}).raise_for_status();post(q,409);post({**q,'digest':d['digest'],'view':'forecast'},409,path='/export')
    # Create an independent two-year scenario with a new horizon, no modification of existing scenario identity.
    t=a.get(url).json();rows=t['state']['rows'];rows['core.fiscal_year'].append(row('fy27',{'label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co',''));rows['core.period'].append(row('p27',{'fiscal_year_id':'fy27','period_type':'year','label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co','fy27'));rows['planning.scenario'].append(row('bp2',{'code':'BP2','label':'Deux exercices','revision':1,'scenario_type':'base','start_date':'2026-01-01','end_date':'2027-12-31'},'co','fy'))
    original=copy.deepcopy(rows['planning.assumption']);
    for r in original:
        r['id']='multi-'+r['id'];r['values']['scenario_id']='bp2';rows['planning.assumption'].append(r)
        if r['values']['period_id']:
            r2=copy.deepcopy(r);r2['id']+='-27';r2['year']='fy27';r2['values']['period_id']='p27';r2['values']['numeric_value']=str(v2[r2['values']['code'][len(f.pc.PREFIX):]]);rows['planning.assumption'].append(r2)
    a.put(url,headers=H,json={'revision':t['revision'],'state':t['state']}).raise_for_status();m=dict(revision=a.get(url).json()['revision'],scenario_id='bp2',period_ids=['p27','period']);res=post(m).json();assert len(res['cases'][0]['periods'])==2 and res['cases'][0]['periods'][1]['cash_open']==p['cash'] and res['cases'][0]['summary']['peak_need']==two['summary']['peak_need'];post({**m,'period_ids':['p27']},422)
    x=post({**m,'digest':res['digest'],'view':'forecast'},path='/export');r=list(csv.DictReader(io.StringIO(x.text.lstrip('\ufeff')),delimiter=';'));assert len(r)==2 and len(r[1]['assumption_ids'].split('|'))==27
    print('PASS RC29.2: scenario and stress, exact roll-forward, negative liquidity, signed budget actual, nulls, receipts, revision and export, permissions.')
from decimal import Decimal
if __name__=='__main__':main()

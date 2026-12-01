"""DCF independent server control on synthetic stored models."""
import copy,csv,io,sys,tempfile
from decimal import Decimal
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup as fixture,H,grant
from tests.test_records import row
from backend import valuation_review as vr
from fastapi import HTTPException

def setup(td):
    db,ids,cl,wid,url,adm,_=fixture(td);a=cl['admin'];s=a.get(url).json();rows=s['state']['rows']
    model={'code':'DCF-TEST','period_id':'period','method':'dcf','version_no':1,'valuation_date':'2026-12-31','risk_free_rate':'0.03','beta':'1','equity_risk_premium':'0.06','specific_risk_premium':'0.01','cost_of_debt':'0.05','effective_tax_rate':'0.2','equity_weight':'0.75','debt_weight':'0.25','terminal_method':'gordon','terminal_growth_rate':'0.02','net_debt':'100','non_operating_assets':'20','notes':'Hypotheses fictives, aucun benchmark.'}
    rows['valuation.model']=[row('dcf',model,'co','fy')]
    rows['valuation.cash_flow']=[row('cf'+str(i),{'model_id':'dcf','flow_type':'fcff','flow_date':f'{2026+i}-12-31','amount':str(100+i*20),'currency_code':'MAD','fx_rate_to_base':'1','source_reference':'BP fictif '+str(i)},'co','fy') for i in (1,2,3)]
    r=a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']});assert r.status_code==200,r.text[:1000]
    return db,ids,cl,wid,url,adm,a.get(url).json()

def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,cl,wid,url,adm,s=setup(td);a,v,e,o=[cl[n] for n in ('admin','viewer','editor','outside')];path=url+'/valuation-review';q={'revision':s['revision'],'model_id':'dcf','rate_step_pct':'1','growth_step_pct':'1'}
        def post(action,body,client=v,status=200):
            r=client.post(path+'/'+action,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text[:1200]);return r
        assert [x['id'] for x in v.get(path).json()['models']]==['dcf'];assert o.get(path).status_code==404
        d=post('report',q).json();assert d['rate_pct']=='8.5000' and d['rate_detail']['mode']=='wacc';assert d['rate_detail']['cost_of_equity']=='0.1000' and d['rate_detail']['cost_of_debt_after_tax']=='0.0400';assert len(d['sensitivity'])==9 and len(d['flows'])==3
        r=0.085;g=0.02;pv=sum(x/(1+r)**t for x,t in [(120,365/365),(140,731/365),(160,1096/365)]);tv=160*(1+g)/(r-g);ev=pv+tv/(1+r)**(1096/365);assert abs(float(d['base']['enterprise_value'])-ev)<0.00006 and abs(float(d['base']['equity_value'])-(ev-80))<0.00006
        assert d['sensitivity'][4]['enterprise_value']==d['base']['enterprise_value'];assert Decimal(d['sensitivity'][0]['enterprise_value'])>Decimal(d['base']['enterprise_value']);assert not d['published'] and not d['evidence_independently_verified'];assert a.get(url).json()['revision']==s['revision']
        assert post('export',{**q,'expected_digest':d['digest'],'dataset':'json'}).json()==d
        rows=list(csv.DictReader(io.StringIO(post('export',{**q,'expected_digest':d['digest']}).text.lstrip('\ufeff')),delimiter=';'));assert len([x for x in rows if x['kind']=='sensitivity'])==9 and all(x['digest']==d['digest'] for x in rows)
        stress=post('report',{**q,'growth_step_pct':'8'}).json();assert any(x['reason'] and x['equity_value'] is None for x in stress['sensitivity'])
        for body in ({**q,'rate_step_pct':'0'},{**q,'growth_step_pct':'0'},{**q,'rate_step_pct':'21'},{**q,'rate_step_pct':1}):post('report',body,status=422)
        post('report',q,client=o,status=404);post('report',{**q,'revision':q['revision']-1},status=409);post('export',{**q,'expected_digest':'a'*64},status=409);post('export',{**q,'rate_step_pct':'2','expected_digest':d['digest']},status=409)
        def invalid(mut):
            bad=copy.deepcopy(s['state']);mut(bad['rows'])
            try:vr.report(bad,'co',vr.Request(**q))
            except HTTPException as ex:assert ex.status_code in (404,422)
            else:raise AssertionError('Mutation should fail')
        for mut in [lambda x:x['valuation.model'][0]['values'].update(debt_weight='0.2'),lambda x:x['valuation.model'][0]['values'].update(terminal_growth_rate='0.085'),lambda x:x['valuation.model'][0]['values'].pop('net_debt'),lambda x:x['valuation.cash_flow'][0]['values'].update(currency_code='EUR'),lambda x:x['valuation.cash_flow'][0]['values'].update(source_reference=''),lambda x:x['valuation.cash_flow'][0]['values'].update(flow_date='2027-06-30'),lambda x:x['valuation.cash_flow'][0]['values'].update(flow_type='fcfe'),lambda x:x['valuation.model'][0]['values'].update(valuation_date='2025-12-31'),lambda x:x['valuation.cash_flow'][0].update(company='other')]:invalid(mut)
        # Explicit and absent terminal methods are separate, growth step must be zero.
        plain=copy.deepcopy(s['state']);m=plain['rows']['valuation.model'][0]['values'];m.update(terminal_method='none',discount_rate='0.085');qp=vr.Request(**{**q,'growth_step_pct':'0'});none=vr.report(plain,'co',qp);assert none['base']['terminal_value']=='0.0000' and len(none['sensitivity'])==3
        m['terminal_method']='explicit';plain['rows']['valuation.cash_flow'].append(row('term',{'model_id':'dcf','flow_type':'terminal','flow_date':'2029-12-31','amount':'300','currency_code':'MAD','fx_rate_to_base':'1','source_reference':'terminal fictif'},'co','fy'));explicit=vr.report(plain,'co',qp);assert explicit['base']['terminal_value']=='300.0000' and explicit['base']['pv_terminal']!='300.0000';assert explicit['rate_detail']['mode']=='explicit'
        grant(a,adm,ids['editor']);post('report',{**q,'revision':a.get(url).json()['revision']},client=e,status=403)
    print('PASS RC32.4D: stored DCF, WACC and ACT/365, enterprise/equity bridge, 3x3 sensitivity, invalid cells, explicit/no terminal, nine inconsistent copies, exports, revision/access, no write.')
if __name__=='__main__':main()

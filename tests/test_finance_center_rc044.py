"""Synthetic recipe for the RC04.4 read-only finance cockpit."""
import sys,tempfile,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate,add_year
from tests.test_fpa_review_rc292 import prepare
from tests.test_business_integration_rc7 import H,grant
from tests.test_records import row
from fastapi.testclient import TestClient
from backend.server import app


def setup(td):
    db,ids,cl,wid,url,adm=fixture(td);a,e=cl['admin'],cl['editor']
    cur=generate(a,e,url);prior=generate(a,e,url,add_year(a,url,2025,'2025-12-31',800,300));prepare(a,url)
    s=a.get(url).json();rows=s['state']['rows']
    model={'code':'DCF-TEST','period_id':'period','method':'dcf','version_no':1,'valuation_date':'2026-12-31','discount_rate':'0.085','terminal_method':'gordon','terminal_growth_rate':'0.02','net_debt':'100','non_operating_assets':'20','notes':'Hypotheses fictives.'}
    rows['valuation.model']=[row('dcf',model,'co','fy')]
    rows['valuation.cash_flow']=[row('cf'+str(i),{'model_id':'dcf','flow_type':'fcff','flow_date':f'{2026+i}-12-31','amount':str(100+i*20),'currency_code':'MAD','fx_rate_to_base':'1','source_reference':'BP fictif '+str(i)},'co','fy') for i in (1,2,3)]
    a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status()
    return ids,cl,wid,url,adm,cur,prior,a.get(url).json()['revision']


def main():
 with tempfile.TemporaryDirectory() as td:
    ids,cl,wid,url,adm,cur,prior,rev=setup(td);a,e,v,o=[cl[k] for k in ('admin','editor','viewer','outside')];anon=TestClient(app);api=url+'/finance-center';page='/workspace/'+wid+'/finance-center';checks=[]
    def check(name,ok):assert ok,name;checks.append(name)
    def get(params=None,client=v,expected=200):
        r=client.get(api,params=params);assert r.status_code==expected,(r.status_code,r.text[:800]);return r
    def post(suffix,q,client=v,expected=200,headers=H):
        r=client.post(api+'/'+suffix,json=q,headers=headers);assert r.status_code==expected,(suffix,r.status_code,r.text[:1000]);return r
    for client,code,name in [(anon,401,'anonymous'),(o,404,'outsider')]:
        check(name+' API',get(client=client,expected=code).status_code==code)
        check(name+' page',client.get(page).status_code==code)
    check('authenticated page',v.get(page).status_code==200)
    check('portal and form links',page in e.get('/collaboration').text or 'finance-center' in e.get('/collaboration').text)
    check('form center link','finance-center' in e.get('/workspace/'+wid+'/form-center').text)
    r=get();d=r.json();check('no store',r.headers['cache-control']=='no-store');check('explicit calculation',d['actual'] is None and d['revision']==rev)
    check('role and source options',d['role']=='viewer' and {x['id'] for x in d['receipts']}=={cur,prior} and {x['id'] for x in d['models']}=={'dcf'} and {x['id'] for x in d['scenarios']}=={'bp'})
    check('all registered windows',len(d['windows'])==11 and all('/workspace/{workspace_id}/'+w['path'] in {r.path for r in app.routes} for w in d['windows']))
    check('no normalized / production claims',not any(d[k] for k in ('production_authorized','financial_statements_certified','normalized_v5_connected','physical_postgresql_verified')))
    check('registers distinct',len(d['registers'])==12 and next(x for x in d['registers'] if x['form']=='planning.assumption')['count']==16)
    q={'receipt_id':cur,'previous_id':prior,'revision':rev}
    get({'receipt_id':cur},expected=422);check('revision mandatory',True);get({'previous_id':prior},expected=422);check('current mandatory',True);get({**q,'revision':rev-1},expected=409);check('stale revision rejected',True);get({**q,'receipt_id':'missing'},expected=404);check('unknown receipt rejected',True)
    actual=get(q).json()['actual'];old=v.get(url+'/financial-analysis/report',params={'receipt_id':cur,'previous_id':prior}).json()
    check('exact same legacy calculations',actual['digest']==old['digest'] and actual['rows']==[r for r in old['rows'] if not r['group'].startswith('Verticale')])
    m={r['code']:r for r in actual['rows']};check('CA and growth',m['CA']['value']=='1000.0000' and m['CA']['previous']=='800.0000' and m['CA']['growth_pct']=='25.0000');check('EBE and TN',m['EBE']['value']=='600.0000' and m['TN']['value']=='800.0000');check('undefined ratios stay null',m['LIQ_GENERALE']['value'] is None and m['LIQ_GENERALE']['reason']);check('source non certified',not actual['source']['source_approved'] and actual['comparison']['eligible']);check('unavailable ratios listed',{'CAF','DSCR','ROIC','DELAIS'}=={x['code'] for x in actual['unavailable']})
    check('incompatible comparison',not get({**q,'previous_id':cur}).json()['actual']['comparison']['eligible'])
    f={'revision':rev,'scenario_id':'bp','period_ids':['period'],'favorable':{'sales_pct':'10','cost_pct':'-5'},'adverse':{'sales_pct':'-20','cost_pct':'10'}}
    r=post('forecast',f);forecast=r.json()['forecast'];legacy=v.post(url+'/fpa-review/report',headers=H,json=f).json();check('forecast no store',r.headers['cache-control']=='no-store');check('FP&A parity',forecast['digest']==legacy['digest'] and [x['summary'] for x in forecast['cases']]==[x['summary'] for x in legacy['cases']]);cases={x['case']:x['summary'] for x in forecast['cases']};check('forecast exact central result',cases['base']['net']=='384.0000' and cases['base']['cash_end']=='304.0000');check('three explicit cases',len(cases)==3)
    post('forecast',{**f,'period_ids':['period','period']},expected=422);check('bad forecast periods rejected',True);post('forecast',{**f,'revision':rev-1},expected=409);check('stale forecast rejected',True);post('forecast',f,headers={},expected=403);check('forecast request guard',True)
    vq={'revision':rev,'model_id':'dcf','rate_step_pct':'1','growth_step_pct':'1'};r=post('valuation',vq);dcf=r.json()['valuation'];legacy=v.post(url+'/valuation-review/report',headers=H,json=vq).json();check('DCF no store',r.headers['cache-control']=='no-store');check('DCF parity',dcf['digest']==legacy['digest'] and dcf['base']==legacy['base'] and dcf['sensitivity']==legacy['sensitivity']);check('DCF sensitivity',len(dcf['sensitivity'])==9 and dcf['rate_pct']=='8.5000' and not dcf['published']);post('valuation',{**vq,'growth_step_pct':'0'},expected=422);check('invalid DCF rejected',True);post('valuation',{**vq,'revision':rev-1},expected=409);check('stale DCF rejected',True);post('valuation',vq,headers={},expected=403);check('DCF request guard',True)
    for suffix,payload in [('forecast',f),('valuation',vq)]:post(suffix,payload,client=o,expected=404);check('outsider '+suffix,True)
    check('workspace revision unchanged',a.get(url).json()['revision']==rev)
    grant(a,adm,ids['editor']);get(client=e,expected=403);check('filtered API rejected',True);check('filtered page rejected',e.get(page).status_code==403);post('forecast',f,client=e,expected=403);check('filtered forecast rejected',True);post('valuation',vq,client=e,expected=403);check('filtered DCF rejected',True)
    print(f'PASS RC04.4 API: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

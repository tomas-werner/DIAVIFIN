"""Local synthetic API recipe; existing ledger, commerce, trace and financial engines."""
import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c,integration_center as ic,management_center as mc
from tests.test_unified_projection_rc312 import setup
from tests.test_analytic_budget_rc321e import fixture
from tests.test_finance_center_rc044 import setup as finance_fixture
from tests.test_business_integration_rc7 import grant,H


def main():
 checks=[]
 def ck(name,ok):assert ok,name;checks.append(name)
 def get(client,path,params=None,code=200):
    r=client.get(path,params=params);assert r.status_code==code,(path,r.status_code,r.text[:1200]);return r.json() if code==200 else None
 with tempfile.TemporaryDirectory() as td:
    a,e,o,wid,url,_=setup(td,analytic=True);q,*_=fixture(a,e,url);api=url+'/integration-center';page='/workspace/'+wid+'/integration-center';anon=TestClient(app)
    for client,code in [(anon,401),(o,404)]:
        get(client,api,code=code);ck('API denied '+str(code),True);ck('page denied '+str(code),client.get(page).status_code==code)
    d=get(e,api);ck('no implicit review',d['review'] is None and d['digest'] is None);ck('all routes registered',all('/workspace/{workspace_id}/'+w['path'] in {r.path for r in app.routes} for w in d['windows']));ck('blockers explicit',len(d['blockers'])==5 and not any(d[k] for k in ic.FLAGS));ck('no cache',e.get(api).headers['cache-control']=='no-store' and e.get(page).headers['cache-control']=='no-store');ck('no mutation',e.post(api,headers=H,json={}).status_code==405)
    ck('catalogue navigation',any(x['id']=='integration-center' for x in get(e,url+'/workbench')['windows']));ck('portal navigation','/integration-center' in e.get('/collaboration').text)
    for p in ['accounting-center','commercial-center','management-center','finance-center','form-center']:ck('return navigation '+p,'/integration-center' in e.get('/workspace/'+wid+'/'+p).text)
    for params,status in [({'year_id':'fy'},422),({'scenario_id':'budget26','revision':q['revision']},422),({'year_id':'unknown','revision':q['revision']},422),({'year_id':'fy','revision':q['revision']-1},409),({'year_id':'fy','revision':q['revision'],'scenario_id':'budget26'},422),({'year_id':'fy','revision':q['revision'],'receipt_id':'missing'},404),({'year_id':'fy',**q,'budget_scope':'approved'},422)]:
        get(e,api,params,status);ck('invalid request '+str(params),True)
    params={'year_id':'fy',**q};d=get(e,api,params);r=d['review'];ck('one revision',d['revision']==q['revision'] and len(d['digest'])==64);ck('stable digest',get(e,api,params)['digest']==d['digest']);ck('exact ledger',r['accounting']['posted_count']==4 and r['accounting']['debit']==get(e,url+'/accounting-center',{'year_id':'fy'})['posted_totals']['debit']);ck('budget parity',r['budget']==get(e,url+'/management-center',q)['comparison']);ck('project variance',next(p for p in r['budget']['projects'] if p['project_id']=='project')['delta']=='50.0000');ck('trade parity',r['commercial']['invoices']==get(e,url+'/commercial-center',{'as_of':'2026-12-31'})['invoices']);ck('trace parity',r['evidence']['summary']==get(e,url+'/cycle-trace',{'as_of':'2026-12-31'})['summary']);ck('no unselected financial results',r['finance'] is None and r['balance_bridge'] is None);ck('register counts',r['registers']==get(e,url+'/management-center')['registers']);ck('no raw state',not any(k in d for k in ('state','record_map','user_id')) and 'pieces' not in r['evidence']);ck('scope labels',r['end_date']=='2026-12-31' and 'ne sont pas additifs' in r['scope_note']);ck('unchanged revision',get(a,url)['revision']==q['revision']);ck('period distinct',get(e,api,{**params,'period_id':'march'})['review']['budget']['totals']['delta']=='20.0000');ck('forecast distinct',get(e,api,{**params,'plan_type':'forecast'})['review']['budget']['totals']['delta']=='-50.0000')
    uid=c.create_account('rc055-viewer','Viewer','Synthetic-only-055!',False);v=TestClient(app);v.post('/api/collab/login',headers=H,json={'login':'rc055-viewer','password':'Synthetic-only-055!'}).raise_for_status();adm='/api/collab/admin/workspaces/'+wid;a.put(adm+'/members',headers=H,json={'user_id':uid,'role':'viewer'}).raise_for_status();ck('viewer read',get(v,api,params)['role']=='viewer');a.put(adm+'/members/'+uid+'/read-policy',headers=H,json={'mode':'filtered','forms':{'core.project':['code']},'approved_only':True}).raise_for_status();ck('filtered API',v.get(api,params=params).status_code==403);ck('filtered page',v.get(page).status_code==403)
 c._engine.dispose();c._engine=None
 with tempfile.TemporaryDirectory() as td:
    ids,cl,wid,url,adm,cur,prior,rev=finance_fixture(td);a,e,v=[cl[k] for k in ('admin','editor','viewer')];api=url+'/integration-center';q={'year_id':'fy','revision':rev,'receipt_id':cur};d=get(v,api,q);r=d['review'];ck('financial exact',next(x for x in r['finance']['rows'] if x['code']=='CA')['value']=='1000.0000');ck('receipt verified',r['finance']['source']['receipt_id']==cur);ck('source only not zero',r['balance_bridge']['counts']['source_only']==4 and r['balance_bridge']['counts']['equal']==0 and all(x['pilot'] is None and x['difference'] is None for x in r['balance_bridge']['rows']));ck('no approved ledger amount',r['accounting']['debit'] is None);ck('not certified',not r['balance_bridge']['certified'] and not r['balance_bridge']['all_observed_equal']);get(v,api,{**q,'receipt_id':prior},422);ck('different year rejected',True);ck('prior separate',get(v,api,{**q,'year_id':'fy2025','receipt_id':prior})['review']['finance']['source']['period_end']=='2025-12-31');grant(a,adm,ids['editor']);ck('policy revocation',e.get(api,params=q).status_code==403)
 def vals(a,md=10,mc=0):return {'account_id':a,'opening_debit':'0','opening_credit':'0','movement_debit':str(md),'movement_credit':str(mc),'closing_debit':str(max(md-mc,0)),'closing_credit':str(max(mc-md,0))}
 d=ic.balance_bridge([vals('a'),vals('b'),vals('c')],[{'values':vals('a')},{'values':vals('b',11,1)},{'values':vals('d')}]);ck('four distinct statuses',d['counts']=={'equal':1,'difference':1,'pilot_only':1,'source_only':1});x=next(x for x in d['rows'] if x['account_id']=='b');ck('net equal but gross differs',x['difference']['closing_net']=='0' and x['difference']['movement_debit']=='-1' and x['status']=='difference');ck('no cross account netting',not d['all_observed_equal']);ck('empty not certified',not ic.balance_bridge([],[])['all_observed_equal']);print('PASS RC05.5 API:',len(checks),'checks; '+', '.join(checks))
if __name__=='__main__':main()

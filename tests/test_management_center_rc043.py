"""RC04.3: compare cockpit to the existing exact-grain budget engine."""
import sys,tempfile
from pathlib import Path
from decimal import Decimal
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from backend.management_center import summarize,inventory
from tests.test_analytic_budget_rc321e import fixture
from tests.test_unified_projection_rc312 import setup
from tests.test_records import H


def main():
 with tempfile.TemporaryDirectory() as td:
    a,e,o,wid,url,_=setup(td,analytic=True);q,first,journal,act=fixture(a,e,url)
    api=url+'/management-center';page='/workspace/'+wid+'/management-center';checks=[]
    def check(name,ok):assert ok,name;checks.append(name)
    def get(query={},client=e,status=200):
        r=client.get(api,params=query);assert r.status_code==status,(r.status_code,r.text[:800]);return r.json() if status==200 else None
    anon=TestClient(app)
    for p in (api,page):
        check('anonymous '+p,anon.get(p).status_code==401)
        check('outside '+p,o.get(p).status_code==404)
    check('page access',e.get(page).status_code==200)
    check('no store',e.get(api).headers['cache-control']=='no-store' and e.get(page).headers['cache-control']=='no-store')
    check('portal link','/management-center' in e.get('/collaboration').text)
    check('form center link','/management-center' in e.get('/workspace/'+wid+'/form-center').text)
    d=get();check('explicit calculation',d['comparison'] is None and d['revision']==q['revision'])
    counts={r['key']:r['count'] for r in d['registers']}
    check('real register counts',counts=={'projects':1,'centers':2,'contracts':0,'progress':0,'units':0,'budget_lines':7})
    check('no fictive normalized outputs',not any(d[x] for x in ('normalized_cost_price_connected','normalized_forecast_connected','normalized_inventory_margin_connected','physical_postgresql_verified','production_authorized')))
    expected_windows=["budget-dashboard","budget-approval","budget-commitments","cost-price","cash-forecast","budget-workbench","budget-builder","analytic-budget","accounting-ledger","real-estate","fpa-review","accounting-center","commercial-center"]
    check('registered destinations',[w['path'] for w in d['windows']]==expected_windows and all('/workspace/{workspace_id}/'+w['path'] in {r.path for r in app.routes} for w in d['windows']))
    for dest in expected_windows:
        check('authorized destination '+dest,e.get('/workspace/'+wid+'/'+dest).status_code==200)
        check('outsider destination '+dest,o.get('/workspace/'+wid+'/'+dest).status_code==404)
        check('anonymous destination '+dest,anon.get('/workspace/'+wid+'/'+dest).status_code==401)
    check('no write route',e.post(api,headers=H,json={}).status_code==405)
    get({'scenario_id':'budget26'},status=422);check('paired filters',True)
    get({'scenario_id':'budget26','period_id':'period'},status=422);check('revision required',True)
    get({**q,'revision':q['revision']-1},status=409);check('stale blocked',True)
    get({**q,'budget_scope':'approved'},status=422);check('unapproved scenario rejected',True)
    get({**q,'plan_type':'unknown'},status=422);check('unknown plan rejected',True)
    r=get(q)['comparison'];legacy=e.post(url+'/analytic-budget/report',headers=H,json=q);legacy.raise_for_status()
    check('same engine',r==summarize(legacy.json()))
    t=r['totals'];check('exact aggregate',t=={'counts':{'comparable':3,'budget_only':1,'actual_only':0},'budget':'-750.0000','actual':'-770.0000','delta':'-20.0000'})
    p=next(x for x in r['projects'] if x['project_id']=='project');check('project grain',p['budget']=='150.0000' and p['actual']=='200.0000' and p['delta']=='50.0000')
    p=next(x for x in r['projects'] if not x['project_id']);check('unassigned kept separate',p['counts']=={'comparable':2,'budget_only':1,'actual_only':0} and p['delta']=='-70.0000')
    check('source exclusions',r['excluded']['unapproved_entries']==2 and r['excluded']['budget_outside_classes']==1)
    m=get({**q,'period_id':'march'})['comparison'];check('period isolation',m['totals']['delta']=='20.0000' and m['totals']['counts']['actual_only']==1)
    f=get({**q,'plan_type':'forecast'})['comparison'];check('forecast isolation',f['totals']['delta']=='-50.0000')
    check('unchanged revision',a.get(url).json()['revision']==q['revision'])
    # Empty comparable group remains unknown; never substitute zero or include unmatched costs.
    only=legacy.json();only['rows']=[x for x in only['rows'] if x['state']=='budget_only'];t=summarize(only)['totals'];check('unmatched not zero',t['budget'] is None and t['actual'] is None and t['delta'] is None and t['counts']['budget_only']==1)
    # Pure inventory test: ignore deleted and foreign-company rows; do not sum amounts.
    rec={'a':('operations.contract',{'id':'a','company':'co','status':'approved','values':{'amount':'500'}}),'b':('operations.contract',{'id':'b','company':'other','status':'approved'}),'c':('operations.contract',{'id':'c','company':'co','deleted':True})}
    rr=next(x for x in inventory(rec,'co') if x['key']=='contracts');check('company scope and documentary counts',rr['count']==1 and rr['statuses']=={'approved':1} and 'amount' not in rr)
    # A viewer with full read can calculate; a filtered viewer cannot access the aggregate.
    uid=c.create_account('rc043-viewer','Viewer','Synthetic-only-043!',False);v=TestClient(app)
    v.post('/api/collab/login',headers=H,json={'login':'rc043-viewer','password':'Synthetic-only-043!'}).raise_for_status()
    adm='/api/collab/admin/workspaces/'+wid
    a.put(adm+'/members',headers=H,json={'user_id':uid,'role':'viewer'}).raise_for_status()
    check('viewer read only',get(client=v)['role']=='viewer' and get(q,client=v)['comparison']['totals']['delta']=='-20.0000')
    a.put(adm+'/members/'+uid+'/read-policy',headers=H,json={'mode':'filtered','forms':{'core.project':['code']},'approved_only':True}).raise_for_status()
    check('filtered API denied',v.get(api).status_code==403 and v.get(api,params=q).status_code==403)
    check('filtered page denied',v.get(page).status_code==403 and v.get('/workspace/'+wid+'/read').status_code==200)
    print(f'PASS RC04.3 API: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

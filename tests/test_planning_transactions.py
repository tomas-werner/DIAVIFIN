"""Planning checks through actual FastAPI/SQLite transactions, synthetic only."""
import copy,os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'plan.sqlite3')
    c.create_account('plan-admin','Admin','Synthetic-test-1!',True)
    eid=c.create_account('plan-editor','Editor','Synthetic-test-2!')
    admin=TestClient(app);editor=TestClient(app)
    for t,login,pw in [(admin,'plan-admin','Synthetic-test-1!'),(editor,'plan-editor','Synthetic-test-2!')]:t.post('/api/collab/login',headers=H,json={'login':login,'password':pw}).raise_for_status()
    r=admin.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic planning'});r.raise_for_status();wid=r.json()['id'];url='/api/collab/workspaces/'+wid
    admin.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':eid,'role':'editor'}).raise_for_status()
    def rr(id,v,y='fy'):return row(id,v,'co',y)
    sc=rr('s',{'code':'BP','label':'Plan','revision':'1','scenario_type':'base','start_date':'2025-01-01','end_date':'2026-12-31'})
    s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'C','legal_name':'Synthetic','currency_code':'MAD'})],
        'core.fiscal_year':[rr('fy',{'label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},''),rr('fy2',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'')],
        'core.period':[rr('p',{'fiscal_year_id':'fy','period_type':'year','label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'}),rr('p2',{'fiscal_year_id':'fy2','period_type':'year','label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'fy2')],
        'planning.scenario':[sc],'accounting.account':[rr('ca',{'code':'7111000000','name':'Sales'},'')],
        'core.cost_center':[rr('cc',{'code':'CC','name':'Centre'},'')],
        'core.project':[rr('pr',{'code':'P','name':'Projet'},''),rr('off',{'code':'S','name':'Inactif','active':False},'')]}
    r=editor.put(url,headers=H,json={'revision':0,'state':s});assert r.status_code==200,r.text
    def change(code,r,rev=None):return {'form_code':code,'record':r,'expected_revision':rev}
    def patch(t,rev,changes,expected):
        r=t.patch(url+'/records',headers=H,json={'base_revision':rev,'changes':changes});assert r.status_code==expected,(r.status_code,r.text);return r.json()
    def assumption(id,code='SALES',p='p2',y='fy2',v='100',unit='MAD'):return rr(id,{'scenario_id':'s','period_id':p,'code':'DF_PLAN_'+code,'label':code,'numeric_value':v,'unit':unit,'justification':'Fictional input'},y)
    patch(editor,1,[change('planning.assumption',assumption('a',v=''))],422)
    patch(editor,1,[change('planning.assumption',assumption('a','TAX_RATE',v='1.01',unit='fraction'))],422)
    patch(editor,1,[change('planning.assumption',assumption('a',p='p',y='fy2'))],422)
    patch(editor,1,[change('planning.assumption',assumption('a'))],200)
    patch(admin,1,[change('planning.assumption',assumption('a2'))],422)
    bud=rr('b',{'scenario_id':'s','period_id':'p2','account_id':'ca','plan_type':'budget','amount':'-120','currency_code':'MAD','fx_rate_to_base':'1'},'fy2')
    bud['values'].update(project_id='pr',cost_center_id='cc')
    for key,bad in [('cost_center_id',False),('project_id',0),('project_id','off'),('project_id',[])]:
        invalid=copy.deepcopy(bud);invalid['values'][key]=bad
        patch(editor,2,[change('planning.budget_line',invalid)],422)
    patch(editor,2,[change('planning.budget_line',bud)],200)
    for code in ('core.project','core.cost_center','accounting.account'):
        for archive in (True,False):
            invalid=copy.deepcopy(s['rows'][code][0])
            if archive:invalid['deleted']='2026-03-01'
            else:invalid['values']['active']=False
            patch(editor,3,[change(code,invalid,1)],422)
    assert editor.get(url).json()['revision']==3
    print('PASS: 10 invalid budget dimensions and linked reference changes rejected atomically')
    f=rr('f',{'scenario_id':'s','period_id':'p2','expected_date':'2025-12-31','flow_class':'operating','direction':'incoming','label':'Cash','amount':'120','currency_code':'MAD','fx_rate_to_base':'1'},'fy2')
    patch(editor,3,[change('planning.cash_flow_plan',f)],422);f['values']['expected_date']='2026-01-05';patch(editor,3,[change('planning.cash_flow_plan',f)],200)
    sc2=copy.deepcopy(sc);sc2['values']['end_date']='2025-12-31';patch(editor,4,[change('planning.scenario',sc2,1)],422)
    sc2=copy.deepcopy(sc);sc2['status']='submitted';patch(editor,4,[change('planning.scenario',sc2,1)],200)
    patch(editor,5,[change('planning.assumption',assumption('a',v='200'),2)],422)
    assert editor.get(url).json()['revision']==5
    model=rr('m',{'code':'DCF','period_id':'p','method':'dcf','version_no':1,'valuation_date':'2024-12-31','scenario_id':'s'})
    patch(editor,5,[change('valuation.model',model)],200)
    cf=rr('cf',{'model_id':'m','flow_type':'fcff','flow_date':'2024-12-31','amount':'100','currency_code':'MAD','fx_rate_to_base':'1'})
    patch(editor,6,[change('valuation.cash_flow',cf)],422);cf['values']['flow_date']='2025-12-31';patch(editor,6,[change('valuation.cash_flow',cf)],200)
    c._engine.dispose();c._engine=None
    print('PASS planning server cross-year references, missing/invalid amounts, concurrent duplicate key, cash period, scenario horizon/lock, DCF dated flows')

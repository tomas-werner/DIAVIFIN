"""Check new business-key and financial-parent guards on actual API transactions."""
import copy,os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'entry.sqlite3')
    a=c.create_account('entry-admin','Admin','Synthetic-test-1!',True)
    e=c.create_account('entry-editor','Editor','Synthetic-test-2!')
    admin=TestClient(app);editor=TestClient(app)
    for t,login,pw in [(admin,'entry-admin','Synthetic-test-1!'),(editor,'entry-editor','Synthetic-test-2!')]:t.post('/api/collab/login',headers=H,json={'login':login,'password':pw}).raise_for_status()
    # Reuse route names from existing collaboration tests.
    res=admin.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic entry'});res.raise_for_status();wid=res.json()['id'];url='/api/collab/workspaces/'+wid
    admin.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':e,'role':'editor'}).raise_for_status()
    s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'C','legal_name':'Synthetic'})],'core.fiscal_year':[row('fy',{'label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},'co')],'core.period':[row('period',{'fiscal_year_id':'fy','period_type':'year','label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},'co','fy')],'accounting.statement_snapshot':[row('snap',{'period_id':'period','label':'Annual','revision':1},'co','fy')]}
    editor.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    def patch(t,rev,changes,expected):
        res=t.patch(url+'/records',headers=H,json={'base_revision':rev,'changes':changes});assert res.status_code==expected,(res.status_code,res.text);return res.json()
    def change(code,r,rev=None):return {'form_code':code,'record':r,'expected_revision':rev}
    e1=row('e1',{'code':'E1','name':'One'},'co');e2=row('e2',{'code':'E1','name':'Two'},'co');
    patch(editor,1,[change('core.establishment',e1)],200)
    patch(admin,1,[change('core.establishment',e2)],422);assert editor.get(url).json()['revision']==2
    line=row('line',{'snapshot_id':'snap','statement_type':'income_statement','line_code':'CA','line_label':'Sales','side':'income','unit':'MAD','amount':'0.00'},'co','fy')
    bad=copy.deepcopy(line);bad['values']['amount']='';patch(editor,2,[change('accounting.statement_line',bad)],422)
    bad=copy.deepcopy(line);bad['values']['snapshot_id']='missing';patch(editor,2,[change('accounting.statement_line',bad)],422)
    patch(editor,2,[change('accounting.statement_line',line)],200)
    duplicate=copy.deepcopy(line);duplicate['id']='line2';patch(admin,2,[change('accounting.statement_line',duplicate)],422)
    # Submit parent version then refuse child updates from editor.
    parent=copy.deepcopy(s['rows']['accounting.statement_snapshot'][0]);parent['status']='submitted';patch(editor,3,[change('accounting.statement_snapshot',parent,1)],200)
    bad=copy.deepcopy(line);bad['values']['amount']='100';patch(editor,4,[change('accounting.statement_line',bad,3)],422)
    assert editor.get(url).json()['revision']==4
    c._engine.dispose();c._engine=None
    print('PASS business-key conflicts across stale saves, missing amount, missing parent, duplicate financial rubric, locked parent')

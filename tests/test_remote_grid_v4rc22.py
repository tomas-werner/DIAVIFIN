"""Synthetic remote grid: paged contract and field-only atomic mutations."""
import os, sys, tempfile, copy, threading, concurrent.futures
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}; BASE='/api/collab'; PW='Synthetic-remote-1!'


def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(tmp)/'remote.sqlite3')
        ids={x:c.create_account('remote-'+x,'Synthetic '+x,PW,x=='admin') for x in ('admin','editor','viewer','outside')}
        def login(x):
            t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':'remote-'+x,'password':PW}).raise_for_status();return t
        a,e,v,o=map(login,('admin','editor','viewer','outside'))
        wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic remote'}).json()['id'];url=BASE+'/workspaces/'+wid;adm=BASE+'/admin/workspaces/'+wid
        for k in ('editor','viewer'):a.put(adm+'/members',headers=H,json={'user_id':ids[k],'role':k}).raise_for_status()
        st=c.empty_state();st['rows']={'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic','currency_code':'MAD'})],'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co')],
            'core.establishment':[row('r'+str(i).zfill(2),{'code':str(i).zfill(3),'name':'Name '+str(i),'city':'Old','active':True},'co') for i in range(35)],
            'core.project':[row('p1',{'code':'P01','name':'Project','budget':'9007199254740992.0001'},'co')],
            'accounting.account':[row('acc',{'code':'1000','name':'Account'},'co')]}
        st['rows']['core.establishment'][-1]['values']['source_type']='import'
        a.put(url,headers=H,json={'revision':0,'state':st}).raise_for_status()
        def schema(client):return client.get(url+'/remote-grid/schema').json()
        es=schema(e);assert len(es['forms'])==115 and es['workspace_revision']==1 and 'state' not in es and 'row_revisions' not in es
        sf={f['code']:f for f in es['forms']};assert sf['core.establishment']['can_create'] and sf['core.establishment']['can_edit'];assert not sf['accounting.account']['can_create']
        assert not any(f['can_create'] or f['can_edit'] for f in schema(v)['forms'])
        assert o.get(url+'/remote-grid/schema').status_code==404
        assert e.get('/workspace/'+wid+'/remote-grid').status_code==200
        q={'form_code':'core.establishment','details':True,'limit':15,'offset':15,'expected_workspace_revision':1}
        d=e.post(url+'/records/query',headers=H,json=q).json();assert d['total']==35 and len(d['records'])==15 and d['records'][0]['record']['id']=='r15'
        def change(rid,values,rev=1):return {'record_id':rid,'expected_revision':rev,'values':values}
        def new(values):return change(None,values,None)
        def call(changes,expected=200,rev=1,client=e,code='core.establishment',headers=H):
            r=client.post(url+'/remote-grid/batch',headers=headers,json={'form_code':code,'expected_workspace_revision':rev,'changes':changes});assert r.status_code==expected,(r.status_code,r.text);return r.json()
        before=a.get(url).json()
        for changes in ([change('r00',{'city':'New'}),change('r01',{'code':'Changed'})], [change('r00',{'name':'   '})], [change('r00',{'city':'a\n'})], [change('r00',{'city':'A'}),change('r00',{'city':'B'})], [change('r34',{'city':'Imported'})], [new({'code':'001','name':'Duplicate'})], [new({'code':'NEW','name':'New'}),new({'code':'NEW','name':'Duplicate'})], [new({'code':' X','name':'New'})], [new({'code':'NEW'})], [change('r00',{'source_type':'manual'})], [change('r00',{'name':12})], [change('r00',{'city':'x'*501})]):
            call(changes,422);assert a.get(url).json()==before
        call([change('r00',{'city':'Other'},0)],409)
        call([change('r00',{'city':'Other'})],403,client=v)
        call([change('r00',{'city':'Other'})],404,client=o)
        call([change('r00',{'city':'Other'})],403,headers={})
        call([change('acc',{'name':'Protected'})],422,code='accounting.account')
        call([change('p1',{'name':'Wrong form'})],404)
        call([change('r00',{'name':'Name 0'})])  # no-op does not increment
        assert a.get(url).json()==before
        ok=call([change('r00',{'city':'New'}),change('r01',{'address':'Street'}),new({'code':'000X','name':'New ref'})]);assert ok['revision']==2 and len(ok['changed'])==3 and len(ok['created'])==1 and 'state' not in ok
        live=a.get(url).json();assert live['state']['rows']['core.establishment'][0]['values']=={'code':'000','name':'Name 0','city':'New','active':True};assert live['state']['rows']['core.establishment'][0]['version']==2
        assert live['state']['rows']['core.establishment'][-1]['values']=={'code':'000X','name':'New ref','source_type':'manual','active':True}
        hist=e.get(url+'/records/r00/history').json();assert hist[0]['actor']=='Synthetic editor' and hist[0]['revision']==2
        call([change('r00',{'city':'Again'},2)],409,rev=1)
        # Preserve numeric field and business code; only name changes on project.
        call([change('p1',{'name':'Changed project'},1)],rev=2,code='core.project');live=a.get(url).json();assert live['state']['rows']['core.project'][0]['values']=={'code':'P01','name':'Changed project','budget':'9007199254740992.0001'}
        # Submitted and archived rows cannot be modified by this endpoint.
        st=copy.deepcopy(live['state']);st['rows']['core.establishment'][2]['status']='submitted';st['rows']['core.establishment'][3]['deleted']='2026-02-01';a.put(url,headers=H,json={'revision':3,'state':st}).raise_for_status()
        call([change('r02',{'name':'Forbidden'},4)],422,rev=4);call([change('r03',{'name':'Forbidden'},4)],422,rev=4)
        # Exercise the remaining two allowed reference forms with the same contract.
        call([new({'code':'CC01','name':'Center'})],rev=4,code='core.cost_center')
        wh=call([new({'code':'W01','name':'Warehouse','location':'Site'})],rev=5,code='operations.warehouse')
        call([change(wh['created'][0],{'location':'Site B'},6)],rev=6,code='operations.warehouse')
        # Two users, one revision: precisely one can commit, even on disjoint rows.
        barrier=threading.Barrier(2)
        def concurrent_edit(client,rid):
            barrier.wait()
            return client.post(url+'/remote-grid/batch',headers=H,json={'form_code':'core.establishment','expected_workspace_revision':7,'changes':[change(rid,{'city':'Concurrent'},2)]}).status_code
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            x=pool.submit(concurrent_edit,a,'r00');y=pool.submit(concurrent_edit,e,'r01')
            assert sorted([x.result(),y.result()])==[200,409]
        # Rights evaluated at mutation time, not merely from schema/UI.
        a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':[]}).raise_for_status()
        call([change('r00',{'city':'Forbidden'},2)],403,rev=8)
        assert not next(f for f in schema(e)['forms'] if f['code']=='core.establishment')['can_edit']
        a.put(adm+'/members/'+ids['editor']+'/read-policy',headers=H,json={'mode':'filtered','forms':{'core.establishment':['name']},'approved_only':False}).raise_for_status()
        assert e.get(url+'/remote-grid/schema').status_code==403
        call([change('r00',{'city':'Forbidden'},2)],403,rev=8)
        assert a.get(url).json()['revision']==8
        from backend.migrate_records import verify_all
        assert verify_all()['workspaces']==1
        c._engine.dispose();c._engine=None
        print('PASS remote grid: catalogue without snapshot, paging, strict field-only batch, atomic rollback, exact untouched values, server IDs, revisions, history, import/status locks, read/write policy, concurrent conflict')

if __name__=='__main__':main()

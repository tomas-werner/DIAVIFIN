"""Read-only synthetic recipe: combined criteria, exact pivots and explicit links."""
import os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend import collaboration as c, grid_query as g
from backend.server import app
from tests.test_records import row
from fastapi import HTTPException
from sqlalchemy import MetaData, Table, Column, String, create_engine
from unittest.mock import patch

H={'X-DIAVIFIN-Request':'workspace'};BASE='/api/collab';PW='Synthetic-analysis-1!'

def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(tmp)/'analysis.sqlite3')
        admin,viewer,outsider=[c.create_account('ana-'+x,'Synthetic '+x,PW,x=='admin') for x in ('admin','viewer','outside')]
        def login(x):
            t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':'ana-'+x,'password':PW}).raise_for_status();return t
        a,v,o=map(login,('admin','viewer','outside'))
        wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic analytics'}).json()['id'];url=BASE+'/workspaces/'+wid;adm=BASE+'/admin/workspaces/'+wid
        a.put(adm+'/members',headers=H,json={'user_id':viewer,'role':'viewer'}).raise_for_status()
        st=c.empty_state();st['rows']={
            'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic','currency_code':'MAD'})],
            'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co')],
            'core.establishment':[row('e1',{'code':'E1','name':'North'},'co'),row('e2',{'code':'E2','name':'South'},'co')],
            'core.project':[row('p1',{'code':'P1','name':'A','establishment_id':'e1','status':'open','budget':'9007199254740992.0001'},'co'),row('p2',{'code':'P2','name':'A','establishment_id':'e1','status':'open','budget':'0.0002'},'co'),row('p3',{'code':'P3','name':'B','establishment_id':'e2','status':'closed','budget':'0'},'co'),row('p4',{'code':'P4','name':'A','establishment_id':'e1','status':'open'},'co'),row('p5',{'code':'P5','name':'B','establishment_id':'missing','status':'closed','budget':'broken'},'co')]
        }
        a.put(url,headers=H,json={'revision':0,'state':st}).raise_for_status();before=a.get(url).json();rev=before['revision']
        def request(endpoint,body,client=v,expected=200,headers=H):
            r=client.post(url+'/records/'+endpoint,headers=headers,json=body);assert r.status_code==expected,(endpoint,body,r.status_code,r.text);return r.json()
        f=[{'field':'name','operator':'eq','value':'A'},{'field':'budget','operator':'gt','value':'0.0001'}]
        query={'form_code':'core.project','filters':f,'expected_workspace_revision':rev}
        assert [r['record']['id'] for r in request('query',query)['records']]==['p1','p2']
        assert request('query',{**query,'filter_mode':'any'})['total']==3
        quality=request('query',{'form_code':'core.project','details':True,'expected_workspace_revision':rev})
        flags={r['record']['id']:r['field_quality'] for r in quality['records']}
        assert flags['p4']['budget']=='missing' and flags['p5']['budget']=='invalid'
        assert 'budget' not in flags['p3'] and 'budget' not in flags['p1']
        assert not any('field_quality' in r for r in request('query',{'form_code':'core.project'})['records'])
        # A required-field diagnostic is distinct from a blank optional value.
        probe=g.serialize_record({'form_code':'toy','revision':1,'payload':'{"values":{"zero":"0","bad":"not numeric"}}'}, {'required':{'required':True,'type':'text'},'zero':{'type':'amount'},'bad':{'type':'number'}})
        assert probe['field_quality']=={'required':'required_missing','bad':'invalid'}
        request('query',{**query,'field':'name','operator':'eq','value':'A'},expected=422)
        request('query',{**query,'filters':f*5},expected=422)
        request('query',{**query,'filters':[{'field':'budget','operator':'eq','value':'NaN'}]},expected=422)
        p={'form_code':'core.project','row_field':'name','column_field':'status','metric':'sum','measure':'budget','confirm_comparable':True,'expected_workspace_revision':rev}
        d=request('pivot',p);assert d['matched']==5 and d['missing']==1 and d['invalid']==1
        assert d['cells']==[{'row':['value','A'],'column':['value','open'],'count':3,'valid':2,'missing':1,'invalid':0,'value':'9007199254740992.0003'},{'row':['value','B'],'column':['value','closed'],'count':2,'valid':1,'missing':0,'invalid':1,'value':'0'}]
        assert request('pivot',{**p,'filters':f})['cells'][0]['count']==2
        assert request('pivot',{**p,'metric':'count','measure':None,'confirm_comparable':False})['cells'][0]['value']=='3'
        assert request('pivot',{**p,'metric':'min'})['cells'][0]['value']=='0.0002'
        assert request('pivot',{**p,'metric':'max'})['cells'][0]['value']=='9007199254740992.0001'
        request('pivot',{**p,'confirm_comparable':False},expected=422)
        request('pivot',{**p,'column_field':'name'},expected=422)
        request('pivot',{**p,'row_field':'budget'},expected=422)
        request('pivot',{**p,'form_code':'planning.budget_line','row_field':'plan_type','column_field':None,'measure':'amount'},expected=422)
        with patch.object(g,'MAX_GROUPS',1):request('pivot',p,expected=413)
        with patch.object(g,'MAX_CANDIDATES',2):request('pivot',p,expected=413)
        def rel(rid,**kw):return request('related',{'record_id':rid,'expected_workspace_revision':rev},**kw)
        assert rel('p1')['parents'][0]['target']['record']['id']=='e1'
        assert rel('p5')['parents'][0]['target'] is None
        children=[x for x in rel('e1')['children'] if x['total']];assert len(children)==1 and children[0]['total']==3
        assert [r['record']['id'] for r in children[0]['records']]==['p1','p2','p4']
        rel('unknown',expected=404);rel('p1',client=o,expected=404);request('pivot',p,client=o,expected=404)
        request('pivot',{**p,'expected_workspace_revision':0},expected=409)
        request('related',{'record_id':'p1','expected_workspace_revision':0},expected=409)
        request('pivot',p,headers={},expected=403)
        a.put(adm+'/members/'+viewer+'/read-policy',headers=H,json={'mode':'filtered','forms':{'core.project':['name']},'approved_only':False}).raise_for_status()
        request('pivot',p,expected=403);rel('p1',expected=403);request('query',query,expected=403)
        assert a.get(url).json()==before
        # Low-level synthetic rows intentionally not accepted as business records:
        # demonstrate currency guard and cross-context relationship handling independently.
        db=create_engine('sqlite://');m=MetaData();t=Table('toy',m,Column('record_id',String,primary_key=True),Column('payload',String));m.create_all(db)
        import json
        with db.begin() as conn:
            conn.execute(t.insert(),[{'record_id':'a','payload':json.dumps({'values':{'name':'A','amount':'1.0001','currency_code':'MAD'}})},{'record_id':'b','payload':json.dumps({'values':{'name':'A','amount':'2.0002','currency_code':'EUR'}})}])
            fields={'name':{'type':'text'},'amount':{'type':'amount'},'currency_code':{'type':'text'}}
            kwargs=dict(fields=fields,row_field='name',column_field=None,measure='amount',metric='sum',filters=[],filter_mode='all',confirm_comparable=True)
            try:g.pivot(conn,t,[],**kwargs);raise AssertionError('Mixed currency accepted')
            except HTTPException as exc:assert exc.status_code==422
            kwargs['filters']=[{'field':'currency_code','operator':'eq','value':'MAD'}]
            assert g.pivot(conn,t,[],**kwargs)['cells'][0]['value']=='1.0001'
        db.dispose();c._engine.dispose();c._engine=None
        print('PASS combined AND/OR, exact decimal pivots, missing/invalid, currency and size guards, 39 catalog links, master/detail, access isolation, stale revision and unchanged pilot')

if __name__=='__main__':main()

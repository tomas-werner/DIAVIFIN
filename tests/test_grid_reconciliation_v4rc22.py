"""Synthetic read-only compare API and exact decimal/currency rules."""
import os,sys,tempfile,json,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from fastapi import HTTPException
from sqlalchemy import MetaData, Table, Column, String, create_engine
from unittest.mock import patch
from backend import collaboration as c, grid_query as g, grid_reconciliation as gr
from backend.server import app
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'};BASE='/api/collab';PW='Synthetic-compare-1!'

def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(tmp)/'compare.sqlite3')
        admin,viewer,outside=[c.create_account('cmp-'+x,'Synthetic '+x,PW,x=='admin') for x in ('admin','viewer','outside')]
        def login(x):
            t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':'cmp-'+x,'password':PW}).raise_for_status();return t
        a,v,o=map(login,('admin','viewer','outside'))
        wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic compare'}).json()['id'];url=BASE+'/workspaces/'+wid;adm=BASE+'/admin/workspaces/'+wid
        a.put(adm+'/members',headers=H,json={'user_id':viewer,'role':'viewer'}).raise_for_status()
        st=c.empty_state();st['rows']={'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic','currency_code':'MAD'})],'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co')],
            'core.project':[row('a1',{'code':'001','name':'A'},'co'),row('a2',{'code':'002','name':'B'},'co'),row('a3',{'code':'002','name':'B'},'co'),row('a4',{'code':'003','name':'C'},'co'),row('a5',{'code':'','name':'D'},'co'),row('a6',{'code':'   ','name':'E'},'co'),row('a7',{'code':'01','name':'Z'},'co')],
            'core.establishment':[row('b1',{'code':'001','name':'A'},'co'),row('b2',{'code':'002','name':'B'},'co'),row('b3',{'code':'004','name':'C'},'co'),row('b4',{'code':'1','name':'Z'},'co'),row('b5',{'code':'archived','name':'N'},'co')]}
        # Use a non-unique documentary field for the comparison; business codes stay unique.
        for form in ('core.project','core.establishment'):
            for i,r in enumerate(st['rows'][form]):
                r['values']={'code':str(i+1),'name':r['values']['code']}
        st['rows']['core.fiscal_year'].append(row('fy2',{'label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co'))
        field=lambda key,typ:dict(key=key,label=key,type=typ,required=False,readonly=False,mode='detail',settings={})
        for side in ('a','b'):
            code='local.form_cmp'+side
            st['customForms'].append(dict(code=code,label='Synthetic '+side,family='16',company=True,fields=[field('x_key','text'),field('x_number','number')]))
            st['rows'][code]=[row('period-'+side+'1',{'x_key':'001','x_number':'1' if side=='a' else '2'},'co','fy'),row('period-'+side+'2',{'x_key':'001','x_number':'5'},'co','fy2')]
        resp=a.put(url,headers=H,json={'revision':0,'state':st});assert resp.status_code==200,resp.text
        fresh=a.get(url).json();st=fresh['state'];st['rows']['core.establishment'][-1]['deleted']='2026-01-01T00:00:00Z'
        resp=a.put(url,headers=H,json={'revision':fresh['revision'],'state':st});assert resp.status_code==200,resp.text;before=a.get(url).json();rev=before['revision']
        q={'left':{'form_code':'core.project'},'right':{'form_code':'core.establishment'},'keys':[{'left':'name','right':'name'}],'confirm_comparable':True,'expected_workspace_revision':rev}
        def call(body=q,client=v,expected=200,headers=H):
            r=client.post(url+'/records/compare',headers=headers,json=body);assert r.status_code==expected,(r.status_code,r.text);return r.json()
        d=call();assert d['left_rows']==7 and d['right_rows']==4 and d['group_count']==8,d
        assert d['counts']['matched']==1 and d['counts']['duplicate']==1 and d['counts']['missing_key']==1 and d['counts']['invalid_key']==1 and d['counts']['only_left']==2 and d['counts']['only_right']==2,d
        dup=call({**q,'status':'duplicate'})['groups'][0];assert dup['left_ids']==['a2','a3'] and dup['right_ids']==['b2'] and dup['difference'] is None
        assert call({**q,'limit':1,'offset':1})['groups'][0]==d['groups'][1]
        assert call({**q,'keys':q['keys']+[{'left':'code','right':'code'}]})['counts']['matched']==2
        assert call({**q,'left':{**q['left'],'filters':[{'field':'name','operator':'eq','value':'001'}]}})['left_rows']==1
        for body in ({**q,'confirm_comparable':False},{**q,'keys':q['keys']*2},{**q,'keys':[{'left':'not_allowed','right':'code'}]},{**q,'keys':[{'left':'establishment_id','right':'code'}]},{**q,'right':q['left']},{**q,'tolerance':'0.01'},{**q,'right':{'form_code':'operations.invoice'}},{**q,'right':{'form_code':'operations.invoice'},'year_id':'absent'},{**q,'right':{'form_code':'core.company'}},{**q,'left_currency':'currency_code'}):call(body,expected=422)
        period={**q,'left':{'form_code':'local.form_cmpa'},'right':{'form_code':'local.form_cmpb'},'keys':[{'left':'x_key','right':'x_key'}],'left_measure':'x_number','right_measure':'x_number','year_id':'fy'}
        pd=call(period);assert pd['left_rows']==pd['right_rows']==1 and pd['groups'][0]['difference']=='-1'
        assert call({**period,'year_id':'fy2'})['groups'][0]['status']=='matched'
        call({**period,'year_id':None},expected=422)
        call({**q,'expected_workspace_revision':0},expected=409);call(q,client=o,expected=404);call(q,headers={},expected=403)
        with patch.object(g,'MAX_CANDIDATES',2):call(q,expected=413)
        assert a.get(url).json()==before
        a.put(adm+'/members/'+viewer+'/read-policy',headers=H,json={'mode':'filtered','forms':{'core.project':['name']},'approved_only':False}).raise_for_status();call(q,expected=403)
        # Independent exact-value fixture: intentionally invalid and missing
        # values must not be interpreted as zero or paired arbitrarily.
        db=create_engine('sqlite://');m=MetaData();t=Table('toy',m,Column('record_id',String,primary_key=True),Column('side',String),Column('payload',String));m.create_all(db)
        fields={'key':{'type':'text'},'amount':{'type':'amount'},'currency_code':{'type':'text'}}
        with db.begin() as conn:
            vals=[('K','9007199254740992.0001','MAD','9007199254740992.0000','MAD'),('Z','0','MAD','0','MAD'),('D','3','MAD','3','EUR'),('C','3',None,'3','MAD'),('M',None,'MAD','0','MAD'),('I','broken','MAD','0','MAD')]
            for i,(k,l,lc,r,rc) in enumerate(vals):
                for side,val,cur in [('a',l,lc),('b',r,rc)]:conn.execute(t.insert().values(record_id=side+str(i),side=side,payload=json.dumps({'values':{'key':k,'amount':val,'currency_code':cur}})))
            opts=dict(left_fields=fields,right_fields=fields,keys=[{'left':'key','right':'key'}],left_measure='amount',right_measure='amount',left_currency='currency_code',right_currency='currency_code',confirm_comparable=True)
            result=gr.reconcile(conn,t,[t.c.side=='a'],[t.c.side=='b'],**opts);by={x['key'][0]:x for x in result['groups']}
            assert by['K']['difference']=='0.0001' and by['K']['status']=='difference'
            assert by['Z']['status']=='matched' and by['Z']['difference']=='0'
            assert by['D']['status']=='currency_mismatch' and by['C']['status']=='currency_unverified' and by['D']['difference'] is None
            assert by['M']['status']=='missing_value' and by['I']['status']=='invalid_value'
            assert gr.reconcile(conn,t,[t.c.side=='a'],[t.c.side=='b'],**opts,tolerance='0.0001')['counts']['matched']==2
            assert gr.reconcile(conn,t,[t.c.side=='a'],[t.c.side=='b'],**{**opts,'left_currency':None})['counts']['currency_unverified']==4
        db.dispose();c._engine.dispose();c._engine=None
        print('PASS reconciliation: exact keys, leading zeros, duplicates, missing/invalid keys, pagination, scope, auth, revision, exact decimals, explicit currency, tolerance, no changes')

if __name__=='__main__':main()

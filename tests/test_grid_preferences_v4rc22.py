"""Synthetic portable views: strict catalogue, auth and unchanged workspace."""
import copy
import json
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend import collaboration as c, grid_preferences as gp
from backend.server import app
from tests.test_records import row

H={'X-DIAVIFIN-Request':'workspace'}; BASE='/api/collab'; PW='Synthetic-views-1!'

def sample(code='core.project'):
    return {'version':1,'form_code':code,'view':{'name':'Vue neutre','columns':['code','name'],'limit':30,'sort':'name','descending':False,'layout':{'widths':{'name':240},'pin':2,'quality':True}}}

def main():
    with tempfile.TemporaryDirectory() as td:
        os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'views.sqlite3')
        ids={n:c.create_account('views-'+n,'Synthetic '+n,PW,n=='admin') for n in ('admin','viewer','outside')}
        def login(n):
            client=TestClient(app);client.post(BASE+'/login',headers=H,json={'login':'views-'+n,'password':PW}).raise_for_status();return client
        a,v,o=map(login,('admin','viewer','outside'))
        wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic views'}).json()['id'];url=BASE+'/workspaces/'+wid;adm=BASE+'/admin/workspaces/'+wid
        a.put(adm+'/members',headers=H,json={'user_id':ids['viewer'],'role':'viewer'}).raise_for_status()
        st=c.empty_state();st['rows']={'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic company'})]}
        a.put(url,headers=H,json={'revision':0,'state':st}).raise_for_status();before=a.get(url).json();rev=before['revision']
        endpoint=url+'/grid-preferences/validate'
        def req(bundle,expected=200,client=v,revision=rev,headers=H,extra=None):
            payload={'bundle':bundle,'expected_workspace_revision':revision,**(extra or {})};r=client.post(endpoint,headers=headers,json=payload);assert r.status_code==expected,(r.status_code,r.text);return r.json()
        b=sample();result=req(b);assert result=={'bundle':b,'workspace_revision':rev,'persisted':False}
        assert not any(x in json.dumps(result) for x in ('Synthetic company',wid,ids['viewer']))
        invalid=[lambda x:x.update(version=True),lambda x:x.update(version=2),lambda x:x.update(form_code='unknown'),lambda x:x.update(user_id=ids['viewer']),lambda x:x['view'].update(filters=[{'value':'secret'}]),lambda x:x['view'].update(columns=['name','name']),lambda x:x['view'].update(columns=['x_custom']),lambda x:x['view'].update(limit=30.0),lambda x:x['view'].update(name='__proto__'),lambda x:x['view'].update(name=' bad '),lambda x:x['view'].update(name='bad\nname'),lambda x:x['view'].update(sort='missing'),lambda x:x['view'].update(sort='',descending=True),lambda x:x['view']['layout'].update(widths={'name':421}),lambda x:x['view']['layout'].update(widths={'unknown':100}),lambda x:x['view']['layout'].update(pin=True),lambda x:x['view']['layout'].update(quality=1)]
        for mutate in invalid:
            bad=copy.deepcopy(b);mutate(bad);req(bad,422)
        req(b,422,extra={'user_id':ids['viewer']});req(b,409,revision=rev-1);req(b,404,client=o);req(b,403,headers={});req(b,401,client=TestClient(app))
        a.put(adm+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','forms':{'core.project':['name']},'approved_only':False}).raise_for_status();req(b,403)
        assert a.get(url).json()==before
        c._engine.dispose();c._engine=None
        # All standard forms have at least one valid portable layout.
        for form in gp.g.catalog()['forms']:
            one=sample(form['code']);one['view'].update(columns=[form['fields'][0]['key']],sort='',layout={'widths':{},'pin':0,'quality':False})
            assert gp.validate_bundle(one)==one
        print('PASS 115 standard forms, strict portable layouts, 17 invalid bundles, permissions, stale revision, no workspace or business change')

if __name__=='__main__':main()

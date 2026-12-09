"""RC04.5: API scope, roles, allowlisted navigation, and metadata-only contract."""
import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.server import app
from tests.test_business_integration_rc7 import setup,H,grant


def main():
    with tempfile.TemporaryDirectory() as td:
        _,ids,cl,wid,url,adm,_=setup(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')]
        anon=TestClient(app);api=url+'/workbench';page='/workspace/'+wid+'/workbench';checks=[]
        def check(n,b):
            assert b,n
            checks.append(n)
        for path in (api,page):
            check('anonymous '+path,anon.get(path).status_code==401)
            check('unassigned '+path,o.get(path).status_code==404)
        r=e.get(api);r.raise_for_status();d=r.json();check('authenticated metadata',d['scope']=='authenticated_pilot_workbench' and d['role']=='editor')
        check('no cache API',r.headers['cache-control']=='no-store');check('no cache page',e.get(page).headers['cache-control']=='no-store')
        check('catalogue',sum(x['standard'] for x in d['forms'])==115 and len(d['families'])==20)
        check('form year scope',d['years']==[{'id':'fy','label':'2026'}] and next(f for f in d['forms'] if f['code']=='accounting.balance_line')['requires_year'] and not next(f for f in d['forms'] if f['code']=='core.project')['requires_year'])
        check('six profiles',len(d['groups'])==6 and set().union(*(set(g['families']) for g in d['groups']))=={f['code'] for f in d['families']})
        paths={r.path for r in app.routes if hasattr(r,'path')};w=[x['id'] for x in d['windows']]
        check('registered unique windows',len(w)==len(set(w)) and all('/workspace/{workspace_id}/'+p in paths for p in w))
        check('no business rows or identity',not any(x in r.text for x in ['SECRET-','row-secret','1000.00',ids['editor']]) and 'state' not in d and 'fields' not in d['forms'][0])
        check('stable local namespace',len(d['preference_scope'])==64 and e.get(api).json()['preference_scope']==d['preference_scope'])
        vd=v.get(api).json();check('user namespace isolation',vd['preference_scope']!=d['preference_scope']);check('viewer no edit',not any(x['can_create'] or x['can_edit'] for x in vd['forms']))
        check('editor draft rights',sum(x['can_edit'] for x in d['forms'])==6)
        check('no write route',e.put(api,headers=H,json={}).status_code==405 and e.post(api,headers=H,json={}).status_code==405)
        check('revision unchanged',a.get(url).json()['revision']==d['revision'])
        w2=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Second dossier fictif'}).json()['id'];a.put('/api/collab/admin/workspaces/'+w2+'/members',headers=H,json={'user_id':ids['editor'],'role':'editor'}).raise_for_status();d2=e.get('/api/collab/workspaces/'+w2+'/workbench').json()
        check('workspace isolation',d2['preference_scope']!=d['preference_scope'] and not d2['years']);check('no normalized access',not d['production_authorized'] and not d['normalized_v5_connected'] and d['preferences_storage']=='browser_local_only')
        for p in ['form-center','accounting-center','commercial-center','management-center','finance-center']:
            check('return link '+p,'/workbench' in e.get('/workspace/'+wid+'/'+p).text)
        check('portal link','/workbench' in e.get('/collaboration').text)
        a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{}}).raise_for_status();check('write restrictions immediate',not any(x['can_create'] or x['can_edit'] for x in e.get(api).json()['forms']))
        grant(a,adm,ids['editor']);check('filtered API denied',e.get(api).status_code==403);check('filtered page denied',e.get(page).status_code==403);check('filtered original page',e.get('/workspace/'+wid+'/read').status_code==200)
        print(f'PASS RC04.5 API: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

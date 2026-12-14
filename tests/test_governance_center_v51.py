"""V5.1 governance cockpit: scope, read rights and documentary counts."""
import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.server import app
from backend import governance_center as gc, grid_query as g
from tests.test_business_integration_rc7 import setup,H,grant


def main():
    state={'rows':{'risk.register':[
        {'id':'a','company':'co','status':'approved','values':{'label':'PRIVATE'}},
        {'id':'b','company':'co','status':'draft','year':'fy2'},
        {'id':'c','company':'other','status':'approved'},
        {'id':'d','company':'co','status':'approved','deleted':True},
        {'id':'e','company':'co','status':'unexpected'}],
        'legal.litigation':[{'id':'f','company':'co','status':'submitted'}]}}
    inv=gc.inventory(state,'co',g.catalog())
    rows={r['form']:r for x in inv for r in x['registers']}
    assert len(rows)==14 and len(inv)==3
    assert rows['risk.register']['statuses']=={'draft':1,'submitted':0,'reviewed':0,'approved':1,'other':1}
    assert rows['risk.register']['count']==3 and rows['legal.litigation']['count']==1
    assert not rows['core.shareholder']['requires_year'] and rows['risk.register']['requires_year']
    assert 'PRIVATE' not in str(inv) and all(set(r)=={'form','label','requires_year','count','statuses'} for r in rows.values())
    assert all(r['count']==0 for x in gc.inventory(state,None,g.catalog()) for r in x['registers'])
    with tempfile.TemporaryDirectory() as td:
        _,ids,cl,wid,url,adm,_=setup(td)
        a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];anon=TestClient(app)
        api=url+'/governance-center';page='/workspace/'+wid+'/governance-center'
        before=a.get(url).json()['revision']
        for target in (api,page):
            assert anon.get(target).status_code==401 and o.get(target).status_code==404
            for client in (e,v):
                r=client.get(target);assert r.status_code==200 and r.headers['cache-control']=='no-store'
        d=v.get(api).json()
        assert d['scope']=='authenticated_pilot_governance' and d['role']=='viewer' and d['all_years']
        assert d['revision']==before and d['years']==[{'id':'fy','label':'2026'}]
        assert not any(d[k] for k in ('normalized_v5_connected','production_authorized','legal_compliance_certified','risk_assessment_certified'))
        assert sum(len(x['registers']) for x in d['groups'])==14
        assert 'values' not in d and 'state' not in d
        assert e.post(api,headers=H,json={}).status_code==405
        assert any(w['id']=='governance-center' for w in e.get(url+'/workbench').json()['windows'])
        assert a.get(url).json()['revision']==before
        grant(a,adm,ids['editor'])
        assert e.get(api).status_code==403 and e.get(page).status_code==403
        assert e.get('/workspace/'+wid+'/read').status_code==200
    print('PASS V5.1 governance cockpit: 14 registers, scope, documentary counts, API permissions and no mutations')


if __name__=='__main__':main()

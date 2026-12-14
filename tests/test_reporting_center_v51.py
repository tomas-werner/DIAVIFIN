"""V5.1 reporting: documentary controls and access, no consolidation."""
import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.server import app
from backend import reporting_center as m, grid_query as g
from tests.test_business_integration_rc7 import setup,H,grant


def row(rid, values=None, company='co', **extra):
    return dict(id=rid,company=company,status='draft',values=values or {},**extra)


def main():
    cat=g.catalog();forms={f['code']:f for f in cat['forms']}
    for code,links in m.REFERENCES.items():
        fields={f['key']:f for f in forms[code]['fields']}
        assert all(fields[k]['type']=='relation' and fields[k]['required'] and target in forms for k,target in links.items())
    state={'rows':{
        'core.period':[row('p'),row('p-other',company='other')],
        'reporting.kpi_definition':[row('kpi'),row('kpi2',deleted=True)],
        'reporting.kpi_result':[row('good',{'period_id':'p','kpi_definition_id':'kpi'}),
                                row('missing',{'period_id':'p'}),
                                row('foreign-link',{'period_id':'p-other','kpi_definition_id':'kpi2'}),
                                row('outside',company='other'),row('archived',deleted=True)],
        'sector.intercompany_transaction':[row('ic',{'period_id':'p','counterparty_company_id':'other'})],
        'local.group_package':[row('pack',{'period_id':'p'})],
        'local.group_elimination':[row('elim')],
        'workflow.review_event':[row('event',{'record_id':'absent'})],
        'local.collaborator':[row('private-user',company='')]}}
    inv=m.inventory(state,'co',cat)
    registers={r['form']:r for x in inv for r in x['registers']}
    assert len(inv)==4 and len(registers)==13
    assert registers['reporting.kpi_result']['relations']==dict(checked_links=6,missing_links=1,unresolved_links=2,rows_with_issues=2)
    assert registers['sector.intercompany_transaction']['relations']==dict(checked_links=1,missing_links=0,unresolved_links=0,rows_with_issues=0)
    assert registers['local.group_elimination']['relations']['missing_links']==1
    assert 'relations' not in registers['workflow.review_event'] and 'local.collaborator' not in registers
    assert 'private-user' not in str(inv) and 'foreign-link' not in str(inv)
    assert all(r['count']==0 for x in m.inventory(state,None,cat) for r in x['registers'])
    with tempfile.TemporaryDirectory() as td:
        _,ids,cl,wid,url,adm,_=setup(td)
        a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];anon=TestClient(app)
        api=url+'/reporting-center';page='/workspace/'+wid+'/reporting-center'
        before=a.get(url).json()['revision']
        for target in (api,page):
            assert anon.get(target).status_code==401 and o.get(target).status_code==404
            for client in (e,v):
                response=client.get(target);assert response.status_code==200 and response.headers['cache-control']=='no-store'
        d=v.get(api).json()
        assert d['scope']=='authenticated_pilot_reporting_register' and d['role']=='viewer' and d['all_years']
        assert d['revision']==before and d['years']==[{'id':'fy','label':'2026'}]
        assert not any(d[k] for k in ('normalized_v5_connected','production_authorized','kpi_recalculated','consolidation_certified','review_history_verified'))
        assert sum(len(x['registers']) for x in d['groups'])==13
        assert 'values' not in d and 'state' not in d
        assert e.post(api,headers=H,json={}).status_code==405
        assert any(w['id']=='reporting-center' for w in e.get(url+'/workbench').json()['windows'])
        assert a.get(url).json()['revision']==before
        grant(a,adm,ids['editor'])
        assert e.get(api).status_code==403 and e.get(page).status_code==403
        assert e.get('/workspace/'+wid+'/read').status_code==200
    print('PASS V5.1 reporting cockpit: 13 registers, reference checks, scope and no mutation')


if __name__=='__main__':main()

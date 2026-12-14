"""V5.1 remaining company registers: reference diagnostics and access."""
import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.server import app
from backend import analysis_data_center as m, grid_query as g, form_center as fc
from tests.test_business_integration_rc7 import setup,H,grant


def row(rid, values=None, company='co', **extra):
    return dict(id=rid,company=company,status='draft',values=values or {},**extra)


def main():
    cat=g.catalog();forms={f['code']:f for f in cat['forms']}
    assert len(fc.REGISTER_ONLY)==6 and all(not forms[code].get('company') for code in fc.REGISTER_ONLY)
    for code,links in m.REFERENCES.items():
        fields={f['key']:f for f in forms[code]['fields']}
        assert all(fields[k]['type']=='relation' and fields[k]['required'] and target in forms for k,target in links.items())
    state={'rows':{
        'core.period':[row('p'),row('p-other',company='other')],
        'accounting.account':[row('account'),row('deleted',deleted=True)],
        'accounting.adjustment':[row('good',{'period_id':'p','account_id':'account'}),
                                 row('missing',{'period_id':'p'}),row('bad',{'period_id':'p-other','account_id':'deleted'}),
                                 row('outside',company='other'),row('archived',deleted=True)],
        'core.project':[row('project')],
        'sector.service_metric':[row('svc',{'project_id':'project','period_id':'p'})],
        'tax.vat_detail':[row('vat',{'period_id':'p','invoice_line_id':'not-checked'})],
        'operations.hr_metric':[row('hr',{'period_id':'absent'})],
        'core.establishment':[row('office')],
        'local.collaborator':[row('private-user',company='')]}}
    inv=m.inventory(state,'co',cat)
    registers={r['form']:r for x in inv for r in x['registers']}
    assert len(inv)==4 and len(registers)==9
    assert registers['accounting.adjustment']['relations']==dict(checked_links=6,missing_links=1,unresolved_links=2,rows_with_issues=2)
    assert registers['sector.service_metric']['relations']==dict(checked_links=2,missing_links=0,unresolved_links=0,rows_with_issues=0)
    assert registers['tax.vat_detail']['relations']['checked_links']==1
    assert registers['operations.hr_metric']['relations']['unresolved_links']==1
    assert not registers['core.establishment']['requires_year']
    assert 'private-user' not in str(inv) and 'local.collaborator' not in registers
    assert all(r['count']==0 for x in m.inventory(state,None,cat) for r in x['registers'])
    with tempfile.TemporaryDirectory() as td:
        _,ids,cl,wid,url,adm,_=setup(td)
        a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];anon=TestClient(app)
        api=url+'/analysis-data-center';page='/workspace/'+wid+'/analysis-data-center'
        before=a.get(url).json()['revision']
        for target in (api,page):
            assert anon.get(target).status_code==401 and o.get(target).status_code==404
            for client in (e,v):
                response=client.get(target);assert response.status_code==200 and response.headers['cache-control']=='no-store'
        d=v.get(api).json()
        assert d['scope']=='authenticated_pilot_analysis_data_register' and d['role']=='viewer' and d['all_years']
        assert d['revision']==before and d['years']==[{'id':'fy','label':'2026'}]
        assert not any(d[k] for k in ('normalized_v5_connected','production_authorized','adjustments_posted','tax_filing_certified','operational_metrics_recalculated'))
        assert sum(len(x['registers']) for x in d['groups'])==9
        assert 'values' not in d and 'state' not in d
        assert e.post(api,headers=H,json={}).status_code==405
        assert any(w['id']=='analysis-data-center' for w in e.get(url+'/workbench').json()['windows'])
        assert a.get(url).json()['revision']==before
        grant(a,adm,ids['editor'])
        assert e.get(api).status_code==403 and e.get(page).status_code==403
        assert e.get('/workspace/'+wid+'/read').status_code==200
    print('PASS V5.1 data quality cockpit: 9 company registers, 6 reference-only dispositions, scope and no mutation')


if __name__=='__main__':main()

"""V5.1 operations: reference diagnostics, company scope and access contract."""
import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.server import app
from backend import operations_center as m, grid_query as g
from tests.test_business_integration_rc7 import setup,H,grant


def row(rid, values=None, company='co', **extra):
    return dict(id=rid,company=company,status='draft',values=values or {},**extra)


def main():
    cat=g.catalog();forms={f['code']:f for f in cat['forms']}
    for code,links in m.REFERENCES.items():
        fields={f['key']:f for f in forms[code]['fields']}
        assert all(fields[k]['type']=='relation' and fields[k]['required'] and target in forms for k,target in links.items())
    state={'rows':{
        'operations.item':[row('item'),row('deleted',deleted=True),row('foreign',company='other'),row('ambiguous'),row('ambiguous')],
        'operations.order_header':[row('order',{'party_id':'party'})],
        'operations.party':[row('party')],
        'operations.order_line':[row('good',{'order_id':'order','item_id':'item'}),
                                 row('missing',{'order_id':'order'}),row('bad',{'order_id':'party','item_id':'foreign'}),
                                 row('deleted-link',{'order_id':'order','item_id':'deleted'}),
                                 row('ambiguous-link',{'order_id':'order','item_id':'ambiguous'}),
                                 row('not-text',{'order_id':'order','item_id':123}),
                                 row('outside',company='other'),row('archived',deleted=True)],
        'treasury.financing':[row('loan')],
        'treasury.debt_schedule':[row('schedule',{'financing_id':'loan'})],
        'treasury.debt_payment':[row('allocation',{'schedule_id':'schedule','payment_id':'absent'})]}}
    checks=m.relation_checks(state,'co')
    assert checks['operations.order_line']==dict(checked_links=12,missing_links=1,unresolved_links=5,rows_with_issues=5)
    assert checks['treasury.debt_schedule']==dict(checked_links=1,missing_links=0,unresolved_links=0,rows_with_issues=0)
    assert checks['treasury.debt_payment']==dict(checked_links=2,missing_links=0,unresolved_links=1,rows_with_issues=1)
    assert checks['operations.stock_movement']['checked_links']==0
    assert all(x['checked_links']==0 for x in m.relation_checks(state,None).values())
    inv=m.inventory(state,'co',cat)
    assert len(inv)==4 and sum(len(x['registers']) for x in inv)==15
    assert 'foreign' not in str(inv) and 'ambiguous-link' not in str(inv)
    with tempfile.TemporaryDirectory() as td:
        _,ids,cl,wid,url,adm,_=setup(td)
        a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];anon=TestClient(app)
        api=url+'/operations-center';page='/workspace/'+wid+'/operations-center'
        before=a.get(url).json()['revision']
        for target in (api,page):
            assert anon.get(target).status_code==401 and o.get(target).status_code==404
            for client in (e,v):
                response=client.get(target);assert response.status_code==200 and response.headers['cache-control']=='no-store'
        d=v.get(api).json()
        assert d['scope']=='authenticated_pilot_operations_register' and d['role']=='viewer' and d['all_years']
        assert d['revision']==before and d['years']==[{'id':'fy','label':'2026'}]
        assert not any(d[k] for k in ('normalized_v5_connected','production_authorized','inventory_valuation_certified','debt_balance_certified','bank_reconciliation_certified'))
        assert sum(len(x['registers']) for x in d['groups'])==15
        assert 'values' not in d and 'state' not in d
        assert e.post(api,headers=H,json={}).status_code==405
        assert any(w['id']=='operations-center' for w in e.get(url+'/workbench').json()['windows'])
        assert a.get(url).json()['revision']==before
        grant(a,adm,ids['editor'])
        assert e.get(api).status_code==403 and e.get(page).status_code==403
        assert e.get('/workspace/'+wid+'/read').status_code==200
    print('PASS V5.1 operations cockpit: 15 registers, mandatory references, scope, authorization and no mutation')


if __name__=='__main__':main()

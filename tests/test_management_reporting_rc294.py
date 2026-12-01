"""Synthetic end-to-end report, relational exports, freshness and authorization."""
import csv, io, json, sys, tempfile, zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from openpyxl import load_workbook
from tests.test_group_review_rc293 import fixture
from tests.test_business_integration_rc7 import B,H
from tests.test_financial_analysis_rc291 import generate,add_year
from backend.management_reporting import SCHEMA,numeric
BASE=B+'/management-reporting'

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,(w1,w2),(u1,u2),req=fixture(td);a,v,o=[cl[k] for k in ('admin','viewer','outside')]
    body={'selections':[{k:s[k] for k in ('workspace_id','receipt_id')} for s in req['members']]}
    def post(data,status=200,path='/report',client=v):
        r=client.post(BASE+path,headers=H,json=data);assert r.status_code==status,(r.status_code,r.text[:800],status);return r
    assert {x['id'] for x in v.get(BASE+'/workspaces').json()}=={w1,w2};assert o.get(BASE+'/workspaces').json()==[]
    before=[a.get(u).json()['revision'] for u in (u1,u2)]
    d=post(body).json();assert [a.get(u).json()['revision'] for u in (u1,u2)]==before
    assert d['summary']['workspaces']==2 and d['summary']['indicators']==68 and d['summary']['unapproved_sources']==2
    src={x['source_id']:x for x in d['tables']['Sources']};facts=d['tables']['Indicateurs'];assert all(x['basis']=='actual_analytical' for x in facts)
    assert {x['value_exact'] for x in facts if x['code']=='CA'}=={'1100.0000','1000.0000'}
    assert len({x['comparison_key'] for x in facts if x['code']=='CA'})==1
    assert all(x['value'] is None and x['value_exact'] is None and x['reason'] for x in facts if x['code'] in ('CAF','DSCR','ROIC','DELAIS'))
    assert all(x['source_state']=='analytical_draft' for x in src.values());assert post({'selections':body['selections'][::-1]}).json()['digest']==d['digest']
    assert numeric('900719925474.0991') is None and numeric('900719925474.0000')=='900719925474.0000' and numeric('-1.2345')=='-1.2345'
    ex={**body,'expected_digest':d['digest']};r=post({**ex,'format':'csv'},path='/export');tables={}
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        m=json.loads(z.read('manifest.json'));assert m['digest']==d['digest'];assert set(z.namelist())=={x+'.csv' for x in SCHEMA}|{'manifest.json'}
        for name,fields in SCHEMA.items():
            rd=csv.DictReader(io.StringIO(z.read(name+'.csv').decode('utf-8-sig')),delimiter=';');assert rd.fieldnames==['dataset_digest',*fields];tables[name]=list(rd)
            assert all(x['dataset_digest']==d['digest'] for x in tables[name]) and len(tables[name])==m['row_counts'][name]
    assert len(tables['Etats'])==86 and len(tables['Comptes'])==11 and len(tables['Indicateurs'])==68
    assert any(x['workspace_label'].startswith("'=") for x in tables['Sources'])
    fs={x['fact_id']:x for x in tables['Indicateurs']};ac={x['account_key']:x for x in tables['Comptes']}
    assert len(ac)==11 and len(fs)==68
    links=tables['Tracabilite'];assert len({(x['fact_id'],x['account_key']) for x in links})==len(links)
    assert all(fs[x['fact_id']]['source_id']==ac[x['account_key']]['source_id']==x['source_id'] for x in links)
    assert all(int(x['source_count'])==sum(y['fact_id']==x['fact_id'] for y in links) for x in fs.values())
    r=post({**ex,'format':'xlsx'},path='/export');wb=load_workbook(io.BytesIO(r.content),data_only=False)
    assert wb.sheetnames==['Notice',*SCHEMA]
    for name in SCHEMA:
        sh=wb[name];assert sh.max_row==len(tables[name])+1 and sh.freeze_panes=='C2';assert all(cell.data_type!='f' for cells in sh for cell in cells)
        assert sh.max_row==1 or 'T_'+name in sh.tables
    sh=wb['Indicateurs'];idx={cell.value:cell.column for cell in sh[1]};n=next(i for i in range(2,sh.max_row+1) if sh.cell(i,idx['code']).value=='CA');assert sh.cell(n,idx['value']).data_type=='n' and sh.cell(n,idx['value_exact']).data_type=='s'
    assert sh.cell(n,idx['value']).value in (1000,1100)
    assert any(cell.value=='=Fictive B' and cell.data_type=='s' for cells in wb['Sources'] for cell in cells)
    post({'selections':[body['selections'][0]]*2},422);post(body,404,client=o);post({**ex,'expected_digest':'0'*64},409,path='/export');assert v.post(BASE+'/report',json=body).status_code==403
    # Different periods are allowed to be shown side by side, never assigned a common comparison key.
    older=generate(a,cl['editor'],u2,add_year(a,u2,2025,'2025-12-31',800,300));d2=post({'selections':[body['selections'][0],{**body['selections'][1],'receipt_id':older}]}).json();assert len({x['comparison_key'] for x in d2['tables']['Indicateurs'] if x['code']=='CA'})==2
    post(ex,409,path='/export')
    a.put(B+'/admin/workspaces/'+w2+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{'accounting.statement_line':['amount']}}).raise_for_status();assert {x['id'] for x in v.get(BASE+'/workspaces').json()}=={w1};post(body,403);post(ex,403,path='/export')
    s=a.get(u1).json();s['state']['rows']['accounting.balance_line'][0]['values']['closing_debit']='799';a.put(u1,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();post(body,409,client=a)
    print('PASS RC29.4: 2 dossiers, 68 indicators, 6 CSV tables, workbook typed cells, exact values, joins, no formula injection, no write, date compatibility, permissions and stale receipts.')
if __name__=='__main__':main()

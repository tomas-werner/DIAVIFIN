import copy
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from backend import normalized_budget_api_recipe as a

def dossier():
    lines=[]
    for month in range(1,13):
        for account in range(44):
            lines.append({'line_id':str(len(lines)+1),'period':f'2027-{month:02}-01','account_code':f'{6 if account<30 else 7}{account:09}', 'account_name':f'Account {account}','project_code':'P','project_name':'Project','cost_center_code':'C','cost_center_name':'Center','plan_type':'budget','amount':'1234.56' if account<30 else '-5678.90','justification':None})
    return {'code':'B2027','label':'Synthetic budget','revision':1,'start_date':'2027-01-01','end_date':'2027-12-31','currency_code':'MAD','coverage_certified':False,'lines':lines}

def test_volume():
    d=dossier();assert a.check_dossier(d,528)==d

@pytest.mark.parametrize('key,val',[('amount',0),('amount','0'),('amount','-0.00'),('amount','1.001'),('amount','NaN'),('account_code','6111'),('account_code','5141000000'),('period','2028-01-01'),('period','2027-01-02'),('line_id','0'),('line_id',1),('project_name',None),('cost_center_code',None),('plan_type','actual'),('justification',True),('account_name','')])
def test_invalid_line(key,val):
    d=dossier();d['lines'][0][key]=val
    with pytest.raises(a.RecipeFailure):a.check_dossier(d,528)

@pytest.mark.parametrize('change',[{'coverage_certified':True},{'currency_code':'EUR'},{'revision':True},{'start_date':'2027-01-02'},{'end_date':'2027-12-30'},{'end_date':'2028-01-31'}])
def test_invalid_header(change):
    d={**dossier(),**change}
    with pytest.raises(a.RecipeFailure):a.check_dossier(d,528)

def test_duplicate_id():
    d=dossier();d['lines'][1]['line_id']=d['lines'][0]['line_id']
    with pytest.raises(a.RecipeFailure):a.check_dossier(d,528)

def test_duplicate_grain():
    d=dossier();d['lines'][1]={**d['lines'][0],'line_id':'2'}
    with pytest.raises(a.RecipeFailure):a.check_dossier(d,528)

def test_reference_conflict():
    d=dossier();d['lines'][44]['account_name']='Different label'
    with pytest.raises(a.RecipeFailure):a.check_dossier(d,528)

def test_missing_or_extra_lines():
    d=dossier()
    for n in (527,529):
        with pytest.raises(a.RecipeFailure):a.check_dossier(d,n)

def test_valid_unallocated_zero_and_large_amount():
    d=dossier();d['lines'][0].update(project_code=None,project_name=None,amount='0.00');d['lines'][1]['amount']='9999999999999999.99'
    assert a.check_dossier(d,528)==d

def test_preview_and_historical_receipt():
    d=dossier();h='a'*64
    p={'version':1,'status':'draft','line_count':528,'fingerprint':h,'cycle':None,'cycle_state':None,'submitted_fingerprint':None,'production_authorized':False,'dossier':d}
    assert a.check_result('preview',a.Selection(company_id=1,scenario_id=2),p)==p
    r={'cycle':2,'state':'approved','fingerprint':h,'line_count':528,'events':[{'action':name,'actor_id':str(i),'event_at':f'2027-01-01T00:0{i}:00+00:00'} for i,name in enumerate(('submit','review','approve'),1)],'production_authorized':False,'dossier':copy.deepcopy(d)}
    assert a.check_result('receipt',a.Receipt(company_id=1,scenario_id=2,cycle=2),r)==r
    p['dossier']['lines'][0]['amount']='0.00';assert r['dossier']['lines'][0]['amount']=='1234.56'
    del p['dossier']
    with pytest.raises(a.RecipeFailure):a.check_result('preview',a.Selection(company_id=1,scenario_id=2),p)


def comparison_fixture():
    body=a.MonthlyComparison(company_id=1,scenario_id=2,cycle=1,period='2028-01-01',plan_type='budget')
    base={'account_name':'Synthetic','project_code':'P','cost_center_code':'C','budget_line_id':None,
        'budget':None,'actual':None,'actual_debit':None,'actual_credit':None,'delta':None,'delta_pct':None,
        'assessment':None,'actual_line_ids':[]}
    rows=[dict(base,account_code='6111000000',budget_line_id='1',budget='200.00',actual='250.00',
        actual_debit='250.00',actual_credit='0.00',delta='50.00',delta_pct='25.00',state='comparable',
        assessment='unfavorable',actual_line_ids=['11']),
        dict(base,account_code='7111000000',budget_line_id='2',budget='-300.00',actual='-400.00',
        actual_debit='0.00',actual_credit='400.00',delta='-100.00',delta_pct='-33.33',state='comparable',
        assessment='favorable',actual_line_ids=['12']),
        dict(base,account_code='6122000000',budget_line_id='3',budget='0.00',actual='30.00',
        actual_debit='30.00',actual_credit='0.00',delta='30.00',state='comparable',assessment='unfavorable',actual_line_ids=['13']),
        dict(base,account_code='6133000000',budget_line_id='4',budget='50.00',state='budget_only'),
        dict(base,account_code='6144000000',actual='7.00',actual_debit='7.00',actual_credit='0.00',state='actual_only',actual_line_ids=['14'])]
    return body,{'company_id':'1','scenario_id':'2','cycle':1,'period':body.period,'plan_type':'budget',
        'currency':'MAD','signed_convention':'debit_minus_credit','posted_entries':4,'excluded_opening_closing_entries':0,
        'approved_fingerprint':'a'*64,'ledger_fingerprint':'b'*64,'fingerprint':'c'*64,'production_authorized':False,
        'actual_completeness_confirmed':False,'source_workflow_certified':False,'rows':rows,
        'counts':{'comparable':3,'budget_only':1,'actual_only':1},
        'comparable_totals':{'budget':'-100.00','actual':'-120.00','delta':'-20.00'}}


def test_comparison_contract():
    body,r=comparison_fixture()
    assert a.check_result('comparison',body,r)==r
    for change in (
        lambda x:x.update(company_id='2'),lambda x:x.update(actual_completeness_confirmed=True),
        lambda x:x.update(posted_entries=0),
        lambda x:x['rows'][0].update(account_code='61110000'),lambda x:x['rows'][0].update(delta='999.00'),
        lambda x:x['rows'][0].update(actual=250.00),lambda x:x['rows'][2].update(delta_pct='0.00'),
        lambda x:x['rows'][0].update(delta_pct='999.00'),lambda x:x['rows'][1].update(delta_pct='33.33'),
        lambda x:x['rows'][0].update(delta_pct=None),
        lambda x:x['rows'][3].update(actual='0.00'),lambda x:x['rows'][1].update(actual_line_ids=['11']),
        lambda x:x['counts'].update(comparable=True),lambda x:x['comparable_totals'].update(actual='999.00'),
        lambda x:x['rows'].append(copy.deepcopy(x['rows'][0])),
    ):
        altered=copy.deepcopy(r);change(altered)
        with pytest.raises(a.RecipeFailure):a.check_result('comparison',body,altered)
    r['rows']=[r['rows'][3]];r['counts']={'comparable':0,'budget_only':1,'actual_only':0}
    r['comparable_totals']={'budget':None,'actual':None,'delta':None}
    assert a.check_result('comparison',body,r)==r
    # With no observed actuals, zero posted entries and balance-sheet-only
    # entries are both valid; missing actuals must not be interpreted as zero.
    r['posted_entries']=0
    assert a.check_comparison(body,r)==r
    with pytest.raises(a.RecipeFailure):a.check_comparison(body,None)


@pytest.mark.parametrize('budget,actual,percentage',[
    ('200.00','270.01','35.01'),
    ('-200.00','-270.01','-35.01'),
    ('200.00','199.99','-0.01'),
    ('1000.00','999.99','0.00'),
    ('-300.00','-400.00','-33.33'),
    ('200.00','200.00','0.00'),
    ('0.00','30.00',None),
    ('9999999999999999.99','10000000000000000.00','0.00'),
])
def test_comparison_percentage_exact_rounding(budget,actual,percentage):
    from decimal import Decimal
    body,report=comparison_fixture()
    row=report['rows'][0]
    b,act=Decimal(budget),Decimal(actual)
    delta=act-b
    row.update(budget=budget,actual=actual,actual_debit=f'{max(act,Decimal(0)):.2f}',
               actual_credit=f'{max(-act,Decimal(0)):.2f}',delta=f'{delta:.2f}',
               delta_pct=percentage,assessment='favorable' if delta<0 else 'unfavorable' if delta>0 else 'on_budget')
    report['rows']=[row];report['counts']={'comparable':1,'budget_only':0,'actual_only':0}
    report['comparable_totals']={'budget':budget,'actual':actual,'delta':f'{delta:.2f}'}
    assert a.check_comparison(body,report)==report
    row['delta_pct']='999.00' if percentage is None else f'{Decimal(percentage)+Decimal("0.01"):.2f}'
    with pytest.raises(a.RecipeFailure):a.check_comparison(body,report)


def test_comparison_http_contract():
    # Synthetic response tests the adapter only, not physical PostgreSQL.
    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient
    body,r=comparison_fixture()
    def auth(x_auth:str=Header(default='')):
        if x_auth!='synthetic':raise HTTPException(401)
        return 'analyst'
    def guard(x_csrf:str=Header(default='')):
        if x_csrf!='synthetic':raise HTTPException(403)
    def bind(user,co,sc):
        return a.Binding(co,sc,'v5_approval_'+'a'*16,'b'*48,5432) if (co,sc)==(1,2) else None
    def service(binding,kind,request):
        assert kind=='comparison'
        return r
    app=FastAPI();app.include_router(a.create_router(authenticate=auth,write_guard=guard,resolve_binding=bind,service=service))
    with TestClient(app) as c:
        route='/api/recipe/normalized-budget/comparison';payload=body.model_dump();headers={'x-auth':'synthetic','x-csrf':'synthetic'}
        ok=c.post(route,json=payload,headers=headers)
        assert ok.status_code==200 and ok.headers['Cache-Control']=='no-store' and ok.json()['result']==r
        assert c.post(route,json=payload,headers={'x-csrf':'synthetic'}).status_code==401
        assert c.post(route,json=payload,headers={'x-auth':'synthetic'}).status_code==403
        assert c.post(route,json={**payload,'company_id':2},headers=headers).status_code==403
        for key,val in [('cycle',True),('period','2028-01-02'),('plan_type','actual')]:
            assert c.post(route,json={**payload,key:val},headers=headers).status_code==422
        r['rows'][0]['delta_pct']='999.00'
        assert c.post(route,json=payload,headers=headers).status_code==503
        r['rows'][0]['delta_pct']='25.00'
        r['posted_entries']=0
        assert c.post(route,json=payload,headers=headers).status_code==503
        r['posted_entries']=4
        r['source_workflow_certified']=True
        assert c.post(route,json=payload,headers=headers).status_code==503


def test_comparison_export_report_grain_and_fingerprints():
    from csv import DictReader
    from io import BytesIO, StringIO
    from zipfile import ZipFile

    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient
    from openpyxl import load_workbook

    body,r=comparison_fixture()
    r['rows'][0].update(actual='270.01',actual_debit='270.01',delta='70.01',delta_pct='35.01',
                        actual_line_ids=['9007199254740993','9007199254740994'])
    r['rows'].append(dict(r['rows'][-1],account_code='6111000000',project_code=None,cost_center_code=None,
                          actual='11.00',actual_debit='11.00',actual_line_ids=['15']))
    r['counts']['actual_only']=2
    r['comparable_totals'].update(actual='-99.99',delta='0.01')

    def auth(x_auth:str=Header(default='')):
        if x_auth!='synthetic':raise HTTPException(401)
        return 'analyst'

    def guard(x_csrf:str=Header(default='')):
        if x_csrf!='synthetic':raise HTTPException(403)

    def bind(user,co,sc):
        return a.Binding(co,sc,'v5_approval_'+'a'*16,'b'*48,5432) if (co,sc)==(1,2) else None

    def service(binding,kind,request):
        assert kind=='comparison' and type(request) is a.MonthlyComparison
        return r

    app=FastAPI()
    app.include_router(a.create_router(authenticate=auth,write_guard=guard,resolve_binding=bind,service=service))
    route='/api/recipe/normalized-budget/comparison/export'
    req={**body.model_dump(),'file_format':'csv','expected_fingerprint':r['fingerprint']}
    hdr={'x-auth':'synthetic','x-csrf':'synthetic'}
    with TestClient(app) as c:
        exported=c.post(route,json=req,headers=hdr)
        assert exported.status_code==200 and exported.headers['Cache-Control']=='no-store'
        assert exported.headers['content-type']=='application/zip'
        with ZipFile(BytesIO(exported.content)) as z:
            assert set(z.namelist())=={'Contexte.csv','Comparaison.csv','Justificatifs.csv'}
            def table(name):
                return list(DictReader(StringIO(z.read(name+'.csv').decode('utf-8-sig')),delimiter=';'))
            ctx={x['key']:x['value'] for x in table('Contexte')}
            for key in ('fingerprint','ledger_fingerprint','approved_fingerprint'):
                assert ctx[key]==r[key]
            assert (ctx['comparable_budget'],ctx['comparable_actual'],ctx['comparable_delta'])==('-100.00','-99.99','0.01')
            detail,links=table('Comparaison'),table('Justificatifs')
            assert len(detail)==len(links)==6
            assert [(x['account_code'],x['actual']) for x in detail if x['state']=='actual_only']==[
                ('6144000000','7.00'),('6111000000','11.00')]
            assert detail[-1]['project_code']==detail[-1]['cost_center_code']==''
            assert detail[2]['budget']=='0.00' and detail[3]['actual']==detail[3]['delta']==''
            assert detail[0]['actual']=='270.01'
            key=detail[0]['comparison_row_id']
            assert {x['actual_line_id'] for x in links if x['comparison_row_id']==key}==set(r['rows'][0]['actual_line_ids'])
            assert all(x['comparison_row_id']!=detail[3]['comparison_row_id'] for x in links)
        xlsx={**req,'file_format':'xlsx'}
        response=c.post(route,json=xlsx,headers=hdr)
        assert response.status_code==200
        wb=load_workbook(BytesIO(response.content),read_only=True)
        try:
            assert wb.sheetnames==['Contexte','Comparaison','Justificatifs']
            header,*raw=wb['Comparaison'].values
            def values(row):
                return {key:row[i] if i<len(row) else None for i,key in enumerate(header)}
            rows=[values(x) for x in raw]
            assert rows[0]['account_code']=='6111000000' and rows[0]['actual']=='270.01'
            assert rows[2]['budget']=='0.00' and rows[3]['actual'] is None
            assert [x[1] for x in list(wb['Justificatifs'].values)[1:3]]==r['rows'][0]['actual_line_ids']
        finally:
            wb.close()
        assert c.post(route,json={**req,'expected_fingerprint':'f'*64},headers=hdr).status_code==409
        assert c.post(route,json={**req,'company_id':2},headers=hdr).status_code==403
        assert c.post(route,json=req,headers={'x-csrf':'synthetic'}).status_code==401
        r['rows'][0]['account_name']='=1+1'
        assert c.post(route,json=req,headers=hdr).status_code==422
        response=c.post(route,json=xlsx,headers=hdr)
        assert response.status_code==200
        wb=load_workbook(BytesIO(response.content),read_only=True)
        try:
            label=list(wb['Comparaison'].rows)[1][2]
            assert label.data_type=='s' and label.value=='=1+1'
        finally:
            wb.close()

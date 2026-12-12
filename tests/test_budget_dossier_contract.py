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

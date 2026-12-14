"""Synthetic offline workbook, HTTP contract and transaction boundary tests."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from decimal import Decimal
from datetime import date
from types import SimpleNamespace, ModuleType
import sys
from zipfile import ZipFile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient
from openpyxl import Workbook
from backend import normalized_budget_api_recipe as a, budget_excel_recipe as x

S={'company_id':1,'scenario_id':2,'version':10}
H='c'*64
B=a.Binding(1,2,'v5_approval_'+'1'*16,'2'*48,54321)
HEAD={'x-test-user':'synthetic','x-test-csrf':'synthetic'}
ENV={'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_RECIPE_NO_DOTENV':'1'}

def lines(months=range(1,13),kind='budget'):
    return [{'period':f'2027-{m:02d}-01','account_code':str(6111000000+i),'project_code':'P','cost_center_code':'C',
             'plan_type':kind,'amount':'0.00' if i==0 else '-5.25' if i==1 else f'{100+i}.12','justification':None}
            for m in months for i in range(44)]

def result(n=528):
    return {'version':10+n,'inserted_count':n,'line_count':n,'fingerprint':H,'status':'draft','production_authorized':False}

def workbook(rows=None,mutate=None):
    w=Workbook();s=w.active;s.title='Budget';s.append(x.HEADERS)
    for r in lines() if rows is None else rows:s.append([r.get(k) for k in x.HEADERS])
    if mutate:mutate(w,s)
    f=BytesIO();w.save(f);w.close();return f.getvalue()

def client(override=None):
    seen=[]
    def auth(x_test_user:str=Header(default='')):
        if x_test_user!='synthetic':raise HTTPException(401,'Authentication required')
        return 'trusted-user'
    def guard(x_test_csrf:str=Header(default='')):
        if x_test_csrf!='synthetic':raise HTTPException(403,'Request forbidden')
    def resolve(user,c,s):
        assert user=='trusted-user'
        return B if (c,s)==(1,2) else None
    def service(binding,kind,body):
        assert binding==B and kind in ('append','append_idempotent');seen.append(body.model_dump())
        if isinstance(override,Exception):raise override
        default=result(len(body.rows))
        if kind=='append_idempotent':default['replayed']=False
        return deepcopy(override if override is not None else default)
    app=FastAPI();app.include_router(a.create_router(authenticate=auth,write_guard=guard,resolve_binding=resolve,service=service))
    return TestClient(app),seen

PATH='/api/recipe/normalized-budget/append'

@pytest.mark.parametrize('months,kind,n',[(range(1,13),'budget',528),(range(10,13),'forecast',132)])
def test_exact_workbook_and_http(months,kind,n):
    expected=lines(months,kind);body=x.prepare(workbook(expected),**S)
    assert body=={**S,'rows':expected} and len(body['rows'])==n
    assert sum(Decimal(r['amount']) for r in body['rows'])==sum(Decimal(r['amount']) for r in expected)
    c,calls=client();r=c.post(PATH,json=body,headers=HEAD)
    assert r.status_code==200 and r.headers['Cache-Control']=='no-store'
    assert r.json()=={'company_id':1,'scenario_id':2,'recipe_only':True,'result':result(n)} and calls==[body]
    assert B.login not in r.text and B.password not in r.text

@pytest.mark.parametrize('field,value',[('account_code',6111000000),('account_code','61110000'),('account_code','5141000000'),('account_code',' 6111000000'),('amount',None),('amount',0),('amount','0'),('amount','-0.00'),('amount','1.001'),('amount','1,25'),('amount','1e2'),('amount','10000000000000000.00'),('period','2027-13-01'),('period','2027-02-02'),('plan_type','actual'),('project_code',' '),('cost_center_code',' C '),('justification',True)])
def test_bad_row_rejected_in_both_channels(field,value):
    row={**lines()[:1][0],field:value}
    with pytest.raises(x.WorkbookRefused):x.prepare(workbook([row]),**S)
    c,calls=client();r=c.post(PATH,json={**S,'rows':[row]},headers=HEAD)
    assert r.status_code==422 and not calls and r.json()=={'detail':'Invalid recipe input'}

@pytest.mark.parametrize('mutate',[
    lambda w,s:setattr(s['F2'],'value','=1+2'),
    lambda w,s:setattr(s['B1'],'value','account'),
    lambda w,s:w.create_sheet('Extra'),
    lambda w,s:s.merge_cells('A2:B2'),
    lambda w,s:setattr(s.row_dimensions[2],'hidden',True),
    lambda w,s:setattr(s.column_dimensions['F'],'hidden',True),
    lambda w,s:setattr(s['B2'],'hyperlink','https://example.invalid'),
    lambda w,s:setattr(s,'title','Incorrect'),
    lambda w,s:setattr(s['H2'],'value','Extra'),
    lambda w,s:s.insert_rows(2),
])
def test_unsupported_workbook(mutate):
    with pytest.raises(x.WorkbookRefused):x.prepare(workbook(lines()[:1],mutate),**S)

@pytest.mark.parametrize('raw',[b'',b'not workbook',b'x'*(x.MAX_FILE+1)])
def test_bad_archive(raw):
    with pytest.raises(x.WorkbookRefused):x.prepare(raw,**S)

def test_macro_external_and_path_entries():
    source=workbook(lines()[:1])
    for name,payload in [('xl/vbaProject.bin',b'macro'),('../bad.xml',b'<x/>'),('xl/externalLinks/externalLink1.xml',b'<x/>'),('extra.xml',b'<!DOCTYPE x [<!ENTITY x SYSTEM "file:///etc/passwd">]><x>&x;</x>')]:
        out=BytesIO()
        with ZipFile(BytesIO(source)) as src, ZipFile(out,'w') as dst:
            for i in src.infolist():dst.writestr(i.filename,src.read(i))
            dst.writestr(name,payload)
        with pytest.raises(x.WorkbookRefused):x.prepare(out.getvalue(),**S)

@pytest.mark.parametrize('change',[{'rows':[]},{'rows':lines()[:1]*2},{'rows':lines()*3},{'version':True},{'company_id':'1'},{'password':'no-secret-echo'}])
def test_invalid_batch(change):
    c,calls=client();r=c.post(PATH,json={**S,'rows':lines()[:1],**change},headers=HEAD)
    assert r.status_code==422 and not calls and 'no-secret-echo' not in r.text

def test_duplicate_workbook():
    with pytest.raises(x.WorkbookRefused):x.prepare(workbook(lines()[:1]*2),**S)

def test_no_missing_amount_or_implicit_zero():
    row=lines()[:1][0];row.pop('amount')
    with pytest.raises(x.WorkbookRefused):x.prepare(workbook([row]),**S)
    assert x.prepare(workbook([{**row,'amount':'0.00'}]),**S)['rows'][0]['amount']=='0.00'

@pytest.mark.parametrize('headers,status',[({},403),({'x-test-csrf':'synthetic'},401),({'x-test-user':'synthetic'},403)])
def test_guard(headers,status):
    c,calls=client();r=c.post(PATH,json={**S,'rows':lines()[:1]},headers=headers)
    assert r.status_code==status and not calls

def test_scope():
    c,calls=client();r=c.post(PATH,json={**S,'company_id':3,'rows':lines()[:1]},headers=HEAD)
    assert r.status_code==403 and not calls

@pytest.mark.parametrize('change',[{'inserted_count':2},{'line_count':0},{'version':10},{'version':True},{'fingerprint':'bad'},{'status':'validated'},{'production_authorized':True},{'extra':0}])
def test_untrustworthy_sql_response(change):
    c,calls=client({**result(1),**change});r=c.post(PATH,json={**S,'rows':lines()[:1]},headers=HEAD)
    assert r.status_code==503 and len(calls)==1

@pytest.mark.parametrize('status',[403,409,422,503])
def test_redacted_sql_failure(status):
    c,calls=client(a.RecipeFailure(status));r=c.post(PATH,json={**S,'rows':lines()[:1]},headers=HEAD)
    assert r.status_code==status and len(calls)==1 and B.password not in r.text

# Driver simulation checks that validation runs before commit, not actual SQL behavior.
class DriverError(Exception):
    def __init__(self,state):self.sqlstate=state
class Cursor:
    def __init__(self,rows):self.rows=rows
    def fetchone(self):return self.rows[0] if self.rows else None
    def fetchall(self):return self.rows
class Jsonb:
    def __init__(self,obj):self.obj=obj
class Conn:
    def __init__(self,out,err=None):self.out=out;self.err=err;self.queries=[];self.committed=False;self.rolled_back=False
    def __enter__(self):return self
    def __exit__(self,typ,value,trace):self.committed=typ is None;self.rolled_back=typ is not None
    def execute(self,q,args=None):
        self.queries.append((q,args))
        if q.startswith('SET LOCAL'):return Cursor([])
        if 'FROM pg_roles WHERE rolname=session_user' in q:return Cursor([(a.DB,B.login,B.login,True,True,True)])
        if 'pg_has_role(session_user,oid' in q:return Cursor([(a.GROUP,)])
        if 'FROM pg_database WHERE datname=current_database()' in q:return Cursor([(True,)])
        if q in ('SELECT budget_v5_recipe.append_draft(%s,%s,%s,%s)','SELECT budget_v5_recipe.append_idempotent(%s,%s,%s,%s,%s)','SELECT budget_v5_recipe.create_scenario(%s,%s,%s,%s,%s,%s)','SELECT budget_v5_recipe.create_idempotent(%s,%s,%s,%s,%s,%s,%s)','SELECT budget_v5_recipe.revise(%s,%s,%s,%s,%s,%s,%s)','SELECT budget_v5_recipe.adjust_draft(%s,%s,%s,%s,%s,%s)','SELECT budget_v5_recipe.apply_workbook(%s,%s,%s,%s,%s,%s,%s,%s,%s)'):
            if self.err:raise self.err
            return Cursor([(self.out,)])
        raise AssertionError('Unexpected query')

def driver(monkeypatch,conn):
    calls=[]
    def connect(**kw):calls.append(kw);return conn
    pg=ModuleType('psycopg');pg.connect=connect;pg.Error=DriverError
    types=ModuleType('psycopg.types');js=ModuleType('psycopg.types.json');js.Jsonb=Jsonb
    for k,v in [('psycopg',pg),('psycopg.types',types),('psycopg.types.json',js)]:monkeypatch.setitem(sys.modules,k,v)
    return calls

def test_driver_parameterization_and_commit(monkeypatch):
    con=Conn(result(1));calls=driver(monkeypatch,con);body=a.AppendDraft(**S,rows=lines()[:1]);assert a.execute(B,'append',body,env=ENV)==result(1)
    assert con.committed and not con.rolled_back and calls[0]['host']==calls[0]['hostaddr']=='127.0.0.1' and calls[0]['dbname']==a.DB
    q,args=con.queries[-1];assert q.endswith('append_draft(%s,%s,%s,%s)') and args[:3]==(1,2,10) and args[3].obj==lines()[:1]

@pytest.mark.parametrize('out,err,status',[({**result(1),'version':10},None,503),(result(1),DriverError('PBA01'),409),(result(1),DriverError('42501'),403)])
def test_driver_rollback(monkeypatch,out,err,status):
    con=Conn(out,err);driver(monkeypatch,con)
    with pytest.raises(a.RecipeFailure) as ex:a.execute(B,'append',a.AppendDraft(**S,rows=lines()[:1]),env=ENV)
    assert ex.value.status==status and con.rolled_back and not con.committed

IDEMPOTENT_PATH='/api/recipe/normalized-budget/append-idempotent'
KEY='a'*32

@pytest.mark.parametrize('bad',[None,'','A'*32,'a'*31,'a'*33,'g'*32,123,True])
def test_bad_request_key(bad):
    c,calls=client()
    r=c.post(IDEMPOTENT_PATH,json={**S,'rows':lines()[:1],'request_key':bad},headers=HEAD)
    assert r.status_code==422 and not calls

@pytest.mark.parametrize('replayed',[True,False])
def test_idempotent_http_contract(replayed):
    payload={**S,'rows':lines()[:1],'request_key':KEY}
    c,calls=client({**result(1),'replayed':replayed})
    r=c.post(IDEMPOTENT_PATH,json=payload,headers=HEAD)
    assert r.status_code==200 and r.json()['result']['replayed'] is replayed and calls==[payload]
    assert r.headers['Cache-Control']=='no-store'

@pytest.mark.parametrize('bad',[{}, {'replayed':None},{'replayed':1},{'replayed':'true'},{'replayed':True,'version':10}])
def test_invalid_receipt_response(bad):
    c,calls=client({**result(1),**bad})
    r=c.post(IDEMPOTENT_PATH,json={**S,'rows':lines()[:1],'request_key':KEY},headers=HEAD)
    assert r.status_code==503 and len(calls)==1

def test_idempotent_driver(monkeypatch):
    out={**result(1),'replayed':True}
    con=Conn(out);driver(monkeypatch,con)
    body=a.IdempotentAppend(**S,rows=lines()[:1],request_key=KEY)
    assert a.execute(B,'append_idempotent',body,env=ENV)==out and con.committed
    q,args=con.queries[-1]
    assert q.endswith('append_idempotent(%s,%s,%s,%s,%s)') and args[:3]==(1,2,10) and args[3].obj==lines()[:1] and args[4]==KEY

CREATE_PATH='/api/recipe/normalized-budget/create'
CREATE={'company_id':1,'code':'B-2028','label':'Budget 2028','scenario_type':'base','start_date':'2028-01-01','end_date':'2028-12-31'}
CREATED={**CREATE,'company_id':'1','scenario_id':'2','version':1,'revision':1,'status':'draft','line_count':0,'production_authorized':False}
CREATE_BINDING=a.Binding(1,None,B.login,B.password,B.port)

def creation_client(result=None,enabled=True):
    seen=[]
    def auth(x_test_user:str=Header(default='')):
        if x_test_user!='synthetic':raise HTTPException(401,'Authentication required')
        return 'trusted-user'
    def guard(x_test_csrf:str=Header(default='')):
        if x_test_csrf!='synthetic':raise HTTPException(403,'Request forbidden')
    def resolve(user,c,s):
        raise AssertionError('Creation cannot use scenario resolver')
    def creation(user,c):
        assert user=='trusted-user'
        return CREATE_BINDING if c==1 else None
    def service(binding,kind,body):
        assert binding==CREATE_BINDING and kind in ('create','create_idempotent') and body.scenario_id is None
        seen.append(body.model_dump())
        default=CREATED if kind=='create' else {**CREATED,'replayed':False}
        return deepcopy(default if result is None else result)
    app=FastAPI();app.include_router(a.create_router(authenticate=auth,write_guard=guard,resolve_binding=resolve,
        service=service,resolve_creation_binding=creation if enabled else None))
    return TestClient(app),seen

def test_create_requires_explicit_host_binding():
    c,calls=creation_client(enabled=False)
    assert c.post(CREATE_PATH,json=CREATE,headers=HEAD).status_code==404 and not calls
    c,calls=creation_client()
    for change,h,status in [({}, {},403),({}, {'x-test-csrf':'synthetic'},401),({'company_id':9},HEAD,403)]:
        assert c.post(CREATE_PATH,json={**CREATE,**change},headers=h).status_code==status
    assert not calls
    r=c.post(CREATE_PATH,json=CREATE,headers=HEAD)
    assert r.status_code==200 and r.headers['Cache-Control']=='no-store'
    assert r.json()=={'company_id':1,'scenario_id':'2','recipe_only':True,'result':CREATED} and calls==[CREATE]
    assert B.login not in r.text and B.password not in r.text

@pytest.mark.parametrize('bad',[{'scenario_id':2},{'revision':2},{'code':' B'},{'code':'a/b'},{'label':' '},
    {'scenario_type':'actual'},{'start_date':'2028-01-02'},{'end_date':'2028-02-28'},
    {'end_date':'2029-01-31'},{'end_date':'2027-12-31'},{'start_date':'2028-13-01'},{'company_id':True}])
def test_bad_create(bad):
    c,calls=creation_client()
    assert c.post(CREATE_PATH,json={**CREATE,**bad},headers=HEAD).status_code==422 and not calls

@pytest.mark.parametrize('bad',[{'company_id':'3'},{'scenario_id':'0'},{'line_count':1},{'revision':2},
    {'status':'validated'},{'production_authorized':True},{'version':False},{'end_date':'2028-11-30'}])
def test_malformed_create_readback(bad):
    c,calls=creation_client({**CREATED,**bad})
    assert c.post(CREATE_PATH,json=CREATE,headers=HEAD).status_code==503 and len(calls)==1

def test_create_driver(monkeypatch):
    con=Conn(CREATED);driver(monkeypatch,con)
    body=a.CreateScenario(**CREATE)
    assert a.execute(CREATE_BINDING,'create',body,env=ENV)==CREATED and con.committed
    q,args=con.queries[-1]
    assert q.endswith('create_scenario(%s,%s,%s,%s,%s,%s)')
    assert args==(1,'B-2028','Budget 2028','base',date(2028,1,1),date(2028,12,31))
    con=Conn({**CREATED,'status':'validated'});driver(monkeypatch,con)
    with pytest.raises(a.RecipeFailure):a.execute(CREATE_BINDING,'create',body,env=ENV)
    assert con.rolled_back and not con.committed

CREATE_IDEMPOTENT_PATH='/api/recipe/normalized-budget/create-idempotent'
CREATE_REQUEST={**CREATE,'request_key':KEY}

def test_create_idempotent_explicit_scope():
    c,calls=creation_client(enabled=False)
    assert c.post(CREATE_IDEMPOTENT_PATH,json=CREATE_REQUEST,headers=HEAD).status_code==404 and not calls
    c,calls=creation_client()
    assert c.post(CREATE_IDEMPOTENT_PATH,json={**CREATE_REQUEST,'company_id':9},headers=HEAD).status_code==403
    assert c.post(CREATE_IDEMPOTENT_PATH,json=CREATE_REQUEST,headers={'x-test-csrf':'synthetic'}).status_code==401
    assert not calls

@pytest.mark.parametrize('bad',[None,'','A'*32,'a'*31,'a'*33,123,True])
def test_bad_creation_key(bad):
    c,calls=creation_client()
    assert c.post(CREATE_IDEMPOTENT_PATH,json={**CREATE_REQUEST,'request_key':bad},headers=HEAD).status_code==422
    assert not calls

@pytest.mark.parametrize('replayed',[True,False])
def test_creation_receipt(replayed):
    result={**CREATED,'replayed':replayed}
    c,calls=creation_client(result)
    r=c.post(CREATE_IDEMPOTENT_PATH,json=CREATE_REQUEST,headers=HEAD)
    assert r.status_code==200 and r.headers['Cache-Control']=='no-store'
    assert r.json()=={'company_id':1,'scenario_id':'2','recipe_only':True,'result':result}
    assert calls==[CREATE_REQUEST]

@pytest.mark.parametrize('bad',[{}, {'replayed':None},{'replayed':1},{'replayed':True,'revision':2},
    {'replayed':False,'company_id':'3'},{'replayed':True,'scenario_id':'0'}])
def test_invalid_creation_receipt(bad):
    c,calls=creation_client({**CREATED,**bad})
    assert c.post(CREATE_IDEMPOTENT_PATH,json=CREATE_REQUEST,headers=HEAD).status_code==503 and len(calls)==1

def test_idempotent_create_driver(monkeypatch):
    result={**CREATED,'replayed':True}
    con=Conn(result);driver(monkeypatch,con)
    body=a.IdempotentCreateScenario(**CREATE_REQUEST)
    assert a.execute(CREATE_BINDING,'create_idempotent',body,env=ENV)==result and con.committed
    q,args=con.queries[-1]
    assert q.endswith('create_idempotent(%s,%s,%s,%s,%s,%s,%s)')
    assert args==(1,'B-2028','Budget 2028','base',date(2028,1,1),date(2028,12,31),KEY)
    con=Conn({**result,'replayed':1});driver(monkeypatch,con)
    with pytest.raises(a.RecipeFailure):a.execute(CREATE_BINDING,'create_idempotent',body,env=ENV)
    assert con.rolled_back and not con.committed

REVISE_PATH='/api/recipe/normalized-budget/revise'
REVISE={**S,'cycle':1,'fingerprint':H,'label':'Budget revised','request_key':KEY}
REVISED={'company_id':'1','source_scenario_id':'2','scenario_id':'3','source_revision':1,'revision':2,
         'source_cycle':1,'source_fingerprint':H,'label':'Budget revised','version':529,'line_count':528,
         'fingerprint':'d'*64,'status':'draft','production_authorized':False,'replayed':False}

def revision_client(result=None):
    seen=[]
    def auth(x_test_user:str=Header(default='')):
        if x_test_user!='synthetic':raise HTTPException(401,'Authentication required')
        return 'trusted-user'
    def guard(x_test_csrf:str=Header(default='')):
        if x_test_csrf!='synthetic':raise HTTPException(403,'Request forbidden')
    def resolve(user,c,s):
        assert user=='trusted-user'
        return B if (c,s)==(1,2) else None
    def service(binding,kind,body):
        assert binding==B and kind=='revise'
        seen.append(body.model_dump())
        return deepcopy(REVISED if result is None else result)
    app=FastAPI();app.include_router(a.create_router(authenticate=auth,write_guard=guard,resolve_binding=resolve,service=service))
    return TestClient(app),seen

@pytest.mark.parametrize('replayed',[True,False])
def test_revision_http_contract(replayed):
    result={**REVISED,'replayed':replayed}
    c,calls=revision_client(result)
    r=c.post(REVISE_PATH,json=REVISE,headers=HEAD)
    assert r.status_code==200 and r.headers['Cache-Control']=='no-store'
    assert r.json()=={'company_id':1,'scenario_id':2,'recipe_only':True,'result':result}
    assert calls==[REVISE]

def test_revision_scope():
    c,calls=revision_client()
    for body,headers,code in [(REVISE,{},403),(REVISE,{'x-test-csrf':'synthetic'},401),
            ({**REVISE,'company_id':9},HEAD,403),({**REVISE,'scenario_id':9},HEAD,403)]:
        assert c.post(REVISE_PATH,json=body,headers=headers).status_code==code
    assert not calls

@pytest.mark.parametrize('bad',[{'cycle':0},{'version':True},{'fingerprint':'bad'},{'label':' '},
    {'request_key':'A'*32},{'request_key':None},{'revision':2},{'new_scenario_id':3}])
def test_bad_revision_request(bad):
    c,calls=revision_client()
    assert c.post(REVISE_PATH,json={**REVISE,**bad},headers=HEAD).status_code==422 and not calls

@pytest.mark.parametrize('bad',[{'company_id':'9'},{'source_scenario_id':'9'},{'scenario_id':'2'},{'revision':3},
    {'source_cycle':2},{'source_fingerprint':'b'*64},{'label':'Changed'},{'status':'validated'},
    {'line_count':0},{'line_count':2001},{'fingerprint':H},{'replayed':1},{'production_authorized':True}])
def test_bad_revision_readback(bad):
    c,calls=revision_client({**REVISED,**bad})
    assert c.post(REVISE_PATH,json=REVISE,headers=HEAD).status_code==503 and len(calls)==1

def test_revision_driver(monkeypatch):
    con=Conn(REVISED);driver(monkeypatch,con)
    body=a.ReviseScenario(**REVISE)
    assert a.execute(B,'revise',body,env=ENV)==REVISED and con.committed
    q,args=con.queries[-1]
    assert q=='SELECT budget_v5_recipe.revise(%s,%s,%s,%s,%s,%s,%s)'
    assert args==(1,2,10,1,H,'Budget revised',KEY)
    con=Conn({**REVISED,'revision':3});driver(monkeypatch,con)
    with pytest.raises(a.RecipeFailure):a.execute(B,'revise',body,env=ENV)
    assert con.rolled_back and not con.committed

ADJUST_PATH='/api/recipe/normalized-budget/adjust'
ADJUST={**S,'fingerprint':H,'rows':[{'line_id':'123','amount':'125.50','reason':'Revised estimate'}],'request_key':KEY}
ADJUSTED={'version':11,'updated_count':1,'line_count':528,'fingerprint':'d'*64,'status':'draft',
          'production_authorized':False,'replayed':False}

def adjustment_client(result=None):
    seen=[]
    def auth(x_test_user:str=Header(default='')):
        if x_test_user!='synthetic':raise HTTPException(401,'Authentication required')
        return 'trusted-user'
    def guard(x_test_csrf:str=Header(default='')):
        if x_test_csrf!='synthetic':raise HTTPException(403,'Request forbidden')
    def resolve(user,c,s):
        assert user=='trusted-user'
        return B if (c,s)==(1,2) else None
    def service(binding,kind,body):
        assert binding==B and kind=='adjust'
        seen.append(body.model_dump())
        return deepcopy(ADJUSTED if result is None else result)
    app=FastAPI();app.include_router(a.create_router(authenticate=auth,write_guard=guard,resolve_binding=resolve,service=service))
    return TestClient(app),seen

@pytest.mark.parametrize('replayed',[True,False])
def test_adjustment_contract(replayed):
    result={**ADJUSTED,'replayed':replayed}
    c,calls=adjustment_client(result)
    r=c.post(ADJUST_PATH,json=ADJUST,headers=HEAD)
    assert r.status_code==200 and r.headers['Cache-Control']=='no-store'
    assert r.json()=={'company_id':1,'scenario_id':2,'recipe_only':True,'result':result}
    assert calls==[ADJUST]

def test_adjustment_scope():
    c,calls=adjustment_client()
    for body,headers,code in [(ADJUST,{},403),(ADJUST,{'x-test-csrf':'synthetic'},401),
            ({**ADJUST,'company_id':9},HEAD,403),({**ADJUST,'scenario_id':9},HEAD,403)]:
        assert c.post(ADJUST_PATH,json=body,headers=headers).status_code==code
    assert not calls

@pytest.mark.parametrize('bad',[{'line_id':123},{'line_id':'0'},{'line_id':'0123'},{'line_id':'9'*19},
    {'amount':125.5},{'amount':'-0.00'},{'amount':'1.234'},{'amount':'1e2'},{'amount':None},
    {'reason':None},{'reason':' '},{'reason':' leading'},{'reason':'x'*8001},{'account_code':'6111000000'}])
def test_bad_adjustment_line(bad):
    c,calls=adjustment_client()
    body={**ADJUST,'rows':[{**ADJUST['rows'][0],**bad}]}
    assert c.post(ADJUST_PATH,json=body,headers=HEAD).status_code==422 and not calls

@pytest.mark.parametrize('bad',[{'rows':[]},{'rows':ADJUST['rows']*2},{'version':0},
    {'fingerprint':'bad'},{'request_key':None},{'request_key':'A'*32},{'status':'draft'}])
def test_bad_adjustment_request(bad):
    c,calls=adjustment_client()
    assert c.post(ADJUST_PATH,json={**ADJUST,**bad},headers=HEAD).status_code==422 and not calls

@pytest.mark.parametrize('bad',[{'version':10},{'updated_count':2},{'updated_count':True},{'line_count':0},
    {'line_count':2001},{'fingerprint':H},{'status':'validated'},{'production_authorized':True},{'replayed':1}])
def test_bad_adjustment_readback(bad):
    c,calls=adjustment_client({**ADJUSTED,**bad})
    assert c.post(ADJUST_PATH,json=ADJUST,headers=HEAD).status_code==503 and len(calls)==1

def test_adjustment_driver(monkeypatch):
    con=Conn(ADJUSTED);driver(monkeypatch,con)
    body=a.AdjustDraft(**ADJUST)
    assert a.execute(B,'adjust',body,env=ENV)==ADJUSTED and con.committed
    q,args=con.queries[-1]
    assert q=='SELECT budget_v5_recipe.adjust_draft(%s,%s,%s,%s,%s,%s)'
    assert args[:4]==(1,2,10,H) and args[4].obj==ADJUST['rows'] and args[5]==KEY
    con=Conn({**ADJUSTED,'fingerprint':H});driver(monkeypatch,con)
    with pytest.raises(a.RecipeFailure):a.execute(B,'adjust',body,env=ENV)
    assert con.rolled_back and not con.committed

def adjustment_workbook(rows=None,mutate=None):
    w=Workbook();sheet=w.active;sheet.title='Adjustments'
    sheet.append(('line_id','amount','reason'))
    for row in ADJUST['rows'] if rows is None else rows:
        sheet.append([row.get(k) for k in ('line_id','amount','reason')])
    if mutate:mutate(w,sheet)
    out=BytesIO();w.save(out);w.close();return out.getvalue()

def prepared_adjustment(raw,**changes):
    return x.prepare_adjustment(raw,**{**S,'fingerprint':H,'request_key':KEY,**changes})

def test_adjustment_workbook_to_http():
    assert prepared_adjustment(adjustment_workbook())==ADJUST
    c,calls=adjustment_client()
    response=c.post(ADJUST_PATH,json=prepared_adjustment(adjustment_workbook()),headers=HEAD)
    assert response.status_code==200 and calls==[ADJUST]
    rows=[{'line_id':str(i+1),'amount':'0.00' if i%2 else '-123.45','reason':'Revision'} for i in range(1200)]
    assert prepared_adjustment(adjustment_workbook(rows))['rows']==rows
    with pytest.raises(x.WorkbookRefused):prepared_adjustment(adjustment_workbook(rows+[{'line_id':'1201','amount':'1.00','reason':'Extra'}]))

@pytest.mark.parametrize('bad',[{'line_id':123},{'line_id':'0123'},{'amount':125.5},
    {'amount':'1,25'},{'amount':'-0.00'},{'reason':None},{'reason':' '},{'reason':' leading'}])
def test_adjustment_workbook_bad_fields(bad):
    with pytest.raises(x.WorkbookRefused):
        prepared_adjustment(adjustment_workbook([{**ADJUST['rows'][0],**bad}]))

@pytest.mark.parametrize('mutate',[
    lambda w,s:setattr(s['B2'],'value','=1+2'),
    lambda w,s:setattr(s['A1'],'value','identifier'),
    lambda w,s:w.create_sheet('Extra'),
    lambda w,s:s.merge_cells('A2:B2'),
    lambda w,s:setattr(s.row_dimensions[2],'hidden',True),
    lambda w,s:setattr(s.column_dimensions['B'],'hidden',True),
    lambda w,s:setattr(s['C2'],'hyperlink','https://example.invalid'),
    lambda w,s:setattr(s,'title','Budget'),
    lambda w,s:setattr(s['D2'],'value','Extra'),
    lambda w,s:s.insert_rows(2),
])
def test_adjustment_workbook_unsafe(mutate):
    with pytest.raises(x.WorkbookRefused):prepared_adjustment(adjustment_workbook(mutate=mutate))

def test_adjustment_duplicate_and_cross_format():
    with pytest.raises(x.WorkbookRefused):prepared_adjustment(adjustment_workbook(ADJUST['rows']*2))
    with pytest.raises(x.WorkbookRefused):prepared_adjustment(workbook(lines()[:1]))
    with pytest.raises(x.WorkbookRefused):x.prepare(adjustment_workbook(),**S)

@pytest.mark.parametrize('change',[{'version':True},{'fingerprint':'bad'},{'request_key':None},{'company_id':0}])
def test_adjustment_workbook_snapshot(change):
    with pytest.raises(x.WorkbookRefused):prepared_adjustment(adjustment_workbook(),**change)

def test_adjustment_cli_private_output(tmp_path,monkeypatch):
    import json
    source=tmp_path/'adjust.xlsx';dest=tmp_path/'adjust.json'
    source.write_bytes(adjustment_workbook())
    args=['budget_excel_recipe',str(source),str(dest),'--company-id','1','--scenario-id','2','--version','10','--adjustments','--fingerprint',H,'--request-key',KEY]
    monkeypatch.setattr(sys,'argv',args)
    assert x.main()==0 and json.loads(dest.read_text())==ADJUST
    before=dest.read_bytes()
    assert x.main()==2 and dest.read_bytes()==before
    dest.unlink()
    monkeypatch.setattr(sys,'argv',args[:-2])
    assert x.main()==2 and not dest.exists()

# Forecast and four-series presentation: one ledger, distinct approvals.
OUTLOOK={'company_id':1,'scenario_id':2,'cycle':1,'revised_scenario_id':3,'revised_cycle':1,
         'forecast_scenario_id':4,'forecast_cycle':1,'period':'2028-01-01','plan_type':'budget'}
OUTLOOK_PATH='/api/recipe/normalized-budget/outlook/summary'

def outlook_fixture():
    from decimal import ROUND_HALF_UP
    def report(sid,kind,approved,amounts):
        rows=[]
        actuals={'6111000000':'270.00','6122000000':'0.00','6144000000':'10.00'}
        for i,ac in enumerate(sorted(set(amounts)|set(actuals)),1):
            b=amounts.get(ac);act=actuals.get(ac);delta=pct=None
            if b is not None and act is not None:
                d=Decimal(act)-Decimal(b);delta=f'{d:.2f}'
                pct=str((d/abs(Decimal(b))*100).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)) if Decimal(b) else None
            rows.append(dict(account_code=ac,account_name=ac,project_code='P',cost_center_code=None,
                budget_line_id=str(sid*100+i) if b is not None else None,budget=b,actual=act,
                actual_debit=('10.00' if act=='0.00' else act) if act is not None else None,
                actual_credit=('10.00' if act=='0.00' else '0.00') if act is not None else None,
                delta=delta,delta_pct=pct,state='comparable' if delta is not None else 'budget_only' if b is not None else 'actual_only',
                assessment=('favorable' if Decimal(delta)<0 else 'unfavorable' if Decimal(delta)>0 else 'on_budget') if delta is not None else None,
                actual_line_ids={'6111000000':['101'],'6122000000':['102','103'],'6144000000':['104']}.get(ac,[])))
        matched=[r for r in rows if r['state']=='comparable']
        b=sum(Decimal(r['budget']) for r in matched);act=sum(Decimal(r['actual']) for r in matched)
        return dict(company_id='1',scenario_id=str(sid),cycle=1,approved_fingerprint=approved,
                    ledger_fingerprint='f'*64,period=OUTLOOK['period'],plan_type=kind,currency='MAD',
                    signed_convention='debit_minus_credit',posted_entries=4,excluded_opening_closing_entries=0,
                    actual_completeness_confirmed=False,source_workflow_certified=False,production_authorized=False,
                    rows=rows,counts={k:sum(r['state']==k for r in rows) for k in ('comparable','budget_only','actual_only')},
                    comparable_totals=dict(budget=f'{b:.2f}',actual=f'{act:.2f}',delta=f'{act-b:.2f}'),
                    fingerprint=str(sid)*64)
    original=report(2,'budget','a'*64,{'6111000000':'200.00','6122000000':'0.00','6133000000':'50.00'})
    revised=report(3,'budget','b'*64,{'6111000000':'225.00','6122000000':'0.00','6133000000':'75.00'})
    forecast=report(4,'forecast','c'*64,{'6111000000':'285.00','6122000000':'0.00','6155000000':'20.00'})
    return dict(revisions=dict(source_revision=1,revision=2,original=original,revised=revised,
                               production_authorized=False,fingerprint='e'*64),
                forecast=forecast,production_authorized=False,fingerprint='d'*64)

def outlook_client(result=None,allowed=(2,3,4),different_login=False,enable_dashboard=False):
    calls=[]
    def auth(x_test_user:str=Header(default='')):
        if x_test_user!='synthetic':raise HTTPException(401,'Authentication required')
        return 'trusted-user'
    def guard(x_test_csrf:str=Header(default='')):
        if x_test_csrf!='synthetic':raise HTTPException(403,'Request forbidden')
    def resolve(user,c,s):
        if c!=1 or s not in allowed:return None
        login='v5_approval_'+'3'*16 if different_login and s==4 else B.login
        return a.Binding(c,s,login,B.password,B.port)
    def service(binding,kind,body):
        assert kind=='outlook' and binding==B
        calls.append(body.model_dump())
        return deepcopy(outlook_fixture() if result is None else result)
    app=FastAPI();app.include_router(a.create_router(authenticate=auth,write_guard=guard,resolve_binding=resolve,service=service,enable_outlook_dashboard=enable_dashboard))
    return TestClient(app),calls

def test_outlook_summary_exact_deltas_and_nulls():
    c,calls=outlook_client()
    response=c.post(OUTLOOK_PATH,json=OUTLOOK,headers=HEAD)
    assert response.status_code==200 and calls==[OUTLOOK]
    assert response.headers['Cache-Control']=='no-store'
    r=response.json()['result'];rows={v['account_code']:v for v in r['rows']}
    assert r['grain_count']==5 and r['production_authorized'] is False
    assert rows['6111000000']['deltas']['revision']=={'amount':'25.00','pct':'12.50'}
    assert rows['6111000000']['deltas']['actual_revised']=={'amount':'45.00','pct':'20.00'}
    assert rows['6111000000']['deltas']['forecast_revised']=={'amount':'60.00','pct':'26.67'}
    assert rows['6122000000']['deltas']['actual_revised']=={'amount':'0.00','pct':None}
    assert rows['6133000000']['actual'] is None
    assert rows['6144000000']['budget_initial'] is None
    assert rows['6155000000']['deltas']['forecast_actual']=={'amount':None,'pct':None}
    assert r['observed_totals']['actual']=={'grains':3,'amount':'280.00'}
    assert r['pair_totals']['actual_revised']=={'matched_grains':2,'target':'270.00','base':'225.00','amount':'45.00','pct':'20.00'}
    assert r['common_totals']=={'matched_grains':2,'budget_initial':'200.00','budget_revised':'225.00','actual':'270.00','forecast':'285.00'}
    assert c.post(OUTLOOK_PATH,json=OUTLOOK,headers=HEAD).json()['result']==r

@pytest.mark.parametrize('allowed,different',[((2,3),False),((2,4),False),((2,3,4),True)])
def test_outlook_requires_all_three_scopes(allowed,different):
    c,calls=outlook_client(allowed=allowed,different_login=different)
    assert c.post(OUTLOOK_PATH,json=OUTLOOK,headers=HEAD).status_code==403 and not calls

@pytest.mark.parametrize('change',[{'forecast_scenario_id':2},{'forecast_scenario_id':3},{'forecast_cycle':0},{'plan_type':'forecast'}])
def test_outlook_bad_selection(change):
    c,calls=outlook_client()
    assert c.post(OUTLOOK_PATH,json={**OUTLOOK,**change},headers=HEAD).status_code==422 and not calls

def test_outlook_refuses_different_ledger():
    report=outlook_fixture();report['forecast']['ledger_fingerprint']='9'*64
    c,calls=outlook_client(report)
    assert c.post(OUTLOOK_PATH,json=OUTLOOK,headers=HEAD).status_code==503 and len(calls)==1


@pytest.mark.parametrize('series', ['original','revised','forecast'])
def test_outlook_refuses_incorrect_percentage(series):
    report=outlook_fixture()
    selected=report['forecast'] if series=='forecast' else report['revisions'][series]
    selected['rows'][0]['delta_pct']='999.00'
    c,calls=outlook_client(report)
    assert c.post(OUTLOOK_PATH,json=OUTLOOK,headers=HEAD).status_code==503 and len(calls)==1


def test_outlook_preserves_historical_account_labels():
    # Approved snapshots may preserve a former name. The stable account code,
    # grain and actual line identifiers, not a mutable label, bind the series.
    report=outlook_fixture()
    report['revisions']['original']['rows'][0]['account_name']='Historical label'
    report['revisions']['revised']['rows'][0]['account_name']='Revised label'
    report['forecast']['rows'][0]['account_name']='Current label'
    c,calls=outlook_client(report)
    assert c.post(OUTLOOK_PATH,json=OUTLOOK,headers=HEAD).status_code==200 and len(calls)==1


def test_outlook_dashboard_opt_in_and_authentication():
    base='/api/recipe/normalized-budget/outlook/'
    c,calls=outlook_client()
    assert c.get(base+'dashboard',headers=HEAD).status_code==404
    c,calls=outlook_client(enable_dashboard=True)
    assert c.get(base+'dashboard').status_code==401
    assert c.get(base+'dashboard.js').status_code==401
    for filename in ('dashboard','dashboard.js'):
        r=c.get(base+filename,headers={'x-test-user':'synthetic'})
        assert r.status_code==200 and r.headers['Cache-Control']=='no-store'
        assert "frame-ancestors 'none'" in r.headers['Content-Security-Policy']
        assert r.headers['X-Content-Type-Options']=='nosniff'
    assert 'dashboard.js' in c.get(base+'dashboard',headers=HEAD).text
    assert not calls

def test_outlook_export_exact_snapshot_and_provenance():
    from csv import DictReader
    from io import StringIO
    from openpyxl import load_workbook
    c,calls=outlook_client()
    summary=c.post(OUTLOOK_PATH,json=OUTLOOK,headers=HEAD).json()['result']
    route='/api/recipe/normalized-budget/outlook/export'
    body={**OUTLOOK,'expected_fingerprint':summary['fingerprint'],'file_format':'csv'}
    r=c.post(route,json=body,headers=HEAD)
    assert r.status_code==200 and r.headers['Cache-Control']=='no-store'
    assert r.headers['Content-Type']=='application/zip'
    with ZipFile(BytesIO(r.content)) as z:
        assert set(z.namelist())=={n+'.csv' for n in ('Contexte','Comparaison','Totaux','Ecarts','Justificatifs')}
        def read(n):return list(DictReader(StringIO(z.read(n+'.csv').decode('utf-8-sig')),delimiter=';'))
        ctx={x['key']:x['value'] for x in read('Contexte')}
        assert ctx['fingerprint']==summary['fingerprint'] and ctx['production_authorized']=='false'
        rows={x['account_code']:x for x in read('Comparaison')}
        assert rows['6111000000']['forecast_revised_amount']=='60.00'
        assert rows['6122000000']['actual']=='0.00' and rows['6122000000']['actual_revised_pct']==''
        assert rows['6133000000']['actual']==''
        links=read('Justificatifs')
        assert len({tuple(x.values()) for x in links})==len(links)
        assert sorted(x['source_line_id'] for x in links if x['series']=='actual')==['101','102','103','104']
        assert all(x['comparison_row_id'] in {v['comparison_row_id'] for v in rows.values()} for x in links)
    r=c.post(route,json={**body,'file_format':'xlsx'},headers=HEAD)
    assert r.status_code==200
    w=load_workbook(BytesIO(r.content),read_only=True)
    try:
        assert set(w.sheetnames)=={'Contexte','Comparaison','Totaux','Ecarts','Justificatifs'}
        cells=list(w['Comparaison'].iter_rows())
        header=[v.value for v in cells[0]]
        row=next(v for v in cells[1:] if v[header.index('account_code')].value=='6111000000')
        assert row[header.index('account_code')].data_type=='s'
        assert row[header.index('forecast_revised_amount')].value=='60.00'
    finally:w.close()
    assert c.post(route,json={**body,'expected_fingerprint':'0'*64},headers=HEAD).status_code==409
    denied,seen=outlook_client(allowed=(2,3))
    assert denied.post(route,json=body,headers=HEAD).status_code==403 and not seen
    assert c.post(route,json={**body,'file_format':'pdf'},headers=HEAD).status_code==422


def test_outlook_export_formula_label():
    from openpyxl import load_workbook
    source=outlook_fixture()
    for report in (source['revisions']['original'],source['revisions']['revised'],source['forecast']):
        for row in report['rows']:row['project_code']='=1+2'
    c,calls=outlook_client(source)
    s=c.post(OUTLOOK_PATH,json=OUTLOOK,headers=HEAD).json()['result']
    route='/api/recipe/normalized-budget/outlook/export'
    body={**OUTLOOK,'expected_fingerprint':s['fingerprint'],'file_format':'csv'}
    assert c.post(route,json=body,headers=HEAD).status_code==422
    r=c.post(route,json={**body,'file_format':'xlsx'},headers=HEAD)
    assert r.status_code==200
    w=load_workbook(BytesIO(r.content),read_only=True)
    try:
        cells=list(w['Comparaison'].iter_rows())
        idx=[v.value for v in cells[0]].index('project_code')
        assert all(row[idx].value=='=1+2' and row[idx].data_type=='s' for row in cells[1:])
    finally:w.close()

# Raw workbook import: provenance is computed by the adapter, never accepted
# as client-provided metadata.
WORKBOOK_PATH='/api/recipe/normalized-budget/workbook'

def workbook_client(change=None):
    seen=[]
    def auth(x_test_user:str=Header(default='')):
        if x_test_user!='synthetic':raise HTTPException(401,'Authentication required')
        return 'trusted-user'
    def guard(x_test_csrf:str=Header(default='')):
        if x_test_csrf!='synthetic':raise HTTPException(403,'Request forbidden')
    def resolve(user,c,s):
        assert user=='trusted-user'
        return B if (c,s)==(1,2) else None
    def service(binding,kind,body):
        assert binding==B and kind in ('workbook_append','workbook_adjust')
        seen.append((kind,body.model_dump()))
        append=kind=='workbook_append'
        proof=dict(sha256=body.source_sha256,bytes=body.source_bytes,operation='append' if append else 'adjust',
                   format='xlsx',storage_verified=False)
        return {**(result(len(body.rows)) if append else ADJUSTED),'replayed':False,
                'workbook':{**proof,**(change or {})}}
    app=FastAPI();app.include_router(a.create_router(authenticate=auth,write_guard=guard,resolve_binding=resolve,service=service))
    return TestClient(app),seen

def send_workbook(client,raw,selection,headers=HEAD):
    import json
    return client.post(WORKBOOK_PATH,content=raw,headers={**headers,'Content-Type':'application/octet-stream',
                       'X-DIAVIFIN-Workbook':json.dumps(selection)})

@pytest.mark.parametrize('operation',['append','adjust'])
def test_raw_workbook_exact_bytes(operation):
    from hashlib import sha256
    c,calls=workbook_client()
    if operation=='append':
        raw=workbook(lines()[:1]);selection={**S,'operation':operation,'request_key':KEY}
        expected={**S,'rows':lines()[:1],'request_key':KEY}
    else:
        raw=adjustment_workbook();selection={**S,'operation':operation,'request_key':KEY,'fingerprint':H}
        expected=ADJUST
    r=send_workbook(c,raw,selection)
    assert r.status_code==200 and r.headers['Cache-Control']=='no-store'
    assert r.json()['result']['workbook']==dict(sha256=sha256(raw).hexdigest(),bytes=len(raw),
                                               operation=operation,format='xlsx',storage_verified=False)
    assert calls==[('workbook_'+operation,{**expected,'source_sha256':sha256(raw).hexdigest(),'source_bytes':len(raw)})]

@pytest.mark.parametrize('change',[{'operation':'delete'},{'source_sha256':'0'*64},{'source_bytes':1},
    {'version':True},{'request_key':'A'*32},{'fingerprint':H},{'operation':'adjust'}])
def test_raw_workbook_invalid_selection(change):
    c,calls=workbook_client()
    r=send_workbook(c,workbook(lines()[:1]),{**S,'operation':'append','request_key':KEY,**change})
    assert r.status_code==422 and not calls

def test_raw_workbook_rejected_before_service():
    c,calls=workbook_client();selection={**S,'operation':'append','request_key':KEY}
    raw=workbook(lines()[:1])
    assert send_workbook(c,raw,selection,{}).status_code==403
    assert send_workbook(c,raw,selection,{'x-test-csrf':'synthetic'}).status_code==401
    assert send_workbook(c,raw,{**selection,'company_id':9}).status_code==403
    assert send_workbook(c,b'invalid',selection).status_code==422
    assert send_workbook(c,b'x'*(x.MAX_FILE+1),selection).status_code==413
    assert send_workbook(c,adjustment_workbook(),selection).status_code==422
    assert c.post(WORKBOOK_PATH,headers=HEAD,json=selection).status_code==415
    assert not calls

@pytest.mark.parametrize('change',[{'sha256':'0'*64},{'bytes':0},{'storage_verified':True},
    {'operation':'adjust'},{'format':'csv'}])
def test_raw_workbook_rejects_false_receipt(change):
    c,calls=workbook_client(change)
    r=send_workbook(c,workbook(lines()[:1]),{**S,'operation':'append','request_key':KEY})
    assert r.status_code==503 and len(calls)==1

def test_workbook_driver_and_rollback(monkeypatch):
    body=a.WorkbookAppend(**S,rows=lines()[:1],request_key=KEY,source_sha256=H,source_bytes=1234)
    proof=dict(sha256=H,bytes=1234,operation='append',format='xlsx',storage_verified=False)
    response={**result(1),'replayed':False,'workbook':proof}
    con=Conn(response);driver(monkeypatch,con)
    assert a.execute(B,'workbook_append',body,env=ENV)==response and con.committed
    q,args=con.queries[-1]
    assert q=='SELECT budget_v5_recipe.apply_workbook(%s,%s,%s,%s,%s,%s,%s,%s,%s)'
    assert args[:5]==(1,2,'append',10,None) and args[5].obj==lines()[:1] and args[6:]==(KEY,H,1234)
    con=Conn({**response,'workbook':{**proof,'storage_verified':True}});driver(monkeypatch,con)
    with pytest.raises(a.RecipeFailure):a.execute(B,'workbook_append',body,env=ENV)
    assert con.rolled_back and not con.committed


@pytest.mark.parametrize('cloud_mode',['disabled','new','existing','unavailable','bad_readback'])
def test_workbook_archive_transaction(tmp_path,monkeypatch,cloud_mode):
    from hashlib import sha256
    from backend.modules.budgeting.infrastructure import workbook_archive as archive
    raw=workbook(lines()[:1])
    key_path=tmp_path/'archive.key';key_path.write_bytes(b'k'*32);key_path.chmod(0o600)
    env={**ENV,'DIAVIFIN_RECIPE_WORKBOOK_ARCHIVE':'1','DIAVIFIN_ARCHIVE_KEY_FILE':str(key_path)}
    body=a.WorkbookAppend(**S,rows=lines()[:1],request_key=KEY,source_sha256=sha256(raw).hexdigest(),source_bytes=len(raw))
    body._source_raw=raw
    assert 'source_raw' not in body.model_dump() and '_source_raw' not in body.model_dump()
    proof=dict(sha256=body.source_sha256,bytes=len(raw),operation='append',format='xlsx',storage_verified=False)
    response={**result(1),'replayed':False,'workbook':proof}
    class ArchiveConn(Conn):
        def __init__(self,corrupt=False):
            super().__init__(response);self.corrupt=corrupt
        def execute(self,q,args=None):
            if q.startswith('SELECT * FROM budget_v5_recipe.store_workbook_archive'):
                self.queries.append((q,args))
                key_id,nonce,ciphertext=args[-3:]
                assert raw not in ciphertext and len(ciphertext)==len(raw)+16
                if self.corrupt:ciphertext=ciphertext[:-1]+bytes([ciphertext[-1]^1])
                return Cursor([(key_id,nonce,ciphertext)])
            return super().execute(q,args)
    from backend.infrastructure.providers import cloudinary as provider
    calls=[]
    if cloud_mode!='disabled':
        env['DIAVIFIN_RECIPE_WORKBOOK_CLOUD_MIRROR']='1'
    def config(received):
        assert received is env and con.committed and not con.rolled_back
        calls.append('config')
        return ('synthetic','test','key','secret')
    class Mirror:
        def __init__(self,cfg):
            assert cfg[0]=='synthetic' and con.committed
        def check_payload(self,payload):
            assert con.committed and not con.rolled_back
            args=con.queries[-1][1]
            assert payload==provider.envelope(args[-2],args[-1])
            assert raw not in payload
        def read_verified(self,payload):
            self.check_payload(payload);calls.append('read')
            if cloud_mode=='existing' or (cloud_mode=='new' and 'put' in calls):return payload
            if cloud_mode=='bad_readback' and 'put' in calls:return b'corrupt'
            raise provider.MirrorError('synthetic unavailable')
        def put_verified(self,payload):
            self.check_payload(payload);calls.append('put')
            if cloud_mode=='unavailable':raise provider.MirrorError('synthetic unavailable')
            return 'verified'
    monkeypatch.setattr(provider,'config',config)
    monkeypatch.setattr(provider,'CloudinaryMirror',Mirror)
    con=ArchiveConn();driver(monkeypatch,con)
    out=a.execute(B,'workbook_append',body,env=env)
    assert con.committed and out['archive']['readback_verified'] is True
    assert out['archive']['cloud_verified'] is (cloud_mode in ('new','existing'))
    assert out['workbook']['storage_verified'] is False
    expected={'disabled':[],'new':['config','read','put','read'],'existing':['config','read'],
              'unavailable':['config','read','put'],'bad_readback':['config','read','put','read']}
    assert calls==expected[cloud_mode]
    a.check_result('workbook_append',body,out)
    con=ArchiveConn(True);driver(monkeypatch,con)
    with pytest.raises(a.RecipeFailure):a.execute(B,'workbook_append',body,env=env)
    assert con.rolled_back and not con.committed
    assert calls==expected[cloud_mode]  # no mirror on SQL rollback
    with pytest.raises(a.RecipeFailure):a.execute(B,'workbook_append',body,env=ENV)
    assert calls==expected[cloud_mode]
    encrypted=archive.encrypt(body,'append',b'k'*32)
    with pytest.raises(a.RecipeFailure):archive.verify(body,'adjust',b'k'*32,encrypted)
    with pytest.raises(a.RecipeFailure):archive.verify(body,'append',b'z'*32,encrypted)
    body._source_raw=b'altered'
    with pytest.raises(a.RecipeFailure):archive.encrypt(body,'append',b'k'*32)

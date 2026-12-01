"""RC13: bridge, real pilot API access, relational query contract.
Default SQLite fixture is a query test, NOT PostgreSQL/RLS execution.
Opt-in PostgreSQL recipe uses fresh disposable DB with schema already installed.
"""
import copy, json, os, re, secrets, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import StaticPool,NullPool
from sqlalchemy.exc import DBAPIError
from fastapi.testclient import TestClient
from fastapi import HTTPException
from backend.server import app
from backend import collaboration as c, normalized_read as n
from backend.normalized_bridge import prepare,read_plan,apply_many_test,state_digest,TABLES
from tests.test_records import row
from decimal import Decimal
from tools.audit_schema import Inventory
ROOT=Path(__file__).resolve().parent.parent
H={'X-DIAVIFIN-Request':'workspace'};B='/api/collab';PW='Synthetic-test-13!'

def fixture(tag):
    s=c.empty_state();co='co';fy='fy'
    def rr(i,v,permanent=False):return row(i,v,co,'' if permanent else fy)
    s['rows']={'core.company':[row(co,dict(code=tag,legal_name='Synthetic '+tag,country_code='MA',currency_code='MAD',accounting_standard='CGNC'))],
      'core.fiscal_year':[rr(fy,dict(label='2025',start_date='2025-01-01',end_date='2025-12-31'),True)],
      'core.period':[rr('p',dict(fiscal_year_id=fy,label='2025',period_type='year',start_date='2025-01-01',end_date='2025-12-31'))],
      'accounting.account':[rr('ac',dict(code='5141',name='Bank',account_class='5',nature='asset',expected_side='debit'),True)],
      'operations.party':[rr('party',dict(code='CUSTOMER',legal_name='Client '+tag,is_customer=True,is_supplier=False,credit_limit='10.1234',payment_terms_days=30,currency_code='MAD'),True)],
      'treasury.bank_account':[rr('bank',dict(code='B',bank_name='Synthetic bank',account_label='Bank '+tag,currency_code='MAD',account_id='ac'),True)],
      'treasury.bank_statement':[rr('stmt',dict(bank_account_id='bank',period_id='p',start_date='2025-01-01',end_date='2025-01-31',opening_balance='1000.1234',closing_balance='980.1234'))],
      'treasury.bank_transaction':[rr('tx1',dict(statement_id='stmt',line_number=1,operation_date='2025-01-05',original_label='Cheque '+tag,cheque_number='000123',debit='50.0000',credit='0',reported_balance='950.1234',party_id='party')),rr('tx2',dict(statement_id='stmt',line_number=2,operation_date='2025-01-06',original_label='Credit '+tag,debit='0',credit='30.0000',reported_balance='980.1234'))],
      'core.establishment':[rr('excluded',dict(code='EX',name='Excluded '+tag),True)]}
    return s

inv=Inventory();inv.feed(ROOT/'database/DIAVIFIN_database.sql')
for t,columns in n.COLUMNS.items():assert set(columns)<=set(inv.table(t)['columns']),t
assert set(n.COLUMNS)==set(TABLES) and len(TABLES)==19
s=fixture('A');p=prepare(s,'WA',1);assert len(p['rows'])==9 and p['summary']['bank_review']['inconsistent_statements']==0
assert p['summary']['excluded_forms']=={'core.establishment':1}
assert p['source_state_sha256']==state_digest(s)
assert next(r for r in p['rows'] if r['source_id']=='tx1')['values']['cheque_number']=='000123'
for kind in ('party_role','account_ref','statement_period','tx_date','tx_sign','tx_party','duplicate','precision'):
    bad=copy.deepcopy(s);v=bad['rows']['treasury.bank_transaction'][0]['values']
    if kind=='party_role':bad['rows']['operations.party'][0]['values']['is_customer']=False
    elif kind=='account_ref':bad['rows']['treasury.bank_account'][0]['values']['account_id']='unknown'
    elif kind=='statement_period':bad['rows']['treasury.bank_statement'][0]['values']['period_id']='other'
    elif kind=='tx_date':v['operation_date']='2025-02-01'
    elif kind=='tx_sign':v['credit']='1'
    elif kind=='tx_party':v['party_id']='ac'
    elif kind=='duplicate':bad['rows']['treasury.bank_transaction'][1]['values']['line_number']=1
    else:v['debit']='50.00001'
    try:prepare(bad,'WA',1);raise AssertionError(kind+' accepted')
    except ValueError:pass
bad=copy.deepcopy(s);bad['rows']['treasury.bank_statement'][0]['values']['closing_balance']='979';assert prepare(bad,'WA',1)['summary']['bank_review']['inconsistent_statements']==1
print('PASS 12-table bridge: banking references, exact amounts, leading zeros, rejected invalid input, discrepancy manifest')

def sqlite_projection(plans):
    e=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
    with e.begin() as conn:
        for schema in ('core','accounting','operations','treasury','pilot_bridge'):conn.exec_driver_sql(f"ATTACH DATABASE ':memory:' AS {schema}")
        for table,cols in n.COLUMNS.items():
            cc=list(cols)+([] if table=='core.company' else ['company_id'])+(['deleted_at'] if table in n.SOFT_DELETE else [])
            conn.exec_driver_sql(f"CREATE TABLE {table} ({','.join(k+' '+('INTEGER' if k=='id' or k=='company_id' else 'TEXT') for k in cc)})")
        conn.exec_driver_sql('CREATE TABLE pilot_bridge.projection_manifest(workspace_id TEXT,company_id INTEGER,source_revision INTEGER,source_state_sha256 TEXT,summary TEXT,created_at TEXT)')
        conn.exec_driver_sql('CREATE TABLE pilot_bridge.reader_scope(role_name TEXT,workspace_id TEXT,company_id INTEGER)')
        conn.exec_driver_sql('CREATE TABLE pilot_bridge.source_map(workspace_id TEXT,source_revision INTEGER,target_table TEXT,target_id INTEGER,source_id TEXT,source_status TEXT,row_sha256 TEXT)')
        counter=0
        for plan in plans:
            ids={};co=None;wid=plan['workspace_id'];rev=plan['source_revision']
            for r in plan['rows']:
                counter+=1;table=r['table'];v=dict(r['values'],id=counter);v.update({k:ids[rid] for k,rid in r['references'].items()});ids[r['source_id']]=counter
                if table=='core.company':co=counter
                values={k:(str(v[k]) if isinstance(v[k],Decimal) else v[k]) for k in n.COLUMNS[table] if k in v}
                if table!='core.company':values['company_id']=co
                conn.execute(text(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join(':'+k for k in values)})"),values)
                conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES(:w,:r,:t,:i,:sid,:status,:sha)'),dict(w=wid,r=rev,t=table,i=counter,sid=r['source_id'],status=r['source_status'],sha=r['sha256']))
            conn.execute(text('INSERT INTO pilot_bridge.projection_manifest VALUES(:w,:c,:r,:h,:s,:d)'),dict(w=wid,c=co,r=rev,h=plan['source_state_sha256'],s=json.dumps(plan['summary']),d='2026-11-30'))
            conn.execute(text('INSERT INTO pilot_bridge.reader_scope VALUES(:role,:w,:c)'),dict(role='role_'+wid,w=wid,c=co))
    return e

# A combined manifest must never be mistaken for the historical 19-table view.
with sqlite_projection([p]).begin() as con:
    con.execute(text("UPDATE pilot_bridge.projection_manifest SET summary=:s"),{'s':json.dumps({'rc312_unified':{}})})
    try:n.query_projection(con,'WA',1,p['source_state_sha256']);raise AssertionError('Partial combined view accepted')
    except HTTPException as exc:assert exc.status_code==409
print('PASS combined projection not exposed via historical reader')

def actual_pg(plans,url,td):
    # Dedicated synthetic instance with RC12 normalized DDL already installed.
    u=make_url(url);assert os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and u.drivername=='postgresql+psycopg' and (u.database or '').startswith('diavifin_test_')
    res=apply_many_test(plans,url,'RC13_RECIPE');assert len(res)==2 and all(x['mapped']==9 for x in res)
    env=os.environ.copy();env.update(PGHOST=u.host or 'localhost',PGPORT=str(u.port or 5432),PGUSER=u.username or '',PGPASSWORD=u.password or '',PGDATABASE=u.database)
    subprocess.run(['psql','-X','-v','ON_ERROR_STOP=1','-f',str(ROOT/'database/RC13_projection_rls.sql')],env=env,check=True,timeout=60)
    e=create_engine(u,hide_parameters=True);roles={};config={}
    try:
        with e.begin() as conn:
            for plan in plans:
                wid=plan['workspace_id'];role='df_rc13_'+secrets.token_hex(6);password=secrets.token_urlsafe(24)
                # Both strings generated here from a restricted alphabet, never provided by HTTP.
                assert re.fullmatch('[a-z0-9_]+',role) and re.fullmatch('[A-Za-z0-9_-]+',password)
                conn.exec_driver_sql(f"CREATE ROLE {role} LOGIN PASSWORD '{password}' INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS")
                conn.exec_driver_sql(f'GRANT diavifin_projection_reader TO {role}')
                conn.execute(text('INSERT INTO pilot_bridge.reader_scope SELECT :role,workspace_id,company_id FROM pilot_bridge.projection_manifest WHERE workspace_id=:wid'),dict(role=role,wid=wid))
                roles[wid]=role;config[wid]=u.set(username=role,password=password).render_as_string(hide_password=False)
        path=Path(td)/'reader-config.json';path.write_text(json.dumps(config));path.chmod(0o600);os.environ['DIAVIFIN_ENABLE_NORMALIZED_RECIPE']='1';os.environ['DIAVIFIN_NORMALIZED_READER_CONFIG']=str(path)
        for plan in plans:
            wid=plan['workspace_id'];other=next(x['workspace_id'] for x in plans if x['workspace_id']!=wid);rev=plan['source_revision'];sha=plan['source_state_sha256']
            out=n.read_projection(wid,rev,sha,'treasury.bank_transaction',0,1);assert len(out['rows'])==1 and out['next_after'] is not None and out['rows'][0]['debit']=='50.0000'
            reader=create_engine(make_url(config[wid]),poolclass=NullPool,hide_parameters=True)
            try:
                with reader.begin() as conn:
                    assert conn.execute(text('SELECT count(*) FROM core.company')).scalar_one()==1
                    assert conn.execute(text('SELECT count(*) FROM treasury.bank_transaction')).scalar_one()==2
                    assert conn.execute(text('SELECT count(*) FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),dict(w=other)).scalar_one()==0
                    # Changing a GUC or current role cannot change session_user.
                    conn.execute(text("SELECT set_config('app.company_id','999',true)"));conn.execute(text('SET LOCAL ROLE diavifin_projection_reader'))
                    assert conn.execute(text('SELECT count(*) FROM core.company')).scalar_one()==1
                for sql in ('UPDATE core.company SET legal_name=legal_name','SELECT * FROM documents.document','SELECT * FROM accounting.v_mapping_basis_control','UPDATE pilot_bridge.reader_scope SET workspace_id=workspace_id'):
                    try:
                        with reader.begin() as conn:conn.execute(text(sql))
                        raise AssertionError('Privilege unexpectedly granted')
                    except DBAPIError:pass
            finally:reader.dispose()
        print('PASS actual PostgreSQL multi-company import, dedicated logins, RLS cross-company isolation, forbidden view/write, precise NUMERIC')
    finally:e.dispose()

with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'pilot.sqlite3')
    admin,viewer,outside=[c.create_account('rc13-'+k,'Synthetic '+k,PW,k=='admin') for k in ('admin','viewer','outside')]
    def login(k):
        t=TestClient(app);t.post(B+'/login',headers=H,json={'login':'rc13-'+k,'password':PW}).raise_for_status();return t
    a,v,o=map(login,('admin','viewer','outside'));plans=[]
    for tag in ('A','B'):
        wid=a.post(B+'/admin/workspaces',headers=H,json={'label':'Synthetic '+tag}).json()['id'];path=B+'/workspaces/'+wid
        a.put(path,headers=H,json={'revision':0,'state':fixture(tag)}).raise_for_status()
        plans.append(read_plan(Path(td)/'pilot.sqlite3',wid))
    wid=plans[0]['workspace_id'];other=plans[1]['workspace_id'];ep=B+'/workspaces/'+wid+'/normalized';adm=B+'/admin/workspaces/'+wid
    a.put(adm+'/members',headers=H,json={'user_id':viewer,'role':'viewer'}).raise_for_status()
    assert TestClient(app).get(ep).status_code==401 and o.get(ep).status_code==404
    assert v.get(B+'/workspaces/'+other+'/normalized').status_code==404
    assert v.get(ep).status_code==503  # disabled by default
    pg=os.getenv('DIAVIFIN_TEST_DATABASE_URL')
    original=n.read_projection
    if pg:actual_pg(plans,pg,td)
    else:
        e=sqlite_projection(plans)
        def adapter(w,rev,digest,table,after,limit):
            with e.connect() as conn:return n.query_projection(conn,w,rev,digest,table,after,limit,'role_'+w)
        n.read_projection=adapter
        with e.connect() as conn:
            try:n.query_projection(conn,other,1,plans[1]['source_state_sha256'],'core.company',reader_role='role_'+wid);raise AssertionError('Scope mismatch accepted')
            except HTTPException as ex:assert ex.status_code==404
        print('SKIP PostgreSQL apply/RLS: no disposable server configured; actual SQLite query fixture only')
    try:
        q=v.get(ep);q.raise_for_status();assert q.json()['stale'] is False and len(q.json()['tables'])==19
        q=v.get(ep,params={'table':'treasury.bank_transaction','limit':1});q.raise_for_status();first=q.json();assert len(first['rows'])==1 and first['rows'][0]['cheque_number']=='000123' and first['next_after'] and first['rows'][0]['source_id']=='tx1' and len(first['rows'][0]['source_sha256'])==64
        q=v.get(ep,params={'table':'treasury.bank_transaction','after':first['next_after'],'limit':1});q.raise_for_status();assert q.json()['rows'][0]['original_label']=='Credit A' and q.json()['next_after'] is None
        assert v.get(ep,params={'table':'documents.document'}).status_code==404
        assert v.get(ep,params={'table':'core.company; DELETE FROM core.company'}).status_code==404
        assert v.get(ep,params={'limit':101}).status_code==422
        assert v.post(ep,headers=H,json={}).status_code==405
        if os.getenv('DIAVIFIN_RC13_BROWSER')=='1':
            import shutil
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(12000);errors=[];page.on('pageerror',lambda ex:errors.append(str(ex)))
                def transport(path):
                    r=v.get(path);return {'status':r.status_code,'text':r.text}
                page.expose_function('recipeTransport',transport)
                html=v.get('/workspace/'+wid+'/normalized').text.replace("wid=parts[2]||''",'wid='+json.dumps(wid));bridge='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path);return new Response(r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
                page.set_content(html.replace('<script>',bridge+'<script>',1));page.wait_for_selector('#register',state='visible');page.locator('#table').select_option('treasury.bank_transaction');page.locator('#load').click();page.wait_for_selector('#rows tr:has-text("000123")');assert page.locator('#rows tr').count()==2;page.screenshot(path=str(ROOT/'docs'/'normalized_projection.png'),full_page=True);assert not errors,errors;browser.close()
            print('PASS RC13 Chromium relational register via real FastAPI and SQLite query fixture')
        a.put(adm+'/members/'+viewer+'/read-policy',headers=H,json={'mode':'filtered','forms':{'core.company':['code']},'approved_only':False}).raise_for_status();assert v.get(ep).status_code==403
        a.put(adm+'/members/'+viewer+'/read-policy',headers=H,json={'mode':'full','forms':{},'approved_only':True}).raise_for_status()
        live=a.get(B+'/workspaces/'+wid).json();live['state']['rows']['core.company'][0]['values']['trade_name']='Changed';a.put(B+'/workspaces/'+wid,headers=H,json={'revision':live['revision'],'state':live['state']}).raise_for_status()
        assert v.get(ep).json()['stale'] is True and v.get(ep,params={'table':'core.company'}).status_code==409
        a.put(adm+'/members',headers=H,json={'user_id':viewer,'role':'none'}).raise_for_status();assert v.get(ep).status_code==404
    finally:
        n.read_projection=original
        if not pg:e.dispose()
    print('PASS RC13 API membership, filtered denial, pagination, allowlist, stale rejection, disabled default, no write')

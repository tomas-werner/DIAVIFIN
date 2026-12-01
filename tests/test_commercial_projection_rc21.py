"""RC21: exact commercial bridge preparation, relational queries and optional PG16.
SQLite is only a query fixture; PostgreSQL DDL, generated columns and RLS are
verified only when the explicitly disposable PostgreSQL recipe is executed.
"""
import copy, json, os, re, secrets, subprocess, sys, tempfile
from pathlib import Path
from decimal import Decimal
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import StaticPool,NullPool
from fastapi import HTTPException
from backend.normalized_bridge import TABLES,VALUE_COLUMNS,REFERENCE_COLUMNS,prepare,verify_plan,invoice_totals,apply_many_test
from backend import normalized_read as nr
from backend.collaboration import empty_state
from tools.audit_schema import Inventory
ROOT=Path(__file__).resolve().parents[1]

def row(id,v,year='fy',company='co',status='approved'):
    return {'id':id,'company':company,'year':year,'values':v,'status':status,'created':'2026-01-01T00:00:00Z','updated':'2026-01-01T00:00:00Z','version':1}

def fixture(tag):
    s=empty_state();r=s['rows']
    r['core.company']=[row('co',{'code':tag,'legal_name':'Synthetic '+tag,'country_code':'MA','currency_code':'MAD','accounting_standard':'CGNC'},'', '')]
    r['core.fiscal_year']=[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'')]
    r['core.period']=[row('period',{'fiscal_year_id':'fy','label':'2026','period_type':'year','start_date':'2026-01-01','end_date':'2026-12-31'})]
    r['operations.party']=[row('cust',{'code':'C1','legal_name':'Customer '+tag,'is_customer':True},''),row('supp',{'code':'S1','legal_name':'Supplier '+tag,'is_supplier':True},'')]
    r['treasury.cash_account']=[row('cash',{'code':'CS','label':'Cash','currency_code':'MAD'},'')]
    def inv(id,number,kind='invoice',party='cust',direction='sale',**kw):return row(id,dict(invoice_number=number,invoice_kind=kind,party_id=party,direction=direction,period_id='period',invoice_date='2026-02-01',currency_code='MAD',**kw))
    # Credit note appears before its original in source; bridge must order correctly.
    r['operations.invoice']=[inv('cn','AV-1','credit_note',original_invoice_id='inv-b'),inv('inv-a','F-01'),inv('inv-b','F-02',due_date='2026-03-15'),inv('inv-c','A-01',party='supp',direction='purchase')]
    def line(id,iid,price,tax='0',quantity='1',disc='0',**kw):return row(id,dict(invoice_id=iid,line_number=1,label='Service',unit_price=price,quantity=quantity,discount_rate=disc,tax_rate=tax,**kw))
    r['operations.invoice_line']=[line('la','inv-a','1000','0.2',gross_amount='1200.0000'),line('lb','inv-b','500'),line('lc','inv-c','700'),line('ln','cn','100')]
    r['operations.invoice_due']=[row('d1',dict(invoice_id='inv-a',sequence_no=1,due_date='2026-03-01',amount='600')),row('d2',dict(invoice_id='inv-a',sequence_no=2,due_date='2026-04-01',amount='600'))]
    def payment(id,party,direction,amount):return row(id,dict(party_id=party,period_id='period',cash_account_id='cash',payment_date='2026-02-15',cleared_on='2026-02-20',direction=direction,method='cash',payment_state='cleared',currency_code='MAD',amount=amount,payment_reference=id))
    r['treasury.payment']=[payment('p1','cust','incoming','900.1250'),payment('p2','supp','outgoing','300')]
    r['operations.payment_allocation']=[row('a1',dict(invoice_id='inv-a',payment_id='p1',invoice_due_id='d1',allocated_on='2026-02-20',invoice_amount='400',payment_amount='400')),row('a2',dict(invoice_id='inv-c',payment_id='p2',allocated_on='2026-02-20',invoice_amount='200',payment_amount='200'),status='draft')]
    r['operations.credit_allocation']=[row('ca',dict(invoice_id='inv-b',credit_note_id='cn',allocated_on='2026-02-20',amount='100'))]
    return s

def expect_refusal(state,code,id,key,value):
    bad=copy.deepcopy(state);next(r for r in bad['rows'][code] if r['id']==id)['values'][key]=value
    try:prepare(bad,'WA',2);raise AssertionError(f'{code}.{key} accepted')
    except ValueError:pass

def sqlite_query_fixture(plans):
    e=create_engine('sqlite://',poolclass=StaticPool)
    with e.begin() as conn:
        for schema in ('core','accounting','operations','treasury','pilot_bridge'):conn.exec_driver_sql(f"ATTACH DATABASE ':memory:' AS {schema}")
        for t,cols in nr.COLUMNS.items():
            cc=list(cols)+([] if t=='core.company' else ['company_id'])+(['deleted_at'] if t in nr.SOFT_DELETE else [])
            conn.exec_driver_sql(f"CREATE TABLE {t} ({','.join(k+' '+('INTEGER' if k=='id' or k=='company_id' else 'TEXT') for k in cc)})")
        conn.exec_driver_sql('CREATE TABLE pilot_bridge.projection_manifest(workspace_id TEXT,company_id INTEGER,source_revision INTEGER,source_state_sha256 TEXT,summary TEXT,created_at TEXT)')
        conn.exec_driver_sql('CREATE TABLE pilot_bridge.reader_scope(role_name TEXT,workspace_id TEXT,company_id INTEGER)')
        conn.exec_driver_sql('CREATE TABLE pilot_bridge.source_map(workspace_id TEXT,source_revision INTEGER,target_table TEXT,target_id INTEGER,source_id TEXT,source_status TEXT,row_sha256 TEXT)')
        i=0
        for p in plans:
            ids={};co=None
            for r in p['rows']:
                i+=1;t=r['table'];v=dict(r['values'],id=i);v.update({k:ids[rid] for k,rid in r['references'].items()});ids[r['source_id']]=i
                if t=='core.company':co=i
                # Explicit expected totals in the fixture, NOT a PG generated-column test.
                if t=='operations.invoice_line':v.update(invoice_totals(v))
                values={k:str(v[k]) if isinstance(v[k],Decimal) else v[k] for k in nr.COLUMNS[t] if k in v}
                if t!='core.company':values['company_id']=co
                conn.execute(text(f"INSERT INTO {t} ({','.join(values)}) VALUES ({','.join(':'+k for k in values)})"),values)
                conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES(:w,:rev,:t,:i,:sid,:status,:sha)'),dict(w=p['workspace_id'],rev=p['source_revision'],t=t,i=i,sid=r['source_id'],status=r['source_status'],sha=r['sha256']))
            conn.execute(text('INSERT INTO pilot_bridge.projection_manifest VALUES(:w,:co,:rev,:sha,:s,:d)'),dict(w=p['workspace_id'],co=co,rev=p['source_revision'],sha=p['source_state_sha256'],s=json.dumps(p['summary']),d='2026-11-30'))
            conn.execute(text('INSERT INTO pilot_bridge.reader_scope VALUES(:role,:w,:co)'),dict(role='reader_'+p['workspace_id'],w=p['workspace_id'],co=co))
    return e

def pg_recipe(plans,url):
    u=make_url(url);assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and u.drivername=='postgresql+psycopg' and (u.database or '').startswith('diavifin_test_')
    out=apply_many_test(plans,url,'RC21_SYNTHETIC');assert len(out)==2 and all(x['mapped']==len(plans[0]['rows']) for x in out)
    env=os.environ.copy();env.update(PGHOST=u.host or 'localhost',PGPORT=str(u.port or 5432),PGUSER=u.username or '',PGPASSWORD=u.password or '',PGDATABASE=u.database)
    subprocess.run(['psql','-X','-v','ON_ERROR_STOP=1','-f',str(ROOT/'database/RC13_projection_rls.sql')],env=env,check=True,timeout=60)
    e=create_engine(u,hide_parameters=True);config={}
    try:
        with e.begin() as conn:
            for p in plans:
                w=p['workspace_id'];role='df_rc21_'+secrets.token_hex(6);password=secrets.token_urlsafe(24)
                assert re.fullmatch('[a-z0-9_]+',role) and re.fullmatch('[A-Za-z0-9_-]+',password)
                conn.exec_driver_sql(f"CREATE ROLE {role} LOGIN PASSWORD '{password}' INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS")
                conn.exec_driver_sql(f'GRANT diavifin_projection_reader TO {role}')
                conn.execute(text('INSERT INTO pilot_bridge.reader_scope SELECT :role,workspace_id,company_id FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),dict(role=role,w=w))
                config[w]=u.set(username=role,password=password)
        for p in plans:
            w=p['workspace_id'];reader=create_engine(config[w],poolclass=NullPool,hide_parameters=True)
            try:
                with reader.begin() as conn:
                    role=nr.assert_reader(conn)
                    for t in TABLES[-7:]:
                        count=conn.execute(text(f'SELECT count(*) FROM {t}')).scalar_one();assert count==p['summary']['eligible'][t],(t,count)
                        assert conn.execute(text(f"SELECT count(*) FROM {t} WHERE validation_status<>'draft'")).scalar_one()==0
                    q=nr.query_projection(conn,w,p['source_revision'],p['source_state_sha256'],'operations.invoice_line',reader_role=role)
                    assert next(r for r in q['rows'] if r['source_id']=='la')['gross_amount']=='1200.0000'
                    assert conn.execute(text('SELECT count(*) FROM pilot_bridge.projection_manifest')).scalar_one()==1
                    conn.execute(text("SELECT set_config('app.company_id','999',true)"));assert conn.execute(text('SELECT count(*) FROM operations.invoice')).scalar_one()==4
                try:
                    with reader.begin() as conn:conn.execute(text('UPDATE operations.invoice SET invoice_number=invoice_number'))
                    raise AssertionError('write accepted')
                except DBAPIError:pass
            finally:reader.dispose()
    finally:e.dispose()
    print('PASS actual PG: nineteen table contract, commercial generated totals, two tenant scopes, draft-only transfer and denied writes')

def main():
    inventory=Inventory();inventory.feed(ROOT/'database/DIAVIFIN_database.sql')
    for t in TABLES:
        assert (VALUE_COLUMNS[t]|set(REFERENCE_COLUMNS[t])|set(nr.COLUMNS[t]))<=set(inventory.table(t)['columns']),t
    assert len(TABLES)==19 and set(TABLES)==set(nr.COLUMNS)
    policy=(ROOT/'database/RC13_projection_rls.sql').read_text();assert all("'"+t+"'" in policy for t in TABLES)
    s=fixture('A');p=prepare(s,'WA',2);p2=prepare(fixture('B'),'WB',2)
    assert p['summary']['commercial_review']=={'records':16,'issues':0,'validation':'source_business_rules_checked'},p['summary']
    assert all(t in p['summary']['eligible'] for t in TABLES[-7:]);assert verify_plan(p)==len(p['rows'])
    rows={r['source_id']:r for r in p['rows']};order=list(rows);assert order.index('inv-b')<order.index('cn')<order.index('ca')
    assert rows['cn']['references']['original_invoice_id']=='inv-b';assert rows['a1']['references']['invoice_due_id']=='d1';assert rows['a1']['values']['validation_status']=='draft' and rows['a1']['source_status']=='approved'
    assert rows['p1']['values']['amount']==Decimal('900.1250');assert invoice_totals(rows['la']['values'])['gross_amount']==Decimal('1200.0000')
    assert invoice_totals(dict(quantity=Decimal('0.5'),unit_price=Decimal('0.0001'),discount_rate=Decimal(0),tax_rate=Decimal('0.5')))==dict(net_amount=Decimal('0.0001'),tax_amount=Decimal('0.0001'),gross_amount=Decimal('0.0002'))
    # Explicitly report nontransferred relations rather than manufacturing target IDs.
    omitted=copy.deepcopy(s);omitted['rows']['operations.invoice'][1]['values']['project_id']='not-integrated';assert prepare(omitted,'WA',2)['summary']['omitted_nonempty_fields']['operations.invoice.project_id']==1
    for case in [('operations.invoice_due','d1','amount','601'),('operations.invoice_line','la','gross_amount','1200.0001'),('operations.invoice_line','la','tax_rate','1.01'),('operations.invoice','inv-a','period_id','missing'),('operations.invoice','cn','original_invoice_id','inv-c'),('operations.invoice','inv-a','currency_code','EUR'),('operations.invoice','inv-a','fx_rate_to_base','2'),('treasury.payment','p1','cash_account_id','missing'),('treasury.payment','p1','cleared_on','2026-02-01'),('operations.payment_allocation','a1','invoice_due_id','d2x'),('operations.payment_allocation','a1','invoice_amount','901'),('operations.credit_allocation','ca','amount','101')]:expect_refusal(s,*case)
    bad=copy.deepcopy(p);next(r for r in bad['rows'] if r['source_id']=='a1')['references']['payment_id']='cust'
    try:verify_plan(bad);raise AssertionError('wrong reference type accepted')
    except ValueError:pass
    e=sqlite_query_fixture([p,p2])
    try:
        with e.connect() as conn:
            q=nr.query_projection(conn,'WA',2,p['source_state_sha256'],'operations.invoice_line',limit=1,reader_role='reader_WA');assert q['next_after'] and len(q['rows'])==1 and q['rows'][0]['gross_amount']=='1200.0000'
            q=nr.query_projection(conn,'WA',2,p['source_state_sha256'],'operations.payment_allocation',reader_role='reader_WA');assert {r['source_id'] for r in q['rows']}=={'a1','a2'} and all(r['validation_status']=='draft' for r in q['rows'])
            for w,rev,role,expected in [('WB',2,'reader_WA',404),('WA',3,'reader_WA',409)]:
                try:nr.query_projection(conn,w,rev,p['source_state_sha256'],'operations.invoice',reader_role=role);raise AssertionError('access accepted')
                except HTTPException as ex:assert ex.status_code==expected
    finally:e.dispose()
    print('PASS RC21: 19-table column contracts, commercial plan, exact totals, original invoice order, status provenance, 12 invalid cases, scope/pagination/staleness in SQLite query fixture')
    if os.getenv('DIAVIFIN_TEST_DATABASE_URL'):pg_recipe([p,p2],os.environ['DIAVIFIN_TEST_DATABASE_URL'])
    else:print('SKIP actual PostgreSQL transfer and RLS (no disposable server configured)')
if __name__=='__main__':main()

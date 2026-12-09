"""RC05.4: SQLite reference + mocked SQL transport, optional physical Cloud4 recipe.
Only synthetic data, never a live database. --postgres requires cumulative SQL.
"""
from copy import deepcopy
import json, os, secrets, sqlite3, sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from sqlalchemy.engine import URL
from backend import normalized_pg_adapter as m, normalized_matching as matching
from backend.normalized_statements import money, digest

DEFAULT=dict(co=1,fy=1,customer=3,sales=4,bank=5,party=7,e1=11,e2=12,l1=21,l2=22,l3=23,l4=24,bank_id=8,stmt=9,tx=10)


def reference(ids=None):
    """Independent SQLite integer-cent ledger aggregation, same generated identities."""
    k=DEFAULT if ids is None else ids
    a=dict(company_id=k['co'],fiscal_year_id=k['fy'],start_date='2028-01-01',end_date='2028-01-31',include_aging=True,bank_account_ids=[k['bank_id']])
    with sqlite3.connect(':memory:') as c:
        c.row_factory=sqlite3.Row
        c.executescript('CREATE TABLE account(id INTEGER PRIMARY KEY,code TEXT,name TEXT);CREATE TABLE line(id INTEGER PRIMARY KEY,entry INTEGER,n INTEGER,account INTEGER,day TEXT,number TEXT,label TEXT,d INTEGER,c INTEGER);')
        c.executemany('INSERT INTO account VALUES(?,?,?)',[(k['customer'],'3421','Customers'),(k['sales'],'7111','Sales'),(k['bank'],'5141','Bank')])
        c.executemany('INSERT INTO line VALUES(?,?,?,?,?,?,?,?,?)',[(k['l1'],k['e1'],1,k['customer'],'2028-01-15','INV','Invoice',10000,0),(k['l2'],k['e1'],2,k['sales'],'2028-01-15','INV','Invoice',0,10000),(k['l3'],k['e2'],1,k['bank'],'2028-01-25','PAY','Payment',4000,0),(k['l4'],k['e2'],2,k['customer'],'2028-01-25','PAY','Payment',0,4000)])
        balance=[];lines=[]
        for r in c.execute('SELECT a.*,sum(l.d) AS md,sum(l.c) AS mc FROM account a JOIN line l ON a.id=l.account GROUP BY a.id ORDER BY a.code,a.id'):
            close=r['md']-r['mc'];balance.append(dict(account_id=r['id'],account_code=r['code'],account_name=r['name'],opening_debit='0.00',opening_credit='0.00',movement_debit=money(r['md']),movement_credit=money(r['mc']),closing_debit=money(max(close,0)),closing_credit=money(max(-close,0))))
        for r in c.execute('SELECT l.*,a.code,a.name,sum(l.d-l.c) OVER(PARTITION BY l.account ORDER BY l.day,l.entry,l.n ROWS UNBOUNDED PRECEDING) AS running FROM line l JOIN account a ON a.id=l.account ORDER BY a.code,a.id,l.day,l.entry,l.n'):
            lines.append(dict(line_id=r['id'],entry_id=r['entry'],line_number=r['n'],account_id=r['account'],account_code=r['code'],account_name=r['name'],accounting_date=r['day'],entry_number=r['number'],journal_code='OD',entry_label=r['label'],line_label=r['label'],debit=money(r['d']),credit=money(r['c']),running_balance=money(r['running'])))
    common=dict(recipe_only=True,currency='MAD',company_id=k['co'],fiscal_year_id=k['fy'],fiscal_year_start=a['start_date'])
    book=dict(**common,start_date=a['start_date'],end_date=a['end_date'],balance=balance,ledger=lines)
    aux=[]
    for l in sorted((x for x in lines if x['account_id']==k['customer']),key=lambda x:x['line_id']):
        is_invoice=l['line_id']==k['l1'];aux.append({**{key:l[key] for key in ('line_id','entry_id','account_id','account_code','accounting_date','debit','credit')},'party_type':'customer','party_id':k['party'],'auxiliary_code':'C01','due_date':'2028-02-15' if is_invoice else None,'allocated':'0.00','residual':l['debit'] if is_invoice else l['credit'],'eligibility':'eligible','bucket':'not_due' if is_invoice else 'opposite_side'})
    age=dict(**common,as_of=a['end_date'],coverage_complete=True,lines=aux,summary=sorted([{**{key:l[key] for key in matching.GROUP},'residual_debit':l['debit'],'residual_credit':l['credit']} for l in aux],key=lambda x:x['bucket']),book_balance=[dict(account_id=k['customer'],closing_debit='60.00',closing_credit='0.00')])
    b=dict(**common,as_of=a['end_date'],bank_account_id=k['bank_id'],account_id=k['bank'],statement_count=1,bank_opening='0.00',bank_closing='40.00',book_closing='40.00',difference='0.00',bank_unmatched_net='40.00',book_unmatched_net='40.00',bank_lines=[dict(id=k['tx'],statement_id=k['stmt'],date='2028-01-25',value_date=None,label='Payment',bank_reference=None,cheque_number='000045',signed_amount='40.00',allocated='0.00',residual='40.00')],book_lines=[dict(id=k['l3'],entry_id=k['e2'],date='2028-01-25',entry_number='PAY',label='Payment',eligibility='eligible',signed_amount='40.00',allocated='0.00',residual='40.00')],allocations=[])
    return a,book,age,[b]


class Result:
    def __init__(self,v):self.v=v
    def scalar_one(self):return self.v
    def mappings(self):return self
    def one(self):return self.v
    def scalars(self):return self
    def all(self):return self.v
    def __iter__(self):return iter(self.v)

class Connection:
    def __init__(self,url,book,age,banks):
        self.info=dict(db=url.database,version=160000,login=url.username,active_role=url.username,rolsuper=False,rolbypassrls=False,rolcreaterole=False,rolcreatedb=False,rolreplication=False,rolcanlogin=True,isolation='repeatable read',read_only='off')
        self.roles=[m.ROLE];self.checks={q:False for q in (m.PILOT_SQL,m.OWNER_SQL,m.SCHEMA_SQL,m.TABLE_SQL)};self.oids=[101,102,103];self.book=book;self.age=age;self.banks={x['bank_account_id']:x for x in banks};self.calls=[];self.rolled=False;self.closed=False;self.disposed=False;self.fail_sql=None
    def connect(self):return self
    def begin(self):return self
    def __enter__(self):return self
    def __exit__(self,*args):self.closed=True
    def rollback(self):self.rolled=True
    def dispose(self):self.disposed=True
    def execute(self,q,params=None):
        q=str(q);self.calls.append((q,params))
        if q==self.fail_sql:raise RuntimeError('Synthetic SQL failure')
        if q.startswith('SET '):return Result(None)
        if q==m.IDENTITY_SQL:return Result(self.info)
        if q==m.PARENTS_SQL:return Result(self.roles)
        if q in self.checks:return Result(self.checks[q])
        if q==m.FUNC_SQL:return Result(101+m.FUNCTIONS.index(params['signature']))
        if q==m.ROUTINE_SQL:return Result(self.oids)
        if q==m.LEDGER_SQL:return Result(self.book)
        if q==m.AGING_SQL:return Result(self.age)
        if q==m.BANK_SQL:return Result(self.banks[params['bank_account_id']])
        raise AssertionError('Unexpected SQL '+q)


def offline():
    a,b,age,banks=reference();out=m.reconcile(a,b,age,banks);labels=[]
    def ck(label,value):
        assert value,label;labels.append(label)
    def reject(label,fn):
        try:fn()
        except (ValueError,TypeError,KeyError,RuntimeError):labels.append(label);return
        raise AssertionError('Accepted: '+label)
    ck('SQLite reference exact report',out['reconciliation']['ledger_lines']==4 and out['reconciliation']['aging_lines']==2)
    ck('Zero bank gap retains residuals',banks[0]['difference']=='0.00' and banks[0]['bank_unmatched_net']=='40.00')
    ck('Parity replay',m.compare_reference(a,out,deepcopy(out))['exact_report_parity'])
    ck('No go',not out['production_authorized'] and not out['http_enabled'])
    ck('Reference origin not asserted',not m.compare_reference(a,out,out)['reference_origin_independently_verified'])
    for key,value in [('company_id',True),('fiscal_year_id',0),('start_date','2028-02-30'),('end_date','2027-12-31'),('bank_account_ids',[8,8]),('bank_account_ids',[True]),('bank_account_ids',list(range(1,12))),('include_aging',1),('sql','SELECT 1')]:
        reject('Invalid request '+key,lambda:m.parse(json.dumps({**a,key:value})))
    reject('Duplicate JSON',lambda:m.parse('{"company_id":1,"company_id":2}'))
    reject('Unknown report scope',lambda:m.reconcile({**a,'company_id':2},b,age,banks))
    reject('Missing aging',lambda:m.reconcile(a,b,None,banks))
    reject('Missing bank',lambda:m.reconcile(a,b,age,[]))
    reject('Unexpected bank',lambda:m.reconcile({**a,'bank_account_ids':[]},b,age,banks))
    reject('Partial fiscal year',lambda:m.reconcile({**a,'start_date':'2028-01-02'},{**b,'start_date':'2028-01-02'},age,banks))
    age2=deepcopy(age);age2['lines'][0]['entry_id']=999
    reject('Self-consistent aging wrong entry',lambda:m.reconcile(a,b,age2,banks))
    age2=deepcopy(age);age2['lines'][0]['line_id']=999
    reject('Self-consistent aging wrong line',lambda:m.reconcile(a,b,age2,banks))
    age2=deepcopy(age);age2['lines'][0]['debit']='101.00';age2['lines'][0]['residual']='101.00';age2['summary'][0]['residual_debit']='101.00';age2['book_balance'][0]['closing_debit']='61.00'
    reject('Self-consistent aging wrong balance',lambda:m.reconcile(a,b,age2,banks))
    for key,value in [('id',999),('entry_id',999),('entry_number','Other'),('label','Other'),('date','2028-01-26')]:
        bs=deepcopy(banks);bs[0]['book_lines'][0][key]=value
        reject('Self-consistent bank wrong '+key,lambda:m.reconcile(a,b,age,bs))
    bs=deepcopy(banks);bs[0]['bank_lines'][0]['cheque_number']='OTHER';alternate=m.reconcile(a,b,age,bs)
    reject('Exact parity catches valid alternative bank reference',lambda:m.compare_reference(a,out,alternate))
    modified={**out,'http_enabled':True};modified['sha256']=digest({k:v for k,v in modified.items() if k!='sha256'})
    reject('Rehashed altered scope',lambda:m.compare_reference(a,modified,out))
    env={'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':'postgresql+psycopg://fixture:fake@127.0.0.1:5432/diavifin_test_normalized_cloud4'}
    url=m.target(env)
    for key,value in [('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST','0'),('DIAVIFIN_CLOUD4_DATABASE_URL',env['DIAVIFIN_CLOUD4_DATABASE_URL'].replace('127.0.0.1','neon.example')+'?sslmode=verify-full'),('DIAVIFIN_CLOUD4_DATABASE_URL',env['DIAVIFIN_CLOUD4_DATABASE_URL'].replace('cloud4','cloud4_other')),('DIAVIFIN_CLOUD4_DATABASE_URL',env['DIAVIFIN_CLOUD4_DATABASE_URL']+'?sslmode=require'),('DATABASE_URL','postgresql+psycopg://x:y@127.0.0.1/diavifin_test_other')]:
        reject('Target blocked '+key,lambda:m.target({**env,key:value}))
    def call(c):
        with patch.object(m,'create_engine',return_value=c) as factory:
            try:return m.execute(json.dumps(a),env)
            finally:
                assert factory.call_args.kwargs['hide_parameters'] and factory.call_args.kwargs['isolation_level']=='REPEATABLE READ'
    c=Connection(url,b,age,banks);ck('Transport exact parity',call(c)==out)
    ck('Rollback and dispose',c.rolled and c.closed and c.disposed)
    ck('Fixed parameterized SQL',[(q,p) for q,p in c.calls if q in (m.LEDGER_SQL,m.AGING_SQL,m.BANK_SQL)]==[(m.LEDGER_SQL,{k:a[k] for k in m.ledger.FIELDS}),(m.AGING_SQL,dict(company_id=1,fiscal_year_id=1,as_of=a['end_date'])),(m.BANK_SQL,dict(company_id=1,fiscal_year_id=1,as_of=a['end_date'],bank_account_id=8))])
    for key,value in [('db','wrong'),('version',140000),('login','wrong'),('active_role','wrong'),('rolsuper',True),('rolbypassrls',True),('rolcreaterole',True),('rolcreatedb',True),('rolreplication',True),('rolcanlogin',False),('isolation','read committed'),('read_only','on')]:
        c=Connection(url,b,age,banks);c.info[key]=value;reject('Runtime '+key,lambda:call(c));assert c.rolled and c.disposed and not any(q==m.LEDGER_SQL for q,_ in c.calls)
    for roles in ([],[m.ROLE,'other'],['diavifin_v5_bank_operator']):
        c=Connection(url,b,age,banks);c.roles=roles;reject('Role '+str(roles),lambda:call(c));assert c.rolled and c.disposed
    for i,q in enumerate((m.PILOT_SQL,m.OWNER_SQL,m.SCHEMA_SQL,m.TABLE_SQL)):
        c=Connection(url,b,age,banks);c.checks[q]=True;reject('Privilege or pilot '+str(i),lambda:call(c));assert c.rolled and c.disposed
    for oids in ([101,102],[101,102,103,104]):
        c=Connection(url,b,age,banks);c.oids=oids;reject('Routine allowlist '+str(oids),lambda:call(c));assert c.rolled and c.disposed
    c=Connection(url,b,age,banks);c.fail_sql=m.BANK_SQL;reject('SQL failure rolls back',lambda:call(c));ck('Failure cleanup',c.rolled and c.disposed)
    sql=(ROOT/'integrations/neutral/v5_rc054_adapter/01_ROLE_RECETTE.sql').read_text()
    ck('No table grant or application mutation','GRANT EXECUTE ON FUNCTION' in sql and 'GRANT USAGE ON SCHEMA cloud4' in sql and not any(x in sql for x in ('GRANT SELECT','GRANT INSERT','GRANT UPDATE','ALTER TABLE','CREATE TABLE')))
    print(json.dumps({'status':'PASS','checks':len(labels),'labels':labels,'reference_sha256':out['sha256'],'physical_postgresql_verified':False,'production_authorized':False}))
    return out


def postgres():
    import psycopg
    from psycopg import sql
    from sqlalchemy.exc import DBAPIError
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    admin=dict(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=os.environ['PGDATABASE'],user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'])
    pw=secrets.token_hex(24);k={}
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('RC054_FIXTURE','RC054 synthetic') RETURNING id")
        k['co']=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'RC054_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'RC054_B','Synthetic B') RETURNING id",(org,))
        for login,co,active in [('rc054_reader',k['co'],True),('rc054_outside',other,True),('rc054_inactive',k['co'],False)]:
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(pw)))
            c.execute(sql.SQL('GRANT diavifin_v5_rc054_reader TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,active))
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            c.execute("INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,'reviewer')",(org,uid))
            c.execute("INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,'reviewer')",(org,co,uid))
        co=k['co'];k['fy']=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'RC054 FY','2028-01-01','2028-12-31') RETURNING id",(co,))
        period=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2028-01-01','2028-01-31') RETURNING id",(co,k['fy']))
        journal=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD','General','general','validated') RETURNING id",(co,))
        for key,code,name,cls,nature,aux in [('customer','3421','Customers','3','asset','customer'),('bank','5141','Bank','5','asset',None),('sales','7111','Sales','7','income',None)]:
            k[key]=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,auxiliary_type,validation_status) VALUES(%s,%s,%s,%s,%s,%s,'validated') RETURNING id",(co,code,name,cls,nature,aux))
        k['party']=one(c,"INSERT INTO operations.party(company_id,code,legal_name,is_customer,is_supplier,account_id,validation_status) VALUES(%s,'C01','Synthetic C01',true,false,%s,'validated') RETURNING id",(co,k['customer']))
        k['bank_id']=one(c,"INSERT INTO treasury.bank_account(company_id,code,bank_name,account_label,currency_code,account_id,validation_status) VALUES(%s,'B001','Synthetic Bank','MAD account','MAD',%s,'validated') RETURNING id",(co,k['bank']))
        k['stmt']=one(c,"INSERT INTO treasury.bank_statement(company_id,bank_account_id,start_date,end_date,opening_balance,closing_balance,validation_status) VALUES(%s,%s,'2028-01-01','2028-01-31',0,40,'validated') RETURNING id",(co,k['bank_id']))
        k['tx']=one(c,"INSERT INTO treasury.bank_transaction(company_id,statement_id,line_number,operation_date,original_label,cheque_number,debit,credit,reported_balance,validation_status) VALUES(%s,%s,1,'2028-01-25','Payment','000045',0,40,40,'validated') RETURNING id",(co,k['stmt']))
        for e,number,day,label,rows in [('e1','INV','2028-01-15','Invoice',[('l1','customer',100,0,'C01','2028-02-15'),('l2','sales',0,100,None,None)]),('e2','PAY','2028-01-25','Payment',[('l3','bank',40,0,None,None),('l4','customer',0,40,'C01',None)])]:
            k[e]=one(c,"INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,validation_status) VALUES(%s,%s,%s,%s,%s,%s,'validated') RETURNING id",(co,journal,period,number,day,label))
            for n,(key,acct,d,cr,aux,due) in enumerate(rows,1):
                k[key]=one(c,"INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,auxiliary_code,label,debit,credit,due_date,validation_status) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,'validated') RETURNING id",(co,k[e],n,k[acct],aux,label,d,cr,due))
            c.execute("UPDATE accounting.journal_entry SET posting_state='posted' WHERE id=%s",(k[e],))
    a,b,age,banks=reference(k);expected=m.reconcile(a,b,age,banks)
    def env(user):return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username=user,password=pw,host='127.0.0.1',port=admin['port'],database=admin['dbname']).render_as_string(hide_password=False)}
    def run(user='rc054_reader',q=a):return m.execute(json.dumps(q),env(user))
    def denied(f):
        try:f()
        except (ValueError,DBAPIError,psycopg.Error):return
        raise AssertionError('Forbidden operation accepted')
    actual=run();assert m.compare_reference(a,actual,expected)['exact_report_parity'];assert run()==actual
    for user in ('rc054_outside','rc054_inactive'):denied(lambda:run(user))
    denied(lambda:run(q={**a,'company_id':other}))
    def direct(q):
        with psycopg.connect(**{**admin,'user':'rc054_reader','password':pw}) as c:c.execute(q)
    denied(lambda:direct('SELECT * FROM accounting.journal_line'))
    denied(lambda:direct('UPDATE accounting.journal_line SET label=label'))
    denied(lambda:direct("SELECT cloud4.actor(1,ARRAY['reviewer'])"))
    with psycopg.connect(**admin) as c:
        c.execute('GRANT diavifin_v5_bank_operator TO rc054_reader')
    try:denied(run)
    finally:
        with psycopg.connect(**admin) as c:c.execute('REVOKE diavifin_v5_bank_operator FROM rc054_reader')
    assert run()==expected
    print('PASS physical PostgreSQL: exact independent SQLite reference, repeated reads, isolation, inactive role, direct data access and extra role denied.')

if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()

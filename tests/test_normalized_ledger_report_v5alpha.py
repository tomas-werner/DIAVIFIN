"""Ledger report contract and optional isolated physical PostgreSQL recipe."""
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import normalized_ledger_report as r
from sqlalchemy.engine import URL

SAMPLE=json.loads((ROOT/'integrations/neutral/v5_ledger_report/02_REPORT.example.json').read_text())


def expected(args):
    def b(i,code,name,od,oc,md,mc,cd,cc):
        return dict(account_id=i,account_code=code,account_name=name,**dict(zip(r.AMOUNTS,(od,oc,md,mc,cd,cc))))
    def l(i,a,code,name,n,d,c,rb):
        return dict(line_id=i,entry_id=11,line_number=n,account_id=a,account_code=code,account_name=name,accounting_date='2028-02-10',entry_number='F1',journal_code='OD',entry_label='February',line_label=name,debit=d,credit=c,running_balance=rb)
    return {**args,'recipe_only':True,'currency':'MAD','fiscal_year_start':'2028-01-01',
        'balance':[b(1,'5141','Bank','100.25','0.00','25.10','0.00','125.35','0.00'),b(2,'7111','Sales','0.00','100.25','0.00','25.10','0.00','125.35')],
        'ledger':[l(10,1,'5141','Bank',1,'25.10','0.00','125.35'),l(11,2,'7111','Sales',2,'0.00','25.10','-125.35')]}


def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid input/readback accepted')
    raw=json.dumps(SAMPLE);a=r.parse(raw);valid=expected(a);assert r.check_result(a,valid)==valid
    for k,v in [('company_id',True),('company_id',0),('fiscal_year_id',1.0),('start_date','2028-02-30'),('end_date','2028-01-01'),('end_date','2200-01-01'),('user_id',1)]:reject(lambda:r.parse(json.dumps({**a,k:v})))
    reject(lambda:r.parse('{"company_id":1,"company_id":2}'));reject(lambda:r.parse(' '*4097));reject(lambda:r.execute(raw,{}))
    for k,v in [('recipe_only',False),('currency','EUR'),('company_id',True),('fiscal_year_id',2),('fiscal_year_start','2028-03-01'),('ledger',[]),('balance',[])]:reject(lambda:r.check_result(a,{**valid,k:v}))
    for k,v in [('account_id',True),('account_code','9999'),('opening_debit','100.251'),('opening_credit','1.00'),('closing_debit','125.34'),('movement_debit',25.10)]:
        b=deepcopy(valid);b['balance'][0][k]=v;reject(lambda:r.check_result(a,b))
    for k,v in [('line_id',11),('line_number',0),('account_id',2),('entry_id',99),('accounting_date','2028-01-31'),('entry_label','Other'),('debit','25.11'),('credit','1.00'),('running_balance','125.34')]:
        b=deepcopy(valid);b['ledger'][0][k]=v;reject(lambda:r.check_result(a,b))
    b=deepcopy(valid);b['ledger'].reverse();reject(lambda:r.check_result(a,b))
    # All sums in integer cents, including values beyond binary float precision.
    assert r.cents('9999999999999999.99')==999999999999999999
    assert r.cents('-9999999999999999.99',True)==-999999999999999999
    assert r.check_result(a,{**valid,'balance':[],'ledger':[]})['balance']==[]
    # Same snapshot, partial endpoints, idle months, leap day and sign changes.
    span = dict(a, start_date='2028-01-20', end_date='2028-03-05')
    report = expected(span)
    before = deepcopy(report)
    jan, feb, mar = r.monthly_balance(span, report)['months']
    assert report == before
    assert jan['start_date']=='2028-01-20' and jan['end_date']=='2028-01-31'
    assert feb['end_date']=='2028-02-29' and mar['end_date']=='2028-03-05'
    assert jan['totals']['movement_debit']==mar['totals']['movement_credit']=='0.00'
    assert feb['totals']['movement_credit']==feb['totals']['movement_debit']=='25.10'
    for left,right in ((jan,feb),(feb,mar)):
        for prev,nxt in zip(left['balance'],right['balance']):
            assert prev['account_id']==nxt['account_id']
            for side in ('debit','credit'):
                assert prev['closing_'+side]==nxt['opening_'+side]
    assert mar['balance'][1]['closing_credit']=='125.35'
    report['ledger'][0]['debit']='25.11'
    reject(lambda:r.monthly_balance(span,report))
    long_span=dict(span,end_date='2029-01-01')
    reject(lambda:r.monthly_balance(long_span,expected(long_span)))
    crossing=expected(span)
    for i,side in enumerate(('debit','credit')):
        opposite='credit' if side=='debit' else 'debit'
        row=crossing['balance'][i]
        row['opening_'+side]='0.00'
        row['opening_'+opposite]='10.00'
        row['closing_'+side]='15.10'
        crossing['ledger'][i]['running_balance']=('-' if i else '')+'15.10'
    assert r.monthly_balance(span,crossing)['months'][2]['balance'][0]['opening_debit']=='15.10'
    target=URL.create('postgresql+psycopg',username='fixture',password='fake',host='127.0.0.1',database='diavifin_test_normalized_cloud4')
    class Result:
        def __init__(self,val):self.val=val
        def one(self):return self.val
        def scalar_one(self):return self.val
    class Conn:
        def __init__(self,report,role,pilot,privileged):self.report=report;self.role=role;self.pilot=pilot;self.privileged=privileged;self.calls=[];self.committed=False
        def __enter__(self):return self
        def __exit__(self,typ,*a):self.committed=typ is None
        def execute(self,q,args=None):
            q=str(q);self.calls.append(q)
            if 'current_database()' in q:return Result((target.database,160000,target.username,target.username,self.role,False,False,False,False,self.privileged))
            if 'to_regclass' in q:return Result(self.pilot)
            if 'cloud4.ledger_report' in q:return Result(self.report)
            return Result(None)
    class Engine:
        def __init__(self,c):self.c=c;self.disposed=False
        def begin(self):return self.c
        def dispose(self):self.disposed=True
    for report,role,pilot,privileged,ok in [(valid,True,False,False,True),({**valid,'ledger':[]},True,False,False,False),(valid,False,False,False,False),(valid,True,True,False,False),(valid,True,False,True,False)]:
        c=Conn(report,role,pilot,privileged);e=Engine(c)
        with patch.object(r.base,'target_url',return_value=target),patch.object(r,'create_engine',return_value=e):
            if ok:assert r.execute(raw)==valid and c.committed
            else:reject(lambda:r.execute(raw));assert not c.committed
        assert e.disposed
        if not role or pilot or privileged:assert not any('cloud4.ledger_report' in q for q in c.calls)
    c=Conn(valid,True,False,False)
    with patch.object(r.base,'target_url',return_value=target),patch.object(r,'create_engine',return_value=Engine(c)):
        monthly=r.execute(raw,opening_columns=True,monthly=True)
        assert monthly['opening_columns'] and monthly['production_authorized'] is False
        assert monthly['months'][0]['totals']['closing_credit']=='125.35'
        assert sum('cloud4.ledger_report_opening' in q for q in c.calls)==1
    sql=(ROOT/'integrations/neutral/v5_ledger_report/01_INSTALL_RECETTE.sql').read_text()
    for marker in ('SECURITY DEFINER SET search_path=pg_catalog','PERFORM cloud4.lock_company(p_company)','e.posting_state=\'posted\'','l.validation_status=\'validated\'','Incomplete or unbalanced posted entry','Alpha report capacity exceeded','ROWS UNBOUNDED PRECEDING','REVOKE ALL ON FUNCTION','GRANT EXECUTE ON FUNCTION'):
        assert marker in sql,marker
    assert not any(x in sql for x in ('CREATE TABLE','DROP TABLE','DELETE FROM','UPDATE accounting.','INSERT INTO accounting.','EXECUTE format'))
    print(f'PASS offline: {n} invalid requests/readbacks rejected; cents, reconciliation, isolation mocks and SQL static contract.')


def postgres():
    import psycopg
    from psycopg import sql
    from psycopg.types.json import Jsonb
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
    assert os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    db=os.environ['PGDATABASE'];port=int(os.environ['PGPORT']);password=secrets.token_hex(24)
    admin=dict(host='127.0.0.1',port=port,dbname=db,user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'])
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_LEDGER_RECIPE','Synthetic ledger') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_LEDGER_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_LEDGER_B','Synthetic B') RETURNING id",(org,))
        for name,role,company,active in [('author','analyst',co,True),('reviewer','reviewer',co,True),('reader','auditor',co,True),('outside','auditor',other,True),('inactive','auditor',co,False),('nogrant','auditor',co,True)]:
            login='v5ledger_'+name
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            if name in ('author','reviewer'):c.execute(sql.SQL('GRANT diavifin_cloud4_operator TO {}').format(sql.Identifier(login)))
            if name!='nogrant':c.execute(sql.SQL('GRANT diavifin_v5_ledger_reader TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,active))
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
            c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,company,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2028','2028-01-01','2028-12-31') RETURNING id",(co,))
        jan=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2028-01-01','2028-01-31') RETURNING id",(co,fy))
        feb=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Feb','month','2028-02-01','2028-02-29') RETURNING id",(co,fy))
        jr=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD','General','general','validated') RETURNING id",(co,))
        a1=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'5141','Bank','5','asset','validated') RETURNING id",(co,))
        a2=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'7111','Sales','7','income','validated') RETURNING id",(co,))
        a3=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'3455','VAT','3','asset','validated') RETURNING id",(co,))
    def login(name):return psycopg.connect(**{**admin,'user':'v5ledger_'+name,'password':password})
    def submit(request,period,day,amount,decision=None):
        lines=Jsonb([{'account_id':a1,'label':'Bank','debit':amount,'credit':0},{'account_id':a2,'label':'Sales','debit':0,'credit':amount}])
        with login('author') as c:eid=one(c,'SELECT cloud4.submit(%s,%s,%s,%s,%s,%s,%s,%s)',(co,request,jr,period,day,request,request,lines))
        if decision:
            with login('reviewer') as c:assert one(c,'SELECT cloud4.decide(%s,%s,%s,%s,%s)',(co,request,1,decision,'Synthetic review'))==eid
        return eid
    submit('opening',jan,'2028-01-10',100.25,'approve')
    submit('movement',feb,'2028-02-10',25.10,'approve')
    submit('pending',feb,'2028-02-11',80)
    submit('rejected',feb,'2028-02-12',70,'reject')
    args={**SAMPLE,'company_id':co,'fiscal_year_id':fy}
    env={'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='v5ledger_reader',password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    result=r.execute(json.dumps(args),env)
    series=r.execute(json.dumps(dict(args,start_date='2028-01-01')),env,monthly=True)
    first,second=series['months']
    assert first['totals']['movement_debit']==second['totals']['opening_debit']=='100.25'
    assert second['totals']['movement_debit']=='25.10'
    assert second['totals']['closing_credit']=='125.35'
    assert len(first['balance'])==len(second['balance'])==3
    by={b['account_id']:b for b in result['balance']}
    assert len(result['ledger'])==2 and len(by)==3
    assert by[a1]['opening_debit']=='100.25' and by[a1]['movement_debit']=='25.10' and by[a1]['closing_debit']=='125.35'
    assert by[a2]['closing_credit']=='125.35' and by[a3]['closing_debit']=='0.00'
    assert {l['entry_number'] for l in result['ledger']}=={'movement'}
    full=r.execute(json.dumps({**args,'start_date':'2028-01-01'}),env);assert len(full['ledger'])==4
    def denied(name,query,params=()):
        try:
            with login(name) as c:c.execute(query,params).fetchall()
        except psycopg.Error as e:assert e.sqlstate in ('42501','22023','23514','55000'),e.sqlstate;return
        raise AssertionError('Forbidden report accepted')
    q='SELECT cloud4.ledger_report(%s,%s,%s,%s)';values=(co,fy,'2028-02-01','2028-02-29')
    for name in ('outside','inactive','nogrant'):denied(name,q,values)
    denied('reader',q,(other,fy,'2028-02-01','2028-02-29'))
    denied('reader',q,(co,fy,'2027-12-31','2028-02-29'))
    denied('reader','SELECT * FROM accounting.journal_entry')
    denied('reader','SELECT cloud4.submit(%s,%s,%s,%s,%s,%s,%s,%s)',(co,'illegal',jr,feb,'2028-02-20','X','X',Jsonb([])))
    print('PASS physical: approved-only ledger, opening and movement reconciliation, zero accounts, dates and company isolation.')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()

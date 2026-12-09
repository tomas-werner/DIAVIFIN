"""Synthetic Cloud4 reviewer/calendar tests; optional physical PostgreSQL recipe."""
import json
import os
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date,timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import normalized_accounting_approval as r
from backend import normalized_accounting_setup as setup
from sqlalchemy.engine import URL
A,J,Y,P=r.A,r.J,r.Y,r.P
AD={'code':'0514','name':'Synthetic account','nature':'asset','expected_side':'debit','parent_id':None}
JD={'code':'OD-REVIEW','name':'Synthetic journal','journal_type':'general'}
CAL={'company_id':1,'label':'Synthetic FY 2028','start_date':'2028-01-15','end_date':'2028-12-31'}
APP={'company_id':1,'form_code':A,'id':12,'expected_version':1}
DRAFT={**AD,'id':12,'row_version':1,'account_class':'0','validation_status':'draft','active':False,'created_by':10}
PUBLISHED={**DRAFT,'row_version':2,'validation_status':'validated','active':True}


def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError):n+=1;return
        raise AssertionError('Invalid input accepted')
    def parse(a,d):return r.parse(a,json.dumps(d))
    assert parse('approve',APP)==APP and parse('calendar',CAL)==CAL
    for k,v in [('company_id',True),('id',0),('id',1.0),('expected_version',False),('expected_version',2147483647),('form_code',Y),('form_code',[]),('actor_id',5),('active',True),('name','forged')]:reject(lambda:parse('approve',{**APP,k:v}))
    for k,v in [('label',' '),('label','x'*161),('label','x\n'),('start_date','2028-02-30'),('start_date','2028-12-32'),('start_date','2028-12-31T00:00:00'),('end_date','2027-01-01'),('end_date','2030-01-01'),('closed',True),('period_type','year'),('company_id',0)]:reject(lambda:parse('calendar',{**CAL,k:v}))
    reject(lambda:r.parse('calendar','{"company_id":1,"company_id":2}'));reject(lambda:r.parse('approve',' '*8193))
    reject(lambda:r.execute('approve',APP,{}));reject(lambda:r.execute('approve',APP,{'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':'postgresql+psycopg://user:fake@localhost/production'}))
    samples=0
    for yr in (1900,2000,2027,2028,2199):
        for mo in range(1,13):
            d=date(yr,mo,15);end=min(d+timedelta(days=365),date(2199,12,31));rows=r.monthly_plan(d.isoformat(),end.isoformat())
            flat=[]
            for x in rows:
                x0=date.fromisoformat(x['start_date']);x1=date.fromisoformat(x['end_date']);assert x0.month==x1.month and x0.year==x1.year and not x['closed']
                flat.extend(x0+timedelta(days=i) for i in range((x1-x0).days+1))
            assert flat==[d+timedelta(days=i) for i in range((end-d).days+1)]
            samples+=1
    assert r.monthly_plan('2028-02-29','2028-02-29')[0]['end_date']=='2028-02-29'
    expected=r.monthly_plan(CAL['start_date'],CAL['end_date']);assert len(expected)==12 and expected[1]['end_date']=='2028-02-29'
    calendar={'year':{'id':20,'label':CAL['label'],'start_date':CAL['start_date'],'end_date':CAL['end_date'],'closed':False},'periods':[{'id':i+1,'fiscal_year_id':20,**p} for i,p in enumerate(expected)]}
    target=URL.create('postgresql+psycopg',username='fixture',password='not-a-real-password',host='127.0.0.1',database='diavifin_test_normalized_cloud4')
    class Result:
        def __init__(self,val):self.val=val
        def one(self):return self.val
        def scalar_one(self):return self.val
    class Conn:
        def __init__(self,result,role,pilot,replication,before):self.result=result;self.role=role;self.pilot=pilot;self.replication=replication;self.before=before;self.calls=[];self.committed=False
        def __enter__(self):return self
        def __exit__(self,typ,*a):self.committed=typ is None
        def execute(self,q,args=None):
            q=str(q);self.calls.append((q,args))
            if 'current_database()' in q:return Result((target.database,160000,target.username,target.username,self.role,False,False,False,False,self.replication))
            if 'to_regclass' in q:return Result(self.pilot)
            if 'cloud4.acctreview_inspect' in q:return Result(self.before)
            if 'cloud4.acctreview_' in q:return Result(self.result)
            return Result(None)
    class Engine:
        def __init__(self,c):self.c=c;self.disposed=False
        def begin(self):return self.c
        def dispose(self):self.disposed=True
    def simulate(action,obj,result,*,role=True,pilot=False,replication=False,before=DRAFT,ok=True):
        c=Conn(result,role,pilot,replication,before);e=Engine(c)
        with patch.object(r.cloud_journal,'target_url',return_value=target),patch.object(r,'create_engine',return_value=e):
            if ok:assert r.execute(action,obj)==result and c.committed
            else:reject(lambda:r.execute(action,obj));assert not c.committed
        assert e.disposed
        return c
    simulate('approve',APP,PUBLISHED)
    for k,v in [('name','unexpected'),('created_by',99),('row_version',3),('active',False),('validation_status','draft'),('id',99)]:simulate('approve',APP,{**PUBLISHED,k:v},ok=False)
    simulate('approve',APP,PUBLISHED,before={**DRAFT,'row_version':2},ok=False)
    simulate('calendar',CAL,calendar)
    simulate('calendar',CAL,{**calendar,'periods':calendar['periods'][:-1]},ok=False)
    for k,v in [('fiscal_year_id',99),('closed',True),('id',2),('start_date','2028-01-16'),('end_date','2028-01-30')]:simulate('calendar',CAL,{**calendar,'periods':[{**calendar['periods'][0],k:v}]+calendar['periods'][1:]},ok=False)
    for flags in [{'role':False},{'pilot':True},{'replication':True}]:assert not any('cloud4.acctreview_' in q for q,_ in simulate('approve',APP,PUBLISHED,ok=False,**flags).calls)
    sql=(ROOT/'integrations/neutral/v5_accounting_approval/01_INSTALL_RECETTE.sql').read_text()
    assert sql.count('PERFORM cloud4.lock_company(p_company)')==2 and sql.count('SECURITY DEFINER SET search_path=pg_catalog')==4
    assert "cloud4.actor(p_company,ARRAY['reviewer'])" in sql and "(before_row->>'created_by')::bigint=who" in sql
    assert 'Parent must be validated first' in sql and 'row_version=p_version' in sql
    assert 'actual_periods IS DISTINCT FROM periods' in sql and 'start_date<=p_end AND end_date>=p_start' in sql
    assert 'REVOKE ALL ON FUNCTION' in sql and 'GRANT EXECUTE ON FUNCTION cloud4.acctreview_inspect' in sql
    assert not any(x in sql for x in ('CREATE TABLE','DROP TABLE','DELETE FROM','UPDATE core.period','UPDATE core.fiscal_year','INSERT INTO accounting.journal_entry','UPDATE accounting.journal_entry','INSERT INTO accounting.journal_line','UPDATE accounting.journal_line','EXECUTE format'))
    print(f'PASS offline: {n} invalid contracts/targets/readbacks; {samples} calendar coverage comparisons. SQL static and simulated transactions only.')


def postgres():
    import psycopg
    from psycopg import sql
    from sqlalchemy.exc import DBAPIError
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
    assert os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    db=os.environ['PGDATABASE'];port=int(os.environ['PGPORT']);password=secrets.token_hex(24)
    admin=dict(host='127.0.0.1',port=port,dbname=db,user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'])
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    users={}
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_REVIEW_RECIPE','Synthetic reviewer') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_REVIEW_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_REVIEW_B','Synthetic B') RETURNING id",(org,))
        for name,roles in [('analyst',('analyst',)),('reviewer',('reviewer',)),('peer',('reviewer',)),('outside',('reviewer',)),('dual',('reviewer','analyst')),('inactive',('reviewer',)),('no_grant',('reviewer',))]:
            login='v5review_'+name
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            if name!='no_grant':c.execute(sql.SQL('GRANT diavifin_v5_acctsetup_operator,diavifin_v5_acctreview_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,name!='inactive'));users[name]=uid
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            for role in roles:
                c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
                c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,other if name=='outside' else co,uid,role))
    def env(name):return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='v5review_'+name,password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    def create(form,data,user='analyst'):return setup.execute('create',{'company_id':co,'form_code':form,'data':data},env(user))
    def approve(form,row,user='reviewer',company=co,version=None):return r.execute('approve',{'company_id':company,'form_code':form,'id':row['id'],'expected_version':row['row_version'] if version is None else version},env(user))
    def denied(fn,states=('42501','55000','22023','23505','23514','40001')):
        try:fn()
        except DBAPIError as e:assert e.orig.sqlstate in states,e.orig.sqlstate;return
        except psycopg.Error as e:assert e.sqlstate in states,e.sqlstate;return
        except ValueError:return
        raise AssertionError('Unauthorized operation accepted')
    parent=create(A,{**AD,'code':'05'});child=create(A,{**AD,'parent_id':parent['id']});journal=create(J,JD)
    own=create(J,{**JD,'code':'OWN'},'dual')
    denied(lambda:approve(J,own,'dual'));denied(lambda:approve(A,child));denied(lambda:approve(A,parent,version=2))
    for user in ('analyst','outside','inactive','no_grant'):denied(lambda:approve(A,parent,user))
    denied(lambda:approve(A,parent,'outside',other))
    assert approve(A,parent)['active']
    assert approve(A,child)['active'];denied(lambda:approve(A,child))
    # Two distinct reviewers of the same draft: one success and one refusal.
    b=Barrier(2)
    def race(user):
        b.wait(timeout=10)
        try:approve(J,journal,user);return 'ok'
        except DBAPIError as e:
            assert e.orig.sqlstate in ('55000','40001');return 'conflict'
        except ValueError as e:
            assert str(e)=='Stale approval';return 'conflict'
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(race,['reviewer','peer']))==['conflict','ok']
    params={**CAL,'company_id':co}
    for user in ('analyst','outside','inactive','no_grant'):denied(lambda:r.execute('calendar',params,env(user)))
    cal=r.execute('calendar',params,env('reviewer'));assert len(cal['periods'])==12
    denied(lambda:r.execute('calendar',params,env('reviewer')))
    denied(lambda:r.execute('calendar',{**params,'label':'Overlap','start_date':'2028-12-31','end_date':'2029-01-01'},env('reviewer')))
    # Inject a failure in the second period in the isolated fixture; verify atomicity.
    with psycopg.connect(**admin) as c:
        c.execute("CREATE FUNCTION cloud4.v5review_fixture_failure() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN IF NEW.start_date=DATE '2029-02-01' AND EXISTS(SELECT 1 FROM core.fiscal_year WHERE id=NEW.fiscal_year_id AND company_id=NEW.company_id AND label='Rollback test') THEN RAISE EXCEPTION 'Synthetic period failure' USING ERRCODE='23514'; END IF; RETURN NEW; END $$")
        c.execute('CREATE TRIGGER v5review_fixture_failure BEFORE INSERT ON core.period FOR EACH ROW EXECUTE FUNCTION cloud4.v5review_fixture_failure()')
    try:
        denied(lambda:r.execute('calendar',{**params,'label':'Rollback test','start_date':'2029-01-01','end_date':'2029-03-31'},env('reviewer')),('23514',))
    finally:
        with psycopg.connect(**admin) as c:
            c.execute('DROP TRIGGER v5review_fixture_failure ON core.period');c.execute('DROP FUNCTION cloud4.v5review_fixture_failure()')
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT count(*) FROM accounting.account WHERE company_id=%s AND id IN (%s,%s) AND active AND validation_status='validated' AND row_version=2",(co,parent['id'],child['id']))==2
        assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND schema_name='accounting' AND table_name='account' AND record_id IN (%s,%s) AND actor_id=%s AND action='UPDATE'",(co,parent['id'],child['id'],users['reviewer']))==2
        assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND schema_name='core' AND table_name IN ('fiscal_year','period') AND action='INSERT' AND actor_id=%s",(co,users['reviewer']))==13
        assert one(c,"SELECT count(*) FROM core.fiscal_year WHERE company_id=%s",(co,))==1
        assert one(c,"SELECT count(*) FROM accounting.journal_entry WHERE company_id=%s",(co,))==0
    print('PASS physical: independent reviewer, versions, hierarchy, role/tenant isolation, monthly coverage and audit.')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()

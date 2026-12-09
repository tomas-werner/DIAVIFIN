"""Numbering contract tests; optional physical PostgreSQL synthetic fixture."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
import json
import os
from pathlib import Path
import secrets
import sys
from threading import Barrier
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import normalized_numbered_journal as r, cloud_journal as base
from sqlalchemy.engine import URL

SAMPLE=json.loads((ROOT/'integrations/neutral/v5_numbered_journal/02_SAISIE.example.json').read_text())

def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid input accepted')
    def raw(obj):return json.dumps(obj)
    args=r.parse(raw(SAMPLE));assert args['request_id']==SAMPLE['request_id']
    assert 'entry_number' not in args and '125.25' in args['lines']
    for k,v in [('company_id',True),('company_id',0),('period_id',-1),('journal_id',1.0),('request_id','manual'),('request_id','v5auto_'),('request_id','v5auto_x y'),('request_id','v5auto_'+('a'*74)),('accounting_date','2028-02-30'),('accounting_date','2200-01-01'),('label',' '),('entry_number','MANUAL'),('actor_id',1),('lines',[])]:reject(lambda:r.parse(raw({**SAMPLE,k:v})))
    for k,v in [('debit',False),('debit',125.251),('debit',125.24),('debit','125.25'),('debit',-1),('credit',1),('account_id',0),('label','')]:
        obj=deepcopy(SAMPLE);obj['lines'][0][k]=v;reject(lambda:r.parse(raw(obj)))
    obj=deepcopy(SAMPLE);obj['lines'][1]['account_id']=obj['lines'][0]['account_id'];reject(lambda:r.parse(raw(obj)))
    reject(lambda:r.parse(raw(SAMPLE).replace('"company_id": 1','"company_id": 1, "company_id": 2')))
    reject(lambda:r.parse(' '*512001));reject(lambda:r.execute(raw(SAMPLE),{}))
    reject(lambda:r.execute(raw(SAMPLE),{'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':'postgresql+psycopg://user:fake@localhost/production'}))
    precise=raw(SAMPLE).replace('125.25','9999999999999999.99')
    assert '9999999999999999.99' in r.parse(precise)['lines']
    payload={k:SAMPLE[k] for k in ('journal_id','period_id','accounting_date','label')}
    payload.update(entry_number='V5A-000000000001',lines=json.loads(args['lines'],parse_float=Decimal))
    receipt={'entry_id':12,'request_id':args['request_id'],'entry_number':payload['entry_number'],'version':1,'state':'submitted','replayed':False,'payload':payload,'recipe_only':True}
    assert r.check_result(args,receipt)==receipt
    assert r.check_result(args,{**receipt,'replayed':True,'state':'approved','version':2})['version']==2
    target=URL.create('postgresql+psycopg',username='fixture',password='not-a-real-password',host='127.0.0.1',database='diavifin_test_normalized_cloud4')
    class Result:
        def __init__(self,val):self.val=val
        def one(self):return self.val
        def scalar_one(self):return self.val
    class Conn:
        def __init__(self,result,role,pilot,privileged):self.result=result;self.role=role;self.pilot=pilot;self.privileged=privileged;self.calls=[];self.committed=False
        def __enter__(self):return self
        def __exit__(self,typ,*a):self.committed=typ is None
        def execute(self,q,args=None):
            q=str(q);self.calls.append((q,args))
            if 'current_database()' in q:return Result((target.database,160000,target.username,target.username,self.role,False,False,False,False,self.privileged))
            if 'to_regclass' in q:return Result(self.pilot)
            if 'cloud4.submit_numbered' in q:return Result(self.result)
            return Result(None)
    class Engine:
        def __init__(self,c):self.c=c;self.disposed=False
        def begin(self):return self.c
        def dispose(self):self.disposed=True
    def simulate(result,*,role=True,pilot=False,privileged=False,ok=True):
        c=Conn(result,role,pilot,privileged);e=Engine(c)
        with patch.object(r.base,'target_url',return_value=target),patch.object(r,'create_engine',return_value=e):
            if ok:assert r.execute(raw(SAMPLE))==result and c.committed
            else:reject(lambda:r.execute(raw(SAMPLE)));assert not c.committed
        assert e.disposed
        return c
    simulate(receipt);simulate({**receipt,'state':'approved','replayed':True,'version':2})
    for k,v in [('entry_id',True),('entry_number','V5A-000000000000'),('entry_number','V5A-12'),('request_id','wrong'),('version',0),('version',2),('state','approved'),('replayed','true'),('recipe_only',False),('payload',None)]:simulate({**receipt,k:v},ok=False)
    for k,v in [('journal_id',True),('period_id',999),('entry_number','V5A-000000000002'),('label','Different'),('accounting_date','2028-01-16'),('lines',[])]:simulate({**receipt,'payload':{**payload,k:v}},ok=False)
    for flags in [{'role':False},{'pilot':True},{'privileged':True}]:assert not any('cloud4.submit_numbered' in q for q,_ in simulate(receipt,ok=False,**flags).calls)
    sql=(ROOT/'integrations/neutral/v5_numbered_journal/01_INSTALL_RECETTE.sql').read_text()
    for marker in ('SECURITY DEFINER SET search_path=pg_catalog','PERFORM cloud4.lock_company(p_company)','FOR SHARE OF p,y','s.payload IS DISTINCT FROM body','max(CASE WHEN entry_number','eid:=cloud4.submit(','actual IS DISTINCT FROM body','REVOKE ALL ON FUNCTION','GRANT EXECUTE ON FUNCTION'):
        assert marker in sql,marker
    assert not any(x in sql for x in ('CREATE TABLE','DROP TABLE','DELETE FROM','UPDATE accounting.','INSERT INTO accounting.','EXECUTE format'))
    print(f'PASS offline: {n} invalid contracts, targets or readbacks; exact amounts and simulated rollback. SQL static only.')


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
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_NUMBER_RECIPE','Synthetic numbering') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_NUMBER_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_NUMBER_B','Synthetic B') RETURNING id",(org,))
        for name,roles in [('analyst',('analyst','reviewer')),('peer',('analyst',)),('reviewer',('reviewer',)),('director',('director',)),('outside',('analyst',)),('no_grant',('analyst',)),('inactive',('analyst',))]:
            login='v5number_'+name
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            c.execute(sql.SQL('GRANT diavifin_cloud4_operator TO {}').format(sql.Identifier(login)))
            if name!='no_grant':c.execute(sql.SQL('GRANT diavifin_v5_number_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,name!='inactive'));users[name]=uid
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            for role in roles:
                c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
                c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,other if name=='outside' else co,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2028','2028-01-01','2028-12-31') RETURNING id",(co,))
        jan=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2028-01-01','2028-01-31') RETURNING id",(co,fy))
        feb=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Feb','month','2028-02-01','2028-02-29') RETURNING id",(co,fy))
        annual=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'2028','year','2028-01-01','2028-12-31') RETURNING id",(co,fy))
        jr=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD','General','general','validated') RETURNING id",(co,))
        jr2=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD2','General 2','general','validated') RETURNING id",(co,))
        a1=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'5141','Bank','5','asset','validated') RETURNING id",(co,))
        a2=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'7111','Sales','7','income','validated') RETURNING id",(co,))
        foreign=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'5141','Bank','5','asset','validated') RETURNING id",(other,))
    def env(name):return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='v5number_'+name,password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    def obj(req,**kw):return {**SAMPLE,'company_id':co,'journal_id':jr,'period_id':jan,'request_id':'v5auto_'+req,'lines':[{**SAMPLE['lines'][0],'account_id':a1},{**SAMPLE['lines'][1],'account_id':a2}],**kw}
    def run(data,user='analyst'):return r.execute(json.dumps(data),env(user))
    def denied(fn,states=('42501','55000','22023','23505','23514','40001')):
        try:fn()
        except DBAPIError as e:assert e.orig.sqlstate in states,e.orig.sqlstate;return
        except psycopg.Error as e:assert e.sqlstate in states,e.sqlstate;return
        except ValueError:return
        raise AssertionError('Forbidden operation accepted')
    # Existing manual number in this scope is not overwritten or renumbered.
    legacy={**obj('legacy'),'request_id':'legacy','entry_number':'V5A-000000000005'}
    base.execute('submit',base.parse_submission(json.dumps(legacy)),env('analyst'))
    first=obj('first');res=run(first);assert res['entry_number']=='V5A-000000000006' and not res['replayed']
    assert run(first)=={**res,'replayed':True}
    denied(lambda:run({**first,'label':'Different'}));denied(lambda:run(first,'peer'))
    for user in ('reviewer','director','outside','inactive','no_grant'):denied(lambda:run(obj('denied_'+user),user))
    denied(lambda:run(obj('annual',period_id=annual)))
    denied(lambda:run(obj('wrong_date',period_id=feb)))
    bad=obj('foreign');bad['lines'][1]['account_id']=foreign;denied(lambda:run(bad))
    # Direct SQL cannot evade the server's balancing contract or read the tables.
    with psycopg.connect(**{**admin,'user':'v5number_analyst','password':password}) as c:
        from psycopg.types.json import Jsonb
        bad=obj('unbalanced');bad['lines'][1]['credit']=1
        denied(lambda:c.execute('SELECT cloud4.submit_numbered(%s,%s,%s,%s,%s,%s,%s)',(co,bad['request_id'],jr,jan,bad['accounting_date'],bad['label'],Jsonb(bad['lines']))));c.rollback()
        denied(lambda:c.execute('SELECT * FROM accounting.journal_entry'));c.rollback()
    b=Barrier(2)
    def race(req):b.wait(timeout=10);return run(obj(req))
    with ThreadPoolExecutor(2) as pool:rs=list(pool.map(race,['race1','race2']))
    assert sorted(x['entry_number'] for x in rs)==['V5A-000000000007','V5A-000000000008']
    b=Barrier(2)
    with ThreadPoolExecutor(2) as pool:rs=list(pool.map(race,['same','same']))
    assert len({x['entry_id'] for x in rs})==1 and sorted(x['replayed'] for x in rs)==[False,True]
    assert rs[0]['entry_number']=='V5A-000000000009'
    assert run(obj('other_journal',journal_id=jr2))['entry_number']=='V5A-000000000001'
    assert run(obj('other_month',period_id=feb,accounting_date='2028-02-15'))['entry_number']=='V5A-000000000001'
    # Failure after inserting the first line must leave no entry, request or audit.
    with psycopg.connect(**admin) as c:c.execute("ALTER TABLE accounting.journal_line ADD CONSTRAINT v5number_fixture_fail CHECK(label<>'Synthetic second-line failure')")
    bad=obj('rollback');bad['lines'][1]['label']='Synthetic second-line failure'
    try:denied(lambda:run(bad),('23514',))
    finally:
        with psycopg.connect(**admin) as c:c.execute('ALTER TABLE accounting.journal_line DROP CONSTRAINT v5number_fixture_fail')
    with psycopg.connect(**admin) as c:
        assert one(c,'SELECT count(*) FROM cloud4.submission WHERE company_id=%s AND request_id=%s',(co,bad['request_id']))==0
        assert one(c,"SELECT count(*) FROM accounting.journal_entry WHERE company_id=%s AND journal_id=%s AND period_id=%s AND entry_number='V5A-000000000010'",(co,jr,jan))==0
        assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND table_name='journal_line' AND new_data->>'label'='Synthetic second-line failure'",(co,))==0
    assert run(obj('rollback'))['entry_number']=='V5A-000000000010'
    # Correction preserves the allocated number and makes the old content stale.
    edited=obj('race1');original=run(edited)
    changed={**edited,'label':'Corrected numbered draft'}
    amendment={'company_id':co,'request_id':edited['request_id'],'version':original['version'],'label':changed['label'],'lines':changed['lines']}
    assert base.execute('amend',base.parse_amendment(json.dumps(amendment)),env('analyst'))==original['entry_id']
    denied(lambda:run(edited))
    corrected=run(changed);assert corrected['entry_number']==original['entry_number'] and corrected['version']==original['version']+1 and corrected['replayed']
    rejected={'company_id':co,'request_id':edited['request_id'],'version':corrected['version'],'decision':'reject','reason':'Synthetic rejection'}
    assert base.execute('decide',rejected,env('reviewer'))==original['entry_id']
    assert run(changed)['state']=='rejected'
    # Rejecting an entry does not free its number. The range cannot overflow.
    end={**obj('end_range',journal_id=jr2,period_id=feb,accounting_date='2028-02-15'),'request_id':'end_range','entry_number':'V5A-999999999999'}
    base.execute('submit',base.parse_submission(json.dumps(end)),env('analyst'))
    denied(lambda:run(obj('overflow',journal_id=jr2,period_id=feb,accounting_date='2028-02-15')),('55000',))
    decision={'company_id':co,'request_id':first['request_id'],'version':res['version'],'decision':'approve','reason':'Synthetic review'}
    denied(lambda:base.execute('decide',decision,env('analyst')))
    assert base.execute('decide',decision,env('reviewer'))==res['entry_id']
    again=run(first);assert again['state']=='approved' and again['replayed'] and again['entry_id']==res['entry_id']
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT count(*) FROM accounting.journal_entry WHERE company_id=%s AND journal_id=%s AND period_id=%s",(co,jr,jan))==6
        assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND schema_name='accounting' AND table_name='journal_entry' AND record_id=%s AND action='INSERT' AND actor_id=%s",(co,res['entry_id'],users['analyst']))==1
    print('PASS physical: monthly numbering, scope, replay, concurrency, rollback, review and audit.')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()

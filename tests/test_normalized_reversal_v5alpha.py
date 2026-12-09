"""Offline contract + optional disposable physical PostgreSQL reversal recipe."""
from copy import deepcopy
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import json
import os
from pathlib import Path
import secrets
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import normalized_reversal as r
from sqlalchemy.engine import URL

SAMPLE=json.loads((ROOT/'integrations/neutral/v5_reversal/02_CONTREPASSATION.example.json').read_text())

def receipt(a):
    orig=[{'account_id':1,'label':'Bank','debit':Decimal('100.25'),'credit':0},
          {'account_id':2,'label':'Sale','debit':0,'credit':Decimal('100.25')}]
    return dict(company_id=a['company_id'],original_entry_id=a['original_entry_id'],original_journal_id=3,
        original_date='2028-01-15',original_lines=orig,reason=a['reason'],entry_id=11,request_id=a['request_id'],
        entry_number='V5A-000000000001',version=1,state='submitted',replayed=False,recipe_only=True,
        payload=dict(journal_id=3,period_id=a['period_id'],accounting_date=a['accounting_date'].isoformat(),
        entry_number='V5A-000000000001',label=f"Contrepassation #{a['original_entry_id']} : {a['reason']}",
        lines=[{**l,'debit':l['credit'],'credit':l['debit']} for l in orig]))


def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid input/readback accepted')
    raw=json.dumps(SAMPLE);a=r.parse(raw);valid=receipt(a)
    assert r.check_result(a,valid)==valid
    assert r.check_result(a,{**valid,'replayed':True,'state':'approved','version':2})['state']=='approved'
    for k,v in [('company_id',True),('original_entry_id',0),('original_entry_id',1.0),('period_id',10**18),('accounting_date','2028-02-30'),('accounting_date','2200-01-01'),('request_id','manual'),('request_id','v5auto_rev_'),('request_id','v5auto_rev_'+'x'*70),('reason',' '),('reason','x'*191),('reason','x\0'),('reason',1),('lines',[])]:
        reject(lambda:r.parse(json.dumps({**SAMPLE,k:v})))
    reject(lambda:r.parse('{"company_id":1,"company_id":2}'));reject(lambda:r.parse(' '*4097));reject(lambda:r.execute(raw,{}))
    for k,v in [('company_id',True),('company_id',2),('original_entry_id',1),('original_journal_id',False),('original_date','2028-03-01'),('reason','Other'),('entry_id',10),('entry_number','MANUAL'),('recipe_only',False),('state','approved'),('version',0),('request_id','other'),('replayed','true'),('original_lines',[]),('extra',1)]:
        reject(lambda:r.check_result(a,{**valid,k:v}))
    for k,v in [('journal_id',4),('period_id',3),('accounting_date','2028-02-11'),('label','Modified'),('entry_number','V5A-000000000002'),('lines',valid['original_lines'])]:
        reject(lambda:r.check_result(a,{**valid,'payload':{**valid['payload'],k:v}}))
    for k,v in [('account_id',2),('label','Other'),('credit',Decimal('100.26')),('debit',Decimal('0.01'))]:
        b=deepcopy(valid);b['payload']['lines'][0][k]=v;reject(lambda:r.check_result(a,b))
    # Swapping or dropping lines, even if aggregate totals are unchanged, is forbidden.
    b=deepcopy(valid);b['payload']['lines'].reverse();reject(lambda:r.check_result(a,b))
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
            if 'cloud4.submit_reversal' in q:return Result(self.report)
            return Result(None)
    class Engine:
        def __init__(self,c):self.c=c;self.disposed=False
        def begin(self):return self.c
        def dispose(self):self.disposed=True
    for report,role,pilot,privileged,ok in [(valid,True,False,False,True),({**valid,'entry_id':10},True,False,False,False),(valid,False,False,False,False),(valid,True,True,False,False),(valid,True,False,True,False)]:
        c=Conn(report,role,pilot,privileged);e=Engine(c)
        with patch.object(r.base,'target_url',return_value=target),patch.object(r,'create_engine',return_value=e):
            if ok:assert r.execute(raw)==valid and c.committed
            else:reject(lambda:r.execute(raw));assert not c.committed
        assert e.disposed
        if not role or pilot or privileged:assert not any('cloud4.submit_reversal' in q for q in c.calls)
    sql=(ROOT/'integrations/neutral/v5_reversal/01_INSTALL_RECETTE.sql').read_text()
    for marker in ('PRIMARY KEY(company_id,original_entry_id)','UNIQUE(company_id,reversal_entry_id)','FOREIGN KEY(company_id,original_entry_id)','FOREIGN KEY(company_id,reversal_entry_id)','FOREIGN KEY(company_id,request_id)','SECURITY DEFINER SET search_path=pg_catalog','PERFORM cloud4.lock_company(p_company)','v5_reversal_submission_guard','NEW.payload IS DISTINCT FROM OLD.payload','cloud4.reversal_lines(r.company_id,r.original_entry_id)','actual IS DISTINCT FROM inverse','cloud4.submit_numbered(','cloud4.inspect_reversal','REVOKE ALL ON TABLE','GRANT EXECUTE ON FUNCTION'):
        assert marker in sql,marker
    assert not any(x in sql for x in ('DROP TABLE','DELETE FROM accounting.','UPDATE accounting.','INSERT INTO accounting.','EXECUTE format'))
    print(f'PASS offline: {n} invalid requests/readbacks/targets rejected; exact line symmetry, simulated rollback, static SQL contract.')
    return n


def postgres():
    import psycopg
    from psycopg import sql
    from psycopg.types.json import Jsonb
    from sqlalchemy.exc import DBAPIError
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
    assert os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    db=os.environ['PGDATABASE'];port=int(os.environ['PGPORT']);password=secrets.token_hex(24)
    admin=dict(host='127.0.0.1',port=port,dbname=db,user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'])
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_REV_RECIPE','Synthetic reversals') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_REV_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_REV_B','Synthetic B') RETURNING id",(org,))
        for name,roles,company,active in [('author',('analyst','reviewer'),co,True),('peer',('analyst',),co,True),('reviewer',('reviewer',),co,True),('director',('director',),co,True),('outside',('analyst',),other,True),('inactive',('analyst',),co,False),('nogrant',('analyst',),co,True)]:
            login='v5rev_'+name
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            c.execute(sql.SQL('GRANT diavifin_cloud4_operator,diavifin_v5_number_operator,diavifin_v5_ledger_reader TO {}').format(sql.Identifier(login)))
            if name!='nogrant':c.execute(sql.SQL('GRANT diavifin_v5_reversal_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,active))
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            for role in roles:
                c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
                c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,company,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2028','2028-01-01','2028-12-31') RETURNING id",(co,))
        jan=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2028-01-01','2028-01-31') RETURNING id",(co,fy))
        feb=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Feb','month','2028-02-01','2028-02-29') RETURNING id",(co,fy))
        mar=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Mar','month','2028-03-01','2028-03-31') RETURNING id",(co,fy))
        fy2=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2029','2029-01-01','2029-12-31') RETURNING id",(co,))
        jan2=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan 2029','month','2029-01-01','2029-01-31') RETURNING id",(co,fy2))
        jr=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD','General','general','validated') RETURNING id",(co,))
        a1=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'5141','Bank','5','asset','validated') RETURNING id",(co,))
        a2=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'7111','Sales','7','income','validated') RETURNING id",(co,))
    def login(name):return psycopg.connect(**{**admin,'user':'v5rev_'+name,'password':password})
    def env(name):return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='v5rev_'+name,password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    def query(user,q,values=()):
        with login(user) as c:return one(c,q,values)
    lines=Jsonb([{'account_id':a1,'label':'Bank','debit':100.25,'credit':0},{'account_id':a2,'label':'Sale','debit':0,'credit':100.25}])
    def submit(req,decision=None,period=jan,day='2028-01-15'):
        eid=query('author','SELECT cloud4.submit(%s,%s,%s,%s,%s,%s,%s,%s)',(co,req,jr,period,day,req,req,lines))
        if decision:assert query('reviewer','SELECT cloud4.decide(%s,%s,%s,%s,%s)',(co,req,1,decision,'Synthetic review'))==eid
        return eid
    def denied(f):
        try:f()
        except DBAPIError as e:assert e.orig.sqlstate in ('42501','55000','22023','23505','23514','40001','P0001'),e.orig.sqlstate;return
        except psycopg.Error as e:assert e.sqlstate in ('42501','55000','22023','23505','23514','40001','P0001'),e.sqlstate;return
        except ValueError:return
        raise AssertionError('Forbidden operation accepted')
    def obj(eid,req='first',**kw):return {**SAMPLE,'company_id':co,'original_entry_id':eid,'request_id':'v5auto_rev_'+req,'period_id':feb,**kw}
    def run(data,user='author'):return r.execute(json.dumps(data),env(user))
    def report():return query('reviewer','SELECT cloud4.ledger_report(%s,%s,%s,%s)',(co,fy,'2028-02-01','2028-02-29'))
    orig=submit('original','approve')
    # January closed: keep original intact; February is the correcting period.
    query('director','SELECT cloud4.close_period(%s,%s,%s)',(co,jan,'Synthetic close'))
    first=obj(orig)
    for user in ('reviewer','director','outside','inactive','nogrant'):denied(lambda:run(first,user))
    denied(lambda:run(obj(orig,period_id=jan,accounting_date='2028-01-10')))
    denied(lambda:run(obj(orig,period_id=jan,accounting_date='2028-01-20')))
    denied(lambda:run(obj(orig,period_id=jan2,accounting_date='2029-01-20')))
    # Two concurrent requests for the same original, same key, same author.
    barrier=Barrier(2)
    def race(_):barrier.wait(timeout=10);return run(first)
    with ThreadPoolExecutor(2) as pool:rs=list(pool.map(race,range(2)))
    assert sorted(x['replayed'] for x in rs)==[False,True] and len({x['entry_id'] for x in rs})==1
    rec=rs[0];rid=rec['entry_id'];req=first['request_id']
    assert rid!=orig and rec['state']=='submitted'
    assert run(first)['replayed']
    assert query('reviewer','SELECT cloud4.inspect_reversal(%s,%s)',(co,orig))['entry_id']==rid
    denied(lambda:run(obj(orig,'duplicate')));denied(lambda:run({**first,'reason':'Changed'}));denied(lambda:run(first,'peer'))
    denied(lambda:query('outside','SELECT cloud4.inspect_reversal(%s,%s)',(co,orig)))
    denied(lambda:query('author','SELECT count(*) FROM cloud4.reversal_link'))
    # Legacy generic amendment cannot change linked content, even for original author.
    denied(lambda:query('author','SELECT cloud4.amend(%s,%s,%s,%s,%s)',(co,req,1,'Changed',lines)))
    denied(lambda:query('author','SELECT cloud4.decide(%s,%s,%s,%s,%s)',(co,req,1,'approve','Self approval')))
    denied(lambda:query('reviewer','SELECT cloud4.decide(%s,%s,%s,%s,%s)',(co,req,2,'approve','Stale version')))
    before=report();assert len(before['ledger'])==0 and {x['account_id']:x for x in before['balance']}[a1]['closing_debit']=='100.25'
    assert query('reviewer','SELECT cloud4.decide(%s,%s,%s,%s,%s)',(co,req,1,'approve','Synthetic approval'))==rid
    after=report();by={x['account_id']:x for x in after['balance']}
    assert len(after['ledger'])==2 and all(x['entry_id']==rid for x in after['ledger'])
    assert by[a1]['opening_debit']=='100.25' and by[a1]['movement_credit']=='100.25' and by[a1]['closing_debit']=='0.00' and by[a2]['closing_credit']=='0.00'
    assert run(first)['state']=='approved'
    denied(lambda:run(obj(rid,'chain')))
    denied(lambda:query('reviewer','SELECT cloud4.decide(%s,%s,%s,%s,%s)',(co,req,1,'approve','Double approval')))
    with psycopg.connect(**admin) as c:
        assert one(c,'SELECT posting_state FROM accounting.journal_entry WHERE id=%s',(orig,))=='posted'
        assert one(c,'SELECT count(*) FROM cloud4.reversal_link WHERE (company_id,original_entry_id)=(%s,%s)',(co,orig))==1
    pending=submit('pending',period=mar,day='2028-03-05');denied(lambda:run(obj(pending,'pending',period_id=mar,accounting_date='2028-03-06')))
    rejected=submit('rejected','reject',period=mar,day='2028-03-05');denied(lambda:run(obj(rejected,'rejected',period_id=mar,accounting_date='2028-03-06')))
    orig2=submit('second','approve',period=mar,day='2028-03-05');second=obj(orig2,'second',period_id=mar,accounting_date='2028-03-06')
    # Failure after insertion of the reversal entry, before creation of the link,
    # must roll the entire numbered submission back.
    with psycopg.connect(**admin) as c:c.execute("ALTER TABLE cloud4.reversal_link ADD CONSTRAINT v5rev_fixture_fail CHECK(reason<>'FAIL')")
    try:denied(lambda:run({**second,'reason':'FAIL'}))
    finally:
        with psycopg.connect(**admin) as c:c.execute('ALTER TABLE cloud4.reversal_link DROP CONSTRAINT v5rev_fixture_fail')
    with psycopg.connect(**admin) as c:assert one(c,'SELECT count(*) FROM cloud4.submission WHERE (company_id,request_id)=(%s,%s)',(co,second['request_id']))==0
    res2=run(second)
    assert query('reviewer','SELECT cloud4.decide(%s,%s,%s,%s,%s)',(co,second['request_id'],1,'reject','Synthetic rejection'))==res2['entry_id']
    assert run(second)['state']=='rejected';denied(lambda:run({**second,'request_id':'v5auto_rev_retry'}))
    print('PASS physical: link, chronology, closed original period, role isolation, concurrency, immutable submission, separate review, rollback and ledger reconciliation.')

if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()

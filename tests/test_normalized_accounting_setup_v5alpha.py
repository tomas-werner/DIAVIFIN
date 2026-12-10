"""Offline contract/transaction simulation and optional physical Cloud4 recipe."""
import json
import os
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import normalized_accounting_setup as r
from sqlalchemy.engine import URL

A,J,Y,P = r.ACCOUNT,r.JOURNAL,r.YEAR,r.PERIOD
AD = {'code':'0514','name':'Compte synthetique','nature':'asset','expected_side':'debit','parent_id':None}
JD = {'code':'OD-TEST','name':'Journal synthetique','journal_type':'general'}
YEAR = {'id':10,'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31','closed':False}
PERIOD = {'id':11,'label':'Janvier','start_date':'2026-01-01','end_date':'2026-01-31','closed':False,'period_type':'month','fiscal_year_id':10}


def params(form, **kw): return {'company_id':1,'form_code':form,**kw}


def page(form, **kw): return params(form,after_id=0,limit=1,key=None,fiscal_year_id=10 if form==P else None,**kw)


def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError):n+=1;return
        raise AssertionError('Invalid input accepted')
    def parse(action,obj): return r.parse(action,json.dumps(obj))
    for form,d in [(A,AD),(J,JD)]:
        good=params(form,data=d); assert parse('create',good)==good
        assert parse('rename',params(form,id=1,expected_version=1,name='Corrige'))['name']=='Corrige'
        for bad in [{'name':' '},{'name':'x\n'},{'name':'x'*161},{'active':True},{'validation_status':'validated'},{'company_id':2},{'code':''}]:
            reject(lambda:parse('create',params(form,data={**d,**bad})))
    for bad in [{'code':'5ABC'},{'code':514},{'code':'1'*17},{'nature':'invalid'},{'expected_side':None},{'parent_id':True},{'parent_id':1.0},{'parent_id':0},{'account_class':'5'},{'auxiliary_type':'customer'}]:
        reject(lambda:parse('create',params(A,data={**AD,**bad})))
    for bad in [{'journal_type':'bad'},{'journal_type':[]},{'code':'AN'},{'code':'x'},{'code':'A'*17}]:
        reject(lambda:parse('create',params(J,data={**JD,**bad})))
    for form in (Y,P):
        reject(lambda:parse('create',params(form,data={})))
        reject(lambda:parse('rename',params(form,id=1,expected_version=1,name='No')))
    for form in r.FORMS: assert parse('list',page(form))==page(form)
    for bad in [{'fiscal_year_id':None},{'fiscal_year_id':True},{'after_id':False},{'limit':101},{'key':'a\n'},{'form_code':[]},{'company_id':0},{'user_id':1}]:
        reject(lambda:parse('list',{**page(P),**bad}))
    reject(lambda:parse('list',{**page(A),'fiscal_year_id':1}))
    for bad in [{'id':True},{'expected_version':0},{'expected_version':2147483647},{'name':''}]:
        reject(lambda:parse('rename',{**params(A,id=1,expected_version=1,name='Ok'),**bad}))
    cal=params(Y,fiscal_year_id=10);assert parse('calendar',cal)==cal
    reject(lambda:parse('calendar',{**cal,'form_code':P}));reject(lambda:parse('calendar',{**cal,'fiscal_year_id':False}))
    reject(lambda:r.parse('create','{"company_id":1,"company_id":2}'))
    reject(lambda:r.parse('list',' '*8193));reject(lambda:r.execute('list',page(Y),{}))
    reject(lambda:r.execute('list',page(Y),{'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':'postgresql+psycopg://user:fake@localhost/production'}))
    sql=(ROOT/'integrations/neutral/v5_accounting_setup/01_INSTALL_RECETTE.sql').read_text()
    assert sql.count('PERFORM cloud4.lock_company(p_company)')==2
    assert sql.count('SECURITY DEFINER SET search_path=pg_catalog')==5
    assert 'CREATE ROLE diavifin_v5_acctsetup_operator NOLOGIN' in sql and 'REVOKE ALL ON FUNCTION' in sql
    assert "cloud4.actor(p_company,ARRAY['analyst'])" in sql and 'session_user' in sql
    assert 'length(a.code)<length(c)' in sql and 'left(c,length(a.code))=a.code' in sql and "false,'manual','draft'" in sql
    assert 'row_version=p_version' in sql and 'FOR UPDATE' in sql and 'FOR SHARE' in sql
    assert 'b.period_type)=(a.company_id,a.fiscal_year_id,a.period_type)' in sql
    assert not any(x in sql for x in ('CREATE TABLE','DROP TABLE','DELETE FROM','EXECUTE format','INSERT INTO core.period','UPDATE core.period','INSERT INTO core.fiscal_year','UPDATE core.fiscal_year','INSERT INTO accounting.journal_entry','UPDATE accounting.journal_entry','INSERT INTO accounting.journal_line','UPDATE accounting.journal_line'))
    catalog=json.loads((ROOT/'frontend/catalog.json').read_text())['forms'];catalog={x['code']:x for x in catalog} if isinstance(catalog,list) else catalog
    for form,fields in r.ROW_FIELDS.items():
        assert fields-{'id'} <= {f['key'] for f in catalog[form]['fields']}
    target=URL.create('postgresql+psycopg',username='fixture',password='not-a-real-password',host='127.0.0.1',database='diavifin_test_normalized_cloud4')
    class Result:
        def __init__(self,val):self.val=val
        def one(self):return self.val
        def scalar_one(self):return self.val
    class Conn:
        def __init__(self,result,role,pilot,replication):self.result=result;self.role=role;self.pilot=pilot;self.replication=replication;self.calls=[];self.committed=False
        def __enter__(self):return self
        def __exit__(self,typ,*a):self.committed=typ is None
        def execute(self,q,args=None):
            q=str(q);self.calls.append((q,args))
            if 'current_database()' in q:return Result((target.database,160000,target.username,target.username,self.role,False,False,False,False,self.replication))
            if 'to_regclass' in q:return Result(self.pilot)
            if 'cloud4.acctsetup_' in q:return Result(self.result)
            return Result(None)
    class Engine:
        def __init__(self,c):self.c=c;self.disposed=False
        def begin(self):return self.c
        def dispose(self):self.disposed=True
    def simulate(action,obj,result,*,role=True,pilot=False,replication=False,ok=True):
        c=Conn(result,role,pilot,replication);e=Engine(c)
        with patch.object(r.cloud_journal,'target_url',return_value=target),patch.object(r,'create_engine',return_value=e):
            if ok:assert r.execute(action,obj)==result and c.committed
            else:reject(lambda:r.execute(action,obj));assert not c.committed
        assert e.disposed
        return c
    account={**AD,'id':1,'row_version':1,'validation_status':'draft','active':False,'account_class':'0'}
    journal={**JD,'id':2,'row_version':1,'validation_status':'draft'}
    for form,row,d in [(A,account,AD),(J,journal,JD)]:
        c=simulate('create',params(form,data=d),row);assert json.loads(c.calls[-1][1]['data'])==d
        simulate('create',params(form,data=d),{**row,'row_version':2},ok=False)
        simulate('create',params(form,data=d),{**row,'validation_status':'validated'},ok=False)
        ren=params(form,id=row['id'],expected_version=1,name='Corrige')
        simulate('rename',ren,{**row,'name':'Corrige','row_version':2})
        simulate('rename',ren,{**row,'name':'Wrong','row_version':2},ok=False)
    simulate('create',params(A,data=AD),{**account,'active':True},ok=False)
    simulate('create',params(A,data=AD),{**account,'account_class':'5'},ok=False)
    for form,row in [(A,account),(J,journal),(Y,YEAR),(P,PERIOD)]:
        good={'form_code':form,'rows':[row],'next_after_id':None}
        simulate('list',page(form),good)
        simulate('list',page(form),{**good,'rows':[row,row]},ok=False)
        simulate('list',page(form),{**good,'next_after_id':True},ok=False)
        simulate('list',{**page(form),'key':'Wrong'},good,ok=False)
    simulate('list',page(P),{'form_code':P,'rows':[{**PERIOD,'fiscal_year_id':2}],'next_after_id':None},ok=False)
    diag={'year':YEAR,'diagnostics':dict(period_count=2,closed_periods=1,out_of_bounds=0,same_type_overlap_pairs=1,overlapping_years=0)}
    simulate('calendar',cal,diag)
    for k,v in [('period_count',True),('closed_periods',3),('same_type_overlap_pairs',2),('overlapping_years',-1)]:
        simulate('calendar',cal,{**diag,'diagnostics':{**diag['diagnostics'],k:v}},ok=False)
    simulate('calendar',cal,{**diag,'year':{**YEAR,'id':99}},ok=False)
    for flags in [{'role':False},{'pilot':True},{'replication':True}]:
        assert not any('cloud4.acctsetup_' in q for q,_ in simulate('list',page(Y),{},ok=False,**flags).calls)
    print(f'PASS offline: {n} invalid contracts/targets/responses; fixed-table SQL checks and simulated commit/rollback. No physical PostgreSQL.')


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
    users={}
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_ACCT_RECIPE','Synthetic accounting setup') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_ACCT_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_ACCT_B','Synthetic B') RETURNING id",(org,))
        for name in ('alice','bob','outside','inactive','no_grant','reviewer'):
            login='v5acct_'+name;role='reviewer' if name=='reviewer' else 'analyst'
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            if name!='no_grant':c.execute(sql.SQL('GRANT diavifin_v5_acctsetup_operator,diavifin_cloud4_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,name!='inactive'));users[name]=uid
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
            c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,other if name=='outside' else co,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2026','2026-01-01','2026-12-31') RETURNING id",(co,))
        fy2=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2026','2026-01-01','2026-12-31') RETURNING id",(other,))
        pid=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Janvier','month','2026-01-01','2026-01-31') RETURNING id",(co,fy))
        one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date,closed) VALUES(%s,%s,'Fevrier','month','2026-02-01','2026-02-28',true) RETURNING id",(co,fy))
        one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Annuel','year','2026-01-01','2026-12-31') RETURNING id",(co,fy))
        valid_j=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD-VALID','Valide','general','validated') RETURNING id",(co,))
        valid=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'7','Valide','7','income','validated') RETURNING id",(co,))
    def env(name):
        return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='v5acct_'+name,password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    def call(action,form,user='alice',company=co,**kw):return r.execute(action,{'company_id':company,'form_code':form,**kw},env(user))
    def listing(form,user='alice',company=co,year=None,key=None,after=0,limit=30):return call('list',form,user,company,after_id=after,limit=limit,key=key,fiscal_year_id=year)
    def create(form,d,user='alice',company=co):return call('create',form,user,company,data=d)
    def rename(form,rid,version,name,user='alice',company=co):return call('rename',form,user,company,id=rid,expected_version=version,name=name)
    def raw(user,q,args=()):
        with psycopg.connect(**{**admin,'user':'v5acct_'+user,'password':password}) as c:return c.execute(q,args).fetchall()
    def denied(fn,states=('42501','55000','22023','23505','23514')):
        try:fn()
        except DBAPIError as e:assert e.orig.sqlstate in states,e.orig.sqlstate;return
        except psycopg.Error as e:assert e.sqlstate in states,e.sqlstate;return
        except ValueError:return
        raise AssertionError('Unauthorized operation accepted')
    root=create(A,{**AD,'code':'05'});a=create(A,{**AD,'parent_id':root['id']});j=create(J,JD)
    foreign=create(A,{**AD,'code':'05'},'outside',other)
    assert a['active'] is False and a['validation_status']=='draft' and j['validation_status']=='draft'
    assert listing(A,key='0514')['rows']==[a] and listing(J,key=JD['code'])['rows']==[j]
    # Peers cannot see another author's draft, but must see shared validated references.
    assert listing(A,'bob',key='0514')['rows']==[]
    assert listing(J,'bob',key=JD['code'])['rows']==[]
    shared=listing(J,'bob')['rows']
    assert [(row['id'],row['validation_status']) for row in shared]==[(valid_j,'validated')]
    assert all(row['id']!=j['id'] for row in shared)
    assert listing(A,'bob',key='7')['rows'][0]['id']==valid
    denied(lambda:create(A,{**AD,'code':'052','parent_id':foreign['id']}))
    denied(lambda:create(A,{**AD,'code':'052','parent_id':root['id']},'bob'))
    denied(lambda:create(A,{**AD,'code':'061','parent_id':root['id']}))
    denied(lambda:create(A,{**AD,'parent_id':root['id']}),('23505',))
    denied(lambda:rename(A,a['id'],1,'Wrong actor','bob'))
    denied(lambda:rename(A,valid,1,'Validated mutation'))
    denied(lambda:raw('alice','SELECT * FROM accounting.account'))
    denied(lambda:raw('alice','SELECT cloud4.acctsetup_rows(%s,%s,%s,0,1,NULL,NULL,NULL)',(co,users['alice'],A)))
    for user in ('outside','inactive','no_grant','reviewer'):denied(lambda:listing(Y,user))
    denied(lambda:listing(P,year=fy2));denied(lambda:call('calendar',Y,fiscal_year_id=fy2))
    assert listing(Y)['rows'][0]['id']==fy
    p=listing(P,year=fy,limit=1);assert p['rows'][0]['id']==pid and p['next_after_id']==pid
    assert len(listing(P,year=fy,after=pid)['rows'])==2
    assert call('calendar',Y,fiscal_year_id=fy)['diagnostics']==dict(period_count=3,closed_periods=1,out_of_bounds=0,same_type_overlap_pairs=0,overlapping_years=0)
    for form,invalid in [(A,{**AD,'code':'052','active':True}),(A,{**AD,'code':'052','parent_id':True}),(J,{**JD,'code':'AN'}),(Y,{'label':'Forbidden'})]:
        denied(lambda:raw('alice','SELECT cloud4.acctsetup_create(%s,%s,%s)',(co,form,Jsonb(invalid))))
    # The existing journal service must reject the new unvalidated journal or inactive account.
    lines=Jsonb([{'account_id':a['id'],'label':'D','debit':1,'credit':0},{'account_id':valid,'label':'C','debit':0,'credit':1}])
    denied(lambda:raw('alice','SELECT cloud4.submit(%s,%s,%s,%s,%s,%s,%s,%s)',(co,'acctdraft',j['id'],pid,'2026-01-15','BAD-1','Draft',lines)))
    denied(lambda:raw('alice','SELECT cloud4.submit(%s,%s,%s,%s,%s,%s,%s,%s)',(co,'acctinactive',valid_j,pid,'2026-01-15','BAD-2','Inactive',lines)))
    first=rename(A,a['id'],1,'Compte corrige');assert first['row_version']==2
    assert rename(A,a['id'],2,first['name'])==first
    denied(lambda:rename(A,a['id'],1,'Ancienne version'),('55000',))
    b=Barrier(2)
    def race(name):
        b.wait(timeout=10)
        try:rename(A,a['id'],2,name);return 'ok'
        except DBAPIError as e:assert e.orig.sqlstate=='55000';return 'conflict'
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(race,['Race A','Race B']))==['conflict','ok']
    assert rename(J,j['id'],1,'Journal corrige')['row_version']==2
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND schema_name='accounting' AND table_name='account' AND record_id=%s AND actor_id=%s",(co,a['id'],users['alice']))==3
        assert one(c,"SELECT count(*) FROM accounting.journal_entry WHERE company_id=%s",(co,))==0
    # V5 chart import reuses the same isolated fixtures and restricted SQL role.
    from backend import normalized_chart_batch as batch
    head='code;name;nature;expected_side;parent_code\n'
    source='Synthetic chart source only'
    raw_csv=(head+'0911;Synthetic child;other;mixed;09\n09;Synthetic parent;other;mixed;\n').encode()
    def bcall(action,raw_csv=raw_csv,user='alice',company=co,**kw):
        return batch.execute(action,company,raw=raw_csv,source_reference=source,env=env(user),**kw)
    p=bcall('preview');assert p['counts']=={'create':2,'match':0,'conflict':0}
    # The visible inventory changes after preview: no silent re-plan.
    create(A,{**AD,'code':'0999','parent_id':None})
    denied(lambda:bcall('commit',expected=p['preview_sha256']))
    p=bcall('preview');out=bcall('commit',expected=p['preview_sha256']);assert out['readback_verified'] and len(out['created'])==2
    assert bcall('preview')['counts']=={'create':0,'match':2,'conflict':0}
    assert listing(A,key='0911')['rows'][0]['parent_id']==listing(A,key='09')['rows'][0]['id']
    denied(lambda:bcall('commit',expected=p['preview_sha256']))
    denied(lambda:bcall('preview',user='outside'))
    # A peer's draft is invisible in preview but SQL uniqueness must roll back the entire batch.
    create(A,{**AD,'code':'0812','parent_id':None},'bob')
    hidden_csv=(head+'08;Synthetic parent;other;mixed;\n0811;First child;other;mixed;08\n0812;Conflicting child;other;mixed;08\n').encode()
    p=bcall('preview',hidden_csv);assert p['counts']['create']==3
    denied(lambda:bcall('commit',hidden_csv,expected=p['preview_sha256']),('23505','40001'))
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT count(*) FROM accounting.account WHERE company_id=%s AND code IN ('08','0811')",(co,))==0
        assert one(c,"SELECT count(*) FROM accounting.account WHERE company_id=%s AND code IN ('09','0911') AND NOT active AND validation_status='draft'",(co,))==2
        assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND schema_name='accounting' AND table_name='account' AND actor_id=%s AND record_id IN (SELECT id FROM accounting.account WHERE company_id=%s AND code IN ('09','0911'))",(co,users['alice'],co))==2
    cal=batch.execute('calendar',co,year_id=fy,period_type='month',env=env('alice'))
    assert cal['coverage']['uncovered_days']==306 and not cal['coverage']['exact_coverage']
    assert batch.execute('calendar',co,year_id=fy,period_type='year',env=env('alice'))['coverage']['exact_coverage']
    print('PASS physical synthetic accounting setup and CSV batch: drafts, hierarchy, isolation, calendar coverage, stale preview, hidden conflict rollback, audit and version race.')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()

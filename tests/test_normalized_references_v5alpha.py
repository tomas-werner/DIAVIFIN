"""Strict client/SQL contract and actual PostgreSQL recipe when explicitly enabled."""
import copy
import json
import os
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import normalized_references as r
ROOT=Path(__file__).resolve().parents[1]
BASE={'company_id':1,'form_code':'core.project'}
CREATE={**BASE,'data':{'code':'PRJ-001','name':'Projet synthétique','establishment_id':1,'cost_center_id':None}}
LIST={**BASE,'after_id':0,'limit':30,'code':None}
RENAME={**BASE,'id':1,'expected_version':1,'name':'Nom corrigé'}

def bundle(company, project='BUNDLE-P'):
    return dict(company_id=company, establishment=dict(code='BUNDLE-E', name='Agence Nord'),
                cost_center=dict(code='BUNDLE-C', name='Centre Nord'),
                project=dict(code=project, name='Projet Nord'))


def offline():
    n=0
    def reject(fn):
        nonlocal n
        try:fn()
        except (ValueError,TypeError):n+=1;return
        raise AssertionError('Invalid input accepted')
    draft = bundle(1)
    assert r.parse('create-project', json.dumps(draft)) == draft
    for invalid in [dict(draft, company_id=True), dict(draft, actor_id=2),
                    dict(draft, cost_center=None), dict(draft, establishment={'name':'No code'}),
                    dict(draft, project=dict(draft['project'], establishment_id=3)),
                    dict(draft, project=dict(draft['project'], code='not valid'))]:
        reject(lambda: r.parse('create-project', json.dumps(invalid)))
    for action,obj in [('create',CREATE),('list',LIST),('rename',RENAME)]:
        assert r.parse(action,json.dumps(obj))==obj
    for form in ('core.establishment','core.cost_center'):
        obj={'company_id':1,'form_code':form,'data':{'code':'REF-001','name':'Référence'}}
        assert r.parse('create',json.dumps(obj))==obj
    mutations=[lambda o:o.update(company_id=True),lambda o:o.update(company_id=0),lambda o:o.update(company_id=10**18),lambda o:o.update(form_code='operations.party'),lambda o:o.update(form_code=[]),lambda o:o.update(user_id=99),lambda o:o['data'].update(code='abc'),lambda o:o['data'].update(code='A'*65),lambda o:o['data'].update(code='X;SELECT'),lambda o:o['data'].update(name=''),lambda o:o['data'].update(name=' abc'),lambda o:o['data'].update(name='bad\nname'),lambda o:o['data'].update(name='X'*161),lambda o:o['data'].update(establishment_id=True),lambda o:o['data'].update(establishment_id=1.0),lambda o:o['data'].update(cost_center_id=-1),lambda o:o['data'].update(validation_status='validated'),lambda o:o['data'].update(budget=1),lambda o:o['data'].pop('cost_center_id')]
    for mut in mutations:
        bad=copy.deepcopy(CREATE);mut(bad);reject(lambda:r.parse('create',json.dumps(bad)))
    for bad in [{**LIST,'limit':0},{**LIST,'limit':101},{**LIST,'after_id':True},{**LIST,'code':'x'},{**RENAME,'expected_version':0},{**RENAME,'expected_version':2147483647},{**RENAME,'id':False}]:
        reject(lambda:r.parse('list' if 'limit' in bad else 'rename',json.dumps(bad)))
    reject(lambda:r.parse('create',json.dumps(CREATE).replace('"company_id": 1','"company_id": 1, "company_id": 2')))
    reject(lambda:r.parse('create',' '*8193))
    reject(lambda:r.parse('create',json.dumps({**CREATE,'data':{**CREATE['data'],'establishment_id':float('nan')}})))
    reject(lambda:r.execute('create',CREATE,{}))
    reject(lambda:r.execute('list',LIST,{'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':'postgresql+psycopg://user:pw@localhost/production'}))
    sql=(ROOT/'integrations/neutral/v5_references/01_INSTALL_RECETTE.sql').read_text()
    assert 'session_user' in sql and "cloud4.actor(p_company,ARRAY['analyst'])" in sql and 'FOR UPDATE' in sql and 'FOR SHARE' in sql
    assert sql.count('PERFORM cloud4.lock_company(p_company)')==2
    assert "set_config('app.user_id',who::text,true)" in sql and 'row_version=p_version' in sql
    assert 'CREATE ROLE diavifin_v5_ref_operator NOLOGIN' in sql and 'REVOKE ALL ON FUNCTION' in sql
    assert all(x not in sql for x in ('CREATE TABLE','DELETE FROM','DROP TABLE','EXECUTE format','EXECUTE p_'))
    assert 'GRANT EXECUTE ON FUNCTION cloud4.ref_list(bigint,text,bigint,integer,text),cloud4.ref_create(bigint,text,jsonb),cloud4.ref_rename(bigint,text,bigint,integer,text)' in sql
    assert "source_type='manual'" in sql and "validation_status='draft'" in sql and 'created_by=who' in sql
    # Simulate the client transport only. This never proves PostgreSQL behavior.
    from sqlalchemy.engine import URL
    target=URL.create('postgresql+psycopg',username='fixture',password='not-a-real-password',host='127.0.0.1',database='diavifin_test_normalized_cloud4')
    row={'id':1,**CREATE['data'],'row_version':1}
    class Result:
        def __init__(self,val):self.val=val
        def one(self):return self.val
        def scalar_one(self):return self.val
    class Conn:
        def __init__(self,result,role=True,pilot=False):self.result=result;self.role=role;self.pilot=pilot;self.calls=[];self.committed=False
        def __enter__(self):return self
        def __exit__(self,typ,*a):self.committed=typ is None
        def execute(self,q,args=None):
            q=str(q);self.calls.append((q,args))
            if 'current_database()' in q:return Result((target.database,160000,target.username,target.username,self.role,False,False,False,False))
            if 'to_regclass' in q:return Result(self.pilot)
            if 'cloud4.ref_' in q:return Result(self.result)
            return Result(None)
    class Engine:
        def __init__(self,c):self.c=c;self.disposed=False
        def begin(self):return self.c
        def dispose(self):self.disposed=True
    def simulated(action,params,result,role=True,pilot=False,ok=True):
        c=Conn(result,role,pilot);engine=Engine(c)
        with patch.object(r.cloud_journal,'target_url',return_value=target),patch.object(r,'create_engine',return_value=engine):
            if ok:assert r.execute(action,params)==result and c.committed
            else:reject(lambda:r.execute(action,params));assert not c.committed
        assert engine.disposed
        return c
    c=simulated('create',CREATE,row);assert json.loads(c.calls[-1][1]['data'])==CREATE['data']
    simulated('create',CREATE,{**row,'row_version':2},ok=False)
    simulated('rename',RENAME,{**row,'name':RENAME['name'],'row_version':2})
    simulated('rename',RENAME,{**row,'name':'wrong','row_version':2},ok=False)
    simulated('list',LIST,{'form_code':BASE['form_code'],'rows':[row],'next_after_id':None})
    simulated('list',LIST,{'form_code':BASE['form_code'],'rows':[row,row],'next_after_id':None},ok=False)
    simulated('list',LIST,{'form_code':BASE['form_code'],'rows':[row],'next_after_id':2},ok=False)
    assert not any('cloud4.ref_' in q for q,_ in simulated('list',LIST,{},role=False,ok=False).calls)
    assert not any('cloud4.ref_' in q for q,_ in simulated('list',LIST,{},pilot=True,ok=False).calls)
    print(f'PASS offline: {n} invalid contracts/targets/responses, simulated client commit/rollback, fixed-table SQL and privilege checks. No physical PostgreSQL.')


def postgres():
    import psycopg
    from psycopg import sql
    from psycopg.types.json import Jsonb
    from sqlalchemy.engine import URL
    from sqlalchemy.exc import DBAPIError
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
    assert os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    db=os.environ['PGDATABASE'];port=int(os.environ['PGPORT']);password=secrets.token_hex(24)
    admin=dict(host='127.0.0.1',port=port,dbname=db,user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'])
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    users={}
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_REF_RECIPE','Synthetic references') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_REF_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_REF_B','Synthetic B') RETURNING id",(org,))
        for name in ('alice','bob','outside','inactive','no_grant','reviewer'):
            login='v5ref_'+name;role='reviewer' if name=='reviewer' else 'analyst'
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            if name!='no_grant':c.execute(sql.SQL('GRANT diavifin_v5_ref_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,name!='inactive'));users[name]=uid
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
            c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,other if name=='outside' else co,uid,role))
    def env(name):
        return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='v5ref_'+name,password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    def create(form,data,user='alice',company=co):return r.execute('create',{'company_id':company,'form_code':form,'data':data},env(user))
    def listing(form,user='alice',company=co,after_id=0,limit=30,code=None):return r.execute('list',{'company_id':company,'form_code':form,'after_id':after_id,'limit':limit,'code':code},env(user))
    def rename(form,rid,version,name,user='alice',company=co):return r.execute('rename',{'company_id':company,'form_code':form,'id':rid,'expected_version':version,'name':name},env(user))
    def raw(user,q,args=()):
        with psycopg.connect(**{**admin,'user':'v5ref_'+user,'password':password}) as c:return c.execute(q,args).fetchall()
    def denied(fn,states=('42501','55000','22023','23505')):
        try:fn()
        except DBAPIError as e:assert e.orig.sqlstate in states,e.orig.sqlstate;return
        except psycopg.Error as e:assert e.sqlstate in states,e.sqlstate;return
        except ValueError:return
        raise AssertionError('Unauthorized or invalid operation accepted')
    E,C,P='core.establishment','core.cost_center','core.project'
    e=create(E,{'code':'EST-001','name':'Agence'});cc=create(C,{'code':'CC-001','name':'Centre'})
    p=create(P,{'code':'PRJ-001','name':'Projet','establishment_id':e['id'],'cost_center_id':cc['id']})
    assert p['row_version']==1 and p['establishment_id']==e['id'] and p['cost_center_id']==cc['id']
    assert listing(P,code='PRJ-001')['rows']==[p] and listing(P,'bob')['rows']==[]
    e2=create(E,{'code':'EST-002','name':'Deuxième'});page=listing(E,limit=1);assert page['rows']==[e] and page['next_after_id']==e['id']
    assert listing(E,limit=1,after_id=page['next_after_id'])=={'form_code':E,'rows':[e2],'next_after_id':None}
    denied(lambda:create(E,{'code':'EST-001','name':'Duplicate'}),('23505',))
    denied(lambda:listing(P,'outside'));denied(lambda:listing(P,'inactive'));denied(lambda:listing(P,'no_grant'));denied(lambda:listing(P,'reviewer'))
    denied(lambda:rename(P,p['id'],1,'Wrong actor','bob'))
    denied(lambda:raw('alice','SELECT * FROM core.project'))
    denied(lambda:raw('alice','SELECT * FROM cloud4.ref_rows(%s,%s,%s,0,30,NULL,NULL)',(co,users['alice'],P)))
    denied(lambda:raw('alice','SELECT cloud4.ref_create(%s,%s,%s)',(co,E,Jsonb({'code':'BAD','name':'Bad','active':False}))))
    denied(lambda:raw('alice','SELECT cloud4.ref_create(%s,%s,%s)',(co,P,Jsonb({'code':'BAD','name':'Bad','establishment_id':True,'cost_center_id':None}))))
    other_e=create(E,{'code':'EST-001','name':'Outside'},'outside',other)
    denied(lambda:create(P,{'code':'BAD','name':'Cross company','establishment_id':other_e['id'],'cost_center_id':None}))
    denied(lambda:create(P,{'code':'BAD','name':'Cross user','establishment_id':e['id'],'cost_center_id':None},'bob'))
    assert listing(P,code='BAD')['rows']==[]
    # Force a forged actor GUC; identity remains the login, not the caller's claim.
    with psycopg.connect(**{**admin,'user':'v5ref_bob','password':password}) as c:
        c.execute("SELECT set_config('app.user_id',%s,true)",(str(users['alice']),))
        assert one(c,'SELECT cloud4.ref_list(%s,%s,0,30,NULL)',(co,P))['rows']==[]
    first=rename(P,p['id'],1,'Projet corrigé');assert first['row_version']==2
    assert rename(P,p['id'],2,'Projet corrigé')==first
    denied(lambda:rename(P,p['id'],1,'Ancienne version'),('55000',))
    b=Barrier(2)
    def race(name):
        b.wait(timeout=10)
        try:rename(P,p['id'],2,name);return 'ok'
        except DBAPIError as exc:assert exc.orig.sqlstate=='55000';return 'conflict'
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(race,['Race A','Race B']))==['conflict','ok']
    latest=listing(P,code='PRJ-001')['rows'][0];assert latest['row_version']==3
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND schema_name='core' AND table_name='project' AND record_id=%s AND actor_id=%s",(co,p['id'],users['alice']))==3
        assert one(c,"SELECT count(*) FROM core.project WHERE company_id=%s AND code='BAD'",(co,))==0
        c.execute("UPDATE core.establishment SET active=false WHERE company_id=%s AND id=%s",(co,e2['id']))
        c.execute("UPDATE core.project SET validation_status='validated' WHERE company_id=%s AND id=%s",(co,p['id']))
    denied(lambda:create(P,{'code':'BAD','name':'Inactive relation','establishment_id':e2['id'],'cost_center_id':None}))
    denied(lambda:rename(P,p['id'],4,'Approved mutation'));assert listing(P,code='PRJ-001')['rows']==[]
    # A conflict on the last insert must roll back both earlier inserts and their audit.
    def audit_count():
        with psycopg.connect(**admin) as c:
            return one(c,'SELECT count(*) FROM audit.change_log WHERE company_id=%s',(co,))
    before = audit_count()
    try:
        r.execute('create-project',bundle(co,'PRJ-001'),env('alice'))
    except DBAPIError as exc:
        assert exc.orig.sqlstate=='23505'
    else:
        raise AssertionError('Duplicate project accepted')
    # Simulate a wrong project link after SQL has performed all three writes.
    original_check=r.check_row
    def altered_link(row,form):
        if form==P:
            row['cost_center_id']=None
        return original_check(row,form)
    with patch.object(r,'check_row',side_effect=altered_link):
        try:
            r.execute('create-project',bundle(co),env('alice'))
        except ValueError as exc:
            assert str(exc)=='Unexpected created values'
        else:
            raise AssertionError('Invalid readback committed')
    denied(lambda:r.execute('create-project',bundle(co),env('outside')))
    assert audit_count()==before
    assert not listing(E,code='BUNDLE-E')['rows'] and not listing(C,code='BUNDLE-C')['rows']
    saved=r.execute('create-project',bundle(co),env('alice'))
    assert saved['project']['establishment_id']==saved['establishment']['id']
    assert saved['project']['cost_center_id']==saved['cost_center']['id']
    for form,key in [(E,'establishment'),(C,'cost_center'),(P,'project')]:
        code=saved[key]['code']
        assert listing(form,code=code)['rows']==[saved[key]]
        assert not listing(form,'bob',code=code)['rows']
    assert audit_count()==before+3
    print('PASS atomic project creation, linked drafts, rollback, audit and isolation.')
    print('PASS physical synthetic reference recipe: creation, links, pagination, actor, company, duplicates, version race, audit, inactive/approved refusal.')

if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()

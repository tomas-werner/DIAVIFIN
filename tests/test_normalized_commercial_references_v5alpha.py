"""Commercial reference contract and opt-in physical PostgreSQL recipe."""
import copy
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
from backend import normalized_commercial_references as r
from backend import normalized_references as core_refs

W, P, I = r.WAREHOUSE, r.PARTY, r.ITEM
DATA = {W: {'code':'DEP-001','name':'Dépôt synthétique','establishment_id':1},
        P: {'code':'T-001','legal_name':'Tiers synthétique','is_customer':True,'is_supplier':False},
        I: {'code':'ART-001','name':'Article synthétique','item_type':'goods','unit':'unité'}}


def params(form, **kw):
    return {'company_id':1,'form_code':form,**kw}


def offline():
    n = 0
    def reject(fn):
        nonlocal n
        try:fn()
        except (ValueError,TypeError):n+=1;return
        raise AssertionError('Invalid input accepted')
    def parse(action, obj):return r.parse(action, json.dumps(obj))
    for form,d in DATA.items():
        for action,obj in [('create',params(form,data=d)),('list',params(form,after_id=0,limit=30,code=None)),('rename',params(form,id=1,expected_version=1,name='Corrigé'))]:
            assert parse(action,obj)==obj
    for form,invalid in [(W,{'establishment_id':True}),(W,{'establishment_id':1.0}),(W,{'establishment_id':0}),(W,{'establishment_id':10**18}),(W,{'location':'forbidden'}),
                         (P,{'is_customer':False}),(P,{'is_customer':1}),(P,{'is_supplier':'false'}),(P,{'legal_name':None}),(P,{'credit_limit':0}),(P,{'account_id':1}),(P,{'ice':'123456789012345'}),
                         (I,{'item_type':'undefined'}),(I,{'item_type':[]}),(I,{'unit':'x'*41}),(I,{'unit':' x'}),(I,{'list_price':100}),(I,{'standard_cost':0}),(I,{'active':False})]:
        reject(lambda:parse('create',params(form,data={**DATA[form],**invalid})))
    for invalid in [{'company_id':False},{'company_id':10**18},{'form_code':'accounting.account'},{'form_code':[]},{'user_id':1}]:
        reject(lambda:parse('create',{**params(W,data=DATA[W]),**invalid}))
    for invalid in [{'after_id':False},{'limit':101},{'code':'bad code'},{'limit':0}]:
        reject(lambda:parse('list',{**params(W,after_id=0,limit=10,code=None),**invalid}))
    for invalid in [{'name':'bad\nname'},{'name':''},{'name':'x'*161},{'id':False},{'expected_version':2147483647},{'expected_version':0}]:
        reject(lambda:parse('rename',{**params(P,id=1,expected_version=1,name='OK'),**invalid}))
    reject(lambda:r.parse('create','{"company_id":1,"company_id":2}'))
    reject(lambda:r.parse('create',' '*8193))
    reject(lambda:r.execute('create',params(W,data=DATA[W]),{}))
    reject(lambda:r.execute('list',params(W,after_id=0,limit=1,code=None),{'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':'postgresql+psycopg://user:fake@localhost/production'}))
    # Contract guard checks only, not a physical PostgreSQL test.
    sql=(ROOT/'integrations/neutral/v5_commercial_references/01_INSTALL_RECETTE.sql').read_text()
    assert sql.count('PERFORM cloud4.lock_company(p_company)')==2
    assert sql.count('SECURITY DEFINER SET search_path=pg_catalog')==4
    assert 'FOR UPDATE' in sql and 'FOR SHARE' in sql and "cloud4.actor(p_company,ARRAY['analyst'])" in sql and 'session_user' in sql
    assert 'CREATE ROLE diavifin_v5_comref_operator NOLOGIN' in sql and 'REVOKE ALL ON FUNCTION' in sql
    assert 'GRANT EXECUTE ON FUNCTION cloud4.comref_list(bigint,text,bigint,integer,text),cloud4.comref_create(bigint,text,jsonb),cloud4.comref_rename(bigint,text,bigint,integer,text) TO diavifin_v5_comref_operator' in sql
    assert not any(x in sql for x in ('CREATE TABLE','DROP TABLE','DELETE FROM','EXECUTE format','INSERT INTO accounting.','UPDATE accounting.'))
    assert "source_type='manual'" in sql and "validation_status='draft'" in sql
    assert 'FROM core.establishment WHERE company_id=p_company AND id=e AND created_by=who' in sql
    assert 'row_version=p_version' in sql and "set_config('app.user_id',who::text,true)" in sql
    # Confirm the client contract matches the actual SQL seed/catalogue, not invented field names.
    catalog=json.loads((ROOT/'frontend/catalog.json').read_text())
    forms=catalog['forms']
    if isinstance(forms,list):forms={f['code']:f for f in forms}
    for form,fields in r.FIELDS.items():
        keys={f['key'] for f in forms[form]['fields']}
        assert fields<=keys, (form,fields-keys)
    from sqlalchemy.engine import URL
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
            if 'cloud4.comref_' in q:return Result(self.result)
            return Result(None)
    class Engine:
        def __init__(self,c):self.c=c;self.disposed=False
        def begin(self):return self.c
        def dispose(self):self.disposed=True
    def simulated(action,obj,result,*,role=True,pilot=False,replication=False,ok=True):
        c=Conn(result,role,pilot,replication);engine=Engine(c)
        with patch.object(r.cloud_journal,'target_url',return_value=target),patch.object(r,'create_engine',return_value=engine):
            if ok:assert r.execute(action,obj)==result and c.committed
            else:reject(lambda:r.execute(action,obj));assert not c.committed
        assert engine.disposed
        return c
    for form,d in DATA.items():
        create=params(form,data=d);row={**d,'id':1,'row_version':1};listing=params(form,after_id=0,limit=1,code=None)
        c=simulated('create',create,row);assert json.loads(c.calls[-1][1]['data'])==d
        simulated('create',create,{**row,'row_version':2},ok=False)
        name=r.name_field(form);ren=params(form,id=1,expected_version=1,name='Corrigé')
        simulated('rename',ren,{**row,name:'Corrigé','row_version':2})
        simulated('rename',ren,{**row,name:'Wrong','row_version':2},ok=False)
        simulated('list',listing,{'form_code':form,'rows':[row],'next_after_id':None})
        simulated('list',listing,{'form_code':form,'rows':[row],'next_after_id':True},ok=False)
        simulated('list',listing,{'form_code':form,'rows':[row,row],'next_after_id':None},ok=False)
        for flags in [{'role':False},{'pilot':True},{'replication':True}]:
            assert not any('cloud4.comref_' in q for q,_ in simulated('list',listing,{},ok=False,**flags).calls)
    print(f'PASS offline: {n} invalid contracts/targets/responses; fixed-table SQL checks and simulated commit/rollback. No physical PostgreSQL.')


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
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_COMREF_RECIPE','Synthetic commercial references') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_COMREF_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_COMREF_B','Synthetic B') RETURNING id",(org,))
        for name in ('alice','bob','outside','inactive','no_grant','reviewer'):
            login='v5comref_'+name;role='reviewer' if name=='reviewer' else 'analyst'
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            if name!='no_grant':
                c.execute(sql.SQL('GRANT diavifin_v5_comref_operator,diavifin_v5_ref_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,name!='inactive'));users[name]=uid
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
            c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,other if name=='outside' else co,uid,role))
    def env(name):
        return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='v5comref_'+name,password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    def create(form,data,user='alice',company=co):return r.execute('create',{'company_id':company,'form_code':form,'data':data},env(user))
    def listing(form,user='alice',company=co,after_id=0,limit=30,code=None):return r.execute('list',{'company_id':company,'form_code':form,'after_id':after_id,'limit':limit,'code':code},env(user))
    def rename(form,rid,version,name,user='alice',company=co):return r.execute('rename',{'company_id':company,'form_code':form,'id':rid,'expected_version':version,'name':name},env(user))
    def raw(user,q,args=()):
        with psycopg.connect(**{**admin,'user':'v5comref_'+user,'password':password}) as c:return c.execute(q,args).fetchall()
    def denied(fn,states=('42501','55000','22023','23505')):
        try:fn()
        except DBAPIError as e:assert e.orig.sqlstate in states,e.orig.sqlstate;return
        except psycopg.Error as e:assert e.sqlstate in states,e.sqlstate;return
        except ValueError:return
        raise AssertionError('Unauthorized or invalid operation accepted')
    def establishment(user,company):return core_refs.execute('create',{'company_id':company,'form_code':'core.establishment','data':{'code':'EST-001','name':'Agence synthétique'}},env(user))
    e=establishment('alice',co);outside=establishment('outside',other)
    w=create(W,{**DATA[W],'establishment_id':e['id']});p=create(P,DATA[P]);i=create(I,DATA[I]);assert w['establishment_id']==e['id']
    for form,row in [(W,w),(P,p),(I,i)]:
        assert row['row_version']==1 and listing(form,code=row['code'])['rows']==[row]
        assert listing(form,'bob')['rows']==[]
        denied(lambda:rename(form,row['id'],1,'Wrong actor','bob'))
        denied(lambda:create(form,{k:row[k] for k in r.FIELDS[form]}),('23505',))
    w2=create(W,{'code':'DEP-002','name':'Deuxième','establishment_id':None})
    page=listing(W,limit=1);assert page['rows']==[w] and page['next_after_id']==w['id']
    assert listing(W,limit=1,after_id=w['id'])['rows']==[w2]
    for user in ('outside','inactive','no_grant','reviewer'):denied(lambda:listing(P,user))
    denied(lambda:create(W,{'code':'BAD','name':'Cross company','establishment_id':outside['id']}))
    denied(lambda:create(W,{'code':'BAD','name':'Cross user','establishment_id':e['id']},'bob'))
    denied(lambda:raw('alice','SELECT * FROM operations.party'))
    denied(lambda:raw('alice','SELECT * FROM cloud4.comref_rows(%s,%s,%s,0,30,NULL,NULL)',(co,users['alice'],P)))
    # Direct SQL bypass attempts, independent of Python validation.
    for form,invalid in [(W,{**DATA[W],'code':'BAD','establishment_id':True}),(P,{**DATA[P],'code':'BAD','is_customer':False}),(P,{**DATA[P],'code':'BAD','credit_limit':1}),(I,{**DATA[I],'code':'BAD','item_type':'invalid'}),(I,{**DATA[I],'code':'BAD','list_price':1})]:
        denied(lambda:raw('alice','SELECT cloud4.comref_create(%s,%s,%s)',(co,form,Jsonb(invalid))))
    with psycopg.connect(**{**admin,'user':'v5comref_bob','password':password}) as c:
        c.execute("SELECT set_config('app.user_id',%s,true)",(str(users['alice']),))
        assert one(c,'SELECT cloud4.comref_list(%s,%s,0,30,NULL)',(co,P))['rows']==[]
    first=rename(P,p['id'],1,'Raison sociale corrigée');assert first['row_version']==2 and first['legal_name']=='Raison sociale corrigée'
    assert rename(P,p['id'],2,first['legal_name'])==first
    denied(lambda:rename(P,p['id'],1,'Old version'),('55000',))
    b=Barrier(2)
    def race(name):
        b.wait(timeout=10)
        try:rename(P,p['id'],2,name);return 'ok'
        except DBAPIError as exc:assert exc.orig.sqlstate=='55000';return 'conflict'
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(race,['Race A','Race B']))==['conflict','ok']
    assert listing(P,code=p['code'])['rows'][0]['row_version']==3
    assert rename(W,w['id'],1,'Dépôt corrigé')['row_version']==2
    assert rename(I,i['id'],1,'Article corrigé')['row_version']==2
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND schema_name='operations' AND table_name='party' AND record_id=%s AND actor_id=%s",(co,p['id'],users['alice']))==3
        assert one(c,"SELECT count(*) FROM operations.party WHERE company_id=%s AND code='BAD'",(co,))==0
        assert one(c,"SELECT count(*) FROM operations.warehouse WHERE company_id=%s AND code='BAD'",(co,))==0
        assert one(c,"SELECT count(*) FROM operations.item WHERE company_id=%s AND code='BAD'",(co,))==0
        c.execute('UPDATE operations.item SET active=false WHERE company_id=%s AND id=%s',(co,i['id']))
        c.execute("UPDATE operations.party SET validation_status='validated' WHERE company_id=%s AND id=%s",(co,p['id']))
        c.execute('UPDATE core.establishment SET active=false WHERE company_id=%s AND id=%s',(co,e['id']))
    denied(lambda:rename(P,p['id'],4,'Approved mutation'));assert listing(P,code=p['code'])['rows']==[]
    denied(lambda:rename(I,i['id'],3,'Inactive mutation'));assert listing(I,code=i['code'])['rows']==[]
    denied(lambda:create(W,{'code':'BAD','name':'Inactive relation','establishment_id':e['id']}))
    print('PASS physical synthetic commercial reference recipe: creation, roles, units, relations, isolation, duplicates, version race, audit, inactive/approved refusal.')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()

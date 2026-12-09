"""Offline strict contract plus optional actual PostgreSQL recipe; no production data."""
import copy
import json
import os
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import normalized_preferences as p
from tests.test_grid_preferences_v4rc22 import sample

ROOT=Path(__file__).resolve().parents[1]

def offline():
    obj={'company_id':1,'form_code':'core.project','expected_revision':0,'views':[sample()['view']]}
    assert p.parse_save(json.dumps(obj))==obj
    assert p.parse_save(json.dumps({**obj,'views':[]}))['views']==[]
    mutations=[lambda x:x.update(company_id=True),lambda x:x.update(company_id=-1),lambda x:x.update(expected_revision=True),lambda x:x.update(expected_revision=2147483646),lambda x:x.update(form_code='operations.party'),lambda x:x.update(user_id=99),lambda x:x.update(views=[x['views'][0]]*13),lambda x:x['views'].append(copy.deepcopy(x['views'][0])),lambda x:x['views'][0].update(columns=['code','source_document_id']),lambda x:x['views'][0].update(sort='budget_amount'),lambda x:x['views'][0].update(filters=[{'value':'secret'}]),lambda x:x['views'][0].update(name='__proto__'),lambda x:x['views'][0].update(limit=30.0),lambda x:x['views'][0]['layout'].update(widths={'name':421}),lambda x:x['views'][0]['layout'].update(pin=True),lambda x:x['views'][0]['layout'].update(quality=1)]
    def reject(fn):
        try:fn()
        except ValueError:return
        raise AssertionError('Invalid input accepted')
    for mutate in mutations:
        bad=copy.deepcopy(obj);mutate(bad);reject(lambda:p.parse_save(json.dumps(bad)))
    reject(lambda:p.parse_save(json.dumps(obj).replace('"company_id": 1','"company_id": 1, "company_id": 2')))
    reject(lambda:p.parse_save(' '*65537))
    reject(lambda:p.execute('save',obj,{}))
    reject(lambda:p.execute('read',{'company_id':1,'form_code':'core.project'},{'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':'postgresql+psycopg://user:pw@localhost/production'}))
    sql=(ROOT/'integrations/neutral/v5_preferences/01_INSTALL_RECETTE.sql').read_text()
    assert 'session_user' in sql and 'cloud4.actor(p_company' in sql and 'FOR UPDATE' in sql
    assert 'PERFORM cloud4.lock_company(p_company)' in sql and 'preferences=prior' in sql
    assert "jsonb_set(prior,'{grid_v1}',doc,true)" in sql and "set_config('app.user_id',who::text,true)" in sql
    assert "CREATE ROLE diavifin_v5_pref_operator NOLOGIN" in sql and 'REVOKE ALL ON FUNCTION' in sql
    assert 'CREATE TABLE' not in sql and 'DELETE FROM' not in sql and 'DROP TABLE' not in sql
    assert 'GRANT EXECUTE ON FUNCTION cloud4.pref_read(bigint,text),cloud4.pref_save(bigint,text,integer,jsonb)' in sql
    print('PASS offline: 20 invalid contracts/targets, safe JSON, scoped fields, SQL transaction and privilege contract; physical PostgreSQL not executed by offline test.')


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
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_PREF_RECIPE','Synthetic preferences') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_PREF_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_PREF_B','Synthetic B') RETURNING id",(org,))
        for name in ('alice','bob','outside','no_grant','inactive'):
            login='v5pref_'+name
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            if name!='no_grant':c.execute(sql.SQL('GRANT diavifin_v5_pref_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,name!='inactive'));users[name]=uid
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            c.execute("INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,'analyst')",(org,uid))
            c.execute("INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,'analyst')",(org,other if name=='outside' else co,uid))
        # Prove preservation of unrelated settings, not just creation from empty.
        one(c,"INSERT INTO configuration.form_preference(company_id,form_code,user_id,preferences) VALUES(%s,'core.project',%s,%s) RETURNING id",(co,users['alice'],Jsonb({'other':{'keep':True}})))
    def env(name):
        return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='v5pref_'+name,password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    scope={'company_id':co,'form_code':'core.project'}
    def read(name='alice',**kw):return p.execute('read',{**scope,**kw},env(name))
    def save(name='alice',rev=0,views=None):return p.execute('save',{**scope,'expected_revision':rev,'views':[sample()['view']] if views is None else views},env(name))
    def denied(fn,states=('42501','55000','22023')):
        try:fn()
        except DBAPIError as e:assert e.orig.sqlstate in states,e.orig.sqlstate;return
        except psycopg.Error as e:assert e.sqlstate in states,e.sqlstate;return
        except ValueError:return
        raise AssertionError('Unauthorized or stale operation accepted')
    def raw(name,q,args=()):
        with psycopg.connect(**{**admin,'user':'v5pref_'+name,'password':password}) as c:return c.execute(q,args).fetchall()
    assert read()['revision']==0 and read('bob')['views']==[]
    first=save();assert first['revision']==1 and read()==first
    assert read('bob')['revision']==0
    assert save(rev=1)==first # no-op does not increment
    denied(lambda:save(rev=0));denied(lambda:read('outside'));denied(lambda:read('inactive'));denied(lambda:read('no_grant'))
    denied(lambda:raw('alice','SELECT * FROM configuration.form_preference'))
    denied(lambda:raw('alice','SELECT cloud4.pref_actor(%s,%s)',(co,'core.project')))
    denied(lambda:raw('alice','SELECT cloud4.pref_read(%s,%s)',(co,'operations.party')))
    denied(lambda:raw('alice','SELECT cloud4.pref_save(%s,%s,%s,%s)',(co,'core.project',1,Jsonb([{**sample()['view'],'filters':[]}]))))
    bad=sample()['view'];bad['columns']=['source_document_id']
    denied(lambda:raw('alice','SELECT cloud4.pref_save(%s,%s,%s,%s)',(co,'core.project',1,Jsonb([bad]))))
    # Separate login receives only its own record. A spoofed GUC is not an identity.
    with psycopg.connect(**{**admin,'user':'v5pref_bob','password':password}) as c:
        c.execute("SELECT set_config('app.user_id',%s,true)",(str(users['alice']),))
        assert one(c,'SELECT cloud4.pref_read(%s,%s)',(co,'core.project'))['revision']==0
        assert one(c,'SELECT cloud4.pref_save(%s,%s,%s,%s)',(co,'core.project',0,Jsonb([sample()['view']])))['revision']==1
    barrier=Barrier(2)
    def race(name):
        view={**sample()['view'],'name':name};barrier.wait(timeout=10)
        try:save(rev=1,views=[view]);return 'ok'
        except DBAPIError as e:assert e.orig.sqlstate=='55000';return 'conflict'
    with ThreadPoolExecutor(2) as pool:assert sorted(pool.map(race,['Race A','Race B']))==['conflict','ok']
    assert read()['revision']==2
    with psycopg.connect(**admin) as c:
        assert one(c,"SELECT preferences->'other' FROM configuration.form_preference WHERE company_id=%s AND user_id=%s",(co,users['alice']))=={'keep':True}
        assert one(c,"SELECT count(*) FROM configuration.form_preference WHERE company_id=%s",(co,))==2
        for name,n in [('alice',2),('bob',1)]:
            count=one(c,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND schema_name='configuration' AND table_name='form_preference' AND actor_id=%s",(co,users[name]));assert count==n,(name,count)
        # Unknown legacy namespace is never overwritten.
        c.execute("UPDATE configuration.form_preference SET preferences=jsonb_set(preferences,'{grid_v1}',%s) WHERE company_id=%s AND user_id=%s",(Jsonb({'legacy':True}),co,users['alice']))
    denied(lambda:read());denied(lambda:save(rev=2))
    print('PASS physical synthetic preference recipe: separate logins, company scope, raw SQL rejection, no-op, CAS race, audit actor, preservation, legacy refusal.')

if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()

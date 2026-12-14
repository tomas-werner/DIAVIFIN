"""Real two-session budget lock rehearsal, only in the disposable local profile."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import sys
import re
import time
import psycopg

DB = 'diavifin_test_rc301_budget_unified'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
INSTALLER = ROOT / 'database/RC_V5_normalized_budget_lock_PROTOTYPE.sql'


def connect(*, autocommit=False):
    if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1'
            or os.getenv('DIAVIFIN_RECIPE_NO_DOTENV') != '1'
            or os.getenv('PGHOST') != '127.0.0.1'
            or os.getenv('PGDATABASE') != DB
            or os.getenv('PGUSER') != 'diavifin_test'
            or not re.fullmatch(r'[0-9a-f]{48}', os.getenv('PGPASSWORD', ''))
            or not os.getenv('PGPORT', '').isdigit()
            or not 1024 <= int(os.environ['PGPORT']) <= 65535):
        raise RuntimeError('Dedicated local budget recipe required')
    # Explicit connection parameters: no inherited cloud DSN.
    return psycopg.connect(host='127.0.0.1', port=int(os.environ['PGPORT']),
                           dbname=DB, user='diavifin_test',
                           password=os.environ['PGPASSWORD'],
                           connect_timeout=5, autocommit=autocommit)


def scalar(conn, sql, args=None):
    row = conn.execute(sql, args).fetchone()
    if row is None:
        raise AssertionError('Expected exactly one recipe result')
    return row[0]


def fixture(conn, tag):
    org = scalar(conn, "INSERT INTO core.organization(name,code) VALUES ('Synthetic concurrency',%s) RETURNING id", ('V5CONC-'+tag,))
    co = scalar(conn, "INSERT INTO core.company(organization_id,code,legal_name) VALUES (%s,'LOCK','Synthetic lock') RETURNING id", (org,))
    fy = scalar(conn, "INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES (%s,'2028','2028-01-01','2028-12-31') RETURNING id", (co,))
    per = scalar(conn, "INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES (%s,%s,'Jan','month','2028-01-01','2028-01-31') RETURNING id", (co,fy))
    ac = scalar(conn, "INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES (%s,'6111000000','Charges','6','expense') RETURNING id", (co,))
    pr = scalar(conn, "INSERT INTO core.project(company_id,code,name) VALUES (%s,'P','Project') RETURNING id", (co,))
    cc = scalar(conn, "INSERT INTO core.cost_center(company_id,code,name) VALUES (%s,'CC','Centre') RETURNING id", (co,))
    sc = scalar(conn, "INSERT INTO planning.scenario(company_id,code,label,scenario_type,start_date,end_date) VALUES (%s,'B','Budget','base','2028-01-01','2028-12-31') RETURNING id", (co,))
    bl = scalar(conn, "INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code,validation_status) VALUES (%s,%s,%s,%s,%s,%s,'budget',200,'MAD','validated') RETURNING id", (co,sc,per,ac,pr,cc))
    return sc,bl


def begin(conn, isolation, sc):
    # isolation is chosen from the fixed constant list in main, never user input.
    conn.execute('SET TRANSACTION ISOLATION LEVEL '+isolation)
    conn.execute("SET LOCAL lock_timeout='12s'")
    conn.execute("SET LOCAL statement_timeout='20s'")
    assert scalar(conn, 'SELECT validation_status::text FROM planning.scenario WHERE id=%s', (sc,)) == 'draft'


def attempt(conn, statement, params):
    try:
        conn.execute(statement, params)
        conn.commit()
        return 'committed'
    except psycopg.Error as exc:
        code = exc.sqlstate
        conn.rollback()
        return code


def wait_for_block(observer, waiter, blocker, future):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        if blocker in scalar(observer, 'SELECT pg_blocking_pids(%s)', (waiter,)):
            return
        if future.done():
            raise AssertionError('Contender did not wait for the intended transaction')
        time.sleep(0.025)
    raise AssertionError('Expected real database lock was not observed')


def race(isolation, ids, approval_first):
    sc,bl = ids
    with connect(autocommit=True) as observer, connect() as a, connect() as b:
        # Establish both transaction snapshots before the first write.
        begin(a,isolation,sc)
        begin(b,isolation,sc)
        if approval_first:
            a.execute("UPDATE planning.scenario SET validation_status='validated' WHERE id=%s", (sc,))
            statement = 'UPDATE planning.budget_line SET amount=999 WHERE id=%s'
            params = (bl,)
        else:
            a.execute("UPDATE planning.budget_line SET validation_status='draft' WHERE id=%s", (bl,))
            statement = "UPDATE planning.scenario SET validation_status='validated' WHERE id=%s"
            params = (sc,)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(attempt,b,statement,params)
            try:
                wait_for_block(observer,b.info.backend_pid,a.info.backend_pid,future)
                a.commit()
            finally:
                # Release the blocker even if observing the wait fails.
                a.rollback()
            outcome = future.result(timeout=22)
        expected = 'PBL01' if isolation == 'READ COMMITTED' else '40001'
        if outcome != expected:
            raise AssertionError('Unexpected contention result: '+str(outcome))
        actual = observer.execute("SELECT s.validation_status::text,l.validation_status::text,l.amount FROM planning.scenario s JOIN planning.budget_line l ON (l.company_id,l.scenario_id)=(s.company_id,s.id) WHERE s.id=%s AND l.id=%s", (sc,bl)).fetchone()
        final_status = 'validated' if approval_first else 'draft'
        assert actual == (final_status,final_status,200), actual



def expect_rejection(conn, statement, params, expected):
    # A nested transaction is a savepoint. Only the expected SQLSTATE passes.
    try:
        with conn.transaction():
            conn.execute(statement, params)
    except psycopg.Error as exc:
        if exc.sqlstate != expected:
            raise AssertionError('Unexpected rejection: '+str(exc.sqlstate)) from exc
    else:
        raise AssertionError('Forbidden statement unexpectedly succeeded')


def budget_snapshot(conn, company):
    return (
        conn.execute('SELECT to_jsonb(s) FROM planning.scenario s WHERE company_id=%s ORDER BY id',(company,)).fetchall(),
        conn.execute('SELECT to_jsonb(b) FROM planning.budget_line b WHERE company_id=%s ORDER BY id',(company,)).fetchall(),
        scalar(conn,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND schema_name='planning'",(company,))
    )


def batch_atomicity():
    with connect() as conn:
        conn.execute("SET LOCAL statement_timeout='30s'")
        conn.execute("SET LOCAL lock_timeout='5s'")
        sc,bl=fixture(conn,'atomic')
        co=scalar(conn,'SELECT company_id FROM planning.scenario WHERE id=%s',(sc,))
        conn.execute("UPDATE planning.scenario SET validation_status='validated' WHERE id=%s",(sc,))
        rev=scalar(conn,"INSERT INTO planning.scenario(company_id,code,label,scenario_type,revision,start_date,end_date) SELECT company_id,code,'New draft','base',revision+1,start_date,end_date FROM planning.scenario WHERE id=%s RETURNING id",(sc,))
        rl=scalar(conn,"INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code) SELECT company_id,%s,period_id,account_id,project_id,cost_center_id,'budget',250,currency_code FROM planning.budget_line WHERE id=%s RETURNING id",(rev,bl))
        # Positive control: normal draft edits work before testing the rejection boundary.
        conn.execute('UPDATE planning.budget_line SET amount=275 WHERE id=%s',(rl,))
        assert scalar(conn,'SELECT amount FROM planning.budget_line WHERE id=%s',(rl,))==275
        before=budget_snapshot(conn,co)
        for statement,params in (
            ('UPDATE planning.budget_line SET amount=999 WHERE id IN (%s,%s)',(rl,bl)),
            ('DELETE FROM planning.budget_line WHERE id IN (%s,%s)',(rl,bl)),
            ("""INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code)
                SELECT b.company_id,v.scenario_id,b.period_id,b.account_id,b.project_id,b.cost_center_id,'forecast',25,b.currency_code
                FROM planning.budget_line b CROSS JOIN (VALUES (%s),(%s)) v(scenario_id) WHERE b.id=%s""",(rev,sc,bl)),
            ("UPDATE planning.scenario SET deleted_at=now() WHERE id IN (%s,%s)",(rev,sc)),
            ("INSERT INTO planning.scenario(company_id,code,label,scenario_type,revision,start_date,end_date,validation_status) SELECT company_id,code,'Direct validated','base',3,start_date,end_date,'validated' FROM planning.scenario WHERE id=%s",(sc,)),
        ):
            expect_rejection(conn,statement,params,'PBL01')
            assert budget_snapshot(conn,co)==before, 'Rejected statement changed rows or audit history'
        conn.execute("""INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code)
            SELECT company_id,%s,period_id,account_id,project_id,cost_center_id,'forecast',25,currency_code FROM planning.budget_line WHERE id=%s""",(rev,bl))
        assert scalar(conn,'SELECT count(*) FROM planning.budget_line WHERE scenario_id=%s',(rev,))==2
        assert scalar(conn,'SELECT amount FROM planning.budget_line WHERE id=%s',(bl,))==200
        print('PASS atomic budget batch rejection, no partial row/audit changes, independent draft revision',flush=True)
        return sc,bl


def direct_access_boundary(ids):
    # An actual unprivileged login, not a superuser using SET ROLE.
    # This proves the deny-by-default boundary only, not a usable service role.
    import secrets
    from psycopg import sql
    role='v5_budget_probe_'+secrets.token_hex(8)
    password=secrets.token_hex(24)
    sc,bl=ids
    with connect() as admin:
        admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(role),sql.Literal(password)))
        admin.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(DB),sql.Identifier(role)))
        admin.execute(sql.SQL('GRANT USAGE ON SCHEMA planning TO {}').format(sql.Identifier(role)))
        co=scalar(admin,'SELECT company_id FROM planning.scenario WHERE id=%s',(sc,))
        before=budget_snapshot(admin,co)
    with psycopg.connect(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=DB,user=role,password=password,connect_timeout=5) as conn:
        conn.execute("SET LOCAL statement_timeout='10s'")
        assert conn.execute('SELECT current_user,session_user').fetchone()==(role,role)
        assert scalar(conn,"SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication) FROM pg_roles WHERE rolname=current_user")
        for statement,params in (
            ('SELECT amount FROM planning.budget_line WHERE id=%s',(bl,)),
            ('UPDATE planning.budget_line SET amount=999 WHERE id=%s',(bl,)),
            ('DELETE FROM planning.budget_line WHERE id=%s',(bl,)),
            ("UPDATE planning.scenario SET validation_status='draft' WHERE id=%s",(sc,)),
            ('ALTER TABLE planning.budget_line DISABLE TRIGGER recipe_v5_lock_line',None),
        ):
            expect_rejection(conn,statement,params,'42501')
    with connect() as admin:
        assert budget_snapshot(admin,co)==before
    # The orchestrator deletes its own disposable cluster, including this login.
    print('PASS real non-owner login denied direct budget reads, writes and trigger alteration',flush=True)



def approval_service():
    """Exercise the restricted monthly budget service on the disposable cluster."""
    import secrets
    from psycopg import sql

    def actor(admin, org, co, roles):
        login='v5_approval_'+secrets.token_hex(8)
        password=secrets.token_hex(24)
        uid=scalar(admin,"INSERT INTO core.app_user(external_subject,email,display_name) VALUES (%s,%s,'Synthetic actor') RETURNING id",(login,login+'@example.invalid'))
        for role in roles:
            admin.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES (%s,%s,%s)',(org,uid,role))
            admin.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES (%s,%s,%s,%s)',(org,co,uid,role))
        admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
        admin.execute(sql.SQL('GRANT diavifin_v5_budget_recipe_operator TO {}').format(sql.Identifier(login)))
        admin.execute('INSERT INTO budget_v5_recipe.login_scope(login_name,user_id) VALUES (%s,%s)',(login,uid))
        return login,password,uid

    def session(a):
        return psycopg.connect(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=DB,
            user=a[0],password=a[1],connect_timeout=5)

    def preview(a):
        with session(a) as conn:
            return scalar(conn,'SELECT budget_v5_recipe.preview(%s,%s)',(co,sc))

    def action(a,name,p,expected=None,*,fingerprint=None,version=None):
        args=(co,sc,p['version'] if version is None else version,name,p['fingerprint'] if fingerprint is None else fingerprint)
        with session(a) as conn:
            conn.execute("SET LOCAL statement_timeout='15s'")
            # User-controlled actor settings must never decide audit identity.
            conn.execute("SELECT set_config('app.user_id',%s,true)",(str(director[2]),))
            if expected:
                expect_rejection(conn,'SELECT budget_v5_recipe.transition(%s,%s,%s,%s,%s)',args,expected)
                return
            return scalar(conn,'SELECT budget_v5_recipe.transition(%s,%s,%s,%s,%s)',args)

    def receipt(a,cycle):
        with session(a) as conn:
            return scalar(conn,'SELECT budget_v5_recipe.receipt(%s,%s,%s)',(co,sc,cycle))

    with connect() as admin:
        admin.execute((ROOT/'database/RC_V5_normalized_budget_approval_PROTOTYPE.sql').read_text(encoding='utf-8'))
        sc,bl=fixture(admin,'approval')
        # A complete one-month scope, with all lines in draft.
        admin.execute("UPDATE planning.scenario SET end_date='2028-01-31' WHERE id=%s",(sc,))
        admin.execute("UPDATE planning.budget_line SET validation_status='draft' WHERE id=%s",(bl,))
        co,org=admin.execute('SELECT c.id,c.organization_id FROM core.company c JOIN planning.scenario s ON s.company_id=c.id WHERE s.id=%s',(sc,)).fetchone()
        ac=scalar(admin,'SELECT account_id FROM planning.budget_line WHERE id=%s',(bl,))
        other_sc,_=fixture(admin,'approval-other')
        other_co,other_org=admin.execute('SELECT c.id,c.organization_id FROM core.company c JOIN planning.scenario s ON s.company_id=c.id WHERE s.id=%s',(other_sc,)).fetchone()
        analyst=actor(admin,org,co,('analyst','reviewer'))
        reviewer=actor(admin,org,co,('reviewer','director'))
        director=actor(admin,org,co,('director',))
        outsider=actor(admin,other_org,other_co,('director',))
    first=preview(analyst)
    assert first['status']=='draft' and first['line_count']==1
    # Another company cannot inspect or operate on this scenario.
    with session(outsider) as conn:
        conn.execute("SET LOCAL statement_timeout='15s'")
        expect_rejection(conn,'SELECT budget_v5_recipe.preview(%s,%s)',(co,sc),'42501')
        expect_rejection(conn,'SELECT budget_v5_recipe.receipt(%s,%s,%s)',(co,sc,1),'42501')
    action(outsider,'approve',first,'42501')
    action(director,'submit',first,'42501')
    action(analyst,'submit',first,'PBA01',fingerprint='0'*64)
    action(analyst,'submit',first,'PBA01',version=first['version']+1)
    sub=action(analyst,'submit',first)
    assert sub['status']=='submitted' and sub['cycle_state']=='submitted' and sub['cycle']==1
    p=preview(analyst)
    assert p['fingerprint']==first['fingerprint']
    action(analyst,'review',p,'42501') # analyst holds both roles, but cannot review own work
    action(director,'approve',p,'PBA01')
    reviewed=action(reviewer,'review',p)
    assert reviewed['cycle_state']=='reviewed' and reviewed['status']=='submitted'
    p=preview(director)
    action(reviewer,'approve',p,'42501') # reviewer also holds director role
    # Privileged fixture changes reference after control. Must be detected, not approved.
    with connect() as admin:
        admin.execute("UPDATE accounting.account SET name='Changed synthetic reference' WHERE id=%s",(ac,))
    changed=preview(director)
    assert changed['fingerprint']!=first['fingerprint'] and changed['submitted_fingerprint']==first['fingerprint']
    action(director,'approve',p,'PBA01')
    returned=action(director,'return',changed,fingerprint=changed['submitted_fingerprint'])
    assert returned['status']=='draft' and returned['cycle_state']=='returned'
    historical=receipt(analyst,1)
    assert historical['state']=='returned' and historical['fingerprint']==first['fingerprint']
    assert [x['action'] for x in historical['events']]==['submit','review','return']
    # Resubmit and verify that approval proof covers new reference and a new cycle.
    second=preview(analyst)
    sub2=action(analyst,'submit',second)
    assert sub2['cycle']==2
    action(reviewer,'review',preview(reviewer))
    p2=preview(director)
    # Revocation in the actual member directory stops a still-authenticated login.
    with connect() as admin:
        admin.execute("UPDATE core.organization_member SET active=false WHERE organization_id=%s AND user_id=%s AND role_code='director'",(org,director[2]))
    action(director,'approve',p2,'42501')
    with connect() as admin:
        admin.execute("UPDATE core.organization_member SET active=true WHERE organization_id=%s AND user_id=%s AND role_code='director'",(org,director[2]))
    approved=action(director,'approve',preview(director))
    assert approved['status']=='validated' and approved['cycle_state']=='approved'
    proof=receipt(analyst,2)
    assert proof['fingerprint']==second['fingerprint']
    assert [x['actor_id'] for x in proof['events']]==[str(a[2]) for a in (analyst,reviewer,director)]
    assert [x['action'] for x in proof['events']]==['submit','review','approve']
    assert receipt(analyst,1)==historical
    # No direct permission on receipts, scope mapping, business rows or helper functions.
    with session(analyst) as conn:
        conn.execute("SET LOCAL statement_timeout='15s'")
        for stmt,params in (
            ('SELECT * FROM budget_v5_recipe.cycle',None),
            ('DELETE FROM budget_v5_recipe.event',None),
            ('SELECT * FROM budget_v5_recipe.login_scope',None),
            ('SELECT budget_v5_recipe.material(%s,%s)',(co,sc)),
            ('UPDATE planning.budget_line SET amount=999 WHERE id=%s',(bl,)),
        ):
            expect_rejection(conn,stmt,params,'42501')
    with connect() as admin:
        before=budget_snapshot(admin,co)
        assert admin.execute('SELECT s.validation_status::text,b.validation_status::text,b.amount FROM planning.scenario s JOIN planning.budget_line b ON (b.company_id,b.scenario_id)=(s.company_id,s.id) WHERE s.id=%s AND b.id=%s',(sc,bl)).fetchone()==('validated','validated',200)
        expect_rejection(admin,'UPDATE planning.budget_line SET amount=999 WHERE id=%s',(bl,),'PBL01')
        assert budget_snapshot(admin,co)==before
        # The audit trigger attributes approval to the real director despite spoofed GUC.
        assert scalar(admin,"SELECT count(*) FROM audit.change_log WHERE company_id=%s AND schema_name='planning' AND table_name='scenario' AND record_id=%s AND new_data->>'validation_status'='validated' AND actor_id=%s",(co,sc,director[2]))>=1
        admin.execute("UPDATE accounting.account SET name='Post-approval reference change' WHERE id=%s",(ac,))
    assert receipt(analyst,2)==proof
    action(director,'approve',p2,'PBA01')
    print('PASS budget approval SQL: distinct actors, stale reference rejection, return and resubmit, revoked access, immutable budget and historical receipt',flush=True)



def approval_http_service():
    """Real disposable PostgreSQL connections behind isolated ASGI test routes."""
    import secrets
    from psycopg import sql
    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient
    from backend import normalized_budget_api_recipe as api

    def actor(admin, org, co, roles):
        login='v5_approval_'+secrets.token_hex(8)
        password=secrets.token_hex(24)
        uid=scalar(admin,"INSERT INTO core.app_user(external_subject,email,display_name) VALUES (%s,%s,'Synthetic actor') RETURNING id",(login,login+'@example.invalid'))
        for role in roles:
            admin.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES (%s,%s,%s)',(org,uid,role))
            admin.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES (%s,%s,%s,%s)',(org,co,uid,role))
        admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
        admin.execute(sql.SQL('GRANT diavifin_v5_budget_recipe_operator TO {}').format(sql.Identifier(login)))
        admin.execute('INSERT INTO budget_v5_recipe.login_scope(login_name,user_id) VALUES (%s,%s)',(login,uid))
        return login,password,uid

    with connect() as admin:
        sc,bl=fixture(admin,'approval-http')
        admin.execute("UPDATE planning.scenario SET end_date='2028-01-31' WHERE id=%s",(sc,))
        admin.execute("UPDATE planning.budget_line SET validation_status='draft' WHERE id=%s",(bl,))
        co,org=admin.execute('SELECT c.id,c.organization_id FROM core.company c JOIN planning.scenario s ON s.company_id=c.id WHERE s.id=%s',(sc,)).fetchone()
        ac=scalar(admin,'SELECT account_id FROM planning.budget_line WHERE id=%s',(bl,))
        other_sc,_=fixture(admin,'approval-http-other')
        other_co,other_org=admin.execute('SELECT c.id,c.organization_id FROM core.company c JOIN planning.scenario s ON s.company_id=c.id WHERE s.id=%s',(other_sc,)).fetchone()
        actors={'analyst':actor(admin,org,co,('analyst','reviewer')),
                'reviewer':actor(admin,org,co,('reviewer','director')),
                'director':actor(admin,org,co,('director',)),
                'outside':actor(admin,other_org,other_co,('director',))}
    subjects={secrets.token_hex(16):name for name in actors}
    headers={name:{'x-recipe-auth':token,'x-recipe-csrf':'synthetic-only'} for token,name in subjects.items()}
    selection={'company_id':co,'scenario_id':sc}
    def authenticate(x_recipe_auth:str=Header(default='')):
        if x_recipe_auth not in subjects:
            raise HTTPException(401,'Authentication required')
        return subjects[x_recipe_auth]
    def guard(x_recipe_csrf:str=Header(default='')):
        if x_recipe_csrf!='synthetic-only':
            raise HTTPException(403,'Request forbidden')
    def bind(user,company_id,scenario_id):
        expected=(other_co,other_sc) if user=='outside' else (co,sc)
        if (company_id,scenario_id)!=expected:
            return None
        login,pw,_=actors[user]
        return api.Binding(company_id,scenario_id,login,pw,int(os.environ['PGPORT']))
    app=FastAPI()
    app.include_router(api.create_router(authenticate=authenticate,write_guard=guard,resolve_binding=bind))
    with TestClient(app) as client:
        def call(name,kind,body,expected=200):
            r=client.post('/api/recipe/normalized-budget/'+kind,json=body,headers=headers[name])
            assert r.status_code==expected,(kind,r.status_code)
            for login,pw,_ in actors.values():
                assert pw not in r.text and login not in r.text
            if expected==200:
                assert r.headers.get('Cache-Control')=='no-store'
                result=r.json()
                assert result['recipe_only'] is True and result['company_id']==co and result['scenario_id']==sc
                assert result['result']['production_authorized'] is False
                return result['result']
        def preview(name):
            return call(name,'preview',selection)
        def transition(name,action,p,expected=200,fingerprint=None):
            return call(name,'transition',{**selection,'version':p['version'],'action':action,
                         'fingerprint':p['fingerprint'] if fingerprint is None else fingerprint},expected)
        assert client.post('/api/recipe/normalized-budget/preview',json=selection,headers={'x-recipe-csrf':'synthetic-only'}).status_code==401
        assert client.post('/api/recipe/normalized-budget/preview',json=selection,headers={'x-recipe-auth':headers['analyst']['x-recipe-auth']}).status_code==403
        call('outside','preview',selection,403)
        call('analyst','preview',{**selection,'role':'director'},422)
        p=preview('analyst')
        assert p['status']=='draft' and p['line_count']==1
        dossier=p['dossier']
        assert dossier['coverage_certified'] is False and dossier['currency_code']=='MAD'
        assert [(x['account_code'],x['period'],x['amount']) for x in dossier['lines']]==[('6111000000','2028-01-01','200.00')]
        transition('director','submit',p,403)
        transition('analyst','submit',p,409,'0'*64)
        transition('analyst','submit',p)
        p=preview('analyst')
        transition('analyst','review',p,403)
        transition('director','approve',p,409)
        transition('reviewer','review',p)
        p=preview('director')
        transition('reviewer','approve',p,403)
        with connect() as admin:
            admin.execute("UPDATE accounting.account SET name='HTTP changed reference' WHERE id=%s",(ac,))
        changed=preview('director')
        transition('director','approve',p,409)
        transition('director','return',changed,fingerprint=changed['submitted_fingerprint'])
        history=call('analyst','receipt',{**selection,'cycle':1})
        assert history['state']=='returned'
        assert history['dossier']==dossier
        assert changed['dossier']['lines'][0]['account_name']=='HTTP changed reference'
        assert [x['action'] for x in history['events']]==['submit','review','return']
        transition('analyst','submit',preview('analyst'))
        transition('reviewer','review',preview('reviewer'))
        p=preview('director')
        with connect() as admin:
            admin.execute("UPDATE core.organization_member SET active=false WHERE organization_id=%s AND user_id=%s AND role_code='director'",(org,actors['director'][2]))
        transition('director','approve',p,403)
        with connect() as admin:
            admin.execute("UPDATE core.organization_member SET active=true WHERE organization_id=%s AND user_id=%s AND role_code='director'",(org,actors['director'][2]))
        assert transition('director','approve',preview('director'))['status']=='validated'
        proof=call('analyst','receipt',{**selection,'cycle':2})
        assert proof['state']=='approved' and proof['fingerprint']==p['fingerprint']
        assert proof['dossier']==p['dossier'] and proof['dossier']!=history['dossier']
        assert [x['actor_id'] for x in proof['events']]==[str(actors[x][2]) for x in ('analyst','reviewer','director')]
        assert call('analyst','receipt',{**selection,'cycle':1})==history
        transition('director','approve',p,409)
        with connect() as admin:
            assert admin.execute('SELECT s.validation_status::text,b.validation_status::text,b.amount FROM planning.scenario s JOIN planning.budget_line b ON (b.company_id,b.scenario_id)=(s.company_id,s.id) WHERE s.id=%s AND b.id=%s',(sc,bl)).fetchone()==('validated','validated',200)
            admin.execute("UPDATE accounting.account SET name='HTTP later reference' WHERE id=%s",(ac,))
        assert call('analyst','receipt',{**selection,'cycle':2})==proof
    print('PASS FastAPI normalized budget: real separate SQL logins, denied scope, stale reference, revocation, approval and durable receipt',flush=True)



def draft_import_service():
    """Import 528 + 132 synthetic monthly lines with the actual recipe logins."""
    import secrets
    from calendar import monthrange
    from decimal import Decimal
    from psycopg import sql
    from psycopg.types.json import Jsonb
    def actor(admin, org, co, roles):
        login='v5_approval_'+secrets.token_hex(8)
        password=secrets.token_hex(24)
        uid=scalar(admin,"INSERT INTO core.app_user(external_subject,email,display_name) VALUES (%s,%s,'Synthetic actor') RETURNING id",(login,login+'@example.invalid'))
        for role in roles:
            admin.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES (%s,%s,%s)',(org,uid,role))
            admin.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES (%s,%s,%s,%s)',(org,co,uid,role))
        admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
        admin.execute(sql.SQL('GRANT diavifin_v5_budget_recipe_operator TO {}').format(sql.Identifier(login)))
        admin.execute('INSERT INTO budget_v5_recipe.login_scope(login_name,user_id) VALUES (%s,%s)',(login,uid))
        return login,password,uid

    with connect() as admin:
        sc,bl=fixture(admin,'draft-import')
        co,org=admin.execute('SELECT c.id,c.organization_id FROM core.company c JOIN planning.scenario s ON s.company_id=c.id WHERE s.id=%s',(sc,)).fetchone()
        fy=scalar(admin,'SELECT id FROM core.fiscal_year WHERE company_id=%s',(co,))
        admin.execute('DELETE FROM planning.budget_line WHERE id=%s',(bl,))
        for month in range(2,13):
            admin.execute("INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES (%s,%s,%s,'month',%s,%s)",
                          (co,fy,f'M{month:02d}',f'2028-{month:02d}-01',f'2028-{month:02d}-{monthrange(2028,month)[1]:02d}'))
        for i in range(1,44):
            admin.execute("INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES (%s,%s,%s,'6','expense')",
                          (co,str(6111000000+i),f'Synthetic account {i}'))
        forecast=None  # The analyst must create this scenario using the new route.
        other_sc,_=fixture(admin,'draft-import-other')
        other_co,other_org=admin.execute('SELECT c.id,c.organization_id FROM core.company c JOIN planning.scenario s ON s.company_id=c.id WHERE s.id=%s',(other_sc,)).fetchone()
        admin.execute("INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES (%s,'6111999999','Other company only','6','expense')",(other_co,))
        analyst=actor(admin,org,co,('analyst',))
        another_analyst=actor(admin,org,co,('analyst',))
        reviewer=actor(admin,org,co,('reviewer',))
        director=actor(admin,org,co,('director',))
        outsider=actor(admin,other_org,other_co,('analyst',))
    def session(a):
        return psycopg.connect(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=DB,user=a[0],password=a[1],connect_timeout=5)
    def version(sid):
        with connect() as admin:
            return scalar(admin,'SELECT row_version FROM planning.scenario WHERE id=%s',(sid,))
    def batch(a,sid,ver,rows,expected=None):
        with session(a) as conn:
            conn.execute("SET LOCAL statement_timeout='60s'")
            stmt='SELECT budget_v5_recipe.append_draft(%s,%s,%s,%s)'
            args=(co,sid,ver,Jsonb(rows))
            if expected:
                expect_rejection(conn,stmt,args,expected)
                return
            return scalar(conn,stmt,args)
    def preview(a,sid):
        with session(a) as conn:
            return scalar(conn,'SELECT budget_v5_recipe.preview(%s,%s)',(co,sid))
    def decision(a,sid,act,p):
        with session(a) as conn:
            conn.execute("SET LOCAL statement_timeout='60s'")
            return scalar(conn,'SELECT budget_v5_recipe.transition(%s,%s,%s,%s,%s)',(co,sid,p['version'],act,p['fingerprint']))
    def rows(months,kind):
        return [{'period':f'2028-{month:02d}-01','account_code':str(6111000000+i),
                 'project_code':'P','cost_center_code':'CC','plan_type':kind,
                 'amount':('0.00' if i==0 else '-5.25' if i==1 else f'{100+i}.12'),'justification':None}
                for month in months for i in range(44)]
    def snap():
        with connect() as admin:
            return budget_snapshot(admin,co)
    # Build a real synthetic XLSX and use the exact same HTTP adapter as the
    # JSON import, with individual PostgreSQL logins. No real data or host auth.
    from io import BytesIO
    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient
    from openpyxl import Workbook
    from backend import normalized_budget_api_recipe as api, budget_excel_recipe as excel
    named={'analyst':analyst,'another_analyst':another_analyst,'reviewer':reviewer,'director':director}
    token_by_name={name:secrets.token_hex(16) for name in named}
    name_by_token={token:name for name,token in token_by_name.items()}
    def auth(x_recipe_auth:str=Header(default='')):
        if x_recipe_auth not in name_by_token:raise HTTPException(401,'Authentication required')
        return name_by_token[x_recipe_auth]
    def guard(x_recipe_csrf:str=Header(default='')):
        if x_recipe_csrf!='synthetic-only':raise HTTPException(403,'Request forbidden')
    revision_id=None
    def resolve(name,company_id,scenario_id):
        if company_id!=co or scenario_id not in (sc,forecast,revision_id):return None
        login,pw,_=named[name]
        return api.Binding(co,scenario_id,login,pw,int(os.environ['PGPORT']))
    def resolve_create(name,company_id):
        if company_id!=co:return None
        login,pw,_=named[name]
        return api.Binding(co,None,login,pw,int(os.environ['PGPORT']))
    app=FastAPI();app.include_router(api.create_router(authenticate=auth,write_guard=guard,resolve_binding=resolve,
                                                        resolve_creation_binding=resolve_create))
    creation={'company_id':co,'code':'F','label':'Forecast','scenario_type':'base',
              'start_date':'2028-10-01','end_date':'2028-12-31'}
    def create(name,payload,expected=200):
        endpoint='create-idempotent' if 'request_key' in payload else 'create'
        with TestClient(app) as client:
            response=client.post('/api/recipe/normalized-budget/'+endpoint,json=payload,
                        headers={'x-recipe-auth':token_by_name[name],'x-recipe-csrf':'synthetic-only'})
            assert response.status_code==expected,(expected,response.status_code)
            if expected==200:
                assert response.headers.get('Cache-Control')=='no-store'
                return response.json()['result']
    before=snap()
    create('reviewer',creation,403)
    create('director',creation,403)
    create('analyst',{**creation,'company_id':other_co},403)
    create('analyst',{**creation,'end_date':'2029-01-31'},422)
    create('analyst',{**creation,'start_date':'2028-10-02'},422)
    assert snap()==before
    from datetime import date
    with session(outsider) as conn:
        # Own company but no February calendar row in this separate fixture.
        expect_rejection(conn,'SELECT budget_v5_recipe.create_scenario(%s,%s,%s,%s,%s,%s)',
                         (other_co,'F','Forecast','base',date(2028,1,1),date(2028,2,29)),'23514')
        expect_rejection(conn,'SELECT budget_v5_recipe.create_scenario(%s,%s,%s,%s,%s,%s)',
                         (co,'F','Forecast','base',date(2028,10,1),date(2028,12,31)),'42501')
    # Keep the older route compatible; its result must not carry a receipt flag.
    legacy=create('analyst',{**creation,'code':'LEGACY'})
    assert legacy['line_count']==0 and 'replayed' not in legacy
    creation_key=secrets.token_hex(16)
    request={**creation,'request_key':creation_key}
    before=snap()
    create('analyst',{**request,'end_date':'2029-01-31'},422)
    create('reviewer',request,403)
    assert snap()==before
    created=create('analyst',request);forecast=int(created['scenario_id'])
    assert created['replayed'] is False
    before=snap()
    assert create('analyst',request)=={**created,'replayed':True}
    create('analyst',{**request,'label':'Other label'},409)
    create('another_analyst',request,403)
    create('analyst',{**request,'request_key':secrets.token_hex(16)},409)
    assert snap()==before
    with session(analyst) as conn:
        expect_rejection(conn,'SELECT * FROM budget_v5_recipe.creation_receipt',None,'42501')
    with connect() as admin:
        assert scalar(admin,'SELECT count(*) FROM budget_v5_recipe.creation_receipt WHERE company_id=%s',(co,))==1
    assert created['revision']==1 and created['status']=='draft' and created['line_count']==0
    assert created['version']==version(forecast)
    with session(analyst) as conn:
        expect_rejection(conn,'SELECT budget_v5_recipe.preview(%s,%s)',(co,forecast),'23514')
    with connect() as admin:
        assert scalar(admin,'SELECT created_by FROM planning.scenario WHERE id=%s',(forecast,))==analyst[2]
        assert scalar(admin,'SELECT count(*) FROM planning.budget_line WHERE scenario_id=%s',(forecast,))==0
    before=snap()
    create('analyst',creation,409)
    create('analyst',{**creation,'code':'B'},409)
    assert snap()==before
    def workbook_body(sid,ver,items):
        wb=Workbook();ws=wb.active;ws.title=excel.SHEET;ws.append(excel.HEADERS)
        for item in items:ws.append([item[k] for k in excel.HEADERS])
        raw=BytesIO();wb.save(raw);wb.close()
        body=excel.prepare(raw.getvalue(),co,sid,ver)
        assert body['rows']==items
        return body
    def http_batch(name,sid,ver,items,expected=200,request_key=None):
        body=workbook_body(sid,ver,items)
        endpoint='append' if request_key is None else 'append-idempotent'
        if request_key is not None:body['request_key']=request_key
        with TestClient(app) as client:
            r=client.post('/api/recipe/normalized-budget/'+endpoint,json=body,
                          headers={'x-recipe-auth':token_by_name[name],'x-recipe-csrf':'synthetic-only'})
            assert r.status_code==expected,(expected,r.status_code)
            for login,pw,_ in named.values():assert pw not in r.text and login not in r.text
            if expected==200:
                assert r.headers.get('Cache-Control')=='no-store'
                data=r.json();assert data['recipe_only'] is True and data['company_id']==co and data['scenario_id']==sid
                assert data['result']['production_authorized'] is False
                return data['result']

    # Exact workbook bytes, rather than a client-supplied digest.
    import json
    from hashlib import sha256
    def raw_workbook(items,operation='append',title='Synthetic workbook'):
        wb=Workbook();wb.properties.title=title;ws=wb.active
        headers=excel.HEADERS if operation=='append' else excel.ADJUSTMENT_HEADERS
        ws.title=excel.SHEET if operation=='append' else excel.ADJUSTMENT_SHEET
        ws.append(headers)
        for item in items:ws.append([item[k] for k in headers])
        raw=BytesIO();wb.save(raw);wb.close();return raw.getvalue()
    def workbook_request(name,selection,raw,expected=200):
        with TestClient(app) as client:
            response=client.post('/api/recipe/normalized-budget/workbook',content=raw,
                headers={'x-recipe-auth':token_by_name[name],'x-recipe-csrf':'synthetic-only',
                         'content-type':'application/octet-stream','X-DIAVIFIN-Workbook':json.dumps(selection)})
            assert response.status_code==expected,(expected,response.status_code)
            if expected==200:
                assert response.headers['Cache-Control']=='no-store'
                return response.json()['result']
    def workbook_evidence(raw,operation):
        return {'sha256':sha256(raw).hexdigest(),'bytes':len(raw),'operation':operation,
                'format':'xlsx','storage_verified':False}
    def workbook_count():
        with connect() as admin:
            return scalar(admin,'SELECT count(*) FROM budget_v5_recipe.workbook_receipt WHERE company_id=%s',(co,))

    all_rows=rows(range(1,13),'budget')
    ver=version(sc)
    before=snap()
    for a,payload,expected in (
        (reviewer,all_rows[:1],'42501'),
        (outsider,all_rows[:1],'42501'),
        (analyst,[all_rows[0],{**all_rows[1],'amount':100.12}],'22023'),
        (analyst,[all_rows[0],{**all_rows[1],'account_code':'6111999999'}],'23514'),
        (analyst,[all_rows[0],{**all_rows[1],'period':'2029-01-01'}],'23514'),
        (analyst,[all_rows[0],{**all_rows[1],'project_code':'MISSING'}],'23514'),
        (analyst,[all_rows[0],all_rows[0]],'PBA01'),
    ):
        batch(a,sc,ver,payload,expected)
        assert snap()==before
    http_batch('reviewer',sc,ver,all_rows[:1],403)
    assert snap()==before
    key=secrets.token_hex(16)
    http_batch('analyst',sc,ver,[all_rows[0],{**all_rows[1],'project_code':'MISSING'}],422,request_key=key)
    assert snap()==before
    source=raw_workbook(all_rows)
    selection=dict(company_id=co,scenario_id=sc,version=ver,operation='append',request_key=key)
    workbook_request('reviewer',selection,source,403)
    workbook_request('analyst',{**selection,'company_id':other_co},source,403)
    bad_source=raw_workbook([all_rows[0],{**all_rows[1],'project_code':'MISSING'}])
    workbook_request('analyst',selection,bad_source,422)
    assert snap()==before and workbook_count()==0
    imported=workbook_request('analyst',selection,source)
    assert imported['workbook']==workbook_evidence(source,'append')
    done={k:v for k,v in imported.items() if k!='workbook'}
    assert done['replayed'] is False and workbook_count()==1
    before=snap()
    assert workbook_request('analyst',selection,source)=={**imported,'replayed':True}
    workbook_request('analyst',selection,raw_workbook(all_rows,title='Different source bytes'),409)
    workbook_request('another_analyst',selection,source,403)
    assert snap()==before and workbook_count()==1
    before=snap()
    assert http_batch('analyst',sc,ver,all_rows,request_key=key)=={**done,'replayed':True}
    http_batch('analyst',sc,ver,[{**all_rows[0],'amount':'1.00'}],409,request_key=key)
    http_batch('reviewer',sc,ver,all_rows,403,request_key=key)
    http_batch('analyst',sc,ver,all_rows,409,request_key=secrets.token_hex(16))
    assert snap()==before
    p=preview(analyst,sc)
    assert done['inserted_count']==done['line_count']==p['line_count']==528
    assert done['fingerprint']==p['fingerprint'] and done['version']==p['version']
    assert sum(Decimal(x['amount']) for x in p['dossier']['lines'])==sum(Decimal(x['amount']) for x in all_rows)
    before=snap()
    batch(analyst,sc,ver,all_rows[:1],'PBA01')
    batch(analyst,sc,p['version'],all_rows[:1],'PBA01')
    assert snap()==before
    frows=rows(range(10,13),'forecast')
    # Two real sessions, same batch key: the second transaction waits for the
    # company guard and then returns the first receipt, not another insert.
    fv=version(forecast);fk=secrets.token_hex(16)
    query='SELECT budget_v5_recipe.append_idempotent(%s,%s,%s,%s,%s)'
    args=(co,forecast,fv,Jsonb(frows),fk)
    with connect(autocommit=True) as observer, session(analyst) as first, session(analyst) as second:
        first.execute("SET LOCAL statement_timeout='60s'")
        second.execute("SET LOCAL statement_timeout='60s'")
        donef=scalar(first,query,args)
        assert donef['replayed'] is False
        def retry():
            value=scalar(second,query,args);second.commit();return value
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(retry)
            try:
                wait_for_block(observer,second.info.backend_pid,first.info.backend_pid,future)
                first.commit()
            finally:
                first.rollback()
            assert future.result(timeout=22)=={**donef,'replayed':True}
    # A legacy JSON receipt cannot be retroactively given a workbook source.
    before=snap()
    workbook_request('analyst',dict(company_id=co,scenario_id=forecast,version=fv,
        operation='append',request_key=fk),raw_workbook(frows),409)
    assert snap()==before and workbook_count()==1
    pf=preview(analyst,forecast)
    # Creation replay remains historical after later imports.
    before=snap()
    assert create('analyst',request)=={**created,'replayed':True}
    assert snap()==before
    assert donef['inserted_count']==donef['line_count']==pf['line_count']==132
    assert sum(Decimal(x['amount']) for x in pf['dossier']['lines'])==sum(Decimal(x['amount']) for x in frows)
    decision(analyst,sc,'submit',p)
    decision(reviewer,sc,'review',preview(reviewer,sc))
    assert decision(director,sc,'approve',preview(director,sc))['status']=='validated'
    before=snap()
    http_batch('analyst',sc,version(sc),all_rows[:1],409)
    assert http_batch('analyst',sc,ver,all_rows,request_key=key)=={**done,'replayed':True}
    assert snap()==before
    with session(analyst) as conn:
        expect_rejection(conn,'SELECT * FROM budget_v5_recipe.import_receipt',None,'42501')
    with connect() as admin:
        assert scalar(admin,'SELECT count(*) FROM budget_v5_recipe.import_receipt WHERE company_id=%s',(co,))==2
    with connect() as admin:
        assert scalar(admin,"SELECT count(*) FROM planning.budget_line WHERE company_id=%s AND source_type='import' AND created_by=%s AND deleted_at IS NULL",(co,analyst[2]))==660
        assert scalar(admin,"SELECT count(*) FROM planning.budget_line WHERE (company_id,scenario_id)=(%s,%s) AND validation_status='draft' AND deleted_at IS NULL",(co,forecast))==132
    # The approved original and its audit proof must be unchanged by the copy.
    def original():
        with connect() as admin:
            return (scalar(admin,'SELECT to_jsonb(s) FROM planning.scenario s WHERE id=%s',(sc,)),
                    admin.execute('SELECT to_jsonb(b) FROM planning.budget_line b WHERE scenario_id=%s ORDER BY id',(sc,)).fetchall(),
                    admin.execute('SELECT to_jsonb(c) FROM budget_v5_recipe.cycle c WHERE scenario_id=%s ORDER BY cycle_no',(sc,)).fetchall(),
                    admin.execute('SELECT to_jsonb(e) FROM budget_v5_recipe.event e WHERE scenario_id=%s ORDER BY cycle_no,action',(sc,)).fetchall())
    old=original();ap=preview(analyst,sc)
    revision_request={'company_id':co,'scenario_id':sc,'version':ap['version'],'cycle':ap['cycle'],
                      'fingerprint':ap['submitted_fingerprint'],'label':'Budget revised','request_key':secrets.token_hex(16)}
    def revise(name,body,expected=200):
        with TestClient(app) as client:
            response=client.post('/api/recipe/normalized-budget/revise',json=body,
                       headers={'x-recipe-auth':token_by_name[name],'x-recipe-csrf':'synthetic-only'})
            assert response.status_code==expected,(expected,response.status_code)
            if expected==200:
                assert response.json()['scenario_id']==sc and response.headers['Cache-Control']=='no-store'
                return response.json()['result']
    before=snap()
    revise('reviewer',revision_request,403)
    revise('director',revision_request,403)
    revise('analyst',{**revision_request,'company_id':other_co},403)
    revise('analyst',{**revision_request,'version':ap['version']-1},409)
    revise('analyst',{**revision_request,'fingerprint':'0'*64},409)
    revise('analyst',{**revision_request,'scenario_id':forecast,'version':version(forecast)},409)
    assert snap()==before and original()==old
    rev=revise('analyst',revision_request);revision_id=int(rev['scenario_id'])
    assert rev['replayed'] is False and rev['revision']==2 and rev['source_revision']==1 and rev['line_count']==528
    assert revision_id not in (sc,forecast) and rev['status']=='draft' and rev['source_fingerprint']==ap['submitted_fingerprint']
    new=preview(analyst,revision_id)
    assert new['fingerprint']==rev['fingerprint'] and new['version']==rev['version'] and new['cycle'] is None
    assert new['dossier']['revision']==2 and new['dossier']['code']==ap['dossier']['code']
    def financial_lines(dossier):
        return sorted(tuple(str(line[k]) for k in ('period','account_code','project_code','cost_center_code','plan_type','amount','justification'))
                      for line in dossier['lines'])
    assert financial_lines(new['dossier'])==financial_lines(ap['dossier'])
    assert {l['line_id'] for l in new['dossier']['lines']}.isdisjoint(l['line_id'] for l in ap['dossier']['lines'])
    assert original()==old
    before=snap()
    assert revise('analyst',revision_request)=={**rev,'replayed':True}
    revise('another_analyst',revision_request,403)
    revise('analyst',{**revision_request,'label':'Other revision'},409)
    revise('analyst',{**revision_request,'request_key':secrets.token_hex(16)},409)
    assert snap()==before and original()==old
    with session(analyst) as conn:
        expect_rejection(conn,'SELECT * FROM budget_v5_recipe.revision_receipt',None,'42501')
    with connect() as admin:
        assert scalar(admin,'SELECT count(*) FROM budget_v5_recipe.revision_receipt WHERE company_id=%s',(co,))==1
    # Adjust the independent draft, never the approved original.
    first,second=new['dossier']['lines'][:2]
    items=[{'line_id':first['line_id'],'amount':'125.50' if first['amount']!='125.50' else '126.50','reason':'Revised estimate'},
           {'line_id':second['line_id'],'amount':'0.00' if second['amount']!='0.00' else '-1.25','reason':'Corrected allocation'}]
    adjustment={'company_id':co,'scenario_id':revision_id,'version':new['version'],
                'fingerprint':new['fingerprint'],'rows':items,'request_key':secrets.token_hex(16)}
    def adjust(name,body,expected=200):
        with TestClient(app) as client:
            response=client.post('/api/recipe/normalized-budget/adjust',json=body,
                       headers={'x-recipe-auth':token_by_name[name],'x-recipe-csrf':'synthetic-only'})
            assert response.status_code==expected,(expected,response.status_code)
            if expected==200:return response.json()['result']
    before=snap()
    adjust('reviewer',adjustment,403)
    adjust('director',adjustment,403)
    adjust('analyst',{**adjustment,'company_id':other_co},403)
    adjust('analyst',{**adjustment,'version':new['version']-1},409)
    adjust('analyst',{**adjustment,'fingerprint':'0'*64},409)
    adjust('analyst',{**adjustment,'rows':[items[0],items[0]]},422)
    adjust('analyst',{**adjustment,'rows':[items[0],{**items[1],'line_id':ap['dossier']['lines'][0]['line_id']}]},422)
    assert snap()==before and original()==old
    adjust_selection={k:v for k,v in adjustment.items() if k!='rows'}
    adjust_selection['operation']='adjust'
    adjust_source=raw_workbook(items,'adjust')
    bad_adjust=raw_workbook([items[0],{**items[1],'line_id':ap['dossier']['lines'][0]['line_id']}],'adjust')
    workbook_request('analyst',adjust_selection,bad_adjust,422)
    assert snap()==before and workbook_count()==1
    adjusted_workbook=workbook_request('analyst',adjust_selection,adjust_source)
    assert adjusted_workbook['workbook']==workbook_evidence(adjust_source,'adjust')
    adjusted={k:v for k,v in adjusted_workbook.items() if k!='workbook'}
    assert workbook_count()==2
    before=snap()
    assert workbook_request('analyst',adjust_selection,adjust_source)=={**adjusted_workbook,'replayed':True}
    workbook_request('analyst',adjust_selection,raw_workbook(items,'adjust','Alternative bytes'),409)
    assert snap()==before and workbook_count()==2
    assert adjusted['updated_count']==2 and adjusted['line_count']==528 and adjusted['replayed'] is False
    current=preview(analyst,revision_id)
    assert current['fingerprint']==adjusted['fingerprint'] and current['version']==adjusted['version']
    expected={r['line_id']:{**r} for r in new['dossier']['lines']}
    for item in items:expected[item['line_id']]['amount']=item['amount']
    assert {r['line_id']:r for r in current['dossier']['lines']}==expected and original()==old
    before=snap()
    assert adjust('analyst',adjustment)=={**adjusted,'replayed':True}
    adjust('another_analyst',adjustment,403)
    adjust('analyst',{**adjustment,'request_key':secrets.token_hex(16)},409)
    assert snap()==before
    with session(analyst) as conn:
        expect_rejection(conn,'SELECT * FROM budget_v5_recipe.adjustment_receipt',None,'42501')
    with connect() as admin:
        evidence=scalar(admin,'SELECT changes FROM budget_v5_recipe.adjustment_receipt WHERE company_id=%s AND scenario_id=%s',(co,revision_id))
        assert evidence==[{'line_id':r['line_id'],'old_amount':old_line['amount'],'new_amount':r['amount'],'reason':r['reason']}
                          for r,old_line in zip(items,(first,second))]
    new=current
    assert decision(analyst,revision_id,'submit',new)['cycle']==1
    submitted=preview(analyst,revision_id)
    before=snap()
    adjust('analyst',{**adjustment,'version':submitted['version'],'fingerprint':submitted['fingerprint'],
                      'request_key':secrets.token_hex(16)},409)
    assert snap()==before
    decision(reviewer,revision_id,'review',preview(reviewer,revision_id))
    assert decision(director,revision_id,'approve',preview(director,revision_id))['status']=='validated'
    assert original()==old
    after=preview(analyst,revision_id)
    before=snap()
    assert adjust('analyst',adjustment)=={**adjusted,'replayed':True}
    adjust('analyst',{**adjustment,'version':after['version'],'fingerprint':after['fingerprint'],
                      'request_key':secrets.token_hex(16)},409)
    assert snap()==before
    before=snap()
    assert revise('analyst',revision_request)=={**rev,'replayed':True}
    assert snap()==before
    with connect() as admin:
        admin.execute("DELETE FROM core.company_access WHERE company_id=%s AND user_id=%s AND role_code='analyst'",(co,analyst[2]))
    create('analyst',request,403)
    revise('analyst',revision_request,403)
    adjust('analyst',adjustment,403)
    http_batch('analyst',sc,ver,all_rows,403,request_key=key)
    workbook_request('analyst',selection,source,403)
    workbook_request('analyst',adjust_selection,adjust_source,403)
    assert snap()==before and workbook_count()==2
    with session(another_analyst) as conn:
        expect_rejection(conn,'SELECT * FROM budget_v5_recipe.workbook_receipt',None,'42501')
    with connect() as admin:
        proofs=admin.execute('SELECT operation,source_sha256,source_bytes,actor_id FROM budget_v5_recipe.workbook_receipt WHERE company_id=%s ORDER BY operation',(co,)).fetchall()
        assert proofs==[('adjust',sha256(adjust_source).hexdigest(),len(adjust_source),analyst[2]),
                        ('append',sha256(source).hexdigest(),len(source),analyst[2])]
    print('PASS Excel/FastAPI/PostgreSQL: creation receipts, 528 budget + 132 forecast, concurrent replay, independent approved revision and revocation',flush=True)



def approved_budget_actual_service():
    """Compare an immutable approved snapshot to newly posted synthetic entries."""
    from psycopg.types.json import Jsonb
    from fastapi import FastAPI, Header, HTTPException
    from fastapi.testclient import TestClient
    from backend import normalized_budget_api_recipe as api
    import secrets
    from datetime import date
    from decimal import Decimal
    from psycopg import sql

    def actor(admin, org, co, roles):
        login='v5_approval_'+secrets.token_hex(8)
        password=secrets.token_hex(24)
        uid=scalar(admin,"INSERT INTO core.app_user(external_subject,email,display_name) VALUES (%s,%s,'Synthetic actor') RETURNING id",(login,login+'@example.invalid'))
        for role in roles:
            admin.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES (%s,%s,%s)',(org,uid,role))
            admin.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES (%s,%s,%s,%s)',(org,co,uid,role))
        admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
        admin.execute(sql.SQL('GRANT diavifin_v5_budget_recipe_operator TO {}').format(sql.Identifier(login)))
        admin.execute('INSERT INTO budget_v5_recipe.login_scope(login_name,user_id) VALUES (%s,%s)',(login,uid))
        return login,password,uid

    month=date(2028,1,1)
    with connect() as admin:
        admin.execute((ROOT/'database/RC_V5_normalized_budget_actual_PROTOTYPE.sql').read_text(encoding='utf-8'))
        sc,bl=fixture(admin,'approved-actual')
        admin.execute("UPDATE planning.scenario SET end_date='2028-01-31' WHERE id=%s",(sc,))
        admin.execute("UPDATE planning.budget_line SET validation_status='draft' WHERE id=%s",(bl,))
        co,org=admin.execute('SELECT c.id,c.organization_id FROM core.company c JOIN planning.scenario s ON s.company_id=c.id WHERE s.id=%s',(sc,)).fetchone()
        pid,ac,pr,cc=admin.execute('SELECT period_id,account_id,project_id,cost_center_id FROM planning.budget_line WHERE id=%s',(bl,)).fetchone()
        admin.execute("UPDATE accounting.account SET validation_status='validated' WHERE id=%s",(ac,))
        def account(code,nature):
            return scalar(admin,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES (%s,%s,%s,%s,%s,'validated') RETURNING id",(co,code,code,code[0],nature))
        revenue=account('7111000000','income')
        zero=account('6122000000','expense')
        missing=account('6133000000','expense')
        extra=account('6144000000','expense')
        bank=account('5141000000','asset')
        grain_first=account('6111000001','expense')
        grain_second=account('6111000002','expense')
        for aid,amount in ((revenue,'-300.00'),(zero,'0.00'),(missing,'50.00'),
                           (grain_first,'300.00'),(grain_second,'200.00')):
            admin.execute("INSERT INTO planning.budget_line(company_id,scenario_id,period_id,account_id,project_id,cost_center_id,plan_type,amount,currency_code,validation_status) VALUES (%s,%s,%s,%s,%s,%s,'budget',%s,'MAD','draft')",(co,sc,pid,aid,pr,cc,Decimal(amount)))
        jid=scalar(admin,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES (%s,'GEN','General','general','validated') RETURNING id",(co,))
        other_sc,_=fixture(admin,'approved-actual-other')
        other_co,other_org=admin.execute('SELECT c.id,c.organization_id FROM core.company c JOIN planning.scenario s ON s.company_id=c.id WHERE s.id=%s',(other_sc,)).fetchone()
        analyst=actor(admin,org,co,('analyst',))
        reviewer=actor(admin,org,co,('reviewer',))
        director=actor(admin,org,co,('director',))
        outsider=actor(admin,other_org,other_co,('analyst',))
    def session(a):
        return psycopg.connect(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=DB,user=a[0],password=a[1],connect_timeout=5)
    def preview(a):
        with session(a) as conn:return scalar(conn,'SELECT budget_v5_recipe.preview(%s,%s)',(co,sc))
    def decide(a,action):
        p=preview(a)
        with session(a) as conn:
            return scalar(conn,'SELECT budget_v5_recipe.transition(%s,%s,%s,%s,%s)',(co,sc,p['version'],action,p['fingerprint']))
    def compare(a=analyst,cycle=1,m=month,kind='budget',expected=None):
        with session(a) as conn:
            conn.execute("SET LOCAL statement_timeout='30s'")
            q='SELECT budget_v5_recipe.compare_month(%s,%s,%s,%s,%s)'
            args=(co,sc,cycle,m,kind)
            if expected:expect_rejection(conn,q,args,expected);return
            return scalar(conn,q,args)
    def receipt():
        with session(analyst) as conn:return scalar(conn,'SELECT budget_v5_recipe.receipt(%s,%s,1)',(co,sc))
    actors={'analyst':analyst,'reviewer':reviewer,'director':director,'outsider':outsider}
    subjects={secrets.token_hex(16):name for name in actors}
    headers={name:{'x-recipe-auth':token,'x-recipe-csrf':'synthetic-only'} for token,name in subjects.items()}
    def auth(x_recipe_auth:str=Header(default='')):
        if x_recipe_auth not in subjects:raise HTTPException(401,'Authentication required')
        return subjects[x_recipe_auth]
    def guard(x_recipe_csrf:str=Header(default='')):
        if x_recipe_csrf!='synthetic-only':raise HTTPException(403,'Request forbidden')
    def bind(user,company_id,scenario_id):
        scope=(other_co,other_sc) if user=='outsider' else (co,sc)
        if (company_id,scenario_id)!=scope:return None
        login,pw,_=actors[user]
        return api.Binding(company_id,scenario_id,login,pw,int(os.environ['PGPORT']))
    app=FastAPI();app.include_router(api.create_router(authenticate=auth,write_guard=guard,resolve_binding=bind))
    request={'company_id':co,'scenario_id':sc,'cycle':1,'period':'2028-01-01','plan_type':'budget'}
    def http(name='analyst',expected=200,**changes):
        with TestClient(app) as client:
            response=client.post('/api/recipe/normalized-budget/comparison',json={**request,**changes},headers=headers[name])
        assert response.status_code==expected,(response.status_code,expected)
        assert all(login not in response.text and pw not in response.text for login,pw,_ in actors.values())
        if expected==200:
            assert response.headers.get('Cache-Control')=='no-store'
            out=response.json()
            assert out['recipe_only'] is True and out['company_id']==co and out['scenario_id']==sc
            return out['result']
    def post(admin,number,aid,amount,project=pr,center=cc):
        eid=scalar(admin,"INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label) VALUES (%s,%s,%s,%s,%s,'Synthetic posting') RETURNING id",(co,jid,pid,str(number),month))
        amount=Decimal(amount)
        db=max(amount,Decimal(0));cr=max(-amount,Decimal(0))
        lid=scalar(admin,"INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,project_id,cost_center_id,validation_status) VALUES (%s,%s,1,%s,'Operating movement',%s,%s,%s,%s,'validated') RETURNING id",(co,eid,aid,db,cr,project,center))
        admin.execute("INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES (%s,%s,2,%s,'Counterpart',%s,%s,'validated')",(co,eid,bank,cr,db))
        admin.execute("UPDATE accounting.journal_entry SET validation_status='validated',posting_state='posted' WHERE id=%s",(eid,))
        return str(lid)
    compare(expected='P0002')
    http(expected=404)
    decide(analyst,'submit')
    compare(expected='PBA01')
    http(expected=409)
    decide(reviewer,'review')
    assert decide(director,'approve')['status']=='validated'
    approved=receipt()
    with connect() as admin:before=budget_snapshot(admin,co)
    empty=compare()
    assert empty['counts']=={'comparable':0,'budget_only':6,'actual_only':0}
    assert empty['comparable_totals']=={'budget':None,'actual':None,'delta':None}
    assert all(r['actual'] is None and r['delta'] is None and r['state']=='budget_only' for r in empty['rows'])
    assert empty['approved_fingerprint']==approved['fingerprint']
    assert empty==compare(reviewer)==compare(director)
    assert empty==http()==http('reviewer')==http('director')
    http('outsider',403)
    http(expected=422,period='2028-01-02')
    http(expected=422,period='2028-02-01')
    http(expected=422,cycle=True)
    http(expected=422,plan_type='actual')
    with TestClient(app) as client:
        route='/api/recipe/normalized-budget/comparison'
        assert client.post(route,json=request,headers={'x-recipe-csrf':'synthetic-only'}).status_code==401
        assert client.post(route,json=request,headers={'x-recipe-auth':headers['analyst']['x-recipe-auth']}).status_code==403
    compare(outsider,expected='42501')
    compare(cycle=0,expected='22023')
    compare(m=date(2028,1,2),expected='22023')
    compare(m=date(2028,2,1),expected='23514')
    compare(kind='actual',expected='22023')
    with connect() as admin:
        l1=post(admin,1,ac,'250.00')
        l2=post(admin,2,revenue,'-400.00')
        l3=post(admin,3,zero,'30.00')
        l4=post(admin,4,extra,'7.00')
        l5=post(admin,5,ac,'11.00',None,None)
        g1=post(admin,7,grain_first,'430.00')
        g2=post(admin,8,grain_second,'120.00')
    report=compare()
    assert report['approved_fingerprint']==empty['approved_fingerprint']
    assert report['ledger_fingerprint']!=empty['ledger_fingerprint'] and report['fingerprint']!=empty['fingerprint']
    assert report['counts']=={'comparable':5,'budget_only':1,'actual_only':2},report['counts']
    assert report['comparable_totals']=={'budget':'400.00','actual':'430.00','delta':'30.00'}
    assert report['posted_entries']==7 and report['production_authorized'] is False
    assert report['actual_completeness_confirmed'] is False and report['source_workflow_certified'] is False
    rows={(r['account_code'],r['project_code'],r['cost_center_code']):r for r in report['rows']}
    def check(code,values,project='P',center='CC'):
        r=rows[code,project,center]
        assert all(r[k]==v for k,v in values.items()),(code,values,r)
    check('6111000000',{'budget':'200.00','actual':'250.00','delta':'50.00','delta_pct':'25.00','assessment':'unfavorable','actual_line_ids':[l1]})
    check('7111000000',{'budget':'-300.00','actual':'-400.00','delta':'-100.00','delta_pct':'-33.33','assessment':'favorable','actual_line_ids':[l2]})
    check('6122000000',{'budget':'0.00','actual':'30.00','delta':'30.00','delta_pct':None,'actual_line_ids':[l3]})
    check('6133000000',{'budget':'50.00','actual':None,'delta':None,'assessment':None,'state':'budget_only'})
    check('6144000000',{'budget':None,'actual':'7.00','delta':None,'state':'actual_only','actual_line_ids':[l4]})
    check('6111000000',{'budget':None,'actual':'11.00','state':'actual_only','actual_line_ids':[l5]},None,None)
    grain_expected={
        '6111000001':('300.00','430.00','130.00',g1),
        '6111000002':('200.00','120.00','-80.00',g2),
    }
    for code,(budget,actual,delta,line) in grain_expected.items():
        check(code,{'budget':budget,'actual':actual,'delta':delta,'actual_line_ids':[line]})
    assert report==compare()==http()
    with connect() as admin:
        assert budget_snapshot(admin,co)==before
        post(admin,6,ac,'20.00')
    new=compare()
    assert new==http()
    assert new['ledger_fingerprint']!=report['ledger_fingerprint']
    assert new['approved_fingerprint']==approved['fingerprint'] and receipt()==approved
    assert new['comparable_totals']=={'budget':'400.00','actual':'450.00','delta':'50.00'}
    from io import BytesIO, StringIO
    from csv import DictReader
    from zipfile import ZipFile
    export='/api/recipe/normalized-budget/comparison/export'
    export_args={**request,'file_format':'csv','expected_fingerprint':new['fingerprint']}
    with TestClient(app) as client:
        assert client.post(export,json={**export_args,'expected_fingerprint':report['fingerprint']},
                           headers=headers['analyst']).status_code==409
        assert client.post(export,json=export_args,headers=headers['outsider']).status_code==403
        exported=client.post(export,json=export_args,headers=headers['analyst'])
        xlsx=client.post(export,json={**export_args,'file_format':'xlsx'},headers=headers['analyst'])
    assert xlsx.status_code==200 and xlsx.headers['Cache-Control']=='no-store'
    assert exported.status_code==200 and exported.headers['Cache-Control']=='no-store'
    with ZipFile(BytesIO(exported.content)) as archive:
        def table(name):
            return list(DictReader(StringIO(archive.read(name+'.csv').decode('utf-8-sig')),delimiter=';'))
        ctx={x['key']:x['value'] for x in table('Contexte')}
        for k in ('approved_fingerprint','ledger_fingerprint','fingerprint'):
            assert ctx[k]==new[k]
        detail=table('Comparaison')
        links=table('Justificatifs')
        assert len(detail)==len(links)==8
        fact=[r for r in detail if r['account_code']=='6111000000' and r['state']=='comparable']
        assert len(fact)==1 and fact[0]['actual']=='270.00'
        assert sum(x['comparison_row_id']==fact[0]['comparison_row_id'] for x in links)==2
        assert ctx['comparable_actual']=='450.00' and ctx['comparable_delta']=='50.00'
        by_code={r['account_code']:r for r in detail if r['account_code'] in grain_expected}
        assert len(by_code)==2
        for code,(budget,actual,delta,line) in grain_expected.items():
            r=by_code[code]
            assert (r['budget'],r['actual'],r['delta'])==(budget,actual,delta)
            assert [x['actual_line_id'] for x in links if x['comparison_row_id']==r['comparison_row_id']]==[line]
        assert sum(Decimal(r['delta']) for r in by_code.values())==Decimal('50.00')
    from openpyxl import load_workbook
    book=load_workbook(BytesIO(xlsx.content),read_only=True)
    try:
        cells=book['Comparaison'].iter_rows()
        keys=[cell.value for cell in next(cells)]
        code_column=keys.index('account_code')
        seen=set()
        for row in cells:
            code=row[code_column].value
            if code not in grain_expected:
                continue
            assert code not in seen and row[code_column].data_type=='s'
            seen.add(code)
            assert tuple(row[keys.index(k)].value for k in ('budget','actual','delta'))==grain_expected[code][:3]
        assert seen==set(grain_expected)
    finally:
        book.close()
    with connect() as admin:assert budget_snapshot(admin,co)==before
    # Create and independently approve a successor, then compare against the
    # same ledger. Keep the previously checked original receipt immutable.
    p=preview(analyst)
    with session(analyst) as conn:
        rev=scalar(conn,'SELECT budget_v5_recipe.revise(%s,%s,%s,%s,%s,%s,%s)',
            (co,sc,p['version'],1,approved['fingerprint'],'Revised budget',secrets.token_hex(16)))
    revised_id=int(rev['scenario_id'])
    def revised_preview(actor):
        with session(actor) as conn:
            return scalar(conn,'SELECT budget_v5_recipe.preview(%s,%s)',(co,revised_id))
    def revised_decide(actor,action):
        q=revised_preview(actor)
        with session(actor) as conn:
            return scalar(conn,'SELECT budget_v5_recipe.transition(%s,%s,%s,%s,%s)',
                          (co,revised_id,q['version'],action,q['fingerprint']))
    q=revised_preview(analyst)
    target=next(r for r in q['dossier']['lines'] if r['account_code']=='6111000000')
    with session(analyst) as conn:
        scalar(conn,'SELECT budget_v5_recipe.adjust_draft(%s,%s,%s,%s,%s,%s)',
            (co,revised_id,q['version'],q['fingerprint'],Jsonb([{'line_id':target['line_id'],
              'amount':'225.00','reason':'Revised estimate'}]),secrets.token_hex(16)))
    query='SELECT budget_v5_recipe.compare_revisions(%s,%s,%s,%s,%s,%s,%s)'
    args=(co,sc,1,revised_id,1,month,'budget')
    with session(analyst) as conn:
        expect_rejection(conn,query,args,'P0002')
    revised_decide(analyst,'submit')
    with session(analyst) as conn:
        expect_rejection(conn,query,args,'PBA01')
    revised_decide(reviewer,'review')
    revised_decide(director,'approve')
    with connect() as admin:revision_before=budget_snapshot(admin,co)
    with session(analyst) as conn:
        combined=scalar(conn,query,args)
        expect_rejection(conn,query,(co,revised_id,1,sc,1,month,'budget'),'PBA01')
    assert combined['source_revision']==1 and combined['revision']==2
    assert combined['original']==new
    assert combined['original']['ledger_fingerprint']==combined['revised']['ledger_fingerprint']
    r=next(r for r in combined['revised']['rows'] if r['account_code']=='6111000000' and r['project_code']=='P')
    assert (r['budget'],r['actual'],r['delta'])==('225.00','270.00','45.00')
    with session(outsider) as conn:expect_rejection(conn,query,args,'42501')
    # The existing resolver denies the revised scenario. Both scopes must
    # be explicitly granted, even when the SQL company matches.
    req={**request,'revised_scenario_id':revised_id,'revised_cycle':1}
    route='/api/recipe/normalized-budget/revision-comparison'
    with TestClient(app) as client:
        assert client.post(route,json=req,headers=headers['analyst']).status_code==403
    def bind_both(user,company_id,scenario_id):
        if user!='outsider' and (company_id,scenario_id)==(co,revised_id):
            login,pw,_=actors[user]
            return api.Binding(company_id,scenario_id,login,pw,int(os.environ['PGPORT']))
        return bind(user,company_id,scenario_id)
    app2=FastAPI();app2.include_router(api.create_router(authenticate=auth,write_guard=guard,resolve_binding=bind_both))
    with TestClient(app2) as client:
        response=client.post(route,json=req,headers=headers['analyst'])
        assert response.status_code==200 and response.json()['result']==combined
        assert response.headers['Cache-Control']=='no-store'
        assert client.post(route,json=req,headers=headers['outsider']).status_code==403
        assert client.post(route,json={**req,'revised_scenario_id':sc},headers=headers['analyst']).status_code==422
    with connect() as admin:assert budget_snapshot(admin,co)==revision_before
    assert receipt()==approved
    print('PASS approved budget versus physical posted ledger: signed CGNC amounts, zero/null distinction, exact analytic grain, independent fingerprints, scoped access, immutable approval',flush=True)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    levels = ('READ COMMITTED','REPEATABLE READ','SERIALIZABLE')
    with connect() as conn:
        conn.execute("SET LOCAL search_path=pg_catalog,public")
        conn.execute("SET LOCAL statement_timeout='30s'")
        # Guard inside SQL as well; this DDL is committed only on the fresh
        # disposable profile so both sessions can exercise the same triggers.
        conn.execute(INSTALLER.read_text(encoding='utf-8'))
        fixtures = {(level,first):fixture(conn,str(i)+'-'+str(int(first)))
                    for i,level in enumerate(levels) for first in (True,False)}
    for level in levels:
        for first in (True,False):
            race(level,fixtures[level,first],first)
            print('PASS physical two-session budget race:',level,'approval-first' if first else 'edit-first',flush=True)
    ids=batch_atomicity()
    direct_access_boundary(ids)
    approval_service()
    approval_http_service()
    draft_import_service()
    approved_budget_actual_service()
    # No cleanup of other databases or real data. The orchestrator removes
    # its own entire disposable cluster after the final physical readback.
    print('PASS 6 physical contention cases; production_authorized=false')


if __name__ == '__main__':
    main()

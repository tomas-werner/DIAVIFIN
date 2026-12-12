"""Real two-session budget lock rehearsal, only in the disposable local profile."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import time
import psycopg

DB = 'diavifin_test_rc301_budget_unified'
ROOT = Path(__file__).resolve().parents[1]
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
    # No cleanup of other databases or real data. The orchestrator removes
    # its own entire disposable cluster after the final physical readback.
    print('PASS 6 physical contention cases; production_authorized=false')


if __name__ == '__main__':
    main()

"""Real PostgreSQL 15+ only. Synthetic disposable database, never uses MPI.
Requires admin connection via PG* env and explicit recipe opt-in. Test creates
three temporary logins; immutable fixture rows remain in the throwaway DB.
"""
import os, re, secrets, time, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VIEWS = ('v_sage_batch_control','v_sage_ledger','v_sage_balance','v_sage_active_balance',
         'v_sage_piece_control','v_sage_counterpart_candidates')
TABLES = ('sage_batch','sage_line','sage_selection','sage_selection_event','account','journal')

def main():
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1' or not re.fullmatch(r'diavifin_test_[A-Za-z0-9_]+',os.getenv('PGDATABASE','')):
        raise SystemExit('Explicit disposable database opt-in required; not executed.')
    import psycopg
    from psycopg import sql
    from psycopg.errors import InsufficientPrivilege, RaiseException
    # Pin the five target fields; no inherited service config or connection URI.
    kw = dict(dbname=os.environ['PGDATABASE'],host=os.environ['PGHOST'],port=os.environ['PGPORT'],user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],connect_timeout=5)
    token = secrets.token_hex(6)
    roles = []
    def conn(**overrides):
        return psycopg.connect(**(kw|overrides),autocommit=True)
    def scalar(c,q,p=()): return c.execute(q,p).fetchone()[0]
    def forbidden(c,q,p=()):
        try: c.execute(q,p)
        except InsufficientPrivilege: return
        raise AssertionError('Expected access denied')
    def rejected(c,q,p=()):
        try: c.execute(q,p)
        except RaiseException: return
        raise AssertionError('Expected historical integrity rejection')
    def seed(c,org,tag):
        co=scalar(c,'INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,%s,%s) RETURNING id',(org,tag,'Synthetic '+tag))
        fy=scalar(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2026','2026-01-01','2026-12-31') RETURNING id",(co,))
        per=scalar(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'2026','year','2026-01-01','2026-12-31') RETURNING id",(co,fy))
        c.execute("INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(%s,'5141','Bank','5','asset'),(%s,'4421','Advance','4','liability')",(co,co))
        c.execute("INSERT INTO accounting.journal(company_id,code,name,journal_type) VALUES(%s,'BQ','Bank','bank')",(co,))
        return co,fy,per
    def new_batch(c,scope):
        co,fy,per=scope
        b=scalar(c,"INSERT INTO imports.batch(company_id,period_id,format,target_code) VALUES(%s,%s,'other','accounting.sage_line') RETURNING id",(co,per))
        c.execute("INSERT INTO accounting.sage_batch(company_id,batch_id,fiscal_year_id,period_id,source_sha256,source_name,coverage_start,coverage_end,expected_lines,expected_debit,expected_credit) VALUES(%s,%s,%s,%s,%s,'synthetic.txt','2026-06-01','2026-06-01',2,100,100)",(co,b,fy,per,secrets.token_hex(32)))
        return b
    def line(c,co,b,n):
        code,d,cr=('5141',100,0) if n==1 else ('4421',0,100)
        c.execute("INSERT INTO accounting.sage_line(company_id,batch_id,source_line,account_code,journal_code,accounting_date,piece_reference,label,debit,credit) VALUES(%s,%s,%s,%s,'BQ','2026-06-01','P1','synthetic',%s,%s)",(co,b,n,code,d,cr))
    def seal(c,co,b):
        c.execute('UPDATE accounting.sage_batch SET sealed_at=clock_timestamp() WHERE company_id=%s AND batch_id=%s',(co,b))
    def complete(c,scope):
        b=new_batch(c,scope);line(c,scope[0],b,1);line(c,scope[0],b,2);seal(c,scope[0],b);return b
    def select(c,scope,b):
        c.execute('INSERT INTO accounting.sage_selection(company_id,fiscal_year_id,batch_id) VALUES(%s,%s,%s) ON CONFLICT(company_id,fiscal_year_id) DO UPDATE SET batch_id=excluded.batch_id',(*scope[:2],b))
    def race(admin,first,second,expected_error=False):
        """Observe an actual blocked backend before allowing the first commit."""
        started=threading.Event();pid=[]
        def worker():
            with conn() as c:
                c.execute("SET statement_timeout='15s'")
                pid.append(c.info.backend_pid);started.set()
                try: second(c)
                except RaiseException:
                    if expected_error:return 'rejected'
                    raise
                return 'committed'
        with conn() as owner, ThreadPoolExecutor(max_workers=1) as pool:
            owner.execute("SET statement_timeout='15s'")
            with owner.transaction():
                first(owner);future=pool.submit(worker)
                assert started.wait(5),'second connection not ready'
                deadline=time.monotonic()+7;blocked=False
                while time.monotonic()<deadline:
                    if future.done():break
                    blocked=scalar(admin,"SELECT wait_event_type='Lock' FROM pg_stat_activity WHERE pid=%s",(pid[0],)) is True
                    if blocked:break
                    time.sleep(.05)
                assert blocked,'Expected real row lock contention'
            assert future.result(timeout=16)==('rejected' if expected_error else 'committed')
    with conn() as admin:
        assert scalar(admin,'SELECT current_database()')==kw['dbname']
        assert int(scalar(admin,"SELECT current_setting('server_version_num')"))>=150000
        assert scalar(admin,"SELECT to_regclass('accounting.sage_selection_event') IS NOT NULL AND to_regclass('public.pilot_records') IS NULL")
        try:
            with admin.transaction():
                org=scalar(admin,'INSERT INTO core.organization(code,name) VALUES(%s,%s) RETURNING id',('RC25-'+token,'Synthetic RC25'))
                a,b=(seed(admin,org,tag) for tag in ('A','B'))
                ba,bb=complete(admin,a),complete(admin,b)
                select(admin,a,ba);select(admin,b,bb)
                ba2=complete(admin,a);select(admin,a,ba2);select(admin,a,ba2)
                admin.execute('DELETE FROM accounting.sage_selection WHERE company_id=%s',(a[0],));select(admin,a,ba)
                assert admin.execute('SELECT event_type,old_batch_id,new_batch_id FROM accounting.sage_selection_event WHERE company_id=%s ORDER BY id',(a[0],)).fetchall()==[('insert',None,ba),('update',ba,ba2),('delete',ba2,None),('insert',None,ba)]
                assert scalar(admin,'SELECT count(*) FROM accounting.sage_selection_event WHERE company_id=%s AND actor_session=session_user AND actor_role=current_user',(a[0],))==4
            rejected(admin,'UPDATE accounting.sage_selection_event SET event_type=event_type WHERE company_id=%s',(a[0],))
            rejected(admin,'DELETE FROM accounting.sage_selection_event WHERE company_id=%s',(a[0],))
            # Never truncate the fixture, even as the owner.
            rejected(admin,'TRUNCATE accounting.sage_selection_event')
            rejected(admin,'TRUNCATE accounting.sage_selection')
            rejected(admin,'TRUNCATE accounting.sage_line')
            # Audit must roll back with failed/reverted selection transaction.
            try:
                with admin.transaction():
                    select(admin,a,ba2);raise RuntimeError('rollback probe')
            except RuntimeError:pass
            assert scalar(admin,'SELECT count(*) FROM accounting.sage_selection_event WHERE company_id=%s',(a[0],))==4
            assert scalar(admin,'SELECT batch_id FROM accounting.sage_selection WHERE company_id=%s',(a[0],))==ba
            print('PASS PostgreSQL selection audit: append, update, delete, no-op, rollback, mutation rejection',flush=True)
            for i,scope in enumerate((a,b,None)):
                role='df_rc25_'+token+'_'+str(i);pwd=secrets.token_urlsafe(24)
                with admin.transaction():
                    admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(role),sql.Literal(pwd)))
                    admin.execute(sql.SQL('GRANT diavifin_sage_reader TO {}').format(sql.Identifier(role)))
                    if scope:admin.execute('INSERT INTO accounting.sage_reader_scope VALUES(%s,%s)',(role,scope[0]))
                roles.append(role)
                with conn(user=role,password=pwd) as reader:
                    other=b[0] if scope==a else a[0]
                    for relation in TABLES+VIEWS:
                        # Each scoped fixture yields nonempty data in all six views and tables.
                        q=sql.SQL('SELECT DISTINCT company_id FROM accounting.{}').format(sql.Identifier(relation))
                        assert reader.execute(q).fetchall()==([(scope[0],)] if scope else []),relation
                        q=sql.SQL('SELECT count(*) FROM accounting.{} WHERE company_id=%s').format(sql.Identifier(relation))
                        assert scalar(reader,q,(other,))==0,relation
                    reader.execute("SELECT set_config('app.company_id',%s,false)",(str(other),))
                    reader.execute('SET ROLE diavifin_sage_reader')
                    assert reader.execute('SELECT DISTINCT company_id FROM accounting.v_sage_ledger').fetchall()==([(scope[0],)] if scope else [])
                    assert scalar(reader,'SELECT count(*) FROM accounting.sage_reader_scope')==(1 if scope else 0)
                    for q in ('UPDATE accounting.sage_selection SET batch_id=batch_id','DELETE FROM accounting.sage_line','INSERT INTO accounting.sage_reader_scope VALUES(session_user,1)','SELECT * FROM accounting.journal_entry','SELECT * FROM accounting.journal_line','SELECT * FROM accounting.v_entry_counterparts','TRUNCATE accounting.sage_line','UPDATE accounting.sage_selection_event SET event_type=event_type'):
                        forbidden(reader,q)
            print('PASS PostgreSQL RLS: two companies, unmapped login, six views, direct tables, GUC spoof, SET ROLE, denied writes/official entries',flush=True)
            bx=new_batch(admin,a);line(admin,a[0],bx,1)
            race(admin,lambda c:line(c,a[0],bx,2),lambda c:seal(c,a[0],bx))
            assert scalar(admin,'SELECT sealed_at IS NOT NULL FROM accounting.sage_batch WHERE company_id=%s AND batch_id=%s',(a[0],bx))
            by=new_batch(admin,a);line(admin,a[0],by,1);line(admin,a[0],by,2)
            race(admin,lambda c:seal(c,a[0],by),lambda c:line(c,a[0],by,3),expected_error=True)
            assert scalar(admin,'SELECT count(*) FROM accounting.sage_line WHERE company_id=%s AND batch_id=%s',(a[0],by))==2
            print('PASS PostgreSQL concurrency: insertion then seal; seal then rejected insert (observed row lock)',flush=True)
            assert scalar(admin,'SELECT count(*) FROM accounting.journal_entry WHERE company_id IN (%s,%s)',(a[0],b[0]))==0
            print('PASS no historical posting; synthetic rows retained in disposable database',flush=True)
        finally:
            for role in roles:
                admin.execute('DELETE FROM accounting.sage_reader_scope WHERE role_name=%s',(role,))
                admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))

if __name__=='__main__':main()

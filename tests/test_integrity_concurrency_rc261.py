"""PostgreSQL-only concurrency and seal RLS tests. Never run on production."""
import os,re,secrets,time
from concurrent.futures import ThreadPoolExecutor

if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or not re.fullmatch(r'diavifin_test_[A-Za-z0-9_]+',os.getenv('PGDATABASE','')):
    raise SystemExit('Explicit disposable database opt-in required; not executed.')
import psycopg
from psycopg import sql
from psycopg.errors import RaiseException, SerializationFailure, InsufficientPrivilege
kw=dict(dbname=os.environ['PGDATABASE'],host=os.environ['PGHOST'],port=os.environ['PGPORT'],user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],connect_timeout=5)
tag='rc261_'+secrets.token_hex(6)

def conn(**overrides):return psycopg.connect(**(kw|overrides),autocommit=True)
def scalar(c,q,p=()):return c.execute(q,p).fetchone()[0]
with conn() as admin:
    assert scalar(admin,'SELECT current_database()')==kw['dbname']
    org=scalar(admin,'INSERT INTO core.organization(code,name) VALUES(%s,%s) RETURNING id',(tag,'Synthetic'))
    co=scalar(admin,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'A','Synthetic A') RETURNING id",(org,))
    other=scalar(admin,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'B','Synthetic B') RETURNING id",(org,))
    a=scalar(admin,"INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(%s,'A','A','5','asset') RETURNING id",(co,))
    b=scalar(admin,"INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(%s,'B','B','5','asset') RETURNING id",(co,))
    fy=scalar(admin,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2026','2026-01-01','2026-12-31') RETURNING id",(co,))
    def race(first,fp,second,sp):
        with conn() as c1,conn() as c2,ThreadPoolExecutor(max_workers=1) as pool:
            c1.execute('BEGIN');c2.execute('BEGIN');c2.execute("SET LOCAL statement_timeout='8s'")
            c1.execute(first,fp);pid=c2.info.backend_pid
            def run():
                try:c2.execute(second,sp);c2.execute('COMMIT');return 'accepted'
                except (RaiseException,SerializationFailure):c2.execute('ROLLBACK');return 'rejected'
            future=pool.submit(run)
            try:
                for _ in range(100):
                    if scalar(admin,'SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s',(pid,))=='Lock':break
                    if future.done():raise AssertionError('No serialization observed')
                    time.sleep(.025)
                else:raise AssertionError('Lock observation timeout')
                c1.execute('COMMIT');assert future.result(timeout=10)=='rejected'
            finally:
                if c1.info.transaction_status!=psycopg.pq.TransactionStatus.IDLE:c1.execute('ROLLBACK')
    race('UPDATE accounting.account SET parent_id=%s WHERE id=%s',(b,a),'UPDATE accounting.account SET parent_id=%s WHERE id=%s',(a,b))
    assert scalar(admin,'SELECT parent_id FROM accounting.account WHERE id=%s',(a,))==b
    ins="INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,%s,'month',%s,%s)"
    race(ins,(co,fy,'Jan','2026-01-01','2026-01-31'),ins,(co,fy,'Overlap','2026-01-15','2026-02-15'))
    # Two independent sealed empty manifests. The reader sees only its company.
    for cid,w in [(co,tag+'a'),(other,tag+'b')]:
        with admin.transaction():
            admin.execute('INSERT INTO ledger_projection.binding VALUES(%s,%s,%s)',(w,'synthetic',cid))
            admin.execute('INSERT INTO ledger_projection.snapshot(workspace_id,company_id,revision,source_sha256,entry_count,line_count,total_debit,total_credit) VALUES(%s,%s,0,%s,0,0,0,0)',(w,cid,'a'*64))
            admin.execute('INSERT INTO ledger_projection.seal(workspace_id,company_id,revision) VALUES(%s,%s,0)',(w,cid))
    role=tag+'_reader';password=secrets.token_urlsafe(24)
    admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS').format(sql.Identifier(role),sql.Literal(password)))
    try:
        admin.execute(sql.SQL('GRANT diavifin_ledger_projection_reader TO {}').format(sql.Identifier(role)))
        admin.execute('INSERT INTO ledger_projection.reader_scope VALUES(%s,%s,%s)',(role,tag+'a',co))
        with conn(user=role,password=password) as reader:
            assert reader.execute('SELECT company_id FROM ledger_projection.seal').fetchall()==[(co,)]
            assert reader.execute('SELECT company_id FROM ledger_projection.snapshot').fetchall()==[(co,)]
            try:reader.execute('DELETE FROM ledger_projection.seal');raise AssertionError('Reader may delete seals')
            except InsufficientPrivilege:pass
    finally:
        admin.execute('DELETE FROM ledger_projection.reader_scope WHERE role_name=%s',(role,))
        admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
print('PASS PostgreSQL account hierarchy and period concurrency, seal RLS and write denial')

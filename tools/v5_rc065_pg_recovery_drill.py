"""Independent PostgreSQL backup/restore rehearsal; synthetic and loopback only.

Creates two temporary clusters with generated keys and credentials. Accepts no
database URL, deployment target, existing data directory, or key argument.
Run from an environment with the backend PostgreSQL dependencies installed.

Reference rehearsal: PostgreSQL 18.7, 147 tables / 1,973 synthetic rows,
124 sequences, 12 policies and 28 views (columns, options, fixture outputs).
Two non-owner readers see separate companies after targeted grants are
re-created. The independent archive is tested after the source has stopped.
Missing policy roles, altered ciphertext and a populated target are rejected.
This is not the hosted Neon database, Cloudinary, MPI or production acceptance.
"""
import argparse
import sys
from contextlib import contextmanager
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import secrets
import socket
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg
from psycopg import sql
from sqlalchemy.engine import URL
from cryptography.exceptions import InvalidTag
from backend.archive_key import init_key
from backend.encrypted_backup import provision
from tools import v5_rc065_pg as native

def main():
    args_parser = argparse.ArgumentParser(description=__doc__)
    args_parser.add_argument('--execute', action='store_true', required=True,
                             help='Acknowledge creation and cleanup of two disposable clusters')
    args_parser.add_argument('--server-bin', type=Path, required=True,
                             help='PostgreSQL 18 server bin directory')
    args_parser.add_argument('--server-share', type=Path, required=True,
                             help='Server share directory containing postgres.bki')
    args_parser.add_argument('--server-libraries', type=Path,
                             help='Optional library directory for an isolated server installation')
    args_parser.add_argument('--client-bin', type=Path, required=True,
                             help='PostgreSQL 18 client bin directory')
    args = args_parser.parse_args()
    if not __debug__ or os.name != 'posix' or os.geteuid() == 0:
        args_parser.error('Run on POSIX as a non-root user without Python optimization.')
    os.umask(0o077)
    PG_SERVER = args.server_bin.resolve(strict=True)
    PG_SHARE = args.server_share.resolve(strict=True)
    CLIENT = args.client_bin.resolve(strict=True)
    if not (PG_SHARE/'postgres.bki').is_file():
        args_parser.error('Server share directory does not contain postgres.bki.')
    for d,names in ((PG_SERVER, ('initdb','pg_ctl','postgres')), (CLIENT, ('psql','pg_dump','pg_restore'))):
        if any(not (d/n).is_file() or not os.access(d/n,os.X_OK) for n in names):
            args_parser.error('Missing or non-executable PostgreSQL binaries.')
    SRC='diavifin_test_normalized_recovery'
    DST='diavifin_test_restore_recovery'
    MIGRATIONS=('DIAVIFIN_database.sql','migrations/0002_collaboration_DRAFT.sql','migrations/009_reporting_dashboard.sql','migrations/010_group_review.sql','migrations/016_normalized_integrity_RC12.sql','migrations/017_accounting_relations_RC24.sql','migrations/018_sage_security_RC25.sql','migrations/019_ledger_bridge_RC26.sql','migrations/020_integrity_RC261.sql','migrations/021_business_relations_RC262.sql','migrations/022_legacy_normalization_RC311.sql','migrations/023_journal_analytic_RC321D.sql','migrations/024_budget_grain_RC321E.sql')
    for k in tuple(os.environ):
        if k.startswith(('PG','DIAVIFIN_','CLOUDINARY_','NEON_')) or k in ('DATABASE_URL','SQLALCHEMY_DATABASE_URI'):
            os.environ.pop(k,None)
    os.environ['PATH']=str(CLIENT)+os.pathsep+os.environ['PATH']

    def sprog(prog,*params,check=True):
        env=dict(os.environ)
        if args.server_libraries is not None:
            env['LD_LIBRARY_PATH']=str(args.server_libraries.resolve(strict=True))
        return subprocess.run([str(PG_SERVER/prog),*map(str,params)],env=env,check=check,
                              capture_output=True,timeout=60)
    def connect(port,pw,db,user='diavifin_test',auto=True):
        return psycopg.connect(host='127.0.0.1',port=port,user=user,password=pw,dbname=db,sslmode='disable',autocommit=auto,connect_timeout=4)
    @contextmanager
    def cluster(where,db):
        where.mkdir()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        pw=secrets.token_hex(24)
        f=where/'password'
        f.write_text(pw+'\n')
        d=where/'data'
        sprog('initdb','-L',PG_SHARE,'-D',d,'-U','diavifin_test','--pwfile',f,'-A','scram-sha-256','--no-locale','-E','UTF8')
        f.unlink()
        try:
            sprog('pg_ctl','-D',d,'-l',where/'log','-w','-o',
                  f"-h 127.0.0.1 -p {port} -c unix_socket_directories='' -c timezone=UTC",'start')
            with connect(port,pw,'postgres') as c:
                version, address = c.execute(
                    "SELECT current_setting('server_version_num')::int,inet_server_addr()::text").fetchone()
                assert 180000 <= version < 190000 and address == '127.0.0.1/32'
                c.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(db)))
            url=URL.create('postgresql+psycopg',username='diavifin_test',password=pw,host='127.0.0.1',port=port,database=db,query={'sslmode':'disable'}).render_as_string(hide_password=False)
            yield port,pw,url
        finally:
            if (d/'postmaster.pid').exists(): sprog('pg_ctl','-D',d,'-m','fast','-w','stop')
            assert sprog('pg_ctl','-D',d,'status',check=False).returncode==3

    def scalar(c,q,p=None): return c.execute(q,p).fetchone()[0]
    def seed(c,n,amount):
        org=scalar(c,"INSERT INTO core.organization(code,name) VALUES (%s,'Synthetic organisation') RETURNING id",(f'SYN{n}',))
        co=scalar(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,%s,'Synthetic company') RETURNING id",(org,f'C{n}'))
        fy=scalar(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2028','2028-01-01','2028-12-31') RETURNING id",(co,))
        pe=scalar(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2028-01-01','2028-01-31') RETURNING id",(co,fy))
        charge=scalar(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES (%s,%s,'Testing operating cost','6','expense','validated') RETURNING id",(co,'611100000'+str(n)))
        bank=scalar(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES (%s,'5141000000','Testing bank','5','asset','validated') RETURNING id",(co,))
        jr=scalar(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES (%s,'SYN','Synthetic journal','general','validated') RETURNING id",(co,))
        je=scalar(c,"INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label) VALUES (%s,%s,%s,'SYN1','2028-01-01','Synthetic balanced entry') RETURNING id",(co,jr,pe))
        c.execute("INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES (%s,%s,1,%s,'Cost',%s,0,'validated'),(%s,%s,2,%s,'Offset',0,%s,'validated')",(co,je,charge,amount,co,je,bank,amount))
        c.execute("UPDATE accounting.journal_entry SET validation_status='validated',posting_state='posted' WHERE id=%s",(je,))
        return co

    def snapshot(c):
        with c.transaction():
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            c.execute("SET LOCAL timezone='UTC'")
            cats=c.execute("SELECT schemaname,tablename FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema') AND schemaname !~ '^pg_' ORDER BY 1,2").fetchall()
            tables={}
            for s,t in cats:
                q=sql.SQL('SELECT to_jsonb(d)::text AS j FROM {} d ORDER BY (to_jsonb(d)::text) COLLATE "C"').format(sql.Identifier(s,t))
                rows=[row[0] for row in c.execute(q)]
                dig=sha256(json.dumps(rows,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()
                tables[f'{s}.{t}']=(len(rows),dig)
            seq={}
            for s,t in c.execute("SELECT schemaname,sequencename FROM pg_sequences WHERE schemaname NOT IN ('pg_catalog','information_schema') AND schemaname !~ '^pg_' ORDER BY 1,2"):
                seq[f'{s}.{t}']=c.execute(sql.SQL('SELECT last_value,is_called FROM {}').format(sql.Identifier(s,t))).fetchone()
            policy=c.execute('SELECT schemaname,tablename,policyname,roles::text,cmd,qual,with_check FROM pg_policies ORDER BY 1,2,3').fetchall()
            view_text=c.execute("SELECT schemaname,viewname,definition FROM pg_views WHERE schemaname NOT IN ('pg_catalog','information_schema') AND schemaname !~ '^pg_' ORDER BY 1,2").fetchall()
            views={}
            for s,v,_ in view_text:
                q=sql.SQL('SELECT to_jsonb(d)::text AS j FROM {} d ORDER BY (to_jsonb(d)::text) COLLATE "C"').format(sql.Identifier(s,v))
                rows=[row[0] for row in c.execute(q)]
                catalog=c.execute("SELECT a.attname, pg_catalog.format_type(a.atttypid,a.atttypmod) FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE a.attnum>0 AND NOT a.attisdropped AND (n.nspname,c.relname)=(%s,%s) ORDER BY a.attnum",(s,v)).fetchall()
                options=c.execute("SELECT reloptions FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE (n.nspname,c.relname)=(%s,%s)",(s,v)).fetchone()[0]
                views[f'{s}.{v}']=(rows,catalog,sorted(options or []))
            totals=c.execute("""SELECT e.company_id, sum(l.debit),sum(l.credit) FROM accounting.journal_entry e JOIN accounting.journal_line l ON (l.company_id,l.entry_id)=(e.company_id,e.id) WHERE e.posting_state='posted' GROUP BY e.company_id ORDER BY e.company_id""").fetchall()
            return dict(tables=tables,seq=seq,policy=policy,views=views,totals=totals,view_text=view_text)

    def login_role(c,name,pw):
        c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(name),sql.Literal(pw)))
        c.execute(sql.SQL('GRANT diavifin_sage_reader TO {}').format(sql.Identifier(name)))

    def denied(c,q):
        try: c.execute(q)
        except psycopg.errors.InsufficientPrivilege: return
        raise AssertionError('Expected access rejection')

    def require_empty(c):
        assert scalar(c,"select count(*) from pg_namespace where nspname not in ('pg_catalog','information_schema','public') and nspname !~ '^pg_'")==0
        assert scalar(c,"select to_regclass('core.company') is null") is True

    with TemporaryDirectory(prefix='diavifin-pg-recovery-') as t:
        temp=Path(t)
        for name in ('keys','backup','scratch'): (temp/name).mkdir()
        os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(temp/'keys'/'vault.key')
        os.environ['DIAVIFIN_BACKUP_KEY_FILE']=str(temp/'keys'/'backup.key')
        init_key(); provision()
        archive=temp/'backup'/'synthetic.pgdfb'
        with cluster(temp/'source',SRC) as (port,pw,url):
            with connect(port,pw,SRC) as c:
                for m in MIGRATIONS: c.execute((ROOT/'database'/m).read_text())
                expected_scopes=[seed(c,1,Decimal('123.45')),seed(c,2,Decimal('98.76'))]
                for i,co in enumerate(expected_scopes,1):
                    c.execute('INSERT INTO accounting.sage_reader_scope(role_name,company_id) VALUES (%s,%s)',(f'synthetic_reader_{i}',co))
                before=snapshot(c)
                assert len(before['tables'])>100 and len(before['policy'])>0
            start=time.monotonic()
            created=native.create(archive,temp/'scratch',url)
            backup_seconds=round(time.monotonic()-start,3)
            assert created['status']=='encrypted_native_dump_verified' and not created['physical_restore_verified']
            assert archive.read_bytes().startswith(native.MAGIC)
        assert not (temp/'source'/'data'/'postmaster.pid').exists()
        assert not list((temp/'scratch').iterdir())
        with cluster(temp/'target',DST) as (port,pw,url):
            try: native.restore(archive,temp/'scratch',url)
            except ValueError as e: assert str(e).startswith('PostgreSQL client failed'), str(e)
            else: raise AssertionError('Missing roles should fail the restore')
            with connect(port,pw,DST) as c:
                require_empty(c)
                for role in ('diavifin_sage_reader','diavifin_ledger_projection_reader'):
                    c.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(role)))
            copy=temp/'backup'/'altered.pgdfb'
            data=bytearray(archive.read_bytes()); data[-17] ^= 1; copy.write_bytes(data)
            try: native.restore(copy,temp/'scratch',url)
            except InvalidTag: pass
            else: raise AssertionError('Altered archive accepted')
            with connect(port,pw,DST) as c: require_empty(c)
            start=time.monotonic()
            restored=native.restore(archive,temp/'scratch',url)
            restore_seconds=round(time.monotonic()-start,3)
            assert restored['native_restore_completed'] and not restored['production_authorized']
            with connect(port,pw,DST) as c:
                after=snapshot(c)
                textual_changes=[f'{l[0]}.{l[1]}' for l,r in zip(before['view_text'],after['view_text'],strict=True) if l!=r]
                left={k:v for k,v in before.items() if k!='view_text'}
                right={k:v for k,v in after.items() if k!='view_text'}
                assert left==right,[(key,len(left[key]),len(right[key])) for key in left if left[key]!=right[key]]
                assert [r[1:] for r in after['totals']]==[(Decimal('123.45'),Decimal('123.45')),(Decimal('98.76'),Decimal('98.76'))]
                grants=[]
                for n in (1,2):
                    login=f'synthetic_reader_{n}'; lgpw=secrets.token_hex(24)
                    login_role(c,login,lgpw); grants.append((login,lgpw))
                with connect(port,grants[0][1],DST,user=grants[0][0]) as viewer:
                    denied(viewer,'SELECT count(*) FROM accounting.account')
                c.execute('REVOKE ALL ON SCHEMA accounting FROM PUBLIC')
                c.execute('GRANT USAGE ON SCHEMA accounting TO diavifin_sage_reader')
                c.execute('GRANT SELECT ON accounting.account,accounting.sage_reader_scope TO diavifin_sage_reader')
                for n,(login,lgpw) in enumerate(grants,1):
                    with connect(port,lgpw,DST,user=login) as viewer:
                        perms=viewer.execute("select rolsuper,rolbypassrls,rolcreatedb,rolcreaterole from pg_roles where rolname=session_user").fetchone()
                        assert perms==(False,False,False,False)
                        assert viewer.execute('SELECT company_id,code FROM accounting.account ORDER BY code').fetchall()==[(expected_scopes[n-1],'5141000000'),(expected_scopes[n-1],'611100000'+str(n))]
                        assert viewer.execute('SELECT company_id FROM accounting.sage_reader_scope').fetchall()==[(expected_scopes[n-1],)]
                        denied(viewer,"UPDATE accounting.account SET name='wrong'")
                        denied(viewer,'SELECT count(*) FROM accounting.journal_line')
            try: native.restore(archive,temp/'scratch',url)
            except ValueError as e: assert 'not empty' in str(e)
            else: raise AssertionError('Restore overwrote non-empty DB')
        assert not (temp/'target'/'data'/'postmaster.pid').exists()
        assert not list((temp/'scratch').iterdir())
        evidence={'scope':'synthetic disposable PostgreSQL only','server_version':restored['server_version_num'], 'source_stopped_before_target_restoration':True,
                  'backup':created,'restore':restored,'archive_verified_on_separate_instance':True,'duration_seconds_local_only':{'backup':backup_seconds,'restore':restore_seconds},
                  'readback':{'tables':len(after['tables']),'rows':sum(v[0] for v in after['tables'].values()),'sequences':len(after['seq']),'views_columns_options_and_fixture_rows_equal':len(after['views']),'views_with_different_deparsed_text':textual_changes,'policies':len(after['policy']),'equal':True,'balances':after['totals']},
                  'missing_roles_atomic_rollback':True,'modified_archive_rejected':True,'nonempty_target_rejected':True,
                  'minimal_grants_restored_manually_for_test':True,'non_owner_company_isolation_passed':True,'reader_write_and_official_ledger_denied':True,
                  'scratch_plaintext_removed':True,'stopped_both_instances':True,'production_authorized':False}
    print(json.dumps(evidence,default=str,indent=2))


if __name__ == "__main__":
    main()

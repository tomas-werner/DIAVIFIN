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
from tools import v5_rc065_pg as native, v51_object_acl as acl

def main():
    args_parser = argparse.ArgumentParser(description=__doc__)
    args_parser.add_argument('--execute', action='store_true', required=True,
                             help='Acknowledge creation and cleanup of two disposable clusters')
    args_parser.add_argument('--server-bin', type=Path, required=True,
                             help='PostgreSQL server bin directory')
    args_parser.add_argument('--server-share', type=Path, required=True,
                             help='Server share directory containing postgres.bki')
    args_parser.add_argument('--server-libraries', type=Path,
                             help='Optional library directory for an isolated server installation')
    args_parser.add_argument('--client-bin', type=Path, required=True,
                             help='PostgreSQL client bin directory')
    args_parser.add_argument('--cumulative-sha', help='Exact checkout SHA for the 162-table cumulative recipe')
    args_parser.add_argument('--populated-history', action='store_true', help='Replay the isolated Cloud4 transaction fixtures before backup')
    args_parser.add_argument('--major', type=int, choices=(16,18), default=18,
                             help='Expected PostgreSQL server major version, default 18')
    args = args_parser.parse_args()
    if args.populated_history and not args.cumulative_sha:
        args_parser.error('Populated history requires an exact cumulative SHA.')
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
    cumulative = None
    if args.cumulative_sha:
        from tools.v51_cumulative_recovery import DATABASE, build
        cumulative = build(ROOT, args.cumulative_sha)
        SRC = DATABASE
    else:
        SRC='diavifin_test_normalized_recovery'
    history = None
    if args.populated_history:
        from tools import v51_cloud4_history as historical
        history = historical.prepare(ROOT, args.cumulative_sha, cumulative[2]['sql_sha256'])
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
                assert version // 10000 == args.major and address == '127.0.0.1/32'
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

    def parsed_views(c):
        # PostgreSQL may flatten nested AND/OR groups when reading a dump.
        # Reparse both sets once with the same server and search path. Do not
        # strip parentheses, names, constants or type casts by text replacement.
        # Only the definitions of our own isolated schema are used here.
        result = {}
        with c.transaction(force_rollback=True):
            c.execute('SET LOCAL search_path = pg_catalog')
            definitions = c.execute("""
                SELECT schemaname,viewname,definition FROM pg_views
                WHERE schemaname NOT IN ('pg_catalog','information_schema') AND schemaname !~ '^pg_'
                ORDER BY 1,2
            """).fetchall()
            for index,(namespace,name,definition) in enumerate(definitions):
                tmp = 'acl_view_reparse_'+str(index)
                c.execute(sql.SQL('CREATE TEMP VIEW {} AS ').format(sql.Identifier(tmp)) + sql.SQL(definition))
                value = scalar(c, "SELECT pg_get_viewdef(to_regclass(%s),false)", ('pg_temp.'+tmp,))
                assert value
                result[(namespace,name)] = sha256(value.encode()).hexdigest()
        assert len(result)==len(definitions)==28
        return result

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
            result = dict(tables=tables,seq=seq,policy=policy,views=views,totals=totals,view_text=view_text)
            if cumulative:
                # Compare structural inventories independently of the table contents.
                result['columns'] = c.execute("""
                    SELECT n.nspname,t.relname,a.attname,format_type(a.atttypid,a.atttypmod),
                           a.attnotnull,a.attidentity,a.attgenerated
                    FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
                    JOIN pg_attribute a ON a.attrelid=t.oid
                    WHERE t.relkind IN ('r','p') AND n.nspname !~ '^pg_'
                      AND n.nspname NOT IN ('information_schema','public')
                      AND a.attnum>0 AND NOT a.attisdropped
                    ORDER BY n.nspname,t.relname,a.attname""").fetchall()
                result['foreign_keys'] = c.execute("""
                    SELECT n.nspname,t.relname,x.conname,rn.nspname,rt.relname,
                           x.conkey,x.confkey,x.confupdtype,x.confdeltype,x.condeferrable,
                           x.condeferred,x.convalidated
                    FROM pg_constraint x JOIN pg_class t ON t.oid=x.conrelid
                    JOIN pg_namespace n ON n.oid=t.relnamespace
                    JOIN pg_class rt ON rt.oid=x.confrelid
                    JOIN pg_namespace rn ON rn.oid=rt.relnamespace
                    WHERE x.contype='f' AND n.nspname !~ '^pg_'
                      AND n.nspname NOT IN ('information_schema','public')
                    ORDER BY n.nspname,t.relname,x.conname""").fetchall()
                result['rls_flags'] = c.execute("""
                    SELECT n.nspname,t.relname,t.relrowsecurity,t.relforcerowsecurity
                    FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
                    WHERE t.relkind IN ('r','p') AND n.nspname !~ '^pg_'
                      AND n.nspname NOT IN ('information_schema','public')
                    ORDER BY n.nspname,t.relname""").fetchall()
                result['catalogue_counts'] = c.execute("""
                    SELECT (SELECT count(*) FROM configuration.form_definition),
                           (SELECT count(*) FROM configuration.form_field),
                           (SELECT count(*) FROM configuration.form_definition WHERE enabled)""").fetchone()
                assert set(tables)==set(cumulative[2]['tables'])
                assert len(result['columns'])==2507 and len(result['foreign_keys'])==778
                assert len(views)==28 and result['catalogue_counts']==(115,1645,107)
            return result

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

    def verify_object_restore(port, pw, original_archive, original_digest, expected):
        # A second empty database in our freshly created, loopback-only target.
        # No CLI switch to replay privileges on arbitrary dumps or targets.
        name = 'diavifin_test_restore_recovery_acl'
        with connect(port, pw, 'postgres') as admin:
            assert Path(scalar(admin, 'SHOW data_directory')).resolve() == (temp/'target'/'data').resolve()
            roles = admin.execute("""
                SELECT rolname,rolsuper,rolcanlogin,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls
                FROM pg_roles WHERE rolname<>current_user AND left(rolname,3)<>'pg_'
            """).fetchall()
            assert {r[0] for r in roles} == acl.ROLES and all(not any(r[1:]) for r in roles)
            admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        assert original_archive == temp/'backup'/'synthetic.pgdfb'
        assert native.digest(original_archive) == original_digest
        target = URL.create('postgresql+psycopg', username='diavifin_test', password=pw,
                            host='127.0.0.1', port=port, database=name, query={'sslmode':'disable'})
        u = native.url_for(target.render_as_string(hide_password=False), True)
        with TemporaryDirectory(dir=temp/'scratch') as path:
            work = Path(path)
            env = native.pg_env(u, work, False)
            native.inspect_db(u, env, empty=True)
            dump = work/'fixture.dump'
            native.decrypt_dump(original_archive, dump, native.read_key())
            native.run(['pg_restore', '--dbname', name, '--no-password', '--no-owner',
                        '--single-transaction', '--exit-on-error', '--no-tablespaces', str(dump)], env)
        with connect(port, pw, name) as other:
            assert parsed_views(other) == original_definitions
            observed = snapshot(other)
            assert all(observed[k] == value for k,value in before.items() if k != 'view_text')
            return acl.verify_restored(other, expected)

    with TemporaryDirectory(prefix='diavifin-pg-recovery-') as t:
        temp=Path(t)
        for name in ('keys','backup','scratch'): (temp/name).mkdir()
        os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(temp/'keys'/'vault.key')
        os.environ['DIAVIFIN_BACKUP_KEY_FILE']=str(temp/'keys'/'backup.key')
        init_key(); provision()
        archive=temp/'backup'/'synthetic.pgdfb'
        with cluster(temp/'source',SRC) as (port,pw,url):
            if history:
                history_steps = historical.populate(history, port, pw, temp/'fixture', CLIENT)
            with connect(port,pw,SRC) as c:
                if cumulative:
                    payload,catalogue,plan=cumulative
                    if not history:
                        c.execute('SET diavifin.v51_isolated_recipe = 1')
                        c.execute(payload.decode('utf-8'))
                    c.execute(catalogue.decode('utf-8'))
                    if history:
                        role_rows=c.execute("SELECT rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=ANY(%s) ORDER BY rolname",(list(plan['roles']),)).fetchall()
                    else:
                        role_rows=c.execute("SELECT rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname LIKE 'diavifin_%' AND rolname<>current_user ORDER BY rolname").fetchall()
                    assert tuple(r[0] for r in role_rows)==plan['roles'] and all(not any(r[1:]) for r in role_rows)
                else:
                    for m in MIGRATIONS: c.execute((ROOT/'database'/m).read_text())
                expected_scopes=[seed(c,1,Decimal('123.45')),seed(c,2,Decimal('98.76'))]
                for i,co in enumerate(expected_scopes,1):
                    c.execute('INSERT INTO accounting.sage_reader_scope(role_name,company_id) VALUES (%s,%s)',(f'synthetic_reader_{i}',co))
                if cumulative and not history:
                    # A non-login synthetic identity only; no real user or business data.
                    uid=scalar(c,"INSERT INTO core.app_user(external_subject,email,display_name) VALUES ('recovery_fixture','recovery@example.invalid','Synthetic recovery') RETURNING id")
                    c.execute("INSERT INTO cloud4.login_scope(login_name,user_id) VALUES ('recovery_fixture',%s)",(uid,))
                original_definitions=parsed_views(c)
                before=snapshot(c)
                if cumulative:
                    source_acl = acl.inventory(c)
                if history:
                    historical.snapshot(before['tables'])
                elif cumulative:
                    assert before['tables']['cloud4.login_scope'][0]==1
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
                roles = cumulative[2]['roles'] if cumulative else ('diavifin_sage_reader','diavifin_ledger_projection_reader')
                for role in roles:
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
                assert parsed_views(c)==original_definitions, 'Reparsed view definitions differ'
                after=snapshot(c)
                textual_changes=[f'{l[0]}.{l[1]}' for l,r in zip(before['view_text'],after['view_text'],strict=True) if l!=r]
                left={k:v for k,v in before.items() if k!='view_text'}
                right={k:v for k,v in after.items() if k!='view_text'}
                assert left==right,[(key,len(left[key]),len(right[key])) for key in left if left[key]!=right[key]]
                assert [r[1:] for r in after['totals'] if r[0] in expected_scopes]==[(Decimal('123.45'),Decimal('123.45')),(Decimal('98.76'),Decimal('98.76'))]
                if not history:
                    assert len(after['totals'])==2
                else:
                    history_comparison=historical.compare(before['tables'],after['tables'])
                if cumulative:
                    acl_result = verify_object_restore(port, pw, archive, created['sha256'], source_acl)
                grants=[]
                for n in (1,2):
                    login=f'synthetic_reader_{n}'; lgpw=secrets.token_hex(24)
                    login_role(c,login,lgpw); grants.append((login,lgpw))
                with connect(port,grants[0][1],DST,user=grants[0][0]) as viewer:
                    denied(viewer,'SELECT count(*) FROM accounting.account')
                c.execute('REVOKE ALL ON SCHEMA accounting FROM PUBLIC')
                if cumulative:
                    # pg_restore --no-acl is not an ACL restoration. Remove implicit
                    # PUBLIC routine execution before exposing even the recipe reader.
                    for namespace in ('accounting','cloud4'):
                        c.execute(sql.SQL('REVOKE EXECUTE ON ALL ROUTINES IN SCHEMA {} FROM PUBLIC').format(sql.Identifier(namespace)))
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
                        if cumulative:
                            denied(viewer,'SELECT count(*) FROM cloud4.login_scope')
                            assert not viewer.execute("SELECT has_schema_privilege(session_user,'cloud4','USAGE')").fetchone()[0]
                        # A revoked company must disappear even from an already
                        # connected reader. These are isolated autocommit sessions.
                        foreign=expected_scopes[2-n]
                        assert not viewer.execute('SELECT 1 FROM accounting.account WHERE company_id=%s',(foreign,)).fetchall()
                        denied(viewer,'DELETE FROM accounting.sage_reader_scope')
                        denied(viewer,'SET ROLE diavifin_test')
                        denied(viewer,'CREATE TABLE accounting.synthetic_forbidden(id integer)')
                        assert c.execute('DELETE FROM accounting.sage_reader_scope WHERE role_name=%s',(login,)).rowcount==1
                        assert not viewer.execute('SELECT company_id FROM accounting.account').fetchall()
                        assert not viewer.execute('SELECT company_id FROM accounting.sage_reader_scope').fetchall()
                        c.execute('INSERT INTO accounting.sage_reader_scope(role_name,company_id) VALUES (%s,%s)',(login,expected_scopes[n-1]))
                        assert viewer.execute('SELECT DISTINCT company_id FROM accounting.account').fetchall()==[(expected_scopes[n-1],)]
            if cumulative:
                for n,(login,lgpw) in enumerate(grants,1):
                    with connect(port,lgpw,'diavifin_test_restore_recovery_acl',user=login) as reader:
                        assert reader.execute('SELECT company_id,code FROM accounting.account ORDER BY code').fetchall()==[(expected_scopes[n-1],'5141000000'),(expected_scopes[n-1],'611100000'+str(n))]
                        denied(reader, "UPDATE accounting.account SET name='wrong'")
                        denied(reader, 'SELECT count(*) FROM accounting.journal_line')
                        denied(reader, 'SELECT count(*) FROM cloud4.login_scope')
                acl_result['isolated_readers_verified']=len(grants)
            try: native.restore(archive,temp/'scratch',url)
            except ValueError as e: assert 'not empty' in str(e)
            else: raise AssertionError('Restore overwrote non-empty DB')
        assert not (temp/'target'/'data'/'postmaster.pid').exists()
        assert not list((temp/'scratch').iterdir())
        evidence={'live_scope_revocations':len(grants),'scope':'synthetic disposable PostgreSQL only','server_version':restored['server_version_num'], 'source_stopped_before_target_restoration':True,
                  'backup':created,'restore':restored,'archive_verified_on_separate_instance':True,'duration_seconds_local_only':{'backup':backup_seconds,'restore':restore_seconds},
                  'readback':{'tables':len(after['tables']),'rows':sum(v[0] for v in after['tables'].values()),'sequences':len(after['seq']),'views_columns_options_and_fixture_rows_equal':len(after['views']),'views_with_different_deparsed_text':textual_changes,
                              'reparsed_view_definitions_equal':len(original_definitions),'policies':len(after['policy']),'equal':True,'balances':after['totals']},
                  'missing_roles_atomic_rollback':True,'modified_archive_rejected':True,'nonempty_target_rejected':True,
                  'minimal_grants_restored_manually_for_test':True,'non_owner_company_isolation_passed':True,'reader_write_and_official_ledger_denied':True,
                  'scratch_plaintext_removed':True,'stopped_both_instances':True,'production_authorized':False}
    if cumulative:
        evidence.update({'commit':cumulative[2]['commit'],
                         'scope':'cumulative 162-table synthetic disposable PostgreSQL only',
                         'sql_sha256':cumulative[2]['sql_sha256'],
                         'catalogue_sha256':cumulative[2]['catalogue_sha256'],
                         'technical_nologin_roles_recreated':len(cumulative[2]['roles']),
                         'preflight_checks':cumulative[2]['preflight_checks'],
                         'full_acl_replay_verified':False,
                         'separate_object_acl_restore':acl_result,
                         'cloud4_tables_compared':15,
                         'cloud4_nonempty_tables':sum(v[0]>0 for k,v in after['tables'].items() if k.startswith('cloud4.')),
                         'columns_compared':len(after['columns']),
                         'foreign_keys_compared':len(after['foreign_keys']),
                         'catalogue_counts':after['catalogue_counts']})
    if history:
        evidence.update({'scope':'populated_cloud4_disposable_recipe',
                         'ordered_sources_sha256':history['ordered_sources_sha256'],
                         'ordered_profile_sha256':history['ordered_profile_sha256'],
                         'historical_fixture_steps_passed':history_steps,
                         'historical_market_recipe_excluded':True,
                         'history_comparison':history_comparison})
    print(json.dumps(evidence,default=str,indent=2))


if __name__ == "__main__":
    main()

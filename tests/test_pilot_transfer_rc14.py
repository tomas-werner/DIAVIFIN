"""RC14 complete pilot transfer: synthetic fixture, SQLite readback/rollback;
optional dedicated PostgreSQL destination for actual cross-engine verification.
"""
import json,os,secrets,sqlite3,sys,tempfile,time
from pathlib import Path
from datetime import date
from urllib.parse import quote
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,event,inspect,select,text,func
from backend.server import app
from backend import collaboration as c,mfa
from backend.archive_key import init_key
from backend.backup import backup
from backend.restore_copy import verify
from backend.pilot_transfer import plan,verified_source,copy_into,recipe_url,transfer,verify_migration_login,check_preinstalled_target
from tests.test_records import row
from backend.pilot_reconciliation import reconcile
from backend.pg_recipe_url import supported_recipe_version

H={'X-DIAVIFIN-Request':'workspace'};BASE='/api/collab';PW='Synthetic-transfer-1!'

def sqlite_target(path):
    db=create_engine('sqlite:///'+str(path))
    @event.listens_for(db,'connect')
    def fk(conn,_):conn.execute('PRAGMA foreign_keys=ON')
    return db

def refuse(fn,kind=ValueError):
    try:fn()
    except kind:return
    raise AssertionError('Invalid operation accepted')

def main():
 with tempfile.TemporaryDirectory() as td:
    root=Path(td);source=root/'source.sqlite3';key=root/'archive.key'
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(source)
    os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(key);init_key()
    admin=c.create_account('transfer-admin','Synthetic reviewer',PW,True)
    editor=c.create_account('transfer-editor','Synthetic editor',PW)
    reader=c.create_account('transfer-reader','Synthetic filtered reader',PW)
    c.create_account('transfer-outsider','Synthetic outsider',PW)
    def login(name,otp=''):
        t=TestClient(app);r=t.post(BASE+'/login',headers=H,json={'login':name,'password':PW,'otp':otp});r.raise_for_status();return t
    a=login('transfer-admin');e=login('transfer-editor');v=login('transfer-reader');o=login('transfer-outsider')
    wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic migration'}).json()['id'];url=BASE+'/workspaces/'+wid;adm=BASE+'/admin/workspaces/'+wid
    for uid,role in [(editor,'editor'),(reader,'viewer')]:a.put(adm+'/members',headers=H,json={'user_id':uid,'role':role}).raise_for_status()
    def rr(rid,values,year='fy'):return row(rid,values,'co',year)
    def line(rid,key,typ,side,amount):return rr(rid,dict(snapshot_id='s',statement_type=typ,line_code='DF_'+key,line_label=key,side=side,unit='MAD',amount=str(amount)))
    state=c.empty_state();state['rows']={'core.company':[row('co',dict(code='CO',legal_name='Societe fictive \u00e9',currency_code='MAD'))],'core.fiscal_year':[rr('fy',dict(label='2025',start_date='2025-01-01',end_date='2025-12-31'),'')],'core.period':[rr('p',dict(fiscal_year_id='fy',period_type='year',label='2025',start_date='2025-01-01',end_date='2025-12-31'))],'accounting.statement_snapshot':[rr('s',dict(period_id='p',label='Situation',revision=1))],'accounting.statement_line':[line('sales','SALES','income_statement','income','1000.2500'),line('net','NET_PUB','income_statement','other','125.0000'),line('assets','ASSETS','balance_sheet','asset','800'),line('liabs','LIABS','balance_sheet','liability','800')]}
    e.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
    req=dict(revision=1,selections=[dict(snapshot_id='s',mapping={})],currency='MAD',config=dict(metrics=['SALES','MARGIN_NET'],custom=[]),title='Synthetic migration proof',notes='Partial source',anchor_year='fy')
    r=e.post(url+'/financial-reports',headers=H,json=req);r.raise_for_status();rid=r.json()['report_id']
    raw=b'%PDF-1.7\nSynthetic file transfer test\n%%EOF';md=dict(name='preuve.pdf',category='invoice',scope='team',year_id='fy',record_id='sales',reference='F-SYN')
    r=e.post(url+'/vault',content=raw,headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps(md),safe='')});r.raise_for_status();did=r.json()['id']
    r=a.post(url+'/team',headers=H,json=dict(title='Synthetic task',mission='Review',description='Check',assignee=editor,due_on=date.today().isoformat(),priority='normal'));r.raise_for_status();tid=r.json()['id']
    a.put(adm+'/members/'+reader+'/read-policy',headers=H,json={'mode':'filtered','approved_only':False,'forms':{'accounting.statement_line':['amount']}}).raise_for_status()
    a.put(adm+'/members/'+reader+'/write-policy',headers=H,json={'restricted':True,'families':{}}).raise_for_status()
    a.put(adm+'/workflow-policy',headers=H,json={'expected_version':0,'rules':{'accounting.journal_entry':{'reviewers':[admin],'approvers':[admin],'distinct':False}},'reason':'Synthetic transfer policy'}).raise_for_status()
    secret=secrets.token_bytes(20);old=int(time.time())-60
    mfa.enroll('transfer-admin',PW,secret,mfa.code_at(secret,old//30),old)
    a=login('transfer-admin',mfa.code_at(secret,int(time.time())//30));current=a.get(url).json();revision=current['revision']
    assert TestClient(app).post(BASE+'/login',headers=H,json={'login':'transfer-outsider','password':'Incorrect-synthetic-password'}).status_code==401
    # One source data copy contains all 19 physical tables, incl. proof, vault,
    # MFA and ACL data. Original sessions remain usable after a dry run.
    report=plan(source);assert len(report['tables'])==19 and report['tables']['pilot_sessions']==0 and report['sessions_revoked_in_candidate']>=4
    assert report['source_integrity']['workflow_versions_verified']==1 and report['source_integrity']['financial_proofs_verified']==1 and report['source_integrity']['documents_verified']==1 and report['source_integrity']['mfa_credentials_verified']==1
    assert e.get(url).status_code==200
    for name,n in report['tables'].items():
        if name!='pilot_sessions':assert n>0,name
    print('PASS: full 19-table source inspection, source untouched, proof, vault, MFA and ACL verified',flush=True)
    for bad in ['postgresql+psycopg://u:p@localhost/production','postgresql+psycopg://u:p@server/diavifin_test_x','postgresql+psycopg://u:p@localhost/diavifin_test_x?host=evil','postgresql+psycopg://u:p@localhost/diavifin_test_x?options=-csearch_path=evil','sqlite:///test.db']:
        refuse(lambda:recipe_url(bad))
    assert recipe_url('postgresql+psycopg://u:p@127.0.0.1/diavifin_test_x').database=='diavifin_test_x'
    assert recipe_url('postgresql+psycopg://u:p@db.example/diavifin_test_x?sslmode=verify-full').host=='db.example'
    # No target write without explicit opt-in.
    os.environ.pop('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST',None) if not os.getenv('DIAVIFIN_TEST_DATABASE_URL') else None
    if not os.getenv('DIAVIFIN_TEST_DATABASE_URL'):refuse(lambda:transfer(source,'postgresql+psycopg://u:p@localhost/diavifin_test_x'))
    db=sqlite_target(root/'target.sqlite3')
    with verified_source(source) as (src,_):
        copied=copy_into(src,db);assert copied['tables']==report['tables'] and copied['readback_match']
        contents=copied['verified_contents']
        assert contents['workspace_histories']==report['source_integrity']['workspaces']
        assert contents['documents']==contents['mfa_credentials']==1
        assert contents['access_coverage']['active_memberships']>0
        refuse(lambda:copy_into(src,db))
        # Simulate a post-copy validation failure after all 19 tables were
        # inserted. Neither schema nor rows may survive a failed readback.
        from unittest.mock import patch
        invalid=sqlite_target(root/'invalid-readback.sqlite3')
        try:
            with patch('backend.pilot_transfer.verify_contents',side_effect=ValueError('Invalid readback')):
                refuse(lambda:copy_into(src,invalid))
            assert not inspect(invalid).get_table_names()
        finally:invalid.dispose()
        # Deliberate SQL failure after some inserts: both data and created schema
        # must rollback, including a partially populated destination.
        broken=sqlite_target(root/'rollback.sqlite3')
        @event.listens_for(broken,'before_cursor_execute')
        def crash(conn,cursor,statement,parameters,context,executemany):
            if statement.startswith('INSERT INTO pilot_record_events'):raise RuntimeError('Synthetic injected error')
        refuse(lambda:copy_into(src,broken),RuntimeError)
        with broken.connect() as con:assert inspect(con).get_table_names()==[]
        broken.dispose()
    with sqlite3.connect(root/'target.sqlite3') as con:assert verify(con)['financial_proofs_verified']==1
    parity=reconcile(source,db);assert parity['content_parity'] and parity['tables_matched']==19 and parity['sessions_empty']
    print('PASS: independent post-transfer parity of all 19 tables on local target',flush=True)
    # Reject source corruption, unexpected columns and SQLite invalid booleans.
    bad=root/'bad.sqlite3';backup(source,bad)
    with sqlite3.connect(bad) as con:con.execute('UPDATE pilot_vault_documents SET ciphertext=?',(b'tamper',));con.commit()
    refuse(lambda:plan(bad))
    for label,statement in [
            ('role', "UPDATE pilot_memberships SET role='unknown'"),
            ('depositor', "UPDATE pilot_vault_events SET actor_id=(SELECT id FROM pilot_users "
                          "WHERE id<>pilot_vault_events.actor_id LIMIT 1) WHERE action='deposit'")]:
        altered=root/(label+'.sqlite3')
        backup(source,altered)
        with sqlite3.connect(altered) as con:assert con.execute(statement).rowcount>0
        refuse(lambda:plan(altered))
    drift=root/'drift.sqlite3';backup(source,drift)
    with sqlite3.connect(drift) as con:con.execute('ALTER TABLE pilot_users ADD COLUMN unsupported TEXT');con.commit()
    refuse(lambda:plan(drift))
    for i, ddl in enumerate((
            "CREATE TRIGGER unexpected AFTER DELETE ON pilot_sessions BEGIN UPDATE pilot_users SET admin=1; END",
            "CREATE VIEW unexpected AS SELECT id FROM pilot_users")):
        changed=root/f'object-{i}.sqlite3';backup(source,changed)
        with sqlite3.connect(changed) as altered_conn:altered_conn.execute(ddl)
        original=changed.read_bytes()
        refuse(lambda:plan(changed))
        assert changed.read_bytes()==original
    bad_bool=root/'bool.sqlite3';backup(source,bad_bool)
    with sqlite3.connect(bad_bool) as con:con.execute('UPDATE pilot_users SET active=2');con.commit()
    refuse(lambda:plan(bad_bool))
    long_text=root/'long.sqlite3';backup(source,long_text)
    with sqlite3.connect(long_text) as con:con.execute('UPDATE pilot_users SET name=?',('X'*161,));con.commit()
    refuse(lambda:plan(long_text))
    print('PASS: target emptiness, strict types/schema, tampered source refusal, exact readback, atomic rollback',flush=True)
    # Optional real PostgreSQL test: same source, independent empty target.
    pg=os.getenv('DIAVIFIN_TEST_DATABASE_URL')
    if pg:
        prepared=create_engine(recipe_url(pg),hide_parameters=True)
        try:
            with prepared.begin() as con:
                assert not inspect(con).get_table_names(schema='public')
                c.meta.create_all(con)
                before=con.execute(text("SELECT oid FROM pg_class WHERE oid='public.pilot_users'::regclass")).scalar_one()
            refuse(lambda:transfer(source,pg))
            with verified_source(source) as (src,_):
                @event.listens_for(prepared,'before_cursor_execute')
                def inject_failure(conn,cursor,statement,parameters,context,executemany):
                    if statement.startswith('INSERT INTO pilot_record_events'):
                        raise RuntimeError('Synthetic interrupted preinstalled copy')
                try:
                    refuse(lambda:copy_into(src,prepared,recipe_url(pg).database,preinstalled_empty=True),RuntimeError)
                finally:
                    event.remove(prepared,'before_cursor_execute',inject_failure)
            with prepared.connect() as con:
                assert len(inspect(con).get_table_names(schema='public'))==19
                assert all(con.execute(select(t).limit(1)).first() is None for t in c.meta.sorted_tables)
            # Keep the application role append-only on workflow policies.
            # Prepare a separate direct LOGIN for migration, with version-specific
            # lock privilege, in this disposable cluster only.
            from psycopg import connect,sql
            u=recipe_url(pg)
            owner_dsn=u.set(drivername='postgresql').render_as_string(hide_password=False)
            migration_role='diavifin_rc14_loader'
            migration_pw=secrets.token_urlsafe(32)
            with prepared.begin() as con:
                refuse(lambda:verify_migration_login(con,c.meta))
                version=con.execute(text("SELECT current_setting('server_version_num')::int")).scalar_one()
            lock_privilege='MAINTAIN' if version>=170000 else 'UPDATE'
            with connect(owner_dsn,autocommit=True) as owner:
                owner.execute((Path(__file__).resolve().parents[1]/'database/RC14_pilot_runtime_grants.sql').read_text(),prepare=False)
                owner.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(migration_role),sql.Literal(migration_pw)))
                owner.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(u.database),sql.Identifier(migration_role)))
                owner.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(sql.Identifier(migration_role)))
                owner.execute(sql.SQL('GRANT SELECT, INSERT, {} ON ALL TABLES IN SCHEMA public TO {}').format(sql.SQL(lock_privilege),sql.Identifier(migration_role)))
            migration_url=u.set(username=migration_role,password=migration_pw)
            migration_dsn=migration_url.render_as_string(hide_password=False)
            refuse(lambda:check_preinstalled_target(pg))
            preflight=check_preinstalled_target(migration_dsn)
            assert preflight['status']=='empty_target_preflight_passed' and preflight['tables_checked']==19
            assert preflight['read_only'] and preflight['empty_target'] and preflight['restricted_migration_login']
            assert not preflight['exclusive_locks_tested'] and not preflight['transfer_executed']
            with prepared.connect() as con:
                assert all(con.execute(select(t).limit(1)).first() is None for t in c.meta.sorted_tables)
            migration_engine=create_engine(migration_url,hide_parameters=True)
            try:
                # Table grants alone cannot detect delegation on a single column.
                with connect(owner_dsn,autocommit=True) as owner:
                    for grant,revoke in (
                        ('SELECT (name) ON pilot_users TO diavifin_rc14_loader WITH GRANT OPTION',
                         'SELECT (name) ON pilot_users FROM diavifin_rc14_loader'),
                        ('REFERENCES (id) ON pilot_users TO diavifin_rc14_loader',
                         'REFERENCES (id) ON pilot_users FROM diavifin_rc14_loader'),
                        ('diavifin_pilot_runtime TO diavifin_rc14_loader WITH INHERIT FALSE, SET TRUE',
                         'diavifin_pilot_runtime FROM diavifin_rc14_loader'),
                    ):
                        owner.execute('GRANT '+grant)
                        with migration_engine.begin() as con:
                            refuse(lambda:verify_migration_login(con,c.meta))
                        owner.execute('REVOKE '+revoke)
                with migration_engine.begin() as con:
                    verify_migration_login(con,c.meta)
                    assert con.execute(text("SELECT current_user=session_user")).scalar_one()
                actual=transfer(source,migration_dsn,preinstalled_empty=True)
                refuse(lambda:check_preinstalled_target(migration_dsn))
            finally:
                migration_engine.dispose()
            assert actual['tables']==report['tables'] and actual['target_dialect']=='postgresql' and actual['preinstalled_empty_target']
            assert actual['verified_contents']==contents
            print('PASS: dedicated restricted migration LOGIN, version-specific exclusive lock and exact readback',flush=True)
            with prepared.connect() as con:
                assert before==con.execute(text("SELECT oid FROM pg_class WHERE oid='public.pilot_users'::regclass")).scalar_one()
            refuse(lambda:transfer(source,pg,preinstalled_empty=True))
            refuse(lambda:transfer(source,pg))
        finally:
            prepared.dispose()
        from psycopg import connect,sql
        from backend.postgres_readiness import inspect_runtime
        u=recipe_url(pg)
        owner_dsn=u.set(drivername='postgresql').render_as_string(hide_password=False)
        # The entire cluster is synthetic and disposable. Run the proposed grant
        # script, then create a distinct non-privileged LOGIN with random secret.
        role='diavifin_rc14_app';pw=secrets.token_urlsafe(32)
        with connect(owner_dsn,autocommit=True) as owner:
            owner.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(role),sql.Literal(pw)))
            owner.execute(sql.SQL('GRANT diavifin_pilot_runtime TO {}').format(sql.Identifier(role)))
        target=create_engine(u.set(username=role,password=pw),hide_parameters=True,pool_pre_ping=True)
        with target.begin() as conn:
            refuse(lambda:verify_migration_login(conn,c.meta))
        with target.begin() as conn:
            diag=inspect_runtime(conn,u.database);assert diag['recipe_runtime_ready'],diag
            version=conn.execute(text("SELECT current_setting('server_version_num')::int")).scalar_one()
            assert supported_recipe_version(version)
        with connect(owner_dsn,autocommit=True) as owner:
            grants=['UPDATE (reason) ON pilot_workflow_policies','REFERENCES (id) ON pilot_users']
            if version>=170000:grants.append('MAINTAIN ON pilot_users')
            for grant in grants:
                owner.execute('GRANT '+grant+' TO diavifin_rc14_app')
                with target.begin() as conn:
                    assert not inspect_runtime(conn,u.database)['recipe_runtime_ready']
                owner.execute('REVOKE '+grant+' FROM diavifin_rc14_app')
        with target.begin() as conn:
            assert inspect_runtime(conn,u.database)['recipe_runtime_ready']
        parity=reconcile(source,target,u.database);assert parity['content_parity'] and parity['tables_matched']==19 and parity['target_dialect']=='postgresql'
        # Same-count content drift must fail parity under the real runtime role.
        with target.begin() as conn:
            before_name=conn.execute(text("SELECT name FROM pilot_users WHERE id=:uid"),{'uid':editor}).scalar_one()
            conn.execute(text("UPDATE pilot_users SET name='Synthetic parity divergence' WHERE id=:uid"),{'uid':editor})
        try:
            mismatch=reconcile(source,target,u.database)
            assert not mismatch['content_parity'] and mismatch['tables_matched']==18
            assert {row['table'] for row in mismatch['tables'] if not row['content_match']}=={'pilot_users'}
            with target.connect() as conn:
                assert conn.execute(text("SELECT name FROM pilot_users WHERE id=:uid"),{'uid':editor}).scalar_one()=='Synthetic parity divergence'
        finally:
            with target.begin() as conn:
                conn.execute(text('UPDATE pilot_users SET name=:name WHERE id=:uid'),{'name':before_name,'uid':editor})
        assert reconcile(source,target,u.database)['content_parity']
        print('PASS: independent read-only PostgreSQL post-transfer parity, same-count drift and restored parity',flush=True)
        # Explicitly verify denial of schema mutation under real runtime login.
        from sqlalchemy.exc import DBAPIError
        with target.begin() as conn:
            refuse(lambda:conn.execute(text('CREATE TABLE public.rc14_forbidden(id integer)')),DBAPIError)
        with target.begin() as conn:
            refuse(lambda:conn.execute(text('DELETE FROM public.pilot_workflow_policies WHERE false')),DBAPIError)
        # Startup must not use CREATE privileges if the full schema already exists.
        from backend.schema_guard import bootstrap
        assert bootstrap(target,c.meta)['compatible']
        db.dispose()
    else:target=db
    # Switch ONLY this isolated process to the candidate, not a deployment.
    c._engine.dispose();c._engine=target
    for old_client in (a,e,v,o):assert old_client.get(BASE+'/me').status_code==401
    e2=login('transfer-editor');v2=login('transfer-reader');o2=login('transfer-outsider')
    # TOTP replay is preserved; use the next counter for legitimate fresh login.
    # Timestamp may cross a window; assert replay of the actual persisted counter.
    with target.connect() as con:counter=con.execute(select(c.mfa_credentials.c.last_counter)).scalar_one()
    stale=TestClient(app).post(BASE+'/login',headers=H,json={'login':'transfer-admin','password':PW,'otp':mfa.code_at(secret,counter)});assert stale.status_code==401
    a2=login('transfer-admin',mfa.code_at(secret,max(counter+1,int(time.time())//30)));assert a2.get(url).json()['revision']==revision
    assert a2.get(adm+'/workflow-policy').json()['policy']['version']==1
    assert e2.get(url+'/vault/'+did+'/download').content==raw
    assert e2.get(url+'/financial-reports/'+rid+'/dependency').json()['state']=='current'
    assert e2.get(url+'/team?view=mine').json()['items'][0]['id']==tid
    assert v2.get(url).status_code==403 and v2.get(url+'/filtered/records?form_code=accounting.statement_line').json()['total']==4 and o2.get(url).status_code==404
    # Continue normal work on the isolated copy; disjoint concurrent inserts
    # at the same base revision must merge, not overwrite each other.
    from concurrent.futures import ThreadPoolExecutor
    import threading
    barrier=threading.Barrier(2)
    def write(client,i):
        payload={'base_revision':revision,'changes':[{'form_code':'core.establishment','expected_revision':None,'record':rr('after-'+str(i),dict(code='AFTER'+str(i),name='Synthetic post-copy site '+str(i)), '')}]}
        barrier.wait(timeout=5);r=client.patch(url+'/records',headers=H,json=payload);r.raise_for_status();return r.json()['revision']
    with ThreadPoolExecutor(2) as pool:
        one=pool.submit(write,e2,1);two=pool.submit(write,a2,2);assert sorted([one.result(),two.result()])==[revision+1,revision+2]
    assert {r['id'] for r in a2.get(url).json()['state']['rows']['core.establishment']}=={'after-1','after-2'}
    with sqlite3.connect(source) as original:
        assert original.execute('SELECT revision FROM pilot_workspaces WHERE id=?',(wid,)).fetchone()[0]==revision
    print('PASS: post-copy fresh login, preserved MFA replay counter, data, vault, financial proof, team, isolation and concurrent writes; dialect='+target.dialect.name,flush=True)
    c._engine.dispose();c._engine=None
if __name__=='__main__':main()

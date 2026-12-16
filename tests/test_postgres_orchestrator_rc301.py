"""RC30.1: local orchestration tests only; fake command responses never prove PG."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools import recipe_postgres_rc301 as r
from tools.recipe_failure_diagnostic import diagnostic_line, parse_diagnostics, execution_stage

# Failure evidence must retain a fixed code/category, never the secret message.
class OperationalError(Exception):
    sqlstate = '28P01'
err = OperationalError('password authentication failed: PRIVATE-SECRET-DO-NOT-LOG')
line = diagnostic_line('cloud4_client', err)
assert 'PRIVATE-SECRET' not in line
assert parse_diagnostics(line) == [{'stage':'cloud4_client','exception':'OperationalError','driver_exception':'OperationalError','sqlstate':'28P01','category':'authentication_failed'}]
assert parse_diagnostics(diagnostic_line('cloud4_direct'))[0]['category'] == 'ok'
assert parse_diagnostics('DIAVIFIN_PG_DIAG cloud4_client SECRET other none unknown') == []
assert parse_diagnostics('DIAVIFIN_PG_DIAG cloud4_client other other SECRET unknown') == []
assert parse_diagnostics('DIAVIFIN_PG_DIAG cloud4_client other other none SECRET') == []
from types import SimpleNamespace
class InsufficientPrivilege(Exception):
    sqlstate='42501'
    diag=SimpleNamespace(message_primary='permission denied for schema accounting')
e=InsufficientPrivilege('permission denied for schema accounting; SECRET')
e.recipe_stage='cloud4_sql_command'
assert execution_stage(e)=='cloud4_sql_command'
p=diagnostic_line(execution_stage(e),e)
assert 'SECRET' not in p and parse_diagnostics(p)[0]['category']=='permission_schema_accounting'
e.diag=SimpleNamespace(message_primary='permission denied for table SECRET')
assert parse_diagnostics(diagnostic_line('cloud4_sql_command',e))[0]['category']=='permission_table_other'
e.recipe_stage='SECRET'
assert execution_stage(e)=='cloud4_sql_missing'


GOOD = {'database_is_disposable':True,'server_version_num':160005,'encoding':'UTF8','schemas':19,'tables':147,'foreign_keys':720,'rls_expected':12,'sage_views_expected':6,'production_authorized':False,'fk_without_complete_btree_prefix':525}
GOOD.update({k:0 for k in ('unvalidated_constraints','unvalidated_domain_constraints','disabled_triggers','invalid_indexes','rls_missing','sage_views_missing_protection','pilot_tables_in_normalized')})
assert r.catalog_ok(GOOD)
assert r.catalog_ok({**GOOD,'server_version_num':180007},18)
assert not r.catalog_ok(GOOD,18) and not r.catalog_ok({**GOOD,'server_version_num':180007})
assert r.runner_major('native18')==18 and r.native_bin(18)==Path('/usr/lib/postgresql/18/bin')
assert ('psql','database/RC321_reconciliation_audit.sql') in r.PROFILES['unified'][1]
assert ('python','tests/test_cloud_projection_rc325a.py','--postgres') in r.PROFILES['cloud-projection'][1]
assert ('psql','database/migrations/025_cloud4_transaction_recipe.sql') in r.PROFILES['cloud-journal'][1]
assert ('psql','database/migrations/026_cloud7_relation_indexes.sql') in r.PROFILES['cloud-journal'][1]
assert ('psql','database/RC_CLOUD7_relation_test.sql') in r.PROFILES['cloud-journal'][1]
assert ('python','tests/test_cloud_journal_rc325a.py','--postgres') in r.PROFILES['cloud-journal'][1]
assert ('psql','integrations/neutral/v5_preferences/01_INSTALL_RECETTE.sql') in r.PROFILES['cloud-journal'][1]
assert ('python','tests/test_normalized_preferences_v5alpha.py','--postgres') in r.PROFILES['cloud-journal'][1]
assert ('psql','integrations/neutral/v5_references/01_INSTALL_RECETTE.sql') in r.PROFILES['cloud-journal'][1]
assert ('python','tests/test_normalized_references_v5alpha.py','--postgres') in r.PROFILES['cloud-journal'][1]
assert ('psql','integrations/neutral/v5_accounting_setup/01_INSTALL_RECETTE.sql') in r.PROFILES['cloud-journal'][1]
assert ('python','tests/test_normalized_accounting_setup_v5alpha.py','--postgres') in r.PROFILES['cloud-journal'][1]
assert ('psql','integrations/neutral/v5_accounting_approval/01_INSTALL_RECETTE.sql') in r.PROFILES['cloud-journal'][1]
assert ('python','tests/test_normalized_accounting_approval_v5alpha.py','--postgres') in r.PROFILES['cloud-journal'][1]
assert ('psql','integrations/neutral/v5_numbered_journal/01_INSTALL_RECETTE.sql') in r.PROFILES['cloud-journal'][1]
assert ('python','tests/test_normalized_numbered_journal_v5alpha.py','--postgres') in r.PROFILES['cloud-journal'][1]
assert r.PROFILES['cloud-journal'][1].index(('psql','integrations/neutral/v5_numbered_journal/01_INSTALL_RECETTE.sql')) < r.PROFILES['cloud-journal'][1].index(('python','tests/test_cloud_journal_rc325a.py','--postgres'))
assert r.PROFILES['cloud-journal'][1].index(('psql','integrations/neutral/v5_accounting_setup/01_INSTALL_RECETTE.sql')) < r.PROFILES['cloud-journal'][1].index(('python','tests/test_cloud_journal_rc325a.py','--postgres'))
for key,value in [('database_is_disposable',False),('server_version_num',150005),('encoding','LATIN1'),('schemas',18),('tables',146),('foreign_keys',719),('rls_expected',11),('rls_missing',1),('sage_views_missing_protection',1),('invalid_indexes',1),('pilot_tables_in_normalized',1),('production_authorized',True)]:
    assert not r.catalog_ok({**GOOD,key:value}),key
assert not r.catalog_ok({})
assert r.catalog_ok({**GOOD,'fk_without_complete_btree_prefix':1000})
raw={'DIAVIFIN_DATABASE_URL':'real-secret','DIAVIFIN_TEST_DATABASE_URL':'real-secret','PGHOST':'remote','PGSERVICE':'live','PGOPTIONS':'-c search_path=bad','POSTGRES_PASSWORD':'secret','COMPOSE_FILE':'evil','DOCKER_HOST':'tcp://remote','DATABASE_URL':'secret','PYTHONOPTIMIZE':'1','BASH_ENV':'evil','PATH':'/usr/bin'}
assert r.clean_environment(raw)=={'PATH':'/usr/bin'}
with tempfile.TemporaryDirectory() as td:
    env=r.env_for(r.clean_environment(raw),'normalized',55439,'a'*48,td)
    assert 'DIAVIFIN_TEST_DATABASE_URL' not in env and env['PGHOST']=='127.0.0.1' and env['PGDATABASE']=='diavifin_test_rc301_normalized'
    assert env['DIAVIFIN_DATABASE_URL'].startswith('sqlite:///')
    env2=r.env_for({},'reporting',55439,'a'*48,td)
    assert env2['DIAVIFIN_TEST_DATABASE_URL'].endswith('/diavifin_test_rc301_reporting')
    import re
    for profile in r.PROFILES:
        generated=r.env_for({},profile,55439,'a'*48,td)
        assert re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}',generated['PGDATABASE'])
        if 'DIAVIFIN_TEST_DATABASE_URL' in generated:
            assert generated['DIAVIFIN_TEST_DATABASE_URL'].endswith('/'+generated['PGDATABASE'])
    assert r.env_for({},'external-batches',55439,'a'*48,td)['PGDATABASE'].endswith('_external_batches')
    assert r.env_for({},'v5-sage-incremental',55439,'a'*48,td)['PGDATABASE']=='diavifin_test_sage_incremental'
    alloc=r.env_for({},'v5-actual-allocation',55439,'a'*48,td)
    assert alloc['PGDATABASE']=='diavifin_test_actual_allocation'
    assert alloc['DIAVIFIN_ALLOCATION_PROJECTION_TEST_URL'].endswith('@127.0.0.1:55439/diavifin_test_allocation_projection')
    assert alloc['DIAVIFIN_ALLOCATION_NORMALIZED_TEST_URL'].endswith('@127.0.0.1:55439/diavifin_test_allocation_normalized')
    assert 'DIAVIFIN_ALLOCATION_PROJECTION_TEST_URL' not in env2
    assert ('bash','database/recipe_v5_actual_allocation.sh') in r.PROFILES['v5-actual-allocation'][1]
    from tests.recipe_storage_v51 import local_url
    for name, file, option in (
        ('v51-load','test_load_rc303.py','--postgres'),
        ('v51-sage','test_sage_ten_digit_roundtrip_v51.py','--postgres'),
        ('v51-sage-projection','test_sage_ten_digit_roundtrip_v51.py','--projection'),
    ):
        assert r.PROFILES[name][1][-1] == ('python','tests/'+file,option)
        case = r.env_for({},name,55439,'a'*48,td)
        url = case['DIAVIFIN_TEST_DATABASE_URL']
        with patch.dict(os.environ,case,clear=True):
            assert local_url(name).database == case['PGDATABASE']
        for change in (
            {'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'0'},
            {'DIAVIFIN_TEST_DATABASE_URL':''},
            {'DIAVIFIN_TEST_DATABASE_URL':url.replace('127.0.0.1','localhost')},
            {'DIAVIFIN_TEST_DATABASE_URL':url.replace(case['PGDATABASE'],'diavifin_test_other')},
            {'DIAVIFIN_TEST_DATABASE_URL':url+'?sslmode=disable'},
            {'PGHOSTADDR':'192.0.2.1'}, {'PGSERVICE':'other'}, {'PGOPTIONS':'-c search_path=test'},
        ):
            with patch.dict(os.environ,{**case,**change},clear=True):
                try: local_url(name)
                except (RuntimeError, ValueError): pass
                else: raise AssertionError('Unexpected PostgreSQL recipe target')
    for name in ['production','../../x']:
        try:r.env_for({},name,55439,'a'*48,td);raise AssertionError('unsafe profile')
        except ValueError:pass
    for port in [0,80,65536]:
        try:r.env_for({},'pilot',port,'a'*48,td);raise AssertionError('unsafe port')
        except ValueError:pass

CHECKS={'programs':{'docker':True,'psql':True,'bash':True,'node':True},'modules':{'psycopg':True},'local_docker_socket':True}
class Fake:
    def __init__(self,fail=None,bad_identity=False,empty_readback=False):self.calls=[];self.fail=fail;self.bad_identity=bad_identity;self.empty_readback=empty_readback
    def __call__(self,cmd,env,timeout):
        self.calls.append((cmd.copy(),env.copy()))
        if self.fail and self.fail in cmd:return subprocess.CompletedProcess(cmd,1,'LEAK '+env.get('PGPASSWORD','secret'),'SECRET')
        if cmd[0]=='psql' and '-c' in cmd:
            query=cmd[-1]
            if 'server_version_num' in query:stdout='other|diavifin_test|160005|UTF8' if self.bad_identity else 'diavifin_test_rc301_admin|diavifin_test|160005|UTF8'
            elif query=='SELECT current_database()':stdout=env['PGDATABASE']
            elif query.startswith('SELECT count(*)'):stdout='0' if self.empty_readback else '2'
            else:stdout=''
        elif cmd[0]=='psql' and cmd[-1].endswith('RC301_catalog_audit.sql'):stdout=json.dumps(GOOD)
        else:stdout='PASS simulated command, not actual PG'
        return subprocess.CompletedProcess(cmd,0,stdout,'')

with patch.object(r,'prerequisites',return_value=CHECKS),patch.object(r,'execute',side_effect=AssertionError('plan must not execute')):
    plan=r.run(list(r.PROFILES));assert plan['status']=='plan_only' and not plan['postgresql_connected'] and not plan['all_profiles_passed']
with patch.object(r,'prerequisites',return_value={**CHECKS,'local_docker_socket':False}),patch.object(r,'execute',side_effect=AssertionError('blocked must not execute')):
    report=r.run(['normalized'],True);assert report['status']=='blocked_missing_prerequisites' and report['steps']==[]

# Simulate the complete workflow, including explicit isolated databases and cleanup.
# No process, socket, SQL server or Docker is used for these fake responses.
def scenario(fake,profiles):
    with patch.object(r,'prerequisites',return_value=CHECKS),patch.object(r,'free_loopback_port',return_value=55439),patch.object(r,'launch',side_effect=fake),patch.dict(os.environ,raw),contextlib.redirect_stdout(io.StringIO()) as output:
        report=r.run(profiles,True)
    assert 'SECRET' not in output.getvalue() and 'real-secret' not in json.dumps(report)
    assert report['production_authorized'] is False
    return report
fake=Fake();report=scenario(fake,list(r.PROFILES));assert report['all_profiles_passed'] and report['cleanup_passed']
assert r.steps_complete(report,list(r.PROFILES))
assert fake.calls[-1][0][-3:]==['down','--volumes','--remove-orphans']
assert len({env['PGDATABASE'] for cmd,env in fake.calls if cmd[0]=='psql'})==len(r.PROFILES)+1
assert len([cmd for cmd,env in fake.calls if cmd[0]=='psql' and cmd[-1].startswith('CREATE DATABASE ')])==len(r.PROFILES)
assert all(env.get('PGHOST','127.0.0.1')=='127.0.0.1' for cmd,env in fake.calls)
assert all('real-secret' not in str(env) and 'PYTHONOPTIMIZE' not in env for cmd,env in fake.calls)
assert not any('DIAVIFIN_TEST_DATABASE_URL' in env for cmd,env in fake.calls if env.get('PGDATABASE')=='diavifin_test_rc301_normalized')
assert all('unix:///var/run/docker.sock' in cmd for cmd,env in fake.calls if cmd[0]=='docker')
fake=Fake(fail='database/migrations/020_integrity_RC261.sql');report=scenario(fake,['normalized','pilot']);assert report['status']=='incomplete_or_failed' and report['profiles_passed']==['pilot'] and report['cleanup_passed']
fake=Fake(bad_identity=True);report=scenario(fake,['pilot']);assert not report['postgresql_connected'] and report['cleanup_passed'] and not any('CREATE DATABASE' in str(cmd) for cmd,env in fake.calls)
fake=Fake(empty_readback=True);report=scenario(fake,['pilot']);assert report['profiles_passed']==[] and report['status']=='incomplete_or_failed'
fake=Fake(fail='down');report=scenario(fake,['pilot']);assert report['profiles_passed']==['pilot'] and not report['cleanup_passed'] and report['status']=='incomplete_or_failed'
print('PASS RC30.1: plan and fail-closed gates, environment isolation, all mocked profiles, physical readback, failure and cleanup, catalogue policy; no actual PostgreSQL execution.')

# Exercise the native orchestration contract with mock processes and real
# private directory cleanup. Physical PostgreSQL remains the CI test.
NATIVE={'programs':{'initdb':True,'pg_ctl':True,'postgres':True,'psql':True,'bash':True,'node':True},
        'modules':{'psycopg':True},'native_nonroot_linux':True}
class FakeNative(Fake):
    def __init__(self,fail=None):
        super().__init__(fail);self.live=False;self.root=None
    def __call__(self,cmd,env,timeout):
        if Path(cmd[0]).name=='pg_ctl':
            if '--version' in cmd:
                self.calls.append((cmd.copy(),env.copy()))
                return subprocess.CompletedProcess(cmd,0,'pg_ctl (PostgreSQL) 16.8\n','')
            data=Path(cmd[cmd.index('-D')+1])
            if 'status' in cmd:
                self.calls.append((cmd.copy(),env.copy()))
                return subprocess.CompletedProcess(cmd,0 if self.live else 3,'','')
            if 'start' in cmd and self.fail!='start':self.live=True
            if 'stop' in cmd and self.fail!='stop':self.live=False
        if Path(cmd[0]).name=='initdb':
            data=Path(cmd[cmd.index('-D')+1]);self.root=data.parent
            assert self.root.stat().st_mode & 0o077==0
            pw=Path(next(x.split('=',1)[1] for x in cmd if x.startswith('--pwfile=')))
            assert pw.stat().st_mode & 0o077==0
            assert '--auth-host=scram-sha-256' in cmd and '--auth-local=scram-sha-256' in cmd
            data.mkdir();(data/'PG_VERSION').write_text('16')
        return super().__call__(cmd,env,timeout)

def native_scenario(fake):
    with patch.object(r,'native_prerequisites',return_value=NATIVE),patch.object(r,'free_loopback_port',return_value=55439),patch.object(r,'launch',side_effect=fake),patch.dict(os.environ,raw),contextlib.redirect_stdout(io.StringIO()):
        result=r.run(['pilot'],True,runner='native')
    assert result['production_authorized'] is False
    assert all('real-secret' not in str(env) and 'PYTHONOPTIMIZE' not in env for cmd,env in fake.calls)
    assert not any(cmd[0]=='docker' for cmd,env in fake.calls)
    return result
fake=FakeNative();report=native_scenario(fake)
assert report['status']=='passed' and r.steps_complete(report,['pilot']) and report['runner']=='native'
assert not fake.root.exists() and not fake.live
assert not r.steps_complete(dict(report,runner='docker'),['pilot'])
fake=FakeNative(fail='start');report=native_scenario(fake)
assert report['status']=='incomplete_or_failed' and report['cleanup_passed'] and not fake.root.exists()
fake=FakeNative(fail='stop');report=native_scenario(fake)
assert report['status']=='incomplete_or_failed' and not report['cleanup_passed'] and fake.root.exists()
import shutil
shutil.rmtree(fake.root) # mock only: no real server
print('PASS native runner: isolated cluster lifecycle, proof contract, startup failure and cleanup failure.')

# Simulated PostgreSQL 18 binary and SQL identity; exercise real orchestration contract.
class Fake18(FakeNative):
    def __call__(self,cmd,env,timeout):
        result=super().__call__(cmd,env,timeout)
        if Path(cmd[0]).name=='pg_ctl' and '--version' in cmd:
            assert cmd[0]=='/usr/lib/postgresql/18/bin/pg_ctl'
            result.stdout='pg_ctl (PostgreSQL) 18.7\n'
        if cmd[0]=='psql' and '-c' in cmd and 'server_version_num' in cmd[-1]:
            result.stdout=result.stdout.replace('|160005|','|180007|')
        if cmd[0]=='psql' and cmd[-1].endswith('RC301_catalog_audit.sql'):
            result.stdout=json.dumps({**GOOD,'server_version_num':180007})
        return result

with patch.object(r,'native_prerequisites',return_value=NATIVE),patch.object(r,'free_loopback_port',return_value=55439),patch.object(r,'launch',side_effect=Fake18()),contextlib.redirect_stdout(io.StringIO()):
    pg18=r.run(['normalized'],True,runner='native18')
assert pg18['status']=='passed' and pg18['postgresql_major']==18 and pg18['server_version_num']==180007
assert r.steps_complete(pg18,['normalized'])
assert not r.steps_complete(dict(pg18,server_version_num=160005),['normalized'])
assert not r.steps_complete(dict(pg18,runner='native'),['normalized'])
print('PASS simulated PostgreSQL 18 identity and major-specific evidence gates; physical execution is separate.')

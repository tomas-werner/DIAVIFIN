"""Real private HTTPS launcher, synthetic SQLite only, no external service."""
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.private_host import profile
from backend.cloud6_host import tls_health,nginx_config
from backend.release import RELEASE
from tests.test_cloud6_deployment import seed,PW,H,port


def main():
    import httpx
    from dotenv import dotenv_values
    if not shutil.which('nginx') or not shutil.which('openssl'):
        raise RuntimeError('nginx and openssl required; test not executed')
    # Never use actual project .env or OS cloud credentials.
    base={k:v for k,v in os.environ.items() if not (k.startswith(('DIAVIFIN_','CLOUDINARY_')) or k=='DATABASE_URL')}
    base['DIAVIFIN_RECIPE_NO_DOTENV']='1'
    os.environ.clear();os.environ.update(base)
    with tempfile.TemporaryDirectory(prefix='private-rc13-') as td:
        root=Path(td);data=root/'data';keys=root/'keys';tls=root/'tls'
        for d in (data,keys,tls):d.mkdir(mode=0o700)
        workspaces,totp=seed(data)
        db=data/'recipe.sqlite3';db.chmod(0o600)
        for name in ('archive.key','backup.key'):(data/name).rename(keys/name)
        cert,key,ca=(tls/n for n in ('server.pem','server.key','ca.pem'))
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost','-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
        shutil.copyfile(cert,ca)
        for f in (cert,key,ca):f.chmod(0o600)
        api_port,tls_port=port(),port()
        while api_port==tls_port:tls_port=port()
        origin=f'https://localhost:{tls_port}'
        env={**base,**dotenv_values(ROOT/'deployment/private-host.env.example'),
             'DIAVIFIN_PORT':str(api_port),'DIAVIFIN_PILOT_ORIGIN':origin,
             'DIAVIFIN_DATABASE_URL':'sqlite:///'+str(db), 'DIAVIFIN_PRIVATE_DATA_DIR':str(data),
             'DIAVIFIN_PRIVATE_KEY_DIR':str(keys),'DIAVIFIN_PRIVATE_TLS_DIR':str(tls),
             'DIAVIFIN_ARCHIVE_KEY_FILE':str(keys/'archive.key'),'DIAVIFIN_BACKUP_KEY_FILE':str(keys/'backup.key')}
        assert profile(env)['cert']==str(cert)
        # Hosted profile must be selected independently; preserve the SQLite
        # recipe and test the new boundaries without contacting Neon.
        from backend.private_neon_host import profile as neon_profile
        scratch=root/'neon-scratch';scratch.mkdir(mode=0o700)
        neon={**env,**dotenv_values(ROOT/'deployment/neon-host.env.example'),
              'DIAVIFIN_PORT':str(api_port),'DIAVIFIN_PILOT_ORIGIN':origin,
              'DIAVIFIN_DATABASE_URL':'postgresql+psycopg://user:fixture@neon.example/diavifin_test_cloud?sslmode=verify-full&channel_binding=require',
              'DIAVIFIN_PRIVATE_DATA_DIR':str(data),'DIAVIFIN_PRIVATE_KEY_DIR':str(keys),
              'DIAVIFIN_PRIVATE_TLS_DIR':str(tls),'TMPDIR':str(scratch),
              'DIAVIFIN_ARCHIVE_KEY_FILE':str(keys/'archive.key'),'DIAVIFIN_BACKUP_KEY_FILE':str(keys/'backup.key')}
        assert neon_profile(neon)['cert']==str(cert)
        for change in (
                {'DIAVIFIN_HOSTED_NEON_RECIPE':'0'}, {'DIAVIFIN_SYNTHETIC_PILOT':'0'},
                {'DIAVIFIN_REQUIRE_MFA':'0'}, {'DIAVIFIN_REQUIRE_READ_POLICY':'0'},
                {'DIAVIFIN_REQUIRE_WRITE_POLICY':'0'}, {'DIAVIFIN_PILOT_ORIGIN':'https://public.example'},
                {'DIAVIFIN_ENABLE_NORMALIZED_RECIPE':'1'}, {'DIAVIFIN_INTERNAL_PROXY_TOKEN':'a'*64},
                {'TMPDIR':str(keys)}, {'DATABASE_URL':'unexpected'},
                {'DIAVIFIN_DATABASE_URL':neon['DIAVIFIN_DATABASE_URL'].replace('neon.example','neon-pooler.example')},
                {'DIAVIFIN_DATABASE_URL':neon['DIAVIFIN_DATABASE_URL'].replace('verify-full','require')},
                {'DIAVIFIN_DATABASE_URL':neon['DIAVIFIN_DATABASE_URL'].replace('diavifin_test_cloud','production')},
                {'DIAVIFIN_DATABASE_URL':neon['DIAVIFIN_DATABASE_URL'].replace('channel_binding=require','channel_binding=disable')}):
            try:neon_profile({**neon,**change})
            except (ValueError,OSError):pass
            else:raise AssertionError('unsafe Neon profile accepted')
        assert neon_profile({**neon,'DIAVIFIN_INTERNAL_PROXY_TOKEN':'a'*64},allow_child_proxy=True)==neon_profile(neon)
        # The standard SQLite launcher cannot be used with the hosted flag.
        try:profile({**env,'DIAVIFIN_HOSTED_NEON_RECIPE':'1'})
        except ValueError:pass
        else:raise AssertionError('mixed launchers accepted')
        for changes in ({'DIAVIFIN_SYNTHETIC_PILOT':'0'},{'DIAVIFIN_REQUIRE_MFA':'0'}, {'DIAVIFIN_REQUIRE_READ_POLICY':'0'}, {'DIAVIFIN_REQUIRE_WRITE_POLICY':'0'}, {'DIAVIFIN_DB_MODE':'postgresql'}, {'DIAVIFIN_PILOT_ORIGIN':'https://external.example'}, {'DIAVIFIN_CLOUD_MIRROR':'1'}, {'DIAVIFIN_INTERNAL_PROXY_TOKEN':'a'*64}, {'DIAVIFIN_UNIFIED_READER_URL':'private-sentinel'}, {'DIAVIFIN_PRIVATE_KEY_DIR':str(data)}, {'DIAVIFIN_DATABASE_URL':'sqlite:///'+str(data/'absent.sqlite3')}):
            try:profile({**env,**changes})
            except (ValueError,OSError):pass
            else:raise AssertionError('unsafe configuration accepted')
        key.chmod(0o644)
        try:profile(env)
        except ValueError:pass
        else:raise AssertionError('public TLS key accepted')
        key.chmod(0o600)
        (keys/'backup.key').rename(keys/'original.key');(keys/'backup.key').symlink_to(keys/'original.key')
        try:profile(env)
        except ValueError:pass
        else:raise AssertionError('symlinked key accepted')
        (keys/'backup.key').unlink();(keys/'original.key').rename(keys/'backup.key')
        for p in (api_port,tls_port):
            with socket.socket() as sock:sock.bind(('127.0.0.1',p))
        cmd=[sys.executable,'-m','backend.private_host']
        checked=subprocess.run(cmd+['--check'],cwd=ROOT,env=env,capture_output=True,text=True,timeout=60)
        assert checked.returncode==0,checked.stderr
        assert json.loads(checked.stdout)['passed']
        assert 'private-sentinel' not in checked.stdout+checked.stderr
        with (root/'server.log').open('w+') as log:
            proc=subprocess.Popen(cmd,cwd=ROOT,env=env,stdout=log,stderr=log)
            try:
                for _ in range(240):
                    assert proc.poll() is None,'Launcher exited before readiness'
                    try:
                        if tls_health(port=tls_port,ca=str(ca)):break
                    except (OSError,ValueError):pass
                    time.sleep(.25)
                else:raise AssertionError('HTTPS not ready')
                # Forged forwarded headers alone cannot reach the upstream.
                with httpx.Client(base_url=f'http://127.0.0.1:{api_port}',trust_env=False) as t:
                    assert t.get('/api/health',headers={'Host':f'localhost:{tls_port}','X-Forwarded-Proto':'https'}).status_code==403
                    assert t.get('/api/health',headers={'Host':f'localhost:{tls_port}','X-Forwarded-Proto':'https','X-DIAVIFIN-Proxy-Token':'a'*64}).status_code==403
                with httpx.Client(base_url=origin,verify=ssl.create_default_context(cafile=str(ca)),trust_env=False,timeout=10) as t:
                    r=t.get('/api/health',headers={'X-DIAVIFIN-Proxy-Token':'a'*64});r.raise_for_status();assert r.json()['release']==RELEASE
                    assert 'x-diavifin-proxy-token' not in r.headers
                    assert t.get('/api/collab/workspaces').status_code==401
                    assert t.get('/.env').status_code==404
                    from backend.mfa import code_at
                    login=t.post('/api/collab/login',json={'login':'editor-a','password':PW,'otp':code_at(totp['editor-a'],int(time.time())//30)},headers={**H,'Origin':origin});login.raise_for_status()
                    assert 'secure' in login.headers['set-cookie'].lower()
                    assert [x['id'] for x in t.get('/api/collab/workspaces').json()]==workspaces[:1]
                    assert t.get('/api/collab/workspaces/'+workspaces[1]).status_code in (403,404)
                health=subprocess.run(cmd+['--health'],cwd=ROOT,env=env,capture_output=True,text=True,timeout=15)
                assert health.returncode==0 and json.loads(health.stdout)['passed']
            except Exception:
                log.flush();log.seek(0);print(log.read()[-3000:],file=sys.stderr);raise
            finally:
                proc.terminate();assert proc.wait(timeout=30)==0
        for p in (api_port,tls_port):
            with socket.socket() as sock:sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);sock.bind(('127.0.0.1',p))
        # Online backup service uses existing verified recovery engine.
        repo=root/'backups';scratch=root/'scratch'
        repo.mkdir(mode=0o700);scratch.mkdir(mode=0o700)
        backup=subprocess.run([sys.executable,'-m','backend.backup_job','create','--recipe-only','--source',str(db),'--repository',str(repo),'--scratch',str(scratch)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=60)
        assert backup.returncode==0,backup.stdout+backup.stderr
        assert json.loads(backup.stdout)['restoration_verified']
        status=subprocess.run([sys.executable,'-m','backend.backup_job','status','--repository',str(repo),'--max-age-hours','24'],cwd=ROOT,env=env,capture_output=True,text=True,timeout=15)
        assert status.returncode==0 and json.loads(status.stdout)['healthy']
    config=nginx_config('/tmp/rc13',bind='127.0.0.1',proxy_token='a'*64)
    assert 'listen 127.0.0.1:8443 ssl;' in config and 'proxy_set_header X-DIAVIFIN-Proxy-Token '+('a'*64) in config
    unit=(ROOT/'deployment/diavifin-private.service.example').read_text()
    ssh=(ROOT/'deployment/sshd-private.conf.example').read_text()
    assert 'User=diavifin-recipe' in unit and 'IPAddressDeny=any' in unit and 'IPAddressAllow=localhost' in unit
    assert 'PermitOpen 127.0.0.1:8443' in ssh and 'MaxSessions 0' in ssh
    from backend.cloud6_preflight import assess_postgres, assess_services
    remote={'DIAVIFIN_DB_MODE':'postgresql','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1',
            'DIAVIFIN_DATABASE_URL':'postgresql+psycopg://user:private-sentinel@neon-pooler.example/diavifin_test_cloud?sslmode=verify-full'}
    def never_connect(*args,**kwargs):raise AssertionError('pooler contacted')
    report=assess_postgres(remote,factory=never_connect)
    assert report['checks']['direct_endpoint'] is False and report['error_type']=='ValueError'
    assert 'private-sentinel' not in json.dumps(report)
    remote.update(DIAVIFIN_CLOUD_MIRROR='1',DIAVIFIN_CLOUD_NAMESPACE='rc13-test',CLOUDINARY_CLOUD_NAME='synthetic',CLOUDINARY_API_KEY='private-sentinel',CLOUDINARY_API_SECRET='private-sentinel')
    class PingOnly:
        def __init__(self,cfg):assert cfg[0]=='rc13-test'
        def ping(self):return True
    r=assess_services(remote,include_cloudinary=True,postgres_assessor=lambda env:{'diagnostic_passed':True},mirror_factory=PingOnly)
    assert r['diagnostic_passed'] and r['cloudinary']['ping_verified'] and not r['cloudinary']['upload_verified']
    assert not r['production_authorized'] and not r['private_host_postgresql_authorized'] and 'private-sentinel' not in json.dumps(r)
    class FailedPing(PingOnly):
        def ping(self):raise RuntimeError('private-sentinel')
    r=assess_services(remote,include_cloudinary=True,postgres_assessor=lambda env:{'diagnostic_passed':True},mirror_factory=FailedPing)
    assert not r['diagnostic_passed'] and 'private-sentinel' not in json.dumps(r)
    print('PASS separate read-only cloud diagnostics: pooled endpoint refused before connection, mock ping success/failure, no upload or production approval.')
    print('PASS RC13 native private host: restrictive profile, file permissions and links, real verified HTTPS, forged loopback headers rejected, proxy overwrites token, MFA and tenant isolation, graceful shutdown, encrypted backup restoration and freshness.')

if __name__=='__main__':main()

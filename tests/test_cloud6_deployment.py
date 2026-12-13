"""Real loopback TLS (nginx + OpenSSL + FastAPI); synthetic DB only.
Also checks deployment boundaries and the read-only Neon diagnostic's failure path.
"""
import http.client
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
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.cloud6_host import nginx_config, validate_profile, tls_health
from backend.cloud6_preflight import assess_postgres
from backend.release import RELEASE

ROOT=Path(__file__).resolve().parents[1]
PW='Synthetic-cloud6-only!'
H={'X-DIAVIFIN-Request':'workspace'}

def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]


def boundaries():
    env={'DIAVIFIN_DEPLOYMENT_MODE':'tls-pilot','DIAVIFIN_SYNTHETIC_PILOT':'1','DIAVIFIN_PILOT_ORIGIN':'https://localhost:8443','DIAVIFIN_PORT':'8080','DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_DATABASE_URL':'sqlite:////srv/diavifin/data/recipe.sqlite3','DIAVIFIN_ARCHIVE_KEY_FILE':'/srv/diavifin/data/archive.key','DIAVIFIN_BACKUP_KEY_FILE':'/srv/diavifin/data/backup.key','DIAVIFIN_REQUIRE_MFA':'1','DIAVIFIN_REQUIRE_READ_POLICY':'1','DIAVIFIN_REQUIRE_WRITE_POLICY':'1','DIAVIFIN_CLOUD_MIRROR':'0'}
    validate_profile(env)
    for change in [{'DIAVIFIN_REQUIRE_MFA':'0'},{'DIAVIFIN_REQUIRE_READ_POLICY':'0'},{'DIAVIFIN_REQUIRE_WRITE_POLICY':'0'},{'DIAVIFIN_DB_MODE':'postgresql'},{'DIAVIFIN_DATABASE_URL':'sqlite:///other.sqlite3'},{'DIAVIFIN_PILOT_ORIGIN':'https://public.example'},{'DIAVIFIN_CLOUD_MIRROR':'1'},{'DATABASE_URL':'secret'},{'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1'}]:
        try:validate_profile({**env,**change})
        except ValueError:pass
        else:raise AssertionError('Unsafe profile accepted')
    # A provider may terminate client TLS before PostgreSQL; check libpq.
    from types import SimpleNamespace
    from sqlalchemy.engine import make_url
    from backend.cloud6_preflight import transport_verified
    pgconn=SimpleNamespace(ssl_in_use=True)
    conn=SimpleNamespace(connection=SimpleNamespace(driver_connection=SimpleNamespace(pgconn=pgconn)))
    remote=make_url('postgresql+psycopg://user:fixture@neon.example/diavifin_test_cloud?sslmode=verify-full')
    assert transport_verified(conn,remote)
    assert not transport_verified(conn,remote.set(query={'sslmode':'require'}))
    pgconn.ssl_in_use=False
    assert not transport_verified(conn,remote)
    assert transport_verified(conn,remote.set(host='127.0.0.1'))
    assert not assess_postgres({})['diagnostic_passed']
    def fail(*a,**k):raise RuntimeError('never-print-password')
    r=assess_postgres({'DIAVIFIN_DB_MODE':'postgresql','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_DATABASE_URL':'postgresql+psycopg://user:secret@localhost/diavifin_test_cloud'},factory=fail)
    assert r['checks']['explicit_recipe_url'] and not r['diagnostic_passed'] and not r['production_authorized'] and 'never-print-password' not in json.dumps(r) and 'user:secret' not in json.dumps(r)
    compose=(ROOT/'compose.cloud6.yaml').read_text()
    assert '127.0.0.1:8443:8443' in compose and '8080:8080' not in compose and 'read_only: true' in compose and 'cap_drop: [ALL]' in compose and 'env_file:' not in compose
    print('PASS deployment profile, loopback mapping, secret isolation and Neon diagnostic failure path')


def seed(td, db_url=None):
    from fastapi.testclient import TestClient
    from backend.server import app
    from backend import collaboration as c,mfa
    from backend.archive_key import init_key
    from backend.encrypted_backup import provision
    from backend.write_access import catalog
    os.environ.update(DIAVIFIN_DEPLOYMENT_MODE='local',DIAVIFIN_DB_MODE='postgresql' if db_url else 'sqlite',DIAVIFIN_DATABASE_URL=db_url or 'sqlite:///'+str(td/'recipe.sqlite3'),DIAVIFIN_ARCHIVE_KEY_FILE=str(td/'archive.key'),DIAVIFIN_BACKUP_KEY_FILE=str(td/'backup.key'),DIAVIFIN_CLOUD_MIRROR='0',DIAVIFIN_REQUIRE_MFA='0',DIAVIFIN_REQUIRE_READ_POLICY='0',DIAVIFIN_REQUIRE_WRITE_POLICY='0')
    os.environ.pop('DATABASE_URL',None)
    init_key();provision()
    accounts={n:c.create_account(n,'Synthetic '+n,PW,n=='reviewer') for n in ('reviewer','editor-a','editor-b')}
    t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'reviewer','password':PW}).raise_for_status()
    family=catalog()[0]['core.company'];workspaces=[]
    for n in ('editor-a','editor-b'):
        res=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic '+n});res.raise_for_status();wid=res.json()['id'];workspaces.append(wid)
        base='/api/collab/admin/workspaces/'+wid
        t.put(base+'/members',headers=H,json={'user_id':accounts[n],'role':'editor'}).raise_for_status()
        for uid,actions in [(accounts['reviewer'],['review','approve']),(accounts[n],['create','edit','submit'])]:
            t.put(base+'/members/'+uid+'/read-policy',headers=H,json={'mode':'full','forms':{},'approved_only':True}).raise_for_status()
            t.put(base+'/members/'+uid+'/write-policy',headers=H,json={'restricted':True,'families':{family:actions}}).raise_for_status()
    secrets={}
    for n in accounts:
        secret=os.urandom(20);now=int(time.time())-30;mfa.enroll(n,PW,secret,mfa.code_at(secret,now//30),now);secrets[n]=secret
    c._engine.dispose();c._engine=None
    return workspaces,secrets


def real_tls(td):
    if not shutil.which('nginx') or not shutil.which('openssl'):raise RuntimeError('nginx and openssl required, test not executed')
    workspaces,secrets=seed(td)
    from backend.mfa import code_at
    api_port,tls_port=port(),port()
    while tls_port==api_port:tls_port=port()
    origin=f'https://localhost:{tls_port}'
    cert,key=td/'server.pem',td/'server.key'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost','-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
    os.chmod(key,0o600)
    conf=td/'nginx.conf';conf.write_text(nginx_config(td,tls_port,api_port,'127.0.0.1',str(cert),str(key)))
    subprocess.run(['nginx','-t','-p',str(td),'-c',str(conf)],check=True,capture_output=True)
    env={**os.environ,'DIAVIFIN_DEPLOYMENT_MODE':'tls-pilot','DIAVIFIN_SYNTHETIC_PILOT':'1','DIAVIFIN_PILOT_ORIGIN':origin,'DIAVIFIN_REQUIRE_MFA':'1','DIAVIFIN_REQUIRE_READ_POLICY':'1','DIAVIFIN_REQUIRE_WRITE_POLICY':'1','DIAVIFIN_PORT':str(api_port)}
    children=[]
    with (td/'server.log').open('w+') as log:
        try:
            api=subprocess.Popen([sys.executable,'-m','backend.server'],cwd=ROOT,env=env,stdout=log,stderr=log);children.append(api)
            proxy=subprocess.Popen(['nginx','-c',str(conf),'-p',str(td),'-g','daemon off;'],stdout=log,stderr=log);children.append(proxy)
            for _ in range(160):
                assert all(p.poll() is None for p in children),'Process exited before readiness'
                try:
                    if tls_health(tls_port,str(cert)):break
                except (OSError,http.client.HTTPException):pass
                time.sleep(.2)
            else:raise AssertionError('Trusted TLS not ready')
            import httpx
            with httpx.Client(base_url=origin,verify=ssl.create_default_context(cafile=str(cert)),trust_env=False,timeout=10) as t:
                assert t.get('/api/health').json()['release'] == RELEASE
                assert t.get('/api/health',headers={'Host':'evil.test'}).status_code==421
                assert t.get('/api/health',headers={'Origin':'https://evil.test'}).status_code==403
                assert t.get('/api/health',headers={'X-Forwarded-Proto':'http','X-Forwarded-For':'192.0.2.1'}).status_code==200
                assert t.get('/docs').status_code==404
                assert t.get('/api/collab/workspaces').status_code==401
                body={'login':'editor-a','password':PW,'otp':code_at(secrets['editor-a'],int(time.time())//30)}
                assert t.post('/api/collab/login',json=body,headers=H).status_code==403
                assert t.post('/api/collab/login',json={**body,'otp':''},headers={**H,'Origin':origin}).status_code==401
                r=t.post('/api/collab/login',json=body,headers={**H,'Origin':origin});r.raise_for_status()
                assert all(x in r.headers['set-cookie'].lower() for x in ('secure','httponly','samesite=strict'))
                assert r.headers['strict-transport-security']=='max-age=86400'
                assert [w['id'] for w in t.get('/api/collab/workspaces').json()]==workspaces[:1]
                assert t.get('/api/collab/workspaces/'+workspaces[1]).status_code in (403,404)
                assert t.get('/api/ops/status').status_code==403
                assert t.post('/api/collab/logout',headers={**H,'Origin':origin}).status_code==200
                assert t.get('/api/collab/me').status_code==401
            try:
                with httpx.Client(base_url=origin,trust_env=False,timeout=3) as untrusted:untrusted.get('/api/health')
            except httpx.ConnectError:pass
            else:raise AssertionError('Untrusted certificate accepted')
            with httpx.Client(base_url=f'http://127.0.0.1:{api_port}',trust_env=False) as direct:assert direct.get('/api/health').status_code==403
            print('PASS real verified TLS, proxy headers, MFA, secure session, cross-workspace isolation, logout, rejected untrusted certificate and direct HTTP')
        except Exception:
            log.flush();log.seek(0);print(log.read()[-3000:],file=sys.stderr);raise
        finally:
            for p in reversed(children):p.terminate()
            for p in reversed(children):
                try:p.wait(timeout=10)
                except subprocess.TimeoutExpired:p.kill();p.wait()

if __name__=='__main__':
    boundaries()
    with tempfile.TemporaryDirectory(prefix='cloud6-test-') as path:real_tls(Path(path))

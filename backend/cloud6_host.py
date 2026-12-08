"""Private synthetic TLS launcher: one loopback FastAPI + one restricted nginx.
No dotenv loading, no production approval, no automatic database provisioning.
"""
import argparse
import http.client
import json
import secrets
import os
from pathlib import Path
import re
import shutil
import signal
import ssl
import subprocess
import sys
import tempfile
import time


def nginx_config(directory, tls_port=8443, api_port=8080, bind='0.0.0.0', cert='/run/diavifin/tls/server.pem', key='/run/diavifin/tls/server.key', proxy_token=None):
    """Only localhost authority; paths and numbers cannot inject directives."""
    if bind not in {'127.0.0.1', '0.0.0.0'} or any(type(p) is not int or not 1024 <= p <= 65535 for p in (tls_port, api_port)) or tls_port == api_port:
        raise ValueError('Invalid recipe listener')
    paths = [str(Path(p).resolve()) for p in (directory, cert, key)]
    if any(not re.fullmatch(r'/[A-Za-z0-9_./-]+', p) for p in paths):
        raise ValueError('Invalid recipe path')
    work, cert, key = paths
    if proxy_token is not None and not re.fullmatch(r'[0-9a-f]{64}', proxy_token):
        raise ValueError('Invalid internal proxy token')
    token_header = f'proxy_set_header X-DIAVIFIN-Proxy-Token {proxy_token};' if proxy_token else 'proxy_set_header X-DIAVIFIN-Proxy-Token "";'
    authority = f'localhost:{tls_port}'
    return f'''worker_processes 1;
error_log stderr crit;
pid {work}/nginx.pid;
events {{ worker_connections 128; }}
http {{
    access_log off;
    server_tokens off;
    client_body_temp_path {work}/client;
    proxy_temp_path {work}/proxy;
    fastcgi_temp_path {work}/fastcgi;
    uwsgi_temp_path {work}/uwsgi;
    scgi_temp_path {work}/scgi;
    client_max_body_size 32m;
    client_body_timeout 30s;
    client_header_timeout 15s;
    keepalive_timeout 15s;
    limit_conn_zone $server_name zone=recipe:1m;
    server {{
        listen {bind}:{tls_port} ssl;
        server_name localhost;
        ssl_certificate {cert};
        ssl_certificate_key {key};
        ssl_protocols TLSv1.2 TLSv1.3;
        ssl_session_tickets off;
        if ($http_host != "{authority}") {{ return 421; }}
        limit_conn recipe 16;
        location / {{
            proxy_pass http://127.0.0.1:{api_port};
            proxy_http_version 1.1;
            proxy_connect_timeout 5s;
            proxy_read_timeout 180s;
            proxy_set_header Host {authority};
            proxy_set_header X-Forwarded-Proto https;
            {token_header}
            proxy_set_header Forwarded "";
            proxy_set_header X-Forwarded-For "";
            proxy_set_header X-Forwarded-Host "";
            proxy_set_header X-Forwarded-Port "";
            proxy_set_header X-Real-IP "";
            proxy_set_header Connection "";
        }}
    }}
}}
'''


def validate_profile(env):
    from .cloud_config import database_url
    from sqlalchemy.engine import make_url
    required = {'DIAVIFIN_DEPLOYMENT_MODE':'tls-pilot','DIAVIFIN_SYNTHETIC_PILOT':'1',
                'DIAVIFIN_PILOT_ORIGIN':'https://localhost:8443','DIAVIFIN_DB_MODE':'sqlite',
                'DIAVIFIN_REQUIRE_MFA':'1','DIAVIFIN_REQUIRE_READ_POLICY':'1','DIAVIFIN_REQUIRE_WRITE_POLICY':'1',
                'DIAVIFIN_CLOUD_MIRROR':'0','DIAVIFIN_PORT':'8080'}
    if any(env.get(k) != v for k,v in required.items()):
        raise ValueError('Restricted TLS recipe configuration required')
    if env.get('DATABASE_URL') or env.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST','0') != '0':
        raise ValueError('No Neon access in TLS container')
    url = make_url(database_url(env) or 'sqlite://')
    if url.drivername != 'sqlite' or url.host or url.query or url.database != '/srv/diavifin/data/recipe.sqlite3':
        raise ValueError('Dedicated mounted recipe database required')
    for name, path in [('DIAVIFIN_ARCHIVE_KEY_FILE','/srv/diavifin/data/archive.key'),('DIAVIFIN_BACKUP_KEY_FILE','/srv/diavifin/data/backup.key')]:
        if env.get(name) != path:
            raise ValueError('Dedicated mounted key paths required')


def tls_health(port=8443, ca='/run/diavifin/tls/ca.pem'):
    conn = http.client.HTTPSConnection('localhost', port, timeout=4, context=ssl.create_default_context(cafile=ca))
    try:
        conn.request('GET','/api/health')
        response=conn.getresponse()
        from .release import RELEASE
        if response.status != 200: return False
        report = json.loads(response.read(8192))
        return isinstance(report,dict) and report.get('app') == 'DIAVIFIN' and report.get('scope') == 'tls-pilot' and report.get('release') == RELEASE
    finally:
        conn.close()


def wait_api(process, stop, seconds=60, *, proxy_token=None, api_port=8080, tls_port=8443):
    deadline=time.monotonic()+seconds
    while not stop[0] and process.poll() is None and time.monotonic()<deadline:
        conn=http.client.HTTPConnection('127.0.0.1',api_port,timeout=1)
        try:
            conn.request('GET','/api/health',headers={'Host':f'localhost:{tls_port}','X-Forwarded-Proto':'https', 'X-DIAVIFIN-Proxy-Token':proxy_token or ''})
            if conn.getresponse().status==200:return True
        except (OSError,http.client.HTTPException):pass
        finally:conn.close()
        time.sleep(.25)
    return False


def serve(*, bind, cert, key, ca, api_port=8080, tls_port=8443):
    """Shared Docker/native supervisor. One process pair, no public API bind."""
    children=[];stop=[False];runtime=None
    def terminate(*_):stop[0]=True
    try:
        from .commissioning import assess
        if not assess(require_configured=True)['tls_recipe_precheck_passed']:
            raise RuntimeError('Commissioning failed')
        if not shutil.which('nginx'):raise RuntimeError('nginx missing')
        os.umask(0o077)
        signal.signal(signal.SIGTERM,terminate);signal.signal(signal.SIGINT,terminate)
        runtime=tempfile.TemporaryDirectory(prefix='diavifin-proxy-');td=runtime.name
        token=secrets.token_hex(32)
        conf=Path(td)/'nginx.conf'
        conf.write_text(nginx_config(td,tls_port=tls_port,api_port=api_port,bind=bind,cert=cert,key=key,proxy_token=token),encoding='utf-8')
        subprocess.run(['nginx','-t','-c',str(conf),'-p',td],check=True,capture_output=True,timeout=10)
        api=subprocess.Popen([sys.executable,'-m','backend.server'],env={**os.environ,'DIAVIFIN_INTERNAL_PROXY_TOKEN':token});children.append(api)
        if not wait_api(api,stop,proxy_token=token,api_port=api_port,tls_port=tls_port):
            if stop[0]:return 0
            raise RuntimeError('API not ready')
        proxy=subprocess.Popen(['nginx','-c',str(conf),'-p',td,'-g','daemon off;']);children.append(proxy)
        deadline=time.monotonic()+15
        while not stop[0] and all(p.poll() is None for p in children) and time.monotonic()<deadline:
            try:
                if tls_health(port=tls_port,ca=ca):break
            except (OSError,http.client.HTTPException,ValueError):pass
            time.sleep(.25)
        else:
            if not stop[0]:raise RuntimeError('Verified HTTPS not ready')
        while not stop[0] and all(p.poll() is None for p in children):time.sleep(.3)
        return 0 if stop[0] else 1
    finally:
        for p in reversed(children):
            if p.poll() is None:p.terminate()
        for p in reversed(children):
            try:p.wait(timeout=10)
            except subprocess.TimeoutExpired:p.kill();p.wait()
        if runtime is not None:runtime.cleanup()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--health',action='store_true');args=parser.parse_args()
    try:
        if args.health:return 0 if tls_health() else 1
        validate_profile(os.environ)
        return serve(bind='0.0.0.0', cert='/run/diavifin/tls/server.pem', key='/run/diavifin/tls/server.key', ca='/run/diavifin/tls/ca.pem')
    except Exception as exc:
        # Never print DSNs, certificates, credentials or paths from exceptions.
        print('DIAVIFIN cloud6: controlled failure ('+type(exc).__name__+').',file=sys.stderr)
        return 1

if __name__=='__main__':raise SystemExit(main())

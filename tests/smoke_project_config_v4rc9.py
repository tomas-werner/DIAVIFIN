"""Real HTTP and Chromium test transport, in a copied project with disposable .env.
Browser transport is simulated because some runners block real navigation.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import httpx
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.recipe_postgres_rc301 import clean_environment
from backend.release import RELEASE

with tempfile.TemporaryDirectory(prefix='dfv-env-recipe-') as td:
    root=Path(td)
    for name in ('backend','frontend','database'):
        shutil.copytree(ROOT/name,root/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.env*','data','private','secrets'))
    shutil.copy2(ROOT/'DIAVIFIN.html',root/'DIAVIFIN.html')
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    sentinel='PRIVATE_CONFIG_SENTINEL_SYNTHETIC_ONLY'
    (root/'.env').write_text(f'DIAVIFIN_DB_MODE=sqlite\nDIAVIFIN_DATABASE_URL=sqlite:///{(root/"fixture.sqlite3").as_posix()}\nDIAVIFIN_PORT={port}\nDIAVIFIN_PUBLIC_ENV_LABEL=demonstration\nDIAVIFIN_REQUIRE_MFA=1\nCLOUDINARY_API_SECRET={sentinel}\nDIAVIFIN_CLOUD_MIRROR=0\n')
    env=clean_environment(os.environ)
    # No recipe bypass here: the temporary copy intentionally owns the .env.
    check=subprocess.run([sys.executable,'-m','backend.cloud_start','--config-only'],cwd=root,env=env,capture_output=True,text=True,check=True,timeout=20)
    report=json.loads(check.stdout);assert report['dotenv_loaded'] and report['port']==port and not report['network_checked']
    assert sentinel not in check.stdout+check.stderr and not (root/'fixture.sqlite3').exists()
    preflight=subprocess.run([sys.executable,'-m','backend.preflight'],cwd=root,env=env,capture_output=True,text=True,check=True,timeout=20)
    assert json.loads(preflight.stdout)['mfa_required'] is True and sentinel not in preflight.stdout+preflight.stderr
    assert not (root/'fixture.sqlite3').exists()
    with (root/'server.log').open('w+') as log:
        proc=subprocess.Popen([sys.executable,'-m','backend.server'],cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            url=f'http://127.0.0.1:{port}'
            with httpx.Client(base_url=url,trust_env=False,timeout=2) as client:
                for _ in range(100):
                    if proc.poll() is not None:raise RuntimeError('Local server exited')
                    try:
                        if client.get('/api/health').status_code==200:break
                    except httpx.HTTPError:pass
                    time.sleep(.15)
                else:raise RuntimeError('Local server timeout')
                assert (root/'fixture.sqlite3').is_file()
                res=client.get('/api/public-config');res.raise_for_status();d=res.json()
                assert d=={'app':'DIAVIFIN','release':RELEASE,'environment_label':'Demonstration','scope':'local-only','api_base_path':'/api','production_authorized':False}
                assert res.headers['cache-control']=='no-store'
                for path in ('/.env','/.env.example','/.env.neon.example','/frontend/.env','/backend/cloud_config.py','/.git/config','/data/archive.key','/fixture.sqlite3'):
                    res=client.get(path);assert res.status_code==404,(path,res.status_code);assert sentinel not in res.text
                for path in ('/','/collaboration','/assets/runtime-config.js','/api/health'):
                    res=client.get(path);res.raise_for_status();assert sentinel not in res.text
                assert client.get('/api/public-config',headers={'Origin':'https://untrusted.example'}).status_code==403
                assert client.get('/api/collab/me').status_code==401
            # Chromium's target navigation is restricted in some recipe environments.
            # Test the actual HTML and JS via set_content and a limited HTTP transport.
            with httpx.Client(base_url=url,trust_env=False,timeout=2) as client, sync_playwright() as p:
                browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
                def transport(path,method,headers,body):
                    assert path.startswith('/api/') and not path.startswith('//')
                    result=client.request(method,path,headers=headers,content=body)
                    return {'status':result.status_code,'text':result.text}
                bridge="<script>window.fetch=async(path,options={})=>{let r=await window.recipeTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>"
                asset=client.get('/assets/runtime-config.js').text
                for path in ('/collaboration','/'):
                    page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(12000)
                    page.expose_function('recipeTransport',transport)
                    html=client.get(path).text.replace('<script src="/assets/runtime-config.js"></script>','<script>'+asset+'</script>')
                    # Only simulate the protocol of the HTTP page; real config comes from HTTP above.
                    condition="if (!['http:','https:'].includes(window.location.protocol))"
                    assert html.count(condition)==1
                    html=html.replace(condition,"if (!['http:','https:'].includes('http:'))",1)
                    html=html.replace('</head>',bridge+'</head>',1)
                    page.set_content(html)
                    page.wait_for_function("document.querySelector('[data-runtime-release]')?.textContent.includes('Demonstration')")
                    assert sentinel not in page.content()
                    page.close()
                # The untouched standalone artifact must not attempt network config.
                page=browser.new_page();page.set_default_timeout(12000)
                page.set_content((root/'DIAVIFIN.html').read_text())
                page.wait_for_function("document.querySelector('[data-runtime-release]')?.textContent.includes('Hors connexion')")
                browser.close()
        finally:
            proc.terminate()
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
    assert sentinel not in (root/'server.log').read_text()
print('PASS RC9: real dotenv startup, read-only config diagnostic, secret paths denied, UI with simulated browser transport, offline fallback and unauthenticated data denied.')

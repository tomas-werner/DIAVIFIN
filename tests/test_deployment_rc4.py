"""TLS profile boundary tested in-process (not an actual TLS network)."""
import os,sys,tempfile,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
O='https://diavifin.recette.test';H={'Origin':O,'X-Forwarded-Proto':'https','X-DIAVIFIN-Request':'workspace'}
os.environ.update(DIAVIFIN_DEPLOYMENT_MODE='tls-pilot',DIAVIFIN_SYNTHETIC_PILOT='1',DIAVIFIN_PILOT_ORIGIN=O)
from backend.server import app
from backend import collaboration as c
from fastapi.testclient import TestClient
from backend.deployment import Settings
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'test.sqlite3')
    c.create_account('admin-rc4','Synthetic admin','Synthetic-test-1!',True)
    c.create_account('reader-rc4','Synthetic reader','Synthetic-test-2!')
    def client(headers=H,peer='127.0.0.1'):
        return TestClient(app,base_url=O,client=(peer,5555),headers=headers)
    a=client();b=client();anon=client();
    assert client(peer='192.0.2.10').get('/api/health').status_code==403
    assert client({'Origin':O}).get('/api/health').status_code==403
    assert client({'Origin':O,'X-Forwarded-Proto':'http'}).get('/api/health').status_code==403
    assert a.get('/api/health',headers={'Host':'evil.test'}).status_code in (400,403)
    assert a.get('/api/health',headers={'Host':'diavifin.recette.test:444'}).status_code==403
    assert a.get('/api/health',headers={'Origin':'https://evil.test'}).status_code==403
    assert client({'X-Forwarded-Proto':'https','X-DIAVIFIN-Request':'workspace'}).post('/api/collab/login',json={'login':'admin-rc4','password':'Synthetic-test-1!'}).status_code==403
    assert a.get('/api/health').headers['strict-transport-security']=='max-age=86400'
    assert a.get('/',follow_redirects=False).status_code==303 and a.get('/docs').status_code==404
    assert anon.get('/api/ops/status').status_code==401
    report={'title':'Synthetic report','rows':[['Header','2025'],['Line',100]],'note':'Synthetic'}
    assert anon.post('/api/export/xlsx',json=report).status_code==401
    assert anon.post('/api/ocr',files={'file':('a.png',b'x','image/png')}).status_code==401
    r=a.post('/api/collab/login',json={'login':'admin-rc4','password':'Synthetic-test-1!'});r.raise_for_status();cookie=r.headers['set-cookie'];assert all(x in cookie.lower() for x in ('secure','httponly','samesite=strict'))
    assert a.get('/api/ops/status').json()['production_authorized'] is False
    status=a.get('/api/ops/status').json();assert status['version']=='3.0 RC32.1E'
    from backend.release import RELEASE
    assert status['release']==RELEASE
    from tools.recipe_postgres_rc301 import PROFILES
    assert status['postgres_recipe']['profiles']==len(PROFILES) and 'delegation' in PROFILES
    assert a.get('/api/ops/status').json()['postgres_recipe']['automatic_execution'] is False
    assert a.get('/api/ops/status').json()['counts']['accounts']==2
    assert a.post('/api/export/xlsx',json=report).content[:2]==b'PK'
    b.post('/api/collab/login',json={'login':'reader-rc4','password':'Synthetic-test-2!'}).raise_for_status();assert b.get('/api/ops/status').status_code==403
    assert a.post('/api/collab/login',content=b'x'*(16*1024+1)).status_code==413
    # Chunked input (no trustworthy Content-Length) is also counted.
    assert a.post('/api/collab/login',content=iter([b'x'*10000,b'x'*10000])).status_code==413
    assert a.post('/api/collab/login',content=b'{}',headers={'Content-Length':'3'}).status_code==400
    a.post('/api/collab/logout').raise_for_status();assert a.get('/api/ops/status').status_code==401
    os.environ['DIAVIFIN_SYNTHETIC_PILOT']='0'
    try:Settings();raise AssertionError('missing opt-in accepted')
    except RuntimeError:pass
print('PASS RC4 TLS profile: peer/host/origin/protocol, cookie security, authenticated auxiliary tools, admin-only status, body limits, logout and fail-closed configuration.')

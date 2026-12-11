"""Standard python -m backend.server startup: all routes registered before serving."""
import os,subprocess,tempfile,socket,sys,time,httpx
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as td:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env=os.environ.copy();env.update(DIAVIFIN_PORT=str(port),DIAVIFIN_DATABASE_URL='sqlite:///'+str(Path(td)/'test.sqlite3'),DIAVIFIN_DEPLOYMENT_MODE='local');env.pop('DIAVIFIN_PILOT_ORIGIN',None)
    with open(Path(td)/'server.log','w+') as log:
        p=subprocess.Popen([sys.executable,'-m','backend.server'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            with httpx.Client(base_url='http://127.0.0.1:'+str(port),trust_env=False,timeout=2) as client:
                for i in range(60):
                    if p.poll() is not None:raise RuntimeError('Server exited')
                    try:
                        if client.get('/api/health').status_code==200:break
                    except httpx.HTTPError:pass
                    time.sleep(.15)
                else:raise RuntimeError('Startup timeout')
                for path in ('/workspace/test/business-cycle','/workspace/test/statement-builder','/workspace/test/financial-automation','/bi','/workspace/test/sage-exchange','/workflow-builder'):
                    r=client.get(path);assert r.status_code==200,(path,r.status_code)
                for path in ('real-estate','accounting-ledger','analytic-budget','fpa-review','party-account-links'):
                    assert client.get('/workspace/test/'+path).status_code==401,path
                r=client.get('/api/collab/workspaces/test/financial-automation/calendar',params={'as_of':'2026-03-20'});assert r.status_code==401,r.text
                assert client.get('/api/collab/bi/workspaces').status_code==401
                assert client.get('/api/collab/admin/workspaces/test/workflow-policy').status_code==401
                assert client.get('/api/collab/workspaces/test/real-estate',params={'as_of':'2026-03-20'}).status_code==401
        finally:
            if p.poll() is None:p.terminate()
            try:p.wait(timeout=10)
            except subprocess.TimeoutExpired:p.kill();p.wait()
print('PASS RC17 entrypoint: real loopback HTTP, RC15/16/17/18 routes registered, unauthenticated API denied.')

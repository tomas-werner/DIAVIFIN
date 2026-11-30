"""Admin diagnostic UI rendered against actual in-process API on synthetic data."""
import os,sys,tempfile,shutil,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.server import app
from backend import collaboration as c
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
H={'X-DIAVIFIN-Request':'workspace'};ROOT=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'ops.sqlite3')
    c.create_account('ops-admin','Synthetic admin','Synthetic-test-1!',True);c.create_account('ops-user','Synthetic collaborator','Synthetic-test-2!')
    a=TestClient(app);a.post('/api/collab/login',headers=H,json={'login':'ops-admin','password':'Synthetic-test-1!'}).raise_for_status();a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic workspace'}).raise_for_status()
    b=TestClient(app);b.post('/api/collab/login',headers=H,json={'login':'ops-user','password':'Synthetic-test-2!'}).raise_for_status();assert b.get('/api/ops/status').status_code==403
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1400,'height':920});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def bridge(path):
            r=a.get(path);return {'status':r.status_code,'data':r.json()}
        page.expose_function('opsTransport',bridge)
        html=a.get('/operations').text;inject='<script>window.fetch=async(path)=>{let r=await window.opsTransport(path);return new Response(JSON.stringify(r.data),{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
        page.set_content(html.replace('<script>',inject+'<script>',1));page.wait_for_selector('#details:not([hidden])');assert '2' in page.locator('#metrics').inner_text() and 'sqlite' in page.locator('#services').inner_text();page.locator('#refresh').click();page.wait_for_selector('#details:not([hidden])');assert not errors,errors
        page.screenshot(path=str(ROOT/'docs'/'operations_center.png'),full_page=True);browser.close()
    print('PASS RC4 operations UI: real admin API via in-process browser transport, restricted data and refresh.')

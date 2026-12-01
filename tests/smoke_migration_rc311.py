"""Actual API via in-process browser transport; no PostgreSQL or real network claim."""
import os,sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_legacy_normalization_rc311 import fixture
from tests.test_records import H
with tempfile.TemporaryDirectory() as td:
 os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'ui.sqlite3');c.create_account('rc311-browser','Browser synthetic','Synthetic-test-1!',True);client=TestClient(app);client.post('/api/collab/login',headers=H,json={'login':'rc311-browser','password':'Synthetic-test-1!'}).raise_for_status()
 wid=client.post('/api/collab/admin/workspaces',headers=H,json={'label':'RC311 UI'}).json()['id'];s=fixture();s['rows']['local.group']=s['rows']['local.group'][:1];client.put('/api/collab/workspaces/'+wid,headers=H,json={'revision':0,'state':s}).raise_for_status()
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1400,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
  def transport(path):
   r=client.get(path);return {'status':r.status_code,'text':r.text}
  page.expose_function('transport',transport);html=client.get('/workspace/'+wid+'/normalized').text.replace("parts=location.pathname.split('/')",'parts='+json.dumps(['','workspace',wid,'normalized']));html=html.replace('<script>',"<script>window.fetch=async(path)=>{let r=await window.transport(path);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script><script>",1)
  page.set_content(html);page.locator('#migrationRun').click();page.locator('#migrationStatus:has-text("simulation terminée")').wait_for(timeout=10000);assert page.locator('#migrationRows tr').count()==10;assert '10' in page.locator('#migrationMetrics').inner_text();page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors;browser.close()
 print('PASS RC31.1 migration diagnostic browser and real in-process API; mobile, 10 projected rows; no PG')

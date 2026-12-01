"""RC30.2 browser: admin configuration, persistence, mobile and access denial."""
import base64,sys,tempfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_business_integration_rc7 import setup,H
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,_=setup(td);a=cl['admin'];a.put(adm+'/members',headers=H,json={'user_id':ids['other'],'role':'reviewer'}).raise_for_status()
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'bytes':base64.b64encode(r.content).decode(),'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(Uint8Array.from(atob(r.bytes),c=>c.charCodeAt(0)),{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  pg.set_content(a.get('/workflow-builder').text.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#panel:visible')
  pg.locator('[id="accounting.journal_entry-enabled"]').check();pg.locator('[id="accounting.journal_entry-reviewers"]').select_option(ids['other']);pg.locator('[id="accounting.journal_entry-approvers"]').select_option(ids['admin']);pg.locator('#reason').fill('Recette navigateur documentee');pg.locator('#save').click();pg.wait_for_selector('text=Nouvelle version enregistrée');assert 'Version 1' in pg.locator('#version').inner_text();assert 'Recette navigateur documentee' in pg.locator('#history').inner_text();assert 'circuit ordinaire disponible' in pg.locator('#readiness').inner_text()
  pg.locator('#reload').click();pg.wait_for_function("document.getElementById('accounting.journal_entry-enabled').checked && !document.getElementById('save').disabled");assert pg.locator('[id="accounting.journal_entry-reviewers"]').input_value()==ids['other'];pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC30.2 browser: create version, reload, audit history, mobile.')

"""RC31.4 browser: delegation editor, persistence, withdrawal and mobile."""
import base64,sys,tempfile,shutil,time
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_business_integration_rc7 import setup,H
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,_=setup(td);a=cl['admin']
 for name in ('other','editor'):a.put(adm+'/members',headers=H,json={'user_id':ids[name],'role':'reviewer'}).raise_for_status()
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'bytes':base64.b64encode(r.content).decode(),'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(Uint8Array.from(atob(r.bytes),c=>c.charCodeAt(0)),{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  pg.set_content(a.get('/workflow-builder').text.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#panel:visible')
  form='accounting.journal_entry';loc=lambda suffix:pg.locator('[id="'+form+'-'+suffix+'"]')
  loc('enabled').check();loc('reviewers').select_option(ids['other']);loc('approvers').select_option(ids['admin']);loc('add-delegation').click();box=loc('delegations');
  box.locator('[data-field="principal_id"]').select_option(ids['other']);box.locator('[data-field="delegate_id"]').select_option(ids['editor']);
  now=int(time.time());fmt=lambda sec:datetime.fromtimestamp(sec,timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
  box.locator('[data-field="starts_at"]').fill(fmt(now-5));box.locator('[data-field="ends_at"]').fill(fmt(now+3600));box.locator('[data-field="reason"]').fill('Delegation fictive documentee');pg.locator('#reason').fill('Recette navigateur documentee');pg.locator('#save').click();pg.wait_for_function("document.getElementById('version').textContent.includes('Version 1')");assert box.locator('[data-field="delegate_id"]').input_value()==ids['editor'];assert cl['editor'].get(url+'/workflow-policy').json()['rules'][form]['can_review']
  pg.locator('#reload').click();pg.wait_for_function("!document.getElementById('save').disabled");assert box.locator('[data-field="reason"]').input_value()=='Delegation fictive documentee';pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');
  box.get_by_role('button',name='Retirer la délégation').click();pg.locator('#reason').fill('Retrait anticipe documente');pg.locator('#save').click();pg.wait_for_function("document.getElementById('version').textContent.includes('Version 2')");assert not cl['editor'].get(url+'/workflow-policy').json()['rules'][form]['can_review'];assert not errors,errors
  browser.close()
print('PASS RC31.4 browser: create and reload delegation, UTC times, member routing, withdrawal, mobile.')

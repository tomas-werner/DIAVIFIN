"""In-process Chromium check of the new continuity panel, no live data."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_opening_continuity_rc322a import setup_locked
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,acs,approve,post,update,state,rev,journals,result,req=setup_locked(td);a,e=cl['admin'],cl['editor']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':390,'height':844});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/annual-close').text;i=html.index('match=location.pathname.match');end=html.index(',wid=',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:];pg.set_content(html.replace('<script>',inject+'<script>',1))
  def choose():
   pg.wait_for_selector('#continuityPrior option[value="fy"]',state='attached');pg.locator('#continuityPrior').select_option('fy');pg.locator('#continuityNext').select_option('fy27')
  choose();pg.locator('#continuityRun').click();pg.wait_for_selector('#continuityStatus:has-text("Continuité à contrôler")');assert 'Ouverture absente' in pg.locator('#continuityRows').inner_text()
  r=post(e,url+'/closing-operations/preview',req);draft=post(e,url+'/closing-operations/proposals',{**req,'preview_sha256':r['proof']['sha256']});approve(draft['id'])
  pg.locator('#continuityRun').click();pg.wait_for_selector('#message:has-text("actualiser")');assert pg.locator('#continuityResult').is_hidden()
  pg.locator('#refresh').click();pg.wait_for_selector('#message:has-text("Dossier chargé")');choose();pg.locator('#continuityRun').click();pg.wait_for_selector('#continuityStatus:has-text("Continuité concordante")');assert '1000.0000' in pg.locator('#continuityRows').inner_text();assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC32.2A browser: missing openings, stale revision rejected, refresh, approved continuity, mobile layout.')

"""Chromium: RC32.2E adjustment gate, revision refresh and mobile layout."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_adjustment_review_rc322e import setup_review
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 cl,wid,url,accounts,journals,approve,post,update,state,rev,body,proposal=setup_review(td);a=cl['admin']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':390,'height':844});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/annual-close').text;i=html.index('match=location.pathname.match');end=html.index(',wid=',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:];pg.set_content(html.replace('<script>',inject+'<script>',1))
  def preview():
   pg.wait_for_selector('#snapshot option[value="bal"]',state='attached');pg.locator('#snapshot').select_option('bal');pg.locator('#external').fill('Balance fictive')
   for inp in pg.locator('#checks input').all():inp.fill('Justificatif fictif')
   pg.locator('#independent').check();pg.locator('#irreversible').check();pg.locator('#preview').click()
  preview();pg.wait_for_selector('#adjustmentStatus:has-text("2 blocage(s)")');assert 'Manquant' in pg.locator('#adjustmentRows').inner_text();assert 'Hors perimetre' in pg.locator('#adjustmentRows').inner_text();assert pg.locator('#commit').is_disabled()
  eid=proposal();approve(eid)
  pg.locator('#preview').click();pg.wait_for_selector('#message:has-text("actualiser"),#message:has-text("Actualiser")');assert pg.locator('#result').is_hidden()
  pg.locator('#refresh').click();pg.wait_for_selector('#message:has-text("Dossier chargé")');preview();pg.wait_for_selector('#adjustmentStatus:has-text("1 blocage(s)")');assert 'Rapproche' in pg.locator('#adjustmentRows').inner_text();assert pg.locator('#commit').is_disabled();assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC32.2E browser: missing, out of scope, stale revision, approval refresh and mobile.')

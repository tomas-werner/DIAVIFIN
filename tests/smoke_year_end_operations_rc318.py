"""Chromium against actual in-process API; no real network or financial data."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_year_end_operations_rc318 import setup_year_end
from tests.test_business_integration_rc7 import grant
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,ac,j,*rest=setup_year_end(td);a,e=cl['admin'],cl['editor'];ran=rest[-1]
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=e.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=e.get('/workspace/'+wid+'/year-end-operations').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#year option[value="fy27"]',state='attached');pg.locator('#year').select_option('fy27');pg.locator('#period').select_option('p27');pg.locator('#journal').select_option(j['OD']);pg.locator('#date').fill('2027-06-30');pg.locator('#number').fill('AFF-UI');pg.locator('#piece').fill('PV-UI');pg.locator('#evidence').fill('Decision fictive validee');pg.locator('#opening').select_option(ran);pg.locator('#result').select_option(ac['1191']);pg.locator('.dest-account').select_option(ac['1161']);pg.locator('.dest-amount').fill('1000');pg.locator('#validated').check();pg.locator('#duplicates').check();pg.locator('#preview').click();pg.wait_for_selector('#previewResult');assert '1000.0000' in pg.locator('#summary').inner_text();assert pg.locator('#lines tr').count()==2
  pg.locator('#number').fill('AFF-UI2');assert pg.locator('#save').is_disabled();pg.locator('#preview').click();pg.wait_for_selector('#previewResult');pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Brouillon créé")');assert 'AFF-UI2' in pg.locator('#history').inner_text()
  pg.locator('#kind').select_option('disposal');assert pg.locator('#disposal').is_visible();assert not pg.locator('#allocation').is_visible();pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');grant(a,adm,ids['editor']);pg.locator('#refresh').click();pg.wait_for_function("document.getElementById('preview').disabled && document.querySelectorAll('#history tr').length === 0");assert not errors,errors;browser.close()
print('PASS RC31.8 Chromium: actual allocation API, form invalidation, creation, disposal panel, mobile, revocation.')

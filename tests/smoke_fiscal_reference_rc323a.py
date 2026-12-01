"""Chromium recipe against synthetic authenticated transport."""
import json,shutil,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_statement_builder_rc15 import fixture
from tests.test_business_integration_rc7 import H
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm=fixture(td);a=cl['admin'];base=url+'/accounting-reference'
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});pg.set_default_timeout(12000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)))
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/accounting-reference').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#frameworkYears tr');pg.locator('#year').select_option('fy');pg.locator('#source').fill('Source fictive de recette');pg.locator('#addFiscalRule').click()
  fields=pg.locator('#fiscalRules tr').first.locator('input,select');assert fields.count()==9
  fields.nth(0).select_option('IS');fields.nth(1).fill('FICTIF');fields.nth(2).select_option('rate');fields.nth(3).fill('0.1234');fields.nth(6).fill('Societe fictive');fields.nth(7).fill('Base fictive');fields.nth(8).fill('Document non legal')
  pg.locator('#confirmed').check();pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Version 1 enregistrée")');assert a.get(base).json()['profiles'][0]['profile']['fiscal_rules'][0]['rate']=='0.1234'
  pg.locator('#taxYear').select_option('fy');pg.locator('#taxDay').fill('2026-02-01');pg.locator('#taxCode').fill('FICTIF');pg.locator('#taxLookup').click();pg.wait_for_selector('#taxStatus:has-text("Règle documentaire trouvée")');assert '0.1234' in pg.locator('#taxResult').inner_text()
  pg.locator('#taxType').select_option('RAS');assert pg.locator('#taxResult tr').count()==0;pg.locator('#taxLookup').click();pg.wait_for_selector('#taxStatus:has-text("aucun repli")');assert pg.locator('#taxResult tr').count()==0
  pg.locator('#taxType').select_option('TVA');assert pg.locator('#taxDirectionLabel').is_visible()
  pg.locator('#copyProfile').click();assert pg.locator('#fiscalRules tr').count()==1 and not pg.locator('#confirmed').is_checked()
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1'),pg.evaluate('document.documentElement.scrollWidth');assert not errors,errors;browser.close()
print('PASS RC32.3A Chromium: create, save, select by date, invalidate result, missing rule, historical copy and mobile.')

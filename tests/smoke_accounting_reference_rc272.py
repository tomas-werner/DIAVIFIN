"""Chromium, authenticated synthetic transport; local MPI read-only inventory."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_business_cycle_rc16 import fixture,H
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,_=fixture(td);a=cl['admin'];ledger=url+'/accounting-ledger';a.post(ledger+'/references',headers=H,json={'kind':'starter','revision':a.get(ledger).json()['revision']}).raise_for_status()
 raw=a.get(url).json();state=raw['state']
 for r in state['rows']['accounting.account']:r['values']['account_class']=r['values']['code'][0]
 a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
 ac={x['code']:x['id'] for x in a.get(ledger).json()['accounts']}
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/accounting-reference').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#year option[value="fy"]',state='attached');pg.locator('#standard').select_option('PCSI_2025');pg.locator('#source').fill('Référentiel fictif pour recette');pg.locator('#addMapping').click();pg.locator('#mappings select').nth(0).select_option(ac['3421']);pg.locator('#mappings select').nth(1).select_option('CLIENT');pg.locator('#mappings input').fill('Compte fictif');
  for aid,bucket in [('cash','CASH_A'),('sales','PROD_SALES')]:
   pg.locator('#addMapping').click();last=pg.locator('#mappings tr').last;last.locator('select').nth(0).select_option(aid);last.locator('select').nth(1).select_option(bucket);last.locator('input').fill('Mapping fictif')
  pg.locator('#addRule').click();inputs=pg.locator('#rules input');inputs.nth(0).fill('FIXTURE');inputs.nth(1).fill('0.2');inputs.nth(4).fill('Test synthétique');inputs.nth(5).fill('Pas un taux légal');pg.locator('#confirmed').check();pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Version 1 enregistrée")');assert pg.locator('#profile').input_value()
  pg.locator('#audit').click();pg.wait_for_selector('#results tr');assert pg.locator('#results tr').count()==4;pg.locator('#results tr').filter(has_text='F-01').locator('select').select_option('FIXTURE');assert pg.locator('#export').is_disabled();pg.locator('#audit').click();pg.wait_for_selector('#results tr:has-text("Concordance arithmétique")');assert '200.0000' in pg.locator('#results tr').filter(has_text='F-01').inner_text();assert 'Affectation documentée' in pg.locator('#mappingResults').inner_text()
  with pg.expect_download() as dl:pg.locator('#export').click()
  assert dl.value.suggested_filename=='controle_tva_documentaire.csv';assert 'RATE_MATCH' in Path(dl.value.path()).read_text(encoding='utf-8-sig');pg.locator('#snapshot').select_option('bal');pg.locator('#confirmMapping').check();pg.locator('#applyMapping').click();pg.wait_for_selector('#message:has-text("Mapping RC15 version 1 créé")');pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  if (ROOT/'DIAVIFIN_MPI.html').exists():
   off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda err:errors.append(str(err)));off.set_content((ROOT/'DIAVIFIN_MPI.html').read_text());off.wait_for_selector('h1:has-text("Comptabilité générale")');off.locator('[data-rc23=tab][data-id=reference]').click();off.wait_for_selector('#rc272Check');assert '109' in off.locator('#main').inner_text();off.locator('#rc272Base').fill('1000');off.locator('#rc272Rate').fill('0,2');off.locator('#rc272Vat').fill('200');off.locator('#rc272Check').click();assert 'référence' in off.locator('#rc272Result').inner_text();off.locator('#rc272Ref').fill('Référence fictive');off.locator('#rc272Check').click();assert 'Concordance' in off.locator('#rc272Result').inner_text();off.locator('#rc272Vat').fill('199.99');off.locator('#rc272Check').click();assert 'Écart à examiner' in off.locator('#rc272Result').inner_text();off.locator('#rc272Credit').check();off.locator('#rc272Check').click();assert '-200,0000' in off.locator('#rc272Result').inner_text();off.set_viewport_size({'width':390,'height':844});assert off.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC27.2 Chromium: profile, rule selection, audit, CSV download, MPI inventory, local decimal comparison, responsive layout; synthetic server transport.')

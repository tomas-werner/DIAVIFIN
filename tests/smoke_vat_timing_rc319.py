"""Chromium with actual in-process API; all figures fictional."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_vat_timing_rc319 import prepare
from tests.test_business_cycle_rc16 import H,grant
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,ac,j,pid,req,post,rev,allocs=prepare(td);a=cl['admin'];reader=cl['editor']
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900},accept_downloads=True);errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=reader.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/accounting-reference').text;i=html.index('match=location.pathname.match');end=html.index(',wid=',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:];pg.set_content(html.replace('<script>',inject+'<script>',1))
  pg.wait_for_selector('#profile option[value="'+pid+'"]',state='attached');pg.locator('#profile').select_option(pid)
  pg.locator('#audit').click();pg.wait_for_function('document.querySelectorAll("#results tr").length===6')
  for tr in pg.locator('#results tr').all():
   vat=tr.locator('td').nth(4).inner_text();tr.locator('select').select_option('ZERO' if float(vat)==0 else 'R20')
  pg.locator('#vatStart').fill('2026-02-01');pg.locator('#vatEnd').fill('2026-02-28');pg.locator('#vatScope').fill('Controle fictif de recette');pg.locator('#vatSale').select_option(ac['4455']);pg.locator('#vatPurchase').select_option(ac['34552']);pg.locator('#vatConfirm').check()
  pg.locator('#timingRegimeRef').fill('Regime fictif confirme');pg.locator('#timingEvidence').fill('pay-a; Justificatif vente\npay-buy-timing; Virement test\ninv-a; Debit test');pg.locator('#timingDeduct').fill('inv-tax-buy; 0.5; Fraction fictive');pg.locator('#timingConfirm').check();pg.locator('#timingRun').click()
  pg.wait_for_selector('#timingStatus:has-text("3 événements")');assert pg.locator('#timingRows tr').count()==3 and '150.0000' in pg.locator('#timingStats').inner_text() and '25.0000' in pg.locator('#timingStats').inner_text()
  with pg.expect_download() as download:pg.locator('#timingEvents').click()
  assert download.value.suggested_filename=='DIAVIFIN_TVA_TIMING_events.csv'
  pg.locator('#timingRegime').select_option('debits');assert pg.locator('#timingEvents').is_disabled() and pg.locator('#timingRows tr').count()==0
  pg.locator('#timingRun').click();pg.wait_for_selector('#timingStatus:has-text("2 événements")');assert '200.0000' in pg.locator('#timingStats').inner_text()
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  grant(a,adm,ids['editor']);pg.locator('#timingJson').click();pg.wait_for_function('document.querySelector("#timingJson").disabled && document.querySelector("#timingRows").children.length===0');assert not errors,errors
  browser.close()
print('PASS RC31.9 browser: explicit evidence, two regimes, partial results, CSV, invalidation, mobile, revoked access.')

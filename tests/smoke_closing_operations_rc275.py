"""Synthetic Chromium transport; UI proposal, RAN and comparative export."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_closing_operations_rc275 import setup_ops
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,ac,j,*_=setup_ops(td);a=cl['admin']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/closing-operations').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#year option[value="fy"]',state='attached');pg.locator('#year').select_option('fy');pg.locator('#source').select_option('adjust-1');pg.locator('#period').select_option('period');pg.locator('#journal').select_option(j['OD']);pg.locator('#date').fill('2026-12-31');pg.locator('#counter').select_option(ac['4411']);pg.locator('#number').fill('REG-UI');pg.locator('#piece').fill('JUST-UI');pg.locator('#convention').fill('Convention fictive');pg.locator('#documented').check();pg.locator('#noDuplicate').check();pg.locator('#preview').click();pg.wait_for_selector('#previewResult');assert '75.5000' in pg.locator('#entryLines').inner_text() and pg.locator('#entryLines tr').count()==2
  pg.locator('#number').fill('REG-UI2');assert pg.locator('#save').is_disabled();pg.locator('#preview').click();pg.wait_for_selector('#previewResult');pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Brouillon créé")');assert 'REG-UI2' in pg.locator('#history').inner_text()
  pg.locator('#kind').select_option('opening');pg.locator('#source').select_option('postclose');pg.locator('#journal').select_option(j['AN']);pg.locator('#date').fill('2026-01-01');pg.locator('#number').fill('RAN-UI');pg.locator('#postclosing').check();pg.locator('#preview').click();pg.wait_for_selector('#previewResult');assert '500.0000' in pg.locator('#entryLines').inner_text()
  pg.locator('#currentBalance').select_option('bal');pg.locator('#previousBalance').select_option('postclose');pg.locator('#compare').click();pg.wait_for_selector('#annexRows tr');assert '500.0000' in pg.locator('#annexRows').inner_text()
  with pg.expect_download() as dl:pg.locator('#export').click()
  assert dl.value.suggested_filename=='variations_patrimoniales_rc275.csv';assert '500.0000' in Path(dl.value.path()).read_text(encoding='utf-8-sig')
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda err:errors.append(str(err)));private=(ROOT/'DIAVIFIN_MPI.html').is_file();off.set_content((ROOT/('DIAVIFIN_MPI.html' if private else 'DIAVIFIN.html')).read_text());
  if not private:
   off.wait_for_selector('text=Bienvenue dans DIAVIFIN');off.locator('#side [data-id=accountingledger]').click()
  off.wait_for_selector('h1:has-text("Comptabilité générale")');off.locator('[data-rc23=tab][data-id=closingops]').click();off.wait_for_selector('#rc275Result');off.locator('#rc275Adjusted').fill('100');assert 'crédit' in off.locator('#rc275Result').inner_text();off.set_viewport_size({'width':390,'height':844});assert off.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  print("Bundle scope:","private MPI" if private else "public demo")
  browser.close()
print('PASS RC27.5 Chromium: preview, creation, stale form, RAN, comparison CSV, local simulation, mobile.')

"""Chromium with local synthetic FastAPI transport and standalone MPI history."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_closing_review_rc274 import setup_closing
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,*_=setup_closing(td);a=cl['admin']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/closing-review').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#year option[value="fy"]',state='attached');pg.locator('#year').select_option('fy');pg.locator('#period').select_option('period');pg.locator('#reference').select_option('bal');pg.locator('#external').fill('Balance fictive');pg.locator('#independent').check();pg.locator('#preview').click();pg.wait_for_selector('#result');assert pg.locator('#save').is_disabled();assert 'Contrôles incomplets' in pg.locator('#status').inner_text()
  for i in pg.locator('#checks input').all():i.fill('Référence fictive vérifiée')
  pg.locator('#preview').click();pg.wait_for_selector('#result');assert 'Éligible' in pg.locator('#status').inner_text();assert pg.locator('#balance tr').count()==2
  with pg.expect_download() as dl:pg.locator('#export').click()
  assert dl.value.suggested_filename=='balance_journal_rc274.csv';assert '1000.0000' in Path(dl.value.path()).read_text(encoding='utf-8-sig')
  pg.locator('#external').fill('Balance fictive modifiée');assert pg.locator('#save').is_disabled();pg.locator('#preview').click();pg.wait_for_selector('#result');pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Balance brouillon figée")');assert 'reçu' in pg.locator('#receipts').inner_text()
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda err:errors.append(str(err)));private=(ROOT/'DIAVIFIN_MPI.html').is_file();off.set_content((ROOT/('DIAVIFIN_MPI.html' if private else 'DIAVIFIN.html')).read_text());
  if not private:
   off.wait_for_selector('text=Bienvenue dans DIAVIFIN');off.locator('#side [data-id=accountingledger]').click()
  off.wait_for_selector('h1:has-text("Comptabilité générale")');off.locator('[data-rc23=tab][data-id=closing]').click();
  if private:
   off.wait_for_selector('#rc274Export');assert '2026-09-30' in off.locator('body').inner_text();assert 'Arrêté incomplet' in off.locator('body').inner_text();assert not off.locator('#rc274Export').is_disabled()
   with off.expect_download() as dl:off.locator('#rc274Export').click()
   assert dl.value.suggested_filename=='DIAVIFIN_continuite_RAN.csv';assert 'Écart MAD' in Path(dl.value.path()).read_text(encoding='utf-8-sig')
  else:
   # Public demo must not invent a historical balance or disclose MPI.
   assert not off.locator('#rc274Export').count() or off.locator('#rc274Export').is_disabled()
   assert 'MY PROMOTION IMMOBILI' not in off.locator('#top').inner_text()
   assert ('Créez une société' in off.locator('#main').inner_text() or 'Continuité non vérifiable' in off.locator('#main').inner_text())
  off.set_viewport_size({'width':390,'height':844});assert off.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  print("Bundle scope:","private MPI" if private else "public demo")
  browser.close()
print('PASS RC27.4 Chromium: checklist, comparison, frozen draft, CSV, historical RAN when private fixture present, public empty-source guard, mobile.')

"""Chromium with synthetic FastAPI transport, local standalone MPI simulation."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_asset_register_rc273 import setup_assets
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,ac,j=setup_assets(td);a=cl['admin'];ledger=url+'/accounting-ledger'
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/asset-register').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#asset option[value="asset-good"]',state='attached');pg.locator('#asset').select_option('asset-good');pg.wait_for_selector('#schedule tr');assert pg.locator('#schedule tr').count()==7;assert '100.0000' in pg.locator('#schedule tr').last.inner_text();assert 'Mouvement non approuvé' in pg.locator('#movementReview').inner_text()
  with pg.expect_download() as dl:pg.locator('#exportSchedule').click()
  assert dl.value.suggested_filename=='amortissement_theorique.csv';assert '900.0000' in Path(dl.value.path()).read_text(encoding='utf-8-sig')
  pg.locator('#journal').select_option(j['OD']);pg.locator('#expense').select_option(ac['6193']);pg.locator('#accum').select_option(ac['28355']);pg.locator('#number').fill('UI-01');pg.locator('#piece').fill('SIMULATION');pg.locator('#convention').fill('Convention fictive');pg.locator('#full').check();pg.locator('#prior').check();pg.locator('#dedupe').check();pg.locator('#preview').click();pg.wait_for_selector('#result');assert '128.5700' in pg.locator('#lines').inner_text();pg.locator('#piece').fill('SIMULATION2');assert pg.locator('#save').is_disabled();pg.locator('#preview').click();pg.wait_for_selector('#result');pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Brouillon créé")');pg.wait_for_selector('#schedule tr:has-text("draft")');assert a.get(ledger).json()['posted_count']==0
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  if (ROOT/'DIAVIFIN_MPI.html').exists():
   off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda err:errors.append(str(err)));off.set_content((ROOT/'DIAVIFIN_MPI.html').read_text());off.wait_for_selector('h1:has-text("Comptabilité générale")');off.locator('[data-rc23=tab][data-id=assets]').click();off.wait_for_selector('#rc273Calculate');off.locator('#rc273Cost').fill('1000');off.locator('#rc273Residual').fill('100');off.locator('#rc273Start').fill('2026-01');off.locator('#rc273Months').fill('7');off.locator('#rc273Calculate').click();assert off.locator('#rc273Schedule tr').count()==7;assert '900,00' in off.locator('#rc273Schedule tr').last.inner_text();assert '100,00' in off.locator('#rc273Schedule tr').last.inner_text();off.locator('#rc273Residual').fill('1100');assert off.locator('#rc273Export').is_disabled();off.locator('#rc273Calculate').click();assert 'Vérifier' in off.locator('#rc273Message').inner_text();off.set_viewport_size({'width':390,'height':844});assert off.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC27.3 Chromium: asset registry, movements review, theoretical plan CSV, balanced preview, draft, standalone simulation and mobile.')

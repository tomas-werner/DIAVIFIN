"""Chromium against synthetic API transport; no network or private records on shared screen."""
import sys,tempfile,shutil,json,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_real_estate_rc19 import fixture
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm=fixture(td);actor=cl['viewer']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=actor.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=actor.get('/workspace/'+wid+'/cycle-trace').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#rows tr');pg.locator('#cutoff').fill('2026-03-20');pg.locator('#refresh').click();pg.wait_for_selector('#message:has-text("Revue calculée")')
  pg.locator('#search').fill('TF-0001');pg.locator('#refresh').click();pg.wait_for_selector('#rows tr');assert 'TF-0001' in pg.locator('#rows').inner_text();assert '100.0000' in pg.locator('#rows').inner_text()
  pg.locator('#rows button').filter(has_text='s1').first.click();pg.wait_for_selector('#head:has-text("Relation")');assert 'property_payment_sale' in pg.locator('#rows').inner_text()
  with pg.expect_download() as dl:pg.locator('#export').click()
  rows=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert rows and all('s1' in (r['source_id'],r['target_id']) for r in rows)
  pg.locator('#search').fill('');pg.locator('[data-view=issues]').click();pg.wait_for_selector('#head:has-text("Anomalie")');assert 'MISSING_LAND_TITLE' in pg.locator('#rows').inner_text()
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda err:errors.append(str(err)));private=(ROOT/'DIAVIFIN_MPI.html').is_file();off.set_content((ROOT/('DIAVIFIN_MPI.html' if private else 'DIAVIFIN.html')).read_text());
  if not private:
   off.wait_for_selector('text=Bienvenue dans DIAVIFIN');off.locator('#side [data-id=accountingledger]').click()
  off.wait_for_selector('h1:has-text("Comptabilité générale")');off.locator('[data-rc23=tab][data-id=cycletrace]').click();off.wait_for_selector('h2:has-text("Traçabilité des cycles métiers")');assert 'Aucun rapprochement inféré ni transfert Sage' in off.locator('body').inner_text();off.set_viewport_size({'width':390,'height':844});assert off.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  print("Bundle scope:","private MPI" if private else "public demo")
  browser.close()
print('PASS RC28.2 Chromium: filter title, trace exact ID, CSV, issues, mobile, local tab.')

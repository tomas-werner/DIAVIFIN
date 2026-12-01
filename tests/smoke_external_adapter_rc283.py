"""Synthetic browser workflow, no external systems accessed."""
import tempfile,sys,json,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_business_integration_rc7 import setup
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,_=setup(td);actor=cl['editor']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=actor.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=actor.get('/workspace/'+wid+'/external-adapter').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#receive:enabled');pg.locator('#system').select_option('avialux');pg.locator('#dossier').fill('AV-DEMO');pg.locator('#event').fill('EV1');pg.locator('#external').fill('A1');pg.locator('#local').fill('cash');pg.locator('[data-field=code]').fill('5141');pg.locator('[data-field=name]').fill('Banque');pg.locator('#evidence').fill('Export fictif');pg.locator('#receive').click();pg.wait_for_selector('#rows tr');pg.wait_for_selector('#comparison tr');assert 'À contrôler' in pg.locator('#rows').inner_text();assert not pg.locator('#review').is_visible()
  actor=cl['admin'];pg.locator('#refresh').click();pg.wait_for_selector('#review:visible');pg.locator('#reviewEvidence').fill('Justificatif fictif');pg.locator('#independent').check();pg.locator('#attest').click();pg.wait_for_selector('#rows:has-text("Concordance attestée")');assert not pg.locator('#review').is_visible()
  with pg.expect_download() as dl:pg.locator('#export').click()
  out=json.loads(Path(dl.value.path()).read_text());assert out['events'][0]['state']=='attest_match' and out['native_transfer'] is False
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda err:errors.append(str(err)));private=(ROOT/'DIAVIFIN_MPI.html').is_file();off.set_content((ROOT/('DIAVIFIN_MPI.html' if private else 'DIAVIFIN.html')).read_text());
  if not private:
   off.wait_for_selector('text=Bienvenue dans DIAVIFIN');off.locator('#side [data-id=accountingledger]').click()
  off.wait_for_selector('h1:has-text("Comptabilité générale")');off.locator('[data-rc23=tab][data-id=externaladapter]').click();off.wait_for_selector('h2:has-text("Centre des adaptateurs externes")');assert 'Aucune connexion native à Sage ou Avialux' in off.locator('body').inner_text();off.set_viewport_size({'width':390,'height':844});assert off.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  print("Bundle scope:","private MPI" if private else "public demo")
  browser.close()
print('PASS RC28.3 browser: intake, distinct review, exact comparison, JSON export, mobile, local tab.')

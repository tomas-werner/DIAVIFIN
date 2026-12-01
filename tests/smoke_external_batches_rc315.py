"""Synthetic browser: preview, block, confirm, replay, stale and revoke."""
import tempfile,sys,json,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_business_integration_rc7 import setup,H,grant
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,_=setup(td);actor=cl['editor'];a=cl['admin']
 def event(n,local,code,name):return dict(system='avialux',dossier='AV-DEMO',event_id='E-'+n,entity='accounting.account',external_id='ACC-'+n,external_version=1,local_id=local,fields={'code':code,'name':name},evidence='Export fictif')
 events=[event('1','cash','5141','Banque'),event('2','sales','7111','Autre libelle')]
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=actor.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=actor.get('/workspace/'+wid+'/external-adapter').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#batchPreview:enabled')
  def load(events):pg.locator('#batchText').fill(json.dumps(events));pg.locator('#batchPreview').click();pg.wait_for_selector('#batchResult:visible')
  load([events[0],events[0]]);assert '1 bloqués' in pg.locator('#batchSummary').inner_text() and pg.locator('#batchCommit').is_disabled()
  file=Path(td)/'events.json';file.write_text(json.dumps(events));pg.locator('#batchFile').set_input_files(str(file));pg.wait_for_function("document.getElementById('batchText').value.includes('Autre libelle')")
  before=a.get(url).json()['revision'];pg.locator('#batchPreview').click();pg.wait_for_selector('#batchResult:visible');assert '1 écarts' in pg.locator('#batchSummary').inner_text();assert 'Autre libelle' in pg.locator('#batchRows').inner_text();assert a.get(url).json()['revision']==before
  with pg.expect_download() as dl:pg.locator('#batchReport').click()
  assert json.loads(Path(dl.value.path()).read_text())['counts']['conflict']==1
  pg.locator('#batchConfirm').check();pg.locator('#batchCommit').click();pg.wait_for_selector('#message:has-text("2 nouveaux reçus")');assert a.get(url).json()['revision']==before+1
  load(events);assert '2 rejeux' in pg.locator('#batchSummary').inner_text();pg.locator('#batchConfirm').check();pg.locator('#batchCommit').click();pg.wait_for_selector('#message:has-text("0 nouveaux reçus")');assert a.get(url).json()['revision']==before+1
  load(events);pg.locator('#batchText').fill(json.dumps(events+[events[0]]));assert not pg.locator('#batchResult').is_visible() and pg.locator('#batchCommit').is_disabled()
  pg.set_viewport_size({'width':390,'height':844});load(events);assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  grant(a,adm,ids['editor']);pg.locator('#batchConfirm').check();pg.locator('#batchCommit').click();pg.wait_for_selector('#message.error');assert pg.locator('#batchPreview').is_disabled() and not pg.locator('#batchResult').is_visible() and pg.locator('#rows tr').count()==0
  assert not errors,errors;browser.close()
print('PASS RC31.5 browser: JSON file, blocked duplicate, preview comparison, diagnostic export, atomic receipt, replay, input invalidation, mobile, revoked access cleared.')

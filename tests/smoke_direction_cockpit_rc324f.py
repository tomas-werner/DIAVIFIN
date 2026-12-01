"""Chromium against actual FastAPI routes through synthetic TestClient transport."""
import base64,sys,tempfile,shutil,zipfile,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_direction_cockpit_rc324f import fixture
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,ws,urls,q=fixture(td);v=cl['viewer']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'bytes':base64.b64encode(r.content).decode(),'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(Uint8Array.from(atob(r.bytes),c=>c.charCodeAt(0)),{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/direction-cockpit').text;pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#members .member');pg.locator('#add').click();pg.locator('#asOf').fill(q['as_of'])
  for i,s in enumerate(q['selections']):
   m=pg.locator('#members .member').nth(i);m.locator('.workspace').select_option(s['workspace_id']);m.locator('.receipt option').nth(1).wait_for(state='attached');m.locator('.receipt').select_option(s['receipt_id'])
   if s['scenario_id']:m.locator('.scenario').select_option(s['scenario_id'])
  pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert pg.locator('#summaryRows tr').count()==2 and pg.locator('#metrics tr').count()==22;assert '1100.0000' in pg.locator('#summaryRows').inner_text();assert '25.0000' in pg.locator('#budgets').inner_text();assert '60.0000' in pg.locator('#tasks').inner_text()
  pg.locator('#priority').select_option('priority');assert pg.locator('#alerts tr').count()==2;pg.locator('#filterSource').select_option(pg.locator('#filterSource option').nth(1).get_attribute('value'));assert pg.locator('#metrics tr').count()==11
  with pg.expect_download() as dl:pg.locator('#exportCsv').click()
  with zipfile.ZipFile(dl.value.path()) as z:assert len(z.namelist())==6 and json.loads(z.read('manifest.json'))['counts']['Indicateurs']==22
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  pg.locator('#horizon').fill('40');assert not pg.locator('#result').is_visible();assert pg.locator('#exportCsv').is_disabled()
  pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');raw=cl['admin'].get(urls[0]).json();raw['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifie';cl['admin'].put(urls[0],headers={'X-DIAVIFIN-Request':'workspace'},json={'revision':raw['revision'],'state':raw['state']}).raise_for_status();pg.locator('#exportCsv').click();pg.wait_for_function("document.querySelector('#message').className.includes('error')");assert not pg.locator('#result').is_visible();assert not errors,errors
  browser.close()
print('PASS RC32.4F browser: two companies, budget and tax results, filters, full ZIP, stale export, mobile, input invalidation.')

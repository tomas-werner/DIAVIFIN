"""Chromium with actual isolated FastAPI transport; no external service."""
import csv,io,json,shutil,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_financial_diagnostic_rc324b import setup
from tests.test_business_integration_rc7 import H
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,cur,prior,old=setup(td);a,v=cl['admin'],cl['viewer']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/financial-diagnostic').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1))
  pg.wait_for_selector('#choices input[value="'+cur+'"]');assert pg.locator('#calculate').is_disabled()
  for rid in (cur,old,prior):pg.locator('#choices input[value="'+rid+'"]').check()
  pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert pg.locator('#rows tr').count()==73 and pg.locator('#sources .card').count()==3 and pg.locator('#bridges .card').count()==2
  assert '100.0000' in pg.locator('#bridges').inner_text() and '0.0000' in pg.locator('#bridges').inner_text()
  pg.locator('#group').select_option('Rentabilité');line=pg.locator('#rows tr').filter(has_text='Marge nette').first;assert '-4.1667' in line.inner_text() and '-2.5000' in line.inner_text() and 'Baisse' in line.inner_text()
  with pg.expect_download() as dl:pg.locator('#exportMetrics').click()
  ex=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(ex)==219
  pg.wait_for_function('!document.getElementById("exportBridges").disabled')
  with pg.expect_download() as dl:pg.locator('#exportBridges').click()
  assert len(list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';')))==12
  pg.wait_for_function('!document.getElementById("exportJSON").disabled')
  with pg.expect_download() as dl:pg.locator('#exportJSON').click()
  assert len(json.loads(Path(dl.value.path()).read_text())['sources'])==3
  pg.wait_for_function('!document.getElementById("exportMetrics").disabled')
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
  pg.locator('#choices input[value="'+prior+'"]').uncheck();assert pg.locator('#result').is_hidden() and pg.locator('#exportMetrics').is_disabled()
  pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert 'non consecutifs' in pg.locator('#comparisons').inner_text() and 'Comparabilite' in pg.locator('#bridges').inner_text()
  s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifie';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();pg.locator('#exportMetrics').click();pg.wait_for_selector('#msg.error');assert pg.locator('#result').is_hidden() and pg.locator('#calculate').is_disabled();assert not errors,errors
  browser.close()
print('PASS RC32.4B Chromium: chronological sources, 73 series, exact variations, bridge and three downloads, gap, mobile, stale invalidation.')

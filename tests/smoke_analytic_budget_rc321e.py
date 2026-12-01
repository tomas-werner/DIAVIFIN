"""Browser integration: real FastAPI report and CSV, stale revision, responsive layout."""
import json,shutil,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_unified_projection_rc312 import setup
from tests.test_analytic_budget_rc321e import fixture
from tests.test_records import H
with tempfile.TemporaryDirectory() as td:
 a,e,o,wid,url,_=setup(td,analytic=True);q,_,_,_=fixture(a,e,url)
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1440,'height':900},accept_downloads=True);errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
  def bridge(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  page.expose_function('recipeTransport',bridge)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  path='/workspace/'+wid+'/analytic-budget';html=a.get(path).raise_for_status().text;assert 'Budget analytique / réalisé' in a.get('/workspace/'+wid+'/fpa-review').text
  html=html.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));page.set_content(html.replace('<script>',inject+'<script>',1))
  page.locator('#context:has-text("RC312 Synthetic")').wait_for();page.locator('#scenario').select_option('budget26');page.locator('#period').select_option('period');page.locator('#scope').select_option('working');page.locator('#calculate').click();page.locator('#rows:has-text("50.0000")').wait_for();assert '200.0000' in page.locator('#rows').inner_text() and 'Favorable' in page.locator('#rows').inner_text() and 'Réalisé absent' in page.locator('#rows').inner_text()
  with page.expect_download() as dl:page.locator('#export').click()
  assert dl.value.suggested_filename=='DIAVIFIN_budget_analytique.csv';assert '200.0000' in dl.value.path().read_text(encoding='utf-8-sig')
  page.locator('#type').select_option('forecast');assert page.locator('#result').is_hidden() and page.locator('#export').is_disabled();page.locator('#calculate').click();page.locator('#rows:has-text("-50.0000")').wait_for()
  raw=a.get(url).json();raw['state']['rows']['planning.budget_line'][0]['values']['amount']='160';a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status();page.locator('#export').click();page.locator('#message:has-text("Révision modifiée")').wait_for();assert page.locator('#result').is_hidden()
  page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors;browser.close()
 print('PASS RC32.1E Chromium: linked page, exact values, working mode, CSV download, invalidation and stale revision, mobile')

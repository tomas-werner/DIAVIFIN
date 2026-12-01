"""Chromium receipt selection, funding reconciliation, CSV and stale revision."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate,add_year
from tests.test_business_integration_rc7 import H
from backend.funding_table import FIELDS
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm=fixture(td);a,e,v=[cl[x] for x in ('admin','editor','viewer')];cur=generate(a,e,url);prior=generate(a,e,url,add_year(a,url,2025,'2025-12-31',800,300))
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':390,'height':844});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(15000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/funding-table').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#current option[value="'+cur+'"]',state='attached');pg.locator('#current').select_option(cur);pg.locator('#previous').select_option(prior);pg.locator('#scope').fill('Dossier annuel fictif');pg.locator('#confirm').check();pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert pg.locator('#rows tr').count()==10 and 'non documentés' in pg.locator('#flowStatus').inner_text()
  pg.locator('#withFlows').check();assert pg.locator('#result').is_hidden()
  for k in FIELDS:pg.locator('#'+k+'_amount').fill('100' if k=='caf' else '0');pg.locator('#'+k+'_ref').fill('Pièce fictive')
  pg.locator('#calculate').click();pg.wait_for_selector('#flowStatus:has-text("Concordance arithmétique")');assert pg.locator('#flowRows tr').count()==12
  with pg.expect_download() as dl:pg.locator('#export').click()
  rows=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert any(r['code']=='frf_gap' and r['current']=='0.0000' for r in rows)
  pg.locator('#caf_amount').fill('125');pg.locator('#calculate').click();pg.wait_for_selector('#flowStatus:has-text("Écart à justifier")');assert '25.0000' in pg.locator('#flowStatus').inner_text()
  s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifié';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();pg.locator('#calculate').click();pg.wait_for_selector('#message:has-text("actualiser")');assert pg.locator('#result').is_hidden();assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC32.2B browser: mobile, receipt selection, missing flows, documented flows, export, gap and stale revision.')

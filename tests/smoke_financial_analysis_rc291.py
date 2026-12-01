"""Chromium with local API transport, synthetic receipts only."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate,add_year
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm=fixture(td);a,e,v=[cl[x] for x in ('admin','editor','viewer')];cur=generate(a,e,url);prior=generate(a,e,url,add_year(a,url,2025,'2025-12-31',800,300));interim=generate(a,e,url,add_year(a,url,2024,'2024-09-30',500,100))
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/financial-analysis').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#current option[value="'+cur+'"]',state='attached');pg.locator('#current').select_option(cur);pg.locator('#previous').select_option(prior);pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert pg.locator('#rows tr').count()==73 and '600.0000' in pg.locator('#kpis').inner_text();assert 'compatibles' in pg.locator('#comparison').inner_text();pg.locator('#group').select_option('Structure');assert pg.locator('#rows tr').count()==9;pg.locator('#rows tr').filter(has_text='Trésorerie nette').get_by_role('button',name='Comptes').click();assert '5141' in pg.locator('#accounts').inner_text();assert pg.locator('#accounts tr').count()==2
  with pg.expect_download() as dl:pg.locator('#exportMetrics').click()
  report=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(report)==73 and next(r for r in report if r['code']=='CA')['growth_pct']=='25.0000'
  pg.locator('#previous').select_option(interim);pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert 'variations bloquées' in pg.locator('#comparison').inner_text();pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda err:errors.append(str(err)));private=(ROOT/'DIAVIFIN_MPI.html').is_file();off.set_content((ROOT/('DIAVIFIN_MPI.html' if private else 'DIAVIFIN.html')).read_text());
  if not private:
   off.wait_for_selector('text=Bienvenue dans DIAVIFIN');off.locator('#side [data-id=accountingledger]').click()
  off.wait_for_selector('h1:has-text("Comptabilité générale")');off.locator('[data-rc23=tab][data-id=financialanalysis]').click();off.wait_for_selector('h2:has-text("Financial Intelligence")');assert 'Aucun chiffre MPI nouveau' in off.locator('body').inner_text();off.set_viewport_size({'width':390,'height':844});assert off.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  print("Bundle scope:","private MPI" if private else "public demo")
  browser.close()
print('PASS RC29.1 browser: selection, comparison, metric drilldown, CSV download, incompatible periods, mobile and local tab (public or private).')

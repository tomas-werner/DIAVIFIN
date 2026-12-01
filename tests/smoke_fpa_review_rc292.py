"""Chromium with local API transport, synthetic scenario and verified RC15."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate
from tests.test_fpa_review_rc292 import prepare
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm=fixture(td);a,e,v=[cl[x] for x in ('admin','editor','viewer')];cur=generate(a,e,url);prepare(a,url)
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/fpa-review').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#scenario option[value="bp"]',state='attached');pg.locator('#scenario').select_option('bp');pg.locator('#periods').select_option('period');pg.locator('#receipt').select_option(cur)
  for name,sales,cost in [('fav','10','-5'),('adv','-20','10')]:
   pg.locator('#'+name).check();pg.locator('#'+name+'Sales').fill(sales);pg.locator('#'+name+'Cost').fill(cost)
  pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert pg.locator('#cards .metric').count()==3 and '304.0000' in pg.locator('#cards').inner_text();assert pg.locator('#forecastRows tr').count()==3 and pg.locator('#varianceRows tr').count()==4
  for button,n in [('exportForecast',3),('exportVariance',4)]:
   with pg.expect_download() as dl:pg.locator('#'+button).click()
   data=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(data)==n
  pg.locator('#favSales').fill('-1');assert not pg.locator('#result').is_visible();pg.locator('#calculate').click();pg.wait_for_selector('#message.error');assert 'signes cohérents' in pg.locator('#message').inner_text()
  pg.locator('#favSales').fill('10');pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda err:errors.append(str(err)));off.set_content((ROOT/'DIAVIFIN.html').read_text());off.wait_for_selector('text=Bienvenue dans DIAVIFIN');off.locator('#side [data-id=planning]').click();off.wait_for_selector('text=RC29.2 — Revue FP&A serveur');assert 'Mode autonome' in off.locator('body').inner_text();assert not errors,errors
  browser.close()
print('PASS RC29.2 browser: scenarios, sensitivity, signed variances, two CSVs, invalidation, mobile, standalone entry.')

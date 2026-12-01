"""RC32.4A browser: actual local FastAPI with test-client transport, synthetic data."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate,add_year
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm=fixture(td);a,e,v=[cl[k] for k in ('admin','editor','viewer')];cur=generate(a,e,url);prior=generate(a,e,url,add_year(a,url,2025,'2025-12-31',800,300))
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/financial-analysis').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#current option[value="'+cur+'"]',state='attached');pg.locator('#current').select_option(cur);pg.locator('#previous').select_option(prior);pg.locator('#calculate').click();pg.wait_for_selector('#result:visible')
  assert pg.locator('#rows tr').count()==73 and pg.locator('#qualityRows tr').count()==31
  assert '27 rubriques à zéro confirmé' in pg.locator('#qualitySummary').inner_text() and 'non calculables' in pg.locator('#qualitySummary').inner_text()
  pg.get_by_text('Rapprochement des rubriques primitives',exact=True).click();assert pg.locator('#qualityRows tr').filter(has_text='STOCK').first.is_visible()
  pg.locator('#group').select_option('Rentabilité');margin=pg.locator('#rows tr').filter(has_text='Marge nette').first
  assert 'Numérateur : 600.0000' in margin.inner_text() and 'Dénominateur : 1000.0000' in margin.inner_text() and 'Précédent : numérateur 500.0000' in margin.inner_text()
  margin.get_by_role('button',name='Comptes').click();assert 'Numérateur : 600.0000' in pg.locator('#traceLabel').inner_text()
  with pg.expect_download() as dl:pg.locator('#exportMetrics').click()
  data=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(data)==73 and next(x for x in data if x['code']=='LIQ_GENERALE')['calculation_status']=='zero_denominator'
  pg.locator('#group').select_option('Liquidité');assert 'Dénominateur nul : non calculable.' in pg.locator('#rows').inner_text()
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  pg.locator('#previous').select_option('');assert pg.locator('#result').is_hidden() and pg.locator('#exportMetrics').is_disabled()
  assert not errors,errors;browser.close()
print('PASS RC32.4A browser: coverage details, exact components, comparison, account drilldown, CSV, null ratio, mobile and selection invalidation.')

"""Chromium, actual in-process API, synthetic RC15 only."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate
from tests.test_business_integration_rc7 import H,grant
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm=fixture(td);a,e=cl['admin'],cl['editor'];rid=generate(a,e,url)
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900},accept_downloads=True);errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=e.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=e.get('/workspace/'+wid+'/financial-analysis').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1))
  pg.wait_for_selector('#current option[value="'+rid+'"]',state='attached');pg.locator('#current').select_option(rid);pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert pg.locator('#rows tr').count()==73
  def fill(values):
   for k,v in values.items():pg.locator('#adv_'+k).fill(v);pg.locator('#adv_ref_'+k).fill('=PIECE FICTIVE '+k)
   pg.locator('#advancedScope').fill('Perimetre fictif, exercice, MAD');pg.locator('#advancedConfirm').check()
  def calc(expected):
   pg.locator('#advancedCalculate').click();pg.wait_for_selector('#advancedOutput:visible');assert expected in pg.locator('#advancedValue').inner_text();assert not pg.locator('#advancedExport').is_disabled()
  pg.locator('#advancedCalculate').click();assert pg.locator('#advancedOutput').is_hidden() and pg.locator('#advancedExport').is_disabled()
  fill({'noncash_expenses':'100.0000','noncash_income':'20','disposal_book_value':'40','disposal_proceeds':'80','grant_income':'10'});calc('630.0000 MAD');assert pg.locator('#advancedRows tr').count()==7
  with pg.expect_download() as dl:pg.locator('#advancedExport').click()
  rows=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(rows)==10 and next(r for r in rows if r['code']=='value')['amount']=='630.0000'
  pg.locator('#adv_noncash_expenses').fill('110');assert pg.locator('#advancedOutput').is_hidden() and pg.locator('#advancedExport').is_disabled()
  pg.locator('#advancedMetric').select_option('DSCR');assert pg.locator('#advancedScope').input_value()=='' and not pg.locator('#advancedConfirm').is_checked()
  fill({'cfads':'-100','principal':'200','interest':'25'});calc('-0.4444')
  pg.locator('#advancedMetric').select_option('ROIC');fill({'operating_tax':'120','capital_start':'800','capital_end':'1000'});calc('53.3333 %')
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  # Revoking access must also clear the old output, not merely stop downloads.
  grant(a,adm,ids['editor']);pg.locator('#advancedExport').click();pg.wait_for_function('document.querySelector("#result").hidden && document.querySelector("#advancedOutput").hidden && document.querySelector("#advancedRows").children.length===0');assert pg.locator('#advancedExport').is_disabled() and pg.locator('#rows tr').count()==0 and pg.locator('#current option').count()==1 and not errors,errors
  browser.close()
print('PASS RC32.0 browser: three workpapers, explicit input, CSV, input and permission invalidation, mobile, actual in-process API.')

"""RC32.3B: Chromium declaration review through real API; fictional amounts."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_vat_timing_rc319 import prepare
from tests.test_business_cycle_rc16 import H,grant
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,ac,j,pid,req,post,rev,allocs=prepare(td);a=cl['admin'];reader=cl['editor']
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900},accept_downloads=True);errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=reader.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/accounting-reference').text;i=html.index('match=location.pathname.match');end=html.index(',wid=',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:];pg.set_content(html.replace('<script>',inject+'<script>',1))
  pg.wait_for_selector('#profile option[value="'+pid+'"]',state='attached');pg.locator('#profile').select_option(pid)
  pg.locator('#audit').click();pg.wait_for_function('document.querySelectorAll("#results tr").length===6')
  for tr in pg.locator('#results tr').all():
   vat=tr.locator('td').nth(4).inner_text();tr.locator('select').select_option('ZERO' if float(vat)==0 else 'R20')
  pg.locator('#vatStart').fill('2026-02-01');pg.locator('#vatEnd').fill('2026-02-28');pg.locator('#vatScope').fill('Controle fictif de recette');pg.locator('#vatSale').select_option(ac['4455']);pg.locator('#vatPurchase').select_option(ac['34552']);pg.locator('#vatConfirm').check()
  pg.locator('#timingRegimeRef').fill('Regime fictif confirme');pg.locator('#timingEvidence').fill('pay-a; Justificatif vente\npay-buy-timing; Virement test\ninv-a; Debit test');pg.locator('#timingDeduct').fill('inv-tax-buy; 0.5; Fraction fictive');pg.locator('#timingConfirm').check();pg.locator('#timingRun').click()
  pg.wait_for_selector('#timingStatus:has-text("3 événements")');assert pg.locator('#timingRows tr').count()==3 and '150.0000' in pg.locator('#timingStats').inner_text() and '25.0000' in pg.locator('#timingStats').inner_text()
  with pg.expect_download() as download:pg.locator('#timingEvents').click()
  assert download.value.suggested_filename=='DIAVIFIN_TVA_TIMING_events.csv'
  assert not pg.locator('#declarationRun').is_disabled()
  for field,value in {'declarationReference':'Brouillon fictif','declaredSales':'150','declaredPurchases':'25','priorCredit':'30','creditDate':'2026-01-31','creditReference':'Credit fictif','netAdjustments':'-5','adjustmentReference':'Correction fictive','declaredPayable':'90','closingCredit':'0'}.items():pg.locator('#'+field).fill(value)
  pg.locator('#declarationRun').click();pg.wait_for_selector('#declarationStatus:has-text("Concordance algébrique")');assert pg.locator('#declarationRows tr').count()==3 and '90.0000' in pg.locator('#declarationStats').inner_text() and 'non certifiée' in pg.locator('#declarationStatus').inner_text()
  with pg.expect_download() as dl:pg.locator('#declarationCsv').click()
  assert dl.value.suggested_filename=='DIAVIFIN_TVA_REVIEW_comparison.csv'
  with pg.expect_download() as transfer:pg.locator('#declarationRisk').click()
  envelope=json.loads(Path(transfer.value.path()).read_text(encoding='utf-8'));assert envelope['module']=='TVA' and envelope['workspace_id']==wid and len(envelope['expected_digest'])==64
  risk=reader.post(url+'/fiscal-risk',headers=H,json={'revision':reader.get(url).json()['revision'],'year_id':'fy','as_of':'2026-02-25','vat':envelope});assert risk.is_success,risk.text;assert risk.json()['sources']['TVA']['digest']==envelope['expected_digest']
  pg.locator('#declaredSales').fill('155');assert pg.locator('#declarationCsv').is_disabled() and pg.locator('#declarationRows tr').count()==0
  pg.locator('#declarationRun').click();pg.wait_for_selector('#declarationStatus:has-text("Incohérent")');assert '5.0000' in pg.locator('#declarationRows').inner_text()
  pg.locator('#timingRegime').select_option('debits');assert pg.locator('#timingEvents').is_disabled() and pg.locator('#timingRows tr').count()==0 and pg.locator('#declarationRun').is_disabled() and pg.locator('#declarationRows tr').count()==0
  pg.locator('#timingRun').click();pg.wait_for_selector('#timingStatus:has-text("2 événements")');assert '200.0000' in pg.locator('#timingStats').inner_text()
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  grant(a,adm,ids['editor']);pg.locator('#timingJson').click();pg.wait_for_function('document.querySelector("#timingJson").disabled && document.querySelector("#timingRows").children.length===0');assert not errors,errors
  browser.close()
print('PASS RC32.3B browser: declaration comparisons, CSV, gap, timing and input invalidation, mobile, revoked access.')

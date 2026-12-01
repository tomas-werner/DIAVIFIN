"""Browser recipe: documentary calendar, filters, exports, revision invalidation."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_tax_calendar_rc323e import setup_calendar
from tests.test_business_integration_rc7 import H
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,rev=setup_calendar(td);a,v=cl['admin'],cl['viewer']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':390,'height':844});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(15000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/tax-calendar').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#year option[value="fy"]',state='attached');pg.locator('#year').select_option('fy');pg.locator('#asOf').fill('2026-02-25');pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert pg.locator('#tasks tr').count()==12 and pg.locator('#obligations tr').count()==4
  assert '60.0000' in pg.locator('#tasks').inner_text() and '2027-03-31' in pg.locator('#tasks').inner_text() and 'PERIOD_WITHOUT_SCHEDULE' in pg.locator('#issues').inner_text()
  pg.locator('#kind').select_option('payment');pg.locator('#status').select_option('late');assert pg.locator('#tasks tr').count()==2 and 'Partiel' in pg.locator('#tasks').inner_text()
  pg.locator('#search').fill('TVA');assert pg.locator('#tasks tr').count()==1
  with pg.expect_download() as dl:pg.locator('#exportTasks').click()
  rows=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(rows)==12 and next(x for x in rows if x['task_id']=='vat-p1:payment')['remaining_as_of']=='60.0000'
  with pg.expect_download() as dl:pg.locator('#exportObligations').click()
  assert 'periods_without_schedule' in Path(dl.value.path()).read_text(encoding='utf-8-sig')
  pg.locator('#asOf').fill('2026-04-01');assert pg.locator('#result').is_hidden();pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');pg.locator('#kind').select_option('all');pg.locator('#status').select_option('done');pg.locator('#search').fill('');assert 'Paiement futur fictif' in pg.locator('#tasks').inner_text()
  s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifie';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();pg.locator('#exportJson').click();pg.wait_for_selector('#message:has-text("actualiser")');assert pg.locator('#result').is_hidden();assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC32.3E browser: fiscal calendar, date and horizon, task filters, full CSV, stale export and mobile.')

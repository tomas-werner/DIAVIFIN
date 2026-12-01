"""Chromium to actual isolated FastAPI, with synthetic policy."""
import csv,io,json,shutil,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_financial_diagnostic_rc324b import setup
from tests.test_financial_scoring_rc324c import valid_policy
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,cur,prior,old=setup(td);v=cl['viewer']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/financial-scoring').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#receipt option[value="'+cur+'"]',state='attached');pg.locator('#receipt').select_option(cur)
  assert pg.locator('#calculate').is_disabled();policy=valid_policy()
  for k in ('name','sector','version','reference'):pg.locator('#'+k).fill(policy[k])
  for i,r in enumerate(policy['criteria']):
   if i:pg.locator('#add').click()
   b=pg.locator('.criterion').nth(i)
   for k,val in r.items():
    e=b.locator('[data-field="'+k+'"]');e.select_option(val) if k in ('code','direction') else e.fill(val)
  assert not pg.locator('#calculate').is_disabled();pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert '57.5000 / 100' in pg.locator('#summary').inner_text() and pg.locator('#rows tr').count()==3
  with pg.expect_download() as dl:pg.locator('#exportCSV').click()
  rows=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(rows)==3 and rows[0]['global_score']=='57.5000'
  pg.wait_for_function('!document.getElementById("exportJSON").disabled')
  with pg.expect_download() as dl:pg.locator('#exportJSON').click()
  assert json.loads(Path(dl.value.path()).read_text())['score']=='57.5000'
  pg.wait_for_function('!document.getElementById("exportCSV").disabled');pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
  pg.locator('.criterion').nth(2).locator('[data-field="code"]').select_option('LIQ_GENERALE');assert pg.locator('#result').is_hidden() and pg.locator('#exportCSV').is_disabled();pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert 'Non calculable' in pg.locator('#summary').inner_text() and '75.0000 %' in pg.locator('#summary').inner_text()
  assert not errors,errors;browser.close()
 print('PASS RC32.4C browser: editable policy, exact weighted score, CSV/JSON, invalidation, missing ratio, mobile.')

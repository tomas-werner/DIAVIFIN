"""Chromium exercising actual API with isolated synthetic DCF."""
import csv,io,json,shutil,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_valuation_review_rc324d import setup
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,s=setup(td);v=cl['viewer']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),args=['--no-sandbox']);pg=browser.new_page(accept_downloads=True,viewport={'width':1200,'height':850});errors=[];pg.on('pageerror',lambda e:errors.append(str(e)))
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/valuation-review').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#model option[value="dcf"]',state='attached');pg.locator('#model').select_option('dcf');pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert '8.5000 %' in pg.locator('#cards').inner_text() and pg.locator('#sens td').count()==9 and pg.locator('#sens .base').count()==1
  with pg.expect_download() as dl:pg.locator('#csv').click()
  rs=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert sum(x['kind']=='sensitivity' for x in rs)==9
  pg.wait_for_function('!document.getElementById("json").disabled')
  with pg.expect_download() as dl:pg.locator('#json').click()
  d=json.loads(Path(dl.value.path()).read_text());assert d['rate_pct']=='8.5000' and not d['published']
  pg.wait_for_function('!document.getElementById("csv").disabled');pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
  pg.locator('#growthStep').fill('8');assert pg.locator('#result').is_hidden() and pg.locator('#csv').is_disabled();pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert pg.locator('#sens .invalid').count()>=1 and 'Non calculable' in pg.locator('#sens').inner_text();assert not errors,errors;browser.close()
 print('PASS RC32.4D browser: stored model selection, nine cells, two exports, invalidation, invalid sensitivity, mobile.')

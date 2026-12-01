"""Chromium: dashboard selection, filtering, two binary downloads and mobile."""
import base64,io,sys,tempfile,shutil,zipfile,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_group_review_rc293 import fixture
from openpyxl import load_workbook
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,(w1,w2),urls,req=fixture(td);v=cl['viewer']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'bytes':base64.b64encode(r.content).decode(),'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(Uint8Array.from(atob(r.bytes),c=>c.charCodeAt(0)),{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/management-reporting').text;pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#members .member');pg.locator('#add').click()
  for i,s in enumerate(req['members']):
   m=pg.locator('#members .member').nth(i);m.locator('.workspace').select_option(s['workspace_id']);m.locator('.receipt option').nth(1).wait_for(state='attached');m.locator('.receipt').select_option(s['receipt_id'])
  pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert pg.locator('#summaryRows tr').count()==2 and pg.locator('#metrics tr').count()==68;assert '1100.0000' in pg.locator('#summaryRows').inner_text();pg.locator('#filterCode').select_option('CA');assert pg.locator('#metrics tr').count()==2;pg.locator('#filterCode').select_option('CAF');assert 'Ventilation' in pg.locator('#metrics').inner_text()
  with pg.expect_download() as dl:pg.locator('#exportCsv').click()
  with zipfile.ZipFile(dl.value.path()) as z:assert len(z.namelist())==7 and json.loads(z.read('manifest.json'))['row_counts']['Indicateurs']==68
  with pg.expect_download() as dl:pg.locator('#exportXlsx').click()
  w=load_workbook(io.BytesIO(Path(dl.value.path()).read_bytes()));assert w['Indicateurs'].max_row==69
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  pg.locator('#members .member').first.locator('.receipt').select_option('');assert not pg.locator('#result').is_visible();assert pg.locator('#calculate').is_disabled()
  off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda e:errors.append(str(e)));off.set_content((ROOT/'DIAVIFIN.html').read_text());off.wait_for_selector('text=Bienvenue dans DIAVIFIN');off.locator('#side [data-id=reportingcenter]').click();off.wait_for_selector('text=RC29.4 — Reporting de direction');assert 'Mode autonome' in off.locator('body').inner_text();assert not errors,errors
  browser.close()
print('PASS RC29.4 browser: select, filter, exact values, two binary downloads, mobile, stale UI and standalone link.')

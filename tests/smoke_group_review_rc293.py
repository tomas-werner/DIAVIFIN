"""Chromium: cross-dossier group review, matches, export, mobile and offline entry."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_group_review_rc293 import fixture
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,(w1,w2),urls,req=fixture(td);v=cl['viewer']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/group-review').text;pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#members .member:nth-child(2)');pg.locator('#groupLabel').fill(req['group_label']);pg.locator('#scopeNote').fill(req['scope_note']);pg.locator('#scope').check();pg.locator('#policies').check()
  for i,s in enumerate(req['members']):
   m=pg.locator('#members .member').nth(i);m.locator('.workspace').select_option(s['workspace_id']);m.locator('.receipt option').nth(1).wait_for(state='attached');m.locator('.receipt').select_option(s['receipt_id']);m.locator('.entity').fill(s['entity_key']);m.locator('.ref').fill(s['scope_reference'])
  pg.locator('#loadAccounts').click();pg.wait_for_selector('#result:visible');assert '1700.0000' in pg.locator('#cards').inner_text();assert pg.locator('#statementRows tr').count()==43
  for i,x in enumerate(req['matches']):
   pg.locator('#addMatch').click();m=pg.locator('#matches .match').nth(i);m.locator('.kind').select_option(x['kind']);m.locator('.a').select_option(json.dumps([x['a_workspace'],x['a_account']],separators=(',',':')));m.locator('.b').select_option(json.dumps([x['b_workspace'],x['b_account']],separators=(',',':')))
   for field,css in [('reference','reference'),('a_amount','amountA'),('b_amount','amountB'),('evidence_a','evidenceA'),('evidence_b','evidenceB')]:m.locator('.'+css).fill(x[field])
  pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert '1600.0000' in pg.locator('#cards').inner_text() and '2000.0000' in pg.locator('#cards').inner_text();assert pg.locator('#matchRows tr').count()==2
  for btn,n in [('Statements',43),('Matches',2),('Accounts',11),('Members',2)]:
   with pg.expect_download() as dl:pg.locator('#export'+btn).click()
   data=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(data)==n
  pg.locator('.amountB').first.fill('80');assert not pg.locator('#result').is_visible();pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert 'difference_not_eliminated' in pg.locator('#matchRows').inner_text();pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda e:errors.append(str(e)));off.set_content((ROOT/'DIAVIFIN.html').read_text());off.wait_for_selector('text=Bienvenue dans DIAVIFIN');off.locator('#side [data-id=reviewcenter]').click();off.locator('[data-action=rvTab][data-id=group]').click();off.wait_for_selector('text=RC29.3 — Préconsolidation multisociété');assert 'Mode autonome' in off.locator('body').inner_text();assert not errors,errors
  browser.close()
print('PASS RC29.3 browser: selection, verified sources, symmetric matches, four CSVs, discrepancy, mobile and standalone link.')

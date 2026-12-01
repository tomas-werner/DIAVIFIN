"""Chromium: documentary ownership tree, aggregation gate, CSV, mobile."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_group_review_rc293 import fixture
from tests.test_group_scope_rc324e import third_company,holding
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,(w1,w2),(u1,u2),req=fixture(td);v=cl['viewer'];w3,u3,m3=third_company(cl['admin'],cl['editor'],ids,u2);req['members'].append(m3)
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  pg.set_content(v.get('/group-review').text.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#members .member:nth-child(2)');pg.locator('#addMember').click();pg.locator('#groupLabel').fill(req['group_label']);pg.locator('#scopeNote').fill(req['scope_note']);pg.locator('#scope').check();pg.locator('#policies').check()
  for i,s in enumerate(req['members']):
   m=pg.locator('#members .member').nth(i);m.locator('.workspace').select_option(s['workspace_id']);m.locator('.receipt option').nth(1).wait_for(state='attached');m.locator('.receipt').select_option(s['receipt_id']);m.locator('.entity').fill(s['entity_key']);m.locator('.ref').fill(s['scope_reference'])
  pg.locator('#scopeDetailed').check();pg.locator('#buildOwnership').click();assert pg.locator('#ownershipInputs .member').count()==2
  for i,h in enumerate([holding(w1,w2,'80','90'),holding(w2,w3,'60','70')]):
   m=pg.locator('#ownershipInputs .member').nth(i);m.locator('.owner').select_option(h['owner_workspace']);m.locator('.method').select_option(h['method'])
   for field,css in [('capital_pct','capital'),('voting_pct','votes'),('effective_from','from'),('evidence','evidence'),('decision_reference','decision')]:m.locator('.'+css).fill(h[field])
  pg.locator('#checkOwnership').click();pg.wait_for_selector('#scopeResult:visible');assert pg.locator('#ownershipRows tr').count()==3 and '48' in pg.locator('#ownershipRows tr').last.inner_text();assert 'compatible' in pg.locator('#scopeStatus').inner_text();assert not pg.locator('#result').is_visible()
  with pg.expect_download() as dl:pg.locator('#exportOwnership').click()
  data=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(data)==3 and data[-1]['group_interest_pct']=='48'
  pg.locator('#ownershipInputs .method').first.select_option('equity');assert not pg.locator('#scopeResult').is_visible();pg.locator('#checkOwnership').click();pg.wait_for_selector('#scopeResult:visible');assert 'Agrégation bloquée' in pg.locator('#scopeStatus').inner_text() and 'non prise en charge' in pg.locator('#ownershipIssues').inner_text()
  pg.locator('#loadAccounts').click();pg.wait_for_function("document.querySelector('#message').classList.contains('error')");assert not pg.locator('#result').is_visible()
  pg.locator('#ownershipInputs .method').first.select_option('global');pg.locator('#loadAccounts').click();pg.wait_for_selector('#result:visible');assert '2500.0000' in pg.locator('#cards').inner_text() and pg.locator('#scopeResult').is_visible()
  with pg.expect_download() as dl:pg.locator('#exportOwnership').click()
  data=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(data)==3 and data[-1]['group_interest_pct']=='48'
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC32.4E browser: three members, ownership chain 48%, scope CSV, equity blocked, aggregate CSV, invalidation and mobile.')

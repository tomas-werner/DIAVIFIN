"""Chromium synthetic IS workpaper workflow, including mobile and stale export."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_income_tax_review_rc323c import setup_tax
from tests.test_business_integration_rc7 import H
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,cur=setup_tax(td);a,v=cl['admin'],cl['viewer']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':390,'height':844});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(15000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/income-tax').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#source option[value="'+cur+'"]',state='attached');pg.locator('#source').select_option(cur);pg.locator('#scope').fill('Dossier annuel fictif');pg.locator('#confirm').check();pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert '600.0000' in pg.locator('#metrics').inner_text() and 'Non calculable' in pg.locator('#metrics').inner_text()
  pg.locator('#withAdjustments').check();assert pg.locator('#result').is_hidden();pg.locator('#adjustmentRef').fill('Liste fictive');pg.locator('#add').click();pg.locator('#adj_1_label').fill('Charge réintégrée');pg.locator('#adj_1_amount').fill('100');pg.locator('#adj_1_ref').fill('Pièce fictive');pg.locator('#add').click();pg.locator('#adj_2_kind').select_option('deduction');pg.locator('#adj_2_label').fill('Déduction');pg.locator('#adj_2_amount').fill('50');pg.locator('#adj_2_ref').fill('Pièce fictive')
  for key,amount in [('loss_used','100'),('minimum_tax','75'),('gross_tax','67.87'),('advances','80')]:pg.locator('#'+key+'_amount').fill(amount);pg.locator('#'+key+'_ref').fill('Pièce fictive')
  pg.locator('#rule').fill('FICTIF');pg.locator('#basis').select_option('ordinary');pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert all(x in pg.locator('#metrics').inner_text() for x in ['550.0000','67.8700','-12.1300']);assert 'GROSS_BELOW_DOCUMENTED_MINIMUM' in pg.locator('#issues').inner_text()
  with pg.expect_download() as dl:pg.locator('#export').click()
  rows=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert rows[-1]['amount']=='-12.1300' and all(r['tax_return_eligible']=='false' for r in rows)
  with pg.expect_download() as dl:pg.locator('#exportAdjustments').click()
  rows=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len(rows)==2 and rows[1]['kind']=='deduction'
  with pg.expect_download() as transfer:pg.locator('#riskParams').click()
  envelope=json.loads(Path(transfer.value.path()).read_text(encoding='utf-8'));assert envelope['module']=='IS' and envelope['workspace_id']==wid and len(envelope['expected_digest'])==64
  risk=v.post(url+'/fiscal-risk',headers=H,json={'revision':v.get(url).json()['revision'],'year_id':'fy','as_of':'2026-02-25','income_tax':envelope});assert risk.is_success,risk.text;assert risk.json()['sources']['IS']['digest']==envelope['expected_digest']
  pg.locator('#advances_amount').fill('0');assert pg.locator('#result').is_hidden();pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert '67.8700' in pg.locator('#metrics').inner_text()
  s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifié';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();pg.locator('#export').click();pg.wait_for_selector('#message:has-text("actualiser")');assert pg.locator('#result').is_hidden();assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC32.3C browser: mobile, missing vs zero, adjustment lines, rate selection, gross candidate, both CSVs and stale export.')

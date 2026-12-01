"""Browser synthetic RAS worksheet: selected sources, missing amounts, CSV and stale state."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_withholding_review_rc323d import setup_ras
from tests.test_business_integration_rc7 import H
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,rev=setup_ras(td);a,v=cl['admin'],cl['viewer']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':390,'height':844});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(15000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/withholding-review').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#year option[value="fy"]',state='attached');pg.locator('#year').select_option('fy');pg.locator('#start').fill('2026-02-01');pg.locator('#end').fill('2026-02-28');pg.locator('#scope').fill('Dossier fictif');pg.locator('#confirm').check();pg.locator('#loadPairs').click();pg.wait_for_selector('#sourceInfo:has-text("2 paire(s)")');pg.locator('#add').click();pg.locator('#pair_1').select_option(label=next(x for x in pg.locator('#pair_1 option').all_text_contents() if '538.3000' in x));pg.locator('#ref_1').fill('Solde complet fictif');pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert 'Non calculable' in pg.locator('#metrics').inner_text()
  pg.locator('#rule_1').select_option('FICTIF')
  for k,amount in [('basis','500'),('withheld','61.70'),('booked','61.70'),('remitted','60')]:pg.locator('#'+k+'_1_amount').fill(amount);pg.locator('#'+k+'_1_ref').fill('Pièce fictive '+k)
  assert pg.locator('#result').is_hidden();pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert all(x in pg.locator('#metrics').inner_text() for x in ['538.3000','61.7000','1.7000']);assert 'REMITTANCE_GAP' in pg.locator('#issues').inner_text()
  with pg.expect_download() as dl:pg.locator('#export').click()
  rows=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert rows[0]['outstanding']=='1.7000' and rows[0]['tax_return_eligible']=='false'
  with pg.expect_download() as dl:pg.locator('#exportIssues').click()
  assert 'REMITTANCE_GAP' in Path(dl.value.path()).read_text(encoding='utf-8-sig')
  with pg.expect_download() as transfer:pg.locator('#riskParams').click()
  envelope=json.loads(Path(transfer.value.path()).read_text(encoding='utf-8'));assert envelope['module']=='RAS' and envelope['workspace_id']==wid and len(envelope['expected_digest'])==64
  risk=v.post(url+'/fiscal-risk',headers=H,json={'revision':v.get(url).json()['revision'],'year_id':'fy','as_of':'2026-02-25','withholding':envelope});assert risk.is_success,risk.text;assert risk.json()['sources']['RAS']['digest']==envelope['expected_digest']
  pg.locator('#remitted_1_amount').fill('61.70');assert pg.locator('#result').is_hidden();pg.locator('#calculate').click();pg.wait_for_selector('#result:visible');assert 'Concordance documentaire' in pg.locator('#meta').inner_text()
  s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifié';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();pg.locator('#export').click();pg.wait_for_selector('#message:has-text("actualiser")');assert pg.locator('#result').is_hidden();assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC32.3D browser: source selection, missing vs zero, dated rule, CSV, stale export and mobile.')

"""Chromium mobile workpaper, partial disclosure, CSV export and stale revision."""
import tempfile,sys,json,shutil,csv,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_statement_builder_rc15 import fixture
from tests.test_etic_review_rc322c import seed,declarations
from tests.test_business_integration_rc7 import H
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm=fixture(td);a,e,v=[cl[x] for x in ('admin','editor','viewer')];rid=seed(a,e,url)
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':390,'height':844});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(15000)
  def transport(path,method,headers,body):
   r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=v.get('/workspace/'+wid+'/etic-review').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#receipt option[value="'+rid+'"]',state='attached');pg.locator('#receipt').select_option(rid);pg.locator('#confirm').check();pg.locator('#load').click();pg.wait_for_selector('#accounts .item');assert pg.locator('#accounts .item').count()==6
  pg.locator('#calculate').click();pg.wait_for_selector('#result');assert 'À contrôler' in pg.locator('#summary').inner_text() and pg.locator('#export').is_enabled()
  dec=declarations();codes={'fixed':'2321','amort':'2832','prov':'1511','customer':'3421','supplier':'4411','loan':'1481'}
  for key,d in dec.items():
   card=pg.locator('#accounts .item').filter(has_text=codes[key]);inputs=card.locator('input');vals=list(d['amounts'].values())+[d['reference']];assert inputs.count()==len(vals)
   for i,val in enumerate(vals):inputs.nth(i).fill(val)
  note=pg.locator('#notes .item').first;note.locator('textarea').fill('Méthode fictive');note.locator('input').fill('Référence fictive')
  assert pg.locator('#export').is_disabled();pg.locator('#calculate').click();pg.wait_for_selector('#summary tr:has-text("Concordant sur le périmètre")');assert pg.locator('#summary tr:has-text("Concordant sur le périmètre")').count()==5
  with pg.expect_download() as dl:pg.locator('#export').click()
  rows=list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8-sig')),delimiter=';'));assert len([r for r in rows if r['kind']=='account'])==6 and all(r['status']=='matched' for r in rows if r['kind']=='account')
  card=pg.locator('#accounts .item').filter(has_text='2321');card.locator('input').nth(0).fill('60');card.locator('input').nth(1).fill('30');pg.locator('#calculate').click();pg.wait_for_selector('#accounts .status:has-text("Écart à justifier")');assert '0.0000' in card.locator('.status').inner_text()
  s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifié';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();pg.locator('#calculate').click();pg.wait_for_selector('#message:has-text("actualiser")');assert pg.locator('#export').is_disabled();assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC32.2C browser: mobile, annual source, six account declarations, five matched sections, CSV, net/gross gap, stale revision.')

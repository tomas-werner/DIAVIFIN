"""Chromium with synthetic FastAPI transport: prepare, download, independent reconciliation, mobile."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_closing_review_rc274 import setup_closing
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,*_=setup_closing(td);base=url+'/sage-exchange';actor=[cl['editor']]
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=actor[0].request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=actor[0].get('/workspace/'+wid+'/sage-exchange').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#candidates input');pg.locator('#candidates input').first.check();assert pg.locator('#mapping input').count()==3
  pg.locator('#target').fill('SAGE-RECETTE');pg.locator('#reference').fill('Mapping fictif UI');pg.locator('#checked').check();pg.locator('#preview').click();pg.wait_for_selector('#previewResult');assert pg.locator('#previewRows tr').count()==2
  pg.locator('#reference').fill('Mapping fictif UI v2');assert pg.locator('#save').is_disabled();pg.locator('#preview').click();pg.wait_for_selector('#previewResult');pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Lot figé")');assert 'Préparé / réservé' in pg.locator('#packages').inner_text()
  pkg=actor[0].get(base).json()['packages'][0];pid=pkg['id']
  with pg.expect_download() as dl:pg.locator('#packages button').first.click()
  data=json.loads(Path(dl.value.path()).read_text());assert data['package_id']==pid and data['sha256']==pkg['sha256']
  # Synthetic independent fixture; real deployments must use a separate external source.
  fields=('source_line_id','date','journal','account','piece','debit','credit','auxiliary_code','cheque_number','matching_code','piece_date');lines=[{**{k:x[k] for k in fields},'external_entry_id':'EXT-UI','external_line_id':str(i+1)} for i,x in enumerate(data['lines'])]
  actor[0]=cl['admin'];pg.locator('#refresh').click();pg.wait_for_selector('#ackPackage option[value="'+pid+'"]',state='attached');pg.locator('#ackPackage').select_option(pid);pg.locator('#evidence').fill('Retour fictif indépendant');pg.locator('#returnLines').fill(json.dumps(lines));pg.locator('#independent').check();pg.locator('#reconcile').click();pg.wait_for_selector('#message:has-text("Rapprochement attesté")');assert 'Rapproché (attesté)' in pg.locator('#packages').inner_text()
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda err:errors.append(str(err)));private=(ROOT/'DIAVIFIN_MPI.html').is_file();off.set_content((ROOT/('DIAVIFIN_MPI.html' if private else 'DIAVIFIN.html')).read_text());
  if not private:
   off.wait_for_selector('text=Bienvenue dans DIAVIFIN');off.locator('#side [data-id=accountingledger]').click()
  off.wait_for_selector('h1:has-text("Comptabilité générale")');off.locator('[data-rc23=tab][data-id=sageexchange]').click();off.wait_for_selector('h2:has-text("Préparation des échanges")');assert 'aucun envoi actif' in off.locator('body').inner_text();off.set_viewport_size({'width':390,'height':844});assert off.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  print("Bundle scope:","private MPI" if private else "public demo")
  browser.close()
print('PASS RC28.1 Chromium: mapping, preview, stale form, reservation, download, independent reconciliation, local status and mobile.')

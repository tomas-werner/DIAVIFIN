"""Chromium route with real in-process API and synthetic CGNC data."""
import sys,tempfile,shutil,json,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_vat_reconciliation_rc317 import setup
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,ac,j,pid,req,post,propose,approve,rev=setup(td);a=cl['admin']
 for iid in ('inv-a','inv-b','inv-c','cn','inv-tax-buy','cn-tax'):propose(iid)
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900},accept_downloads=True);errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/accounting-reference').text;i=html.index('match=location.pathname.match');end=html.index(',wid=',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:];pg.set_content(html.replace('<script>',inject+'<script>',1))
  pg.wait_for_selector('#profile option[value="'+pid+'"]',state='attached');pg.locator('#profile').select_option(pid)
  pg.locator('#audit').click();pg.wait_for_function('document.querySelectorAll("#results tr").length===6')
  for tr in pg.locator('#results tr').all():
   vat=tr.locator('td').nth(4).inner_text();tr.locator('select').select_option('ZERO' if float(vat)==0 else 'R20')
  pg.locator('#vatStart').fill('2026-02-01');pg.locator('#vatEnd').fill('2026-02-28');pg.locator('#vatScope').fill('Controle fictif de recette');pg.locator('#vatSale').select_option(ac['4455']);pg.locator('#vatPurchase').select_option(ac['34552']);pg.locator('#vatConfirm').check();pg.locator('#vatRun').click()
  pg.wait_for_selector('#vatStatus:has-text("Concordance du périmètre documentaire")');assert pg.locator('#vatDocRows tr').count()==6 and pg.locator('#vatMoveRows tr').count()==3;assert '180.0000' in pg.locator('#vatStats').inner_text();assert '100.0000' in pg.locator('#vatStats').inner_text();assert re.search(r'SHA-256 [0-9a-f]{64}$',pg.locator('#vatDigest').inner_text())
  with pg.expect_download() as download:pg.locator('#vatDocuments').click()
  assert download.value.suggested_filename=='DIAVIFIN_TVA_documents.csv';assert 'document_vat' in Path(download.value.path()).read_text(encoding='utf-8-sig')
  pg.locator('#vatScope').fill('Perimetre modifie');assert pg.locator('#vatDocuments').is_disabled() and pg.locator('#vatDocRows tr').count()==0
  pg.locator('#vatRun').click();pg.wait_for_selector('#vatStatus:has-text("Concordance du périmètre documentaire")');pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  # A new saved revision must invalidate the export; no old data remains displayed.
  raw=a.get(url).json();state=raw['state'];state['rows']['operations.party'][0]['values']['legal_name']='Client fictif renomme';a.put(url,headers={'X-DIAVIFIN-Request':'workspace'},json={'revision':raw['revision'],'state':state}).raise_for_status()
  pg.locator('#vatJson').click();pg.wait_for_selector('#vatStatus:has-text("Dossier modifie")');assert pg.locator('#vatDocRows tr').count()==0 and pg.locator('#vatJson').is_disabled();assert not errors,errors
  browser.close()
print('PASS RC31.7 browser: profile and explicit accounts, rule assignments, reconciliation, CSV, input and revision invalidation, mobile.')

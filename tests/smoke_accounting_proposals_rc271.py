"""Chromium with live synthetic FastAPI transport, plus autonomous private demo."""
import sys,tempfile,shutil,re,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_business_cycle_rc16 import fixture,H
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,_=fixture(td);a,e=cl['admin'],cl['editor'];ledger=url+'/accounting-ledger';a.post(ledger+'/references',headers=H,json={'kind':'starter','revision':a.get(ledger).json()['revision']}).raise_for_status()
 ac={x['code']:x['id'] for x in a.get(ledger).json()['accounts']};j={x['code']:x['id'] for x in a.get(ledger).json()['journals']}
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(10000)
  def transport(path,method,headers,body):
   r=e.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/accounting-proposals').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#source option[value="inv-a"]',state='attached');pg.locator('#source').select_option('inv-a');pg.locator('#entryNumber').fill('P-BROWSER');pg.locator('#journal').select_option(j['VT']);pg.locator('#period').select_option('period');pg.locator('#party').select_option(ac['3421']);pg.locator('#base').select_option(ac['7111']);pg.locator('#tax').select_option(ac['4455']);pg.locator('#single').check();pg.locator('#duplicate').check();pg.locator('#preview').click();pg.wait_for_selector('#result');assert '1200.0000' in pg.locator('#summary').inner_text();assert pg.locator('#rows tr').count()==3
  pg.locator('#entryNumber').fill('P-BROWSER-NEW');assert pg.locator('#result').is_hidden();pg.locator('#preview').click();pg.wait_for_selector('#result');pg.locator('#save').click();pg.wait_for_selector('#used:has-text("F-01")');assert a.get(ledger).json()['posted_count']==0
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  # Generic demo loads without private data; private HTML exercises the local template.
  if (ROOT/'DIAVIFIN_MPI.html').exists():
   off=browser.new_page(viewport={'width':1300,'height':900});off.on('pageerror',lambda err:errors.append(str(err)));off.set_content((ROOT/'DIAVIFIN_MPI.html').read_text());off.wait_for_selector('h1:has-text("Comptabilité générale")');off.locator('[data-rc23=tab][data-id=proposals]').click();off.locator('#rc271Kind').select_option('advanceIn');off.locator('#rc271Date').fill('2026-09-29');off.locator('#rc271Number').fill('P-LOCAL');off.locator('#rc271Piece').fill('ESSAI-SYNTH');off.locator('#rc271Party').select_option(index=1);off.locator('#rc271Base').select_option(index=1);off.locator('#rc271Journal').select_option(index=1);off.locator('#rc271Net').fill('250');off.locator('#rc271Generate').click();assert 'Compléter' in off.locator('#rc271Message').inner_text();off.locator('#rc271Confirm').check();off.locator('#rc271Generate').click();off.wait_for_selector('#rc23Totals');assert 'Écart 0,00' in off.locator('#rc23Totals').inner_text();assert off.locator('#rc23Number').input_value()=='P-LOCAL';assert 'Aucun brouillon local' in off.locator('#main').inner_text();off.locator('[data-rc23=save]').click();assert 'P-LOCAL' in off.locator('#main').inner_text();off.locator('[data-rc23=delete]').click();off.on('dialog',lambda dialog:dialog.accept());off.set_viewport_size({'width':390,'height':844});off.locator('[data-rc23=tab][data-id=proposals]').click();assert off.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC27.1 Chromium: server preview, invalidated preview on edit, draft creation, local advance model, mobile (FastAPI in-process, not network/SQL).')

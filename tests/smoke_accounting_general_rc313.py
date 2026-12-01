"""Chromium with actual in-process API: CGNC default, additive plan, annual preview."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_closing_review_rc274 import setup_closing
from backend.annual_close import CHECKS
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm,acs,add,approve,post,update,state,rev=setup_closing(td);a=cl['admin']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  def open_page(page):
   html=a.get('/workspace/'+wid+'/'+page).text;i=html.index('match=location.pathname.match');end=html.index(',wid=',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:];pg.set_content(html.replace('<script>',inject+'<script>',1))
  open_page('accounting-reference');pg.wait_for_selector('#year option[value="fy"]',state='attached');assert pg.locator('#standard').input_value()=='CGNC';assert pg.locator('#standard option').count()==17
  pg.locator('#source').fill('CGNC fictif de recette');pg.locator('#confirmed').check();pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Version 1 enregistrée")');assert pg.locator('#profile').input_value()
  pg.locator('#chartSource').fill('Plan documente fictif');pg.locator('#chartText').fill('code;name;nature;expected_side;parent_code\n2510;Compte fictif;asset;debit;\n');pg.locator('#chartConfirm').check();pg.locator('#chartPreview').click();pg.wait_for_selector('#chartResult:has-text("1 à créer")');pg.locator('#chartCommit').click();pg.wait_for_selector('#message:has-text("Plan importé : 1 comptes créés")');assert '2510' in pg.locator('#inventory').inner_text();pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  pg.close();pg=browser.new_page(viewport={'width':390,'height':844});pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000);pg.expose_function('recipeTransport',transport)
  open_page('annual-close');pg.wait_for_selector('#snapshot option[value="bal"]',state='attached');pg.locator('#snapshot').select_option('bal');pg.locator('#external').fill('Balance fictive indépendante');
  for inp in pg.locator('#checks input').all():inp.fill('Justificatif fictif')
  pg.locator('#independent').check();pg.locator('#irreversible').check();pg.locator('#preview').click();pg.wait_for_selector('#status:has-text("Contrôles incomplets")');assert pg.locator('#commit').is_disabled();assert 'non solde' in pg.locator('#issues').inner_text();assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC31.3 browser: general default, documented plan import, account list, annual reconciliation, incomplete rejection, mobile.')

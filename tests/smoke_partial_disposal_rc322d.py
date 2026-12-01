"""Chromium with the real synthetic API, from partial exit preview to register."""
import json, shutil, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_partial_disposal_rc322d import setup_partial
from playwright.sync_api import sync_playwright
with tempfile.TemporaryDirectory() as td:
 ctx,request,purchase=setup_partial(td)
 db,ids,cl,wid,url,adm,acs,j,approve,post,update,state,rev,entry,line,ran=ctx;e=cl['editor']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=e.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  def show(page):
   html=e.get('/workspace/'+wid+'/'+page).text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:];pg.set_content(html.replace('<script>',inject+'<script>',1))
  show('year-end-operations');pg.wait_for_selector('#year option[value="fy27"]',state='attached');pg.locator('#kind').select_option('partial_disposal');assert pg.locator('#partialFields').is_visible();pg.locator('#year').select_option('fy27');pg.locator('#period').select_option('p27');pg.locator('#journal').select_option(j['OD']);pg.locator('#date').fill('2027-02-28');pg.locator('#number').fill('PART-UI');pg.locator('#piece').fill('PV-UI');pg.locator('#evidence').fill('Justificatif fictif');pg.locator('#movement').select_option('cession322d');pg.locator('#acquisition').select_option(purchase);pg.locator('#accumulated').select_option(acs['28355']);pg.locator('#nbv').select_option(acs['6513']);pg.locator('#removedDep').fill('80');pg.locator('#allocationEvidence').fill('Ventilation documentee fictive');
  for cid in ['remainingReview','exclusive','fullMonth','exTax','validated','duplicates']:pg.locator('#'+cid).check()
  pg.locator('#preview').click();pg.wait_for_selector('#previewResult');assert 'VNA restante 600.0000' in pg.locator('#summary').inner_text();assert pg.locator('#lines tr').count()==3
  pg.locator('#removedDep').fill('81');assert pg.locator('#save').is_disabled();pg.locator('#removedDep').fill('80');pg.locator('#preview').click();pg.wait_for_selector('#previewResult');pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Brouillon créé")');assert 'Sortie partielle' in pg.locator('#history').inner_text()
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  pg.goto('about:blank');show('asset-register');pg.wait_for_selector('#inventory tr:has-text("PART-UI")');assert 'VNA restante à la date de sortie 600.0000' in pg.locator('#inventory').inner_text();assert pg.locator('#exitLink').get_attribute('href').endswith('/year-end-operations');assert not errors,errors;browser.close()
print('PASS RC32.2D Chromium: partial exit form, exact preview, input invalidation, draft, register evidence, mobile.')

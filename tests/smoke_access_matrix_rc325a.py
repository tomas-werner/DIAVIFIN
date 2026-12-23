"""Chromium with actual API: atomic change, fiscal year scope, stale rejection, mobile."""
import base64,sys,tempfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_access_matrix_rc325a import fixture,H
from playwright.sync_api import sync_playwright
from backend import write_access as wa
with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm=fixture(td);a=cl['admin'];e=cl['editor'];family=wa.catalog()[0]['accounting.statement_line']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.set_default_timeout(12000)
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'bytes':base64.b64encode(r.content).decode(),'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(Uint8Array.from(atob(r.bytes),c=>c.charCodeAt(0)),{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  pg.set_content(a.get('/access-matrix').text.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#panel:visible')
  pg.locator('#member').select_option(ids['editor']);assert 'Ecriture historique non restreinte' in pg.locator('#warnings').inner_text();pg.locator('#mode').select_option('filtered');pg.locator('#approved').uncheck();pg.locator('#restrictYears').check();pg.locator('#yearChoices input[value="fy"]').check();pg.locator('#form').select_option('accounting.statement_line');pg.locator('#fields label').filter(has_text='(amount)').locator('input').check();pg.locator('#writes input[data-family="'+family+'"][data-action="edit"]').check()
  assert pg.locator('#save').is_disabled();pg.locator('#confirm').check();pg.locator('#save').click();pg.wait_for_selector('text=Les deux politiques ont été enregistrées.');assert 'Saisie partielle : non disponible' in pg.locator('#effective').inner_text()
  q=e.get(url+'/filtered/records',params={'form_code':'accounting.statement_line'});q.raise_for_status();assert q.json()['total']==3 and set(q.json()['rows'][0])=={'amount'}
  assert pg.locator('#yearChoices input[value="fy"]').is_checked();assert not pg.locator('#yearChoices input[value="fy27"]').is_checked()
  pg.locator('#formSummary').click()
  assert '1 / 115' in pg.locator('#formSummary').inner_text() and pg.locator('#rightsRows tr').count()==115
  assert pg.locator('#rightsRows tr').filter(has_text='Protégé').count()==8
  pg.locator('#rightsFilter').fill('accounting.statement_line')
  assert pg.locator('#rightsRows tr').count()==1 and 'Filtrée · 1 champ' in pg.locator('#rightsRows').inner_text()
  assert pg.locator('#rightsRows td[data-allowed=true]').count()==0
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  pg.locator('#formSummary').click()
  # Change the policy externally before saving the loaded matrix.
  a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{}}).raise_for_status()
  pg.locator('#confirm').check();pg.locator('#save').click();pg.wait_for_selector('#msg.error');assert 'Actualiser' in pg.locator('#msg').inner_text();assert pg.locator('#save').is_disabled()
  pg.locator('#refresh').click();pg.wait_for_selector('#panel:visible');pg.wait_for_function("!document.getElementById('msg').className.includes('error')")
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
  browser.close()
print('PASS RC32.5A browser: explicit year and field scope, atomic save, backend rows, stale policy conflict, reload, mobile.')

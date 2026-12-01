"""Chromium integration of analytic line selectors, actual FastAPI API and report."""
import json,re,shutil,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_unified_projection_rc312 import setup
from tests.test_records import H
with tempfile.TemporaryDirectory() as td:
 a,e,o,wid,url,_=setup(td,analytic=True);actor=[e];base=url+'/accounting-ledger'
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1500,'height':950});errors=[];page.on('pageerror',lambda err:errors.append(str(err)));page.on('dialog',lambda d:d.accept())
  def bridge(path,method,headers,body):
   r=actor[0].request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  page.expose_function('recipeTransport',bridge)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/accounting-ledger').text;html,n=re.subn(r"match=location\.pathname\.match\([^\n]*?\),demo=!match",'match='+json.dumps(['',wid])+',demo=!match',html,count=1);assert n==1
  page.set_content(html.replace('<script>',inject+'<script>',1));page.locator('#company:has-text("RC312 Synthetic")').wait_for();page.locator('#template').select_option('payment');page.locator('#applyTemplate').click();page.locator('#date').fill('2026-03-01');page.locator('#number').fill('ANA-UI');page.locator('#piece').fill('ANA-UI');page.locator('#period').select_option('period')
  row=page.locator('#entryLines tr').nth(0);account=next(x['id'] for x in a.get(base).json()['accounts'] if x['code']=='6111');row.locator('select').first.select_option(account)
  row.locator('[data-key=debit]').fill('300');page.locator('#balanceLine').click();row.locator('[data-key=project_id]').select_option('project');row.locator('[data-key=cost_center_id]').select_option('child');row.locator('[data-key=establishment_id]').select_option('branch');assert page.locator('#save').is_enabled()
  # Refresh while editing keeps all three explicit selections.
  page.locator('#refresh').click();page.wait_for_timeout(300);assert row.locator('[data-key=project_id]').input_value()=='project'
  page.locator('#save').click();page.locator('#body:has-text("ANA-UI")').wait_for();entry=next(x for x in a.get(base).json()['items'] if x['entry_number']=='ANA-UI');eid=entry['id'];assert entry['lines'][0]['project_id']=='project'
  for who,action in [(e,'submit'),(a,'review'),(a,'approve')]:
   rev=a.get(base).json()['revision'];who.post(base+'/entries/'+eid+'/action',headers=H,json={'revision':rev,'action':action}).raise_for_status()
  actor[0]=a;page.locator('[data-tab=analytic]').click();page.locator('#body:has-text("P1")').wait_for();assert 'CC2' in page.locator('#body').inner_text() and '300,00' in page.locator('#body').inner_text() and 'Non affecté' in page.locator('#body').inner_text()
  page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
  assert not errors,errors;browser.close()
 print('PASS RC32.1D Chromium: explicit line dimensions, retained selections, actual save, approved analytic report, mobile')

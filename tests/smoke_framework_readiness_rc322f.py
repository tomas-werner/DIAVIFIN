"""Chromium recipe, synthetic authenticated transport, no production connection."""
import json,shutil,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_statement_builder_rc15 import fixture
from tests.test_records import row
from tests.test_business_integration_rc7 import H
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as td:
 db,ids,cl,wid,url,adm=fixture(td);a=cl['admin'];base=url+'/accounting-reference'
 raw=a.get(url).json();state=raw['state'];rows=state['rows']
 for r in rows['accounting.account']:r['values']['account_class']=r['values']['code'][0]
 rows['core.fiscal_year'].append(row('fy27',{'label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co',''))
 a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
 opts=a.get(base).json();body=dict(revision=opts['revision'],year_id='fy',standard='PCSI_2025',valid_from='2026-01-01',valid_until='2026-12-31',source_reference='Document fictif',confirm_documented=True,mappings=[dict(account_id='cash',bucket='CASH_A',justification='Justification fictive')],rules=[dict(code='FICTIVE',direction='both',category='taxable',rate='0.2',valid_from='2026-01-01',valid_until='2026-12-31',scope='Fixture',legal_reference='Fictif')])
 r=a.post(base+'/profiles',headers=H,json=body);r.raise_for_status();pid=r.json()['id'];rev=r.json()['revision']
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});pg.set_default_timeout(12000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)))
  def transport(path,method,headers,body):
   r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
  pg.expose_function('recipeTransport',transport)
  inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
  html=a.get('/workspace/'+wid+'/accounting-reference').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
  pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#frameworkYears tr');assert pg.locator('#frameworkYears tr').count()==2;assert 'Période non couverte' in pg.locator('#frameworkYears').inner_text()
  pg.locator('#profile').select_option(pid);pg.locator('#year').select_option('fy27');pg.locator('#carryover').click();pg.wait_for_selector('#message:has-text("Brouillon de reprise")')
  assert pg.locator('#standard').input_value()=='PCSI_2025';assert pg.locator('#from').input_value()=='2027-01-01';assert pg.locator('#until').input_value()=='2027-12-31';assert pg.locator('#mappings tr').count()==1;assert pg.locator('#rules tr').count()==0;assert not pg.locator('#confirmed').is_checked();assert pg.locator('#source').input_value()=='';assert a.get(url).json()['revision']==rev
  pg.locator('#source').fill('Nouvelle source fictive');pg.locator('#confirmed').check();pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Version 1 enregistrée")');assert 'Période non couverte' not in pg.locator('#frameworkYears').inner_text()
  pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors;browser.close()
print('PASS RC32.2F Chromium: timeline, controlled carryover draft, no tax rule copied, explicit save, mobile.')

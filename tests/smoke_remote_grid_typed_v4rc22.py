"""Chromium exercises typed draft entry against FastAPI via synthetic transport."""
import os,sys,re,json,shutil,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'};BASE='/api/collab';PW='Synthetic-typed-ui-1!'
with tempfile.TemporaryDirectory() as tmp:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(tmp)/'typed.sqlite3')
    c.create_account('typed-ui','Synthetic typed',PW,True)
    t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':'typed-ui','password':PW}).raise_for_status()
    wid=t.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic typed'}).json()['id'];url=BASE+'/workspaces/'+wid
    s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic','currency_code':'MAD'})],
      'core.establishment':[row('e'+str(i).zfill(2),{'code':str(i).zfill(3),'name':'Site '+str(i)},'co') for i in range(35)],
      'core.cost_center':[row('cc',{'code':'CC01','name':'Center'},'co')],
      'core.project':[row('p',{'code':'P01','name':'Project','budget':'1000.0001','source_type':'manual'},'co')]}
    t.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    html=t.get('/workspace/'+wid+'/remote-grid').text
    html,n=re.subn(r"match=location\.pathname\.match\([^\n]+?\), wid=match\?\.\[1\]",'match='+json.dumps([None,wid])+', wid=match?.[1]',html,count=1);assert n==1
    bridge="<script>window.fetch=async(path,options={})=>{let r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>"
    html=html.replace('<head>','<head>'+bridge,1)
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=b.new_page(viewport={'width':1500,'height':900});pg.set_default_timeout(10000);errors=[];calls=[]
        pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('dialog',lambda d:d.accept())
        def request(path,method,headers,body):
            calls.append((path,method,json.loads(body) if body else None));r=t.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
        pg.expose_function('testTransport',request);pg.set_content(html);pg.wait_for_selector('#results tbody tr')
        pg.locator('#form').select_option('core.project');pg.wait_for_selector('input[data-row="p"][data-field="budget"]')
        assert pg.locator('input[data-row="p"][data-field="budget"]').input_value()=='1000.0001'
        pg.locator('input[data-row="p"][data-field="budget"]').fill('12345,6789')
        pg.locator('input[data-row="p"][data-field="start_date"]').fill('2026-01-01')
        pg.locator('input[data-row="p"][data-field="end_date"]').fill('2026-12-31')
        pg.locator('button[data-reference="establishment_id"]').click();pg.wait_for_selector('#refList button[data-reference-id="e00"]')
        assert pg.locator('#refList button').count()==30
        pg.locator('#refNext').click();pg.wait_for_selector('#refList button[data-reference-id="e34"]');assert pg.locator('#refList button').count()==5
        pg.locator('#refSearch').fill('site 31');pg.locator('#refApply').click();pg.wait_for_selector('#refSummary:has-text("1 ligne(s)")');pg.locator('#refList button[data-reference-id="e31"]').click()
        assert pg.locator('input[data-row="p"][data-field="establishment_id"]').input_value()=='e31'
        pg.locator('button[data-reference="cost_center_id"]').click();pg.wait_for_selector('#refList button[data-reference-id="cc"]');pg.locator('#refList button[data-reference-id="cc"]').click()
        pg.locator('#save').click();pg.wait_for_selector('#message:has-text("1 ligne(s) enregistrée(s), révision 2")')
        vals=t.get(url).json()['state']['rows']['core.project'][0]['values'];assert vals['budget']=='12345.6789' and vals['establishment_id']=='e31' and vals['cost_center_id']=='cc'
        # Clearing a link transmits null; leave the untouched decimal exact.
        pg.locator('button[data-reference="establishment_id"]').click();pg.locator('#refClear').click();pg.locator('#save').click();pg.wait_for_selector('#message:has-text("révision 3")')
        vals=t.get(url).json()['state']['rows']['core.project'][0]['values'];assert vals['establishment_id'] is None and vals['budget']=='12345.6789'
        pg.locator('#form').select_option('operations.party');pg.wait_for_selector('#title:has-text("Clients et fournisseurs")');pg.locator('#add').click()
        pg.locator('input[data-new][data-field="code"]').fill('000T');pg.locator('input[data-new][data-field="legal_name"]').fill('Supplier')
        pg.locator('select[data-new][data-field="is_customer"]').select_option('false');pg.locator('select[data-new][data-field="is_supplier"]').select_option('true')
        pg.locator('#save').click();pg.wait_for_selector('#message:has-text("révision 4")')
        vals=t.get(url).json()['state']['rows']['operations.party'][0]['values'];assert vals['code']=='000T' and vals['is_customer'] is False and vals['is_supplier'] is True
        pg.locator('#form').select_option('operations.item');pg.wait_for_selector('#title:has-text("Articles et prestations")');pg.locator('#add').click()
        pg.locator('input[data-new][data-field="code"]').fill('000I');pg.locator('input[data-new][data-field="name"]').fill('Service');pg.locator('select[data-new][data-field="item_type"]').select_option('service');pg.locator('#save').click();pg.wait_for_selector('#message:has-text("révision 5")')
        vals=t.get(url).json()['state']['rows']['operations.item'][0]['values'];assert vals['item_type']=='service' and vals['unit']=='unit'
        assert pg.locator('select[data-row][data-field="item_type"]').count()==0
        assert all(path!=url for path,_,_ in calls),calls
        assert not errors,errors
        b.close()
    c._engine.dispose();c._engine=None
print('PASS Chromium typed remote grid: exact amount and dates, paged reference chooser and search, nullable link, party roles, article enum and default unit; no snapshot transfer')

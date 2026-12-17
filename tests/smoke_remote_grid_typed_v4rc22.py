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
        # A separate company has activated its ten-digit general and auxiliary plan.
        old_wid=wid
        wid=t.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic collective'}).raise_for_status().json()['id']
        url=BASE+'/workspaces/'+wid
        state=c.empty_state()
        state['rows']={
            'core.company':[row('co',dict(code='TC',legal_name='Synthetic',currency_code='MAD',accounting_standard='CGNC'))],
            'accounting.account':[row(rid,dict(code=code,name=rid,account_class=code[0],active=True),'co')
                                  for rid,code in [('client','3421000000'),('supplier','4411000000'),('bank','5141000000')]]}
        t.put(url,headers=H,json=dict(revision=0,state=state)).raise_for_status()
        rule=dict(revision=1,general_length=10,party_length=10,source_reference='Test')
        preview=t.post(url+'/account-code-policy/preview',headers=H,json=rule).raise_for_status().json()
        t.post(url+'/account-code-policy/activate',headers=H,json=dict(
            rule,preview_digest=preview['digest'],confirm=True)).raise_for_status()
        pg.close()
        pg=b.new_page(viewport={'width':1440,'height':900})
        pg.set_default_timeout(12000)
        pg.on('pageerror',lambda e:errors.append(str(e)))
        pg.on('dialog',lambda d:d.accept())
        pg.expose_function('testTransport',request)
        pg.set_content(html.replace(old_wid,wid))
        pg.wait_for_selector('#results tbody tr')
        pg.locator('#form').select_option('operations.party')
        pg.wait_for_selector('#formNote:has-text("collectif")')
        pg.locator('#add').click()
        code=pg.locator('input[data-new][data-field="code"]')
        code.fill('000C')
        pg.locator('input[data-new][data-field="legal_name"]').fill('Client test')
        pg.locator('select[data-new][data-field="is_customer"]').select_option('true')
        pg.locator('select[data-new][data-field="is_supplier"]').select_option('false')
        pg.locator('#save').click()
        pg.wait_for_selector('#message.error:has-text("dix chiffres")')
        code.fill('0000000101')
        pg.locator('#save').click()
        pg.wait_for_selector('#message.error:has-text("Compléter")')
        assert not any(path==url+'/remote-grid/batch' for path,_,_ in calls)
        pick=pg.locator('tr.new button[data-reference="account_id"]')
        pick.click()
        pg.wait_for_selector('#refList button[data-reference-id="supplier"]')
        assert pg.locator('#refList button').count()==2 and pg.locator('#refClear').is_disabled()
        pg.locator('#refList button[data-reference-id="supplier"]').click()
        pg.locator('#save').click()
        pg.wait_for_selector('#message.error:has-text("compatible")')
        assert t.get(url).json()['revision']==2 and code.input_value()=='0000000101'
        pick.click()
        pg.locator('#refSearch').fill('3421')
        pg.locator('#refApply').click()
        pg.wait_for_selector('#refSummary:has-text("1 ligne(s)")')
        pg.locator('#refList button[data-reference-id="client"]').click()
        pg.locator('#allFields').check()
        assert pg.locator('input[data-new][data-field="account_id"]').input_value()=='3421000000'
        pg.locator('#save').click()
        pg.wait_for_selector('#message:has-text("révision 3.")')
        assert '3421000000' in pg.locator('#results tbody').inner_text()
        assert not pg.locator('input[data-row][data-field="account_id"]').count()
        party=t.get(url).json()['state']['rows']['operations.party'][0]['values']
        assert party['code']=='0000000101' and party['account_id']=='client' and 'collectiveCode' not in party
        assert not errors and not any(path==url for path,_,_ in calls)
        print('PASS Chromium ten-digit party, explicit collective, incompatible role refused, server readback')

        b.close()
    c._engine.dispose();c._engine=None
print('PASS Chromium typed remote grid: exact amount and dates, paged reference chooser and search, nullable link, party roles, article enum and default unit; no snapshot transfer')

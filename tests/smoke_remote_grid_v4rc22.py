"""Chromium remote grid against the real FastAPI app via a synthetic transport."""
import os,sys,re,json,shutil,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'};BASE='/api/collab';PW='Synthetic-remote-ui-1!'
with tempfile.TemporaryDirectory() as tmp:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(tmp)/'remote.sqlite3')
    c.create_account('remote-ui','Synthetic remote',PW,True)
    t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':'remote-ui','password':PW}).raise_for_status()
    wid=t.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic remote'}).json()['id'];url=BASE+'/workspaces/'+wid
    s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic','currency_code':'MAD'})],'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co')],
      'core.establishment':[row('r'+str(i).zfill(2),{'code':str(i).zfill(3),'name':'Name '+str(i),'city':'Old'},'co') for i in range(35)],
      'accounting.account':[row('acc',{'code':'1000','name':'Account'},'co')]}
    t.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    html=t.get('/workspace/'+wid+'/remote-grid').text
    html,n=re.subn(r"match=location\.pathname\.match\([^\n]+?\), wid=match\?\.\[1\]",'match='+json.dumps([None,wid])+', wid=match?.[1]',html,count=1);assert n==1
    bridge="<script>window.fetch=async(path,options={})=>{let r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>"
    html=html.replace('<head>','<head>'+bridge,1)
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=b.new_page(viewport={'width':1400,'height':900});pg.set_default_timeout(10000);errors=[];calls=[]
        pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('dialog',lambda d:d.accept())
        def request(path,method,headers,body):
            calls.append((path,method,json.loads(body) if body else None));r=t.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
        pg.expose_function('testTransport',request);pg.set_content(html);pg.wait_for_selector('#results tbody tr');assert pg.locator('#form option').count()==115;assert pg.locator('#results tbody tr').count()==30
        pg.locator('#next').click();pg.wait_for_selector('#summary:has-text("31–35")');assert pg.locator('#results tbody tr').count()==5
        pg.locator('#prev').click();pg.wait_for_selector('#results input[data-row="r00"][data-field="city"]')
        pg.locator('#results input[data-row="r00"][data-field="city"]').fill('New city');assert pg.locator('#form').is_disabled() and pg.locator('#next').is_disabled()
        pg.locator('#add').click();pg.locator('input[data-new="N1"][data-field="code"]').fill('000NEW');pg.locator('input[data-new="N1"][data-field="name"]').fill('New ref');pg.locator('#save').click();pg.wait_for_selector('#message:has-text("2 ligne(s) enregistrée(s), révision 2")')
        batches=[body for path,method,body in calls if path.endswith('/remote-grid/batch')];assert len(batches)==1 and batches[0]['changes'][0]=={'record_id':'r00','expected_revision':1,'values':{'city':'New city'}}
        assert all(path!=url for path,_,_ in calls),calls
        actual=t.get(url).json();assert actual['revision']==2 and actual['state']['rows']['core.establishment'][0]['values']['city']=='New city'
        assert actual['state']['rows']['core.establishment'][-1]['values']['code']=='000NEW'
        pg.locator('#results input[data-row="r01"][data-field="city"]').fill('Pending local');s=actual['state'];s['rows']['core.establishment'][2]['values']['city']='Concurrent';t.put(url,headers=H,json={'revision':2,'state':s}).raise_for_status()
        pg.locator('#save').click();pg.wait_for_selector('#message:has-text("modifications locales conservées")');assert pg.locator('input[data-row="r01"][data-field="city"]').input_value()=='Pending local'
        assert t.get(url).json()['revision']==3
        pg.locator('#refresh').click();pg.wait_for_selector('#summary:has-text("révision 3")');assert pg.locator('input[data-row="r01"][data-field="city"]').input_value()=='Old'
        pg.locator('#filterField').select_option('city');pg.locator('#filterOp').select_option('eq');pg.locator('#filterValue').fill('Concurrent');pg.locator('#apply').click();pg.wait_for_selector('#summary:has-text("1 ligne(s)")');assert pg.locator('#results tbody tr').count()==1
        pg.locator('#filterField').select_option('');pg.locator('#sortField').select_option('code');pg.locator('#descending').check();pg.locator('#apply').click();pg.wait_for_selector('#summary:has-text("36 ligne(s)")');assert pg.locator('#results tbody tr').count()==30
        pg.locator('#form').select_option('accounting.account');pg.wait_for_selector('#title:has-text("Plan comptable")');assert pg.locator('#results input').count()==0 and pg.locator('#add').is_disabled()
        assert not errors,errors
        b.close()
    c._engine.dispose();c._engine=None
print('PASS Chromium: direct page, paginated reads without snapshot, typed filter and sort, atomic field-only save, creation, stale revision retained, protected form read-only')

"""Synthetic Chromium UI against FastAPI TestClient; no network navigation."""
import os,sys,re,json,shutil,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'};BASE='/api/collab';PW='Synthetic-compare-ui-1!'
with tempfile.TemporaryDirectory() as tmp:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(tmp)/'compare.sqlite3')
    c.create_account('compare-ui','Synthetic compare',PW,True)
    t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':'compare-ui','password':PW}).raise_for_status()
    wid=t.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic comparison'}).json()['id'];url=BASE+'/workspaces/'+wid
    s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic','currency_code':'MAD'})],'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co')],
      'core.project':[row('a1',{'code':'A1','name':'001'},'co'),row('a2',{'code':'A2','name':'002'},'co'),row('a3',{'code':'A3','name':'002'},'co'),row('a4',{'code':'A4','name':'003'},'co')],
      'core.establishment':[row('b1',{'code':'B1','name':'001'},'co'),row('b2',{'code':'B2','name':'002'},'co'),row('b3',{'code':'B3','name':'004'},'co')]}
    t.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    html=t.get('/workspace/'+wid).text;html,n=re.subn(r"const sharedPath=location\.pathname\.match\([^\n]+\);",'const sharedPath='+json.dumps(['/workspace/'+wid,wid])+';',html,count=1);assert n==1
    bridge="<script>window.fetch=async(path,options={})=>{let r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>"
    html=html.replace('<script>/*',bridge+'<script>/*',1) if '<script>/*' in html else html.replace("<script>'use strict';",bridge+"<script>'use strict';",1)
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=b.new_page(viewport={'width':1440,'height':900});pg.set_default_timeout(10000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)))
        def request(path,method,headers,body):
            r=t.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
        storage="<script>const testStorage=new Map();Object.defineProperty(window,'localStorage',{value:{getItem:k=>testStorage.get(k)??null,setItem:(k,v)=>testStorage.set(k,String(v)),removeItem:k=>testStorage.delete(k)}});</script>"
        pg.expose_function('testTransport',request);pg.set_content(html.replace('<head>','<head>'+storage,1));pg.wait_for_selector('#sharedbar');pg.evaluate("openPage('form:core.project')")
        pg.locator('#main [data-action=sharedRecordForm]').click();pg.wait_for_selector('#recordResults tr');pg.locator('#recordCompare').click()
        pg.locator('#compareRight').select_option('core.establishment');pg.locator('#compareA0').select_option('name');pg.locator('#compareB0').select_option('name');pg.locator('#compareRun').click();pg.wait_for_selector('#compareSummary:has-text("confirmer")');assert pg.locator('#compareResult table').count()==0
        pg.locator('#compareConfirm').check();pg.locator('#compareRun').click();pg.wait_for_selector('#compareResult table');assert pg.locator('#compareResult tbody tr').count()==4
        assert 'Doublon / ambigu : 1' in pg.locator('#compareSummary').inner_text();assert 'Concordant : 1' in pg.locator('#compareSummary').inner_text();assert '001' in pg.locator('#compareResult').inner_text()
        pg.locator('#compareStatus').select_option('duplicate');assert pg.locator('#compareResult table').count()==0;pg.locator('#compareRun').click();pg.wait_for_selector('#compareResult table');assert pg.locator('#compareResult tbody tr').count()==1 and 'a2, a3' in pg.locator('#compareResult').inner_text()
        pg.evaluate("() => {window.capturedExports=[];window.download=(name,data,type)=>window.capturedExports.push({name,data,type})}")
        pg.locator('#compareExport').click();pg.wait_for_function('capturedExports.length===1');out=pg.evaluate('JSON.parse(capturedExports[0].data)');assert out['format']=='diavifin.comparison.page.v1' and out['result']['groups'][0]['key']==['002'] and 'filters' not in out['context']['left']
        assert t.get(url).json()['revision']==1
        s['rows']['core.project'][0]['values']['name']='changed';t.put(url,headers=H,json={'revision':1,'state':s}).raise_for_status();pg.locator('#compareExport').click();pg.wait_for_function("document.querySelector('#compareExport').disabled && !document.querySelector('#compareResult table')");assert pg.evaluate('capturedExports.length')==1;assert 'actualiser' in pg.locator('#compareSummary').inner_text()
        pg.locator('#compareBack').click();pg.wait_for_selector('#recordSummary:has-text("version 2")');assert not errors,errors
        b.close()
    c._engine.dispose();c._engine=None
print('PASS Chromium: compare dialog, explicit confirmation, duplicate and missing groups, result filter, stale revision, return to registry, no writes')

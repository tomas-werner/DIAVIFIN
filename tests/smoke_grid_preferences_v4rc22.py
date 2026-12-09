"""Chromium: portable export/import with real API and in-memory browser storage."""
import json, os, re, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
from tests.test_grid_preferences_v4rc22 import sample, H, BASE, PW

with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'portable.sqlite3')
    c.create_account('portable','Synthetic portable',PW,True)
    t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':'portable','password':PW}).raise_for_status()
    wid=t.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic portable'}).json()['id'];url=BASE+'/workspaces/'+wid
    state=c.empty_state();state['rows']={'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic'})], 'core.project':[row('p1',{'code':'P1','name':'Synthetic project','budget':'100'},'co')]}
    t.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status();html=t.get('/workspace/'+wid).text
    html,n=re.subn(r"const sharedPath=location\.pathname\.match\([^\n]+\);",'const sharedPath='+json.dumps(['/workspace/'+wid,wid])+';',html,count=1);assert n==1
    bridge="<script>window.fetch=async(path,options={})=>{let r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>"
    html=html.replace("<script>'use strict';",bridge+"<script>'use strict';",1)
    storage="<script>const testStorage=new Map();Object.defineProperty(window,'localStorage',{value:{getItem:k=>testStorage.get(k)??null,setItem:(k,v)=>testStorage.set(k,String(v)),removeItem:k=>testStorage.delete(k)}});</script>"
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=b.new_page(viewport={'width':1440,'height':900});pg.set_default_timeout(10000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)))
        def request(path,method,headers,body):
            r=t.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
        pg.expose_function('testTransport',request);pg.set_content(html.replace('<head>','<head>'+storage,1));pg.wait_for_selector('#sharedbar');pg.evaluate("openPage('form:core.project')");pg.locator('#main [data-action=sharedRecordForm]').click();pg.wait_for_selector('#recordResults tr')
        data=sample();file={'name':'layout.json','mimeType':'application/json','buffer':json.dumps(data).encode()}
        pg.locator('#recordViewFile').set_input_files(file);pg.wait_for_selector('#recordSavedView option[value="Vue neutre"]',state='attached')
        pg.locator('#recordSavedView').select_option('Vue neutre');pg.locator('#recordLoadView').click();pg.wait_for_function("document.querySelector('#gridPinCount')?.value==='2' && gridReadLayout('core.project').widths.name===240")
        pg.evaluate("() => {window.capturedExports=[];window.download=(name,data,type)=>capturedExports.push({name,data,type})}")
        pg.locator('#recordSavedView').select_option('Vue neutre');pg.locator('#recordExportView').click();pg.wait_for_function('capturedExports.length===1');assert pg.evaluate('JSON.parse(capturedExports[0].data)')==data
        bad=sample();bad['view']['name']='Refus';bad['view']['filters']=[{'value':'private'}];pg.locator('#recordViewFile').set_input_files({'name':'bad.json','mimeType':'application/json','buffer':json.dumps(bad).encode()});pg.wait_for_function("document.body.innerText.includes('Données invalides') || document.body.innerText.includes('Disposition non conforme')");assert pg.evaluate("gridViews('core.project').length") == 1
        # Stale revision must block export.
        state['rows']['core.project'][0]['values']['name']='Changed';t.put(url,headers=H,json={'revision':1,'state':state}).raise_for_status();pg.locator('#recordExportView').click();pg.wait_for_function("document.body.innerText.includes('Dossier modifie')");assert pg.evaluate('capturedExports.length')==1
        assert not errors,errors
        b.close()
    c._engine.dispose();c._engine=None
    print('PASS Chromium: portable view import/export, applied layout, forbidden filter data rejected, stale export refused; simulated browser storage and transport')

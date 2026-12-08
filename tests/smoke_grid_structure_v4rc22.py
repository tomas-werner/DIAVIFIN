"""Chromium with real FastAPI TestClient transport; no external services."""
import os, sys, re, json, shutil, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row

H={'X-DIAVIFIN-Request':'workspace'}; BASE='/api/collab'; PW='Synthetic-grid-browser-1!'
with tempfile.TemporaryDirectory() as tmp:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(tmp)/'browser.sqlite3')
    c.create_account('grid-browser','Synthetic browser',PW,True)
    client=TestClient(app)
    client.post(BASE+'/login',headers=H,json={'login':'grid-browser','password':PW}).raise_for_status()
    wid=client.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic grid'}).json()['id']
    url=BASE+'/workspaces/'+wid
    state=c.empty_state();state['rows']={'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic grid'})], 'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co')], 'core.project':[row(f'p{i:02}',{'code':f'P{i:02}','name':f'Étude {i:02}','budget':str(i)},'co') for i in range(35)]}
    state['rows']['core.project'][0]['values']['budget']='9007199254740992.0001'
    client.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
    html=client.get('/workspace/'+wid).text
    html,n=re.subn(r"const sharedPath=location\.pathname\.match\([^\n]+\);",'const sharedPath='+json.dumps(['/workspace/'+wid,wid])+';',html,count=1);assert n==1
    bridge='''<script>window.fetch=async(path,options={})=>{let r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>'''
    html=html.replace('<script>/*',bridge+'<script>/*',1) if '<script>/*' in html else html.replace("<script>'use strict';",bridge+"<script>'use strict';",1)
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=b.new_page(viewport={'width':1440,'height':900});pg.set_default_timeout(8000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)))
        def request(path,method,headers,body):
            r=client.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
        pg.expose_function('testTransport',request);pg.set_content(html);pg.wait_for_selector('#sharedbar')
        pg.evaluate("openPage('form:core.project')")
        pg.locator('#main [data-action=sharedRecordForm]').click();pg.wait_for_selector('#recordResults tr');assert pg.locator('#recordFilter').input_value()=='core.project'
        pg.locator('#recordField').select_option('budget');pg.locator('#recordOperator').select_option('gte');pg.locator('#recordValue').fill('10');pg.locator('#recordSort').select_option('budget');pg.locator('#recordDescending').check();pg.locator('#recordLimit').select_option('15');pg.locator('#recordSearch').click();pg.wait_for_selector('#recordSummary:has-text("26 enregistrement(s)")')
        assert '9007199254740992.0001' in pg.locator('#recordResults tbody tr').first.inner_text()
        assert pg.locator('#recordResults tbody tr').count()==15
        pg.locator('#recordNext').click();pg.wait_for_selector('#recordSummary:has-text("16–26")');assert pg.locator('#recordResults tbody tr').count()==11
        pg.locator('#recordPrev').click();pg.wait_for_selector('#recordSummary:has-text("1–15")')
        pg.locator('#dialog [data-action=close]').last.click()
        # Existing generic column controls now preserve explicit ordering.
        pg.locator('#main [data-action=columns]').click();before=pg.locator('#columnOrder .columncheck:checked').evaluate_all('(a)=>a.map(x=>x.value)');assert len(before)>=2
        pg.locator('#columnOrder .rc22-column-row').nth(1).locator('[data-column-move=up]').click();after=pg.locator('#columnOrder .columncheck:checked').evaluate_all('(a)=>a.map(x=>x.value)');assert after[:2]==before[:2][::-1]
        pg.locator('#dialog [data-action=savecolumns]').click();assert pg.evaluate("S.views['core.project'].columns.slice(0,2)")==after[:2]
        pg.locator('#main [data-action=columns]').click();pg.locator('#dialog [data-action=resetcolumns]').click();assert pg.evaluate("!S.views['core.project']")
        pg.locator('#side [data-id=dictionary]').click();assert pg.locator('#main tbody tr').count()==100
        pg.locator('#main [data-action=dictionaryNext]').click();assert '101–200' in pg.locator('#main').inner_text()
        pg.locator('#dictionaryQuery').fill('core.company_group');pg.locator('#main [data-action=dictionarySearch]').click();assert 'core.company_group' in pg.locator('#main tbody').inner_text();assert 'Page 1' in pg.locator('#main').inner_text()
        assert not errors,errors
        assert client.get(url).json()['revision']==1
        print('PASS Chromium: direct register, numeric filter and exact display, stable pagination, column order/reset, dictionary pagination and SQL alias; source unchanged')
        b.close()
    c._engine.dispose();c._engine=None

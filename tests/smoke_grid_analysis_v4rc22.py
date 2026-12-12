"""Combined grid, pivot, related records and local layouts via Chromium and FastAPI."""
import os, sys, re, json, shutil, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright, expect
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
    state=c.empty_state();state['rows']={'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic grid'})], 'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co')], 'core.establishment':[row('e1',{'code':'E1','name':'Nord'},'co'),row('e2',{'code':'E2','name':'Sud'},'co')], 'core.project':[row(f'p{i:02}',{'code':f'P{i:02}','name':f'Étude {i:02}','budget':str(i),'establishment_id':'e1' if i<20 else 'e2','status':'open' if i<20 else 'closed'},'co') for i in range(35)]}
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
        # Network navigation is not required: exercise the Storage contract with an isolated in-memory double.
        storage="<script>const testStorage=new Map();Object.defineProperty(window,'localStorage',{value:{getItem:k=>testStorage.get(k)??null,setItem:(k,v)=>testStorage.set(k,String(v)),removeItem:k=>testStorage.delete(k)}});</script>"
        pg.expose_function('testTransport',request);pg.set_content(html.replace('<head>','<head>'+storage,1));pg.wait_for_selector('#sharedbar')
        pg.evaluate("openPage('form:core.project')")
        pg.locator('#main [data-action=sharedRecordForm]').click();pg.wait_for_selector('#recordResults tr');assert pg.locator('#recordFilter').input_value()=='core.project'
        pg.locator('#gridWidthField').select_option('name');pg.locator('#gridWidthPx').fill('240');pg.locator('#gridWidthPx').dispatch_event('change');pg.locator('#gridPinCount').select_option('2');pg.locator('#gridQuality').check()
        assert pg.locator('#recordResults').evaluate("e=>e.classList.contains('grid-quality-on')")
        assert pg.locator('#recordResults thead th.grid-pinned').count()==2
        assert pg.locator('#recordResults col').evaluate_all("cs=>cs.some(c=>c.style.width==='240px')")
        assert pg.evaluate("gridReadLayout('core.project').widths.name") == 240
        pg.locator('#recordField').select_option('budget');pg.locator('#recordOperator').select_option('gte');pg.locator('#recordValue').fill('10');pg.locator('#recordAddFilter').click()
        pg.locator('.gridExtraField').select_option('name');pg.locator('.gridExtraOperator').select_option('contains');pg.locator('.gridExtraValue').fill('2');pg.locator('#recordSearch').click();pg.wait_for_selector('#recordSummary:has-text("12 enregistrement(s)")')
        pg.locator('#recordFilterMode').select_option('any');pg.locator('#recordSearch').click();pg.wait_for_selector('#recordSummary:has-text("27 enregistrement(s)")')
        pg.locator('#recordFilterMode').select_option('all');pg.locator('#recordSearch').click();pg.wait_for_selector('#recordSummary:has-text("12 enregistrement(s)")')
        pg.locator('#recordPivot').click();pg.locator('#gridPivotRow').select_option('establishment_id');pg.locator('#gridPivotCol').select_option('status');pg.locator('#gridPivotMetric').select_option('sum');pg.locator('#gridPivotMeasure').select_option('budget');pg.locator('#gridPivotConfirm').check();pg.locator('#gridPivotRun').click();pg.wait_for_selector('#gridPivotStatus:has-text("12 ligne(s)")')
        cells=pg.locator('#gridPivotResult tbody tr').all_inner_texts();assert len(cells)==2 and any('277' in t for t in cells) and any('12' in t for t in cells),cells
        pg.evaluate("() => { window.capturedExports=[];window.download=(name,data,type)=>{window.capturedExports.push({name,data,type})}; }")
        pg.locator('#gridPivotJSON').click();pg.wait_for_function('capturedExports.length===1');out=pg.evaluate('JSON.parse(capturedExports[0].data)');assert out['result']['matched']==12 and out['context']['filter_count']==2 and 'filters' not in out['context']
        pg.locator('#gridPivotCSV').click();pg.wait_for_function('capturedExports.length===2');csv=pg.evaluate('capturedExports[1].data');assert 'value_exact' in csv and '277' in csv
        assert pg.evaluate("gridCsvCell('=1+1')").startswith('"\'=')
        assert pg.evaluate("gridCsvCell('  +1+1')").startswith('"\'')
        assert pg.evaluate("gridCsvCell('-9007199254740992.0001',true)")=='"-9007199254740992.0001"'
        pg.locator('#gridPivotMetric').select_option('count');assert pg.locator('#gridPivotCSV').is_disabled()
        pg.locator('#gridPivotBack').click();pg.wait_for_selector('#recordSummary:has-text("12 enregistrement(s)")');pg.locator('.record-related').first.click();pg.wait_for_selector('#gridRelatedBack');assert 'E1' in pg.locator('#dialog').inner_text()
        pg.locator('.grid-related-open').first.click();pg.wait_for_selector('#dialog:has-text("establishment_id · 20")');pg.locator('#gridRelatedBack').click();pg.wait_for_selector('#recordSummary:has-text("12 enregistrement(s)")')
        pg.locator('#recordViewName').fill('Vue synthétique');pg.locator('#recordSaveView').click();pg.wait_for_selector('#recordSavedView option[value="Vue synthétique"]',state='attached');key=pg.evaluate("gridViewKey('core.project')");saved=pg.evaluate('(k)=>JSON.parse(localStorage.getItem(k))',key);assert saved[0]['name']=='Vue synthétique' and 'filters' not in saved[0] and 'value' not in saved[0]
        assert saved[0]['layout']['widths']['name']==240 and saved[0]['layout']['pin']==2 and saved[0]['layout']['quality'] is True
        pg.locator('#gridLayoutReset').click();assert pg.locator('#recordResults thead th.grid-pinned').count()==0
        pg.locator('#recordSavedView').select_option('Vue synthétique');pg.locator('#recordLoadView').click();pg.wait_for_selector('#recordSummary:has-text("35 enregistrement(s)")')
        # Deleting a saved view updates localStorage synchronously but refreshes
        # the grid asynchronously. Observe the completed refresh, not its loading DOM.
        pg.locator('#recordSavedView').select_option('Vue synthétique');pg.locator('#recordDeleteView').click();pg.wait_for_function("gridViews('core.project').length===0")
        expect(pg.locator('#recordSavedView')).to_be_visible(timeout=8000)
        expect(pg.locator('#recordSavedView option[value="Vue synthétique"]')).to_have_count(0,timeout=8000)
        expect(pg.locator('#recordResults thead th.grid-pinned')).to_have_count(2,timeout=8000)
        assert pg.locator('#recordResults thead th.grid-pinned').count()==2
        assert pg.evaluate("gridReadLayout('core.project').widths.name")==240
        assert not errors,errors
        assert client.get(url).json()['revision']==1
        # Export revalidates the revision rather than downloading stale results.
        pg.locator('#recordPivot').click();pg.locator('#gridPivotRow').select_option('name');pg.locator('#gridPivotMetric').select_option('sum');pg.locator('#gridPivotMeasure').select_option('budget');pg.locator('#gridPivotConfirm').check();pg.locator('#gridPivotRun').click();pg.wait_for_selector('#gridPivotStatus:has-text("35 ligne(s)")')
        pg.locator('#gridPivotJSON').click();pg.wait_for_function('capturedExports.length===3');assert '9007199254740992.0001' in pg.evaluate('capturedExports[2].data')
        state['rows']['core.project'][0]['values']['name']='Changed synthetic'
        client.put(url,headers=H,json={'revision':1,'state':state}).raise_for_status()
        pg.locator('#gridPivotCSV').click();pg.wait_for_function("document.querySelector('#gridPivotCSV').disabled && !document.querySelector('#gridPivotResult table')");assert pg.evaluate('capturedExports.length')==3
        assert not errors,errors
        print('PASS Chromium: AND/OR combined filters, two-axis exact pivot, parent and child navigation, layout width/pin, quality flag, view save/restore, safe CSV/JSON, exact values and stale export rejected')
        b.close()
    c._engine.dispose();c._engine=None

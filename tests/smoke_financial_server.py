"""RC3 browser recipe: actual FastAPI via in-process transport, synthetic data."""
import os,sys,tempfile,shutil,re,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from backend.server import app
from backend import collaboration as c
from tests.test_records import row
ROOT=Path(__file__).resolve().parent.parent;H={'X-DIAVIFIN-Request':'workspace'}
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'ui.sqlite3')
    c.create_account('admin-fi-ui','Admin fictif','Synthetic-ui-1!',True);uid=c.create_account('editor-fi-ui','Analyste fictif','Synthetic-ui-2!')
    def login(n,pw):
        client=TestClient(app);client.post('/api/collab/login',headers=H,json={'login':n,'password':pw}).raise_for_status();return client
    a=login('admin-fi-ui','Synthetic-ui-1!');e=login('editor-fi-ui','Synthetic-ui-2!')
    wid=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Société fictive · recette RC3'}).json()['id'];url='/api/collab/workspaces/'+wid
    a.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':uid,'role':'editor'}).raise_for_status()
    s=c.empty_state();s['rows']['core.company']=[row('co',dict(code='TEST',legal_name='Société fictive de recette',currency_code='MAD'))]
    for y,ca,net,eq in [('2024',800000,96000,400000),('2025',1000000,150000,500000)]:
        fy='y'+y;pid='p'+y;sid='s'+y;dates=dict(start_date=y+'-01-01',end_date=y+'-12-31')
        s['rows'].setdefault('core.fiscal_year',[]).append(row(fy,dict(label=y,**dates),'co'))
        s['rows'].setdefault('core.period',[]).append(row(pid,dict(fiscal_year_id=fy,period_type='year',label=y,**dates),'co',fy))
        s['rows'].setdefault('accounting.statement_snapshot',[]).append(row(sid,dict(period_id=pid,label='Situation '+y,revision=1),'co',fy))
        for k,typ,side,amount in [('SALES','income_statement','income',ca),('NET_PUB','income_statement','other',net),('EQUITY','balance_sheet','equity',eq),('ASSETS','balance_sheet','asset',800000),('LIABS','balance_sheet','liability',800000)]:
            s['rows'].setdefault('accounting.statement_line',[]).append(row(sid+'-'+k,dict(snapshot_id=sid,statement_type=typ,line_code='DF_'+k,line_label=k,side=side,unit='MAD',amount=str(amount)),'co',fy))
    e.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_context(viewport={'width':1440,'height':1000}).new_page();pg.set_default_timeout(10000);errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.on('dialog',lambda d:d.accept())
        def transport(path,method,headers,body):
            r=e.request(method,path,headers=headers,content=body);return dict(status=r.status_code,text=r.text)
        pg.expose_function('testTransport',transport)
        bridge="""<script>window.fetch=async(path,opt={})=>{let r=await window.testTransport(path,opt.method||'GET',opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>"""
        html=e.get('/workspace/'+wid).text;html,n=re.subn(r"const sharedPath=location\.pathname\.match\([^\n]+\);",'const sharedPath='+json.dumps(['/workspace/'+wid,wid])+';',html,count=1);assert n==1
        pg.set_content(html.replace("<script>'use strict';",bridge+"<script>'use strict';",1));pg.wait_for_selector('#sharedbar');pg.locator('#side [data-id=reportingcenter]').click()
        pg.locator('[data-fi-pick=y2024]').select_option('s2024');pg.locator('[data-fi-pick=y2025]').select_option('s2025')
        pg.locator('[data-action=rpServerPreview]').click();pg.wait_for_selector('#dialog:has-text("Calcul financier serveur")');assert '33,33' in pg.locator('#dialog').inner_text() or '33.333' in pg.locator('#dialog').inner_text(),pg.locator('#dialog').inner_text()
        pg.screenshot(path=str(ROOT/'docs'/'financial_server_preview.png'));pg.locator('#dialog [data-action=close]').last.click()
        pg.locator('[data-action=rpTab][data-id=report]').click();pg.locator('#rpName').fill('Revue financière - données fictives');pg.locator('[data-action=rpCapture]').click();pg.wait_for_selector('#main:has-text("Calcul serveur à la capture")');assert 'Version 2' in pg.locator('#sharedbar').inner_text()
        rid=pg.evaluate('rpSelected().id');pg.locator('[data-action=rpDependency]').click();pg.wait_for_selector('#dialog:has-text("Sources identiques à la capture")');pg.locator('#dialog [data-action=close]').last.click();pg.screenshot(path=str(ROOT/'docs'/'financial_server_archive.png'))
        rr=e.get(url).json()['state']['rows']['reporting.report_snapshot'][0];p=json.loads(rr['values']['frozen_payload']);assert next(f for f in p['facts'] if f['key']=='ROE' and f['snapshot_id']=='s2025')['value']==150000/450000*100;assert p['server_calculation']['source_revision']==1
        latest=a.get(url).json();line=latest['state']['rows']['accounting.statement_line'][0];line['values']['amount']='900000';line['version']+=1
        a.patch(url+'/records',headers=H,json=dict(base_revision=latest['revision'],changes=[dict(form_code='accounting.statement_line',record=line,expected_revision=latest['row_revisions'][line['id']])])).raise_for_status()
        pg.locator('[data-action=rpDependency]').click();pg.wait_for_selector('#dialog:has-text("Sources modifiées depuis la capture")');pg.screenshot(path=str(ROOT/'docs'/'financial_server_stale.png'));assert not errors,errors
        print('PASS RC3 browser: multi-year ROE, authenticated server preview, capture, freshness then stale after external change, no JS errors.',flush=True);browser.close()

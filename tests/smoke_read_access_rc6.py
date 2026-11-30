"""Chromium with actual FastAPI responses via a test bridge, synthetic data only."""
import os,sys,tempfile,shutil,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.server import app
from backend import collaboration as c
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'};ROOT=Path(__file__).resolve().parent.parent;PW='Synthetic-ui-rc6!';B='/api/collab'
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'ui.sqlite3')
    admin=c.create_account('ui-admin-rc6','Administrateur de recette',PW,True);editor=c.create_account('ui-user-rc6','Analyste fictif',PW)
    a=TestClient(app);e=TestClient(app)
    for t,name in [(a,'ui-admin-rc6'),(e,'ui-user-rc6')]:t.post(B+'/login',headers=H,json={'login':name,'password':PW}).raise_for_status()
    wid=a.post(B+'/admin/workspaces',headers=H,json={'label':'Société DEMO · 2026'}).json()['id'];url=B+'/workspaces/'+wid;adm=B+'/admin/workspaces/'+wid
    a.put(adm+'/members',headers=H,json={'user_id':editor,'role':'editor'}).raise_for_status()
    s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'DEMO','legal_name':'Société fictive','currency_code':'MAD','tax_identifier':'SECRET-DO-NOT-EXPOSE','capital':'2500000'})],'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co')],'core.establishment':[row('site1',{'code':'A','name':'Agence Alpha'},'co'),row('site2',{'code':'B','name':'Agence Beta'},'co')]};a.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);errors=[];seen=[]
        def page_for(client,path):
            pg=browser.new_page(viewport={'width':1440,'height':920});pg.set_default_timeout(12000);pg.on('pageerror',lambda err:errors.append(str(err)))
            def bridge(path,method,headers,body):
                r=client.request(method,path,headers=headers,content=body)
                if client is e:seen.append((path,r.status_code,r.text))
                return {'status':r.status_code,'text':r.text}
            pg.expose_function('recipeTransport',bridge)
            inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
            html=client.get(path).text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));return pg
        pg=page_for(a,'/read-permissions');pg.wait_for_selector('#membership option',state='attached');pg.locator('#membership').select_option(label='Société DEMO · 2026 · Analyste fictif (editor)');pg.locator('#mode').select_option('filtered');pg.locator('#approved').uncheck();pg.locator('#family').select_option('01');pg.locator('#search').fill('core.company');pg.wait_for_selector('#fields input[data-key="legal_name"]');
        for k in ('code','legal_name','currency_code'):pg.locator('#fields input[data-key="'+k+'"]').check()
        pg.locator('#save').click();pg.wait_for_selector('#message:has-text("Politique enregistrée")');assert '3 champ(s)' in pg.locator('#count').inner_text();pg.screenshot(path=str(ROOT/'docs'/'read_permissions.png'),full_page=True)
        portal=page_for(e,'/collaboration');portal.wait_for_selector('#spaces a');assert 'Lecture filtrée' in portal.locator('#spaces').inner_text();assert portal.locator('#spaces a').count()==1;assert portal.locator('#spaces a').get_attribute('href').endswith('/read')
        filtered=page_for(e,'/workspace/'+wid+'/read');filtered.wait_for_selector('#body td');assert filtered.locator('#head th').count()==3;assert 'Société fictive' in filtered.locator('#body').inner_text();assert '2500000' not in filtered.locator('#body').inner_text();assert 'SECRET' not in filtered.locator('body').inner_text();assert not any('SECRET-DO-NOT-EXPOSE' in raw for _,_,raw in seen);filtered.screenshot(path=str(ROOT/'docs'/'filtered_read.png'),full_page=True)
        a.put(adm+'/members/'+editor+'/read-policy',headers=H,json={'mode':'filtered','forms':{},'approved_only':True}).raise_for_status();filtered.locator('#refresh').click();filtered.wait_for_function("document.querySelector('#form').options.length===0 && !document.querySelector('#empty').hidden");assert filtered.locator('#body td').count()==0
        assert not errors,errors;browser.close()
    print('PASS RC6 Chromium: admin field matrix, portal routing, field-only API responses and live policy refresh, no JS errors.',flush=True)

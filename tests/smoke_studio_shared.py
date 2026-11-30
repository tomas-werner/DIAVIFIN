"""Offline browser integration using an in-process transport to the actual FastAPI app.
The real HTTP navigation test (smoke_shared_browser.py) is separate and must pass on target host.
"""
import os,sys,tempfile,shutil,json,re
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
root=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as tmp:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(tmp)/'browser.sqlite3')
    admin=c.create_account('admin-browser','Admin navigateur','Synthetic-admin-1!',True)
    editor=c.create_account('editor-browser','Analyste navigateur','Synthetic-editor-2!')
    reader=c.create_account('reader-browser','Lecteur navigateur','Synthetic-reader-3!')
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);errors=[]
        def page_for():
            client=TestClient(app);ctx=browser.new_context(viewport={'width':1440,'height':900});page=ctx.new_page();page.set_default_timeout(8000);page.on('pageerror',lambda e:errors.append(str(e)))
            def request(path,method,headers,body):
                r=client.request(method,path,headers=headers,content=body)
                return {'status':r.status_code,'text':r.text}
            page.expose_function('testTransport',request)
            return page,client
        bridge='''<script>window.fetch=async(path,options={})=>{let r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>'''
        def portal(login,pw):
            page,client=page_for();html=client.get('/collaboration').text.replace('<script>',bridge+'<script>',1);page.set_content(html);page.locator('#loginName').fill(login);page.locator('#loginPassword').fill(pw);page.locator('#loginForm button').click();page.wait_for_selector('#dashboard:not([hidden])');return page,client
        def open_workspace(page,client,wid):
            # set_content cannot change URL; inject only the route identifier, not data or auth.
            html=client.get('/workspace/'+wid).text
            html,n=re.subn(r"const sharedPath=location\.pathname\.match\([^\n]+\);",'const sharedPath='+json.dumps(['/workspace/'+wid,wid])+';',html,count=1);assert n==1
            html=html.replace('<script>/*',bridge+'<script>/*',1) if '<script>/*' in html else html.replace("<script>'use strict';",bridge+"<script>'use strict';",1)
            # Fresh page so legacy event handlers are not duplicated.
            pg=page.context.new_page();pg.set_default_timeout(8000);pg.on('pageerror',lambda e:errors.append(str(e)))
            def request(path,method,headers,body):
                r=client.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
            pg.expose_function('testTransport',request);pg.set_content(html);pg.wait_for_selector('#sharedbar',timeout=10000);return pg
        a,ac=portal('admin-browser','Synthetic-admin-1!');a.locator('#createSpace input').fill('Dossier recette');a.locator('#createSpace button').click();a.wait_for_selector('#spaces a:has-text("Ouvrir le dossier")');a.locator('#userList').select_option(editor);a.locator('#setMember select[name=role]').select_option('editor');a.locator('#setMember button').click();a.wait_for_selector('#assignments tr:has-text("Analyste navigateur")');a.locator('#userList').select_option(reader);a.locator('#setMember select[name=role]').select_option('viewer');a.locator('#setMember button').click();a.wait_for_selector('#assignments tr:has-text("Lecteur navigateur")')
        wid=a.locator('#spaces a:has-text("Ouvrir le dossier")').get_attribute('href').split('/')[-1];a.evaluate('window.scrollTo(0,0)');a.screenshot(path=str(root/'docs'/'collaboration_portal.png'),full_page=True);a=open_workspace(a,ac,wid);assert 'Version 0' in a.locator('#sharedbar').inner_text()
        e,ec=portal('editor-browser','Synthetic-editor-2!');e=open_workspace(e,ec,wid)
        def create_company(page,code,name):
            page.locator('#main [data-action=new][data-id="core.company"]').first.click();page.locator('input[name=code]').fill(code);page.locator('input[name=legal_name]').fill(name);page.locator('#dialog [data-action=save]').click();page.wait_for_selector('#sharedbar .shared-pending')
        create_company(e,'TEST','Société fictive partagée');e.locator('#sharedSave').click();e.wait_for_selector('#sharedbar:has-text("Version 1")');assert 'Synchronisé' in e.locator('#sharedbar').inner_text()
        create_company(a,'STALE','Copie concurrente');a.locator('#sharedSave').click();a.wait_for_selector('#sharedbar .shared-error');assert 'Conflit' in a.locator('#sharedbar').inner_text();a.on('dialog',lambda d:d.accept());a.locator('#sharedReload').click();a.wait_for_selector('#sharedbar:has-text("Version 1")');assert 'Société fictive partagée' in a.locator('#main').inner_text()
        r,rc=portal('reader-browser','Synthetic-reader-3!');r=open_workspace(r,rc,wid);assert r.locator('#sharedSave').is_disabled();assert r.locator('#main [data-action=new]').first.is_disabled();assert 'Société fictive partagée' in r.locator('#main').inner_text()
        e2=open_workspace(e,ec,wid);assert 'Version 1' in e2.locator('#sharedbar').inner_text();e2.locator('#sharedHistory').click();e2.wait_for_selector('#dialog:has-text("Historique serveur")');assert 'Analyste navigateur' in e2.locator('#dialog').inner_text();e2.locator('#dialog [data-action=close]').last.click();a.screenshot(path=str(root/'docs'/'collaboration_workspace.png'))
        # V0.4 real UI: edit two different existing rows from two stale sessions.
        def open_establishments(pg):
            pg.locator('#side [data-id="module:corporate"]').click();pg.locator('#main [data-id="form:core.establishment"]').click()
        def create_establishment(pg,code,name):
            pg.locator('#main [data-action=new]').first.click();pg.locator('input[name=code]').fill(code);pg.locator('input[name=name]').fill(name);pg.locator('#dialog [data-action=save]').click();pg.wait_for_selector('#sharedbar .shared-pending')
        def save(pg,rev):
            pg.locator('#sharedSave').click();pg.wait_for_selector(f'#sharedbar:has-text("Version {rev}")');pg.wait_for_selector('#sharedbar .shared-ok');assert 'Synchronisé' in pg.locator('#sharedbar').inner_text()
        open_establishments(e2);create_establishment(e2,'E1','Agence A');create_establishment(e2,'E2','Agence B');save(e2,2)
        a=open_workspace(a,ac,wid);e2=open_workspace(e,ec,wid);open_establishments(a);open_establishments(e2)
        def edit(pg,old,new):
            pg.locator('#main tr').filter(has_text=old).locator('[data-action=edit]').click();pg.locator('input[name=name]').fill(new);pg.locator('#dialog [data-action=save]').click();pg.wait_for_selector('#sharedbar .shared-pending')
        edit(a,'Agence A','Agence A modifiée');edit(e2,'Agence B','Agence B modifiée');save(a,3);save(e2,4)
        assert 'Agence A modifiée' in e2.locator('#main').inner_text() and 'Agence B modifiée' in e2.locator('#main').inner_text()
        e2.locator('#sharedRecords').click();e2.wait_for_selector('#dialog:has-text("Registre SQL")');e2.locator('#recordFilter').select_option('core.establishment');e2.locator('#recordSearch').click();e2.wait_for_selector('#dialog:has-text("2 enregistrement(s)")');e2.locator('#dialog tr').filter(has_text='Agence A modifiée').locator('.record-history').click();e2.wait_for_selector('#dialog:has-text("Historique de la ligne")');assert 'Admin navigateur' in e2.locator('#dialog').inner_text();assert 'Agence A modifiée' in e2.locator('#rowVersionData').inner_text();e2.locator('#rowVersion').select_option('1');assert 'Agence A' in e2.locator('#rowVersionData').inner_text() and 'modifiée' not in e2.locator('#rowVersionData').inner_text();e2.locator('#rowBack').click();e2.wait_for_selector('#dialog:has-text("Registre SQL")');e2.screenshot(path=str(root/'docs'/'record_register.png'))
        # V0.5: real server persistence of annual versions and a matrix line.
        e2.locator('#dialog [data-action=close]').last.click()
        e2.on('dialog',lambda d:d.accept())
        e2.locator('#side [data-id=home]').click()
        e2.locator('#main [data-action=new][data-id="core.fiscal_year"]').first.click()
        e2.locator('input[name=label]').fill('2025');e2.locator('input[name=start_date]').fill('2025-01-01');e2.locator('input[name=end_date]').fill('2025-12-31');e2.locator('#dialog [data-action=save]').click()
        e2.locator('#side [data-id=matrix]').click();e2.locator('[data-action=matrixPrepare]').click();save(e2,5)
        e2.locator('[data-matrix-pick]').select_option(index=1);e2.locator('[data-action=matrixOpen]').click();e2.locator('#matrixCode').fill('CA');e2.locator('#matrixLabel').fill('Ventes');e2.locator('#matrixSide').select_option('income');e2.locator('[data-action=matrixAdd]').click();e2.locator('[data-matrix-cell]').fill('1234,50');e2.locator('[data-action=matrixApply]').click();save(e2,6)
        data=ec.get('/api/collab/workspaces/'+wid).json();assert data['state']['rows']['accounting.statement_line'][0]['values']['amount']=='1234.50'
        r=open_workspace(r,rc,wid);r.locator('#side [data-id=matrix]').click();r.locator('[data-matrix-pick]').select_option(index=1);r.locator('[data-action=matrixOpen]').click();assert r.locator('[data-matrix-cell]').count()==0;assert '1234.50' in r.locator('#dialog').inner_text();assert r.locator('[data-action=matrixApply]').count()==0
        assert not errors,errors
        print('PASS: shared matrix save and viewer read-only; browser portal, role assignment, local UI, row delta save, merge across two stale sessions, SQL register and per-row audit (real FastAPI via in-process transport)')
        browser.close()
    c._engine.dispose();c._engine=None

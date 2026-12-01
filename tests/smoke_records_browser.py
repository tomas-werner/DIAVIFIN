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
        # RC32.1B: pagination is tied to the revision of the first page.
        # Add enough rows through the actual authenticated server to paginate.
        url='/api/collab/workspaces/'+wid;h={'X-DIAVIFIN-Request':'workspace'}
        snapshot=ec.get(url).json();state=snapshot['state'];company=state['rows']['core.company'][0]['id']
        from tests.test_records import row
        state['rows']['core.establishment'].extend(row(f'pagination-{i}',{'code':f'P{i}','name':f'Agence pagination {i}'},company) for i in range(35))
        ec.put(url,headers=h,json={'revision':snapshot['revision'],'state':state}).raise_for_status()
        e2.locator('#recordSearch').click();e2.wait_for_selector('#dialog:has-text("37 enregistrement(s)")');assert e2.locator('#recordNext').is_enabled()
        snapshot=ec.get(url).json();state=snapshot['state'];state['rows']['core.establishment'].append(row('pagination-new',{'code':'NEW','name':'Agence nouvelle'},company))
        ec.put(url,headers=h,json={'revision':snapshot['revision'],'state':state}).raise_for_status()
        e2.locator('#recordNext').click();e2.wait_for_selector('text=Registre modifié : utilisez Filtrer pour revenir à la première page.')
        e2.locator('#recordSearch').click();e2.wait_for_selector('#dialog:has-text("38 enregistrement(s)")');e2.locator('#recordNext').click();e2.wait_for_selector('#dialog:has-text("31–38")');assert e2.locator('#recordPrev').is_enabled()
        assert not errors,errors
        print('PASS: browser portal, role assignment, local UI, row delta save, merge across two stale sessions, SQL register and per-row audit (real FastAPI via in-process transport)')
        browser.close()
    c._engine.dispose();c._engine=None

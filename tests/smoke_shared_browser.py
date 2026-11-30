"""Browser test: admin portal, persistence across independent browser contexts, conflict."""
import os, sys, subprocess, tempfile, time, socket, shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from playwright.sync_api import sync_playwright
from backend import collaboration as c
import httpx
root=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as tmp:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(tmp)/'browser.sqlite3')
    admin=c.create_account('admin-browser','Admin navigateur','Synthetic-admin-1!',True)
    editor=c.create_account('editor-browser','Analyste navigateur','Synthetic-editor-2!')
    reader=c.create_account('reader-browser','Lecteur navigateur','Synthetic-reader-3!')
    c._engine.dispose()
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    url=f'http://127.0.0.1:{port}'
    server=subprocess.Popen([sys.executable,'-m','uvicorn','backend.server:app','--host','127.0.0.1','--port',str(port),'--log-level','warning'],cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            try:
                if httpx.get(url+'/api/health',timeout=1).is_success:break
            except httpx.HTTPError:pass
            time.sleep(.1)
        else:raise RuntimeError('Server did not start')
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);errors=[]
            def portal(login,pw):
                ctx=browser.new_context(viewport={'width':1440,'height':900});page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)));page.goto(url+'/collaboration');page.locator('#loginName').fill(login);page.locator('#loginPassword').fill(pw);page.locator('#loginForm button').click();page.wait_for_selector('#dashboard:not([hidden])');return page
            a=portal('admin-browser','Synthetic-admin-1!');a.locator('#createSpace input').fill('Dossier recette');a.locator('#createSpace button').click();a.wait_for_selector('#spaces a:has-text("Ouvrir le dossier")');a.locator('#workspaceList').wait_for();a.locator('#userList').select_option(editor);a.locator('#setMember select[name=role]').select_option('editor');a.locator('#setMember button').click();a.wait_for_selector('#assignments tr:has-text("Analyste navigateur")');a.locator('#userList').select_option(reader);a.locator('#setMember select[name=role]').select_option('viewer');a.locator('#setMember button').click();a.wait_for_selector('#assignments tr:has-text("Lecteur navigateur")')
            a.locator('#spaces a:has-text("Ouvrir le dossier")').click();a.wait_for_selector('#sharedbar');assert a.locator('#sharedbar').inner_text().find('Version 0')>=0
            # Independent session opens the same empty revision.
            e=portal('editor-browser','Synthetic-editor-2!');e.locator('#spaces a:has-text("Ouvrir le dossier")').click();e.wait_for_selector('#sharedbar')
            def create_company(page,code,name):
                page.locator('#main [data-action=new][data-id="core.company"]').first.click();page.locator('input[name=code]').fill(code);page.locator('input[name=legal_name]').fill(name);page.locator('#dialog [data-action=save]').click();page.wait_for_selector('#sharedbar .shared-pending')
            create_company(e,'TEST','Société fictive partagée');e.locator('#sharedSave').click();e.wait_for_selector('#sharedbar:has-text("Version 1")');assert 'Synchronisé' in e.locator('#sharedbar').inner_text()
            create_company(a,'STALE','Copie concurrente');a.locator('#sharedSave').click();a.wait_for_selector('#sharedbar .shared-error');assert 'Conflit' in a.locator('#sharedbar').inner_text();a.on('dialog',lambda d:d.accept());a.locator('#sharedReload').click();a.wait_for_selector('#sharedbar:has-text("Version 1")');assert 'Société fictive partagée' in a.locator('#main').inner_text()
            r=portal('reader-browser','Synthetic-reader-3!');r.locator('#spaces a:has-text("Ouvrir le dossier")').click();r.wait_for_selector('#sharedbar');assert r.locator('#sharedSave').is_disabled();assert r.locator('#main [data-action=new]').first.is_disabled();assert 'Société fictive partagée' in r.locator('#main').inner_text()
            # Reload proves persisted data in same/different sessions.
            e.reload();e.wait_for_selector('#sharedbar:has-text("Version 1")');assert 'Société fictive partagée' in e.locator('#main').inner_text();e.locator('#sharedHistory').click();e.wait_for_selector('#dialog:has-text("Historique serveur")');assert 'Analyste navigateur' in e.locator('#dialog').inner_text();e.locator('#dialog [data-action=close]').last.click()
            a.screenshot(path=str(root/'docs'/'collaboration_workspace.png'),full_page=False)
            r.goto(url+'/collaboration');r.wait_for_selector('#spaces a:has-text("Ouvrir le dossier")');r.screenshot(path=str(root/'docs'/'collaboration_portal.png'))
            assert not errors,errors
            print('PASS: admin portal, role assignment, cross-session persistence, stale revision conflict, reader UI, server history, no browser errors')
            browser.close()
    finally:
        server.terminate();server.wait(timeout=10)
        if server.returncode not in (-15,0):print(server.stderr.read().decode()[-2000:])

"""RC19 portal against the real API with in-process browser transport."""
import os,sys,tempfile,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from tests.test_security_admin_v4rc19 import B,H,PW

with tempfile.TemporaryDirectory() as td:
    os.environ.update(DIAVIFIN_DB_MODE='sqlite',DIAVIFIN_DATABASE_URL='sqlite:///'+str(Path(td)/'security-ui.sqlite3'))
    c.create_account('rc19-ui-admin','Synthetic admin',PW,True)
    uid=c.create_account('rc19-ui-editor','Synthetic editor',PW)
    editor=TestClient(app);editor.post(B+'/login',headers=H,json={'login':'rc19-ui-editor','password':PW}).raise_for_status()
    client=TestClient(app);errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1280,'height':900});page.set_default_timeout(12000)
        page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept())
        def request(path,method,headers,body):
            r=client.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
        page.expose_function('testTransport',request)
        bridge='''<script>window.fetch=async(path,options={})=>{const r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>'''
        page.set_content(client.get('/collaboration').text.replace('<script>',bridge+'<script>',1))
        def login(name):
            page.locator('#loginName').fill(name);page.locator('#loginPassword').fill(PW);page.locator('#loginForm button').click();page.wait_for_selector('#dashboard:not([hidden])')
        login('rc19-ui-admin');page.wait_for_selector('#accounts tr:has-text("Synthetic editor")')
        assert '1 session(s)' in page.locator('#sessionSummary').inner_text()
        page.locator('#accounts tr:has-text("Synthetic editor")').get_by_role('button',name='Révoquer sessions').click()
        page.wait_for_selector('#adminEvents tr:has-text("revoke_user_sessions")')
        assert editor.get(B+'/me').status_code==401
        assert uid in page.locator('#adminEvents').inner_text()
        page.locator('#revokeMine').click();page.wait_for_selector('#login:not([hidden])')
        assert page.locator('#adminEvents tr').count()==0 and page.locator('#accounts tr').count()==0
        assert client.get(B+'/me').status_code==401
        login('rc19-ui-editor');page.wait_for_selector('#sessionSummary:has-text("1 session(s)")')
        assert page.locator('#admin').is_hidden() and page.locator('#accounts tr').count()==0
        assert not errors,errors
        browser.close()
    c._engine.dispose();c._engine=None
print('PASS RC19 Chromium: admin session counts and revocation, audit display, self revocation, removal of admin content, non-admin login.')

"""RC5 browser recipe with actual FastAPI API over in-process transport."""
import os,sys,tempfile,shutil,time,secrets,json,re
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.server import app
from backend import collaboration as c,mfa
from backend.archive_key import init_key
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright, expect
H={'X-DIAVIFIN-Request':'workspace'};ROOT=Path(__file__).resolve().parent.parent;PW='Synthetic-ui-rc5!'
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'ui.sqlite3');os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(Path(td)/'archive.key');init_key()
    admin=c.create_account('ui-admin-rc5','Administration de recette',PW,True);editor=c.create_account('ui-editor-rc5','Analyste fictif',PW)
    secret=secrets.token_bytes(20);past=int(time.time())-60;mfa.enroll('ui-admin-rc5',PW,secret,mfa.code_at(secret,past//30),past)
    a=TestClient(app);e=TestClient(app)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);errors=[]
        def page_for(client,path,transform=None):
            pg=browser.new_page(viewport={'width':1450,'height':1000});pg.set_default_timeout(12000);pg.on('pageerror',lambda err:errors.append(str(err)))
            def bridge(path,method,headers,body):
                result=client.request(method,path,headers=headers,content=body);return {'status':result.status_code,'text':result.text}
            pg.expose_function('recipeTransport',bridge)
            inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
            html=client.get(path).text
            if transform:html=transform(html)
            if '<script>/*' in html:html=html.replace('<script>/*',inject+'<script>/*',1)
            else:html=html.replace('<script>',inject+'<script>',1)
            pg.set_content(html);return pg
        pg=page_for(a,'/collaboration');pg.wait_for_selector('#login:not([hidden])');pg.locator('#loginName').fill('ui-admin-rc5');pg.locator('#loginPassword').fill(PW);pg.locator('#loginForm button').click();pg.wait_for_selector('#message.error');assert a.get('/api/collab/me').status_code==401
        pg.locator('#loginOtp').fill(mfa.code_at(secret,int(time.time())//30));pg.locator('#loginForm button').click();pg.wait_for_selector('#dashboard:not([hidden])')
        # The dashboard appears before the session, workspace and account
        # requests finish. Check MFA on this administrator's row specifically.
        expect(pg.locator('#who')).to_contain_text('MFA actif', timeout=12000)
        account=pg.locator('#accounts tr').filter(has=pg.get_by_role('cell',name='ui-admin-rc5',exact=True))
        expect(account.get_by_role('cell',name='Activé',exact=True)).to_be_visible(timeout=12000)
        wid=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Société DEMO · 2026'}).json()['id'];a.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':editor,'role':'editor'}).raise_for_status()
        perms=page_for(a,'/permissions');perms.wait_for_selector('#panel:not([hidden])');perms.locator('#membership').select_option(label='Société DEMO · 2026 · Analyste fictif (Collaborateur)');perms.locator('#restricted').check();perms.locator('#rows input[data-family="01"][data-action="create"]').check();perms.locator('#rows input[data-family="01"][data-action="edit"]').check();perms.locator('#rows input[data-family="02"][data-action="create"]').check();perms.locator('#rows input[data-family="02"][data-action="edit"]').check();perms.locator('#rows input[data-family="03"][data-action="create"]').check();perms.locator('#rows input[data-family="03"][data-action="edit"]').check();perms.locator('#rows input[data-family="03"][data-action="submit"]').check();perms.locator('#special input[data-special="imports"]').check();perms.locator('#special input[data-special="vault_deposit"]').check();perms.locator('#save').click();perms.wait_for_selector('#msg:has-text("Habilitations enregistrées")');perms.evaluate('window.scrollTo(0,0)');perms.screenshot(path=str(ROOT/'docs'/'write_permissions.png'),full_page=True)
        e.post('/api/collab/login',headers=H,json={'login':'ui-editor-rc5','password':PW}).raise_for_status();assert e.get('/api/collab/workspaces/'+wid+'/write-policy').json()['policy']['families']['03']==['create','edit','submit'];assert e.get('/api/collab/admin/write-policies').status_code==403
        def transform(html):
            html,n=re.subn(r"const sharedPath=location\.pathname\.match\([^\n]+\);",'const sharedPath='+json.dumps(['/workspace/'+wid,wid])+';',html,count=1);assert n==1;return html
        work=page_for(e,'/workspace/'+wid,transform);work.wait_for_selector('#sharedbar');work.locator('#sharedRights').click();work.wait_for_selector('#dialog:has-text("Mes habilitations")');assert 'Aucune écriture' in work.locator('#dialog').inner_text();assert 'États financiers' in work.locator('#dialog').inner_text();assert not errors,errors
        work.screenshot(path=str(ROOT/'docs'/'my_write_rights.png'),full_page=True)
        browser.close()
    print('PASS RC5 Chromium: OTP required and successful login, admin permission matrix, saved policy, own rights dialog, API access boundaries, no JS errors.',flush=True)

"""Chromium route bridge to actual FastAPI TestClient, including binary upload.
No external network; no real data. Run actual localhost HTTP test on target host.
"""
import os,sys,tempfile,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from backend.server import app
from backend import collaboration as c
from backend.archive_key import init_key
H={'X-DIAVIFIN-Request':'workspace'}
ROOT=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'ui.sqlite3');os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(Path(td)/'ui.key');init_key()
    c.create_account('vault-admin-ui','Controleur fictif','Synthetic-ui-1!',True);uid=c.create_account('vault-reader-ui','Lecteur fictif','Synthetic-ui-2!')
    a=TestClient(app);a.post('/api/collab/login',headers=H,json={'login':'vault-admin-ui','password':'Synthetic-ui-1!'}).raise_for_status()
    wid=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Société fictive de recette'}).json()['id'];a.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':uid,'role':'viewer'}).raise_for_status();v=TestClient(app);v.post('/api/collab/login',headers=H,json={'login':'vault-reader-ui','password':'Synthetic-ui-2!'}).raise_for_status()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);errors=[]
        def page_for(client):
            pg=browser.new_context(viewport={'width':1400,'height':920},accept_downloads=True).new_page();pg.set_default_timeout(9000);pg.on('pageerror',lambda e:errors.append(str(e)))
            def bridge(path,method,headers,kind,body):
                kwargs={'data':body} if kind=='form' else {'content':bytes(body) if kind=='bytes' else body}
                result=client.request(method,path,headers=headers,**kwargs)
                return {'status':result.status_code,'headers':dict(result.headers),'bytes':list(result.content)}
            pg.expose_function('vaultTransport',bridge)
            # This environment blocks HTTP navigation; bridge only the transport.
            script="""<script>window.fetch=async(path,opt={})=>{let b=opt.body,kind='text';if(b instanceof Blob){kind='bytes';b=Array.from(new Uint8Array(await b.arrayBuffer()))}else if(b instanceof FormData){kind='form';b=Object.fromEntries(b)}let r=await window.vaultTransport(path,opt.method||'GET',opt.headers||{},kind,b||null);return new Response(new Uint8Array(r.bytes),{status:r.status,headers:r.headers})};document.addEventListener('click',async e=>{let a=e.target.closest('a[download]');if(!a||a.dataset.bridge)return;e.preventDefault();let r=await fetch(a.getAttribute('href'));if(!r.ok)throw new Error('Download refused');let u=URL.createObjectURL(await r.blob()),t=document.createElement('a');t.href=u;t.download='fixture.pdf';t.dataset.bridge='1';document.body.append(t);t.click();t.remove();});</script>"""
            html=client.get('/workspace/'+wid+'/vault').text
            import re,json
            html,n=re.subn(r"const match=location\.pathname\.match\([^;]+\);",'const match='+json.dumps(['/workspace/'+wid+'/vault',wid])+';',html,count=1);assert n==1
            pg.set_content(html.replace('<script>',script+'<script>',1));pg.wait_for_selector('#listPanel:not([hidden])');return pg
        pg=page_for(a)
        content=b'%PDF-1.7\nSynthetic fixture\n%%EOF';pg.locator('#file').set_input_files({'name':'Facture DEMO.pdf','mimeType':'application/pdf','buffer':content});pg.locator('#ref').fill('FACT-TEST-01');pg.locator('#submit').click();pg.wait_for_selector('#rows tr:has-text("Facture DEMO.pdf")');assert pg.locator('#count').inner_text()=='1'
        pg.locator('#file').set_input_files({'name':'Contrat confidentiel.pdf','mimeType':'application/pdf','buffer':content+b'confidential'});pg.locator('#category').select_option('contract');pg.locator('#scope').select_option('reviewers');pg.locator('#ref').fill('CONTRAT-TEST');pg.locator('#submit').click();pg.wait_for_selector('#rows tr:has-text("Contrat confidentiel.pdf")');assert pg.locator('#count').inner_text()=='2'
        pg.screenshot(path=str(ROOT/'docs'/'document_vault.png'),full_page=True)
        vp=page_for(v);assert vp.locator('#uploadPanel').is_hidden();assert vp.locator('#count').inner_text()=='1';assert 'Contrat confidentiel' not in vp.locator('#rows').inner_text()
        # Browser-triggered download through API route bridge.
        with vp.expect_download() as downloaded:vp.locator('#rows a').click()
        assert downloaded.value.path().read_bytes()==content
        pg.locator('#rows tr:has-text("Facture DEMO.pdf") button:has-text("Historique")').click();pg.wait_for_selector('#historyDialog[open]');assert 'Téléchargement' in pg.locator('#historyRows').inner_text();pg.locator('#closeHistory').click()
        pg.on('dialog',lambda d:d.accept('Erreur de classement fictive'));pg.locator('#rows tr:has-text("Facture DEMO.pdf") button:has-text("Retirer")').click();pg.wait_for_function("document.getElementById('count').textContent==='1'");pg.locator('#withdrawn').check();pg.wait_for_selector('#rows tr:has-text("RETIRÉ")');assert pg.locator('#count').inner_text()=='2';assert not errors,errors
        print('PASS RC2 vault browser: raw upload, restricted document, actual binary download, audit, withdrawal, no JS errors (in-process route bridge).',flush=True);browser.close()

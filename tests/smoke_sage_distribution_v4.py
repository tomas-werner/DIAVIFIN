"""Browser flow against the real API, using synthetic bytes through a test transport."""
import sys,json,tempfile,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from playwright.sync_api import sync_playwright
from tests.test_sage_intake_rc11 import setup
from tests.test_sage_distribution_v4 import RAW_CENTS as RAW
from tests.test_sage_reconciliation_v51 import MIXED
ROOT=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm=setup(td);client=clients['editor']
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1440,'height':1000});pg.set_default_timeout(12000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)))
        def bridge(path,method,headers,body):
            if body:
                d=body['data'];f=body['file'];r=client.request(method,path,headers=headers,data=d,files={'file':(f['name'],bytes(f['bytes']),'text/plain')})
            else:r=client.request(method,path,headers=headers)
            if path.endswith('/diagnostic-export') and r.status_code==200:
                return {'status':r.status_code,'bytes':list(r.content)}
            return {'status':r.status_code,'text':r.text}
        pg.expose_function('recipeTransport',bridge)
        js='''<script>window.fetch=async(path,opt={})=>{let body=null;if(opt.body instanceof FormData){let data={},file=null;for(const [k,v] of opt.body.entries()){if(v instanceof File)file={name:v.name,bytes:Array.from(new Uint8Array(await v.arrayBuffer()))};else data[k]=v}body={data,file}}let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},body);return new Response(r.bytes?new Uint8Array(r.bytes):r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'''
        html=client.get('/workspace/'+wid+'/sage-intake').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',js+'<script>',1));pg.wait_for_selector('#config',state='visible')
        bad=RAW.replace(b'R001',b'').replace(b'F001',b'<b>001</b>',1)
        pg.locator('#file').set_input_files({'name':'test.txt','mimeType':'text/plain','buffer':bad})
        pg.locator('#preview').click()
        pg.wait_for_selector('#groupDiagnostic',state='visible')
        assert '2 sans pièce hors centralisation' in pg.locator('#reviewCounts').inner_text()
        pg.locator('#rawProof summary').click()
        pg.wait_for_selector('#rawProof[open] #groupCounts',state='visible')
        assert '2 lignes sans pièce' in pg.locator('#groupCounts').inner_text()
        assert pg.locator('#groupRows tr').count()==4
        assert '<b>001</b>' in pg.locator('#groupRows').inner_text() and not pg.locator('#groupRows b').count()
        assert pg.locator('#detailed').is_disabled()
        import zipfile
        with pg.expect_download() as downloaded:pg.locator('#diagnosticExport').click()
        with zipfile.ZipFile(downloaded.value.path()) as z:
            assert b'<b>001</b>' in z.read('Groupes.csv')
            assert len(z.read('Lignes.csv').splitlines())==5
        pg.wait_for_selector('#diagnosticState:has-text("Aucune écriture")')
        pg.locator('#file').set_input_files({'name':'monthly.txt','mimeType':'text/plain','buffer':MIXED})
        pg.locator('#preview').click()
        pg.wait_for_selector('#reviewCounts:has-text("4 lignes à justifier")')
        assert pg.locator('#reviewRows tr').count()==3
        assert 'même libellé' in pg.locator('#reviewRows').inner_text()
        assert '0 sans pièce' in pg.locator('#reviewCounts').inner_text()
        assert '2 avec code de lettrage et 2 sans code' in pg.locator('#reviewNote').inner_text()
        pg.locator('#monthlyProof summary').click()
        pg.wait_for_selector('#monthlyProof[open] #monthlyRows tr',state='visible')
        assert pg.locator('#monthlyRows tr').count()==1
        assert pg.locator('#monthlyRows').inner_text().count('12.3400')==2
        assert pg.locator('#detailed').is_disabled()
        pg.locator('#includeLedger').check()
        with pg.expect_download() as downloaded:pg.locator('#diagnosticExport').click()
        with zipfile.ZipFile(downloaded.value.path()) as z:
            assert len(z.read('Grand_livre.csv').splitlines())==11
            assert len(z.read('A_verifier.csv').splitlines())==5
        pg.wait_for_selector('#diagnosticExport:enabled')
        pg.locator('#file').set_input_files([])
        assert not pg.locator('#includeLedger').is_checked()
        assert not pg.locator('#reviewRows tr').count() and not pg.locator('#monthlyRows tr').count()
        pg.locator('#file').set_input_files({'name':'recette.txt','mimeType':'text/plain','buffer':RAW});pg.locator('#preview').click();pg.wait_for_selector('#results',state='visible');assert pg.locator('#groupDiagnostic').is_hidden() and not pg.locator('#groupRows tr').count();assert pg.locator('#rows tr').count()==3;assert pg.locator('#commit').is_disabled();pg.locator('#coverage').check();pg.locator('#confirmOpening').check();assert pg.locator('#commit').is_disabled();pg.locator('#provisional').check();assert pg.locator('#detailed').is_checked();assert pg.locator('#commit').is_disabled();pg.locator('#confirmGroups').check();assert pg.locator('#commit').is_enabled();pg.locator('#commit').click();pg.wait_for_selector('#message:has-text("3 écritures et 6 lignes de journal")');pg.wait_for_selector('#distributionSaved',state='visible');assert '3 brouillons, 6 lignes' in pg.locator('#destinations').inner_text();assert pg.locator('#destinations a[href$="view=journal"]').count()==1;assert pg.locator('#destinations a[href$="view=ledger"]').count()==1;assert client.get(url+'/accounting-ledger').json()['total']==3;assert not errors,errors
        pg.wait_for_selector('#receipts:has-text("0 ligne")')
        changed=RAW.replace(b'F001\tVentes\t\t',b'F001\tVentes\tB\t')
        assert changed != RAW
        pg.locator('#file').set_input_files({'name':'matching.txt','mimeType':'text/plain','buffer':changed})
        pg.locator('#preview').click()
        pg.wait_for_selector('#errors:has-text("Seul le lettrage diffère")')
        assert pg.locator('#detailed').is_disabled()
        pg.locator('#coverage').check()
        pg.locator('#confirmOpening').check()
        assert pg.locator('#commit').is_disabled()
        assert client.get(url+'/accounting-ledger').json()['total']==3 and not errors
        browser.close()
    print('PASS V4 Chromium: detailed import, explicit grouping, 3 drafts and 6 persisted lines, destinations.')

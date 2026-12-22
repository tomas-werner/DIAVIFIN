"""Synthetic browser through the real multipart incremental API, no cloud."""
import json,shutil,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_budget_actual_after_approval_v5 import main,RAW,FEB

def browser_check(editor,viewer,url,wid,imp,expected):
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1440,'height':1000},accept_downloads=True)
        page.set_default_timeout(12000)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def bridge(path,method,headers,body):
            if body:
                files={k:(v['name'],bytes(v['bytes']),'text/plain') for k,v in body['files'].items()}
                res=editor.request(method,path,headers=headers,data=body['data'],files=files)
            else:
                res=editor.request(method,path,headers=headers)
            return {'status':res.status_code,'text':res.text}
        page.expose_function('recipeTransport',bridge)
        inject="""<script>window.fetch=async(path,opt={})=>{let body=null;if(opt.body instanceof FormData){let data={},files={};for(const [k,v] of opt.body.entries()){if(v instanceof File)files[k]={name:v.name,bytes:Array.from(new Uint8Array(await v.arrayBuffer()))};else data[k]=v}body={data,files}}let r=await window.recipeTransport(path,opt.method||'GET',opt.headers||{},body);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>"""
        html=editor.get('/workspace/'+wid+'/sage-intake').raise_for_status().text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid))
        page.set_content(html.replace('<script>',inject+'<script>',1))
        before=editor.get(url).raise_for_status().json()
        page.locator('#deltaConfig').wait_for(state='visible')
        assert page.locator('#deltaPreview').is_disabled()
        page.locator('#deltaParent').select_option(imp['batch_id'])
        page.locator('#deltaPeriod').select_option('ytd')
        page.locator('#deltaEncoding').select_option('utf8')
        page.locator('#deltaPrevious').set_input_files({'name':'old.txt','mimeType':'text/plain','buffer':RAW})
        page.locator('#deltaCurrent').set_input_files({'name':'new.txt','mimeType':'text/plain','buffer':FEB})
        page.locator('#deltaPreview').click()
        page.locator('#deltaBlockers:has-text("Identité des groupes non attestée")').wait_for()
        assert '20.0000' in page.locator('#deltaAmounts').inner_text()
        assert page.locator('#deltaWrite').is_hidden()
        page.locator('#deltaConfirm').check()
        assert page.locator('#deltaResults').is_hidden() and page.locator('#deltaExport').is_disabled()
        changed = FEB.replace(b'Synthetic payment\t\t\t60', b'Synthetic payment\tA\t\t60')
        page.locator('#deltaCurrent').set_input_files({'name':'changed.txt','mimeType':'text/plain','buffer':changed})
        page.locator('#deltaPreview').click()
        page.locator('#deltaBlockers:has-text("Lettrage seul modifié sur 1 groupe")').wait_for()
        assert 'Lettrage seul modifié' in page.locator('#deltaRows').inner_text()
        assert page.locator('#deltaWrite').is_hidden() and page.locator('#deltaCommit').is_disabled()
        page.locator('#deltaCurrent').set_input_files({'name':'new.txt','mimeType':'text/plain','buffer':FEB})
        page.locator('#deltaPreview').click()
        page.locator('#deltaBlockers:has-text("Candidat additif")').wait_for()
        assert 'S002' in page.locator('#deltaRows').inner_text()
        assert page.locator('#deltaWrite').is_visible() and page.locator('#deltaCommit').is_disabled()
        with page.expect_download() as dl:
            page.locator('#deltaExport').click()
        assert json.loads(dl.value.path().read_text(encoding='utf-8'))==expected
        page.locator('#deltaPrevious').set_input_files({'name':'wrong.txt','mimeType':'text/plain','buffer':RAW+b'\n'})
        assert page.locator('#deltaResults').is_hidden()
        page.locator('#deltaPreview').click()
        page.locator('#deltaMessage:has-text("ne correspond pas")').wait_for()
        assert page.locator('#deltaExport').is_disabled()
        assert page.locator('#deltaCommit').is_disabled()
        assert editor.get(url).raise_for_status().json()==before
        page.locator('#deltaPrevious').set_input_files({'name':'old.txt','mimeType':'text/plain','buffer':RAW})
        page.locator('#deltaPreview').click()
        page.locator('#deltaWrite').wait_for(state='visible')
        assert page.locator('#deltaCommit').is_disabled()
        page.locator('#deltaCoverage').check()
        assert page.locator('#deltaCommit').is_disabled()
        page.locator('#deltaOpeningAttest').check()
        assert page.locator('#deltaCommit').is_enabled()
        page.locator('#deltaCommit').click()
        page.locator('#deltaSaved:has-text("Brouillon enregistré : 1 nouvelle(s) écriture(s), 2 ligne(s), 2 écriture(s) héritée(s)")').wait_for()
        assert page.locator('#deltaCommit').is_disabled() and page.locator('#deltaResults').is_hidden()
        assert page.locator('#deltaPrevious').evaluate('(e)=>e.files.length')==0
        assert page.locator('#deltaCurrent').evaluate('(e)=>e.files.length')==0
        assert page.locator('#deltaParent option').evaluate_all('(options)=>options.map(o=>o.value)').count(imp['batch_id'])==0
        new_batch_id=page.locator('#deltaParent').input_value()
        assert new_batch_id and new_batch_id!=imp['batch_id']
        assert viewer.get(url+'/sage-intake/receipts/'+new_batch_id).raise_for_status().json()['matches_original']
        assert not errors,errors
        vpage=browser.new_page()
        def vbridge(path,method,headers,body):
            res=viewer.request(method,path,headers=headers)
            return {'status':res.status_code,'text':res.text}
        vpage.expose_function('recipeTransport',vbridge)
        vhtml=viewer.get('/workspace/'+wid+'/sage-intake').raise_for_status().text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid))
        vpage.set_content(vhtml.replace('<script>',inject+'<script>',1))
        vpage.locator('#config').wait_for(state='visible')
        assert vpage.locator('#deltaConfig').is_hidden()
        browser.close()
        return new_batch_id

if __name__=='__main__':
    main(browser_check=browser_check)
    print('PASS V5 Sage incremental browser: read-only comparison, attestations, draft commit, refreshed receipts, viewer')

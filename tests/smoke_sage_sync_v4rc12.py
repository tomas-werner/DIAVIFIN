"""Chromium recipe with synthetic FastAPI transport for the neutral CSV return."""
import sys,tempfile,shutil,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tests.test_closing_review_rc274 import setup_closing
from tests.test_sage_sync_v4rc12 import prepare,return_csv
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,acs,add,approve,post,update,state,rev=setup_closing(td)
    base=url+'/sage-exchange';actor=cl['admin'];pid,pkg=prepare(cl['editor'],base,rev,post)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1366,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.set_default_timeout(12000)
        def transport(path,method,headers,body):
            r=actor.request(method,path,headers=headers,content=body)
            return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
        page.expose_function('recipeTransport',transport)
        inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
        html=actor.get('/workspace/'+wid+'/sage-exchange').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
        page.set_content(html.replace('<script>',inject+'<script>',1));page.wait_for_selector('#supervisionYears tr');page.locator('#ackPackage').select_option(pid)
        with page.expect_download() as dl:page.locator('#returnTemplate').click()
        assert Path(dl.value.path()).read_text().splitlines()[0]=='source_line_id;external_entry_id;external_line_id;date;journal;account;piece;debit;credit;auxiliary_code;cheque_number;matching_code;piece_date'
        page.locator('#file').set_input_files({'name':'retour.csv','mimeType':'text/csv','buffer':return_csv(pkg).encode()});page.wait_for_function("document.getElementById('returnLines').value.includes('000012')")
        assert page.locator('#returnFormat').input_value()=='csv' and page.locator('#reconcile').is_disabled()
        page.locator('#evidence').fill('Retour fictif indépendant');page.locator('#independent').check();page.locator('#returnCheck').click();page.wait_for_selector('#returnSummary:has-text("SHA-256 du texte")');assert page.locator('#reconcile').is_enabled()
        page.locator('#returnLines').fill(return_csv(pkg,changes={1:{'debit':'999'}}));assert page.locator('#reconcile').is_disabled();page.locator('#returnCheck').click();page.wait_for_selector('#returnSummary:has-text("anomalie(s)")');assert page.locator('#returnIssues tr').count()>0 and page.locator('#reconcile').is_disabled()
        page.locator('#returnLines').fill(return_csv(pkg));page.locator('#returnCheck').click();page.wait_for_selector('#returnSummary:has-text("SHA-256 du texte")');page.locator('#reconcile').click();page.wait_for_selector('#message:has-text("Rapprochement attesté")');assert 'Rapproché (attesté)' in page.locator('#packages').inner_text()
        page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
        browser.close()
print('PASS RC12 Chromium: neutral file template, UTF-8 upload, required diagnostic, edit invalidation, divergence, independent receipt, mobile.')

"""Chromium mobile: scan assistance and explicit re-attestation after CSV edit."""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from backend import collaboration as c
from backend.archive_key import init_key
from tests.test_scan_transcription_v4rc22 import raster
from tests.test_advanced_import_v4rc18 import seed_accounts
from tests.test_import_center_v4rc2 import setup
# The shared test helper in RC18 is embedded in an executable script, so keep
# this transport isolated rather than importing/running another smoke suite.
import json
with sync_playwright() as p, tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(Path(td)/'key');init_key()
    db,ids,clients,wid,url,adm=setup(td);client=clients['editor'];seed_accounts(client,url)
    browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
    page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(16000)
    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    def transport(path,method,headers,body):
        r=client.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
    page.expose_function('testTransport',transport)
    bridge='''<script>window.fetch=async(path,options={})=>{const r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>'''
    html=client.get('/workspace/'+wid+'/import-center').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid)).replace('<script>',bridge+'<script>',1)
    page.set_content(html);page.wait_for_selector('#config:not([hidden])')
    page.locator('#kind').select_option('bank');page.locator('#period').select_option('wrong-period')
    for k,v in {'start':'2026-02-01','end':'2026-02-28','opening':'1000','closing':'950'}.items():page.locator('#'+k).fill(v)
    page.locator('#file').set_input_files({'name':'scan.pdf','mimeType':'application/pdf','buffer':raster()})
    page.wait_for_selector('#message:has-text("OCR non pris en charge")');page.locator('#scanRead').click()
    page.wait_for_selector('#scanPanel:not([hidden])');assert '000012' in page.locator('#scanText').inner_text()
    csv=page.locator('#csv');header=csv.input_value();csv.fill(header+'2026-02-01;;Cheque fictif;B001;000012;50;0;950;\n')
    assert page.locator('#preview').is_disabled();page.locator('#scanReviewed').check();assert page.locator('#preview').is_enabled()
    csv.fill(csv.input_value().replace('Cheque fictif','Cheque verifie'));assert not page.locator('#scanReviewed').is_checked() and page.locator('#preview').is_disabled()
    page.locator('#scanReviewed').check();page.locator('#preview').click();page.wait_for_selector('#result:not([hidden])')
    assert page.locator('#rows tr').count()==1;page.locator('#confirm').check();page.locator('#commit').click();page.wait_for_selector('#message:has-text("Import enregistré avec succès")')
    assert client.get(url).json()['state']['rows']['treasury.bank_transaction'][0]['values']['cheque_number']=='000012'
    assert not errors,errors
    browser.close();c._engine.dispose();c._engine=None
print('PASS RC22 Chromium: OCR assistance, manual transcription, re-attestation after edit and persisted row.')

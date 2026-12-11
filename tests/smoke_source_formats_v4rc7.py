"""Exercise the actual V4 source mapping UI in Chromium via real authenticated API."""
import json,os,sys,tempfile,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_source_formats_v4rc7 import xlsx
from tests.test_sage_intake_rc11 import setup,H
from backend import collaboration as c
from backend.archive_key import init_key

with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(Path(td)/'vault.key');init_key()
    db,ids,clients,wid,url,adm=setup(td);client=clients['editor'];path='/workspace/'+wid+'/import-center';errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(15000);page.on('pageerror',lambda e:errors.append(str(e)))
        def request(path,method,headers,body):
            r=client.request(method,path,headers=headers,content=body)
            return {'status':r.status_code,'text':r.text}
        bridge='''<script>window.fetch=async(path,options={})=>{let r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>'''
        page.expose_function('testTransport',request)
        html=client.get(path).text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid)).replace('<script>',bridge+'<script>',1)
        page.set_content(html);page.wait_for_selector('#config:not([hidden])')
        page.locator('#kind').select_option('parties') # Legacy mapped XLSX, not the strict ten-digit Sage profile.
        page.locator('#file').set_input_files({'name':'tiers.xlsx','mimeType':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','buffer':xlsx()})
        page.wait_for_selector('#sourcePanel:not([hidden])');page.locator('#headerRow').fill('2');page.locator('#inspectSource').click();page.wait_for_selector('#sourceMapping:not([hidden])')
        for k,v in dict(code=2,legal_name=1,is_customer=3,is_supplier=4,ice=5).items():page.locator('#map_'+k).select_option(str(v))
        page.locator('#archiveSource').check();page.locator('#convertSource').click();page.wait_for_function("document.getElementById('csv').value.includes('000000000001234')")
        assert page.locator('#csv').get_attribute('readonly') is not None
        page.locator('#preview').click();page.wait_for_selector('#result:not([hidden])');assert page.locator('#rows tr').count()==2
        page.locator('#confirm').check();page.locator('#commit').click();page.wait_for_selector('#saved:not([hidden])');page.wait_for_selector('#message:has-text("Import enregistré avec succès")')
        assert 'Original chiffré archivé' in page.locator('#savedSummary').inner_text()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        assert not errors,errors
        assert len(client.get(url).json()['state']['rows']['operations.party'])==2
        assert client.get(url+'/vault').json()['total']==1
        browser.close()
    c._engine.dispose();c._engine=None
print('PASS V4 RC7 Chromium mobile: XLSX selection, mapping, preview, confirmed import, encrypted original and destination.')

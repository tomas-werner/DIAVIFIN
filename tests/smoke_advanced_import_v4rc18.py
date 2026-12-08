"""Chromium exercises multipage PDF import and partial/grouped confirmation."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from backend import collaboration as c
from backend.archive_key import init_key
from tests.test_advanced_import_v4rc18 import pdf_file,seed_accounts,partial_scenario,MAPPING
from tests.test_sage_intake_rc11 import setup
from tests.test_matching_v4rc4 import DAY


def open_page(browser,client,wid,endpoint):
    page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(16000)
    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    def transport(path,method,headers,body):
        r=client.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
    page.expose_function('testTransport',transport)
    bridge='''<script>window.fetch=async(path,options={})=>{const r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>'''
    html=client.get('/workspace/'+wid+'/'+endpoint).text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid)).replace('<script>',bridge+'<script>',1)
    page.set_content(html);return page,errors


def pdf(browser,td):
    os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(Path(td)/'key');init_key()
    db,ids,clients,wid,url,adm=setup(td);client=clients['editor'];seed_accounts(client,url)
    page,errors=open_page(browser,client,wid,'import-center');page.wait_for_selector('#config:not([hidden])')
    page.locator('#kind').select_option('bank');page.locator('#period').select_option('wrong-period')
    for k,v in {'start':'2026-02-01','end':'2026-02-28','opening':'1000','closing':'1140'}.items():page.locator('#'+k).fill(v)
    page.locator('#file').set_input_files({'name':'banque.pdf','mimeType':'application/pdf','buffer':pdf_file()})
    page.wait_for_selector('#sourceMapping:not([hidden])');page.locator('#pdfLastPage').fill('2');page.locator('#inspectSource').click()
    page.wait_for_selector('#sourceInfo:has-text("1–2")');page.wait_for_selector('#sourceMapping:not([hidden])')
    assert all(page.locator('#map_'+k).input_value()==str(v) for k,v in MAPPING.items())
    page.locator('#archiveSource').check();page.locator('#convertSource').click();page.wait_for_function("document.getElementById('csv').value.includes('B003')")
    page.locator('#preview').click();page.wait_for_selector('#result:not([hidden])');assert page.locator('#rows tr').count()==3
    page.locator('#confirm').check();page.locator('#commit').click();page.wait_for_selector('#message:has-text("Import enregistré avec succès")')
    assert len(client.get(url).json()['state']['rows']['treasury.bank_transaction'])==3
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1') and not errors,errors
    page.close();c._engine.dispose();c._engine=None


def partial(browser,td):
    db,ids,clients,wid,url,adm,_=partial_scenario(td);client=clients['editor'];page,errors=open_page(browser,client,wid,'matching')
    page.wait_for_selector('#results:not([hidden])');page.locator('#cutoff').fill(DAY);page.locator('#partial').check();page.locator('#refresh').click()
    page.wait_for_selector('#results:not([hidden])');assert page.locator('#rows tr').count()==2
    page.locator('#all').click();assert page.locator('#save').is_disabled()
    page.locator('#confirm').check();page.locator('#save').click();page.wait_for_selector('#message:has-text("2 brouillon(s) enregistré(s)")')
    assert len(client.get(url).json()['state']['rows']['operations.payment_allocation'])==2
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1') and not errors,errors
    page.close();c._engine.dispose();c._engine=None


with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
    for test in (pdf,partial):
        with tempfile.TemporaryDirectory() as td:test(browser,td)
    browser.close()
print('PASS RC18 Chromium mobile: multipage and suggested mapping, persisted bank rows, partial mode and explicit confirmation.')

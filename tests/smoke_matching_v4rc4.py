"""Browser test against the real API via in-process transport."""
import json
import shutil
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from backend import collaboration as c
from tests.test_matching_v4rc4 import DAY, scenario, H

with tempfile.TemporaryDirectory() as td:
    db, ids, clients, wid, url, adm, _ = scenario(td)
    client = clients['editor']
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        errors=[]
        def open_page(width):
            page=browser.new_page(viewport={'width':width,'height':844})
            page.set_default_timeout(12000)
            page.on('pageerror',lambda e:errors.append(str(e)))
            def transport(path,method,headers,body):
                r=client.request(method,path,headers=headers,content=body)
                return {'status':r.status_code,'text':r.text}
            page.expose_function('testTransport',transport)
            bridge='''<script>window.fetch=async(path,options={})=>{const r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>'''
            html=client.get('/workspace/'+wid+'/matching').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid)).replace('<script>',bridge+'<script>',1)
            page.set_content(html)
            page.wait_for_selector('#results:not([hidden])')
            page.locator('#cutoff').fill(DAY);page.locator('#refresh').click();page.wait_for_selector('#results:not([hidden])')
            return page
        page=open_page(1280)
        assert page.locator('#rows tr').count()==3
        assert '000012' in page.locator('#rows').inner_text()
        assert page.locator('#rows input[type=checkbox]').count()==2
        page.locator('#all').click();assert page.locator('#save').is_disabled()
        page.locator('#confirm').check();page.locator('#save').click()
        page.wait_for_selector('#message:has-text("2 brouillon(s) enregistré(s)")')
        page.wait_for_selector('#results:not([hidden])')
        assert page.locator('#rows tr').count()==1
        assert 'operations.payment_allocation' in page.locator('#allocations').get_attribute('href')
        assert 'treasury.reconciliation' in page.locator('#reconciliations').get_attribute('href')
        page.close();page=open_page(390)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
        assert page.locator('#save').is_disabled()
        assert not errors,errors
        browser.close()
    c._engine.dispose();c._engine=None
print('PASS Chromium RC4: unique candidates, explicit confirmation, persisted drafts, mobile layout.')

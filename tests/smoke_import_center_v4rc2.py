"""Chromium navigation via the real FastAPI API in-process transport."""
import sys, tempfile, shutil, json, re
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_sage_intake_rc11 import setup, H
from tests.test_import_center_v4rc2 import PARTIES, BANK
from tests.test_records import row
from backend import collaboration as c

with tempfile.TemporaryDirectory() as td:
    db, ids, clients, wid, url, adm = setup(td)
    client = clients['editor']
    d = client.get(url).json()
    d['state']['rows']['treasury.bank_account'] = [row('bank',{'code':'BQ1','bank_name':'Banque fictive','account_label':'Courant','currency_code':'MAD','account_id':'cash','active':True},'co')]
    client.put(url,headers=H,json={'revision':d['revision'],'state':d['state']}).raise_for_status()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page = browser.new_page(viewport={'width':1280,'height':920})
        page.set_default_timeout(12000)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def request(path,method,headers,body):
            r=client.request(method,path,headers=headers,content=body)
            return {'status':r.status_code,'text':r.text}
        bridge='''<script>window.fetch=async(path,options={})=>{let r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>'''
        root='/workspace/'+wid
        def open_page(path,viewport=None):
            pg=browser.new_page(viewport=viewport or {'width':1280,'height':920});pg.set_default_timeout(12000);pg.on('pageerror',lambda e:errors.append(str(e)))
            pg.expose_function('testTransport',request)
            html=client.get(path).text
            if urlsplit(path).path.endswith('/import-center'):
                html=html.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));html=html.replace('<script>',bridge+'<script>',1)
            else:
                html,n=re.subn(r"const sharedPath=location\.pathname\.match\([^\n]+\);",'const sharedPath='+json.dumps([root,wid])+';',html,count=1);assert n==1
                html=html.replace('const params=new URLSearchParams(location.search),form=', 'const params=new URLSearchParams('+json.dumps(urlsplit(path).query)+'),form=',1)
                html=html.replace("<script>'use strict';",bridge+"<script>'use strict';",1)
            pg.set_content(html);return pg
        page.close();page=open_page(root+'/import-center');page.wait_for_selector('#config:not([hidden])')
        assert page.locator('#kind option[value=accounts]').count()==1 and page.locator('#kind option[value=sage_parties]').count()==1
        page.locator('#kind').select_option('parties') # Explicit legacy fixture; ten-digit Sage has its own profile.
        page.locator('#source').fill('Tiers navigateur');page.locator('#csv').fill(PARTIES)
        page.locator('#preview').click();page.wait_for_selector('#result:not([hidden])');assert page.locator('#rows tr').count()==2
        assert page.locator('#commit').is_disabled();page.locator('#confirm').check();page.locator('#commit').click();page.wait_for_selector('#saved:not([hidden])');page.wait_for_selector('#message:has-text("Import enregistré avec succès")')
        assert page.locator('#destinations').inner_text().count('2 ligne(s)')==1
        link=page.locator('#destinations a').get_attribute('href');page.close();page=open_page(link);page.wait_for_selector('#sharedbar');page.wait_for_selector('#main:has-text("Client Test")');assert 'Fournisseur Test' in page.locator('#main').inner_text()
        page.close();page=open_page(root+'/import-center');page.wait_for_selector('#config:not([hidden])');page.locator('#kind').select_option('bank');page.locator('#bank').select_option('bank');page.locator('#period').select_option('wrong-period');page.locator('#source').fill('Releve navigateur');page.locator('#start').fill('2026-02-01');page.locator('#end').fill('2026-02-28');page.locator('#opening').fill('1000');page.locator('#closing').fill('1140');page.locator('#csv').fill(BANK)
        page.locator('#preview').click();page.wait_for_selector('#result:not([hidden])');assert page.locator('#rows tr').count()==3
        page.locator('#confirm').check();page.locator('#commit').click();page.wait_for_selector('#saved:not([hidden])');page.wait_for_selector('#message:has-text("Import enregistré avec succès")')
        assert '3 ligne(s)' in page.locator('#destinations').inner_text()
        link=page.locator('#destinations a:has-text("Opérations bancaires")').get_attribute('href');page.close();page=open_page(link);page.wait_for_selector('#sharedbar');page.wait_for_selector('#main:has-text("Cheque 000012")');assert 'Virement recu' in page.locator('#main').inner_text()
        page.close();page=open_page(root+'/import-center',{'width':390,'height':844});page.wait_for_selector('#config:not([hidden])');assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        assert not errors, errors
        browser.close()
    c._engine.dispose();c._engine=None
print('PASS V4 RC2 Chromium: party and bank import, persisted destination forms and mobile layout.')

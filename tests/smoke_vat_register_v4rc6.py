"""Chromium, real in-process FastAPI, documentary VAT without a fiscal profile."""
import json
import shutil
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_sage_intake_rc11 import setup,H
from tests.test_commercial_import_v4rc3 import PARTIES,INVOICES
from backend import collaboration as c

with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm=setup(td)
    editor=clients['editor']
    def commit(kind,text):
        body=dict(revision=editor.get(url).json()['revision'],kind=kind,year_id='fy',source_reference='Navigateur fictif',csv_text=text)
        if kind!='parties':body['period_id']='wrong-period'
        p=editor.post(url+'/import-center/preview',headers=H,json=body);p.raise_for_status()
        r=editor.post(url+'/import-center/commit',headers=H,json={**body,'preview_sha256':p.json()['preview_sha256'],'confirm_source':True});r.raise_for_status()
    commit('parties',PARTIES)
    commit('invoices',INVOICES)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1280,'height':920},accept_downloads=True);page.set_default_timeout(12000)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def transport(path,method,headers,body):
            r=editor.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
        page.expose_function('recipeTransport',transport)
        inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
        html=editor.get('/workspace/'+wid+'/accounting-reference').text
        i=html.index('match=location.pathname.match');end=html.index(',wid=',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
        page.set_content(html.replace('<script>',inject+'<script>',1))
        page.wait_for_function('document.querySelectorAll("#regRows tr").length===2')
        assert '200.0000 MAD' in page.locator('#regStats').inner_text()
        assert 'En attente de validation' in page.locator('#regRows').inner_text()
        assert page.locator('#profile option').count()==1
        with page.expect_download() as download:page.locator('#regLines').click()
        assert download.value.suggested_filename=='DIAVIFIN_TVA_registre_lines.csv'
        assert 'Produit' in Path(download.value.path()).read_text(encoding='utf-8-sig')
        page.locator('#regStart').fill('2026-02-01');page.locator('#regEnd').fill('2026-02-28')
        assert page.locator('#regDocuments').is_disabled() and not page.locator('#regRows tr').count()
        page.locator('#regRun').click();page.wait_for_function('document.querySelectorAll("#regRows tr").length===2')
        page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
        cur=editor.get(url).json();cur['state']['rows']['operations.party'][0]['values']['legal_name']='Client modifie'
        editor.put(url,headers=H,json={'revision':cur['revision'],'state':cur['state']}).raise_for_status()
        page.locator('#regDocuments').click();page.wait_for_selector('#regStatus:has-text("Dossier modifie")')
        assert page.locator('#regDocuments').is_disabled() and not page.locator('#regRows tr').count()
        assert not errors,errors
        browser.close()
    c._engine.dispose();c._engine=None
print('PASS V4 RC6 Chromium: automatic register without fiscal profile, persisted drafts, CSV, revision invalidation and mobile.')

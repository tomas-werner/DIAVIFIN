"""Chromium with actual API responses through test bridge."""
import sys,json,tempfile,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from playwright.sync_api import sync_playwright
from tests.test_business_integration_rc7 import setup,grant
ROOT=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,s=setup(td);a,e=clients['admin'],clients['editor'];grant(a,adm,ids['editor'])
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);errors=[];seen=[]
        def page_for(client,path):
            pg=browser.new_page(viewport={'width':1440,'height':920});pg.set_default_timeout(10000);pg.on('pageerror',lambda err:errors.append(str(err)))
            def bridge(path,method,headers,body):
                r=client.request(method,path,headers=headers,content=body)
                if client is e:seen.append(r.text)
                return {'status':r.status_code,'text':r.text}
            pg.expose_function('recipeTransport',bridge)
            inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
            html=client.get(path).text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));return pg
        pg=page_for(a,'/workspace/'+wid+'/accounting-review');pg.wait_for_selector('#snapshot option',state='attached');pg.locator('#run').click();pg.wait_for_selector('#results',state='visible');assert pg.locator('#body tr').count()==2 and pg.locator('#body').inner_text().count('concordant')==2
        pg.screenshot(path=str(ROOT/'docs'/'accounting_review.png'),full_page=True);pg.locator('button[data-tab="issues"]').click();assert 'JOURNAL_UNBALANCED' in pg.locator('#body').inner_text();pg.screenshot(path=str(ROOT/'docs'/'accounting_issues.png'),full_page=True)
        filtered=page_for(e,'/workspace/'+wid+'/read');filtered.wait_for_selector('input[aria-label="Montant SALES"]');filtered.locator('input[aria-label="Montant SALES"]').fill('1250,25');filtered.locator('tr:has(input[aria-label="Montant SALES"]) button').click();filtered.wait_for_selector('#message:has-text("Montant enregistré")');assert filtered.locator('input[aria-label="Montant SALES"]').input_value()=='1250.25';assert 'SECRET' not in filtered.locator('body').inner_text();assert not any('SECRET' in text for text in seen);filtered.screenshot(path=str(ROOT/'docs'/'filtered_edit.png'),full_page=True)
        pg=page_for(a,'/read-permissions');pg.wait_for_selector('#membership option',state='attached');pg.locator('#membership').select_option(label='Societe DEMO 2026 · Synthetic editor (editor)');assert pg.locator('#editSnapshot').input_value()=='target';pg.screenshot(path=str(ROOT/'docs'/'partial_edit_permissions.png'),full_page=True)
        assert not errors,errors;browser.close()
    print('PASS RC7 Chromium: accounting review, anomaly tab, filtered amount edit, protected values, admin target selection.',flush=True)

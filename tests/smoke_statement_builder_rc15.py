"""Chromium recipe via real TestClient API bridge; synthetic data only."""
import sys,json,tempfile,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm=fixture(td);a=clients['admin']
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1440,'height':1000});errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.set_default_timeout(12000)
        def bridge(path,method,headers,body):
            r=a.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
        pg.expose_function('recipeTransport',bridge)
        inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
        html=a.get('/workspace/'+wid+'/statement-builder').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#snapshot option[value="bal"]',state='attached');pg.locator('#snapshot').select_option('bal');pg.wait_for_selector('#accounts select');
        for aid,bucket in [('cash','CASH_A'),('sales','PROD_SALES'),('capital','EQUITY_BASE'),('personnel','PERSONNEL')]:pg.locator(f'#accounts select[data-account="{aid}"]').select_option(bucket)
        pg.screenshot(path=str(ROOT/'docs'/'rc15_mapping.png'),full_page=True);pg.locator('#saveMapping').click();pg.wait_for_selector('#version option[value="1"]',state='attached');pg.locator('#complete').check();pg.locator('#preclosing').check();pg.locator('#preview').click();pg.wait_for_selector('#results',state='visible');assert pg.locator('#status').inner_text()=='Éligible au brouillon';assert '800.0000' in pg.locator('#kpis').inner_text() and '600.0000' in pg.locator('#kpis').inner_text();pg.screenshot(path=str(ROOT/'docs'/'rc15_bilan.png'),full_page=True)
        pg.locator('button[data-tab="esg"]').click();assert 'RC15_EBE' in pg.locator('#body').inner_text();pg.screenshot(path=str(ROOT/'docs'/'rc15_esg.png'),full_page=True)
        pg.locator('#commit').click();pg.wait_for_selector('#message:has-text("Brouillon figé enregistré")');assert not errors,errors;browser.close()
    print('PASS RC15 Chromium: mapping, control, balance/ESG, commit.')

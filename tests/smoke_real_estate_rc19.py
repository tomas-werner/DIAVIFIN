"""Synthetic Chromium smoke via authenticated FastAPI bridge."""
import json,sys,tempfile,shutil,csv
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_real_estate_rc19 import fixture
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=fixture(td);client=cl['viewer']
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1550,'height':1000},accept_downloads=True);errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
        def bridge(path,method,headers,body):
            r=client.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
        pg.expose_function('recipeTransport',bridge)
        inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
        html=client.get('/workspace/'+wid+'/real-estate').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#result',state='visible');pg.locator('#cutoff').fill('2026-03-20');pg.locator('#refresh').click();pg.wait_for_selector('#company:has-text("2026-03-20")');assert '100.0000' in pg.locator('#body').inner_text() and 'Non documentée' in pg.locator('#body').inner_text();pg.screenshot(path=str(ROOT/'docs'/'rc19_avances.png'));pg.locator('#advanceFilter').select_option('unpaid');pg.wait_for_selector('#count:has-text("1–1 / 1")');assert 'A002' in pg.locator('#body').inner_text();pg.locator('#advanceFilter').select_option('');pg.wait_for_selector('#count:has-text("1–5 / 5")')
        pg.locator('button[data-view="payments"]').click();pg.wait_for_selector('#head:has-text("N° chèque")');assert '900.0000' in pg.locator('#body').inner_text();pg.screenshot(path=str(ROOT/'docs'/'rc19_notaire.png'))
        pg.locator('button[data-view="stock"]').click();pg.wait_for_selector('#head:has-text("État actuel")');pg.locator('#search').fill('TF-0001');pg.locator('#refresh').click();pg.wait_for_selector('#count:has-text("1–2 / 2")');assert pg.locator('#body tr').count()==2;pg.screenshot(path=str(ROOT/'docs'/'rc19_biens.png'))
        with pg.expect_download() as download:pg.locator('#export').click()
        download.value.save_as(str(Path(td)/'stock.csv'));rows=list(csv.DictReader((Path(td)/'stock.csv').open(encoding='utf-8-sig'),delimiter=';'));assert len(rows)==6
        pg.locator('#search').fill('');pg.locator('button[data-view="issues"]').click();pg.wait_for_selector('#head:has-text("Structure bloquante")');assert 'MISSING_LAND_TITLE' in pg.locator('#body').inner_text();pg.screenshot(path=str(ROOT/'docs'/'rc19_anomalies.png'))
        pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');pg.screenshot(path=str(ROOT/'docs'/'rc19_mobile.png'));assert not errors,errors;browser.close()
    print('PASS RC19 Chromium: advance dashboard, notary, stock search, CSV and anomalies, mobile width.')

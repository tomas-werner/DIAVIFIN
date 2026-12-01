"""RC18 Chromium synthetic recipe over the actual FastAPI TestClient API."""
import csv, json, sys, tempfile, shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_bi_portfolio_rc18 import fixture, H
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wids,urls,sel,draft,report=fixture(td);v,a=cl['viewer'],cl['admin']
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1440,'height':1050},accept_downloads=True);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.set_default_timeout(12000)
        def bridge(path,method,headers,body):
            r=v.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','text/plain')}
        pg.expose_function('recipeTransport',bridge)
        inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
        pg.set_content(v.get('/bi').text.replace('<script>',inject+'<script>',1))
        pg.wait_for_function("document.querySelector('#workspace').options.length===3")
        for s in sel:
            pg.locator('#workspace').select_option(s['workspace_id']);pg.wait_for_function("document.querySelector('#report').options.length>=2 && !document.querySelector('#report').disabled")
            pg.locator('#report').select_option(s['report_id']);pg.locator('#period').select_option(s['snapshot_id']);pg.locator('#add').click()
        assert pg.locator('#selected tr').count()==2
        pg.locator('#calculate').click();pg.wait_for_selector('#result',state='visible');assert pg.locator('#facts tr').count()==8
        assert '1000' in pg.locator('#facts').inner_text() and '2000' in pg.locator('#facts').inner_text() and 'Rapport partiel' in pg.locator('#facts').inner_text();assert 'Clé commune*' in pg.locator('#facts').inner_text()
        pg.screenshot(path=str(ROOT/'docs'/'rc18_portfolio.png'),full_page=True)
        with pg.expect_download() as dl:pg.locator('#export').click()
        dl.value.save_as(str(Path(td)/'portfolio.csv'));rows=list(csv.DictReader((Path(td)/'portfolio.csv').open(encoding='utf-8-sig'),delimiter=';'));assert len(rows)==8 and len({r['dataset_digest'] for r in rows})==1
        pg.set_viewport_size({'width':390,'height':844});assert pg.evaluate('document.documentElement.scrollWidth <= innerWidth+1');pg.screenshot(path=str(ROOT/'docs'/'rc18_mobile.png'))
        a.put('/api/collab/admin/workspaces/'+wids[1]+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{'accounting.statement_line':['amount']}}).raise_for_status()
        pg.locator('#export').click();pg.wait_for_selector('#message.error');assert pg.locator('#result').is_hidden() and pg.locator('#export').is_disabled() and pg.locator('#facts tr').count()==0
        assert not errors,errors;browser.close()
    print('PASS RC18 Chromium: two-dossier selection, live API, CSV download, mobile width, export denied and displayed facts cleared after access revocation.')

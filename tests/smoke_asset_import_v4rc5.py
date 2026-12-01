"""Chromium over real FastAPI transport: import then inspect the actual register."""
import sys, tempfile, shutil, json
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_asset_register_rc273 import setup_assets
from tests.test_asset_import_v4rc5 import ASSETS
from backend import collaboration as c

with tempfile.TemporaryDirectory() as td:
    db, ids, cl, wid, url, adm, ac, j = setup_assets(td)
    client=cl['editor']; root='/workspace/'+wid
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        errors=[]
        def transport(path,method,headers,body):
            r=client.request(method,path,headers=headers,content=body)
            return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
        bridge='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
        def page(path, width=1280):
            pg=browser.new_page(viewport={'width':width,'height':920});pg.set_default_timeout(12000);pg.on('pageerror',lambda e:errors.append(str(e)));pg.expose_function('recipeTransport',transport)
            html=client.get(path).text
            if urlsplit(path).path.endswith('/import-center'):
                html=html.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid))
            else:
                i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
            pg.set_content(html.replace('<script>',bridge+'<script>',1));return pg
        pg=page(root+'/import-center');pg.wait_for_selector('#config:not([hidden])')
        pg.locator('#assetShortcut').click();assert pg.locator('#kind').input_value()=='assets';assert pg.locator('#bankFields').is_hidden()
        pg.locator('#source').fill('Source actifs navigateur');pg.locator('#csv').fill(ASSETS);pg.locator('#preview').click();pg.wait_for_selector('#result:not([hidden])');assert pg.locator('#rows tr').count()==2
        assert pg.locator('#commit').is_disabled();pg.locator('#confirm').check();pg.locator('#commit').click();pg.wait_for_selector('#saved:not([hidden])');pg.wait_for_selector('#message:has-text("Import enregistré avec succès")')
        assert '2 ligne(s)' in pg.locator('#destinations').inner_text()
        link=pg.locator('#destinations a:has-text("Consulter le registre")').get_attribute('href');pg.close();pg=page(link)
        pg.wait_for_selector('#inventory tr:has-text("NEW-001")');assert 'NEW-002' in pg.locator('#inventory').inner_text()
        aid=next(r['id'] for r in client.get(url+'/asset-register').json()['assets'] if r['code']=='NEW-001');pg.locator('#asset').select_option(aid);pg.wait_for_selector('#schedule tr');assert pg.locator('#schedule tr').count()==12
        assert '100.0000' in pg.locator('#schedule tr').last.inner_text()
        pg.close();pg=page(root+'/import-center',390);pg.wait_for_selector('#config:not([hidden])');pg.locator('#movementShortcut').click();assert pg.locator('#bankFields').is_visible();assert pg.locator('#bank').is_hidden();assert pg.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        assert not errors,errors;browser.close()
    c._engine.dispose();c._engine=None
print('PASS V4 RC5 Chromium: source preview, confirmed persistent import, registry link, schedule and mobile movement controls.')

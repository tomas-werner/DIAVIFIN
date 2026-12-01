"""Chromium with actual FastAPI TestClient transport; synthetic fixture only."""
import sys,json,tempfile,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_cycle_rc16 import fixture
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,transition=fixture(td);e=clients['editor'];a=clients['admin']
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1500,'height':1000});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
        def bridge(path,method,headers,body):
            r=e.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
        pg.expose_function('recipeTransport',bridge)
        inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
        html=e.get('/workspace/'+wid+'/business-cycle').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#result',state='visible')
        pg.locator('#cutoff').fill('2026-03-20');pg.locator('#refresh').click();pg.wait_for_selector('#company:has-text("2026-03-20")');assert '1700.0000 MAD' in pg.locator('#summary').inner_text();pg.screenshot(path=str(ROOT/'docs'/'rc16_encours.png'),full_page=True)
        pg.locator('#invoice').select_option('inv-a');pg.locator('#source').select_option('pay-a');pg.locator('#due').select_option('due1');pg.locator('#year').select_option('fy');pg.locator('#allocated').fill('2026-02-20');pg.locator('#amount').fill('400');pg.screenshot(path=str(ROOT/'docs'/'rc16_lettrage.png'),full_page=True);pg.locator('#create').click();pg.wait_for_selector('#message:has-text("Brouillon de lettrage enregistré")')
        pg.locator('button[data-tab="allocations"]').click();assert 'Brouillon' in pg.locator('#rows').inner_text();assert '400.0000' in pg.locator('#rows').inner_text();pg.screenshot(path=str(ROOT/'docs'/'rc16_reservations.png'),full_page=True)
        r=e.get(url+'/business-cycle',params={'as_of':'2026-03-20'}).json();rid=r['allocations'][0]['id'];transition(e,'submitted',{rid});transition(a,'reviewed',{rid});transition(a,'approved',{rid});pg.locator('#refresh').click();pg.wait_for_selector('#rows:has-text("Approuvé")');pg.locator('button[data-tab="sale"]').click();assert '1300.0000 MAD' in pg.locator('#summary').inner_text();assert '800.0000' in pg.locator('#rows').inner_text();pg.locator('#rows button').first.click();assert '2026-03-01' in pg.locator('#detail').inner_text();pg.screenshot(path=str(ROOT/'docs'/'rc16_echeances.png'),full_page=True)
        assert not errors,errors;browser.close()
    print('PASS RC16 Chromium: summary, draft allocation, reservations, independent approval, cutoff and due details.')

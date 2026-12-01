"""Real Chromium rendering and ZIP download via synthetic server transport."""
import base64, json, shutil, sys, tempfile, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from playwright.sync_api import sync_playwright
from tests.test_operational_bi_v4rc8 import populate
from backend.operational_bi import SCHEMA
with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=populate(td);v=cl['viewer']
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1366,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.set_default_timeout(12000)
        def transport(path,method,headers,body):
            r=v.request(method,path,headers=headers,content=body)
            return {'status':r.status_code,'bytes':base64.b64encode(r.content).decode(),'type':r.headers.get('content-type','application/json')}
        page.expose_function('recipeTransport',transport)
        inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(Uint8Array.from(atob(r.bytes),c=>c.charCodeAt(0)),{status:r.status,headers:{"Content-Type":r.type}})};</script>'
        html=v.get('/operational-bi');html.raise_for_status();page.set_content(html.text.replace('<script>',inject+'<script>',1));page.wait_for_selector('.member');page.locator('.workspace').select_option(wid);page.wait_for_function("document.querySelector('.year').value==='fy'");page.locator('#calculate').click();page.wait_for_selector('#result:visible');assert page.locator('#cards .metric').count()==len(SCHEMA) and 'Journal' in page.locator('#cards').inner_text();assert page.locator('#rows tr').count()==1
        with page.expect_download() as dl:page.locator('#export').click()
        with zipfile.ZipFile(dl.value.path()) as z:
            m=json.loads(z.read('manifest.json'));assert m['row_counts']['Journal']==6 and len(z.namelist())==len(SCHEMA)+1
        page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1'),page.evaluate('Array.from(document.querySelectorAll("*")).filter(n=>n.getBoundingClientRect().right>391 && !n.closest(".tablewrap")).slice(0,20).map(n=>[n.tagName,n.id,n.className,n.getBoundingClientRect().right,n.scrollWidth])');assert not errors,errors
        page.locator('#reload').click();page.wait_for_selector('.member');assert not page.locator('#result').is_visible()
        browser.close()
print('PASS V4 RC8 Chromium: dossier selection, snapshot preview, actual ZIP download, mobile, reload invalidation.')

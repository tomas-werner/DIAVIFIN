"""Browser flow against the real API, using synthetic bytes through a test transport."""
import sys,json,tempfile,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from playwright.sync_api import sync_playwright
from tests.test_sage_intake_rc11 import setup,RAW
ROOT=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm=setup(td);client=clients['editor']
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1440,'height':1000});pg.set_default_timeout(12000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)))
        def bridge(path,method,headers,body):
            if body:
                d=body['data'];f=body['file'];r=client.request(method,path,headers=headers,data=d,files={'file':(f['name'],bytes(f['bytes']),'text/plain')})
            else:r=client.request(method,path,headers=headers)
            return {'status':r.status_code,'text':r.text}
        pg.expose_function('recipeTransport',bridge)
        js='''<script>window.fetch=async(path,opt={})=>{let body=null;if(opt.body instanceof FormData){let data={},file=null;for(const [k,v] of opt.body.entries()){if(v instanceof File)file={name:v.name,bytes:Array.from(new Uint8Array(await v.arrayBuffer()))};else data[k]=v}body={data,file}}let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},body);return new Response(r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'''
        html=client.get('/workspace/'+wid+'/sage-intake').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',js+'<script>',1));pg.wait_for_selector('#config',state='visible');pg.locator('#file').set_input_files({'name':'recette.txt','mimeType':'text/plain','buffer':RAW});pg.locator('#preview').click();pg.wait_for_selector('#results',state='visible');assert pg.locator('#rows tr').count()==3;assert pg.locator('#commit').is_disabled();pg.locator('#coverage').check();pg.locator('#confirmOpening').check();assert pg.locator('#commit').is_disabled();pg.locator('#provisional').check();assert pg.locator('#commit').is_enabled();pg.screenshot(path=str(ROOT/'docs'/'sage_intake.png'),full_page=True);pg.locator('#commit').click();pg.wait_for_selector('#message:has-text("Brouillon enregistré")');pg.wait_for_selector('#receipts tr:has-text("2026-02-28")');assert pg.locator('#receipts tr').count()==1;pg.screenshot(path=str(ROOT/'docs'/'sage_receipt.png'),full_page=True);assert not errors,errors
        browser.close()
    print('PASS RC11 Chromium: upload preview, explicit attestations, provisional account confirmation, balance commit, receipt list.')

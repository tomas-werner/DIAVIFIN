"""Browser drill-down with FastAPI TestClient transport, synthetic data only."""
import sys,tempfile,shutil,json,re
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_business_cycle_rc16 import fixture
from tests.test_business_integration_rc7 import grant


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,transition=fixture(td);a,e,v=[clients[n] for n in ('admin','editor','viewer')];who=[e]
    root='/workspace/'+wid;page=root+'/commercial-center';errors=[];checks=[]
    def check(name,ok):assert ok,name;checks.append(name)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1440,'height':900});pg.set_default_timeout(12000);pg.on('pageerror',lambda err:errors.append(str(err)))
        def bridge(path,method,headers,body):
            r=who[0].request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
        pg.expose_function('recipeTransport',bridge)
        inject="<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||'GET',opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':r.type}})};document.addEventListener('click',e=>{const a=e.target.closest('a');if(a){e.preventDefault();window.chosen=a.getAttribute('href')}});</script>"
        def load(path):
            r=who[0].get(path);r.raise_for_status();html=r.text.replace('<head>','<head>'+inject,1)
            if '/commercial-center' in path or '/form-center' in path:
                html,n=re.subn(r"wid=location\.pathname\.match\([^\n]+?\)\?\.\[1\]",'wid='+json.dumps(wid),html,count=1);assert n==1
            if '/business-cycle' in path or '/matching' in path:
                html=html.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid))
                html=html.replace("location.pathname.split('/')[2]",json.dumps(wid))
            html=html.replace('new URLSearchParams(location.search)','new URLSearchParams('+json.dumps(urlsplit(path).query)+')')
            pg.goto('about:blank');pg.set_content(html)
        def follow(selector):
            pg.locator(selector).click();path=pg.evaluate('window.chosen');assert path;load(path);return path
        load('/collaboration');check('portal navigation',follow('a[href="'+page+'"]')==page);pg.wait_for_selector('#content',state='visible')
        pg.locator('#cutoff').fill('2026-03-20');pg.wait_for_selector('#scope:has-text("2026-03-20")');check('exact summary','1 700,0000' in pg.locator('#invoices').inner_text() and '1 100,0000' in pg.locator('#invoices').inner_text());check('pending documentary count','En attente : 1' in pg.locator('#states').inner_text());check('10 destinations',pg.locator('#windows a').count()==10);check('desktop fits',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        dest=follow('#windows a:has-text("Dettes fournisseurs")');pg.wait_for_selector('#result',state='visible');check('supplier query','tab=purchase' in dest and 'as_of=2026-03-20' in dest);check('supplier selected',pg.locator('button[data-tab="purchase"]').evaluate("el=>el.classList.contains('active')") and 'A-01' in pg.locator('#rows').inner_text());check('date forwarded',pg.locator('#cutoff').input_value()=='2026-03-20');check('historical date not silently applied to new allocation',pg.locator('#allocated').input_value()!='2026-03-20');follow('#commercialCenterLink');pg.wait_for_selector('#content',state='visible');check('commercial return preserves cutoff',pg.locator('#cutoff').input_value()=='2026-03-20')
        load(page+'?as_of=2026-03-20');pg.wait_for_selector('#content',state='visible');dest=follow('#windows a:has-text("Propositions de rapprochement")');pg.wait_for_selector('#results',state='visible');check('matching date forwarded','as_of=2026-03-20' in dest and pg.locator('#cutoff').input_value()=='2026-03-20');follow('#commercialCenterLink');pg.wait_for_selector('#content',state='visible');check('matching return preserves cutoff',pg.locator('#cutoff').input_value()=='2026-03-20')
        load(page+'?as_of=2026-03-20');pg.wait_for_selector('#content',state='visible');pg.set_viewport_size({'width':390,'height':844});check('mobile fits',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'));pg.emulate_media(color_scheme='dark');check('dark mobile fits',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        pg.locator('#cutoff').fill('2026-01-01');pg.wait_for_selector('#scope:has-text("2026-01-01")');check('empty not zero totals','Aucune pièce recensée' in pg.locator('#invoices').inner_text());follow('#forms');pg.wait_for_selector('#forms button');check('form center crosslink',pg.locator('#commercialCenter').get_attribute('href')==page)
        who[0]=v;load(page+'?as_of=2026-03-20');pg.wait_for_selector('#content',state='visible');check('viewer role','viewer' in pg.locator('#scope').inner_text());follow('#windows a:has-text("Affectations et lettrage")');pg.wait_for_selector('#result',state='visible');check('viewer cannot create',pg.locator('#creation').is_hidden());who[0]=e
        load(page+'?as_of=2026-03-20');pg.wait_for_selector('#content',state='visible');grant(a,adm,ids['editor']);pg.locator('#reload').click();pg.wait_for_selector('#message:has-text("403")');check('revocation clears data',pg.locator('#content').is_hidden() and not pg.locator('#invoices').inner_text());check('no page errors',not errors);browser.close()
    print(f'PASS RC04.2 Chromium: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

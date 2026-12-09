"""Chromium UI checks via local TestClient transport, no network deployment."""
import sys,tempfile,shutil,json,re
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_finance_center_rc044 import setup
from tests.test_business_integration_rc7 import H,grant


def main():
 with tempfile.TemporaryDirectory() as td:
    ids,cl,wid,url,adm,cur,prior,rev=setup(td);a,e=cl['admin'],cl['editor'];root='/workspace/'+wid;path=root+'/finance-center';checks=[];errors=[]
    def check(name,ok):assert ok,name;checks.append(name)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1440,'height':900});pg.set_default_timeout(10000);pg.on('pageerror',lambda e:errors.append(str(e)))
        def bridge(path,method,headers,body):
            r=e.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
        pg.expose_function('recipeTransport',bridge)
        inject="<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||'GET',opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':r.type}})};document.addEventListener('click',e=>{const a=e.target.closest('a');if(a){e.preventDefault();window.chosen=a.getAttribute('href')}});</script>"
        def load(path):
            html=e.get(path).raise_for_status().text.replace('<head>','<head>'+inject,1)
            if '/finance-center' in path or '/form-center' in path:
                html,n=re.subn(r"wid=location\.pathname\.match\([^\n]+?\)\?\.\[1\]",'wid='+json.dumps(wid),html,count=1);assert n==1
            html=html.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid))
            html=html.replace("location.pathname.split('/')[2]",json.dumps(wid))
            html=html.replace('new URLSearchParams(location.search)','new URLSearchParams('+json.dumps(urlsplit(path).query)+')')
            pg.goto('about:blank');pg.set_content(html)
        def follow(selector):
            pg.locator(selector).click();dest=pg.evaluate('window.chosen');assert dest;load(dest);return dest
        load('/collaboration');check('portal navigation',follow('a[href="'+path+'"]')==path);pg.wait_for_selector('#content',state='visible')
        check('register and window links',pg.locator('#registers a').count()==12 and pg.locator('#windows a').count()==11)
        check('no implicit calculation',all(pg.locator('#'+x+'Result').is_hidden() for x in ('actual','forecast','valuation')) and pg.locator('#calcActual').is_disabled())
        pg.locator('#receipt').select_option(cur);pg.locator('#previous').select_option(prior);pg.locator('#calcActual').click();pg.wait_for_selector('#actualResult',state='visible')
        check('financial KPIs',all(s in pg.locator('#actualCards').inner_text() for s in ('1000,0000 MAD','600,0000 MAD','800,0000 MAD')))
        check('comparative and nulls','800,0000 MAD' in pg.locator('#actualRows').inner_text() and 'Dénominateur nul' in pg.locator('#actualRows').inner_text())
        check('source status','non approuvée' in pg.locator('#actualSource').inner_text() and 'non certifié' in pg.locator('#actualSource').inner_text())
        check('detail preserves both IDs','receipt_id='+cur in pg.locator('#actualDetail').get_attribute('href') and 'previous_id='+prior in pg.locator('#actualDetail').get_attribute('href'))
        pg.locator('#previous').select_option('');check('actual filter clears result',pg.locator('#actualResult').is_hidden() and not pg.locator('#actualRows').inner_text())
        pg.locator('#scenario').select_option('bp');pg.locator('#periods').select_option('period');pg.locator('#favSales').fill('10');pg.locator('#favCosts').fill('-5');pg.locator('#badSales').fill('-20');pg.locator('#badCosts').fill('10');pg.locator('#calcForecast').click();pg.wait_for_selector('#forecastResult',state='visible')
        check('three forecast cases',pg.locator('#forecastRows tr').count()==3 and '384,0000' in pg.locator('#forecastRows').inner_text() and '304,0000' in pg.locator('#forecastRows').inner_text());check('forecast distinguished','Simulation, non budget approuvé ni réalisé' in pg.locator('#forecastSource').inner_text());pg.locator('#badCosts').fill('11');check('forecast filter clears result',pg.locator('#forecastResult').is_hidden())
        pg.locator('#model').select_option('dcf');pg.locator('#calcValuation').click();pg.wait_for_selector('#valuationResult',state='visible');check('DCF values and sensitivity','8,5000 %' in pg.locator('#valuationCards').inner_text() and pg.locator('#valuationRows tr').count()==9)
        check('desktop fits',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'));pg.set_viewport_size({'width':390,'height':844});check('mobile fits',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'));pg.emulate_media(color_scheme='dark');check('dark mobile fits',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifie';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();pg.locator('#calcValuation').click();pg.wait_for_selector('#message:has-text("409")');check('stale clears all outputs',pg.locator('#content').is_hidden() and not pg.locator('#valuationCards').inner_text() and not pg.locator('#forecastRows').inner_text())
        pg.locator('#reload').click();pg.wait_for_selector('#content',state='visible');check('reload recovers',pg.locator('#registers a').count()==12);pg.locator('#receipt').select_option(cur);grant(a,adm,ids['editor']);pg.locator('#calcActual').click();pg.wait_for_selector('#message:has-text("403")');check('revocation clears data',pg.locator('#content').is_hidden() and not pg.locator('#registers').inner_text());check('no browser errors',not errors);browser.close()
    print(f'PASS RC04.4 Chromium: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

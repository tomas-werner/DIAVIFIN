"""Chromium cockpit and detail navigation via local TestClient transport."""
import sys,tempfile,shutil,json,re
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_unified_projection_rc312 import setup
from tests.test_analytic_budget_rc321e import fixture
from tests.test_records import H


def main():
 with tempfile.TemporaryDirectory() as td:
    a,e,o,wid,url,_=setup(td,analytic=True);q,_,_,_=fixture(a,e,url)
    root='/workspace/'+wid;path=root+'/management-center';checks=[];errors=[]
    def check(name,ok):assert ok,name;checks.append(name)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1440,'height':900});pg.set_default_timeout(15000);pg.on('pageerror',lambda e:errors.append(str(e)))
        def bridge(path,method,headers,body):
            r=e.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
        pg.expose_function('recipeTransport',bridge)
        inject="<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||'GET',opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':r.type}})};document.addEventListener('click',e=>{const a=e.target.closest('a');if(a){e.preventDefault();window.chosen=a.getAttribute('href')}});</script>"
        def load(path):
            html=e.get(path).raise_for_status().text.replace('<head>','<head>'+inject,1)
            if '/management-center' in path or '/form-center' in path:
                html,n=re.subn(r"wid=location\.pathname\.match\([^\n]+?\)\?\.\[1\]",'wid='+json.dumps(wid),html,count=1);assert n==1
            html=html.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid))
            html=html.replace('new URLSearchParams(location.search)','new URLSearchParams('+json.dumps(urlsplit(path).query)+')')
            pg.goto('about:blank');pg.set_content(html)
        def follow(selector):
            pg.locator(selector).click();dest=pg.evaluate('window.chosen');assert dest;load(dest);return dest
        load('/collaboration');check('portal navigation',follow('a[href="'+path+'"]')==path);pg.wait_for_selector('#content',state='visible')
        expected_windows=["budget-dashboard","budget-approval","budget-commitments","cost-price","cash-forecast","budget-workbench","budget-builder","analytic-budget","accounting-ledger","real-estate","fpa-review","accounting-center","commercial-center"]
        check('six registers and complete window inventory',pg.locator('#registers a').count()==6 and pg.locator('#windows a').evaluate_all("(nodes)=>nodes.map(n=>n.getAttribute('href'))")==[root+'/'+dest+('?view=analytic' if dest=='accounting-ledger' else '') for dest in expected_windows])
        check('no automatic calculation',pg.locator('#result').is_hidden() and pg.locator('#calculate').is_disabled())
        check('project drilldown','form=core.project' in pg.locator('#registers a').first.get_attribute('href'))
        check('market and progress independent',pg.locator('#registers a[href*="operations.contract"]').count()==1 and pg.locator('#registers a[href*="sector.project_progress"]').count()==1)
        pg.locator('#scenario').select_option('budget26');pg.locator('#period').select_option('period');pg.locator('#scope').select_option('working');pg.locator('#calculate').click();pg.wait_for_selector('#result',state='visible')
        check('exact project totals','200,0000' in pg.locator('#projects').inner_text() and '50,0000' in pg.locator('#projects').inner_text())
        check('unmatched separate','Budget seul' in pg.locator('#metrics').inner_text() and 'Non affecté' in pg.locator('#projects').inner_text())
        check('desktop fits',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        pg.set_viewport_size({'width':390,'height':844});check('mobile fits',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'));pg.emulate_media(color_scheme='dark');check('dark mobile fits',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        dest=follow('#detail');pg.wait_for_selector('#context:has-text("RC312 Synthetic")');check('detail scope prefills','scenario_id=budget26' in dest and pg.locator('#scenario').input_value()=='budget26' and pg.locator('#period').input_value()=='period' and pg.locator('#scope').input_value()=='working')
        check('detail manual calculation',pg.locator('#result').is_hidden());pg.locator('#calculate').click();pg.wait_for_selector('#result',state='visible');check('detail matches','200.0000' in pg.locator('#rows').inner_text())
        load(path);pg.wait_for_selector('#content',state='visible');pg.locator('#scenario').select_option('budget26');pg.locator('#period').select_option('period');pg.locator('#scope').select_option('working');pg.locator('#calculate').click();pg.wait_for_selector('#result',state='visible');pg.locator('#type').select_option('forecast');check('filter invalidates results',pg.locator('#result').is_hidden() and not pg.locator('#projects').inner_text())
        raw=a.get(url).json();raw['state']['rows']['planning.budget_line'][0]['values']['amount']='160';a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status();pg.locator('#calculate').click();pg.wait_for_selector('#message:has-text("409")');check('stale clears data',pg.locator('#content').is_hidden() and not pg.locator('#registers').inner_text())
        pg.locator('#reload').click();pg.wait_for_selector('#content',state='visible');check('reload recovers',pg.locator('#registers a').count()==6)
        check('no page errors',not errors);browser.close()
    print(f'PASS RC04.3 Chromium: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

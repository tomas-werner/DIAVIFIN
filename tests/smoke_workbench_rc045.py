"""Chromium recipe with simulated browser storage and local FastAPI TestClient transport."""
import sys,tempfile,shutil,json,re
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_business_integration_rc7 import setup,H,grant


def main():
    with tempfile.TemporaryDirectory() as td:
        _,ids,cl,wid,url,adm,_=setup(td);a,e,v=[cl[x] for x in ('admin','editor','viewer')]
        page='/workspace/'+wid+'/workbench';api=url+'/workbench';who=[e];checks=[];errors=[];requests=[]
        def check(n,b):
            assert b,n
            checks.append(n)
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
            pg=browser.new_page(viewport={'width':1440,'height':900});pg.set_default_timeout(10000);pg.on('pageerror',lambda err:errors.append(str(err)))
            storage={}
            def bridge(path,method,headers,body):
                requests.append((method,path));r=who[0].request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
            pg.expose_function('recipeTransport',bridge)
            def load(path=page,ready=True):
                nonlocal storage
                saved=pg.evaluate('window.recipeStorage || null')
                if saved is not None:storage=saved
                r=who[0].get(path);html=r.text
                if r.status_code==200:
                    inject="<script>window.recipeStorage="+json.dumps(storage)+";Object.defineProperty(window,'localStorage',{value:{getItem:k=>window.recipeStorage[k]??null,setItem:(k,v)=>{window.recipeStorage[k]=String(v)},removeItem:k=>{delete window.recipeStorage[k]}}});window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||'GET',opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':r.type}})};document.addEventListener('click',e=>{const a=e.target.closest('a');if(a){e.preventDefault();window.chosen=a.getAttribute('href')}});</script>"
                    html=html.replace('<head>','<head>'+inject,1)
                    if path==page:
                        html,n=re.subn(r"wid=location\.pathname\.match\([^\n]+?\)\?\.\[1\]",'wid='+json.dumps(wid),html,count=1);assert n==1
                pg.goto('about:blank');pg.set_content(html)
                if ready:pg.wait_for_selector('#content:not([hidden])')
            load('/collaboration',False);pg.locator('a[href="'+page+'"]').click();check('portal navigation',pg.evaluate('window.chosen')==page);load()
            check('all standard forms',pg.locator('#forms .formrow').count()==115)
            count=pg.locator('#windows .tile').count();check('all registered windows',count==len(e.get(api).json()['windows']) and count==38)
            check('desktop fit',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
            pg.locator('#profiles button').get_by_text('Contrôle de gestion',exact=True).click();check('profile filter',pg.locator('#windows .tile').count()==3)
            pg.locator('#profiles button').get_by_text('Tous les modules',exact=True).click();pg.locator('#search').fill('comptabilite');check('accent-insensitive search',pg.locator('#forms .formrow').count()>0 and pg.locator('#forms .formrow').count()<115)
            pg.locator('#search').fill('accounting.balance_line');check('exercise required',pg.locator('#forms .formrow').count()==1 and 'Choisir exercice' in pg.locator('#forms').inner_text())
            pg.locator('#year').select_option('fy');check('year in registry link','year=fy' in pg.locator('#forms a').get_attribute('href'))
            pg.locator('#search').fill('core.project');check('permanent without year','year=' not in pg.locator('#forms a').get_attribute('href'))
            pg.locator('#search').fill('');pg.locator('#mode').select_option('write');check('six editable registries',pg.locator('#forms .formrow').count()==6);pg.locator('#mode').select_option('all')
            pg.locator('#windows').get_by_role('button',name='Ajouter aux favoris : Poste comptable',exact=True).click();pg.locator('#windows').get_by_role('button',name='Ajouter aux favoris : Budget analytique',exact=True).click();check('favorite add',pg.locator('#favorites .tile').count()==2)
            pg.locator('#favorites').get_by_role('button',name='Monter Budget analytique',exact=True).click();check('favorite reorder',pg.locator('#favorites a').first.inner_text()=='Budget analytique')
            pg.locator('#theme').select_option('dark');pg.locator('#density').select_option('compact');check('theme density applied',pg.evaluate("document.documentElement.dataset.theme==='dark'&&document.documentElement.dataset.density==='compact'"))
            load();check('preferences survive reload',pg.locator('#favorites a').first.inner_text()=='Budget analytique' and pg.locator('#theme').input_value()=='dark' and pg.locator('#density').input_value()=='compact')
            pg.locator('#favorites a').first.click();check('favorite destination',pg.evaluate('window.chosen')=='/workspace/'+wid+'/analytic-budget');load();check('recent recorded',pg.locator('#recent a').first.inner_text()=='Budget analytique')
            pg.locator('#clearRecent').click();check('recent cleared',pg.locator('#recent a').count()==0)
            pg.locator('#favorites').get_by_role('button',name='Retirer des favoris : Poste comptable',exact=True).click();check('favorite removed',pg.locator('#favorites a').count()==1)
            pg.set_viewport_size({'width':390,'height':844});check('dark mobile fit',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
            key='diavifin.workbench.v1.'+e.get(api).json()['preference_scope'];stored=json.loads(pg.evaluate('k=>localStorage.getItem(k)',key));check('local preference only',set(stored)=={'v','theme','density','profile','favorites','recent'} and stored['favorites']==['analytic-budget'])
            who[0]=v;load();check('viewer namespace isolated',pg.locator('#favorites a').count()==0 and pg.locator('#theme').input_value()=='system');pg.locator('#mode').select_option('write');check('viewer no draft links',pg.locator('#forms a').count()==0)
            who[0]=e;load();check('editor preferences retained',pg.locator('#favorites a').count()==1 and pg.locator('#theme').input_value()=='dark')
            pg.evaluate('(k)=>localStorage.setItem(k,JSON.stringify({v:1,theme:"bad",density:"compact",profile:"bad",favorites:["https://example.com","analytic-budget","analytic-budget"],recent:["../../admin"]}))',key);load();check('invalid local data sanitized',pg.locator('#favorites a').count()==1 and pg.locator('#theme').input_value()=='system' and pg.locator('#recent a').count()==0)
            pg.locator('#reset').click();check('reset preferences',pg.locator('#favorites a').count()==0 and pg.locator('#density').input_value()=='comfort')
            pg.locator('#scope').click();pg.keyboard.press('/');check('search shortcut',pg.locator('#search').evaluate('(x)=>x===document.activeElement'))
            grant(a,adm,ids['editor']);pg.locator('#reload').click();pg.wait_for_function("document.getElementById('message').textContent.includes('Consultation filtrée')");check('revoked read clears UI',pg.locator('#content').is_hidden() and pg.locator('#windows .tile').count()==0 and not pg.locator('#scope').inner_text())
            load('/collaboration',False);pg.wait_for_selector('#spaces article');check('filtered user no launcher',pg.locator('a[href="'+page+'"]').count()==0)
            check('no browser errors',not errors);browser.close()
        print(f'PASS RC04.5 Chromium: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

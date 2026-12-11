"""Chromium renders actual HTML from FastAPI TestClient with local test transport."""
import sys,tempfile,shutil,json,re
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_accounting_center_rc041 import fixture
from tests.test_business_integration_rc7 import grant


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,base,four=fixture(td);a,e,v=[clients[n] for n in ('admin','editor','viewer')];who=[e]
    root='/workspace/'+wid;origin='http://diavifin.test';calls=[];errors=[];checks=[]
    def check(name,ok):assert ok,name;checks.append(name)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1440,'height':900});pg.set_default_timeout(12000);pg.on('pageerror',lambda err:errors.append(str(err)));pg.on('dialog',lambda d:d.accept())
        def bridge(path,method,headers,body):
            calls.append((method,path));res=who[0].request(method,path,headers=headers,content=body);return {'status':res.status_code,'text':res.text,'type':res.headers.get('content-type','application/json')}
        pg.expose_function('recipeTransport',bridge)
        inject="<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||'GET',opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':r.type}})};document.addEventListener('click',e=>{const a=e.target.closest('a');if(a){e.preventDefault();window.chosen=a.getAttribute('href')}});</script>"
        def load(path):
            res=who[0].get(path);res.raise_for_status();html=res.text.replace('<head>','<head>'+inject,1)
            if '/accounting-center' in path or '/form-center' in path:
                html,n=re.subn(r"wid=location\.pathname\.match\([^\n]+?\)\?\.\[1\]",'wid='+json.dumps(wid),html,count=1);assert n==1
            if '/accounting-ledger' in path:
                html,n=re.subn(r"match=location\.pathname\.match\([^\n]*?\),demo=!match",'match='+json.dumps(['',wid])+',demo=!match',html,count=1);assert n==1
            html=html.replace('new URLSearchParams(location.search)','new URLSearchParams('+json.dumps(urlsplit(path).query)+')')
            pg.goto('about:blank');pg.set_content(html)
        def follow(selector):
            pg.locator(selector).click();path=pg.evaluate('window.chosen');assert path;load(path);return path
        load('/collaboration');chosen=follow('a[href="'+root+'/accounting-center"]');pg.wait_for_selector('#metrics:has-text("Approuvées")')
        check('navigation from collaboration',chosen==root+'/accounting-center');check('real API data',pg.locator('#metrics').inner_text().count('100,2500')==2);check('balance scope', 'non certifié' in pg.locator('#balanceStatus').inner_text());check('13 destinations',pg.locator('#windows a').count()==13);check('auxiliary window',pg.locator('#windows a:has-text("Grand livre et balance auxiliaires")').count()==1);check('desktop no overflow',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        pg.locator('#year').select_option('fy-prev');pg.wait_for_selector('#balanceStatus:has-text("Aucune écriture")');check('closed period shown','Fermée' in pg.locator('#periods').inner_text());check('selected year link','year_id=fy-prev' in pg.locator('#windows a:has-text("Balance générale")').get_attribute('href'))
        follow('#windows a:has-text("Balance générale")');pg.wait_for_selector('#body:has-text("Aucune opération")');check('correct year in ledger',pg.locator('#year').input_value()=='fy-prev' and 'Balance générale' in pg.locator('#registerTitle').inner_text())
        follow('#accountingCenterLink');pg.wait_for_selector('#balanceStatus:has-text("Aucune écriture")');check('return preserves year',pg.locator('#year').input_value()=='fy-prev')
        pg.locator('#year').select_option('fy');pg.wait_for_selector('#balanceStatus:has-text("non certifié")');follow('#windows a:has-text("Journal et workflow")');pg.wait_for_selector('#body:has-text("TEST-004")');check('journal shows draft',pg.get_by_role('button',name='Soumettre',exact=True).count()==1)
        pg.get_by_role('button',name='Soumettre',exact=True).click();pg.wait_for_selector('#message:has-text("Écriture mise à jour")');pg.wait_for_function("document.querySelectorAll('#body .pill.submitted').length===2");follow('#accountingCenterLink');pg.wait_for_selector('#metrics:has-text("Approuvées")');check('submission reflected in center',pg.locator('#metrics .metric').nth(0).locator('b').inner_text()=='0' and pg.locator('#metrics .metric').nth(1).locator('b').inner_text()=='2')
        pg.set_viewport_size({'width':390,'height':844});check('mobile no overflow',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'));pg.emulate_media(color_scheme='dark');check('dark mobile no overflow',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        follow('#forms');pg.wait_for_selector('#forms button');check('form center crosslink',pg.locator('#accountingCenter').get_attribute('href')==root+'/accounting-center')
        who[0]=v;load(root+'/accounting-center');pg.wait_for_selector('#metrics:has-text("Approuvées")');check('viewer cockpit','viewer' in pg.locator('#scope').inner_text());follow('#windows a:has-text("Journal et workflow")');pg.wait_for_selector('#body:has-text("TEST-004")');check('viewer no transitions',pg.get_by_role('button',name='Contrôler',exact=True).count()==0 and pg.get_by_role('button',name='Retourner',exact=True).count()==0)
        who[0]=e;load(root+'/accounting-center');pg.wait_for_selector('#metrics:has-text("Approuvées")');grant(a,adm,ids['editor']);pg.locator('#reload').click();pg.wait_for_selector('#message:has-text("403")');check('revocation clears old data',pg.locator('#content').is_hidden() and pg.locator('#metrics').inner_text()=='');check('no JS errors',not errors)
        browser.close()
    print(f'PASS RC04.1 Chromium: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

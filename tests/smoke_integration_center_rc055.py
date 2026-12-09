"""Chromium using local TestClient transport; no network or real user data."""
import sys,tempfile,shutil,json,re
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_unified_projection_rc312 import setup
from tests.test_analytic_budget_rc321e import fixture
from tests.test_finance_center_rc044 import setup as finance_fixture
from tests.test_business_integration_rc7 import grant,H
from backend import collaboration as c


def main():
 checks=[];errors=[]
 def ck(n,b):assert b,n;checks.append(n)
 with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1360,'height':920});pg.set_default_timeout(10000);pg.on('pageerror',lambda e:errors.append(str(e)))
    current=[None]
    def bridge(path):
        r=current[0].get(path);return {'status':r.status_code,'text':r.text}
    pg.expose_function('recipeTransport',bridge)
    def load(wid,client):
        current[0]=client;r=client.get('/workspace/'+wid+'/integration-center');r.raise_for_status();html=r.text
        inject="<script>window.fetch=async (u)=>{const r=await window.recipeTransport(String(u));return new Response(r.text,{status:r.status,headers:{'content-type':'application/json'}})};</script>"
        html=html.replace('<head>','<head>'+inject,1);html,n=re.subn(r"wid=location\.pathname\.match\([^\n]+?\)\?\.\[1\]",'wid='+json.dumps(wid),html,count=1);assert n==1
        pg.goto('about:blank');pg.set_content(html);pg.wait_for_selector('#content:not([hidden])')
    def calc():pg.locator('#calculate').click();pg.wait_for_selector('#results:not([hidden])')
    with tempfile.TemporaryDirectory() as td:
        a,e,o,wid,url,_=setup(td,analytic=True);q,*_=fixture(a,e,url);load(wid,e)
        ck('explicit review',pg.locator('#results').is_hidden() and pg.locator('#calculate').is_disabled());ck('ten destinations',pg.locator('#windows a').count()==10);ck('blockers visible','Neon' in pg.locator('#blockers').inner_text());pg.locator('#year').select_option('fy');ck('year forwarded',pg.locator('#windows a[href*="accounting-center"]').get_attribute('href').endswith('year_id=fy'));ck('cutoff forwarded',pg.locator('#windows a[href*="commercial-center"]').get_attribute('href').endswith('as_of=2026-12-31'));ck('trace cutoff forwarded',pg.locator('#windows a[href*="cycle-trace"]').get_attribute('href').endswith('as_of=2026-12-31'));pg.locator('#scenario').select_option('budget26');ck('paired selection',pg.locator('#calculate').is_disabled());pg.locator('#period').select_option('period');pg.locator('#scope').select_option('working');calc();ck('budget values','-20,0000' in pg.locator('#budget').inner_text());ck('trace and register summaries',pg.locator('#issues').inner_text()!='' and pg.locator('#registers .metric').count()==6);ck('budget context forwarded','budget_scope=working' in pg.locator('#windows a[href*="analytic-budget"]').get_attribute('href'));ck('financial not assumed','Aucun reçu' in pg.locator('#financeNote').inner_text());ck('desktop fit',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'));pg.locator('#period').select_option('march');ck('change clears results',pg.locator('#results').is_hidden() and pg.locator('#budget').inner_text()=='');calc();ck('period result','20,0000' in pg.locator('#budget').inner_text());pg.set_viewport_size({'width':390,'height':844});pg.emulate_media(color_scheme='dark');ck('dark mobile fit',pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'));ck('dark palette',pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()")!='');# Modify a managed journal entry through the actual API to invalidate revision.
        s=a.get(url).json();next(r for r in s['state']['rows']['planning.budget_line'] if r['id']=='ba')['values']['amount']='151';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();assert a.get(url).json()['revision']>s['revision'];pg.locator('#calculate').click();pg.wait_for_function("document.getElementById('message').textContent.includes('409')");ck('stale clears view',pg.locator('#content').is_hidden() and pg.locator('#metrics').inner_text()=='');pg.locator('#reload').click();pg.wait_for_selector('#content:not([hidden])');ck('reload new revision',str(a.get(url).json()['revision']) in pg.locator('#context').inner_text())
    c._engine.dispose();c._engine=None
    with tempfile.TemporaryDirectory() as td:
        ids,cl,wid,url,adm,cur,prior,rev=finance_fixture(td);a,e,v=[cl[k] for k in ('admin','editor','viewer')];load(wid,v);pg.locator('#year').select_option('fy');ck('annual receipt filter',pg.locator('#receipt option').count()==2);pg.locator('#receipt').select_option(cur);calc();ck('financial output','1000,0000' in pg.locator('#finance').inner_text());ck('source only rows',pg.locator('#bridge tr').count()==4 and pg.locator('#bridge').inner_text().count('Source seule')==4);ck('receipt context forwarded','receipt_id='+cur in pg.locator('#windows a[href*="financial-analysis"]').get_attribute('href'));load(wid,e);pg.locator('#year').select_option('fy');calc();grant(a,adm,ids['editor']);pg.locator('#calculate').click();pg.wait_for_function("document.getElementById('message').textContent.includes('403')");ck('revoked permission clears view',pg.locator('#content').is_hidden() and pg.locator('#registers').inner_text()=='');ck('no browser errors',not errors)
    browser.close()
 print('PASS RC05.5 Chromium:',len(checks),'checks; '+', '.join(checks))
if __name__=='__main__':main()

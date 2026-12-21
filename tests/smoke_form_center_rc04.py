"""Chromium navigation and saved pilot draft using FastAPI test transport."""
import sys,tempfile,shutil,json,re
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_business_integration_rc7 import setup,H,grant
from tests.test_records import row

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,state=setup(td);a,e,v=[cl[x] for x in ('admin','editor','viewer')]
    current=a.get(url).json();state=current['state'];state['rows']['core.project']=[row('proj',{'code':'P1','name':'Projet fictif','budget':'1000.0001','source_type':'manual'},'co')];a.put(url,headers=H,json={'revision':current['revision'],'state':state}).raise_for_status()
    page='/workspace/'+wid+'/form-center';checks=[];errors=[];calls=[];who=[e]
    def check(name,val):
        assert val,name
        checks.append(name)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1366,'height':900});pg.set_default_timeout(12000);pg.on('pageerror',lambda error:errors.append(str(error)));pg.on('dialog',lambda dialog:dialog.accept())
        def bridge(path,method,headers,body):
            calls.append((method,path));r=who[0].request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
        pg.expose_function('recipeTransport',bridge)
        inject="<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||'GET',opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':r.type}})};document.addEventListener('click',e=>{const a=e.target.closest('a');if(a){e.preventDefault();window.chosen=a.getAttribute('href')}});</script>"
        def load(path):
            r=who[0].get(path);html=r.text
            if r.status_code==200:
                html=html.replace('<head>','<head>'+inject,1)
                if '/form-center' in path:
                    html,n=re.subn(r"wid=location\.pathname\.match\([^\n]+?\)\?\.\[1\]",'wid='+json.dumps(wid),html,count=1);assert n==1
                if '/remote-grid' in path:
                    html,n=re.subn(r"match=location\.pathname\.match\([^\n]+?\), wid=match\?\.\[1\]",'match='+json.dumps([None,wid])+', wid=match?.[1]',html,count=1);assert n==1
                    html=html.replace('new URLSearchParams(location.search)','new URLSearchParams('+json.dumps(urlsplit(path).query)+')')
            # Fresh document for each navigation, no live network.
            pg.goto('about:blank');pg.set_content(html)
        load('/collaboration');pg.locator('a[href="'+page+'"]').click();assert pg.evaluate('window.chosen')==page;load(page);pg.wait_for_selector('#forms button[data-code="core.project"]')
        check('catalogue from collaboration',pg.locator('#forms button').count()==115)
        pg.locator('#mode').select_option('filled')
        check('populated only',pg.locator('#forms button').count()==12)
        pg.locator('#forms button[data-code="core.project"]').click()
        check('persisted project', '1 ligne(s) active(s)' in pg.locator('#detail .activity').inner_text())
        pg.locator('#mode').select_option('empty')
        check('empty only',pg.locator('#forms button').count()==103 and not pg.locator('#forms button[data-code="core.project"]').count())
        pg.locator('#mode').select_option('pending')
        check('no submissions',not pg.locator('#forms button').count())
        pg.locator('#mode').select_option('missing');check('historical metadata filter label','Écarts SQL historiques' in pg.locator('#mode').inner_text())
        pg.locator('#forms button[data-code="local.group"]').click();check('historical metadata not live diagnosis','état actuel de la base non vérifié' in pg.locator('#detail').inner_text())
        pg.locator('#mode').select_option('all')
        check('desktop fits',pg.evaluate('document.documentElement.scrollWidth <= innerWidth+1'))
        pg.locator('#search').fill('projets et activités');check('accent-insensitive search',pg.locator('#forms button').count()==1)
        pg.locator('#forms button[data-code="core.project"]').click();check('field table and permissions',pg.locator('#detail').inner_text().find('budget')>=0 and 'Brouillons' in pg.locator('#detail').inner_text())
        pg.locator('#detail a.primary').click();load(pg.evaluate('window.chosen'));pg.wait_for_selector('input[data-row="proj"][data-field="budget"]');check('exact deep link',pg.locator('#form').input_value()=='core.project')
        pg.locator('input[data-row="proj"][data-field="budget"]').fill('1250,25');pg.locator('#save').click();pg.wait_for_selector('#message:has-text("ligne(s) enregistrée(s)")');check('pilot write from linked window',a.get(url).json()['state']['rows']['core.project'][0]['values']['budget']=='1250.25')
        load(page);pg.wait_for_selector('#forms button');pg.locator('#mode').select_option('write');check('six editable forms',pg.locator('#forms button').count()==6)
        pg.locator('#mode').select_option('all');pg.locator('#search').fill('hypothèses paramétrées');pg.wait_for_selector('#forms button[data-code="planning.assumption"]');check('fpa specialized link',pg.locator('#detail a[href$="/fpa-review"]').count()==1)
        pg.locator('#search').fill('planning.scenario');pg.wait_for_selector('#forms button[data-code="planning.scenario"]');check('scenario primary preserved',pg.locator('#detail a[href$="/fpa-review"]').count()==1)
        check('budget scenario navigation',all(pg.locator('#detail a[href="/workspace/'+wid+'/'+path+'"]').count()==1 for path in ('budget-workbench','budget-builder','budget-approval','budget-dashboard')))
        pg.locator('#search').fill('planning.budget_line');pg.wait_for_selector('#forms button[data-code="planning.budget_line"]');check('line primary preserved',pg.locator('#detail a[href$="/analytic-budget"]').count()==1)
        check('budget line navigation',all(pg.locator('#detail a[href="/workspace/'+wid+'/'+path+'"]').count()==1 for path in ('budget-builder','budget-approval','budget-dashboard','budget-commitments')))
        pg.locator('#mode').select_option('special');pg.locator('#search').fill('operations.contract');pg.locator('#forms button[data-code="operations.contract"]').click()
        check('related-only form in specialized filter',all(pg.locator('#detail a[href="/workspace/'+wid+'/'+path+'"]').count()==1 for path in ('management-center','budget-commitments')))
        pg.locator('#search').fill('operations.party');pg.locator('#forms button[data-code="operations.party"]').click()
        check('third party paths',all(pg.locator('#detail a[href="/workspace/'+wid+'/'+path+'"]').count()==1 for path in ('party-account-links','auxiliary-ledger','commercial-center')))
        pg.locator('#search').fill('sector.project_progress');pg.locator('#forms button[data-code="sector.project_progress"]').click()
        check('progress links',pg.locator('#detail a[href$="/budget-commitments"]').count()==1)
        pg.locator('#search').fill('tax.tax_payment');pg.locator('#forms button[data-code="tax.tax_payment"]').click()
        check('tax payment routes',all(pg.locator('#detail a[href="/workspace/'+wid+'/'+path+'"]').count()==1 for path in ('tax-calendar','fiscal-risk')))
        pg.locator('#search').fill('accounting.statement_snapshot');pg.locator('#forms button[data-code="accounting.statement_snapshot"]').click()
        check('financial statement routes',all(pg.locator('#detail a[href="/workspace/'+wid+'/'+path+'"]').count()==1 for path in ('finance-center','financial-diagnostic','financial-scoring')))
        pg.locator('#search').fill('reporting.report_snapshot');pg.locator('#forms button[data-code="reporting.report_snapshot"]').click()
        check('report trace route',pg.locator('#detail a[href$="/financial-automation"]').count()==1)
        pg.locator('#search').fill('legal.litigation');pg.locator('#forms button[data-code="legal.litigation"]').click()
        check('legal cockpit link',pg.locator('#detail a[href$="/governance-center"]').count()==1)
        pg.locator('#search').fill('risk.control_test');pg.locator('#forms button[data-code="risk.control_test"]').click()
        check('risk cockpit link',pg.locator('#detail a[href$="/governance-center"]').count()==1)
        pg.locator('#search').fill('operations.stock_movement');pg.locator('#forms button[data-code="operations.stock_movement"]').click()
        check('stock cockpit link',pg.locator('#detail a[href$="/operations-center"]').count()==1)
        pg.locator('#search').fill('treasury.debt_schedule');pg.locator('#forms button[data-code="treasury.debt_schedule"]').click()
        check('financing cockpit link',pg.locator('#detail a[href$="/operations-center"]').count()==1)
        pg.locator('#search').fill('reporting.kpi_result');pg.locator('#forms button[data-code="reporting.kpi_result"]').click()
        check('KPI cockpit link',pg.locator('#detail a[href$="/reporting-center"]').count()==1)
        pg.locator('#search').fill('local.group_elimination');pg.locator('#forms button[data-code="local.group_elimination"]').click()
        check('consolidation cockpit link',pg.locator('#detail a[href$="/reporting-center"]').count()==1)
        pg.locator('#search').fill('operations.hr_metric');pg.locator('#forms button[data-code="operations.hr_metric"]').click()
        check('data quality cockpit link',pg.locator('#detail a[href$="/analysis-data-center"]').count()==1)
        pg.locator('#search').fill('');pg.locator('#mode').select_option('registry')
        check('six reference registers',pg.locator('#forms button').count()==6)
        pg.locator('#forms button[data-code="reference.exchange_rate"]').click()
        check('reference register opens directly','form=reference.exchange_rate' in pg.locator('#detail a.primary').get_attribute('href') and 'year=' not in pg.locator('#detail a.primary').get_attribute('href'))
        check('reference register explanation','Référentiel transversal des taux' in pg.locator('#detail').inner_text())
        pg.locator('#mode').select_option('all');pg.locator('#search').fill('balance - ouverture');pg.wait_for_selector('#forms button[data-code="accounting.balance_line"]');check('year in query','year=fy' in pg.locator('#detail a.primary').get_attribute('href'))
        pg.set_viewport_size({'width':390,'height':844});check('mobile fits',pg.evaluate('document.documentElement.scrollWidth <= innerWidth+1'));pg.emulate_media(color_scheme='dark');check('dark mobile fits',pg.evaluate('document.documentElement.scrollWidth <= innerWidth+1'))
        pg.locator('#qualityTitle').click()
        pg.locator('#qualityRun').click()
        pg.wait_for_selector('#qualityExcel:visible')
        for lang,word in [('fr','formulaires'),('en','forms'),('ar','نماذج')]:
            pg.locator('#qualityLang').select_option(lang)
            status=pg.locator('#qualityStatus').inner_text()
            check('review '+lang,'115 '+word in status and pg.locator('#quality').get_attribute('dir')==('rtl' if lang=='ar' else 'ltr'))
            check('review mobile '+lang,pg.evaluate('document.documentElement.scrollWidth <= innerWidth+1'))
        pg.locator('#reload').click()
        pg.wait_for_selector('#qualityExcel',state='hidden')
        who[0]=v;load(page);pg.wait_for_selector('#forms button');pg.locator('#mode').select_option('write');check('viewer no draft actions',pg.locator('#forms button').count()==0)
        who[0]=e;grant(a,adm,ids['editor']);load(page);check('filtered denied page','Consultation filtrée' in pg.locator('body').inner_text())
        check('no page errors',not errors);browser.close()
    print(f'PASS RC04 Chromium: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

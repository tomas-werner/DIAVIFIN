"""V5.1 data quality browser smoke on the shared cockpit."""
import sys,tempfile,shutil,json,re
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tests.test_business_integration_rc7 import setup,grant


def main():
    with tempfile.TemporaryDirectory() as td:
        _,ids,cl,wid,url,adm,_=setup(td);a,e=cl['admin'],cl['editor']
        page='/workspace/'+wid+'/analysis-data-center'
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
            pg=browser.new_page(viewport={'width':1366,'height':900})
            pg.set_default_timeout(12000);errors=[];pg.on('pageerror',lambda error:errors.append(str(error)))
            def bridge(path):
                response=e.get(path)
                return {'status':response.status_code,'text':response.text}
            pg.expose_function('recipeTransport',bridge)
            html=e.get(page).text
            html,n=re.subn(r"wid=location\.pathname\.match\([^\n]+?\)\?\.\[1\]",'wid='+json.dumps(wid),html,count=1)
            assert n==1
            marker="const isAnalysisData=location.pathname.split('/')[3]==='analysis-data-center';"
            assert html.count(marker)==1
            html=html.replace(marker,'const isAnalysisData=true;',1)
            inject="<script>window.fetch=async(path)=>{const r=await window.recipeTransport(path);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>"
            pg.set_content(html.replace('<head>','<head>'+inject,1))
            pg.wait_for_selector('#content:visible')
            assert pg.locator('#groups article').count()==9
            assert 'year=fy' in pg.locator('article[data-form="tax.vat_detail"] a').get_attribute('href')
            assert 'year=' not in pg.locator('article[data-form="core.establishment"] a').get_attribute('href')
            assert 'liens attendus' in pg.locator('article[data-form="accounting.adjustment"]').inner_text()
            assert pg.locator('#heading').inner_text()=='Qualité des données métier'
            assert pg.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
            pg.set_viewport_size({'width':390,'height':844});pg.emulate_media(color_scheme='dark')
            assert pg.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
            grant(a,adm,ids['editor']);pg.locator('#reload').click()
            pg.wait_for_function("document.getElementById('message').textContent.includes('Consultation filtrée')")
            assert pg.locator('#content').is_hidden() and pg.locator('#groups article').count()==0 and not errors
            browser.close()
    print('PASS V5.1 data quality cockpit: browser, reference counts and revoked read clearance')


if __name__=='__main__':main()

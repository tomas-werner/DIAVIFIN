"""Chromium with actual API transport; no remote hosting claim."""
import json, re, shutil, sys, tempfile
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from backend import collaboration as c
from tests.test_operational_bi_v4rc8 import populate


def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,clients,wid,url,adm=populate(td);client=clients['editor'];root='/workspace/'+wid
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
            errors=[]
            def request(path,method,headers,body):
                r=client.request(method,path,headers=headers,content=body)
                return {'status':r.status_code,'text':r.text}
            bridge='''<script>window.fetch=async(path,options={})=>{let r=await window.testTransport(path,options.method||'GET',options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{'Content-Type':'application/json'}})};</script>'''
            def open_page(path,width=1280):
                page=browser.new_page(viewport={'width':width,'height':920});page.set_default_timeout(12000)
                page.on('pageerror',lambda e:errors.append(str(e)));page.expose_function('testTransport',request)
                html=client.get(path).raise_for_status().text
                if urlsplit(path).path.endswith('/import-center'):
                    html=html.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid)).replace('<script>',bridge+'<script>',1)
                else:
                    html,n=re.subn(r"const sharedPath=location\.pathname\.match\([^\n]+\);",'const sharedPath='+json.dumps([root,wid])+';',html,count=1);assert n==1
                    html=html.replace('const params=new URLSearchParams(location.search),form=', 'const params=new URLSearchParams('+json.dumps(urlsplit(path).query)+'),form=',1).replace("<script>'use strict';",bridge+"<script>'use strict';",1)
                page.set_content(html);return page
            page=open_page(root+'/import-center')
            page.wait_for_selector('#followupData:not([hidden])');assert page.locator('#followupForms tr').count()==115
            assert '115' in page.locator('#followupSummary').inner_text() and '33' in page.locator('#followupSummary').inner_text()
            page.locator('#formScope').select_option('populated');assert page.locator('#followupForms tr').count()==19
            page.locator('#formScope').select_option('preserve_only');assert page.locator('#followupForms tr').count()==9
            page.locator('#formScope').select_option('all');page.locator('#formSearch').fill('accounting.balance_line');assert page.locator('#followupForms tr').count()==1
            link=page.locator('#followupForms a').get_attribute('href');assert 'accounting.balance_line' in link
            # New direct navigation outside the former eleven-form allowlist.
            page.close();page=open_page(link);page.wait_for_selector('#sharedbar');page.wait_for_selector('#main:has-text("Sage")')
            page.close();page=open_page(root+'/import-center',390);page.wait_for_selector('#followupData:not([hidden])');assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
            # Refuse stale display on report load failure.
            page.evaluate("window.fetch=async()=>new Response(JSON.stringify({detail:'test indisponible'}),{status:409,headers:{'Content-Type':'application/json'}})")
            page.locator('#refreshFollowup').click();page.wait_for_selector('#followupMessage:has-text("test indisponible")');assert page.locator('#followupData').is_hidden() and page.locator('#exportFollowup').is_disabled()
            assert not errors,errors
            browser.close()
        c._engine.dispose();c._engine=None
    print('PASS RC16 Chromium: 115 form rows, filters, new direct balance form link, mobile layout and stale report suppression.')

if __name__=='__main__':main()

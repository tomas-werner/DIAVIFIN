"""Synthetic Chromium UI via real FastAPI TestClient transport."""
import json,sys,tempfile,shutil,csv
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_cycle_rc16 import fixture
from tests.test_business_integration_rc7 import H
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,transition=fixture(td);e,a=cl['editor'],cl['admin']
    def revision():return a.get(url).json()['revision']
    def post(t,suffix,b):
        r=t.post(url+suffix,headers=H,json=b);r.raise_for_status();return r.json()
    m=post(a,'/statement-builder/mapping',dict(revision=revision(),snapshot_id='bal',assignments=[{'account_id':'cash','bucket':'CASH_A'},{'account_id':'sales','bucket':'PROD_SALES'}]))
    p=dict(revision=revision(),snapshot_id='bal',mapping_version=m['mapping_version'],confirm_complete=True,confirm_preclosing=True);preview=post(e,'/statement-builder/preview',p);generated=post(e,'/statement-builder/commit',{**p,'preview_id':preview['preview_id']})
    rid=post(e,'/financial-reports',dict(revision=revision(),selections=[{'snapshot_id':generated['snapshot_id'],'mapping':{}}],currency='MAD',config={'metrics':['SALES'],'custom':[]},title='Rapport fictif RC17',notes='Analyse provisoire',anchor_year='fy'))['report_id']
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);pg=browser.new_page(viewport={'width':1500,'height':1000},accept_downloads=True);errors=[];pg.on('pageerror',lambda err:errors.append(str(err)));pg.set_default_timeout(12000)
        def bridge(path,method,headers,body):
            r=e.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
        pg.expose_function('recipeTransport',bridge)
        inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
        html=e.get('/workspace/'+wid+'/financial-automation').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#result',state='visible');pg.wait_for_selector('#depRows:has-text("À jour")');pg.locator('#cutoff').fill('2026-03-20');pg.locator('#refresh').click();pg.wait_for_selector('#company:has-text("2026-03-20")');assert '1700.0000 MAD' in pg.locator('#groups').inner_text();assert '2026-06-19' in pg.locator('#horizon').inner_text();assert '600.0000' in pg.locator('#details').inner_text();pg.screenshot(path=str(ROOT/'docs'/'rc17_calendar.png'),full_page=False)
        with pg.expect_download() as download:pg.locator('#export').click()
        downloaded=download.value;downloaded.save_as(str(Path(td)/'weeks.csv'))
        rows=list(csv.DictReader((Path(td)/'weeks.csv').open(encoding='utf-8-sig'),delimiter=';'));assert len(rows)==26 and {r['currency'] for r in rows}=={'MAD'} and next(r for r in rows if r['direction']=='sale' and r['week']=='2')['contractual_amount']=='600.0000'
        d=post(e,'/business-cycle/allocations',dict(revision=revision(),kind='payment',invoice_id='inv-a',source_id='pay-a',due_id='due1',year_id='fy',allocated_on='2026-02-20',amount='400'));pg.locator('#refresh').click();pg.wait_for_selector('#message:has-text("Sources modifiées")');assert '1700.0000 MAD' in pg.locator('#groups').inner_text()
        for client,stage in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:transition(client,stage,{d['id']})
        pg.locator('#refresh').click();pg.wait_for_selector('#groups:has-text("1300.0000 MAD")');assert '700.0000 MAD' in pg.locator('#groups').inner_text();pg.locator('#groups').screenshot(path=str(ROOT/'docs'/'rc17_calendar_detail.png'))
        cur=a.get(url).json();state=cur['state'];state['rows']['accounting.mapping_rule'][0]['values']['valid_until']='2026-06-30';a.put(url,headers=H,json={'revision':cur['revision'],'state':state}).raise_for_status();pg.locator('#depRefresh').click();pg.wait_for_selector('#depRows:has-text("Obsolète")');assert pg.locator('#depRows').get_by_text('Obsolète',exact=True).count()==2;pg.locator('#depRows').scroll_into_view_if_needed();pg.screenshot(path=str(ROOT/'docs'/'rc17_dependencies.png'),full_page=False)
        pg.set_viewport_size({'width':390,'height':844});pg.locator('header').scroll_into_view_if_needed();assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');pg.screenshot(path=str(ROOT/'docs'/'rc17_mobile.png'));assert not errors,errors;browser.close()
    print('PASS RC17 Chromium: calendar, CSV download, refresh after allocation, dependency propagation and mobile width.')

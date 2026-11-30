"""RC9 browser test with fictitious data. Local UI + shared configuration on real API via intercepted transport."""
import os,sys,tempfile,shutil,json
from pathlib import Path
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from tests.test_records import row
root=Path(__file__).resolve().parent.parent
H={'X-DIAVIFIN-Request':'workspace'};PW='Synthetic-only-1!';BASE='/api/collab'
with tempfile.TemporaryDirectory() as td,sync_playwright() as pw:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'rc9.sqlite3')
    aid=c.create_account('rc9-browser','Contrôleur de recette',PW,True)
    eid=c.create_account('rc9-editor','Collaborateur de recette',PW)
    a,e=TestClient(app),TestClient(app)
    for cli,name in ((a,'rc9-browser'),(e,'rc9-editor')):cli.post(BASE+'/login',headers=H,json={'login':name,'password':PW}).raise_for_status()
    wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'Société de recette UX'}).json()['id'];u=BASE+'/workspaces/'+wid
    a.put(BASE+'/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':eid,'role':'editor'}).raise_for_status()
    s=c.empty_state();s['rows']={'core.company':[row('co',dict(code='TEST',legal_name='Société fictive UX',currency_code='MAD'))],'core.fiscal_year':[row('fy',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),'co','')]}
    a.put(u,headers=H,json={'revision':0,'state':s}).raise_for_status()
    b=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
    ctx=b.new_context(viewport={'width':1440,'height':950});errors=[]
    # Browser navigation is blocked by sandbox policy. Use the same in-process
    # bridge as the prior releases. A synthetic Storage object tests preference
    # serialization/restoration; real browser-origin persistence remains a site test.
    current=[a];storage={}
    def open_page():
        pg=ctx.new_page();pg.on('pageerror',lambda err:errors.append(str(err)));pg.on('dialog',lambda d:d.accept());pg.set_default_timeout(10000)
        def request(path,method,headers,body):
            res=current[0].request(method,path,headers=headers,content=body)
            return {'status':res.status_code,'text':res.text}
        pg.expose_function('testTransport',request)
        bridge='<script>window.testStorage='+json.dumps(storage)+';Object.defineProperty(window,"localStorage",{value:{getItem:k=>window.testStorage[k]??null,setItem:(k,v)=>{window.testStorage[k]=String(v)},removeItem:k=>delete window.testStorage[k]}});window.fetch=async(path,options={})=>{let r=await window.testTransport(path,options.method||"GET",options.headers||{},options.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
        import re
        html=current[0].get('/workspace/'+wid).text
        html,n=re.subn(r"const sharedPath=location\.pathname\.match\([^\n]+\);",'const sharedPath='+json.dumps(['/workspace/'+wid,wid])+';',html,count=1);assert n==1
        html=html.replace("<script>'use strict';",bridge+"<script>'use strict';",1);assert bridge in html
        pg.set_content(html);pg.wait_for_selector('#sharedbar:has-text("Synchronisé")');return pg
    pg=open_page()
    def reload_page():
        global pg
        storage.update(pg.evaluate('window.testStorage'));pg.close();pg=open_page()
    def go(code):pg.locator(f'#side [data-id="{code}"]').click()
    def action(code,container='#dialog'):pg.locator(f'{container} [data-action="{code}"]').first.click()
    def save():pg.locator('#sharedSave').click();pg.wait_for_selector('#sharedbar .shared-ok')
    go('launchpad');pg.locator('#uxQuery').fill('banque');assert pg.locator('.ux-destination').count()>0
    pg.locator('#uxQuery').fill('Fiche société');assert pg.locator('.ux-destination').count()==1
    pg.locator('.ux-star').click();assert pg.locator('.ux-star').get_attribute('aria-pressed')=='true';pg.locator('#uxQuery').fill('');pg.locator('#uxOnlyFav').check();assert pg.locator('.ux-destination').count()==7
    pg.screenshot(path=str(root/'docs/ux_navigation.png'))
    go('settings');pg.locator('select[data-pref=theme]').select_option('dark');pg.locator('select[data-pref=nav]').select_option('page');assert 'dark' in (pg.locator('html').get_attribute('class') or '').split()
    assert not a.get(u).json()['state']['prefs'];reload_page();pg.wait_for_selector('#sharedbar .shared-ok');assert pg.evaluate("S.prefs.theme")=='dark';assert pg.evaluate("S.prefs.quickPages.includes('form:core.company')")
    go('settings');pg.locator('select[data-pref=theme]').select_option('light');pg.locator('select[data-pref=nav]').select_option('tabs')
    go('custom');action('newCustomForm','#main');pg.locator('#customName').fill('Suivi des justificatifs');pg.locator('#customSpec').fill('x_reference | Référence | text | oui\nx_amount | Montant | amount | non');action('uxPreview');assert pg.locator('#uxSpecPreview').get_by_text('x_reference').count()==1;pg.screenshot(path=str(root/'docs/ux_form_preview.png'));action('saveCustomForm');save()
    code=a.get(u).json()['state']['customForms'][0]['code'];assert code.startswith('local.form_')
    pg.locator('#main [data-action=uxRename][data-id="form:'+code+'"]').click();pg.locator('#uxLabel').fill('Suivi des justificatifs - révisé');action('uxRenameSave');save();assert a.get(u).json()['state']['customForms'][0]['label'].endswith('révisé')
    action('newModule','#main');pg.locator('#customName').fill('Contrôle des dossiers');pg.locator('.famcheck[value="16"]').check();action('saveModule');save()
    action('newField','#main');pg.locator('#fieldForm').select_option(code);pg.locator('#customSpec').fill('x_comment | Commentaire | textarea | oui');action('uxPreview');assert 'facultative' in pg.locator('#uxSpecPreview').inner_text();pg.locator('#customSpec').fill('x_comment | Commentaire | textarea | non');action('saveField');save();pg.screenshot(path=str(root/'docs/ux_builder.png'))
    pg.locator('#main [data-action=go][data-id="form:'+code+'"]').first.click();action('bulk','#main');pg.locator('#bulkText').fill('Pièce;Montant source\nP-01;125.50\nP-02;0');pg.locator('#bulkAliases').fill('Pièce | x_reference\nMontant source | x_reference');action('bulkCheck');assert 'même champ' in pg.locator('#bulkResult').inner_text()
    pg.locator('#bulkAliases').fill('Pièce | x_reference\nMontant source | x_amount');action('bulkCheck');assert '2 lignes valides' in pg.locator('#bulkResult').inner_text();assert 'x_amount' in pg.locator('#bulkResult').inner_text();pg.screenshot(path=str(root/'docs/ux_import.png'))
    pg.locator('#bulkAliases').fill('Pièce | x_reference');action('bulkApply');assert len(a.get(u).json()['state']['rows'].get(code,[]))==0;assert pg.evaluate('bulkPreview===null')
    pg.locator('#bulkAliases').fill('Pièce | x_reference\nMontant source | x_amount');action('bulkCheck');action('bulkApply');save();assert len(a.get(u).json()['state']['rows'][code])==2;assert a.get(u).json()['state']['rows'][code][1]['values']['x_amount']=='0'
    # User separation on same browser: preferences not inherited by another login.
    current[0]=e;reload_page();pg.wait_for_selector('#sharedbar .shared-ok');assert pg.evaluate("!uxFavorites().includes('form:core.company')");go('custom');assert not pg.locator('#main [data-action=uxRename]').count()
    pg.set_viewport_size({'width':390,'height':844});pg.keyboard.press('Control+k');pg.wait_for_selector('#uxQuery');pg.locator('#uxOnlyFav').check();pg.screenshot(path=str(root/'docs/ux_mobile.png'))
    assert not errors,errors
    print('PASS RC9 browser: search, favorites, preference serialization with synthetic Storage and account isolation, field preview, module/form create and rename, extension, import mapping rejection and preview invalidation, server save, mobile navigation.')
    b.close();c._engine.dispose();c._engine=None

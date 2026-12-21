"""Chromium and real FastAPI responses over the in-process recipe bridge."""
import sys,json,tempfile,shutil
from pathlib import Path
from datetime import datetime,timezone,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from playwright.sync_api import sync_playwright
from tests.test_business_integration_rc7 import setup,H
ROOT=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,_=setup(td);a,e=clients['admin'],clients['editor'];base=url+'/team';now=datetime.now(timezone.utc).date()
    for title,owner,due,priority in [('Contrôle des extraits bancaires','editor',now-timedelta(days=1),'high'),('Préparation du reporting financier','other',now+timedelta(days=2),'normal'),('Vérification des rubriques du CPC','editor',now+timedelta(days=3),'urgent')]:
        a.post(base,headers=H,json={'title':title,'mission':'Clôture mensuelle','description':'Travaux de recette sur données fictives.','assignee':ids[owner],'due_on':due.isoformat(),'priority':priority}).raise_for_status()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);errors=[]
        def page_for(client):
            pg=browser.new_page(viewport={'width':1440,'height':1000});pg.set_default_timeout(10000);pg.on('pageerror',lambda err:errors.append(str(err)))
            def bridge(path,method,headers,body):
                r=client.request(method,path,headers=headers,content=body);return {'status':r.status_code,'text':r.text}
            pg.expose_function('recipeTransport',bridge)
            inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
            html=client.get('/workspace/'+wid+'/team').text.replace("decodeURIComponent(location.pathname.split('/')[2])",json.dumps(wid));pg.set_content(html.replace('<script>',inject+'<script>',1));pg.wait_for_selector('#content',state='visible');return pg
        manager=page_for(a);assert manager.locator('#rows tr').count()==3;manager.locator('#title').fill('Revue des pièces justificatives');manager.locator('#mission').fill('Clôture mensuelle');manager.locator('#assignee').select_option(ids['editor']);manager.locator('#due').fill((now+timedelta(days=5)).isoformat());manager.locator('#priority').select_option('high');manager.locator('#newDesc').fill('Contrôler les références des documents.');manager.locator('#createForm button').click();manager.wait_for_selector('#message:has-text("Tâche affectée")');assert manager.locator('#rows tr').count()==4;manager.screenshot(path=str(ROOT/'docs'/'team_management.png'),full_page=True)
        employee=page_for(e);assert employee.locator('#createPanel').is_hidden();employee.locator('[data-view="mine"]').click();employee.wait_for_selector('#pageCount:has-text("/ 3")');employee.locator('tr:has-text("Contrôle des extraits bancaires") button').click();employee.locator('#action').select_option('start');employee.locator('#actionForm button').click();employee.wait_for_selector('#message:has-text("Action enregistrée")');employee.locator('#action').select_option('log');employee.locator('#minutes').fill('75');employee.locator('#note').fill('Vérification des soldes et références.');employee.locator('#actionForm button').click();employee.wait_for_selector('#taskMeta:has-text("75 min")');employee.locator('#action').select_option('submit');employee.locator('#note').fill('Contrôle terminé, disponible pour revue.');employee.locator('#actionForm button').click();employee.wait_for_selector('#taskMeta:has-text("À contrôler")');employee.screenshot(path=str(ROOT/'docs'/'team_workspace.png'),full_page=True)
        manager.locator('[data-view="review"]').click();manager.wait_for_selector('#rows tr:has-text("Contrôle des extraits bancaires")');manager.locator('#rows tr:has-text("Contrôle des extraits bancaires") button').click();manager.wait_for_selector('#history li');manager.screenshot(path=str(ROOT/'docs'/'team_review.png'),full_page=True);manager.locator('#action').select_option('approve');manager.locator('#actionForm button').click();manager.wait_for_selector('#message:has-text("Action enregistrée")');manager.locator('[data-view="all"]').click();manager.wait_for_selector('#rows tr:has-text("Approuvée")');assert not errors,errors
        # Changing interface language never rewrites a task, pending note,
        # selected action or assignee. All controls remain reachable on mobile.
        employee.locator('#note').fill('À faire')
        previous=employee.locator('#action').input_value()
        manager.locator('#title').fill('Préparation du reporting financier')
        assignment=manager.locator('#assignee').input_value()
        for lang,title,heading in [('en','Team workspace','Task register'),
                                   ('ar','مساحة عمل الفريق','سجل المهام'),('fr','Centre de travail collaboratif','Registre des travaux')]:
            for pg in (manager,employee):
                pg.locator('#teamLanguage').select_option(lang)
                assert pg.locator('html').get_attribute('lang')==lang
                assert pg.locator('html').get_attribute('dir')==('rtl' if lang=='ar' else 'ltr')
                assert pg.locator('h1').inner_text()==title
                assert pg.locator('.layout h2').first.inner_text()==heading
                for width in (320,390,768,1024):
                    pg.set_viewport_size({'width':width,'height':844})
                    assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),(lang,width)
                    assert pg.evaluate('document.querySelector(".scroll").scrollWidth<=document.querySelector(".scroll").clientWidth+1 || innerWidth>520')
            assert employee.locator('#note').input_value()=='À faire'
            assert employee.locator('#action').input_value()==previous
            assert manager.locator('#title').input_value()=='Préparation du reporting financier'
            assert manager.locator('#assignee').input_value()==assignment
            assert 'Contrôle des extraits bancaires' in employee.locator('#taskTitle').inner_text()
            assert employee.locator('#history li').count()>0
            assert '75' in employee.locator('#taskMeta').inner_text()
        assert not errors,errors
        browser.close()
    print('PASS RC8 Chromium: manager assignment, personal queue, time entry, submission and reviewer approval.',flush=True)

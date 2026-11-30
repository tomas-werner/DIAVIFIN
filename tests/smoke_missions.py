"""Local browser regression using only synthetic data; no user documents."""
from pathlib import Path
from playwright.sync_api import sync_playwright
from datetime import date
import shutil
root=Path(__file__).resolve().parent.parent
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
    ctx=browser.new_context(viewport={'width':1440,'height':950},accept_downloads=True)
    page=ctx.new_page(); errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
    page.set_content((root/'DIAVIFIN.html').read_text());page.wait_for_selector('text=Bienvenue dans DIAVIFIN')
    def fill(n,v):page.locator('#dialog [name="'+n+'"]').fill(v)
    def save():page.locator('#dialog [data-action=save]').click();page.wait_for_selector('#overlay',state='hidden')
    def go(name):page.locator('#side [data-id="'+name+'"]').click()
    page.locator('#main [data-action=new][data-id="core.company"]').first.click();fill('code','TEST');fill('legal_name','Société de test');save()
    page.locator('#main [data-action=new][data-id="core.fiscal_year"]').first.click();fill('label','2026');fill('start_date','2026-01-01');fill('end_date','2026-12-31');save()
    go('missions');page.locator('#main [data-id="form:local.collaborator"]').click();page.locator('#main [data-action=new]').first.click();fill('code','C1');fill('name','Collaborateur test');save()
    go('missions');page.locator('#main [data-action=new][data-id="workflow.mission"]').click();fill('code','M1');fill('label','Mission contrôle');page.locator('#dialog [name=coordinator_id]').select_option(label='C1 · Collaborateur test');save()
    page.locator('#main [data-action=new][data-id="workflow.task"]').click();fill('module_code','accounting');fill('label','Vérifier balance');page.locator('#dialog [name=mission_id]').select_option(label='M1 · Mission contrôle');page.locator('#dialog [name=collaborator_id]').select_option(label='C1 · Collaborateur test');fill('due_on','2026-10-01');page.locator('#dialog [name=status]').select_option('in_progress');save()
    assert page.locator('.mission-column').nth(1).get_by_text('Vérifier balance').count()==1
    page.locator('.mission-task [data-action=edit]').click();page.locator('#dialog [name=status]').select_option('done');save()
    assert page.locator('.mission-column').nth(2).get_by_text('Vérifier balance').count()==1
    assert '1/1 tâches effectuées' in page.locator('#main').inner_text()
    page.locator('.mission-task [data-action=logTask]').click();assert page.locator('#dialog [name=task_id]').input_value();assert page.locator('#dialog [name=collaborator_id]').input_value();fill('summary','Balance vérifiée');fill('minutes','45');save()
    go('worklog');assert 'Balance vérifiée' in page.locator('#main').inner_text();assert '0 h 45' in page.locator('#main').inner_text()
    with page.expect_download() as download:page.locator('#main [data-action=workExport]').click()
    assert 'Balance vérifiée' in Path(download.value.path()).read_text(encoding='utf-8-sig')
    # Verify date filters and separate validation from completion.
    page.locator('#workFrom').fill('2099-01-01');assert 'La date de fin' in page.locator('#main').inner_text()
    go('missions');page.locator('#main [data-action=missionView][data-id=table]').click();assert 'Vérifier balance' in page.locator('#main').inner_text();assert 'Brouillon' in page.locator('#main').inner_text()
    # Company and year change cannot leak previous task into new context.
    page.locator('#top [data-action=new]').click();fill('label','2027');fill('start_date','2027-01-01');fill('end_date','2027-12-31');save();assert 'Vérifier balance' not in page.locator('#main').inner_text()
    assert not errors,errors
    print('OK: collaborator, mission, task, filters, work log, CSV, context separation; no page errors')
    browser.close()

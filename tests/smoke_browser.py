from playwright.sync_api import sync_playwright
from pathlib import Path
import shutil
root=Path(__file__).resolve().parent.parent
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
    ctx=browser.new_context(viewport={'width':1440,'height':950},accept_downloads=True)
    page=ctx.new_page(); errors=[];page.on('pageerror',lambda err:errors.append(str(err)));page.on('dialog',lambda d:d.accept())
    page.set_content((root/'DIAVIFIN.html').read_text()); page.wait_for_selector('text=Bienvenue dans DIAVIFIN')
    page.locator('#main [data-action=new][data-id="core.company"]').first.click()
    page.locator('input[name=code]').fill('TEST');page.locator('input[name=legal_name]').fill('Société de recette');page.locator('#dialog [data-action=save]').click();page.wait_for_selector('text=Espace de travail · Société de recette');
    page.locator('#main [data-action=new][data-id="core.fiscal_year"]').first.click()
    page.locator('input[name=label]').fill('2025');page.locator('input[name=start_date]').fill('2025-01-01');page.locator('input[name=end_date]').fill('2025-12-31');page.locator('#dialog [data-action=save]').click()
    assert page.locator('#yearSelect').input_value()!=''
    # Navigate all modules, check they display catalog pages.
    codes=['corporate','groups','documents','collection','accounting','reconciliation','working_capital','financial_analysis','diagnostic','strategy','risk','legal_tax','business_plan','treasury','engineering','fpna','reporting','audit','sector']
    for m in codes:
        page.locator(f'#side [data-id="module:{m}"]').click();assert page.locator('#main .tile').count()>0
    # Create and edit a generic row.
    page.locator('#side [data-id="module:corporate"]').click();page.locator('#main [data-id="form:core.establishment"]').click();page.locator('#main [data-action=new]').first.click();page.locator('input[name=code]').fill('E1');page.locator('input[name=name]').fill('Agence test');page.locator('#dialog [data-action=save]').click();page.wait_for_selector('text=Agence test');page.locator('#main [data-action=edit]').first.click();page.locator('input[name=name]').fill('Agence modifiée');page.locator('#dialog [data-action=save]').click();page.wait_for_selector('text=Agence modifiée');
    page.locator('#main [data-action=grid]').click();page.locator('td[data-field=name]').dblclick();page.locator('td[data-field=name] input').fill('Agence grille');page.locator('td[data-field=name] input').press('Enter');page.wait_for_selector('text=Agence grille');
    # Soft deletion and restore.
    page.locator('#main [data-action=delete]').first.click();page.locator('#side [data-id=trash]').click();page.locator('#main [data-action=restore]').first.click();page.locator('#side [data-id="module:corporate"]').click();page.locator('#main [data-id="form:core.establishment"]').click();page.wait_for_selector('text=Agence grille')
    # Balanced synthetic sample with opening cash/capital + expense paid.
    content='1111000000\t010125\tRAN\t1\tCapital\t\t\t1000,00\t-1000,00\n5141000000\t010125\tRAN\t1\tBanque\t\t1000,00\t\t1000,00\n5141000000\t020125\tBQ\t2\tCharge\t\t\t100,00\t900,00\n6147300000\t020125\tBQ\t2\tCharge\t\t100,00\t\t100,00\n'
    page.locator('#side [data-id=sage]').click();page.locator('#sageFile').set_input_files({'name':'test.txt','mimeType':'text/plain','buffer':content.encode()});page.locator('#main [data-action=sageCheck]').click();page.wait_for_selector('button[data-action=sageApply]');assert page.locator('button[data-action=sageApply]').is_enabled();page.locator('button[data-action=sageApply]').click();page.wait_for_selector('text=Balance comptable reconstruite');assert page.locator('#main').inner_text().find('900,00')>=0
    page.locator('#side [data-id=home]').click();page.locator('#main [data-id=analysis]').click();page.wait_for_selector('text=Analyse financière pluriannuelle');assert '-100,00' in page.locator('#main').inner_text()
    # Formula helpers.
    assert page.evaluate("DIAVIFIN_TEST.formulaEvaluate('x / (y+1) * 100',{x:3,y:2})")==100
    assert abs(page.evaluate('DIAVIFIN_TEST.npv(.1,100,[110])'))<1e-8
    # In-session state retained.
    page.locator('#side [data-id=sage]').click();page.wait_for_selector('text=Import actif : test.txt');
    print('browser errors',errors);assert not errors
    # All generated pages tested from blank and selected context above. Screenshot in mobile.
    mobile=browser.new_page(viewport={'width':390,'height':844});mobile.set_content((root/'DIAVIFIN.html').read_text());mobile.wait_for_selector('text=Bienvenue dans DIAVIFIN');
    browser.close()

"""Browser checks for candidate version, roadmap and honest test status."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import shutil,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.release import RELEASE
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
    for name in ('DIAVIFIN.html','DIAVIFIN_MPI.html'):
        if not (ROOT/name).exists():continue
        ctx=browser.new_context(viewport={'width':1440,'height':900});page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.set_content((ROOT/name).read_text());page.wait_for_selector('#side .brand')
        assert 'V'+RELEASE.replace('-rc',' RC') in page.locator('#side .sidefoot').inner_text()
        if name=='DIAVIFIN.html':page.locator('#side [data-id=accountingledger]').click()
        page.locator('[data-rc23=tab][data-id=release]').click();page.wait_for_selector('h2:has-text("Feuille de route vers V3.0")')
        content=page.locator('#main').inner_text();assert all(x in content for x in ('NO-GO','Non exécutée','RC26','RC30','Relations métiers — RC26.2','business_proposal','sage_selection_event','security_invoker','Passerelle RC26','Publication opérateur uniquement'))
        page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
        print('PASS RC26 roadmap and candidate status',name);ctx.close()
    browser.close()

"""Browser checks on the self-contained public schema map, not a live app."""
from pathlib import Path
import shutil
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from tools.v5_rc061_report import render
from tools.v5_rc061_migration import mapping


def main():
    checks=[]; errors=[]
    def ck(name, ok):
        assert ok, name
        checks.append(name)
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page=b.new_page(viewport={'width':1280,'height':900});page.on('pageerror',lambda e:errors.append(str(e)))
        page.set_content(render(mapping()))
        ck('form rows',page.locator('#form-table tbody tr').count()==115)
        ck('field rows',page.locator('#field-table tbody tr').count()==1645)
        ck('FK rows',page.locator('#fk-table tbody tr').count()==778)
        ck('pilot rows',page.locator('#pilot-table tbody tr').count()==19)
        ck('dependency rows',page.locator('#deps-table tbody tr').count()==161)
        page.locator('input[data-filter="form-table"]').fill('rollback_only')
        # The human-facing row shows the separate engine, not its internal disposition.
        ck('empty search',page.locator('#form-table tbody tr:visible').count()==0)
        page.locator('input[data-filter="form-table"]').fill('treasury.reconciliation')
        ck('form search',page.locator('#form-table tbody tr:visible').count()==1)
        page.locator('input[data-filter="form-table"]').fill('')
        ck('reset search',page.locator('#form-table tbody tr:visible').count()==115)
        page.locator('#fields summary').click();page.locator('input[data-filter="field-table"]').fill('job_function')
        ck('field search and alias',page.locator('#field-table tbody tr:visible').count()==1)
        ck('desktop fit',page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        page.set_viewport_size({'width':390,'height':844});page.emulate_media(color_scheme='dark')
        ck('mobile dark fit',page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
        ck('no browser errors',not errors)
        b.close()
    print('PASS RC06.1 Chromium:',len(checks),'checks; '+', '.join(checks))
if __name__=='__main__':main()

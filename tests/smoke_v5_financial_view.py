"""Chromium DOM rendering using synthetic inputs; no HTTP/network service."""
from pathlib import Path
import shutil,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from playwright.sync_api import sync_playwright
from backend import normalized_financial_package as pkg
from tools import v5_financial_view as view

def main():
    root=ROOT/'integrations/neutral/v5_financial_package'
    request=pkg.read_json(root/'01_REQUETE_FICTIVE.json');sources=pkg.read_json(root/'02_SOURCES_FICTIVES.json');bundle=pkg.read_json(root/'03_DOSSIER_FICTIF.json')
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':390,'height':844});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.set_content(view.render(bundle,request,sources));assert '159000.00' in page.locator('#bilan').inner_text();assert '39000.00' in page.locator('#caf').inner_text()
        page.locator('a[href="#etic"]').click();assert page.evaluate('location.hash')=='#etic';assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
        page.set_viewport_size({'width':1440,'height':900});page.emulate_media(color_scheme='dark');page.locator('a[href="#preuve"]').click();assert page.evaluate('location.hash')=='#preuve';assert not errors,errors;browser.close()
    print('PASS Chromium in-memory: synthetic draft, exact amounts, anchors, 390/1440 px, dark mode and no JavaScript errors; file:// and network not tested.')
if __name__=='__main__':main()

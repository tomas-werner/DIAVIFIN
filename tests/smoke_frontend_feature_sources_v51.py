"""Open the five migrated feature views in the neutral offline application."""
from pathlib import Path
import shutil
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which('chromium'), headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])
        page = browser.new_page(viewport={'width': 1440, 'height': 1000})
        page.set_default_timeout(5000)
        errors = []
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.set_content((ROOT / 'DIAVIFIN.html').read_text(encoding='utf-8'), wait_until='domcontentloaded', timeout=8000)
        page.wait_for_selector('text=Bienvenue dans DIAVIFIN')
        for view in ('financial', 'bankstudio', 'planning', 'reportingcenter', 'reviewcenter'):
            selector = page.locator('#side [data-id=' + view + ']')
            assert selector.count() == 1, view
            selector.click()
        assert page.evaluate('typeof FI!=="undefined" && typeof BANK!=="undefined" && typeof PLAN!=="undefined" && typeof RP!=="undefined" && typeof RV!=="undefined" && typeof formulaEvaluate==="function"')
        assert not errors, errors
        browser.close()
    print('PASS 5 frontend feature views, welcome screen and engine availability; no JS errors')


if __name__ == '__main__':
    main()

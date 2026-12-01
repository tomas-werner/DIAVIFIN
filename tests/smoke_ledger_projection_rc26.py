"""Browser contract: only verified projection rows, consistent pagination, stale refusal.
The HTTP transport is mocked; this is not a real PostgreSQL read.
"""
from pathlib import Path
import shutil
import json
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WID = '12345678-0000-0000-0000-000000000001'
URL = 'http://localhost/workspace/' + WID + '/ledger-projection'
html = (ROOT/'frontend/ledger_projection.html').read_text(encoding='utf-8')
mode = ['valid']
requests = []


def handle(url):
    path = urlparse(url)
    assert path.path == "/api/collab/workspaces/" + WID + "/ledger-projection"
    query = parse_qs(path.query)
    requests.append(query)
    offset = int(query['offset'][0]); limit = int(query['limit'][0])
    if mode[0] == 'stale':
        return {'status':409, 'body':{'detail':'Projection absente ou obsolète'}}
    revision = 4 if mode[0] == 'changed' else 3
    line = {'accounting_date':'2026-03-01','fiscal_year_label':'2026','journal_code':'VT',
            'entry_number':'VT001','piece_reference':'F001','account_code':'5141',
            'label':'Test synthétique','debit':'1200.25','credit':'0.00'}
    data = {'source':'pilot_approved_projection','source_of_truth':'pilot_register',
            'production_authorized':False,'official_posting':False,
            'snapshot':{'revision':revision,'entry_count':26,'line_count':52,
                        'total_debit':'1200.25','total_credit':'1200.25','source_sha256':'a'*64},
            'reconciliation':{'status':'verified','coverage':'historical_approved_journal_fields',
                              'entry_rows_verified':26,'line_rows_verified':52},
            'items':[dict(line) for _ in range(min(limit, max(0,52-offset)))],
            'offset':offset,'limit':limit}
    if mode[0] == 'unverified':
        data.pop('reconciliation')
    return {'status':200, 'body':data}

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=shutil.which('chromium'), headless=True, args=['--no-sandbox'])
    page = browser.new_page(viewport={'width':1400,'height':900})
    errors = []
    page.on('pageerror', lambda e:errors.append(str(e)))
    page.expose_function('recipeTransport', handle)
    i=html.index('const match = ');j=html.index(';',i)
    fixture=html[:i]+'const match = '+json.dumps(['',WID])+html[j:]
    bridge='<script>window.fetch=async path=>{const r=await window.recipeTransport(path);return new Response(JSON.stringify(r.body),{status:r.status,headers:{"Content-Type":"application/json"}})};</script>'
    page.set_content(fixture.replace('<script>',bridge+'<script>',1))
    page.locator('#proof:has-text("52 lignes rapprochées")').wait_for()
    assert page.locator('#rows tr').count()==50
    assert page.locator('#debit').inner_text()=='1200,25'
    assert 'Aucun posting officiel' in page.locator('#notice').inner_text()
    page.locator('#next').click()
    page.locator('#page:has-text("51–52 / 52")').wait_for()
    assert page.locator('#rows tr').count()==2
    assert requests[-1]['expected_revision']==['3'] and requests[-1]['expected_sha256']==['a'*64]
    mode[0]='changed'
    page.locator('#prev').click()
    page.locator('#notice:has-text("Source modifiée")').wait_for()
    assert page.locator('#data').is_hidden() and not page.locator('#rows tr').count()
    mode[0]='unverified'
    page.locator('#refresh').click()
    page.locator('#notice:has-text("Preuve de rapprochement absente")').wait_for()
    assert 'expected_revision' not in requests[-1] and page.locator('#data').is_hidden()
    mode[0]='valid'
    page.locator('#refresh').click()
    page.locator('#data').wait_for(state='visible')
    page.set_viewport_size({'width':390,'height':844})
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
    mode[0]='stale'
    page.locator('#refresh').click()
    page.locator('#notice:has-text("obsolète")').wait_for()
    assert page.locator('#data').is_hidden() and not page.locator('#rows tr').count()
    assert not errors,errors
    browser.close()
print('PASS Cloud9 browser: proof required, pinned pagination, changed/stale and incomplete proof refused, mobile display; mocked HTTP only.')

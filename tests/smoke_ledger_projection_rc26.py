"""Exercise the new browser screen with an authorized synthetic API response and stale response."""
from pathlib import Path
import shutil,json
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']);page=browser.new_page(viewport={'width':1400,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    wid='12345678-0000-0000-0000-000000000001';url='http://localhost/workspace/'+wid+'/ledger-projection';stale=[False]
    data={'source':'pilot_approved_projection','official_posting':False,'snapshot':{'revision':3,'entry_count':1,'line_count':2,'total_debit':'1200.25','total_credit':'1200.25','source_sha256':'a'*64},'items':[{'accounting_date':'2026-03-01','fiscal_year_label':'2026','journal_code':'VT','entry_number':'VT001','piece_reference':'F001','account_code':'5141','label':'Test synthétique','debit':'1200.25','credit':'0.00'}]}
    html=(ROOT/'frontend/ledger_projection.html').read_text();i=html.index('const match=');j=html.index(';let offset=',i);html=html[:i]+'const match='+json.dumps(['',wid])+html[j:]
    mock='<script>window.stale=false;window.fetch=async()=>new Response(JSON.stringify(window.stale?{detail:"Projection absente ou obsolète"}:'+json.dumps(data,ensure_ascii=False)+'),{status:window.stale?409:200,headers:{"Content-Type":"application/json"}});</script>'
    page.set_content(html.replace('<script>',mock+'<script>',1));page.locator('#rows:has-text("VT001")').wait_for();assert page.locator('#debit').inner_text()=='1200,25';assert 'Aucun posting officiel' in page.locator('#notice').inner_text();page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');page.evaluate('window.stale=true');page.locator('#refresh').click();page.locator('#notice:has-text("obsolète")').wait_for();assert page.locator('#data').is_hidden() and not page.locator('#rows tr').count();assert not errors,errors;browser.close()
print('PASS RC26 browser screen: synthetic API payload, totals, mobile, stale response clears data (not a real PostgreSQL read).')

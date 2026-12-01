"""Check local relations tab on both builds; no network or publication."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import shutil
ROOT=Path(__file__).resolve().parents[1]
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
 for file in ('DIAVIFIN_MPI.html','DIAVIFIN.html'):
  ctx=b.new_context(viewport={'width':1500,'height':1000});page=ctx.new_page();err=[];page.on('pageerror',lambda e:err.append(str(e)));page.set_content((ROOT/file).read_text());page.wait_for_selector('#side .brand')
  if file=='DIAVIFIN.html': page.locator('#side [data-id=accountingledger]').click()
  page.locator('[data-rc23=tab][data-id=relations]').click();page.wait_for_selector('h2:has-text("Schéma relationnel comptable")')
  assert 'v_sage_counterpart_candidates' in page.locator('#main').inner_text();assert 'ne se connecte pas à SQL' in page.locator('#main').inner_text()
  if file=='DIAVIFIN_MPI.html':
   rows=page.locator('#main table').first.locator('tbody tr');assert rows.count()==4
   assert [r.split('\t')[2:4] for r in rows.all_inner_texts()]==[['0','0']]*4,rows.all_inner_texts()
  page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not err,err
  print('PASS RC24 relations tab',file,'desktop/mobile');ctx.close()
 b.close()

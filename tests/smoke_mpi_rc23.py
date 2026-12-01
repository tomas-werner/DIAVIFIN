"""Private fixture test; never sends data across the network. Run after build --mpi."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import shutil, json
ROOT=Path(__file__).resolve().parents[1]
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox']); context=browser.new_context(viewport={'width':1500,'height':1000},accept_downloads=True); pg=context.new_page(); errors=[]; pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('dialog',lambda d:d.accept());pg.set_default_timeout(10000)
    pg.set_content((ROOT/'DIAVIFIN_MPI.html').read_text());pg.wait_for_selector('h1:has-text("Comptabilité générale")');assert 'MY PROMOTION IMMOBILIÈRE' in pg.locator('#top').inner_text();assert '5 509' in pg.locator('#main').inner_text().replace('\u202f',' ').replace('\xa0',' ') or '5509' in pg.locator('#main').inner_text();
    report=pg.evaluate('''() => {let bs=RC23_MPI_SEED.imports;return bs.map(b=>({n:b.lines.length, h:rc23History(b).counts, s:rc23Statements(b),balance:rc23Balance(b).length}))}''');assert [r['n'] for r in report]==[104,549,4218,5509];assert all(r['s']['gap']==0 and r['s']['otherResult']==0 for r in report),report;assert sum(r['h']['missing'] for r in report)==238
    print('PASS 10380 rows, four balances, P&L reconciliation, missing piece count',flush=True)
    pg.locator('[data-rc23=tab][data-id=journal]').click();pg.wait_for_selector('#rc23Search');pg.locator('#rc23StatusFilter').select_option('candidate');pg.locator('[data-rc23=filter]').click();assert '261 lignes filtrées' in pg.locator('#main').inner_text();assert 'Groupe équilibré' in pg.locator('#main').inner_text();
    with pg.expect_download() as dl:pg.locator('[data-rc23=journalExport]').click()
    assert dl.value.suggested_filename=='DIAVIFIN_journal_2026.csv'
    pg.locator('[data-rc23=tab][data-id=statements]').click();assert 'RÉSULTAT NET CPC' in pg.locator('#main').inner_text();assert '2026-09-30' in pg.locator('#main').inner_text();
    with pg.expect_download() as dl:pg.locator('[data-rc23=statementExport]').click()
    assert 'etats_indicatifs' in dl.value.suggested_filename
    pg.locator('[data-rc23=tab][data-id=controls]').click();assert 'Continuité ouverture' in pg.locator('#main').inner_text()
    pg.locator('[data-rc23=tab][data-id=entry]').click();pg.locator('#rc23Date').fill('2026-11-30');pg.locator('#rc23EntryJournal').select_option(index=1);pg.locator('#rc23Number').fill('TEST-RC23');pg.locator('#rc23Piece').fill('TEST-PIECE');pg.locator('#rc23Label').fill('Essai fictif');pg.locator('[data-rc23-line="0"][data-col=account]').select_option(index=1);pg.locator('[data-rc23-line="1"][data-col=account]').select_option(index=2);pg.locator('[data-rc23-line="0"][data-col=debit]').fill('100');pg.locator('[data-rc23-line="1"][data-col=credit]').fill('99');pg.locator('[data-rc23=save]').click();assert 'Aucun brouillon local' in pg.locator('#main').inner_text();pg.locator('[data-rc23=complement]').click();assert 'Écart 0,00' in pg.locator('#rc23Totals').inner_text();pg.locator('[data-rc23=save]').click();assert 'TEST-RC23' in pg.locator('#main').inner_text();pg.locator('[data-rc23=edit]').click();assert pg.locator('#rc23Number').input_value()=='TEST-RC23';pg.locator('[data-rc23=delete]').click();assert 'Aucun brouillon local' in pg.locator('#main').inner_text();
    pg.set_viewport_size({'width':390,'height':844});pg.locator('[data-rc23=tab][data-id=overview]').click();assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors;print('PASS journal filters, CSV exports, statements, controls, unbalanced rejection, balancing, local draft save/edit/delete (session), mobile',flush=True)
    context.close();browser.close()

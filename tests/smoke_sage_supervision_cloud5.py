"""Chromium recipe using synthetic API transport, no native Sage connection."""
import json, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_closing_review_rc274 import setup_closing
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,acs,add,approve,post,update,state,rev=setup_closing(td)
    actor=clients['admin']
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1366,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.set_default_timeout(15000)
        def transport(path,method,headers,body):
            r=actor.request(method,path,headers=headers,content=body)
            return {'status':r.status_code,'text':r.text,'type':r.headers.get('content-type','application/json')}
        page.expose_function('recipeTransport',transport)
        inject='<script>window.fetch=async(path,opt={})=>{let r=await window.recipeTransport(path,opt.method||"GET",opt.headers||{},opt.body||null);return new Response(r.text,{status:r.status,headers:{"Content-Type":r.type}})};</script>'
        html=actor.get('/workspace/'+wid+'/sage-exchange').text;i=html.index('match=location.pathname.match');end=html.index(',wid=match?',i);html=html[:i]+'match='+json.dumps(['',wid])+html[end:]
        page.set_content(html.replace('<script>',inject+'<script>',1));page.wait_for_selector('#supervisionYears tr')
        assert page.locator('#referenceRows tr').count()>0
        page.locator('#balanceYear').select_option('fy');page.locator('#balancePeriod').select_option('period')
        for field,value in [('balanceTarget','SAGE-RECETTE'),('balanceMappingRef','Mapping UI'),('balanceEvidence','Extraction fictive indépendante')]: page.locator('#'+field).fill(value)
        page.locator('#balanceMapping').fill(json.dumps([{'source_id':acs['5141'],'external_code':'BQ'},{'source_id':acs['7111'],'external_code':'VT'}]))
        fields=('opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit')
        lines=[{'external_code':'BQ',**dict(zip(fields,['0','0','1000','0','1000','0']))},{'external_code':'VT',**dict(zip(fields,['0','0','0','1000','0','1000']))}]
        page.locator('#balanceLines').fill(json.dumps(lines));page.locator('#balanceIndependent').check();page.locator('#balanceCoverage').check();page.locator('#balanceCheck').click()
        page.wait_for_selector('#balanceSummary:has-text("Concordance sur le périmètre déclaré")');assert page.locator('#balanceRows tr').count()==2
        with page.expect_download() as dl:page.locator('#balanceDownload').click()
        report=json.loads(Path(dl.value.path()).read_text());assert report['match_on_declared_scope'] and report['saved'] is False and report['revision']==rev()
        page.locator('#balanceCoverage').uncheck();assert page.locator('#balanceDownload').is_disabled();page.locator('#balanceCheck').click();page.wait_for_selector('#balanceSummary:has-text("Rapprochement incomplet")')
        page.locator('#balanceFormat').select_option('csv')
        with page.expect_download() as dl:page.locator('#balanceTemplate').click()
        header=Path(dl.value.path()).read_bytes()
        assert header.decode('utf-8-sig').startswith('compte;ouverture_debit;')
        data=header+b'0000005141;0;0;1000,00;0;1000;0\r\n0000007111;0;0;0;1000;0;1000\r\n'
        page.locator('#balanceFile').set_input_files(dict(name='extrait.csv',mimeType='text/csv',buffer=data))
        assert page.locator('#balanceLines').is_hidden() and not page.locator('#balanceIndependent').is_checked()
        page.locator('#balanceMapping').fill(json.dumps([{'source_id':acs[k],'external_code':k.zfill(10)} for k in ('5141','7111')]))
        page.locator('#balanceIndependent').check()
        page.locator('#balanceCoverage').check()
        page.locator('#balanceCheck').click()
        page.wait_for_selector('#balanceSummary:has-text("2 lignes CSV")')
        assert 'Concordance' in page.locator('#balanceSummary').inner_text()
        assert page.locator('#balanceTotals tr').count()==2
        page.locator('#balanceGaps').check()
        assert page.locator('#balanceRows tr').count()==0 and page.locator('#balanceExcel').is_enabled()
        page.locator('#balanceGaps').uncheck()
        assert '0000005141' in page.locator('#balanceRows').inner_text()
        with page.expect_download() as dl:page.locator('#balanceDownload').click()
        import hashlib
        assert json.loads(Path(dl.value.path()).read_text())['file_sha256']==hashlib.sha256(data).hexdigest()
        page.locator('#balanceFile').set_input_files(dict(name='invalide.csv',mimeType='text/csv',buffer=data.replace(b'1000,00',b'')))
        assert page.locator('#balanceExcel').is_disabled() and page.locator('#balanceCsvZip').is_disabled()
        page.locator('#balanceCheck').click()
        page.wait_for_selector('#balanceStatus:has-text("Ligne 2")')
        assert page.locator('#balanceRows tr').count()==0
        journal=('0000005141\t010126\tAN\tOP1\tÀ nouveau\t\t10\t\t10\r\n'
                 '0000005141\t010126\tAN\tOP1\tAnnulation\t\t\t10\t0\r\n'
                 '0000005141\t010326\tVT\tP1\tVente\t\t1000\t\t1000\r\n'
                 '0000007111\t010326\tVT\tP1\tVente\t\t\t1000\t-1000').encode('cp1252')
        page.locator('#balanceFile').set_input_files(dict(name='journal.txt',mimeType='text/plain',buffer=journal))
        assert page.locator('#balanceFormat').input_value()=='journal'
        assert page.locator('#balanceTemplate').is_hidden() and page.locator('#balanceIdentity').is_visible()
        page.locator('#balanceEncoding').select_option('windows1252')
        page.locator('#balanceOpening').fill('AN')
        page.locator('#balanceIndependent').check()
        page.locator('#balanceCoverage').check()
        page.locator('#balanceCheck').click()
        page.wait_for_selector('#balanceSummary:has-text("4 lignes du journal pour 2 comptes")')
        assert 'Concordance' in page.locator('#balanceSummary').inner_text()
        with page.expect_download() as dl:page.locator('#balanceDownload').click()
        saved=json.loads(Path(dl.value.path()).read_text())
        assert saved['file_sha256']==hashlib.sha256(journal).hexdigest()
        assert saved['journal_source']['opening_code']=='AN'
        page.set_viewport_size({'width':390,'height':844})
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
        page.locator('#pieceCheck').check()
        assert page.locator('#pieceSetup').is_visible() and not page.locator('#balanceCoverage').is_checked()
        page.locator('#balanceIndependent').check()
        page.locator('#balanceCoverage').check()
        page.locator('#balanceCheck').click()
        page.wait_for_selector('#pieceInfo:has-text("lignes rapprochées")')
        assert 'Écarts par pièce' in page.locator('#balanceSummary').inner_text()
        assert page.locator('#pieceRows tr').count()>=2
        page.locator('#pieceCheck').uncheck()
        assert page.locator('#pieceResult').is_hidden()
        page.locator('#balanceOpening').fill('RAN')
        assert page.locator('#balanceExcel').is_disabled() and not page.locator('#balanceCoverage').is_checked()
        page.locator('#balanceCheck').click()
        page.wait_for_selector('#balanceStatus:has-text("NO_OPENING_JOURNAL")')
        # A bubbled form change must not erase a synchronous rejection.
        for ext,limit in [('txt',8),('csv',2),('json',2)]:
            rejected=Path(td)/('oversize.'+ext)
            with rejected.open('wb') as f:f.truncate(limit*1024*1024+1)
            page.locator('#balanceFile').set_input_files(rejected)
            assert str(limit)+' Mio' in page.locator('#balanceStatus').inner_text()
            assert page.locator('#balanceFile').input_value()==''
            assert page.locator('#balanceDownload').is_disabled() and page.locator('#balanceExcel').is_disabled()
            page.locator('#balanceFile').set_input_files(dict(name='vide.'+ext,mimeType='text/plain',buffer=b''))
            assert 'vide' in page.locator('#balanceStatus').inner_text()
        page.locator('#balanceFile').set_input_files(dict(name='valide.tsv',mimeType='text/plain',buffer=journal))
        assert not page.locator('#balanceStatus').inner_text() and page.locator('#balanceJournal').is_visible()
        assert not page.locator('#balanceCoverage').is_checked()
        page.locator('#balanceFormat').select_option('json')
        assert page.locator('#balanceOpening').is_disabled() and page.locator('#balanceLines').is_visible()
        page.set_viewport_size({'width':390,'height':844});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1');assert not errors,errors
        browser.close()
print('PASS Cloud5 Chromium: supervision, mappings, comparison, export, invalidation and mobile width.')

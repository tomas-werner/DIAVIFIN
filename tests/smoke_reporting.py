"""V0.9 end-to-end reporting recipe using fictional data only."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import csv, json, shutil, sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.reporting_controls import validate_reporting
from backend.collaboration import record_map
root=Path(__file__).resolve().parent.parent
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
    pg=b.new_context(viewport={'width':1440,'height':1000},accept_downloads=True).new_page();pg.set_default_timeout(6500);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('dialog',lambda d:d.accept());pg.set_content((root/'DIAVIFIN.html').read_text());pg.wait_for_selector('text=Bienvenue dans DIAVIFIN')
    pg.evaluate('''()=>{let mk=(id,y,v)=>({id,company:'co',year:y,values:v,status:'draft',created:now(),updated:now(),version:1});S=EMPTY();S.rows={'core.company':[mk('co','',{code:'TEST',legal_name:'Société fictive de recette',currency_code:'MAD'})]};S.prefs.company='co';S.prefs.year='y25';let amounts={SALES:1000000,NET_PUB:150000,EQUITY:500000,FIXED:400000,DEBT:200000,STABLE_OTHER:0,STOCK:100000,CLIENT:200000,OCA:0,NOCA:0,CASH_A:50000,SUPPLIER:50000,OCL:0,NOCL:0,CASH_L:0};for(let y of ['24','25','26']){let yi='y'+y,start='20'+y+'-01-01',end='20'+y+(y==='26'?'-09-30':'-12-31');(S.rows['core.fiscal_year']??=[]).push(mk(yi,'',{label:'20'+y,start_date:start,end_date:'20'+y+'-12-31'}));(S.rows['core.period']??=[]).push(mk('p'+y,yi,{fiscal_year_id:yi,label:'20'+y,start_date:start,end_date:end,period_type:y==='26'?'custom':'year'}));(S.rows['accounting.statement_snapshot']??=[]).push(mk('s'+y,yi,{period_id:'p'+y,revision:1,label:'Situation '+y}));for(let m of FI.inputs.filter(x=>Object.hasOwn(amounts,x.key))){if(y==='26'&&m.key==='NET_PUB')continue;let value=m.key==='SALES'&&y==='24'?800000:amounts[m.key];(S.rows['accounting.statement_line']??=[]).push(mk('s'+y+'-'+m.key,yi,{snapshot_id:'s'+y,statement_type:m.type,line_code:m.code,line_label:m.label,side:m.side,unit:'MAD',amount:String(value)}));}}render()}''')
    pg.locator('#side [data-id=reportingcenter]').click()
    def tab(t): pg.locator(f'[data-action=rpTab][data-id={t}]').click()
    def capture(name): pg.evaluate("document.querySelector('#main').scrollTop=0");pg.screenshot(path=str(root/'docs'/name))
    pg.locator('[data-fi-pick=y24]').select_option('s24');pg.locator('[data-fi-pick=y25]').select_option('s25')
    assert pg.evaluate("rpLive().facts.find(f=>f.snapshot_id==='s25'&&f.key==='SALES').value")==1000000
    tab('builder');pg.locator('#rpName').fill('Comité financier');pg.locator('[data-action=rpNewKpi]').click();pg.locator('#rpKCode').fill('MARGE');pg.locator('#rpKLabel').fill('Marge personnalisée');pg.locator('#rpKExpr').fill('NET_PUB / SALES * 100');pg.locator('[data-action=rpSaveKpi]').click();assert pg.evaluate('rpConfig.metrics.includes("USR_MARGE")');pg.locator('[data-action=rpSaveTemplate]').click();assert pg.evaluate('rpTemplates().length')==1;capture('reporting_builder.png')
    tab('dashboard');assert pg.evaluate("rpLive().facts.find(f=>f.key==='USR_MARGE'&&f.snapshot_id==='s25').value")==15;capture('reporting_dashboard.png');pg.locator('[data-action=rpDetail][data-id="s25::USR_MARGE"]').click();assert 's25-NET_PUB' in pg.locator('#dialog').inner_text();pg.locator('#dialog [data-action=close]').first.click()
    pg.locator('[data-fi-pick=y26]').select_option('s26');assert pg.evaluate("rpLive().facts.find(f=>f.key==='USR_MARGE'&&f.snapshot_id==='s26').value") is None;assert 'Variation non affichée' in pg.locator('#main').inner_text()
    tab('report');pg.locator('#rpNotes').fill('Données synthétiques. Période intermédiaire non comparable.');pg.locator('[data-action=rpCapture]').click();assert pg.evaluate('rpReports().length')==1;rid=pg.evaluate('rpSelected().id');assert pg.evaluate('rpPayload().capture_id')==rid
    # Two files use identical fact IDs. Missing amounts remain empty.
    with pg.expect_download() as dl:pg.locator('[data-action=rpExport][data-id=facts]').click()
    facts=list(csv.DictReader(dl.value.path().open(encoding='utf-8-sig'),delimiter=';'));assert len(facts)==27;assert any(r['KPI_Code']=='USR_MARGE' and r['Exercice']=='2026' and r['Valeur']=='' for r in facts)
    with pg.expect_download() as dl:pg.locator('[data-action=rpExport][data-id=trace]').click()
    traces=list(csv.DictReader(dl.value.path().open(encoding='utf-8-sig'),delimiter=';'));assert all(t['fact_id'] in {f['Fait_ID'] for f in facts} for t in traces)
    with pg.expect_download() as dl:pg.locator('[data-action=rpExport][data-id=html]').click()
    assert 'Comité financier' in dl.value.path().read_text();capture('reporting_archive.png')
    # Check the real browser-produced payload against the server guard, not just a hand-written fixture.
    current=pg.evaluate('S');previous=json.loads(json.dumps(current));previous['rows'].pop('reporting.report_snapshot');previous['rows'].pop('reporting.dashboard_template');validate_reporting(record_map(previous),record_map(current),'reviewer')
    pg.locator('[data-action=rpWorkflow]').click();assert pg.locator('#entryForm input:enabled').count()==0;pg.locator('#dialog [data-action=advance][data-id=submitted]').click();assert pg.evaluate("rows('reporting.report_snapshot')[0].status")== 'submitted';pg.locator('#side [data-id=reportingcenter]').click()
    pg.evaluate("rows('accounting.statement_line').find(r=>r.id==='s25-SALES').values.amount='2000000'");assert pg.evaluate("rpPayload().facts.find(f=>f.snapshot_id==='s25'&&f.key==='SALES').value")==1000000;assert pg.evaluate("rpLive().facts.find(f=>f.snapshot_id==='s25'&&f.key==='SALES').value")==2000000
    tab('bi');capture('reporting_bi.png');tab('portfolio');assert 'Société fictive de recette' in pg.locator('#main').inner_text();tab('sector');assert 'Immobilier' in pg.locator('#main').inner_text()
    assert not errors,errors;print('PASS reporting UI: selection, custom KPI, template, lineage, missing, interim, archive immutability, CSV/HTML exports and portfolio.');b.close()

"""V0.6 financial UI. Synthetic records only; no financial source is distributed."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import shutil, csv
root=Path(__file__).resolve().parent.parent
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
    ctx=b.new_context(viewport={'width':1440,'height':1024},accept_downloads=True)
    pg=ctx.new_page();pg.set_default_timeout(6000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('dialog',lambda d:d.accept());pg.set_content((root/'DIAVIFIN.html').read_text());pg.wait_for_selector('text=Bienvenue dans DIAVIFIN')
    # Use the same record structure produced by the entry studio. No fixture is persisted.
    pg.evaluate('''()=>{let t='2025-12-31T12:00:00Z';let mk=(id,y,v,status='draft')=>({id,company:'co',year:y,values:v,status,created:t,updated:t,version:1});S=EMPTY();S.rows['core.company']=[mk('co','',{code:'TEST',legal_name:'Société de recette',currency_code:'MAD'})];S.prefs.company='co';S.prefs.year='y25';let data={FIXED:400000,STOCK:100000,CLIENT:200000,OCA:30000,NOCA:20000,CASH_A:50000,ASSETS:800000,EQUITY:350000,DEBT:180000,STABLE_OTHER:20000,SUPPLIER:150000,OCL:40000,NOCL:20000,CASH_L:40000,LIABS:800000,SALES:1000000,TRADE_MARGIN:100000,PRODUCTION:700000,CONSUMPTION:400000,OP_SUBSIDIES:10000,OP_TAX:20000,PERSONNEL:150000,OP_OTHER_IN:10000,OP_OTHER_OUT:20000,OP_REVERSALS:10000,OP_DEPR:50000,FIN_IN:10000,FIN_OUT:30000,NC_IN:5000,NC_OUT:15000,TAX:30000,NET_PUB:130000,OP_PUB:190000,INTEREST:20000,CREDIT_SALES:900000,CREDIT_PURCHASES:400000,COST_SOLD:500000,NC_CHARGES:60000,NC_REVERSALS:10000,DISPOSAL_NBV:5000,DISPOSAL_PROCEEDS:10000,GRANTS_RELEASE:2000,DISTRIBUTIONS:20000,CFO:170000,CFI:-120000,CFF:-35000,FX:0,CASH_OPEN:-5000,CASH_CLOSE:10000,CAPEX:120000};
    for(let y of ['24','25','26']){let yi='y'+y,st='20'+y+'-01-01',en='20'+y+(y==='26'?'-09-30':'-12-31');(S.rows['core.fiscal_year']??=[]).push(mk(yi,'',{label:'20'+y,start_date:st,end_date:'20'+y+'-12-31'}));(S.rows['core.period']??=[]).push(mk('p'+y,yi,{fiscal_year_id:yi,label:'20'+y,start_date:st,end_date:en,period_type:y==='26'?'custom':'year'}));for(let rev of y==='25'?[1,2]:[1]){let id='s'+y+'r'+rev;(S.rows['accounting.statement_snapshot']??=[]).push(mk(id,yi,{period_id:'p'+y,revision:rev,label:'Situation '+y+' r'+rev},rev===1?'approved':'draft'));for(let m of FI.inputs){if(y==='26'&&m.key==='CASH_A')continue;let value=y==='24'&&m.key==='EQUITY'?300000:y==='24'&&m.key==='ASSETS'?700000:y==='25'&&rev===2&&m.key==='SALES'?2000000:data[m.key];let code=y==='25'&&rev===1&&m.key==='SALES'?'CA_SAGE':m.code;(S.rows['accounting.statement_line']??=[]).push(mk(id+'-'+m.key,yi,{snapshot_id:id,statement_type:m.type,line_code:code,line_label:m.label,side:m.side,unit:'MAD',amount:String(value)},rev===1?'approved':'draft'))}}}render()}''')
    pg.locator('#side [data-id=financial]').click();assert pg.locator('[data-fi-pick]').count()==3
    def tab(t):pg.locator(f'.fi-nav [data-action=fiTab][data-id={t}]').click()
    def pick(y,s):pg.locator(f'[data-fi-pick=y{y}]').select_option(s)
    pick('24','s24r1');pick('25','s25r1');pg.locator('#fiFocus').select_option('s25r1');assert pg.evaluate("fiFocused(fiData()).results.SALES.state")=='missing'
    tab('mapping');pg.locator('[data-fi-map=SALES]').select_option('s25r1-SALES');assert pg.evaluate("fiFocused(fiData()).results.SALES.value")==10000000000
    pg.evaluate("document.querySelector('#main').scrollTop=0");pg.screenshot(path=str(root/'docs/financial_mapping.png'))
    tab('summary');assert pg.evaluate("fiFocused(fiData()).results.ROE.value")==40
    pg.locator('[data-action=fiTrace][data-id=ROE]').click();assert 's24r1-EQUITY' in pg.locator('#dialog').inner_text();assert 's25r1-NET_PUB' in pg.locator('#dialog').inner_text();pg.locator('#dialog [data-action=close]').first.click()
    pg.evaluate("document.querySelector('#main').scrollTop=0");pg.screenshot(path=str(root/'docs/financial_summary.png'))
    tab('diagnostic');assert pg.evaluate("fiFocused(fiData()).diagnostics.filter(r=>r.state==='alerte').length")==0
    pg.evaluate("document.querySelector('#main').scrollTop=0");pg.screenshot(path=str(root/'docs/financial_diagnostic.png'))
    tab('compare');assert 'variation deux dernières périodes' in pg.locator('#main').inner_text().lower(),pg.locator('#main').inner_text();assert pg.evaluate("FI.comparable(...fiData())")
    pg.evaluate("document.querySelector('#main').scrollTop=0");pg.screenshot(path=str(root/'docs/financial_comparison.png'))
    pick('26','s26r1');assert 'Périodes non comparables' in pg.locator('#main').inner_text();assert pg.evaluate("fiData().at(-1).results.TN.state")=='missing';assert pg.evaluate("fiData().at(-1).results.ROE.state")=='ok'
    pick('25','s25r2');assert pg.evaluate("fiData().find(x=>x.y.id==='y25').results.SALES.value")==20000000000
    tab('library');assert '54 formules' in pg.locator('#main').inner_text();pg.locator('#fiGroup').select_option('Contrôles');assert 'Écart bilan publié' in pg.locator('#main').inner_text()
    with pg.expect_download() as dl:pg.locator('[data-action=fiTraceExport]').click()
    f=dl.value.path();data=list(csv.DictReader(f.open(encoding='utf-8-sig'),delimiter=';'));assert len(data)>100;assert any(r['Code']=='TN' and r['Exercice']=='2026' and r['État']=='missing' and r['Valeur']=='' for r in data);assert any(r['Code']=='ROE' and r['Exercice']=='2025' and r['ID version source']=='s24r1' for r in data)
    # Original matrix and indicative screens remain accessible.
    pg.locator('#side [data-id=matrix]').click();assert 'Matrice des états financiers' in pg.locator('#main').inner_text();pg.locator('#side [data-id="module:financial_analysis"]').click();assert pg.locator('#main [data-id=financial]').count()==1;pg.locator('#main [data-id=analysis]').click();assert 'Calculs indicatifs' in pg.locator('#main').inner_text()
    # Test the new entry template on a genuinely new version produced by the existing matrix UI.
    pg.locator('#side [data-id=matrix]').click();pg.locator('#matrixType').select_option('income_statement');pg.locator('[data-action=matrixPrepare][data-id=y25]').click();pg.locator('[data-action=matrixOpen]').click();pg.locator('[data-action=matrixFinancialTemplate]').click();assert pg.locator('[data-matrix-cell]').count()==pg.evaluate("FI.inputs.filter(m=>m.type==='income_statement').length");pg.locator('input[aria-label="DF_SALES 2025"]').fill('12345,67');pg.locator('[data-action=matrixApply]').click();assert pg.evaluate("rows('accounting.statement_line').filter(x=>x.values.snapshot_id===matrixPicks.y25).length")==1
    pg.locator('#side [data-id=financial]').click();pg.locator('[data-fi-pick=y25]').select_option(pg.evaluate('matrixPicks.y25'));assert pg.evaluate("fiData().find(x=>x.y.id==='y25').results.SALES.value")==123456700
    assert not errors,errors
    print('PASS Financial Intelligence UI: snapshot selection, manual mapping, calculated ROE and prior-source drill-down, diagnostics, comparison, interim exclusion, version isolation, formula filter, CSV lineage, legacy navigation. No JS errors.');b.close()

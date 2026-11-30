"""V0.8 browser recipe; entirely fictional examples."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import shutil,csv
root=Path(__file__).resolve().parent.parent
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
    ctx=b.new_context(viewport={'width':1440,'height':1024},accept_downloads=True)
    pg=ctx.new_page();pg.set_default_timeout(5000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('dialog',lambda d:d.accept());pg.set_content((root/'DIAVIFIN.html').read_text());pg.wait_for_selector('text=Bienvenue dans DIAVIFIN')
    pg.evaluate('''()=>{let mk=(id,y,v)=>({id,company:'co',year:y,values:v,status:'draft',created:now(),updated:now(),version:1});S=EMPTY();S.rows={'core.company':[mk('co','',{code:'TEST',legal_name:'Société fictive de recette',currency_code:'MAD'})],'core.fiscal_year':[mk('y25','',{label:'2025',start_date:'2025-01-01',end_date:'2025-12-31'}),mk('y26','',{label:'2026',start_date:'2026-01-01',end_date:'2026-12-31'})],'core.period':[mk('p25','y25',{fiscal_year_id:'y25',label:'2025',start_date:'2025-01-01',end_date:'2025-12-31',period_type:'year'}),mk('p26','y26',{fiscal_year_id:'y26',label:'2026',start_date:'2026-01-01',end_date:'2026-12-31',period_type:'year'})],'planning.scenario':[mk('plan','y25',{code:'BP',label:'Plan central',revision:1,scenario_type:'base',start_date:'2025-01-01',end_date:'2026-12-31'})],'accounting.account':[mk('ca','',{code:'7111',name:'Ventes'}),mk('cb','',{code:'6111',name:'Achats'})],'accounting.balance_snapshot':[mk('snap','y25',{period_id:'p25',label:'Balance de recette',revision:1})],'accounting.balance_line':[mk('actual','y25',{snapshot_id:'snap',account_id:'ca',movement_debit:'0',movement_credit:'550000'}),mk('actual2','y25',{snapshot_id:'snap',account_id:'cb',movement_debit:'200000',movement_credit:'0'})],'planning.budget_line':[mk('bud','y25',{scenario_id:'plan',period_id:'p25',account_id:'ca',plan_type:'budget',currency_code:'MAD',fx_rate_to_base:'1',amount:'-500000'})],'planning.cash_flow_plan':[mk('f1','y25',{scenario_id:'plan',period_id:'p25',expected_date:'2025-01-04',flow_class:'operating',direction:'incoming',label:'Versement',amount:'20000',currency_code:'MAD',fx_rate_to_base:'1'}),mk('f2','y25',{scenario_id:'plan',period_id:'p25',expected_date:'2025-01-12',flow_class:'operating',direction:'outgoing',label:'Paiement',amount:'10000',currency_code:'MAD',fx_rate_to_base:'1'})],'valuation.model':[mk('model','y25',{code:'DCF-01',scenario_id:'plan',period_id:'p25',method:'dcf',version_no:1,valuation_date:'2024-12-31',discount_rate:'0.1',terminal_growth_rate:'0.02',terminal_method:'gordon',net_debt:'200000',non_operating_assets:'0',risk_free_rate:'0.04',beta:'1.2',equity_risk_premium:'0.05',specific_risk_premium:'0.01',cost_of_debt:'0.06',effective_tax_rate:'0.25',equity_weight:'0.6',debt_weight:'0.4'})]};S.prefs.company='co';S.prefs.year='y25';render()}''')
    pg.locator('#side [data-id=planning]').click();pg.locator('#plScenario').select_option('plan')
    for pid in ['p25','p26']:pg.locator(f'[data-pl-period={pid}]').check()
    def edit(id,vals):
        pg.locator(f'[data-action=plEdit][data-id={id}]').click()
        for k,v in vals.items():pg.locator(f'[data-pl-input={k}]').fill(str(v))
        pg.locator('#plJust').fill('Hypothèse fictive de recette');pg.locator('[data-action=plApply]').click()
    edit('opening',dict(OPEN_FIXED=400000,OPEN_BFR=100000,OPEN_CASH=20000,OPEN_DEBT=200000,OPEN_EQUITY=320000))
    a=dict(SALES=500000,CASH_COST=350000,DEPR=20000,INTEREST=10000,TAX_RATE='.25',END_BFR=110000,CAPEX=30000,DEBT_DRAW=40000,DEBT_REPAY=20000,EQUITY_IN=0,DIVIDENDS=10000)
    # Input syntax is explicit, not a missing zero or a leading decimal point.
    a['TAX_RATE']='0,25';edit('p25',a);assert pg.evaluate('plRun().periods[0].out.net')==900000000
    a['END_BFR']=120000;edit('p26',a);assert pg.evaluate('plRun().periods[1].out.cash')==1800000000
    assert pg.evaluate("plInputs(plCurrent()).length")==27
    def capture(name):
        pg.evaluate("document.querySelector('#main').scrollTop=0");pg.screenshot(path=str(root/'docs'/name))
    capture('planning_business.png');
    with pg.expect_download() as dl:pg.locator('[data-action=plExport][data-id=model]').click()
    data=list(csv.DictReader(dl.value.path().open(encoding='utf-8-sig'),delimiter=';'));assert len(data)==36;assert any(r['Indicateur'].startswith('cash') and r['Valeur']=='180000' for r in data)
    def tab(t):pg.locator(f'[data-action=plTab][data-id={t}]').click()
    tab('valuation');pg.locator('#plVal').select_option('model');pg.locator('[data-action=plFCFF]').click();assert pg.evaluate("plModelFlows(plModel()).length")==2;assert pg.evaluate("plValResult().ev")>0;capture('planning_valuation.png');pg.locator('[data-action=plFCFF]').click();assert pg.evaluate("plModelFlows(plModel()).length")==2
    tab('budget');pg.locator('#plPeriod').select_option('p25');pg.locator('#plBalance').select_option('snap');assert pg.evaluate("plBudgetData().lines.find(x=>x.code==='7111').delta")==-500000000;assert pg.evaluate("plBudgetData().lines.find(x=>x.code==='6111').delta")==None;capture('planning_budget.png')
    tab('cash');pg.locator('#plCashDate').fill('2025-01-01');pg.locator('#plCashOpening').fill('20000');pg.locator('#plCashConfirm').check();pg.locator('[data-action=plCashCalc]').click();assert pg.evaluate('plCashResult().weeks.at(-1).close')==300000000;capture('planning_cash.png')
    tab('debt');
    for k,v in {'principal':'120000','rate':'0.06','months':'12','first':'2025-01-31'}.items():pg.locator(f'[data-pl-debt={k}]').fill(v)
    pg.locator('[data-action=plDebtCalc]').click();assert pg.evaluate('plDebtResult().at(-1).balance')==0;capture('planning_debt.png')
    tab('model');pg.locator('[data-action=plRevision]').click();assert pg.evaluate('plCurrent().values.revision')=='2';assert pg.evaluate('plInputs(plCurrent()).length')==27;assert pg.evaluate('plRun().periods[1].out.cash')==1800000000
    edit('p26',{'SALES':'600000','CASH_COST':'350000','DEPR':'20000','INTEREST':'10000','TAX_RATE':'0.25','END_BFR':'120000','CAPEX':'30000','DEBT_DRAW':'40000','DEBT_REPAY':'20000','EQUITY_IN':'0','DIVIDENDS':'10000'});assert pg.evaluate('plRun().periods[1].out.cash')==2550000000
    tab('simulation');
    for k,v in {'iterations':'100','seed':'42','sales_min':'-0.2','sales_mode':'0','sales_max':'0.2','cost_min':'-0.1','cost_mode':'0','cost_max':'0.2'}.items():pg.locator(f'[data-pl-sim={k}]').fill(v)
    pg.locator('[data-action=plSimCalc]').click();assert pg.evaluate('plSimResult.paths.length')==100;assert pg.evaluate('plSimResult.cash.p05<plSimResult.cash.p95');capture('planning_simulation.png')
    with pg.expect_download() as dl:pg.locator('[data-action=plExport][data-id=simulation]').click()
    data=list(csv.DictReader(dl.value.path().open(encoding='utf-8-sig'),delimiter=';'));assert len(data)==100;assert data[0]['Graine']=='42'
    tab('compare');pg.locator('#plOther').select_option('plan');assert 'Comparaison de deux versions' in pg.locator('#main').inner_text();capture('planning_scenarios.png')
    pg.locator('#side [data-id="module:fpna"]').click();assert pg.locator('#main [data-id=planning]').count()==1
    assert not errors,errors;print('PASS browser planning matrix, cross-year input, model output, CSV, FCFF handoff without overwrite, variance, 13-week cash, debt, revision and comparison.');b.close()

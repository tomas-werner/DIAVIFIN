"""Browser recipe for the V1.0 RC1 review screens; wholly fictional inputs."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import csv, shutil, sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.collaboration import record_map
from backend.review_controls import validate_review, group
root=Path(__file__).resolve().parent.parent
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True,args=['--no-sandbox'])
 try:
    pg=b.new_context(viewport={'width':1440,'height':1000},accept_downloads=True).new_page();pg.set_default_timeout(6000);errors=[];pg.on('pageerror',lambda e:errors.append(str(e)));pg.on('dialog',lambda d:d.accept());pg.set_content((root/'DIAVIFIN.html').read_text());pg.wait_for_selector('text=Bienvenue dans DIAVIFIN')
    pg.evaluate('''()=>{const mk=(id,v,y='fy')=>({id,company:'co',year:y,values:v,status:'draft',created:now(),updated:now(),version:1});S=EMPTY();S.rows={'core.company':[mk('co',{code:'DEMO',legal_name:'Société fictive de recette',currency_code:'MAD'},'')],'core.fiscal_year':[mk('fy',{label:'2026',start_date:'2026-01-01',end_date:'2026-12-31'},'')],'core.period':[mk('p',{fiscal_year_id:'fy',label:'2026',period_type:'year',start_date:'2026-01-01',end_date:'2026-12-31'})],'tax.obligation':[mk('ob',{tax_code:'TVA',regime:'Test',frequency:'Test',valid_from:'2026-01-01'})],'tax.return_header':[mk('tr',{period_id:'p',obligation_id:'ob',reference:'Déclaration test',filing_due_date:'2026-11-20',filed_on:'2026-11-21'})],'tax.tax_payment':[mk('pay',{period_id:'p',obligation_id:'ob',return_id:'tr',due_date:'2026-11-22',expected_amount:'1200',paid_amount:'400',paid_on:'2026-11-23'})],'legal.compliance_obligation':[mk('leg',{label:'Renouvellement fictif',obligation_type:'Test',due_on:'2026-12-05'})]};S.prefs.company='co';S.prefs.year='fy';render()}''')
    pg.locator('#side [data-id=reviewcenter]').click();pg.locator('#rvAsOf').fill('2026-11-30');pg.locator('#rvAsOf').dispatch_event('change')
    def tab(t):pg.locator(f'[data-action=rvTab][data-id={t}]').click()
    def new(code,values):
        pg.locator(f'[data-action=rvNew][data-id="{code}"]').click()
        for k,v in values.items():
            loc=pg.locator(f'#entryForm [data-field="{k}"]')
            if loc.evaluate('(e)=>e.tagName')=='SELECT':loc.select_option(v)
            else:loc.fill(str(v))
        pg.locator('#dialog [data-action=save]').click()
        assert not pg.locator('#overlay').evaluate("e=>e.classList.contains('show')"),pg.locator('#formErrors').inner_text()
    def shot(name):pg.evaluate("document.querySelector('#main').scrollTop=0");pg.screenshot(path=str(root/'docs'/name))
    new('risk.register',dict(code='R1',label='Tension de liquidité',category='Trésorerie',probability='0.8',impact_level='5',residual_probability='0.3',residual_impact_level='3',residual_impact_amount='1000',appetite_threshold='250'))
    assert pg.evaluate('rvRisk()[0].score')==20 and pg.evaluate('rvRisk()[0].residual')==6
    assert pg.evaluate('rvRisk()[0].above_appetite') is True
    new('risk.register',dict(code='R2',label='Écart documentaire',category='Opérationnel'))
    assert pg.evaluate('rvRisk()[1].score') is None;shot('review_risk.png')
    pg.locator('[data-action=rvHeat][data-id="0|4|5"]').click();assert 'Tension de liquidité' in pg.locator('#dialog').inner_text();pg.locator('#dialog [data-action=close]').first.click()
    tab('score');new('risk.scorecard',dict(model_code='M1',label='Score interne',methodology='Note attribuée par l’analyste',version_no=1));new('risk.score_criterion',dict(indicator_code='MARGE',weight='0.6',score_value='80'));assert pg.evaluate("RV.scorecard(scoped('risk.score_criterion')).value") is None
    new('risk.score_criterion',dict(indicator_code='LIQUIDITE',weight='0.4',score_value='40'));assert pg.evaluate("RV.scorecard(scoped('risk.score_criterion')).value")==64;shot('review_score.png')
    tab('calendar');a=pg.evaluate('rvCalendarData()');assert any(x['status']=='Clôturé en retard' for x in a);assert any(x['remaining']==800 and 'Partiel' in x['status'] for x in a);shot('review_calendar.png')
    with pg.expect_download() as dl:pg.locator('[data-action=rvExport][data-id=calendar]').click()
    assert len(list(csv.DictReader(dl.value.path().open(encoding='utf-8-sig'),delimiter=';')))==3
    print('PASS risk, scoring and calendar',flush=True);tab('group');common=dict(group_code='GROUPE',source_reference='Liasse fictive V1',assets='1000',liabilities='600',equity='400',revenue='500',expenses='400',internal_receivables='200',internal_payables='100',internal_revenue='150',internal_expenses='100')
    new('local.group_package',dict(common,entity_code='A',entity_label='Alpha'));new('local.group_package',dict(common,entity_code='B',entity_label='Beta'));print('PASS two packages',flush=True)
    new('local.group_elimination',dict(reference='EL-1',entity_a='A',entity_b='B',kind='balance',amount='100'));new('local.group_elimination',dict(reference='EL-2',entity_a='A',entity_b='B',kind='income',amount='75'))
    print('PASS group entry',flush=True);g=pg.evaluate('rvGroupData()');assert g['valid'] and g['net']['assets']==19000000 and g['net']['balance_gap']==0 and g['net']['revenue']==9250000
    shot('review_group.png');current=pg.evaluate('S');validate_review({},record_map(current));ps=current['rows']['local.group_package'];es=current['rows']['local.group_elimination'];assert group(ps,es,'MAD')['net']==g['net']
    with pg.expect_download() as dl:pg.locator('[data-action=rvExport][data-id=group]').click()
    assert len(list(csv.DictReader(dl.value.path().open(encoding='utf-8-sig'),delimiter=';')))==10
    tab('mitigation');assert 'Plans de mitigation' in pg.locator('#main').inner_text();tab('release');assert 'candidate de recette' in pg.locator('#main').inner_text()
    assert not errors,errors;print('PASS RC1 UI: risk creation, heatmap, missing values, scoring, tax/legal calendar, group package and eliminations, exports, server/browser parity.')
 finally:b.close()

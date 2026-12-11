"""Browser-only synthetic form contract; no real backend/database or user data."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
WID='00000000-0000-4000-8000-000000000001'
URL='http://diavifin.test/workspace/'+WID+'/budget-commitments'
DIGEST='a'*64

def main():
    html=(ROOT/'frontend'/'budget_commitments.html').read_text(encoding='utf-8')
    period=dict(id='p1',year_id='y1',period_type='month',start_date='2027-01-01',end_date='2027-01-31',label='Janvier')
    ctx=dict(revision=1,label='Synthetic',scenarios=[dict(id='s1',year_id='y1',start_date=period['start_date'],end_date=period['end_date'],label='Budget',revision=1,status='draft')],periods=[period],projects=[dict(id='pr1',code='P1')])
    ct=dict(id='ct1',reference='M01',start_date='2027-01-01',end_date=None,recorded_currency='MAD',recorded_amount='1000000',invoice_records=0,progress_records=0)
    source=dict(digest=DIGEST,revision=1,contracts=[ct],note='Synthetic',horizon_start=period['start_date'],horizon_end=period['end_date'],cutoff=period['end_date'],monthly=[],excluded_contracts={},budget_entered='1200000',actual_entered='100000',budget_missing_grains=0)
    requests=[]
    completion_requests=[]
    inventory=dict(digest='b'*64,actual_entered='100000',contracts=[dict(id='ct1',reference='M01',after_horizon=False)],
        lines=[dict(id='line1',date='2027-01-15',piece_reference='P1',account_code='6111000000',label='Charge',amount='100000')])
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page()
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        def route(r):
            u=r.request.url
            if u==URL:r.fulfill(status=200,content_type='text/html',body=html)
            elif u.endswith('/budget-builder'):r.fulfill(json=ctx)
            elif u.endswith('/budget-commitments/source'):r.fulfill(json=source)
            elif u.endswith('/budget-commitments/market-preview'):
                body=r.request.post_data_json;requests.append(body)
                r.fulfill(json=dict(report=dict(certificates=[],remaining_items=[]),documentary_comparison={},note='Synthetic response'))
            elif u.endswith('/budget-commitments/reconcile/source'):
                r.fulfill(json=inventory)
            elif u.endswith('/budget-commitments/completion-preview'):
                body=r.request.post_data_json;completion_requests.append(body)
                r.fulfill(json=dict(source_digest=DIGEST,inventory_digest=inventory['digest'],revision=1,
                    production_authorized=False,actuals_conserved=True,budget_entered='1200000',
                    actual_entered='100000',actual_assigned='100000',actual_unassigned='0',
                    remaining_market_commitments='400000',other_committed_cost='50000',
                    uncommitted_future_cost='100000',future_cost_estimate='550000',
                    cost_at_completion='650000',budget_available_before_uncommitted='650000',
                    variance_at_completion='550000',projected_overrun='0',markets=[],
                    budget_grid_complete=True,coverage_confirmed_by_operator=True,note='Synthetic'))
            else:r.fulfill(status=404,body='')
        page.route('**/*',route)
        page.goto(URL)
        page.locator('#filters').wait_for(state='visible')
        page.locator('#scenario').select_option('s1')
        page.locator('#project').select_option('pr1')
        page.locator('#cutoff').select_option('p1')
        page.locator('#load').click()
        page.locator('#source').wait_for(state='visible')
        page.locator('#detailTemplate').click()
        def draft():return json.loads(page.locator('#detailInput').input_value())
        assert draft()['revisions'][0]['items'][0]['unit_price_ht']=='1000'
        page.locator('#marketEditor [data-field="unit_price_ht"]').fill('1250,50')
        assert draft()['revisions'][0]['items'][0]['unit_price_ht']=='1250.50'
        page.locator('#marketEditor [data-add="advances"]').click()
        page.locator('#marketEditor [data-field="advance_no"]').first.fill('1')
        assert draft()['advances'][0]['advance_no']==1
        page.get_by_role('button',name='Supprimer Brouillon / Avances versées (hypothèses) 1',exact=True).click()
        assert draft()['advances']==[]
        page.locator('#detailRun').click()
        page.locator('#detailResult').wait_for(state='visible')
        assert requests[-1]['source_digest']==DIGEST
        assert requests[-1]['snapshot']['revisions'][0]['items'][0]['unit_price_ht']=='1250.50'
        assert requests[-1]['snapshot']['certificates'][0]['adjustments'][0]['advance_no'] is None
        page.locator('#marketEditor [data-field="period_quantity"]').fill('301')
        assert page.locator('#detailResult').is_hidden()
        page.locator('#detailFile').set_input_files(dict(name='invalid.json',mimeType='application/json',buffer=b'{"unknown":true}'))
        page.wait_for_function("document.querySelector('#message').textContent.includes('Import refusé')")
        assert draft()['certificates'][0]['lines'][0]['period_quantity']=='301'
        saved=draft()
        page.locator('#detailFile').set_input_files(dict(name='draft.json',mimeType='application/json',buffer=json.dumps(saved).encode()))
        page.wait_for_function("document.querySelector('#message').textContent.includes('Brouillon chargé')")
        assert draft()==saved
        page.locator('#detailContract').select_option('')
        assert draft()['revisions']==[]
        page.locator('#reconcileRefresh').click()
        page.locator('#reconcileForm').wait_for(state='visible')
        page.locator('#reconcileEnvelopes input').fill('500000')
        page.locator('#reconcileEnvelopes textarea').fill('Synthetic envelope')
        page.locator('#reconcileLines select').select_option('ct1')
        page.locator('#completionOther').fill('50000')
        page.locator('#completionOtherReason').fill('Synthetic other')
        page.locator('#completionFuture').fill('100000')
        page.locator('#completionFutureReason').fill('Synthetic future')
        page.locator('#completionCoverageReason').fill('Synthetic assumptions')
        page.locator('#completionCoverage').check()
        page.locator('#completionCalculate').click()
        page.locator('#completionResult').wait_for(state='visible')
        assert '650000' in page.locator('#completionMetrics').inner_text()
        assert completion_requests[-1]['inventory_digest']==inventory['digest']
        assert completion_requests[-1]['assignments']==[dict(line_id='line1',contract_id='ct1')]
        assert completion_requests[-1]['coverage_confirmed'] is True
        page.locator('#completionFuture').fill('120000')
        assert page.locator('#completionResult').is_hidden()
        assert not page.locator('#completionCoverage').is_checked()
        page.locator('#project').select_option('')
        assert page.locator('#completionResult').is_hidden()
        assert page.locator('#completionFuture').input_value()==''
        assert not errors, errors
        browser.close()
    print('PASS synthetic market editor browser contract')

if __name__=='__main__':main()

"""Synthetic browser contract for detailed property forecast and assumption freshness."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
WID='00000000-0000-4000-8000-000000000001'
URL='http://diavifin.test/workspace/'+WID+'/cost-price'
SOURCE='a'*64
COST='b'*64
DETAIL='c'*64
FORECAST='d'*64


def main():
    html=(ROOT/'frontend'/'cost_price.html').read_text(encoding='utf-8')
    period=dict(id='p1',year_id='y1',period_type='month',start_date='2026-01-01',end_date='2026-01-31',label='Janvier')
    ctx=dict(revision=1,label='Synthetic',scenarios=[dict(id='s1',year_id='y1',start_date=period['start_date'],end_date=period['end_date'],label='Budget',revision=1)],periods=[period],projects=[dict(id='pr1',code='P1')])
    unit=dict(id='u1',code='A1',program_id='pg1',building='A',unit_type='Apartment',surface='100')
    src=dict(digest=SOURCE,project_id='pr1',accounts=[dict(id='a1',code='6111000000',name='Synthetic')],
             projects=ctx['projects'],lines=[dict(id='l1',date='2026-01-15',account_code='6111000000',project_id='pr1',amount='100')],
             capital_movements=[],property_units=[unit],property_issues=[])
    cost=dict(digest=COST,project_cost='100',total_selected_cost='100',total_allocated='100',unassigned_cost='0',excluded_charge_total='0',
              projects=[dict(id='pr1',code='P1',allocated_cost='100')],categories=[dict(category='construction',amount='100')],centers=[],
              unit_result=None,excluded=[],unassigned=[],note='Synthetic',stock_movement_count=0,capex_movement_count=0,
              allocations=[dict(line_id='l1',project_id='pr1',basis='direct_project',category='construction',account_code='6111000000',amount='100')])
    detail=dict(digest=DETAIL,source_digest=SOURCE,cost_digest=COST,project_id='pr1',project_cost='100',
                project_cost_conserved=True,category_costs_conserved=True,production_authorized=False,
                buildings=[dict(program_id='pg1',building='A',unit_count=1,direct_cost='100',distributed_cost='0',allocated_cost='100')],
                units=[dict(unit, direct_cost='100',distributed_cost='0',allocated_cost='100',
                            categories=[dict(category='construction',direct_cost='100',distributed_cost='0',amount='100')])],
                missing_building_count=0,note='Synthetic')
    forecast_source=dict(digest=FORECAST,cost_report_digest=COST,cost_source_digest=SOURCE,production_authorized=False,
                         actual_selected_cost='100',cutoff=period['end_date'],annual_horizon_budget_reference='120',
                         reconciliation_status='synthetic',contracts=[dict(id='ct1',reference='M01',reference_hint=None)],
                         unit_plan=dict(detail_digest=DETAIL,basis='unit',units=[unit]))
    estimate=dict(code='A1',program_id='pg1',building='A',unit_count=1,direct_cost='100',distributed_cost='0',
                  selected_cost='100',complementary_cost='20',remaining_cost='30',cost_at_completion='150',
                  revenue_ht='200',margin='50',margin_pct='25')
    requests=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page(accept_downloads=True)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))

        def route(r):
            u=r.request.url
            if u==URL:r.fulfill(status=200,content_type='text/html',body=html)
            elif u.endswith('/budget-builder'):r.fulfill(json=ctx)
            elif u.endswith('/cost-price/source'):r.fulfill(json=src)
            elif u.endswith('/cost-price/calculate'):r.fulfill(json=cost)
            elif u.endswith('/cost-price/unit-detail'):
                q=r.request.post_data_json
                assert q['unit_assignments']==[dict(line_id='l1',unit_id='u1',justification='Synthetic direct')]
                assert q['category_bases']==[]
                r.fulfill(json=detail)
            elif u.endswith('/cost-price/forecast/source'):
                q=r.request.post_data_json
                assert q['detailed_units']['detail_digest']==DETAIL
                assert q['detailed_units']['future_basis']=='unit'
                r.fulfill(json=forecast_source)
            elif u.endswith('/cost-price/forecast/calculate'):
                q=r.request.post_data_json
                requests.append(q)
                r.fulfill(json=dict(source_digest=FORECAST,detail_digest=DETAIL,production_authorized=False,
                                    historical_unit_costs_reused=True,metrics=dict(cost_at_completion='150',forecast_margin='50'),
                                    unit_estimates=[estimate],building_estimates=[estimate],issues=[],note='Synthetic'))
            else:r.fulfill(status=404,body='')
        page.route('**/*',route)
        page.goto(URL)
        page.locator('#scenario').select_option('s1')
        page.locator('#project').select_option('pr1')
        page.locator('#cutoff').select_option('p1')
        page.locator('#load').click()
        page.locator('#source').wait_for(state='visible')
        page.locator('#rules select').select_option('construction')
        page.locator('#rules textarea').fill('Synthetic class')
        page.locator('#calculate').click()
        page.locator('#unitDetailPanel').wait_for(state='visible')
        assert page.locator('#forecastDetailOption').is_disabled()
        page.locator('#unitDirect select').select_option('u1')
        page.locator('#unitDirect textarea').fill('Synthetic direct')
        page.locator('#unitDetailCalculate').click()
        page.locator('#unitDetailResult').wait_for(state='visible')
        page.locator('#forecastMode').select_option('detail')
        page.locator('#forecastFutureBasis').select_option('unit')
        page.locator('#forecastFutureReason').fill('Synthetic future')
        page.locator('#forecastLoad').click()
        page.locator('#forecastForm').wait_for(state='visible')
        page.locator('#forecastRef').fill('Synthetic forecast')
        page.locator('#forecastEnd').fill('2026-12-31')
        page.locator('#forecastPast').fill('20')
        page.locator('#forecastPastReason').fill('Synthetic past')
        page.locator('#forecastBudget').fill('150')
        page.locator('#forecastBudgetReason').fill('Synthetic budget')
        page.locator('#forecastContracts input').fill('30')
        page.locator('#forecastContracts textarea').fill('Synthetic contract')
        for field in page.locator('#forecastOther input').all():field.fill('0')
        for field in page.locator('#forecastOther textarea').all():field.fill('Synthetic zero')
        page.locator('#forecastRevenue input').fill('200')
        page.locator('#forecastCoverage').check()
        page.locator('#forecastCalculate').click()
        page.locator('#forecastBuildingPanel').wait_for(state='visible')
        assert requests[-1]['coverage_confirmed'] is True
        assert requests[-1]['detailed_units']['detail_digest']==DETAIL
        assert requests[-1]['source_digest']==FORECAST
        assert '150' in page.locator('#forecastBuildings').inner_text()
        with page.expect_download() as downloaded:page.locator('#forecastExport').click()
        saved=json.loads(Path(downloaded.value.path()).read_text(encoding='utf-8'))
        assert saved['assumptions']==requests[-1]
        assert saved['source']['digest']==FORECAST
        assert saved['result']['detail_digest']==DETAIL
        page.locator('#forecastPast').fill('25')
        assert not page.locator('#forecastCoverage').is_checked()
        assert page.locator('#forecastResult').is_hidden()
        page.locator('#forecastCoverage').check()
        page.locator('#forecastContracts input').fill('35')
        assert not page.locator('#forecastCoverage').is_checked()
        page.locator('#forecastCoverage').check()
        page.locator('#forecastRevenue input').fill('210')
        assert not page.locator('#forecastCoverage').is_checked()
        page.locator('#forecastCoverage').check()
        page.locator('#forecastFutureBasis').select_option('m2')
        assert page.locator('#forecastForm').is_hidden()
        assert not page.locator('#forecastCoverage').is_checked()
        page.locator('#unitDirect textarea').fill('Changed assignment')
        assert page.locator('#forecastDetailOption').is_disabled()
        assert page.locator('#forecastMode').input_value()==''
        assert not errors,errors
        browser.close()
    print('PASS detailed property forecast browser contract')


if __name__=='__main__':main()

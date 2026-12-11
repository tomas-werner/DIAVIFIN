"""Browser contract for the read-only multisociety budget workbench."""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
URL='http://diavifin.test/group-budget'
DIGEST='a'*64
WIDS=['00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002']


def main():
    html=(ROOT/'frontend'/'group_budget.html').read_text(encoding='utf-8')
    period=dict(id='p1',year_id='fy',period_type='month',start_date='2026-03-01',end_date='2026-03-31',label='March')
    scenario=dict(id='b',year_id='fy',start_date=period['start_date'],end_date=period['end_date'],label='Budget',revision=1,status='draft')
    summary=dict(category='charges',member_count=2,grain_count=2,rolling_missing_count=2,
        budget_entered='300',actual_entered=None,forecast_entered='330',rolling_forecast_entered=None,
        budget_members=2,actual_members=0,forecast_members=2,rolling_forecast_members=0,
        budget_count=2,actual_count=0,forecast_count=2,rolling_forecast_count=0,
        actual_delta=None,forecast_delta='30',rolling_delta=None,actual_delta_pct=None,
        forecast_delta_pct='10',rolling_delta_pct=None,actual_delta_count=0,forecast_delta_count=2,rolling_delta_count=0)
    detail=[dict(workspace_id=w,month_key=period['start_date'],account_code='6111000000',account_name='Expense',budget='100',actual=None,forecast='110',actual_line_ids='[]') for w in WIDS]
    members=[dict(workspace_id=w,workspace_label='Company '+str(i),entity_key='CO'+str(i),revision=1,budget_scenario_id='b',forecast_scenario_id='f',budget_scenario_revision=1,forecast_scenario_revision=1,budget_scenario_status='draft',forecast_scenario_status='draft',source_digest=DIGEST) for i,w in enumerate(WIDS,1)]
    data=dict(kind='group_budget',production_authorized=False,digest=DIGEST,tables=dict(
        Source=[dict(group_label='Synthetic',member_count=2,start_date=period['start_date'],end_date=period['end_date'],actual_through=period['end_date'],budget_scope='working',intercompany_eliminated=False)],
        Members=members,Periods=[dict(month_key=period['start_date'],start_date=period['start_date'],end_date=period['end_date'],actual_in_scope=True)],
        BudgetDetail=detail,GroupTotals=[dict(summary,horizon=h) for h in ('full_horizon','year_to_date')],
        GroupMonthly=[dict(summary,month_key=period['start_date'])],
        MemberMonthly=[dict(summary,workspace_id=w,month_key=period['start_date']) for w in WIDS],ActualExclusions=[]))
    requests=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page(accept_downloads=True)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def route(r):
            u=r.request.url
            if u==URL:r.fulfill(content_type='text/html',body=html)
            elif u.endswith('/group-budget/workspaces'):
                r.fulfill(json=[dict(id=w,label='Company '+str(i)) for i,w in enumerate(WIDS,1)])
            elif u.endswith('/budget-builder'):
                r.fulfill(json=dict(revision=1,label='Synthetic',scenarios=[scenario,dict(scenario,id='f',label='Forecast')],periods=[period]))
            elif u.endswith('/group-budget/report'):
                q=r.request.post_data_json;requests.append(q)
                assert [x['workspace_id'] for x in q['members']]==WIDS
                assert all(x['actual_through_period_id']=='p1' for x in q['members'])
                assert q['confirm_scope'] and q['confirm_policies']
                r.fulfill(json=data)
            elif u.endswith('/group-budget/export'):
                q=r.request.post_data_json
                assert q==dict(requests[-1],expected_digest=DIGEST,format='csv')
                r.fulfill(content_type='application/zip',body=b'synthetic')
            else:r.abort()
        page.route('**/*',route);page.goto(URL)
        page.locator('.member').nth(1).wait_for()
        assert page.locator('#calculate').is_disabled()
        page.locator('#groupLabel').fill('Synthetic')
        page.locator('#scopeReference').fill('Synthetic reference')
        for i,w in enumerate(WIDS):
            m=page.locator('.member').nth(i)
            m.locator('.workspace').select_option(w)
            m.locator('.budget option[value="b"]').wait_for(state='attached')
            m.locator('.entity').fill('CO'+str(i+1))
            m.locator('.budget').select_option('b');m.locator('.forecast').select_option('f')
            m.locator('.cutoff').select_option('p1')
        page.locator('#confirmScope').check();page.locator('#confirmPolicies').check()
        page.locator('#calculate').click();page.locator('#result').wait_for(state='visible')
        assert '330' in page.locator('#cards').inner_text()
        assert '—' in page.locator('#cards').inner_text()
        page.locator('#filterMember').select_option(WIDS[0])
        assert '1–1 / 1' in page.locator('#pageInfo').inner_text()
        with page.expect_download() as downloaded:page.locator('#bi').click()
        assert downloaded.value.suggested_filename.endswith('.zip')
        page.locator('#confirmScope').uncheck()
        assert page.locator('#result').is_hidden() and page.locator('#calculate').is_disabled()
        page.locator('#confirmScope').check();page.locator('.entity').nth(1).fill('CO1')
        assert not page.locator('#confirmPolicies').is_checked()
        page.locator('#confirmScope').check();page.locator('#confirmPolicies').check()
        assert page.locator('#calculate').is_disabled()
        assert len(requests)==1 and not errors,errors
        browser.close()
    print('PASS group budget browser: sources, partial amounts, filters, full export, confirmation invalidation')


if __name__=='__main__':main()

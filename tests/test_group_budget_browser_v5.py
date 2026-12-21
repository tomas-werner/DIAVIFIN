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
    members=[dict(workspace_id=w,company_id='company-'+str(i),workspace_label='Company '+str(i),entity_key='CO'+str(i),revision=1,budget_scenario_id='b',forecast_scenario_id='f',budget_scenario_revision=1,forecast_scenario_revision=1,budget_scenario_status='draft',forecast_scenario_status='draft',source_digest=DIGEST) for i,w in enumerate(WIDS,1)]
    data=dict(kind='group_budget',production_authorized=False,digest=DIGEST,tables=dict(
        Source=[dict(group_label='Synthetic',member_count=2,start_date=period['start_date'],end_date=period['end_date'],actual_through=period['end_date'],budget_scope='working',intercompany_eliminated=False)],
        Members=members,Periods=[dict(month_key=period['start_date'],start_date=period['start_date'],end_date=period['end_date'],actual_in_scope=True)],
        BudgetDetail=detail,GroupTotals=[dict(summary,horizon=h) for h in ('full_horizon','year_to_date')],
        GroupMonthly=[dict(summary,month_key=period['start_date'])],
        MemberMonthly=[dict(summary,workspace_id=w,month_key=period['start_date']) for w in WIDS],ActualExclusions=[]))
    requests=[]
    ic_requests=[]
    ih_requests=[]
    history_available=False
    can_save=False
    scope=[dict(workspace_id=w,company_id='company-'+str(i),budget_scenario_id='b',forecast_scenario_id='f',actual_through_period_id='p1',budget_scope='working') for i,w in enumerate(WIDS,1)]
    def receipt(n):
        return dict(scope_key='e'*64,version_no=n,receipt_digest=str(n)*64,previous_digest=str(n-1)*64 if n>1 else None,actor_id='synthetic',created_at='2026-03-31T12:00:00+00:00',reference='Synthetic V'+str(n),report_digest='d'*64,historical=True,source_freshness_verified=False,production_authorized=False)
    versions=[receipt(1)]
    rev=dict(detail[0],account_code='7111000000',account_name='Sales',budget='-100',line_key='b'*64)
    exp=dict(detail[1],budget='100',line_key='c'*64)
    def adjusted(q):
        matched=bool(q['matches'])
        rows=[dict(x,gross_budget=x['budget'],eliminated_budget='0') for x in (rev,exp)]
        if matched:
            rows[0].update(budget='-75',eliminated_budget='25')
            rows[1].update(budget='75',eliminated_budget='25')
        totals=[dict(x) for x in data['tables']['GroupTotals']]
        net=[dict(x,budget_entered='275') if matched else dict(x) for x in totals]
        monthly=data['tables']['GroupMonthly']
        matches=[dict(q['matches'][0],month_key=period['start_date'],revenue_workspace_id=WIDS[0],expense_workspace_id=WIDS[1],difference='0',eliminated='25',status='matched_declared')] if matched else []
        return dict(kind='group_budget_adjusted',production_authorized=False,digest='d'*64,note='Synthetic only',tables=dict(
            Source=[dict(gross_digest=DIGEST,intercompany_eliminated=matched,applied_count=int(matched),difference_count=0)],
            Members=members,AdjustedDetail=rows,Matches=matches,GrossGroupTotals=totals,NetGroupTotals=net,
            GrossGroupMonthly=monthly,NetGroupMonthly=[dict(x,budget_entered='275') if matched else dict(x) for x in monthly]))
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
            elif u.endswith('/group-budget/intercompany/history'):
                q=r.request.post_data_json;ih_requests.append(q)
                assert q==dict(members=scope)
                if not history_available:r.fulfill(status=404,json={'detail':'Not Found'})
                else:r.fulfill(json=dict(scope=scope,head_version=len(versions),versions=versions[::-1],can_save=can_save,source_freshness_verified=False,production_authorized=False))
            elif u.endswith('/group-budget/intercompany/save'):
                q=r.request.post_data_json;ih_requests.append(q)
                assert can_save and q==dict(adjustment=ic_requests[-1],reference='Synthetic V2',expected_version=1,preview_digest='d'*64)
                versions.append(receipt(2));r.fulfill(json=dict(receipt=versions[-1],scope=scope,production_authorized=False))
            elif u.endswith('/group-budget/intercompany/load'):
                assert r.request.post_data_json==dict(members=scope,version_no=2)
                r.fulfill(json=dict(receipt=versions[-1],scope=scope,assumptions=ic_requests[-1],report=adjusted(ic_requests[-1]),source_freshness_verified=False,production_authorized=False))
            elif u.endswith('/group-budget/intercompany/compare-export'):
                q=r.request.post_data_json
                assert q==dict(members=scope,base_version=1,target_version=2,base_digest=versions[0]['receipt_digest'],
                               target_digest=versions[1]['receipt_digest'],format='csv')
                r.fulfill(content_type='application/zip',body=b'PK')
            elif u.endswith('/group-budget/intercompany/compare'):
                assert r.request.post_data_json==dict(members=scope,base_version=1,target_version=2)
                r.fulfill(json=dict(base=versions[0],target=versions[1],rows=[dict(table='NetGroupTotals',horizon='full_horizon',category='charges',metric='budget_entered',base='300',target='275',delta='-25'),dict(table='NetGroupTotals',horizon='full_horizon',category='charges',metric='actual_entered',base=None,target=None,delta=None)],source_freshness_verified=False,production_authorized=False))
            elif u.endswith('/group-budget/intercompany/report'):
                q=r.request.post_data_json;ic_requests.append(q)
                assert q['portfolio']==requests[-1] and q['gross_digest']==DIGEST
                if q['matches']:
                    assert q['confirm_reciprocity'] and q['matches'][0]['revenue_line_key']=='b'*64
                    assert q['matches'][0]['expense_line_key']=='c'*64
                r.fulfill(json=adjusted(q))
            elif u.endswith('/group-budget/intercompany/export'):
                assert r.request.post_data_json==dict(ic_requests[-1],expected_digest='d'*64,format='csv')
                r.fulfill(content_type='application/zip',body=b'synthetic')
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
        page.locator('#icLoad').click()
        page.locator('#icPanel').wait_for(state='visible')
        page.locator('#icRevCompany').select_option(WIDS[0])
        page.locator('#icExpCompany').select_option(WIDS[1])
        page.locator('#icRevLine').select_option('b'*64)
        page.locator('#icExpLine').select_option('c'*64)
        for key,value in [('icRef','IC1'),('icRevAmount','25'),('icExpAmount','25'),('icRevEvidence','S1'),('icExpEvidence','P1')]:
            page.locator('#'+key).fill(value)
        page.locator('#icAdd').click()
        assert page.locator('#icCalculate').is_disabled()
        page.locator('#icConfirm').check()
        page.locator('#icCalculate').click()
        page.locator('#icResult').wait_for(state='visible')
        assert '275' in page.locator('#icTotals').inner_text()
        assert '25' in page.locator('#icMatches').inner_text()
        with page.expect_download() as downloaded:page.locator('#icBI').click()
        assert downloaded.value.suggested_filename.endswith('.zip')
        # The operational server has no history route: fail closed.
        page.locator('#ihLoad').click()
        page.wait_for_function("document.getElementById('ihInfo').textContent.includes('indisponible')")
        assert page.locator('#ihPanel').is_hidden() and page.locator('#ihSave').is_disabled()
        history_available=True
        page.locator('#ihLoad').click()
        page.locator('#ihPanel').wait_for(state='visible')
        assert page.locator('#ihSave').is_disabled() and page.locator('#ihReference').is_disabled()
        can_save=True
        page.locator('#ihLoad').click()
        page.wait_for_function("!document.getElementById('ihReference').disabled")
        page.locator('#ihReference').fill('Synthetic V2')
        page.locator('#ihSave').click()
        page.wait_for_function("document.getElementById('ihInfo').textContent.includes('2 version(s)')")
        page.locator('#ihView').click()
        page.locator('#ihDetail').wait_for(state='visible')
        assert 'Synthetic V2' in page.locator('#ihDetailInfo').inner_text()
        assert 'S1' in page.locator('#ihMatches').inner_text()
        page.locator('#ihCompare').click()
        page.locator('#ihComparison').wait_for(state='visible')
        assert '-25' in page.locator('#ihCompareRows').inner_text() and '—' in page.locator('#ihCompareRows').inner_text()
        with page.expect_download() as dl:page.locator('#ihCsv').click()
        assert dl.value.suggested_filename=='DIAVIFIN_ecarts_V1_V2.zip'
        assert page.locator('#icResult').is_visible()
        page.locator('#icDrafts button').click()
        assert page.locator('#icResult').is_hidden() and page.locator('#icCalculate').is_disabled()
        assert not page.locator('#icConfirm').is_checked()
        page.locator('#confirmScope').uncheck()
        assert page.locator('#icPanel').is_hidden() and page.locator('#ihPanel').is_hidden()
        assert page.locator('#result').is_hidden() and page.locator('#calculate').is_disabled()
        page.locator('#confirmScope').check();page.locator('.entity').nth(1).fill('CO1')
        assert not page.locator('#confirmPolicies').is_checked()
        page.locator('#confirmScope').check();page.locator('#confirmPolicies').check()
        assert page.locator('#calculate').is_disabled()
        assert len(requests)==1 and not errors,errors
        browser.close()
    print('PASS group budget browser: sources, partial amounts, filters, full export, confirmation invalidation')


if __name__=='__main__':main()

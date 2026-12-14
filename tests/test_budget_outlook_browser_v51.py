"""Synthetic browser contract, no company data."""
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
URL='http://diavifin.test/api/recipe/normalized-budget/outlook/dashboard'

def main():
    html=(ROOT/'frontend/recipe/budget_outlook.html').read_text(encoding='utf-8')
    js=(ROOT/'frontend/recipe/budget_outlook.js').read_text(encoding='utf-8')
    sid='999999999999999991'
    series=('budget_initial','budget_revised','actual','forecast')
    pairs=('revision','actual_initial','actual_revised','forecast_initial','forecast_revised','forecast_actual')
    def row(ac,project,values):
        return dict(account_code=ac,project_code=project,cost_center_code=None,**dict(zip(series,values)),
                    deltas={k:dict(amount=None,pct=None) for k in pairs})
    rows=[row('6111000000','<img src=x>',('200.00','225.00','270.00','285.00')),
          row('6122000000',None,('0.00','0.00','0.00','0.00')),
          row('6133000000','P',('50.00','75.00',None,None))]
    rows[0]['deltas']['actual_revised']=dict(amount='45.00',pct='20.00')
    rows[1]['deltas']['actual_revised']=dict(amount='0.00',pct=None)
    report=dict(company_id='1',period='2028-01-01',currency='MAD',signed_convention='debit_minus_credit',
                source_revision=1,revision=2,scenario_ids=[sid,'3','4'],cycles=[1,1,1],fingerprint='a'*64,
                ledger_fingerprint='b'*64,production_authorized=False,actual_completeness_confirmed=False,
                grain_count=len(rows),rows=rows,
                observed_totals={k:dict(grains=2,amount=v) for k,v in zip(series,('250.00','300.00','270.00','285.00'))},
                common_totals=dict(matched_grains=2,**dict(zip(series,('200.00','225.00','270.00','285.00')))),
                pair_totals={k:dict(matched_grains=2,target='270.00',base='225.00',amount='45.00',pct='20.00') for k in pairs})
    calls=[];mode={'value':'ok'}
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page(viewport={'width':390,'height':844})
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def route(r):
            if r.request.url==URL:r.fulfill(status=200,content_type='text/html',body=html)
            elif r.request.url==URL+'.js':r.fulfill(status=200,content_type='text/javascript',body=js)
            elif r.request.url==URL.rsplit('/',1)[0]+'/summary':
                q=r.request.post_data_json;calls.append(q)
                assert q['scenario_id']==int(sid) and q['plan_type']=='budget'
                if mode['value']=='denied':r.fulfill(status=403,json={'detail':'refused'})
                else:r.fulfill(json={'recipe_only':True,'result':report})
            else:r.fulfill(status=404,body='')
        page.route('**/*',route);page.goto(URL)
        for k,v in {'company':'1','initial':sid,'initialCycle':'1','revised':'3','revisedCycle':'1',
                    'forecast':'4','forecastCycle':'1','period':'2028-01'}.items():page.locator('#'+k).fill(v)
        page.locator('#load').click();page.locator('#result').wait_for(state='visible')
        assert page.locator('#detail tbody tr').count()==3
        assert page.locator('#detail img').count()==0
        assert '<img src=x>' in page.locator('#detail').inner_text()
        assert '45,00' in page.locator('#detail').inner_text()
        assert '0,00' in page.locator('#detail').inner_text()
        before=page.locator('#observed').inner_text()
        page.locator('#coverageFilter').select_option('common')
        assert page.locator('#detail tbody tr').count()==2
        page.locator('#coverageFilter').select_option('missing')
        assert page.locator('#detail tbody tr').count()==1
        assert '—' in page.locator('#detail').inner_text()
        assert page.locator('#observed').inner_text()==before
        page.locator('#period').fill('2028-02');assert page.locator('#result').is_hidden()
        page.locator('#period').fill('2028-01')
        mode['value']='denied';page.locator('#load').click()
        page.wait_for_function("document.querySelector('#message').textContent.includes('403')")
        assert page.locator('#result').is_hidden() and page.locator('#detail tbody tr').count()==0
        assert len(calls)==2 and not errors,errors
        assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
        browser.close()
    print('PASS outlook browser: identifier, filters, null/zero, safe DOM and stale response')

if __name__=='__main__':main()

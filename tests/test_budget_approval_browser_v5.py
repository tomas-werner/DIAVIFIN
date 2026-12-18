"""Synthetic browser contract for budget approval; no actual user data."""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
WID='00000000-0000-4000-8000-000000000001'
URL='http://diavifin.test/workspace/'+WID+'/budget-approval'

def main():
    html=(ROOT/'frontend'/'budget_approval.html').read_text(encoding='utf-8')
    state=dict(revision=1,status='draft',role='editor')
    requests=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page(accept_downloads=True)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('dialog',lambda dialog:dialog.accept())
        def route(r):
            u=r.request.url
            if u==URL:r.fulfill(status=200,content_type='text/html',body=html)
            elif u.endswith('/budget-builder'):
                r.fulfill(json=dict(revision=state['revision'],scenarios=[
                    dict(id='s1',code='B',label='Budget',revision=1,status=state['status'])]))
            elif u.endswith('/budget-approval/preview'):
                q=r.request.post_data_json;assert q['scenario_id']=='s1'
                r.fulfill(json=dict(revision=state['revision'],status=state['status'],role=state['role'],
                    routed_action=state.get('route'),policy_configured=True,policy_version=1,scenario_code='B',scenario_label='Budget',
                    scenario_revision=1,line_count=2,totals=[dict(plan_type='budget',account_class='6',amount='100')],
                    monthly_coverage=dict(months=['2027-01','2027-02'],explicit_zeros=1,missing_cells=2,
                      incomplete_rows=2,rows=[
                        dict(plan_type='budget',account_code='6111000000',account_name='Fournitures',project_code='P',
                             cost_center_code='C01',entered_total='100.00',amounts=['100.00',None],missing=1),
                        dict(plan_type='budget',account_code='6121000000',account_name='Eau',project_code=None,
                             cost_center_code='C02',entered_total='0.00',amounts=[None,'0.00'],missing=1)]),
                    missing_months=[],history=[],fingerprint='a'*64,digest='b'*64,note='Synthetic'))
            elif u.endswith('/budget-approval/export'):
                assert r.request.post_data_json==dict(revision=state['revision'],scenario_id='s1',
                                                      digest='b'*64,format='csv')
                r.fulfill(status=200,content_type='application/zip',body='synthetic')
            elif u.endswith('/budget-approval/action'):
                q=r.request.post_data_json;requests.append(q)
                assert q['revision']==state['revision'] and q['digest']=='b'*64
                state.update(revision=state['revision']+1,status={'submit':'submitted','review':'reviewed','approve':'approved'}[q['action']])
                if q['action']=='submit':state['role']='reviewer'
                r.fulfill(json=dict(revision=state['revision'],status=state['status']))
            elif u.endswith('/budget-approval/receipt?format=xlsx'):
                assert state['status']=='approved'
                r.fulfill(status=200,body='fixture')
            elif u.endswith('/budget-approval/receipt'):
                assert state['status']=='approved'
                r.fulfill(status=200,headers={'Content-Type':'application/json'},body='{"synthetic":true}')
            else:r.fulfill(status=404,body='')
        page.route('**/*',route);page.goto(URL)
        page.locator('#scenario').select_option('s1')
        page.locator('#load').click()
        page.locator('#result').wait_for(state='visible')
        assert page.locator('#receipt').is_disabled()
        assert page.locator('#calendar td.absent').count()==2
        assert page.locator('#calendar td.zero').inner_text()=='0.00'
        page.locator('#gapsOnly').check()
        page.locator('#axisFilter').fill('c01')
        assert page.locator('#calendar tr').count()==2 and '6111000000' in page.locator('#calendar').inner_text()
        with page.expect_download() as downloaded:page.locator('#calCsv').click()
        assert downloaded.value.suggested_filename.endswith('.zip')
        page.set_viewport_size(dict(width=390,height=844))
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
        page.set_viewport_size(dict(width=1300,height=900))
        assert page.locator('[data-action=approve]').is_disabled()
        for act,stage in [('submit','Soumis'),('review','Contrôlé'),('approve','Approuvé')]:
            if act!='submit':
                button=page.locator('[data-action='+act+']')
                assert button.is_disabled()
                assert 'autre intervenant' in page.locator('#routing').inner_text()
                assert page.locator('[data-action=return]').is_enabled()
                state['route']=act
                with page.expect_response('**/budget-approval/preview'):
                    page.locator('#load').click()
                page.wait_for_function("(a)=>!document.querySelector('[data-action='+a+']').disabled",arg=act)
                assert 'Votre compte' in page.locator('#routing').inner_text()
            page.locator('[data-action='+act+']').click()
            page.wait_for_function("(s)=>document.querySelector('#summary').textContent.startsWith(s)&&!document.querySelector('#result').hidden&&!document.querySelector('#load').disabled",arg=stage)
        assert [x['action'] for x in requests]==['submit','review','approve']
        assert page.locator('[data-action=return]').is_disabled()
        with page.expect_download() as downloaded:page.locator('#receipt').click()
        assert downloaded.value.suggested_filename=='DIAVIFIN_budget_approuve.json'
        with page.expect_download() as downloaded:page.locator('#receiptExcel').click()
        assert downloaded.value.suggested_filename=='DIAVIFIN_budget_approuve.xlsx'
        assert not errors,errors
        browser.close()
    print('PASS budget approval browser transition and receipt contract')
if __name__=='__main__':main()

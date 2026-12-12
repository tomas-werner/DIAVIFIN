"""Browser contract for correction workflow; synthetic API responses only."""
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
W='synthetic'
URL='http://diavifin.test/workspace/'+W+'/analytic-budget'

def main():
    html=(ROOT/'frontend/analytic_budget.html').read_text(encoding='utf-8')
    state=dict(revision=10,actor='editor',closed=False,stale=False)
    orig=dict(id='original',status='approved',cancelled=False,withdrawn=False,receipt_digest='a'*64,source_splits=[dict(account_id='acc',project_id='pr',cost_center_id='cc',debit='60.00',credit='0.00',justification='Synthetic')],timeline=[dict(action=act,actor_id=who,revision=i,created=0) for i,(act,who) in enumerate([('create','editor'),('submitted','editor'),('reviewed','reviewer'),('approved','director')],1)])
    withdrawals=[];calls=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page(viewport={'width':390,'height':844})
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept())
        def route(r):
            u=r.request.url
            if u==URL:r.fulfill(content_type='text/html',body=html);return
            if u.endswith('/analytic-budget'):
                r.fulfill(json=dict(label='Synthetic',revision=state['revision'],scenarios=[dict(id='s',code='B',label='Budget',revision=1,status='approved',start_date='2027-01-01',end_date='2027-12-31')],periods=[dict(id='jan',label='Janvier',period_type='month',start_date='2027-01-01',end_date='2027-01-31')]));return
            q=r.request.post_data_json
            if state['stale'] or q['revision']!=state['revision']:
                r.fulfill(status=409,json=dict(detail='Révision modifiée'));return
            if u.endswith('/allocation-inventory'):
                permitted=[] if state['actor']=='viewer' else ['create','submit','cancel'] if state['actor']=='editor' else ['create','submit','cancel','review','approve','return']
                r.fulfill(json=dict(revision=state['revision'],period_id='jan',actor_id=state['actor'],period_open=not state['closed'],permitted_actions=permitted,receipts=[orig],withdrawals=withdrawals));return
            if u.endswith('/allocation-receipt'):
                r.fulfill(json=next(x for x in [orig]+withdrawals if x['id']==q['record_id']));return
            if u.endswith('/allocation-withdrawal-save'):
                assert q['record_id']=='original' and q['receipt_digest']=='a'*64 and q['reason']=='Erreur analytique'
                state['revision']+=1
                withdrawals.append(dict(id='withdrawal',target_id='original',status='draft',cancelled=False,receipt_digest='b'*64,reason=q['reason'],timeline=[dict(action='create',actor_id='editor',revision=state['revision'],created=0)]))
                calls.append('create');r.fulfill(json=dict(revision=state['revision'],receipt=withdrawals[0]));return
            if u.endswith('/allocation-action'):
                w=withdrawals[0];act=q['action'];assert q['record_id']==w['id'] and q['receipt_digest']==w['receipt_digest']
                state['revision']+=1;w['status']={'submit':'submitted','review':'reviewed','approve':'approved'}[act]
                w['timeline'].append(dict(action=w['status'],actor_id=state['actor'],revision=state['revision'],created=0));calls.append(act)
                if act=='approve':orig['withdrawn']=True
                r.fulfill(json=dict(revision=state['revision'],receipt=w));return
            if u.endswith('/allocation-report'):
                r.fulfill(json=dict(approved_receipts=[] if orig['withdrawn'] else ['original'],withdrawn_receipts=['original'] if orig['withdrawn'] else [],assigned_source_lines=0 if orig['withdrawn'] else 1,report=dict(rows=[dict(account_id='acc',project_id='pr',cost_center_id='cc',budget='100.00',actual='60.00',delta='-40.00')])));return
            r.fulfill(status=404,json=dict(detail='Unexpected'))
        page.route('**/*',route);page.goto(URL)
        page.locator('#scenario').select_option('s');page.locator('#period').select_option('jan')
        def choose(rid):
            page.locator('#allocationInventory').click()
            page.locator('#allocationList').wait_for(state='visible')
            page.locator('#allocationSelect').select_option(rid)
            page.locator('#allocationDetails').wait_for(state='visible')
            page.wait_for_function("!document.querySelector('#allocationInventory').disabled")
        choose('original');assert page.locator('#withdrawSave').is_disabled()
        page.locator('#withdrawReason').fill('Erreur analytique');page.locator('#withdrawSave').click()
        page.locator('#allocationStatus:has-text("Retrait · Brouillon")').wait_for()
        page.locator('[data-allocation-action=submit]').click()
        page.locator('#allocationStatus:has-text("Retrait · Soumis")').wait_for()
        state['actor']='reviewer';choose('withdrawal');page.locator('[data-allocation-action=review]').click()
        page.locator('#allocationStatus:has-text("Retrait · Contrôlé")').wait_for()
        assert page.locator('[data-allocation-action=approve]').count()==0
        state['actor']='director';choose('withdrawal');page.locator('[data-allocation-action=approve]').click()
        page.locator('#allocationStatus:has-text("Retrait · Approuvé")').wait_for()
        state['actor']='viewer';choose('original');assert page.locator('#withdrawBox').is_hidden()
        page.locator('#allocationOverlay').click();page.locator('#allocationOverlaySummary:has-text("1 reçu(s) retiré(s)")').wait_for()
        assert '60.00' in page.locator('#allocationOverlayRows').inner_text()
        assert calls==['create','submit','review','approve']
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
        state['stale']=True;page.locator('#allocationInventory').click();page.locator('#allocationMessage:has-text("Révision modifiée")').wait_for();assert page.locator('#allocationDetails').is_hidden()
        assert not errors,errors;browser.close()
    print('PASS analytical correction browser, three actors, read-only viewer, stale revision, mobile')
if __name__=='__main__':main()

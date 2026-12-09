"""RC04.2: existing commercial engine, authenticated summary and dated drill-down."""
import sys,tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from fastapi import HTTPException
from tests.test_business_cycle_rc16 import fixture
from tests.test_business_integration_rc7 import H,grant
from backend.server import app
from backend.commercial_center import grouped,matching


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,transition=fixture(td)
    a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];anon=TestClient(app)
    api=url+'/commercial-center';page='/workspace/'+wid+'/commercial-center';params={'as_of':'2026-03-20'};checks=[]
    def check(name,ok):assert ok,name;checks.append(name)
    def report(client=e,as_of='2026-03-20'):
        r=client.get(api,params={'as_of':as_of});r.raise_for_status();return r.json()
    for path in (api,page):
        check('anonymous '+path,anon.get(path,params=params).status_code==401)
        check('outside '+path,o.get(path,params=params).status_code==404)
    check('authorized page',e.get(page).status_code==200)
    check('portal link','/commercial-center' in e.get('/collaboration').text)
    check('form center link','/commercial-center' in e.get('/workspace/'+wid+'/form-center').text)
    r=e.get(api,params=params);r.raise_for_status();d=r.json();check('no-store',r.headers['cache-control']=='no-store' and e.get(page).headers['cache-control']=='no-store')
    check('date preserved',d['as_of']=='2026-03-20')
    check('document counts',(d['invoice_count'],d['credit_count'],d['payment_count'])==(3,1,3))
    sale=next(x for x in d['invoices'] if x['direction']=='sale');buy=next(x for x in d['invoices'] if x['direction']=='purchase')
    check('sale gross open overdue',sale['gross']==sale['open']=='1700.0000' and sale['overdue']=='1100.0000')
    check('purchase exposure',buy['open']==buy['overdue']=='700.0000')
    incoming=next(x for x in d['payments'] if x['direction']=='incoming')
    check('pending excluded',incoming['included']==1 and incoming['excluded']==1 and incoming['amount']==incoming['unallocated']=='900.0000')
    check('document states',d['payment_states']=={'cleared':2,'pending':1})
    check('credit separate',d['credits'][0]['gross']==d['credits'][0]['open']=='100.0000')
    check('no anomalies',d['issue_count']==0 and not d['issue_codes'])
    check('bank links not certification',d['eligible_payments_with_bank_link']==0 and not d['bank_reconciliation_certified'])
    match=e.get(url+'/matching',params=params).json();check('existing match counts',d['matching']['counts']==match['counts'] and d['matching']['ambiguous']==match['ambiguous'])
    check('no source rows exposed','Client fictif' not in r.text and 'pay-a' not in r.text and 'state' not in d)
    check('not production',not any(d[k] for k in ('normalized_v5_connected','physical_postgresql_verified','production_authorized')))
    paths={r.path for r in app.routes};check('10 registered windows',len(d['windows'])==10 and all('/workspace/{workspace_id}/'+w['path'] in paths for w in d['windows']))
    check('viewer access',report(v)['role']=='viewer');check('no mutation route',e.post(api,params=params,headers=H,json={}).status_code==405)
    check('bad date',e.get(api,params={'as_of':'2026-02-30'}).status_code==422);check('date required',e.get(api).status_code==422)
    check('before operations',not report(as_of='2026-01-01')['invoices'] and report(as_of='2026-01-01')['payment_count']==0)
    before=report(as_of='2026-02-19');check('before clearance',all(x['amount'] is None for x in before['payments']))
    check('read revision unchanged',a.get(url).json()['revision']==d['revision'])
    # Verify separation by currency and no implicit zero in groups lacking eligible records.
    test=grouped([{'direction':'incoming','currency':'EUR','eligible':True,'amount':'1.0001'},{'direction':'incoming','currency':'MAD','eligible':False,'amount':'100'}],('direction','currency'),('amount',))
    check('currency isolation',len(test)==2 and test[0]['amount']=='1.0001' and test[1]['amount'] is None)
    with patch.object(matching,'analyze',side_effect=HTTPException(413,'limit')):
        limited=report();check('matching limit explicit',limited['matching']=={'status':'volume_limit','counts':None,'ambiguous':None} and limited['invoices']==d['invoices'])
    # Actual historical draft and approval transition; compare live summary.
    payload=dict(revision=d['revision'],kind='payment',invoice_id='inv-a',source_id='pay-a',due_id='due1',year_id='fy',allocated_on='2026-02-20',amount='400')
    created=e.post(url+'/business-cycle/allocations',headers=H,json=payload);created.raise_for_status();rid=created.json()['id']
    draft=next(x for x in report()['invoices'] if x['direction']=='sale');check('draft reservation only',draft['open']=='1700.0000' and draft['draft_reserved']=='400.0000')
    transition(e,'submitted',{rid});transition(a,'reviewed',{rid});transition(a,'approved',{rid})
    new=report();sale=next(x for x in new['invoices'] if x['direction']=='sale');inc=next(x for x in new['payments'] if x['direction']=='incoming')
    check('approved allocation reflected',sale['open']=='1300.0000' and sale['overdue']=='700.0000' and sale['draft_reserved']=='0.0000' and inc['unallocated']=='500.0000')
    check('older cutoff excludes later allocation',next(x for x in report(as_of='2026-02-19')['invoices'] if x['direction']=='sale')['open']=='1700.0000')
    grant(a,adm,ids['editor']);check('filtered api',e.get(api,params=params).status_code==403);check('filtered page',e.get(page).status_code==403);check('filtered reader preserved',e.get('/workspace/'+wid+'/read').status_code==200)
    print(f'PASS RC04.2 API: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

"""RC04.1 pilot cockpit: state, permissions, exact balance and existing write route."""
import sys,tempfile
from decimal import Decimal
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from tests.test_business_integration_rc7 import setup,H,grant
from tests.test_records import row
from backend.server import app


def fixture(td):
    db,ids,clients,wid,url,adm,_ = setup(td)
    a,e=clients['admin'],clients['editor']
    current=a.get(url).json();state=current['state']
    state['rows']['core.fiscal_year'].append(row('fy-prev',{'label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},'co'))
    state['rows']['core.period'].append(row('prev-period',{'fiscal_year_id':'fy-prev','period_type':'year','label':'2025','start_date':'2025-01-01','end_date':'2025-12-31','closed':True},'co','fy-prev'))
    a.put(url,headers=H,json={'revision':current['revision'],'state':state}).raise_for_status()
    base=url+'/accounting-ledger'
    def read():return a.get(base,params={'year_id':'fy'}).json()
    a.post(base+'/references',headers=H,json={'revision':read()['revision'],'kind':'starter'}).raise_for_status()
    data=read();accounts={r['code']:r['id'] for r in data['accounts']};journals={r['code']:r['id'] for r in data['journals']}
    def create(number,amount):
        r=e.post(base+'/entries',headers=H,json={'revision':read()['revision'],'year_id':'fy','period_id':'period','journal_id':journals['VT'],'accounting_date':'2026-03-01','piece_reference':'F'+number,'entry_number':number,'label':'Facture fictive','lines':[{'account_id':accounts['3421'],'label':'Client','debit':amount,'credit':'0'},{'account_id':accounts['7111'],'label':'Produit','debit':'0','credit':amount}]});r.raise_for_status();return r.json()['id']
    def act(client,eid,action):
        r=client.post(base+'/entries/'+eid+'/action',headers=H,json={'revision':read()['revision'],'action':action});r.raise_for_status()
    one=create('TEST-001','100.25');act(e,one,'submit');act(a,one,'review');act(a,one,'approve')
    two=create('TEST-002','35.10');act(e,two,'submit')
    three=create('TEST-003','12.00');act(e,three,'submit');act(a,three,'review')
    four=create('TEST-004','15.50')
    return db,ids,clients,wid,url,adm,base,four


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,base,four=fixture(td);a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];anon=TestClient(app)
    api=url+'/accounting-center';page='/workspace/'+wid+'/accounting-center';checks=[]
    def check(name,ok):assert ok,name;checks.append(name)
    for path in (api,page):
        check('anonymous '+path,anon.get(path).status_code==401);check('outside '+path,o.get(path).status_code==404)
    check('authorized page',e.get(page).status_code==200);check('collaboration link','/accounting-center' in e.get('/collaboration').text)
    response=e.get(api);response.raise_for_status();d=response.json();check('no-store',response.headers['cache-control']=='no-store' and e.get(page).headers['cache-control']=='no-store')
    check('latest year',d['year_id']=='fy' and len(d['years'])==2)
    check('statuses',d['counts']=={'draft':1,'submitted':1,'reviewed':1,'approved':1});check('legacy excluded',d['legacy_excluded_count']==2)
    check('approved only',d['posted_totals']=={'debit':'100.2500','credit':'100.2500'});check('account count',d['balance']['account_count']==2)
    check('closing sums',d['balance']['totals']['closing_debit']==d['balance']['totals']['closing_credit']=='100.2500')
    check('exact balance gaps',all(Decimal(x)==0 for x in d['balance']['gaps'].values()) and d['balance']['status']=='balanced_partial')
    check('per period',d['periods'][0]['counts']==d['counts']);check('scope not certified',not any(d[k] for k in ('ledger_completeness_confirmed','normalized_v5_connected','physical_postgresql_verified','production_authorized')))
    check('data minimization','SECRET-' not in response.text and 'Facture fictive' not in response.text and 'state' not in d)
    paths={r.path for r in app.routes};check('registered windows',len(d['windows'])==13 and any(w['path']=='auxiliary-ledger' for w in d['windows']) and all('/workspace/{workspace_id}/'+w['path'] in paths for w in d['windows']))
    check('viewer access',v.get(api).json()['role']=='viewer');check('no new write endpoint',e.post(api,headers=H,json={}).status_code==405)
    prev=e.get(api,params={'year_id':'fy-prev'}).json();check('year isolation',prev['counts']==dict.fromkeys(d['counts'],0) and prev['legacy_excluded_count']==0 and prev['balance']['status']=='no_approved_entries')
    check('closed period',prev['periods'][0]['closed'] is True);check('invalid year',e.get(api,params={'year_id':'foreign'}).status_code==422)
    check('read keeps revision',a.get(url).json()['revision']==d['revision'])
    # Actual existing transition: viewer cannot submit; editor can.
    payload={'revision':d['revision'],'action':'submit'}
    check('viewer cannot submit',v.post(base+'/entries/'+four+'/action',headers=H,json=payload).status_code==403)
    check('editor submits',e.post(base+'/entries/'+four+'/action',headers=H,json=payload).status_code==200)
    after=e.get(api).json();check('updated counts and unchanged approved totals',after['counts']['submitted']==2 and after['counts']['draft']==0 and after['posted_totals']==d['posted_totals'] and after['revision']>d['revision'])
    grant(a,adm,ids['editor']);check('filtered API',e.get(api).status_code==403);check('filtered page',e.get(page).status_code==403);check('filtered reader preserved',e.get('/workspace/'+wid+'/read').status_code==200)
    print(f'PASS RC04.1 API: {len(checks)} checks; '+', '.join(checks))
if __name__=='__main__':main()

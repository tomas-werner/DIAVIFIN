"""Synthetic end-to-end commercial/property/ledger/Sage trace; no external connections."""
import copy,csv,io,json,sys,tempfile
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_real_estate_rc19 import fixture
from tests.test_business_integration_rc7 import H,grant
from backend import collaboration as c, cycle_trace as ct, accounting_ledger as l


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm=fixture(td);a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/cycle-trace';ledger=url+'/accounting-ledger';proposal=url+'/accounting-proposals';exchange=url+'/sage-exchange'
    def rev():return a.get(url).json()['revision']
    def read(view='pieces',client=v,**kw):
        r=client.get(base,params={'as_of':'2026-03-20','view':view,'limit':100,**kw});r.raise_for_status();return r.json()
    def post(client,path,body,status=200):
        r=client.post(path,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text);return r.json()
    def find(d,rid):return next(r for r in d['rows'] if r['id']==rid)
    before=rev();d=read();assert rev()==before and d['summary']['pieces']=={'invoice':4,'payment':3,'property_payment':4,'property_sale':5};assert find(d,'s1')['advance_remaining']=='100.0000' and find(d,'s1')['notary_balance']=='100.0000';assert find(d,'s3')['advance_remaining'] is None
    assert find(d,'r1')['payment_ids']=='pay-a' and find(d,'pay-a')['property_ids']=='r1';assert find(d,'pay-a')['bank_link_state']=='cash_declared'
    assert o.get(base,params={'as_of':'2026-03-20'}).status_code==404
    assert v.get(base,params={'as_of':'2026-02-30'}).status_code==422
    links=read('links',search='pay-a');assert any(x['relation']=='property_payment_treasury' and x['source_id']=='r1' and x['target_id']=='pay-a' for x in links['rows'])
    assert all(x['source_id']=='pay-a' or x['target_id']=='pay-a' for x in links['rows'])
    # Allocation connects invoice and payment, without counting it as an additional cash movement.
    alloc=post(e,url+'/business-cycle/allocations',dict(revision=rev(),kind='payment',invoice_id='inv-a',source_id='pay-a',due_id='due1',year_id='fy',allocated_on='2026-02-20',amount='400'))['id']
    for client,status in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:
        state=client.get(url).json();r=next(r for r in state['state']['rows']['operations.payment_allocation'] if r['id']==alloc);r['status']=status;client.patch(url+'/records',headers=H,json={'base_revision':state['revision'],'changes':[{'form_code':'operations.payment_allocation','record':r,'expected_revision':state['row_revisions'][alloc]}]}).raise_for_status()
    d=read();assert find(d,'inv-a')['open_amount']=='800.0000' and find(d,'inv-a')['payment_ids']=='pay-a' and find(d,'pay-a')['invoice_ids']=='inv-a';assert find(d,'s1')['verified_received']=='900.0000'
    assert any(r['source_id']==alloc and r['evidence']=='affectation_valide_approuvee_a_coupure' for r in read('links',search=alloc)['rows']);assert any(r['source_id']==alloc and r['evidence']=='affectation_non_effective_ou_invalide' for r in read('links',search=alloc,as_of='2026-02-19')['rows'])
    params={'as_of':'2026-03-20','view':'pieces','search':'s1','digest':d['digest']};rr=v.get(base+'/export',params=params);rr.raise_for_status();export=list(csv.DictReader(io.StringIO(rr.text.lstrip('\ufeff')),delimiter=';'));assert export and {r['digest'] for r in export}=={d['digest']}
    # Pure-model bank evidence: a link is not a reconciliation or bank certification.
    raw=c.record_map(a.get(url).json()['state']);bank=copy.deepcopy(raw)
    from tests.test_records import row
    def br(id,code,vals,year='fy'):
        bank[id]=(code,{**row(id,vals,'co',year),'status':'approved'})
    br('bank-test','treasury.bank_account',{'code':'B1','currency_code':'MAD','account_id':'cash'},'')
    br('statement-test','treasury.bank_statement',{'bank_account_id':'bank-test','start_date':'2026-02-01','end_date':'2026-02-28','opening_balance':'0','closing_balance':'900'})
    br('tx-test','treasury.bank_transaction',{'statement_id':'statement-test','operation_date':'2026-02-20','debit':'0','credit':'900','cheque_number':'000123'})
    bank['pay-a'][1]['values'].update(method='cheque',cash_account_id=None,bank_account_id='bank-test',bank_transaction_id='tx-test',cheque_number='000123')
    bd=ct.report(bank,'co',date(2026,3,20));pay=next(x for x in bd['pieces'] if x['id']=='pay-a');assert pay['bank_link_state']=='bank_link_only' and pay['cheque_number']=='000123';assert any(x['code']=='NO_RECONCILIATION_LINK' and x['record_id']=='pay-a' for x in bd['issues'])
    br('recon-test','treasury.reconciliation',{'bank_transaction_id':'tx-test','journal_line_id':'jl1','matched_amount_base':'900','matched_on':'2026-02-20'})
    bd=ct.report(bank,'co',date(2026,3,20));pay=next(x for x in bd['pieces'] if x['id']=='pay-a');assert pay['bank_link_state']=='bank_with_reconciliation_links' and pay['reconciliation_ids']=='recon-test';assert any(x['relation']=='reconciliation_book' and x['evidence']=='rapprochement_declare_non_certifie' for x in bd['links'])
    bank['pay-b'][1]['values'].update(method='cheque',cash_account_id=None,bank_account_id='bank-test',bank_transaction_id='tx-test',cheque_number='000123');bd=ct.report(bank,'co',date(2026,3,20));assert next(x for x in bd['pieces'] if x['id']=='pay-a')['bank_link_state']=='shared_bank_movement'
    # Prepare a controlled accounting proposal for the same payment, not a second payment.
    post(a,ledger+'/references',{'revision':rev(),'kind':'starter'});refs=a.get(proposal).json();ac={r['code']:r['id'] for r in refs['accounts']};j={r['code']:r['id'] for r in refs['journals']}
    st=a.get(url).json();st['state']['rows']['treasury.cash_account'][0]['values']['account_id']=ac['5161'];a.put(url,headers=H,json={'revision':st['revision'],'state':st['state']}).raise_for_status()
    assert v.get(base+'/export',params=params).status_code==409
    req=dict(revision=rev(),source_id='pay-a',source_kind='payment',journal_id=j['CA'],period_id='period',entry_number='P-ADV-A',party_account_id=ac['4421'],payment_purpose='advance',confirm_no_duplicate=True)
    p=post(e,proposal+'/preview',req);eid=post(e,proposal,{**req,'preview_sha256':p['proof']['sha256']})['id'];assert find(read(),'pay-a')['proposal_status']=='draft' and find(read(),'r1')['proposal_id'] is None
    for client,act in [(e,'submit'),(a,'review'),(a,'approve')]:post(client,ledger+'/entries/'+eid+'/action',{'revision':rev(),'action':act})
    assert find(read(),'pay-a')['proposal_status']=='approved';assert find(read(),'pay-a')['sage_state']=='not_prepared';assert not any(r['code']=='NO_CONTROLLED_PROPOSAL' and r['record_id']=='pay-a' for r in read('issues')['rows'])
    cand=next(x for x in a.get(exchange).json()['candidates'] if x['id']==eid);body=dict(revision=rev(),year_id=cand['year_id'],target_dossier='SAGE-FICTIF',mapping_reference='Plan fictif v1',entry_ids=[eid],accounts=[dict(source_id=x['id'],external_code=x['code']) for x in cand['accounts']],journals=[dict(source_id=cand['journal_id'],external_code=cand['journal_code'])],confirm_checked_no_duplicate=True)
    p=post(e,exchange+'/preview',body);pid=post(e,exchange+'/packages',{**body,'preview_sha256':p['sha256']})['id'];assert find(read(),'pay-a')['sage_state']=='prepared' and find(read(),'pay-a')['package_id']==pid
    fields=('source_line_id','date','journal','account','piece','debit','credit','auxiliary_code','cheque_number','matching_code','piece_date');returns=[{**{k:x[k] for k in fields},'external_entry_id':'EXT-FICTIF','external_line_id':str(i+1)} for i,x in enumerate(p['lines'])]
    ack=post(a,exchange+'/reconcile',dict(revision=rev(),package_id=pid,package_sha256=p['sha256'],evidence_reference='Retour fictif indépendant',confirm_independent_return=True,lines=returns));d=read();payment=find(d,'pay-a');assert payment['sage_state']=='reconciled_attested' and payment['ack_id'];assert d['summary']['returns_attested']==1
    assert find(d,'s1')['verified_received']=='900.0000' and find(d,'s1')['notary_balance']=='100.0000'
    for rel in ['sage_package_entry','sage_return_package']:assert any(x['relation']==rel for x in read('links',search=pid)['rows'])
    # Pure-model negative tests: out-of-scope targets must not leak, unknowns not zero, bank links aren't certification.
    rec=c.record_map(a.get(url).json()['state']);model=copy.deepcopy(rec);other=copy.deepcopy(model['cust'][1]);other.update(id='OTHER-SECRET',company='other-company');model['OTHER-SECRET']=('operations.party',other);model['inv-b'][1]['values']['party_id']='OTHER-SECRET';res=ct.report(model,'co',date(2026,3,20));assert 'OTHER-SECRET' not in json.dumps(res);assert any(i['code']=='INVALID_REFERENCE' and i['record_id']=='inv-b' for i in res['issues'])
    # Formula-safe, preserve textual leading zero cheque identifiers.
    assert ct.re.safe_csv('000123')=='000123' and ct.re.safe_csv('=SUM(1)')=="'=SUM(1)"
    a.put(adm+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{}}).raise_for_status();assert v.get(base,params={'as_of':'2026-03-20'}).status_code==403;assert v.get(base+'/export',params={**params,'digest':d['digest']}).status_code==403
    print('PASS RC28.2: exact property/payment/invoice allocation links, unknowns, no double cash, draft/approval, Sage package/return, digest/export freshness and access isolation.')
if __name__=='__main__':main()

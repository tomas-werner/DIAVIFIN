"""Synthetic end-to-end VAT workpaper, not a tax law test."""
import tempfile,sys,copy,csv,io
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_cycle_rc16 import fixture,H,grant
from backend import accounting_ledger as l, collaboration as c

def setup(td):
    db,ids,cl,wid,url,adm,transition=fixture(td)
    a,e=cl['admin'],cl['editor'];ref=url+'/accounting-reference';ledger=url+'/accounting-ledger';pro=url+'/accounting-proposals'
    def rev():return a.get(url).json()['revision']
    def post(path,body,client=a,status=200):
        r=client.post(path,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text);return r.json()
    post(ledger+'/references',{'revision':rev(),'kind':'starter'})
    # Add a positive-tax purchase and a taxable credit note to the existing fixture.
    raw=a.get(url).json();st=raw['state'];inv=st['rows']['operations.invoice'];lines=st['rows']['operations.invoice_line']
    for iid,num,base_id,kind,direction,party,price in [('inv-tax-buy','A-02','inv-c','invoice','purchase','supplier','500'),('cn-tax','AV-02','cn','credit_note','sale','cust','100')]:
        r=copy.deepcopy(next(x for x in inv if x['id']==base_id));r.update(id=iid,status='draft');r['values'].update(invoice_number=num,invoice_kind=kind,direction=direction,party_id=party);inv.append(r)
        z=copy.deepcopy(lines[0]);z.update(id='line-'+iid,status='draft');z['values'].update(invoice_id=iid,unit_price=price,tax_rate='0.2');lines.append(z)
    e.put(url,headers=H,json={'revision':raw['revision'],'state':st}).raise_for_status()
    sel={'inv-tax-buy','cn-tax','line-inv-tax-buy','line-cn-tax'}
    transition(e,'submitted',sel);transition(a,'reviewed',sel);transition(a,'approved',sel)
    opts=a.get(ref).json();ac={r['code']:r['id'] for r in opts['accounts']};j={r['code']:r['id'] for r in a.get(ledger).json()['journals']}
    rules=[dict(code=code,direction='both',category=cat,rate=rate,valid_from='2026-01-01',valid_until='2026-12-31',scope='Recette fictive',legal_reference='Document fictif sans portee fiscale') for code,rate,cat in [('R20','0.2','taxable'),('ZERO','0','out_of_scope')]]
    p=post(ref+'/profiles',dict(revision=rev(),year_id='fy',standard='CGNC',valid_from='2026-01-01',valid_until='2026-12-31',source_reference='CGNC fictif de recette',rules=rules,confirm_documented=True))['id']
    def req(**kw):return {**dict(revision=rev(),profile_id=p,start='2026-02-01',end='2026-02-28',scope_reference='Perimetre fictif 4455 34552',confirm_scope=True,sale_accounts=[ac['4455']],purchase_accounts=[ac['34552']],assignments=[{'line_id':i,'rule_code':r} for i,r in [('la','R20'),('lb','ZERO'),('lc','ZERO'),('ln','ZERO'),('line-inv-tax-buy','R20'),('line-cn-tax','R20')]]),**kw}
    def propose(iid,approve=True):
        buy=iid in ('inv-c','inv-tax-buy');tax=iid in ('inv-a','inv-tax-buy','cn-tax')
        body=dict(revision=rev(),source_id=iid,source_kind='invoice',journal_id=j['AC' if buy else 'VT'],period_id='period',entry_number='P-'+iid,party_account_id=ac['4411' if buy else '3421'],base_account_id=ac['6111' if buy else '7111'],tax_account_id=ac['34552' if buy else '4455'] if tax else '',confirm_single_base=True,confirm_no_duplicate=True)
        prev=post(pro+'/preview',body,e);eid=post(pro,{**body,'preview_sha256':prev['proof']['sha256']},e)['id']
        if approve:approve_entry(eid)
        return eid
    def approve_entry(eid):
        for client,act in [(e,'submit'),(a,'review'),(a,'approve')]:post(ledger+'/entries/'+eid+'/action',dict(revision=rev(),action=act),client)
    return db,ids,cl,wid,url,adm,ac,j,p,req,post,propose,approve_entry,rev

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,ac,j,p,req,post,propose,approve,rev=setup(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/accounting-reference';ledger=url+'/accounting-ledger';path=base+'/vat-reconciliation'
    def run(client=v,status=200,**kw):return post(path,req(**kw),client,status)
    def doc(r,i):return next(x for x in r['documents'] if x['invoice_id']==i)
    def total(r,d):return next(x for x in r['totals'] if x['direction']==d)
    before=rev();r=run();assert rev()==before and r['counts']=={'NO_POSTED_LINK':6};assert doc(r,'inv-a')['ledger_vat'] is None and doc(r,'inv-a')['difference'] is None
    assert total(r,'sale')['document_vat']=='180.0000' and total(r,'purchase')['document_vat']=='100.0000' and not r['tax_return_eligible']
    run(o,404);run(status=422,confirm_scope=False);run(status=422,sale_accounts=[ac['3421']]);run(status=422,sale_accounts=[ac['4455']]*2);run(status=422,start='2025-12-01');run(status=409,revision=before-1)
    eid=propose('inv-a',False);assert doc(run(),'inv-a')['control']=='PENDING';approve(eid)
    for iid in ('inv-b','inv-c','cn','inv-tax-buy','cn-tax'):propose(iid)
    r=run();assert r['documentary_match'] and r['counts']=={'MATCH':6} and not r['tax_return_eligible'],r['issues']
    assert total(r,'sale')['selected_ledger_vat']=='180.0000' and total(r,'purchase')['selected_ledger_vat']=='100.0000' and doc(r,'cn-tax')['ledger_vat']=='-20.0000'
    assert len(r['movements'])==3 and rev()==r['revision']
    # Both true tax and zero tax invoices require explicit links, not amount-based matching.
    assert run(assignments=[])['counts']=={'RULE_UNRESOLVED':6}
    rr=run(sale_accounts=[]);assert any(x['code']=='UNSELECTED_ACCOUNT' for x in rr['issues']) and not rr['documentary_match'] and doc(rr,'inv-a')['ledger_vat'] is None
    # Exports are re-evaluated; numeric negatives stay numeric, exact strings retain precision.
    body={**req(),'expected_digest':r['sha256'],'dataset':'documents'}
    exp=v.post(base+'/vat-export',headers=H,json=body);exp.raise_for_status();rows=list(csv.DictReader(io.StringIO(exp.text.lstrip('\ufeff')),delimiter=';'));assert len(rows)==6 and next(x for x in rows if x['invoice_id']=='cn-tax')['ledger_vat']=='-20.0000'
    post(base+'/vat-export',{**body,'dataset':'json','expected_digest':'0'*64},v,409)
    old=body
    # Manual posting is shown in observed totals but never matched by amount.
    def entry(number,credit='15'):
        return dict(revision=rev(),year_id='fy',period_id='period',journal_id=j['OD'],accounting_date='2026-02-22',entry_number=number,piece_reference='Document fictif',label='Test manuel',lines=[dict(account_id=ac['5141'],label='Fictif',debit=credit,credit='0'),dict(account_id=ac['4455'],label='Fictif',debit='0',credit=credit)])
    manual=post(ledger+'/entries',entry('=FORMULE-FICTIVE'),e)['id'];approve(manual)
    r=run();assert total(r,'sale')['unlinked_ledger_vat']=='15.0000' and total(r,'sale')['observed_gap']=='15.0000' and not r['documentary_match']
    assert any(x['control']=='UNLINKED' and x['entry_id']==manual for x in r['movements'])
    exp=v.post(base+'/vat-export',headers=H,json={**req(),'expected_digest':r['sha256'],'dataset':'movements'});exp.raise_for_status();assert "'=FORMULE-FICTIVE" in exp.text
    post(base+'/vat-export',{**old,'dataset':'json'},v,409)
    rid=post(ledger+'/entries/'+eid+'/reverse',dict(revision=rev(),year_id='fy',period_id='period',journal_id=j['OD'],accounting_date='2026-02-23',entry_number='REV-A',piece_reference='Annulation fictive',label='Contrepassation fictive'),e)['id'];approve(rid)
    r=run();assert doc(r,'inv-a')['control']=='REVERSED' and doc(r,'inv-a')['ledger_vat']=='0.0000' and total(r,'sale')['selected_ledger_vat']=='-5.0000'
    # A shorter interval must not carry a later reversal into the earlier report.
    r=run(end='2026-02-21');assert doc(r,'inv-a')['control']=='MATCH' and total(r,'sale')['selected_ledger_vat']=='180.0000'
    r=run(start='2026-03-01',end='2026-03-31');assert not r['documentary_match'] and any(x['code']=='EMPTY_SCOPE' for x in r['issues'])
    grant(a,adm,ids['editor']);run(e,403)
    # Stale profile versions are refused, even if revision is current.
    prof=a.get(base).json()['profiles'][0]['profile'];post(base+'/profiles',{**prof,'revision':rev(),'confirm_documented':True});run(status=409)
    print('PASS RC31.7: documentary VAT, general CGNC, explicit source links, signed credit, purchase/sale separation, pending, manual and reversal, date cutoff, missing != zero, scope and roles, stale export, CSV safety, read-only.')
if __name__=='__main__':main()

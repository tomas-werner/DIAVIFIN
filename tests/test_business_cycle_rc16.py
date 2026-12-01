"""Synthetic RC16, approval flow, cutoff, concurrent reservations and generic API guards."""
import os,sys,copy,tempfile,concurrent.futures,threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup,H,grant
from tests.test_records import row
from backend import collaboration as c
from backend.business_cycle import analyze
from datetime import date

def fixture(td):
    db,ids,clients,wid,url,adm,_=setup(td);a,e=clients['admin'],clients['editor'];r=e.get(url).json();s=r['state']
    def mk(id,v,permanent=False):return row(id,v,'co','' if permanent else 'fy')
    def inv(id,kind,direction,party,num,due=None):return mk(id,dict(party_id=party,period_id='period',direction=direction,invoice_kind=kind,invoice_number=num,invoice_date='2026-02-01',due_date=due,currency_code='MAD'))
    def line(id,inv,price,tax='0'):return mk(id,dict(invoice_id=inv,line_number=1,label='Prestation',quantity='1',unit_price=price,discount_rate='0',tax_rate=tax))
    def payment(id,party,direction,amount,status='cleared'):
        return mk(id,dict(party_id=party,period_id='period',cash_account_id='cash-register',payment_date='2026-02-15',cleared_on='2026-02-20' if status=='cleared' else None,direction=direction,method='cash',amount=amount,currency_code='MAD',payment_state=status,payment_reference=id))
    s['rows'].update({'operations.party':[mk('cust',{'code':'C1','legal_name':'Client fictif','is_customer':True},True),mk('supplier',{'code':'F1','legal_name':'Fournisseur fictif','is_supplier':True},True)],'treasury.cash_account':[mk('cash-register',{'code':'CS','label':'Caisse démo','currency_code':'MAD'},True)],'operations.invoice':[inv('inv-a','invoice','sale','cust','F-01'),inv('inv-b','invoice','sale','cust','F-02','2026-03-15'),inv('inv-c','invoice','purchase','supplier','A-01','2026-03-01'),inv('cn','credit_note','sale','cust','AV-01')],'operations.invoice_line':[line('la','inv-a','1000','0.2'),line('lb','inv-b','500'),line('lc','inv-c','700'),line('ln','cn','100')],'operations.invoice_due':[mk('due1',dict(invoice_id='inv-a',sequence_no=1,due_date='2026-03-01',amount='600')),mk('due2',dict(invoice_id='inv-a',sequence_no=2,due_date='2026-04-01',amount='600'))],'treasury.payment':[payment('pay-a','cust','incoming','900'),payment('pay-b','cust','incoming','200','pending'),payment('pay-c','supplier','outgoing','300')]})
    e.put(url,headers=H,json={'revision':r['revision'],'state':s}).raise_for_status()
    # Standard separate-actor workflow. Approval of the invoice does not implicitly approve its lines.
    forms=('operations.invoice','operations.invoice_line','operations.invoice_due','treasury.payment')
    def transition(client,stage,select_ids=None):
        cur=client.get(url).json();state=cur['state'];changes=[]
        for code in forms+('operations.payment_allocation','operations.credit_allocation'):
            for rr in state['rows'].get(code,[]):
                if select_ids is not None and rr['id'] not in select_ids:continue
                rr['status']=stage;changes.append({'form_code':code,'record':rr,'expected_revision':cur['row_revisions'][rr['id']]})
        res=client.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':changes});res.raise_for_status()
    transition(e,'submitted');transition(a,'reviewed');transition(a,'approved')
    return db,ids,clients,wid,url,adm,transition

def main():
  with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,transition=fixture(td);a,e,f,v,o=[cl[x] for x in ('admin','editor','other','viewer','outside')];base=url+'/business-cycle'
    def report(t=v,cut='2026-03-20'):
        r=t.get(base,params={'as_of':cut});r.raise_for_status();return r.json()
    def post(t,body,status=200):
        r=t.post(base+'/allocations',headers=H,json=body);assert r.status_code==status,(r.status_code,r.text);return r.json()
    def make(kind='payment',inv='inv-a',source='pay-a',due='due1',amount='400',when='2026-02-20'):
        return dict(revision=report()['revision'],kind=kind,invoice_id=inv,source_id=source,due_id=due,year_id='fy',allocated_on=when,amount=amount)
    def find(r,id):return next(x for x in r['invoices'] if x['id']==id)
    def payment(r,id):return next(x for x in r['payments'] if x['id']==id)
    initial=report();assert not initial['issues'],initial['issues'];assert find(initial,'inv-a')['gross']=='1200.0000' and find(initial,'inv-a')['overdue']=='600.0000';assert find(initial,'inv-b')['overdue']=='500.0000'
    assert o.get(base,params={'as_of':'2026-03-20'}).status_code==404
    assert v.get(base,params={'as_of':'2026-02-30'}).status_code==422
    post(v,make(),403);post(o,make(),404)
    for kw in [dict(source='pay-b'),dict(source='pay-c'),dict(due=None),dict(due='due2',amount='601'),dict(when='2026-02-19'),dict(amount='0'),dict(amount='1.00001'),dict(kind='credit',source='cn',due=None)]:post(e,make(**kw),422)
    first=post(e,make());post(e,{**make(),'revision':first['revision']-1},409);draft=report();assert find(draft,'inv-a')['open']=='1200.0000' and find(draft,'inv-a')['reserved']=='400.0000'
    post(e,make(amount='201'),422);transition(e,'submitted',{first['id']});transition(a,'reviewed',{first['id']});transition(a,'approved',{first['id']});r=report();assert find(r,'inv-a')['open']=='800.0000' and find(r,'inv-a')['overdue']=='200.0000' and payment(r,'pay-a')['unallocated']=='500.0000'
    assert find(report(cut='2026-02-19'),'inv-a')['open']=='1200.0000'
    cr=post(e,make(kind='credit',inv='inv-b',source='cn',due=None,amount='100'));transition(e,'submitted',{cr['id']});transition(a,'reviewed',{cr['id']});transition(a,'approved',{cr['id']});assert find(report(),'inv-b')['open']=='400.0000' and find(report(),'cn')['open']=='0.0000'
    purchase=post(e,make(inv='inv-c',source='pay-c',due=None,amount='200'));transition(e,'submitted',{purchase['id']});transition(a,'reviewed',{purchase['id']});transition(a,'approved',{purchase['id']});assert find(report(),'inv-c')['open']=='500.0000'
    # Raw snapshot bypass is refused; changed parent can't introduce invalid allocation.
    cur=a.get(url).json();state=copy.deepcopy(cur['state']);state['rows']['operations.payment_allocation'].append(row('forged',dict(invoice_id='inv-a',payment_id='pay-a',invoice_due_id='due1',allocated_on='2026-02-20',invoice_amount='201',payment_amount='201'),'co','fy'))
    assert e.put(url,headers=H,json={'revision':cur['revision'],'state':state}).status_code==422
    state=copy.deepcopy(cur['state']);state['rows']['operations.party'][0]['values']['is_customer']=False;assert e.put(url,headers=H,json={'revision':cur['revision'],'state':state}).status_code==422
    # Cross-currency corruption and missing/duplicate detail are excluded, never zero.
    bad=copy.deepcopy(cur['state']);bad['rows']['operations.invoice_line'][1]['values']['tax_rate']='';r,_,_=analyze(c.record_map(bad),date(2026,3,20));assert find(r,'inv-b')['open'] is None
    # Bank linkage is not a claim of reconciliation; capacity and direction still checked.
    bad=copy.deepcopy(cur['state']);bad['rows']['treasury.bank_account']=[row('bq',{'code':'BQ','bank_name':'Fictive','account_label':'Banque','currency_code':'MAD'},'co')];bad['rows']['treasury.bank_statement']=[row('st',{'bank_account_id':'bq','start_date':'2026-02-01','end_date':'2026-02-28','opening_balance':'0','closing_balance':'900'},'co','fy')];bad['rows']['treasury.bank_transaction']=[row('tx',{'statement_id':'st','operation_date':'2026-02-20','debit':'0','credit':'900'},'co','fy')]
    p=bad['rows']['treasury.payment'][0];p['values'].update(method='transfer',cash_account_id=None,bank_account_id='bq',bank_transaction_id='tx');r,_,_=analyze(c.record_map(bad),date(2026,3,20));assert payment(r,'pay-a')['eligible'] and payment(r,'pay-a')['bank_link']
    p2=copy.deepcopy(p);p2['id']='second';p2['values']['amount']='1';bad['rows']['treasury.payment'].append(p2);r,_,_=analyze(c.record_map(bad),date(2026,3,20));assert 'BANK_CAPACITY' in {x['code'] for x in r['issues']} and find(r,'inv-a')['open'] is None
    # Closed allocation period is refused on both interfaces, existing allocations remain visible.
    bad=copy.deepcopy(cur['state']);bad['rows']['core.period'][0]['values']['closed']=True;e.put(url,headers=H,json={'revision':cur['revision'],'state':bad}).raise_for_status();post(e,make(due='due2',amount='10'),422);cur=a.get(url).json();reopen=copy.deepcopy(cur['state']);reopen['rows']['core.period'][0]['values']['closed']=False;a.put(url,headers=H,json={'revision':cur['revision'],'state':reopen}).raise_for_status();cur=a.get(url).json()
    bad=copy.deepcopy(cur['state']);bad['rows']['operations.invoice_line'][0]['values']['quantity']='';r,_,_=analyze(c.record_map(bad),date(2026,3,20));assert find(r,'inv-a')['open'] is None
    bad=copy.deepcopy(cur['state']);bad['rows']['treasury.payment'][0]['values']['currency_code']='EUR';r,_,_=analyze(c.record_map(bad),date(2026,3,20));assert find(r,'inv-a')['open'] is None
    # Two concurrent independent requests, same revision, competing for residual.
    body=make(due='due2',amount='400');barrier=threading.Barrier(2)
    def race(t):barrier.wait();return t.post(base+'/allocations',headers=H,json=body).status_code
    with concurrent.futures.ThreadPoolExecutor(2) as pool:codes=sorted(pool.map(race,(e,f)))
    assert codes==[200,409],codes;post(e,make(due='due2',amount='200'),422)
    # Write policy and filtered access are enforced through common commit and indexed_read.
    a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':[]}).raise_for_status();post(e,make(due='due2',amount='50'),403)
    grant(a,adm,ids['editor']);assert e.get(base,params={'as_of':'2026-03-20'}).status_code==403;post(e,make(due='due2',amount='50'),403)
    print('PASS RC16: exact TTC, approved exposure, dated allocations, scheduled dues, credit notes, customer/supplier, pending payment, generic guards, concurrency, write policies, filtered access.')
if __name__=='__main__':main()

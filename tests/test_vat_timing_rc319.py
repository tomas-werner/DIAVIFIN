"""Synthetic VAT timing workpaper; not a legal VAT calculation."""
import tempfile,sys,copy,csv,io
from pathlib import Path
from decimal import Decimal
from datetime import date
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_vat_reconciliation_rc317 import setup
from tests.test_business_cycle_rc16 import H,grant
from backend import vat_timing as vt,collaboration as c
from tests.test_records import row

def prepare(td):
    db,ids,cl,wid,url,adm,ac,j,p,req,post,propose,approve,rev=setup(td)
    a,e=cl['admin'],cl['editor']
    for iid in ('inv-a','inv-b','inv-c','cn','inv-tax-buy','cn-tax'):propose(iid)
    alloc=url+'/business-cycle/allocations'
    def transition(form,id,client,status):
        cur=client.get(url).json();r=next(x for x in cur['state']['rows'][form] if x['id']==id);r['status']=status
        client.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':[{'form_code':form,'record':r,'expected_revision':cur['row_revisions'][id]}]}).raise_for_status()
    def approve_row(form,id):
        for client,stage in ((e,'submitted'),(a,'reviewed'),(a,'approved')):transition(form,id,client,stage)
    def settle(inv,pay,amount,due=None,when='2026-02-20'):
        x=post(alloc,dict(revision=rev(),kind='payment',invoice_id=inv,source_id=pay,due_id=due,year_id='fy',allocated_on=when,amount=amount),e)['id']
        approve_row('operations.payment_allocation',x);return x
    x=settle('inv-a','pay-a','600','due1');y=settle('inv-a','pay-a','300','due2')
    # Add a new documented supplier transfer, on an independent bank statement.
    raw=a.get(url).json();s=raw['state'];add={
      'treasury.bank_account':row('bq-timing',{'code':'VT-BQ','bank_name':'Fictive','account_label':'Banque','account_id':ac['5141'],'currency_code':'MAD'},'co'),
      'treasury.bank_statement':row('st-timing',{'bank_account_id':'bq-timing','start_date':'2026-02-01','end_date':'2026-02-28','opening_balance':'600','closing_balance':'300'},'co','fy'),
      'treasury.bank_transaction':row('tx-timing',{'statement_id':'st-timing','line_number':'1','operation_date':'2026-02-20','original_label':'Virement fictif','debit':'300','credit':'0','reported_balance':'300'},'co','fy'),
      'treasury.payment':row('pay-buy-timing',{'party_id':'supplier','period_id':'period','bank_account_id':'bq-timing','bank_transaction_id':'tx-timing','payment_date':'2026-02-19','cleared_on':'2026-02-20','direction':'outgoing','method':'transfer','amount':'300','currency_code':'MAD','payment_state':'cleared','payment_reference':'Virement test'},'co','fy')}
    for form,r in add.items():s['rows'].setdefault(form,[]).append(r)
    e.put(url,headers=H,json={'revision':raw['revision'],'state':s}).raise_for_status()
    for form in ('treasury.bank_account','treasury.bank_transaction','treasury.bank_statement','treasury.payment'):approve_row(form,add[form]['id'])
    z=settle('inv-tax-buy','pay-buy-timing','300')
    def timing(**kw):return {**req(), 'frequency':'monthly','sales_regime':'receipts','regime_reference':'Regime fictif confirme','confirm_ordinary_scope':True,'evidence':[{'record_id':'pay-a','reference':'=JUSTIFICATIF-TEST'},{'record_id':'pay-buy-timing','reference':'Virement test'},{'record_id':'inv-a','reference':'Debit test'}],'deductions':[{'invoice_id':'inv-tax-buy','fraction':'0.5','reference':'Fraction fictive'}],**kw}
    return db,ids,cl,wid,url,adm,ac,j,p,timing,post,rev,(x,y,z)

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,ac,j,p,timing,post,rev,allocs=prepare(td);a,e,v,o=[cl[n] for n in ('admin','editor','viewer','outside')]
    path=url+'/accounting-reference/vat-timing'
    def run(client=v,status=200,**kw):return post(path,timing(**kw),client,status)
    before=rev();r=run();assert r['revision']==before==rev()
    assert {x['direction']:x['candidate_vat'] for x in r['totals']}=={'sale':'150.0000','purchase':'25.0000'},r
    assert len(r['events'])==3 and not r['workpaper_complete'] and not r['tax_return_eligible']
    assert {'CREDIT_NOTE','UNALLOCATED_PAYMENT'}<={x['code'] for x in r['issues']},r['issues']
    assert {x['allocation_id'] for x in r['events']}==set(allocs)
    assert {x['direction']:x['candidate_vat'] for x in run(sales_regime='debits')['totals']}=={'sale':'200.0000','purchase':'25.0000'}
    assert {x['direction']:x['candidate_vat'] for x in run(deductions=[])['totals']}['purchase'] is None
    assert {x['direction']:x['candidate_vat'] for x in run(evidence=[])['totals']}=={'sale':None,'purchase':None}
    assert {x['direction']:x['candidate_vat'] for x in run(start='2026-01-01',end='2026-03-31',frequency='quarterly')['totals']}=={'sale':'150.0000','purchase':'25.0000'}
    assert {x['direction']:x['candidate_vat'] for x in run(start='2026-03-01',end='2026-03-31')['totals']}=={'sale':None,'purchase':None}
    for bad in [dict(start='2026-02-02'),dict(end='2026-02-27'),dict(frequency='quarterly'),dict(confirm_ordinary_scope=False),dict(deductions=[{'invoice_id':'inv-a','fraction':'0.5','reference':'test'}]),dict(evidence=[{'record_id':'bad','reference':'test'}]),dict(deductions=[{'invoice_id':'inv-tax-buy','fraction':'1.1','reference':'test'}])]:run(status=422,**bad)
    run(o,404);run(status=409,revision=before-1)
    ex=v.post(path+'-export',headers=H,json={**timing(),'expected_digest':r['sha256'],'dataset':'events'});ex.raise_for_status();assert "'=JUSTIFICATIF-TEST" in ex.text;assert len(list(csv.DictReader(io.StringIO(ex.text.lstrip('\ufeff')),delimiter=';')))==3
    post(path+'-export',{**timing(),'expected_digest':'0'*64,'dataset':'json'},v,409)
    # Reject a bank link whose approval or full unique amount is lost (pure-function fault injection).
    rec=c.record_map(a.get(url).json()['state']);rr=copy.deepcopy(rec);rr['tx-timing'][1]['status']='draft'
    result=vt.report(rr,'co',vt.Request(**timing()));assert next(x for x in result['totals'] if x['direction']=='purchase')['candidate_vat'] is None
    assert any(x['code']=='PAYMENT_PROOF_REQUIRED' for x in result['issues'])
    rr=copy.deepcopy(rec);rr[allocs[0]][1]['values']['allocated_on']='2026-03-01'
    result=vt.report(rr,'co',vt.Request(**timing()));assert next(x for x in result['totals'] if x['direction']=='sale')['candidate_vat'] is None
    # Rounding telescopes even when a period has multiple small installments.
    total=Decimal(0);vat=Decimal('1');gross=Decimal('3');parts=[]
    for _ in range(3):old=vt.calc(vat,gross,total);total+=1;parts.append(vt.calc(vat,gross,total)-old)
    assert sum(parts)==vat and parts==[Decimal('0.3333'),Decimal('0.3334'),Decimal('0.3333')]
    grant(a,adm,ids['editor']);run(e,403)
    print('PASS RC31.9: documentary monthly/quarterly timing, receipts/debits, fully allocated payments, approved bank evidence, explicit purchase fraction, cumulative rounding, exclusions, stale export, scope and roles.')
if __name__=='__main__':main()

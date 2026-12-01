"""Synthetic supplier withholding worksheet; no legal tax rate assertions."""
import copy,csv,io,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_vat_reconciliation_rc317 import setup
from tests.test_business_integration_rc7 import H,grant
from tests.test_records import row
from backend import accounting_reference as ar, collaboration as c, withholding_review as wr
from fastapi import HTTPException


def setup_ras(td):
    db,ids,cl,wid,url,adm,ac,j,p,req,post,propose,approve,rev=setup(td)
    a,e=cl['admin'],cl['editor'];base=url+'/accounting-reference'
    profile=a.get(base).json()['profiles'][0]['profile']
    def rule(code,rate='0.1234',start='2026-01-01',mode='rate'):
        return dict(tax_type='RAS',code=code,mode=mode,rate=rate,valid_from=start,valid_until='2026-12-31',scope='Recette fictive',basis='Assiette fictive',legal_reference='Document de recette, non juridique')
    # Hypothetical rate: 12.34% of 500 = 61.70. This is not a legal rate.
    post(base+'/profiles',{**profile,'revision':rev(),'confirm_documented':True,'fiscal_rules':[rule('FICTIF'),rule('ZERO','0'),rule('LATE',start='2026-03-01'),rule('DOC',None,mode='documentary')]})
    raw=a.get(url).json();s=raw['state'];forms={
      'treasury.bank_account':[row('bq-ras',{'code':'RAS-BQ','bank_name':'Fictive','account_label':'Banque recette','account_id':ac['5141'],'currency_code':'MAD'},'co')],
      'treasury.bank_statement':[row('st-ras',{'bank_account_id':'bq-ras','start_date':'2026-02-01','end_date':'2026-02-28','opening_balance':'2000','closing_balance':'811.70'},'co','fy')],
      'treasury.bank_transaction':[], 'treasury.payment':[]}
    for n,pid,amount,balance in [(1,'ras-a','538.30','1461.70'),(2,'ras-b','650','811.70')]:
        tid='tx-'+pid
        forms['treasury.bank_transaction'].append(row(tid,{'statement_id':'st-ras','line_number':str(n),'operation_date':'2026-02-20','original_label':'Virement fictif','debit':amount,'credit':'0','reported_balance':balance},'co','fy'))
        forms['treasury.payment'].append(row(pid,{'party_id':'supplier','period_id':'period','bank_account_id':'bq-ras','bank_transaction_id':tid,'payment_date':'2026-02-19','cleared_on':'2026-02-20','direction':'outgoing','method':'transfer','amount':amount,'currency_code':'MAD','payment_state':'cleared','payment_reference':'Virement fictif '+pid},'co','fy'))
    for form,rows in forms.items():s['rows'].setdefault(form,[]).extend(rows)
    e.put(url,headers=H,json={'revision':raw['revision'],'state':s}).raise_for_status()
    def approve_rows(choices):
        for client,stage in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
            cur=client.get(url).json();changes=[]
            for form,id in choices:
                r=next(x for x in cur['state']['rows'][form] if x['id']==id);r['status']=stage;changes.append({'form_code':form,'record':r,'expected_revision':cur['row_revisions'][id]})
            r=client.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':changes});assert r.is_success,r.text
    approve_rows([(f,r['id']) for f,rs in forms.items() for r in rs])
    for iid,pid,amount in [('inv-tax-buy','ras-a','538.30'),('inv-c','ras-b','650')]:
        z=post(url+'/business-cycle/allocations',dict(revision=rev(),kind='payment',invoice_id=iid,source_id=pid,year_id='fy',allocated_on='2026-02-20',amount=amount),e)['id'];approve_rows([('operations.payment_allocation',z)])
    return db,ids,cl,wid,url,adm,rev


def payload(rev):
    def ev(a,ref='Justificatif fictif'):return dict(amount=str(a),reference=ref)
    return dict(revision=rev,year_id='fy',start='2026-02-01',end='2026-02-28',scope_reference='Perimetre de recette fictif',confirm_scope=True,items=[dict(invoice_id='inv-tax-buy',payment_id='ras-a',rule_code='FICTIF',basis=ev(500),withheld=ev('61.70'),booked=ev('61.70'),remitted=ev('60','=VERSEMENT-FICTIF'),operation_reference='Solde fictif')])


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,rev=setup_ras(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/accounting-reference';before=rev();q=payload(before)
    def call(body,status=200,client=v,suffix='/withholding-review'):
        r=client.post(base+suffix,headers=H,json=body);assert r.status_code==status,(status,r.status_code,r.text[:1000]);return r
    r=call(q).json();t=r['totals'];assert t=={'invoice_gross':'600.0000','bank_net':'538.3000','basis':'500.0000','withheld':'61.7000','candidate':'61.7000','booked':'61.7000','remitted':'60.0000','gross_gap':'0.0000','rate_gap':'0.0000','book_gap':'0.0000','outstanding':'1.7000'},t
    assert {i['code'] for i in r['issues']}=={'REMITTANCE_GAP'} and not r['documentary_match'] and r['arithmetic_complete'] and not r['workpaper_complete'] and not r['tax_return_eligible'] and not r['legal_applicability_verified'] and not r['published']
    assert r['digest']==ar.digest({k:v for k,v in r.items() if k!='digest'}) and rev()==before and r['items'][0]['bank_transaction_id']=='tx-ras-a'
    ex={**q,'expected_digest':r['digest']};rows=list(csv.DictReader(io.StringIO(call({**ex,'dataset':'items'},suffix='/withholding-export').text.lstrip('\ufeff')),delimiter=';'));assert len(rows)==1 and rows[0]['outstanding']=='1.7000' and rows[0]['remitted_reference']=="'=VERSEMENT-FICTIF" and rows[0]['tax_return_eligible']=='false'
    assert call({**ex,'dataset':'json'},suffix='/withholding-export').json()==r
    assert 'REMITTANCE_GAP' in call({**ex,'dataset':'issues'},suffix='/withholding-export').text
    def edited(**kw):return {**q,'items':[{**q['items'][0],**kw}]}
    same=call(edited(remitted={'amount':'61.70','reference':'Piece'})).json();assert same['documentary_match'] and same['totals']['outstanding']=='0.0000' and not same['tax_return_eligible']
    missing=call(edited(withheld=None,booked=None,remitted=None,rule_code=None)).json();assert missing['totals']['withheld'] is None and missing['totals']['outstanding'] is None and not missing['arithmetic_complete']
    zero=call(edited(rule_code='ZERO',withheld={'amount':'0','reference':'Zero explicite'})).json();assert zero['totals']['candidate']=='0.0000' and zero['totals']['gross_gap']=='-61.7000'
    doc=call(edited(rule_code='DOC')).json();assert doc['totals']['candidate'] is None and 'DOCUMENTARY_RULE' in {x['code'] for x in doc['issues']}
    bad=call(edited(withheld={'amount':'50','reference':'Piece'},booked={'amount':'45','reference':'Piece'},remitted={'amount':'60','reference':'Piece'})).json();assert {'GROSS_NET_GAP','RATE_GAP','BOOK_GAP','REMITTANCE_GAP'}=={x['code'] for x in bad['issues']};assert bad['totals']['outstanding']=='-10.0000'
    for changes in [dict(rule_code='ABSENT'),dict(rule_code='LATE')]:call(edited(**changes),409)
    for changes in [dict(invoice_id='inv-c'),dict(payment_id='pay-a'),dict(payment_id='missing'),dict(basis={'amount':'601','reference':'Piece'}),dict(booked={'amount':'-1','reference':'Piece'}),dict(remitted={'amount':'0','reference':' '}),dict(operation_reference=' ')]:call(edited(**changes),422)
    call({**q,'confirm_scope':False},422);call({**q,'items':[]},422);call({**q,'start':'2026-02-21'},422);call({**q,'revision':before-1},409);call(q,404,o)
    call({**q,'items':q['items']*2},422)
    second={**q['items'][0],'invoice_id':'inv-c','payment_id':'ras-b','withheld':{'amount':'50','reference':'Piece'},'remitted':{'amount':'50','reference':'=VERSEMENT-FICTIF'}}
    call({**q,'items':q['items']+[second]},422)
    second['remitted']['reference']='Versement B';second['booked']=None
    two=call({**q,'items':q['items']+[second]}).json();assert two['totals']['invoice_gross']=='1300.0000' and two['totals']['bank_net']=='1188.3000' and two['totals']['booked'] is None and not two['arithmetic_complete']
    call({**edited(remitted={'amount':'0','reference':'Piece'}),'expected_digest':r['digest']},409,suffix='/withholding-export')
    # Corruption tests against a copied record map (never touch real data).
    source=c.record_map(a.get(url).json()['state']);req=wr.Request(**q)
    for change in ('bank_draft','wrong_amount','wrong_party','shared_bank','extra_allocation'):
        rec=copy.deepcopy(source)
        if change=='bank_draft':rec['tx-ras-a'][1]['status']='draft'
        if change=='wrong_amount':rec['tx-ras-a'][1]['values']['debit']='539'
        if change=='wrong_party':rec['ras-a'][1]['values']['party_id']='cust'
        if change=='shared_bank':
            k,z=copy.deepcopy(rec['ras-a']);z['id']='dup-bank';z['values']['amount']='1';rec['dup-bank']=(k,z)
        if change=='extra_allocation':
            k,z=copy.deepcopy(rec[r['items'][0]['allocation_id']]);z['id']='dup-alloc';z['values']['payment_amount']='1';z['values']['invoice_amount']='1';rec['dup-alloc']=(k,z)
        try:wr.report(rec,'co',req)
        except HTTPException as exc:assert exc.status_code==422,(change,exc)
        else:raise AssertionError(change)
    # Any change invalidates the export. Source commercial balance stays intact.
    cy=a.get(url+'/business-cycle',params={'as_of':'2026-02-28'}).json();assert next(x for x in cy['invoices'] if x['id']=='inv-tax-buy')['open']=='61.7000'
    s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Modifie';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();call(ex,409,suffix='/withholding-export')
    grant(a,adm,ids['editor']);call({**q,'revision':rev()},403,e)
    print('PASS RC32.3D: source invoice/transfer/allocation, explicit RAS rule, exact gaps, missing vs zero, two-row aggregate, duplicates, five corruptions, CSV/JSON, ACL and stale exports, no settlement change.')
if __name__=='__main__':main()

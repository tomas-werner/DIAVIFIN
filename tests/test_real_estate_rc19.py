"""RC19 synthetic property, advance, notary and cash evidence checks."""
import sys,tempfile,csv,io,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_cycle_rc16 import fixture as business_fixture
from tests.test_business_integration_rc7 import H
from tests.test_records import row
from backend.real_estate import PROGRAM,UNIT,SALE,PAY,analyze,safe_csv,EXPORT_FIELDS
from backend import collaboration as c
from datetime import date


def fixture(td):
    db,ids,cl,wid,url,adm,_=business_fixture(td);a,e=cl['admin'],cl['editor']
    cur=e.get(url).json();s=cur['state'];
    def mk(id,v):return row(id,v,'co','fy')
    def unit(id,code,title,state='reserved'):return mk(id,dict(program_id='proj-imm',unit_code=code,land_title=title,label='Appartement '+code,state=state,list_price='2500',estimated_cost='1500'))
    def sale(id,uid,expected='1000'):return mk(id,dict(unit_id=uid,buyer_party_id='cust',agreed_price='2500',reservation_on='2026-02-01',expected_advance=expected,advance_due_on='2026-03-01',notary_reference='N-'+id,state='reserved'))
    def pay(id,sid,cat,received=None,**extra):return mk(id,dict(sale_id=sid,payment_category=cat,received_amount=received,**extra))
    s['rows'].update({'core.project':[mk('project-re',dict(code='DEMO-RE',name='Projet immobilier fictif'))],PROGRAM:[mk('proj-imm',dict(project_id='project-re',program_code='P-DEMO',name='Programme fictif'))],UNIT:[unit('u1','A001','TF-0001'),unit('u2','A002','TF-0002'),unit('u3','A003',''),unit('u4','A004','TF-0001','available'),unit('u5','A005','TF-0005'),unit('u6','A006','TF-0006')],SALE:[sale('s1','u1'),sale('s2','u2'),sale('s3','u3'),sale('s5','u5'),sale('s6','u6','0')],PAY:[pay('r1','s1','advance','900',payment_id='pay-a',received_on='2026-02-20',notary_received_amount='1000',notary_received_on='2026-02-10',notary_remitted_amount='900',notary_remitted_on='2026-02-20',notary_reference='N-0001'),pay('r2','s2','advance','0',expected_amount='1000'),pay('r5','s5','advance','200',received_on='2026-02-20'),pay('aid','s1','daam_sakane','0',expected_amount='500',notary_received_amount='0',notary_remitted_amount='0')]})
    e.put(url,headers=H,json={'revision':cur['revision'],'state':s}).raise_for_status()
    def transition(client,stage,select_ids=None):
        cur=client.get(url).json();changes=[]
        for code in (PROGRAM,UNIT,SALE,PAY):
            for r in cur['state']['rows'].get(code,[]):
                if select_ids is not None and r['id'] not in select_ids:continue
                r['status']=stage;changes.append({'form_code':code,'record':r,'expected_revision':cur['row_revisions'][r['id']]})
        client.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':changes}).raise_for_status()
    transition(e,'submitted');transition(a,'reviewed');transition(a,'approved')
    return db,ids,cl,wid,url,adm


def main():
  with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=fixture(td);a,e,v,o=[cl[k] for k in ('admin','editor','viewer','outside')];base=url+'/real-estate'
    def read(client=v,**kw):
        r=client.get(base,params={'as_of':'2026-03-20',**kw});r.raise_for_status();return r.json()
    r=read();sales={x['id']:x for x in r['rows']};assert r['summary']['units']==6 and r['summary']['sales']==5
    assert sales['s1']['advance_received']=='900.0000' and sales['s1']['advance_remaining']=='100.0000' and sales['s1']['overdue'] and sales['s1']['advance_status']=='partial'
    assert sales['s1']['company_received']=='900.0000' and sales['s1']['notary_balance']=='100.0000' and sales['s1']['daam_received']=='0.0000'
    assert sales['s2']['advance_status']=='unpaid' and sales['s2']['advance_remaining']=='1000.0000'
    assert sales['s3']['advance_status']=='undocumented' and sales['s3']['advance_remaining'] is None
    assert sales['s5']['advance_status']=='unverified' and sales['s5']['company_received'] is None
    assert sales['s6']['advance_status']=='not_required'
    before={x['id']:x for x in read(as_of='2026-02-15')['rows']};assert before['s1']['advance_received']=='0.0000' and before['s1']['notary_balance']=='1000.0000' and not before['s1']['overdue']
    assert read(view='stock',search='TF-0001')['total']==2
    assert read(advance_status='unpaid')['total']==1 and read(advance_status='review')['total']==4
    assert safe_csv('=1+1')=="'=1+1" and safe_csv('000123')=='000123'
    assert read(view='stock',offset=2,limit=2)['offset']==2
    assert {'MISSING_LAND_TITLE','SHARED_LAND_TITLE','MISSING_RECEIPT_LINK','UNVERIFIED_COMPANY_RECEIPT'}<={x['code'] for x in read(view='issues')['rows']}
    assert o.get(base,params={'as_of':'2026-03-20'}).status_code==404
    assert v.get(base,params={'as_of':'2026-02-30'}).status_code==422
    params={'as_of':'2026-03-20','digest':r['digest'],'view':'sales'};csvr=v.get(base+'/export',params=params);csvr.raise_for_status();assert len(list(csv.DictReader(io.StringIO(csvr.text.lstrip('\ufeff')),delimiter=';')))==5
    for view,fields in EXPORT_FIELDS.items():
        assert set(read(view=view)['rows'][0])==set(fields)
        exp=v.get(base+'/export',params={**params,'view':view});exp.raise_for_status();assert next(csv.reader(io.StringIO(exp.text.lstrip('\ufeff')),delimiter=';'))==['revision','as_of','currency','digest',*fields]
    def add(code,id,vals,status):
        cur=e.get(url).json();s=cur['state'];s['rows'].setdefault(code,[]).append(row(id,vals,'co','fy'));res=e.put(url,headers=H,json={'revision':cur['revision'],'state':s});assert res.status_code==status,(res.status_code,res.text[:500]);return res
    add(SALE,'duplicate-sale',dict(unit_id='u1',buyer_party_id='cust',agreed_price='2500',state='reserved'),422)
    add(UNIT,'duplicate-unit',dict(program_id='proj-imm',unit_code='a001',label='Duplicate',state='available'),422)
    add(PAY,'duplicate-pay',dict(sale_id='s2',payment_category='advance',payment_id='pay-a',received_amount='900',received_on='2026-02-20'),422)
    add(PAY,'notary-over',dict(sale_id='s2',payment_category='advance',notary_received_amount='10',notary_remitted_amount='11'),422)
    add(PAY,'bad-ref',dict(sale_id='missing',payment_category='advance'),422)
    add(PAY,'future-advance',dict(sale_id='s2',payment_category='advance',expected_amount='250'),200)
    assert v.get(base+'/export',params=params).status_code==409
    a.put(adm+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{}}).raise_for_status()
    assert v.get(base,params={'as_of':'2026-03-20'}).status_code==403 and v.get(base+'/export',params=params).status_code==403
    assert e.get(base,params={'as_of':'2026-03-20'}).status_code==200
    # Payment without independent approval is not treated as cash even if the property row is approved.
    cur=e.get(url).json();records=c.record_map(cur['state']);modified=copy.deepcopy(records);modified['pay-a'][1]['status']='draft'
    s=next(x for x in analyze(modified,date(2026,3,20))['sales'] if x['id']=='s1');assert s['advance_status']=='unverified' and s['company_received'] is None
    # Check the existing bank receipt evidence path and preserve cheque identifiers.
    bank=copy.deepcopy(records)
    def bankrow(id,values,year='fy'):
        return {**row(id,values,'co',year),'status':'approved'}
    bank['bank-re']=('treasury.bank_account',bankrow('bank-re',{'code':'B1','currency_code':'MAD'},''))
    bank['st-re']=('treasury.bank_statement',bankrow('st-re',{'bank_account_id':'bank-re','start_date':'2026-02-01','end_date':'2026-02-28'}))
    bank['tx-re']=('treasury.bank_transaction',bankrow('tx-re',{'statement_id':'st-re','operation_date':'2026-02-20','debit':'0','credit':'900','cheque_number':'000123'}))
    bank['pay-a'][1]['values'].update(method='cheque',cheque_number='000123',cash_account_id=None,bank_account_id='bank-re',bank_transaction_id='tx-re')
    b=analyze(bank,date(2026,3,20));p=next(x for x in b['payments'] if x['id']=='r1');assert p['verified_received']=='900.0000' and p['cheque_number']=='000123'
    bank['pay-a'][1]['values']['payment_state']='pending';p=next(x for x in analyze(bank,date(2026,3,20))['payments'] if x['id']=='r1');assert p['verified_received'] is None
    print('PASS RC19: property register, partial/unpaid/unknown advances, notary remittance not double-counted, cutoff, duplicate guards, export freshness and access isolation.')
if __name__=='__main__':main()

"""RC22 documentary property projection, not a financial or aid certification."""
import copy
import sys
import tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, analysis_projection as ap, unified_projection as u, unified_read as reader
from tests.test_operational_bi_v4rc8 import populate
from tests.test_commercial_projection_v4rc22 import add_commercial
from tests.test_governance_projection_v4rc22 import add_governance
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H

PROGRAM,UNIT,SALE,PAY=ap.PROPERTY_SPECS

def add_property(state):
    rows=state['rows']
    invoice=next(r for r in rows['operations.invoice'] if r['values']['direction']=='sale')
    buyer=invoice['values']['party_id']
    payment=next(r for r in rows['treasury.payment'] if r['values']['direction']=='incoming' and r['values']['party_id']==buyer)
    fixtures={
        PROGRAM:('property-program',dict(project_id='gov-project',program_code='000007',name='Programme fictif',planned_units=15,land_cost='100000.1234',construction_budget='200000.1234',progress='0.12345678',expected_completion='2027-01-01')),
        UNIT:('property-unit',dict(program_id='property-program',unit_code='000001',land_title='000012/07',label='Appartement fictif',unit_type='apartment',building='A',floor_label='01',surface_m2='80.123456',list_price='100000.1234',estimated_cost='60000.1234',state='reserved')),
        SALE:('property-sale',dict(unit_id='property-unit',buyer_party_id=buyer,contract_id='contract',invoice_id=invoice['id'],agreed_price='100000.1234',reservation_on='2026-02-01',preliminary_contract_on='2026-02-10',expected_advance='1000.1234',advance_due_on='2026-03-01',notary_name='Notaire fictif',notary_reference='000002',state='contracted')),
        PAY:('property-payment',dict(sale_id='property-sale',payment_id=payment['id'],payment_category='daam_sakane',expected_amount='300.1234',expected_on='2026-03-01',received_amount=str(payment['values']['amount']),received_on=payment['values'].get('cleared_on'),notary_received_amount='100.1234',notary_received_on='2026-02-10',notary_remitted_amount='50.1234',notary_remitted_on='2026-02-15',notary_reference='000003')),
    }
    for form,(rid,v) in fixtures.items():rows[form]=[row(rid,v,'co','fy')]
    return state


def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td)
        a,e=cl['admin'],cl['editor']; current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current(); state=add_property(add_governance(add_commercial(copy.deepcopy(raw['state']))))
        e.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
        raw=current();s,rev=raw['state'],raw['revision'];p=u.prepare(s,wid,rev);report=p['report']['analysis_history']
        assert report['counts']==dict.fromkeys(set(ap.COMMERCIAL_SPECS)|set(ap.GOVERNANCE_SPECS)|set(ap.PROPERTY_SPECS),1),report
        assert not report['excluded'] and not report['property_receipts_certified']
        assert a.get(url+'/unified-projection').raise_for_status().json()==p['report']
        assert e.get(url+'/unified-projection').status_code==403
        cases=[
            (PROGRAM,'project_id','missing','reference_not_projected'),
            (PROGRAM,'planned_units',-1,'invalid_or_unsupported_value'),
            (PROGRAM,'progress','1.00000001','invalid_or_unsupported_value'),
            (PROGRAM,'land_cost','10.12345','invalid_or_unsupported_value'),
            (UNIT,'program_id','gov-project','reference_not_projected'),
            (UNIT,'item_id','article','invalid_or_unsupported_value'),
            (UNIT,'surface_m2','80.1234567','invalid_or_unsupported_value'),
            (UNIT,'state','unknown','invalid_or_unsupported_value'),
            (SALE,'expected_advance','100001','invalid_or_unsupported_value'),
            (SALE,'final_deed_on','2026-01-01','invalid_or_unsupported_value'),
            (SALE,'contract_id','missing','reference_not_projected'),
            (SALE,'source_document_id','not-mapped','document_reference'),
            (PAY,'payment_category','unsupported','invalid_or_unsupported_value'),
            (PAY,'received_amount','999','invalid_or_unsupported_value'),
            (PAY,'received_on','2026-02-17','invalid_or_unsupported_value'),
            (PAY,'notary_remitted_amount','101','invalid_or_unsupported_value'),
            (PAY,'notary_remitted_on','2026-02-01','invalid_or_unsupported_value'),
            (PAY,'expected_amount','-1','invalid_or_unsupported_value'),
            (PAY,'cheque_number','000002','unmapped_field'),
        ]
        for form,field,value,reason in cases:
            bad=copy.deepcopy(s);bad['rows'][form][0]['values'][field]=value
            rep=u.prepare(bad,wid,rev)['report']['analysis_history']
            assert rep['excluded'].get(form+'.'+reason)==1,(form,field,rep)
            assert form not in rep['counts']
        for form in (PROGRAM,UNIT,SALE,PAY):
            bad=copy.deepcopy(s);bad['rows'][form][0]['company']='other'
            assert u.prepare(bad,wid,rev)['report']['analysis_history']['excluded'].get(form+'.scope')==1
        # A conflicting active sale or linked receipt must not win merely by order.
        for form in (SALE,PAY):
            bad=copy.deepcopy(s);dup=copy.deepcopy(bad['rows'][form][0]);dup['id']='duplicate-'+form;bad['rows'][form].append(dup)
            rep=u.prepare(bad,wid,rev)['report']['analysis_history'];assert rep['excluded'].get(form+'.invalid_or_unsupported_value')==2,rep
        bad=copy.deepcopy(s);bad['rows'][UNIT][0]['values']['land_title']='';bad['rows'][SALE][0]['values']['expected_advance']=None
        bad['rows'][PAY][0]['values'].update(received_amount=None,received_on=None,payment_id=None)
        p2=u.prepare(bad,wid,rev)['analysis_history'];v={r['table']:r['values'] for r in p2['rows']}
        assert v[UNIT]['land_title'] is None and v[SALE]['expected_advance'] is None and v[PAY]['received_amount'] is None
        # A development can span years; preserve source years in provenance.
        multi=copy.deepcopy(s);multi['rows']['core.fiscal_year'].append(row('fy2025',dict(label='2025',start_date='2025-01-01',end_date='2025-12-31'),'co'))
        for form in (PROGRAM,UNIT):multi['rows'][form][0]['year']='fy2025'
        mp=u.prepare(multi,wid,rev)['report']['analysis_history']
        assert not mp['excluded'] and all(mp['counts'][t]==1 for t in ap.PROPERTY_SPECS)
        # Shared master titles are documentary warnings, not unique unit IDs.
        shared=copy.deepcopy(s);other=copy.deepcopy(shared['rows'][UNIT][0]);other['id']='other-unit';other['values'].update(unit_code='000002',state='available');shared['rows'][UNIT].append(other)
        assert u.prepare(shared,wid,rev)['report']['analysis_history']['counts'][UNIT]==2
        for form,key in ((PROGRAM,'program_code'),(UNIT,'unit_code')):
            bad=copy.deepcopy(s);dup=copy.deepcopy(bad['rows'][form][0]);dup['id']='duplicate-'+form;dup['values'][key]=' '+dup['values'][key]+' ';bad['rows'][form].append(dup)
            rep=u.prepare(bad,wid,rev)['report']['analysis_history'];assert rep['excluded'].get(form+'.invalid_or_unsupported_value')==2,rep
        def check(engine):
            with engine.begin() as conn:
                proof=reader.read_verified(conn,s,wid,rev)['evidence']['migration_readback']
                assert proof['tables_checked']==99 and all(proof['rows_by_table'][t]==1 for t in ap.PROPERTY_SPECS)
                assert conn.execute(text('SELECT land_title FROM sector.property_unit')).scalar_one()=='000012/07'
                assert Decimal(conn.execute(text('SELECT surface_m2 FROM sector.property_unit')).scalar_one())==Decimal('80.123456')
                assert conn.execute(text('SELECT payment_category FROM sector.property_payment')).scalar_one()=='daam_sakane'
                for sql in ("UPDATE sector.property_program SET project_id=999", "UPDATE sector.property_unit SET land_title='12/07'", "UPDATE sector.property_sale SET buyer_party_id=999", "UPDATE sector.property_sale SET expected_advance='0'", "UPDATE sector.property_payment SET payment_id=999", "UPDATE sector.property_payment SET notary_remitted_amount='0'", "UPDATE sector.property_payment SET validation_status='approved'", "INSERT INTO sector.property_payment(id,company_id) VALUES(999,1)"):
                    tx=conn.begin_nested()
                    try:
                        conn.execute(text(sql))
                        try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Changed target accepted '+sql)
                        except ValueError:pass
                    finally:tx.rollback()
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                print('PASS RC22 property readback:',proof['tables_checked'],'tables;',proof['rows_checked'],'rows;',proof['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=check)
        assert current()['state']==s and current()['revision']==rev
        c._engine.dispose();c._engine=None
        print('PASS 4 property forms; 27 invalid/conflicting source scenarios, 8 target alterations; missing values preserved; no official posting')

if __name__=='__main__':main()

"""RC22 documentary orders and inventory. Local SQLite query/transaction fixture only."""
import copy
import sys
import tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, analysis_projection as ap, unified_projection as u, unified_read as reader
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H


def add_commercial(state):
    rows=state['rows']
    party=next(r['id'] for r in rows['operations.party'] if r['values']['code']=='C001')
    invoice=next(r['id'] for r in rows['operations.invoice'] if r['values']['direction']=='sale')
    fixtures={
        'operations.item':('article',dict(code='000007',name='Article fictif',item_type='goods',unit='kg',standard_cost='10.1234',active=False)),
        'operations.warehouse':('warehouse',dict(code='000001',name='Depot fictif',location='Recette')),
        'operations.contract':('contract',dict(party_id=party,reference='000013',contract_type='sale',start_date='2026-02-01',end_date='2026-12-31',amount='1200.1234',currency_code='MAD')),
        'operations.order_header':('order',dict(party_id=party,contract_id='contract',order_number='000011',direction='sale',order_date='2026-02-03',expected_delivery='2026-02-15',currency_code='MAD')),
        'operations.order_line':('order-line',dict(order_id='order',item_id='article',line_number=1,quantity='12.123456',unit_price='20.1234',discount_rate='0.12345678')),
        'operations.delivery':('delivery',dict(order_line_id='order-line',delivery_date='2026-02-15',quantity='2.123456',reference='000014')),
        'operations.stock_movement':('stock-move',dict(period_id='wrong-period',item_id='article',warehouse_id='warehouse',movement_date='2026-02-14',movement_type='receipt',quantity='14.123456',unit_cost='10.1234',lot_reference='000015')),
        'operations.stock_count':('stock-count',dict(period_id='wrong-period',item_id='article',warehouse_id='warehouse',count_date='2026-02-28',expected_quantity='12',actual_quantity='11.123456',unit_cost='10.1234',impairment='1.1234',valuation_method='CUMP',last_movement_date='2026-02-15')),
        'operations.receivable_issue':('issue',dict(invoice_id=invoice,assessment_date='2026-02-20',issue_type='provision',exposure='100.1234',provision_rate='0.12345678',provision_amount='12.1234',reason='Evaluation fictive')),
    }
    for form,(rid,vals) in fixtures.items():
        rows[form]=[row(rid,vals,'co','' if form in ap.PERMANENT else 'fy')]
    return state


def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td)
        a,e=cl['admin'],cl['editor']; current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current(); state=add_commercial(copy.deepcopy(raw['state']))
        e.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
        raw=current();s,rev=raw['state'],raw['revision'];p=u.prepare(s,wid,rev);report=p['report']['analysis_history']
        assert report['counts']==dict.fromkeys(ap.COMMERCIAL_SPECS,1),report
        assert not report['excluded'] and not report['stock_or_receivables_certified']
        assert a.get(url+'/unified-projection').raise_for_status().json()==p['report']
        assert e.get(url+'/unified-projection').status_code==403
        for form,field,value,reason in [
            ('operations.item','active','false','invalid_or_unsupported_value'),('operations.item','standard_cost','10.12345','invalid_or_unsupported_value'),
            ('operations.warehouse','establishment_id','missing','reference_not_projected'),('operations.contract','end_date','2026-01-31','invalid_or_unsupported_value'),
            ('operations.contract','source_document_id','missing','document_reference'),('operations.order_header','contract_id','missing','reference_not_projected'),
            ('operations.order_header','currency_code','EUR','invalid_or_unsupported_value'),('operations.order_header','order_date','2026-01-31','invalid_or_unsupported_value'),
            ('operations.order_line','quantity','0','invalid_or_unsupported_value'),('operations.order_line','quantity','0.1234567','invalid_or_unsupported_value'),
            ('operations.order_line','discount_rate','1.01','invalid_or_unsupported_value'),('operations.delivery','delivery_date','2026-01-01','invalid_or_unsupported_value'),
            ('operations.delivery','quantity','99','invalid_or_unsupported_value'),('operations.stock_movement','movement_date','2026-03-01','invalid_or_unsupported_value'),
            ('operations.stock_movement','warehouse_id','article','reference_not_projected'),('operations.stock_movement','movement_type','transfer_in','invalid_or_unsupported_value'),
            ('operations.stock_count','impairment','999','invalid_or_unsupported_value'),('operations.stock_count','last_movement_date','2026-03-01','invalid_or_unsupported_value'),
            ('operations.receivable_issue','provision_amount','999','invalid_or_unsupported_value'),('operations.receivable_issue','assessment_date','2026-02-01','invalid_or_unsupported_value'),
            ('operations.receivable_issue','unknown','unmapped','unmapped_field')]:
            bad=copy.deepcopy(s);bad['rows'][form][0]['values'][field]=value
            rep=u.prepare(bad,wid,rev)['report']['analysis_history']
            assert rep['excluded'].get(form+'.'+reason)==1,(form,field,rep)
            assert form not in rep['counts']
        for form,field,value in [('operations.item','company','other'),('operations.warehouse','year','fy')]:
            bad=copy.deepcopy(s);bad['rows'][form][0][field]=value
            rep=u.prepare(bad,wid,rev)['report']['analysis_history']
            assert rep['excluded'].get(form+'.scope')==1,rep
        bad=copy.deepcopy(s);dupe=copy.deepcopy(bad['rows']['operations.item'][0]);dupe['id']='dupe';bad['rows']['operations.item'].append(dupe)
        try:u.prepare(bad,wid,rev);raise AssertionError('Duplicate code accepted')
        except ValueError as ex:assert 'identite cible ambigue' in str(ex)
        bad=copy.deepcopy(s);extra=copy.deepcopy(bad['rows']['operations.delivery'][0]);extra['id']='extra-delivery';extra['values'].update(quantity='12.000001',reference='000016');bad['rows']['operations.delivery'].append(extra)
        try:u.prepare(bad,wid,rev);raise AssertionError('Cumulative excess accepted')
        except ValueError as ex:assert 'Livraisons cumulees' in str(ex)
        def check(engine):
            with engine.begin() as conn:
                proof=reader.read_verified(conn,s,wid,rev)['evidence']['migration_readback']
                assert proof['tables_checked']==99 and all(proof['rows_by_table'][t]==1 for t in ap.COMMERCIAL_SPECS)
                for sql in ("UPDATE operations.item SET code='7'", "UPDATE operations.warehouse SET establishment_id=999", "UPDATE operations.contract SET party_id=999", "UPDATE operations.order_header SET contract_id=NULL", "UPDATE operations.order_line SET quantity='12.123457'", "UPDATE operations.delivery SET order_line_id=999", "UPDATE operations.stock_movement SET unit_cost='10.1235'", "UPDATE operations.stock_count SET impairment='0'", "UPDATE operations.receivable_issue SET validation_status='approved'", "INSERT INTO operations.item(id,company_id) VALUES(999,1)"):
                    tx=conn.begin_nested()
                    try:
                        conn.execute(text(sql))
                        try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Changed target accepted '+sql)
                        except ValueError:pass
                    finally:tx.rollback()
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                assert Decimal(conn.execute(text('SELECT quantity FROM operations.order_line')).scalar_one())==Decimal('12.123456')
                print('PASS RC22 commercial readback:',proof['tables_checked'],'tables;',proof['rows_checked'],'rows;',proof['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=check)
        assert current()['state']==s and current()['revision']==rev
        c._engine.dispose();c._engine=None
        print('PASS RC22 9 commercial and stock forms; 25 source cases and 10 target alterations refused; no official posting')

if __name__=='__main__':main()

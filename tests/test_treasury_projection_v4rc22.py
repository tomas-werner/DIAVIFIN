"""RC22 consolidation: documentary treasury, exact SQL readback and blocked data."""
import copy
import sys
import tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, treasury_projection as t, unified_projection as u, unified_read as reader
from backend import migration_readback as migration, cutover_readiness as cut
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H
from tools.audit_cloud7 import build_inventory


def add_treasury(state):
    rows=state['rows']
    pay=next(r for r in rows['treasury.payment'] if r['values']['direction']=='outgoing')
    chq=next(r for r in rows['treasury.payment'] if r['values']['method']=='cheque')
    party=pay['values']['party_id']
    fin=dict(reference='000001',lender='Banque de recette',financing_type='loan',currency_code='MAD',authorized_amount='2000.0000',drawn_amount='1500.0000',start_date='2026-01-01',maturity_date='2027-01-01',interest_type='fixed',annual_rate='0.03245678',grace_months=0)
    due=dict(financing_id='fin',due_date='2026-02-16',principal_due='90.0000',interest_due='9.0000',fees_due='1.0000',remaining_principal='1410.0000',schedule_version=1)
    debt=dict(schedule_id='due',payment_id=pay['id'],principal_paid='90.0000',interest_paid='9.0000',fees_paid='1.0000')
    rows[t.FIN]=[row('fin',fin,'co','fy')]
    rows[t.SCHEDULE]=[row('due',due,'co','fy')]
    rows[t.PAYMENT]=[row('debt',debt,'co','fy')]
    rows[t.GUARANTEE]=[row('guarantee',dict(financing_id='fin',party_id=party,guarantee_type='caution',direction='given',amount='500',currency_code='MAD',start_date='2026-01-01',expiry_date='2027-01-01'),'co','fy')]
    rows[t.COVENANT]=[row('cov',dict(financing_id='fin',indicator_code='DSCR',operator='>=',threshold='1.25000001',actual_value='1.34999999',measurement_date='2026-02-28'),'co','fy')]
    rows[t.CHEQUE]=[row('chq',dict(payment_id=chq['id'],cheque_number='000012',issued_on='2026-02-14',received_on='2026-02-15',state='received'),'co','fy')]
    return state


def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td)
        a,e=cl['admin'],cl['editor']
        for entry in a.get(url).raise_for_status().json()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':a.get(url).raise_for_status().json()['revision'],'action':action}).raise_for_status()
        raw=a.get(url).raise_for_status().json(); rev=raw['revision']
        s=add_treasury(copy.deepcopy(raw['state']))
        # Persist normal records through the existing guarded API; the diagnostic
        # should report these exact rows from the indexed pilot, not the fixture.
        put=e.put(url,headers=H,json={'revision':rev,'state':s});put.raise_for_status()
        current=a.get(url).raise_for_status().json(); original=current['state'];rev=current['revision'];s=copy.deepcopy(original)
        p=u.prepare(s,wid,rev);report=p['report']['treasury_history']
        assert report['counts']==dict.fromkeys(t.TABLES,1),report
        assert not report['excluded'] and not report['debt_balance_certified']
        assert a.get(url+'/unified-projection').raise_for_status().json()==p['report']
        assert cut.inventory(s,wid,rev)['totals']['projection_candidate']==p['report']['coverage']['projected']
        bad=copy.deepcopy(s)
        bad['rows'][t.FIN].extend([row('fin-doc',{**bad['rows'][t.FIN][0]['values'],'reference':'DOC','source_document_id':'missing'},'co','fy'),row('fin-bad',{**bad['rows'][t.FIN][0]['values'],'reference':'BAD','annual_rate':'0.123456789'},'co','fy')])
        bad['rows'][t.COVENANT].append(row('bad-cov',{**bad['rows'][t.COVENANT][0]['values'],'financing_id':'fin-doc'},'co','fy'))
        bad['rows'][t.CHEQUE].append(row('wrong-chq',{**bad['rows'][t.CHEQUE][0]['values'],'cheque_number':'12'},'co','fy'))
        q=u.prepare(bad,wid,rev)['report']['treasury_history']
        assert q['counts']==report['counts'] and q['excluded']=={t.FIN+'.document_reference':1,t.FIN+'.invalid_or_unsupported_value':1,t.COVENANT+'.reference_not_projected':1,t.CHEQUE+'.invalid_or_unsupported_value':1},q
        for form, field, value in [(t.PAYMENT,'principal_paid','91'),(t.PAYMENT,'fees_paid','2')]:
            b=copy.deepcopy(s);b['rows'][form][0]['values'][field]=value
            try:u.prepare(b,wid,rev);raise AssertionError('Over-allocation accepted')
            except ValueError as exc:assert 'suraffect' in str(exc)
        b=copy.deepcopy(s);b['rows'][t.FIN].append(row('dup-fin',b['rows'][t.FIN][0]['values'],'co','fy'))
        try:u.prepare(b,wid,rev);raise AssertionError('Duplicate financing accepted')
        except ValueError as exc:assert 'ambigue' in str(exc)
        inventory=build_inventory()
        for table, refs in t.REFERENCES.items():
            assert t.FIELDS[table]<=set(inventory.tables[table]['columns'])
            for field,target in refs.items():assert (table,('company_id',field),target,('company_id','id')) in inventory.fks
        def check(engine):
            with engine.begin() as conn:
                proof=reader.read_verified(conn,s,wid,rev)['evidence']['migration_readback'];assert proof['tables_checked']==99
                assert all(proof['rows_by_table'][table]==1 for table in t.TABLES)
                assert conn.execute(text('SELECT cheque_number FROM treasury.cheque')).scalar_one()=='000012'
                assert Decimal(conn.execute(text('SELECT annual_rate FROM treasury.financing')).scalar_one())==Decimal('0.03245678')
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                for sql in ("UPDATE treasury.financing SET authorized_amount='1999'","UPDATE treasury.debt_schedule SET financing_id=999","UPDATE treasury.debt_payment SET principal_paid='89'","UPDATE treasury.guarantee SET party_id=NULL","UPDATE treasury.covenant SET threshold='1.25'","UPDATE treasury.cheque SET cheque_number='12'","UPDATE treasury.financing SET validation_status='approved'","INSERT INTO treasury.covenant(id,company_id) VALUES(999,1)"):
                    tx=conn.begin_nested()
                    try:
                        conn.execute(text(sql))
                        try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Modified target accepted')
                        except ValueError:pass
                    finally:tx.rollback()
                print('PASS RC22 consolidated exact readback:',proof['tables_checked'],'tables;',proof['rows_checked'],'rows;',proof['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=check)
        assert a.get(url).json()['state']==original
        c._engine.dispose();c._engine=None
        print('PASS RC22 consolidated treasury: six persisted forms, four explicit exclusions, two over-allocations and one ambiguous financing refused; eight target alterations refused; no official posting.')

if __name__=='__main__':main()

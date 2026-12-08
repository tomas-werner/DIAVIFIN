"""Documentary mapping and adjustment projection, never official accounting."""
import copy
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, analysis_projection as ap, unified_projection as u, unified_read as reader
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H

MAP, ADJ = ap.ACCOUNTING_SPECS

def add_accounting(state):
    rows=state['rows']
    rows[MAP]=[row('mapping-test',dict(account_id='cash',statement_type='balance_sheet',line_code='000012',sign_multiplier=-1,allocation_ratio='0.87543210',mapping_version=3,valid_from='2026-01-01',valid_until='2026-12-31'),'co')]
    rows[ADJ]=[row('adjustment-test',dict(period_id='wrong-period',account_id='cash',original_amount='100.0001',adjusted_amount='50.0000',delta='-50.0001',reason='Retraitement fictif',method='documentaire',impact_note='Sans ecriture officielle'),'co','fy')]
    return state

def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td)
        a,e=cl['admin'],cl['editor'];current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current();s=add_accounting(copy.deepcopy(raw['state']));rev=raw['revision']
        p=u.prepare(s,wid,rev);report=p['report']['analysis_history']
        assert report['counts']==dict.fromkeys(ap.ACCOUNTING_SPECS,1),report
        assert not report['excluded'] and not report['mapping_certified'] and not report['financial_adjustments_approved'] and not report['official_posting']
        cases=[
            (MAP,'account_id','unknown','reference_not_projected'),
            (MAP,'statement_type','bad','invalid_or_unsupported_value'),
            (MAP,'line_code','','invalid_or_unsupported_value'),
            (MAP,'sign_multiplier',0,'invalid_or_unsupported_value'),
            (MAP,'sign_multiplier',True,'invalid_or_unsupported_value'),
            (MAP,'allocation_ratio','1.00000001','invalid_or_unsupported_value'),
            (MAP,'allocation_ratio','0.123456789','invalid_or_unsupported_value'),
            (MAP,'mapping_version',0,'invalid_or_unsupported_value'),
            (MAP,'valid_until','2025-12-31','invalid_or_unsupported_value'),
            (MAP,'source_document_id','unmapped','document_reference'),
            (ADJ,'period_id','missing','reference_not_projected'),
            (ADJ,'account_id','missing','reference_not_projected'),
            (ADJ,'original_amount','0.00001','invalid_or_unsupported_value'),
            (ADJ,'adjusted_amount','10000000000000000','invalid_or_unsupported_value'),
            (ADJ,'delta','50.0001','invalid_or_unsupported_value'),
            (ADJ,'delta','-50.00011','invalid_or_unsupported_value'),
            (ADJ,'reason','','invalid_or_unsupported_value'),
            (ADJ,'approved_by','unmapped','user_reference'),
            (ADJ,'source_document_id','unmapped','document_reference'),
            (ADJ,'unknown_field','retain me','unmapped_field'),
        ]
        for form,field,value,reason in cases:
            bad=copy.deepcopy(s);bad['rows'][form][0]['values'][field]=value
            rep=u.prepare(bad,wid,rev)['report']['analysis_history']
            assert rep['excluded'].get(form+'.'+reason)==1,(form,field,rep)
            assert form not in rep['counts']
        bad=copy.deepcopy(s);bad['rows'][ADJ][0]['values'].update(original_amount='-9999999999999999.9999',adjusted_amount='9999999999999999.9999',delta=None)
        assert u.prepare(bad,wid,rev)['report']['analysis_history']['excluded'].get(ADJ+'.invalid_or_unsupported_value')==1
        for form in (MAP,ADJ):
            bad=copy.deepcopy(s);bad['rows'][form][0]['company']='other'
            assert u.prepare(bad,wid,rev)['report']['analysis_history']['excluded'].get(form+'.scope')==1
        for form,year in ((MAP,'fy'),(ADJ,None)):
            bad=copy.deepcopy(s);bad['rows'][form][0]['year']=year
            assert u.prepare(bad,wid,rev)['report']['analysis_history']['excluded'].get(form+'.scope')==1
        def extra(overrides):
            other=copy.deepcopy(s);dup=copy.deepcopy(other['rows'][MAP][0]);dup['id']='other-rule';dup['values'].update(overrides);other['rows'][MAP].append(dup);return other
        for changes,match in (({},'identite cible ambigue'),({'line_code':'OTHER','allocation_ratio':'0.2'},'allocations simultanees'),({'line_code':'OTHER','allocation_ratio':'0.2','valid_from':'2026-12-31','valid_until':None},'allocations simultanees')):
            try:u.prepare(extra(changes),wid,rev);raise AssertionError('Conflicting mapping accepted')
            except ValueError as exc:assert match in str(exc),str(exc)
        for changes in ({'line_code':'OTHER','allocation_ratio':'0.12456790'}, {'line_code':'OTHER','allocation_ratio':'1','valid_from':'2027-01-01','valid_until':None}):
            assert u.prepare(extra(changes),wid,rev)['report']['analysis_history']['counts'][MAP]==2
        absent=copy.deepcopy(s);absent['rows'][ADJ][0]['values'].pop('delta');absent['rows'][MAP][0]['values'].pop('sign_multiplier');absent['rows'][MAP][0]['values'].pop('allocation_ratio')
        alt=u.prepare(absent,wid,rev)['report']['analysis_history'];assert alt['counts']==dict.fromkeys(ap.ACCOUNTING_SPECS,1) and alt['sql_defaults_applied']=={MAP+'.sign_multiplier':1,MAP+'.allocation_ratio':1}
        def check(engine):
            with engine.begin() as conn:
                proof=reader.read_verified(conn,s,wid,rev)['evidence']['migration_readback']
                assert proof['tables_checked']==99 and all(proof['rows_by_table'][t]==1 for t in (MAP,ADJ))
                assert Decimal(conn.execute(text('SELECT allocation_ratio FROM accounting.mapping_rule')).scalar_one())==Decimal('0.87543210')
                assert conn.execute(text('SELECT line_code FROM accounting.mapping_rule')).scalar_one()=='000012'
                assert Decimal(conn.execute(text('SELECT delta FROM accounting.adjustment')).scalar_one())==Decimal('-50.0001')
                for sql in ("UPDATE accounting.mapping_rule SET allocation_ratio='0.2'", "UPDATE accounting.mapping_rule SET account_id=999", "UPDATE accounting.mapping_rule SET line_code='12'", "UPDATE accounting.mapping_rule SET validation_status='approved'", "UPDATE accounting.adjustment SET adjusted_amount='100'", "UPDATE accounting.adjustment SET period_id=999", "UPDATE accounting.adjustment SET approved_by=999", "UPDATE accounting.adjustment SET validation_status='approved'", "INSERT INTO accounting.adjustment(id,company_id) VALUES(999,1)"):
                    tx=conn.begin_nested()
                    try:
                        conn.execute(text(sql))
                        try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Changed target accepted '+sql)
                        except ValueError:pass
                    finally:tx.rollback()
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                print('PASS accounting readback:',proof['tables_checked'],'tables;',proof['rows_checked'],'rows;',proof['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=check)
        assert current()['state']==raw['state'] and current()['revision']==rev
        c._engine.dispose();c._engine=None
        print('PASS accounting mapping and adjustment; 28 invalid/conflicting source cases, 9 target alterations; no posting')
if __name__=='__main__':main()

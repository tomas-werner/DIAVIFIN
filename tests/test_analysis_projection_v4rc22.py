"""RC22: legal, strategy and risk records with exact, independent SQL readback.
The local target is a SQLite query fixture, not a PostgreSQL certification.
"""
import copy
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from sqlalchemy import text
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, analysis_projection as ap, unified_projection as u
from backend import unified_read as reader, cutover_readiness as cut, migration_readback as mr
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H
from tools.audit_cloud7 import build_inventory


def add_analysis(state):
    rows = state['rows']
    party = rows['operations.party'][0]['id']
    fixtures = {
        'legal.agreement': ('agreement', dict(reference='000012', agreement_type='lease', party_id=party, subject='Bail de recette', signed_on='2026-01-02', start_date='2026-01-01', end_date='2026-12-31', amount='12000.1234', currency_code='MAD')),
        'legal.compliance_obligation': ('obligation', dict(obligation_type='insurance', label='Assurance fictive', authority='Autorite fictive', issued_on='2026-01-01', due_on='2026-02-28', coverage_amount='1000')),
        'legal.assembly': ('assembly', dict(assembly_type='ordinary', meeting_date='2026-02-10', decision_summary='Decision de recette', filing_date='2026-02-20')),
        'legal.litigation': ('litigation', dict(reference='000013', subject='Litige fictif', opened_on='2026-02-01', probability='0.12345678', claim_amount='300.0123', estimated_loss='100', provision_amount='0', currency_code='MAD')),
        'strategy.business_model': ('model', dict(period_id='wrong-period', customer_segments='Entreprises', value_propositions='Services')),
        'strategy.market_observation': ('market', dict(period_id='wrong-period', market_name='Marche fictif', growth_rate='-0.12345678', market_share='0.23456789', notes='Observation de recette')),
        'strategy.assessment': ('assessment', dict(period_id='wrong-period', framework='swot', category='threat', factor='Test', importance=5, probability='0.2', financial_impact='-250.1234')),
        'strategy.objective': ('objective', dict(period_id='wrong-period', code='OBJ01', label='Objectif fictif', baseline_value='-50.1234', target_value='100.5678', unit='MAD')),
        'strategy.action_plan': ('action', dict(objective_id='objective', action_label='Action fictive', start_on='2026-02-01', due_on='2026-02-28', progress='0.12345678', estimated_cost='100')),
        'risk.register': ('risk', dict(period_id='wrong-period', code='R01', category='financial', label='Risque fictif', probability='0.34567891', impact_level=4, impact_amount='2000', residual_probability='0.1', residual_impact_level=2)),
        'risk.control': ('control', dict(risk_id='risk', code='C01', label='Controle fictif', effectiveness=3, active=False)),
        'risk.control_test': ('control-test', dict(control_id='control', period_id='wrong-period', tested_on='2026-02-10', result='partial', sample_size=0, severity=2, finding='Constat fictif')),
        'risk.incident': ('incident', dict(risk_id='risk', occurred_on='2026-02-15', label='Incident fictif', loss_amount='50.0001', currency_code='MAD')),
        'risk.mitigation': ('mitigation', dict(risk_id='risk', control_test_id='control-test', action_label='Correction fictive', budget='500', progress='0.01234567')),
        'risk.scorecard': ('scorecard', dict(period_id='wrong-period', model_code='M01', label='Modele fictif', methodology='Methode de recette')),
        'risk.score_criterion': ('criterion', dict(scorecard_id='scorecard', indicator_code='I01', weight='0.12345678', threshold_low='-1.00000001', threshold_high='1.00000001', observed_value='0.12345678', score_value='0.12345678')),
    }
    for form, (rid, values) in fixtures.items():
        rows[form] = [row(rid, values, 'co', 'fy')]
    return state


def main():
    with tempfile.TemporaryDirectory() as td:
        _, _, clients, wid, url, _ = populate(td)
        a, e = clients['admin'], clients['editor']
        current = lambda: a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who, action in ((e, 'submit'), (a, 'review'), (a, 'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action', headers=H, json={'revision':current()['revision'], 'action':action}).raise_for_status()
        initial = current()
        state = add_analysis(copy.deepcopy(initial['state']))
        e.put(url, headers=H, json={'revision':initial['revision'], 'state':state}).raise_for_status()
        raw = current(); s, rev = raw['state'], raw['revision']
        plan = u.prepare(s, wid, rev); report = plan['report']['analysis_history']
        assert report['counts'] == dict.fromkeys(set(ap.TABLES)-set(ap.FINANCIAL_SPECS)-set(ap.COMMERCIAL_SPECS)-set(ap.GOVERNANCE_SPECS)-set(ap.PROPERTY_SPECS)-set(ap.REPORTING_SPECS)-set(ap.ACCOUNTING_SPECS), 1), report
        assert not report['excluded'] and not report['risk_or_legal_certified']
        assert all(r['values']['validation_status'] == 'draft' for r in plan['analysis_history']['rows'])
        assert report['sql_defaults_applied']['legal.agreement.status'] == 1
        assert a.get(url+'/unified-projection').raise_for_status().json() == plan['report']
        assert e.get(url+'/unified-projection').status_code == 403
        assert cut.inventory(s,wid,rev)['totals']['projection_candidate'] == plan['report']['coverage']['projected']
        for form, field, value, reason in [
            ('legal.agreement','source_document_id','missing','document_reference'),
            ('legal.compliance_obligation','responsible_user_id','unknown','user_reference'),
            ('legal.assembly','filing_date','2026-02-01','invalid_or_unsupported_value'),
            ('legal.litigation','probability','1.00000001','invalid_or_unsupported_value'),
            ('strategy.market_observation','growth_rate','0.123456789','invalid_or_unsupported_value'),
            ('strategy.assessment','framework','invented','invalid_or_unsupported_value'),
            ('strategy.objective','period_id','missing','reference_not_projected'),
            ('strategy.action_plan','progress','2','invalid_or_unsupported_value'),
            ('risk.register','impact_level',6,'invalid_or_unsupported_value'),
            ('risk.control','active','false','invalid_or_unsupported_value'),
            ('risk.control_test','sample_size',-1,'invalid_or_unsupported_value'),
            ('risk.score_criterion','threshold_low','2','invalid_or_unsupported_value'),
            ('risk.incident','unknown_field','evidence','unmapped_field'),
        ]:
            bad=copy.deepcopy(s);bad['rows'][form][0]['values'][field]=value
            rep=u.prepare(bad,wid,rev)['report']['analysis_history']
            assert rep['excluded'].get(form+'.'+reason)==1,(form,field,rep)
            assert not rep['counts'].get(form), (form,rep)
        bad=copy.deepcopy(s);bad['rows']['risk.register'].append(row('other-risk',{**bad['rows']['risk.register'][0]['values'],'code':'R02'},'co','fy'))
        bad['rows']['risk.mitigation'][0]['values']['risk_id']='other-risk'
        assert u.prepare(bad,wid,rev)['report']['analysis_history']['excluded']=={'risk.mitigation.invalid_or_unsupported_value':1}
        bad=copy.deepcopy(s);bad['rows']['legal.agreement'].append(row('duplicate-agreement',bad['rows']['legal.agreement'][0]['values'],'co','fy'))
        try:u.prepare(bad,wid,rev);raise AssertionError('Duplicate accepted')
        except ValueError as exc:assert 'ambigue' in str(exc)
        inventory=build_inventory()
        for table, refs in ap.REFERENCES.items():
            assert ap.FIELDS[table] | ap.USER_FIELDS[table] <= set(inventory.tables[table]['columns'])
            for field,target in refs.items():assert (table,('company_id',field),target,('company_id','id')) in inventory.fks
        def check(engine):
            with engine.begin() as conn:
                proof=reader.read_verified(conn,s,wid,rev)['evidence']['migration_readback']
                assert proof['tables_checked']==len(mr.TABLES)==99
                assert all(proof['rows_by_table'][table]==1 for table in set(ap.TABLES)-set(ap.FINANCIAL_SPECS)-set(ap.COMMERCIAL_SPECS)-set(ap.GOVERNANCE_SPECS)-set(ap.PROPERTY_SPECS)-set(ap.REPORTING_SPECS)-set(ap.ACCOUNTING_SPECS))
                assert conn.execute(text('SELECT reference FROM legal.agreement')).scalar_one()=='000012'
                assert Decimal(conn.execute(text('SELECT probability FROM legal.litigation')).scalar_one())==Decimal('0.12345678')
                assert not conn.execute(text('SELECT active FROM risk.control')).scalar_one()
                assert conn.execute(text('SELECT sample_size FROM risk.control_test')).scalar_one()==0
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                for sql in ("UPDATE legal.agreement SET reference='12'", "UPDATE legal.compliance_obligation SET responsible_user_id=999", "UPDATE legal.assembly SET decision_summary='Altered'", "UPDATE legal.litigation SET probability='0.12345679'", "UPDATE strategy.business_model SET version_no=2", "UPDATE strategy.market_observation SET market_share='0.23456788'", "UPDATE strategy.assessment SET financial_impact='0'", "UPDATE strategy.objective SET owner_id=999", "UPDATE strategy.action_plan SET objective_id=999", "UPDATE risk.register SET impact_level=3", "UPDATE risk.control SET active=1", "UPDATE risk.control_test SET sample_size=1", "UPDATE risk.incident SET risk_id=NULL", "UPDATE risk.mitigation SET control_test_id=NULL", "UPDATE risk.scorecard SET methodology='Altered'", "UPDATE risk.score_criterion SET weight='0.12345679'", "UPDATE risk.register SET validation_status='approved'", "INSERT INTO risk.incident(id,company_id) VALUES(999,1)"):
                    tx=conn.begin_nested()
                    try:
                        conn.execute(text(sql))
                        try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Changed target accepted: '+sql)
                        except ValueError:pass
                    finally:tx.rollback()
                print('PASS RC22 analysis exact readback:',proof['tables_checked'],'tables;',proof['rows_checked'],'rows;',proof['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=check)
        assert current()['state']==s and current()['revision']==rev
        c._engine.dispose();c._engine=None
        print('PASS RC22 16 persisted analysis forms; 14 unsupported or invalid inputs excluded, one duplicate refused; 18 altered target states refused; no official posting.')

if __name__=='__main__':main()

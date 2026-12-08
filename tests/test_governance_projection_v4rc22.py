"""RC22 documentary governance and operating metrics; isolated SQLite fixture.
The dedicated PostgreSQL migration profile also includes these source rows.
"""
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
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H


def add_governance(state):
    rows=state['rows']
    invoice=next(r for r in rows['operations.invoice'] if r['values']['direction']=='sale')
    party=invoice['values']['party_id']
    invoice_line=next(r['id'] for r in rows['operations.invoice_line'] if r['values']['invoice_id']==invoice['id'])
    rows.setdefault('core.project',[]).append(row('gov-project',dict(code='GOV01',name='Projet de recette',start_date='2026-01-01',end_date='2026-12-31',status='planned'),'co'))
    fixtures={
        'core.shareholder':('shareholder',dict(name='Actionnaire fictif',shareholder_type='person',shares='9007199254740993',nominal_value='10.1234',ownership_ratio='0.12345678',voting_ratio='0.23456789',valid_from='2025-01-01')),
        'core.director':('director',dict(full_name='Dirigeant fictif',function_title='Direction',appointed_on='2025-02-01',end_date='2027-01-01',responsibilities='Recette')),
        'core.participation':('participation',dict(investee_name='Participation fictive',ownership_ratio='0.34567891',voting_ratio='0.45678912',investment_amount='12000.1234',valid_from='2025-01-01',consolidation_method='Documentaire')),
        'operations.sales_detail':('sales-detail',dict(period_id='wrong-period',party_id=party,item_id='article',invoice_line_id=invoice_line,project_id='gov-project',sale_date='2026-02-10',channel='Recette',quantity='5.123456',unit_price='10.1234',net_revenue='50.1234',direct_cost='20.1234',currency_code='MAD')),
        'operations.cost_detail':('cost-detail',dict(period_id='wrong-period',project_id='gov-project',item_id='article',cost_date='2026-02-11',cost_type='variable',label='Charge fictive',amount='-100.1234',currency_code='EUR',fx_rate_to_base='10.1234567890',recurring=False,driver_quantity='1.234567')),
        'operations.hr_metric':('hr-metric',dict(period_id='wrong-period',employee_category='Agrege',headcount=7,fte='6.123456',salary_gross='15000.1234',bonuses='0',employer_charges='2000.1234',hours_worked='120.123456',billable_hours='100.123456',recruitments=0,departures=1,currency_code='MAD')),
        'sector.project_progress':('project-progress',dict(project_id='gov-project',period_id='wrong-period',contract_id='contract',label='Decompte fictif',measured_on='2026-02-15',physical_progress='0.34567891',certified_amount='1000.1234',retention_amount='50.1234',remaining_cost_estimate='2500.1234')),
        'sector.production_metric':('production-metric',dict(period_id='wrong-period',item_id='article',metric_date='2026-02-16',capacity='100.123456',produced_quantity='101.123456',scrap_quantity='2.123456',material_cost='300.1234',machine_hours='12.123456')),
        'sector.service_metric':('service-metric',dict(project_id='gov-project',period_id='wrong-period',party_id=party,hours_worked='20.123456',hours_billable='18.123456',revenue='-12.1234',labor_cost='100.1234',other_cost='10.0001')),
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
        raw=current(); state=add_governance(add_commercial(copy.deepcopy(raw['state'])))
        e.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
        raw=current();s,rev=raw['state'],raw['revision'];p=u.prepare(s,wid,rev);report=p['report']['analysis_history']
        assert report['counts']==dict.fromkeys(set(ap.COMMERCIAL_SPECS)|set(ap.GOVERNANCE_SPECS),1),report
        assert not report['excluded'] and not report['ownership_or_operational_metrics_certified']
        assert a.get(url+'/unified-projection').raise_for_status().json()==p['report']
        assert e.get(url+'/unified-projection').status_code==403
        cases=[
            ('core.shareholder','shares','9223372036854775808','invalid_or_unsupported_value'),
            ('core.shareholder','shares',9007199254740993,'invalid_or_unsupported_value'),
            ('core.shareholder','shares',True,'invalid_or_unsupported_value'),
            ('core.shareholder','ownership_ratio','1.00000001','invalid_or_unsupported_value'),
            ('core.shareholder','valid_until','2024-12-31','invalid_or_unsupported_value'),
            ('core.director','end_date','2024-01-01','invalid_or_unsupported_value'),
            ('core.director','source_document_id','not-mapped','document_reference'),
            ('core.participation','investee_company_id','other-company','unmapped_field'),
            ('core.participation','ownership_ratio','0.123456789','invalid_or_unsupported_value'),
            ('operations.sales_detail','sale_date','2026-03-01','invalid_or_unsupported_value'),
            ('operations.sales_detail','fx_rate_to_base','2','invalid_or_unsupported_value'),
            ('operations.sales_detail','item_id','missing','reference_not_projected'),
            ('operations.sales_detail','quantity','1.1234567','invalid_or_unsupported_value'),
            ('operations.cost_detail','fx_rate_to_base',None,'invalid_or_unsupported_value'),
            ('operations.cost_detail','journal_line_id','journal-line','unmapped_field'),
            ('operations.cost_detail','recurring','false','invalid_or_unsupported_value'),
            ('operations.hr_metric','headcount',-1,'invalid_or_unsupported_value'),
            ('operations.hr_metric','salary_gross','-1','invalid_or_unsupported_value'),
            ('sector.project_progress','retention_amount','2000','invalid_or_unsupported_value'),
            ('sector.project_progress','measured_on','2026-03-01','invalid_or_unsupported_value'),
            ('sector.production_metric','item_id','warehouse','reference_not_projected'),
            ('sector.production_metric','machine_hours','-1','invalid_or_unsupported_value'),
            ('sector.service_metric','project_id','missing','reference_not_projected'),
            ('sector.service_metric','unknown','evidence','unmapped_field'),
        ]
        for form,field,value,reason in cases:
            bad=copy.deepcopy(s);bad['rows'][form][0]['values'][field]=value
            rep=u.prepare(bad,wid,rev)['report']['analysis_history']
            assert rep['excluded'].get(form+'.'+reason)==1,(form,field,rep)
            assert form not in rep['counts']
        for form,field,value in [('core.director','company','other'),('core.shareholder','year','fy')]:
            bad=copy.deepcopy(s);bad['rows'][form][0][field]=value
            rep=u.prepare(bad,wid,rev)['report']['analysis_history'];assert rep['excluded'].get(form+'.scope')==1,rep
        bad=copy.deepcopy(s);supplier=next(r['id'] for r in s['rows']['operations.party'] if r['values'].get('is_supplier') and not r['values'].get('is_customer'))
        bad['rows']['operations.sales_detail'][0]['values']['party_id']=supplier
        assert u.prepare(bad,wid,rev)['report']['analysis_history']['excluded'].get('operations.sales_detail.invalid_or_unsupported_value')==1
        bad=copy.deepcopy(s);bad['rows']['operations.item'][0]['values']['item_type']='service'
        assert u.prepare(bad,wid,rev)['report']['analysis_history']['excluded'].get('sector.production_metric.invalid_or_unsupported_value')==1
        def check(engine):
            with engine.begin() as conn:
                proof=reader.read_verified(conn,s,wid,rev)['evidence']['migration_readback']
                assert proof['tables_checked']==99 and all(proof['rows_by_table'][t]==1 for t in ap.GOVERNANCE_SPECS)
                assert conn.execute(text('SELECT shares FROM core.shareholder')).scalar_one()==9007199254740993
                assert Decimal(conn.execute(text('SELECT fx_rate_to_base FROM operations.cost_detail')).scalar_one())==Decimal('10.1234567890')
                assert conn.execute(text('SELECT recurring FROM operations.cost_detail')).scalar_one()==0
                assert conn.execute(text('SELECT investee_company_id FROM core.participation')).scalar_one() is None
                for sql in ("UPDATE core.shareholder SET shares=9007199254740992", "UPDATE core.director SET function_title='Changed'", "UPDATE core.participation SET investee_company_id=999", "UPDATE operations.sales_detail SET party_id=999", "UPDATE operations.cost_detail SET journal_line_id=999", "UPDATE operations.hr_metric SET headcount=8", "UPDATE sector.project_progress SET retention_amount='0'", "UPDATE sector.production_metric SET item_id=999", "UPDATE sector.service_metric SET validation_status='approved'", "INSERT INTO operations.hr_metric(id,company_id) VALUES(999,1)"):
                    tx=conn.begin_nested()
                    try:
                        conn.execute(text(sql))
                        try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Changed target accepted '+sql)
                        except ValueError:pass
                    finally:tx.rollback()
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                print('PASS RC22 governance readback:',proof['tables_checked'],'tables;',proof['rows_checked'],'rows;',proof['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=check)
        assert current()['state']==s and current()['revision']==rev
        c._engine.dispose();c._engine=None
        print('PASS 9 governance/operational/sector forms; 28 source cases and 10 target alterations refused; no official posting')

if __name__=='__main__':main()

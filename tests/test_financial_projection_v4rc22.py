"""RC22 fiscal/forecast/valuation documentary projection; SQLite fixture only."""
import copy
import sys
import tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, analysis_projection as ap, unified_projection as u, unified_read as reader
from tests.test_operational_bi_v4rc8 import populate
from tests.test_treasury_projection_v4rc22 import add_treasury
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H


def add_financial(state):
    rows=state['rows']
    period='wrong-period'
    invoice_line=rows['operations.invoice_line'][0]['id']
    fixtures={
        'planning.scenario':('fin-scenario',dict(code='FIN01',label='Recette',scenario_type='base',revision=1,start_date='2026-01-01',end_date='2026-12-31')),
        'tax.obligation':('tax-obl',dict(tax_code='TVA',regime='encaissement',frequency='monthly',valid_from='2026-01-01')),
        'tax.return_header':('tax-return',dict(obligation_id='tax-obl',period_id=period,reference='000019',filing_due_date='2026-03-31',taxable_base='-12.3456',tax_amount='-2.4691')),
        'tax.vat_detail':('tax-vat',dict(period_id=period,invoice_line_id=invoice_line,direction='output',net_base='1000',vat_rate='0.2',vat_amount='200',deductible_ratio='0.12345678')),
        'tax.income_tax_adjustment':('tax-adjust',dict(period_id=period,adjustment_type='add_back',amount='100.1234',reason='Hypothese fictive')),
        'tax.tax_payment':('tax-payment',dict(obligation_id='tax-obl',return_id='tax-return',period_id=period,installment_no=1,due_date='2026-03-31',expected_amount='100.0001',payment_reference='000021')),
        'tax.tax_audit':('tax-audit',dict(period_id=period,audit_type='documentary',opened_on='2026-02-01',potential_assessment='0')),
        'planning.assumption':('assumption',dict(scenario_id='fin-scenario',period_id=period,code='A01',label='Hypothese',numeric_value='-0.1234',unit='MAD',justification='Recette',minimum_value='-1',maximum_value='1')),
        'planning.revenue_driver':('revenue',dict(scenario_id='fin-scenario',period_id=period,segment='Test',volume='100.123456',unit_price='12.3456',currency_code='MAD')),
        'planning.cost_driver':('cost',dict(scenario_id='fin-scenario',period_id=period,label='Charges',cost_type='fixed',fixed_amount='12.3456',fte='1.234567',inflation_rate='0.01234567',currency_code='MAD')),
        'planning.working_capital_driver':('bfr',dict(scenario_id='fin-scenario',period_id=period,dso_days='45.123456',dpo_days='30',dio_days='0',bad_debt_ratio='0.00000001')),
        'planning.capex_plan':('capex',dict(scenario_id='fin-scenario',label='Capex',planned_date='2026-02-01',commissioning_date='2026-02-02',amount='2500.1234',currency_code='MAD',useful_life_months=24,priority=3)),
        'planning.financing_plan':('fin-plan',dict(scenario_id='fin-scenario',label='Financement',financing_type='loan',draw_date='2026-02-01',maturity_date='2027-02-01',amount='2000',currency_code='MAD',annual_rate='0.03245678',grace_months=0)),
        'planning.cash_flow_plan':('cash-flow',dict(scenario_id='fin-scenario',period_id=period,expected_date='2026-02-16',flow_class='financing',direction='outgoing',label='Dette',debt_schedule_id='due',amount='100',currency_code='MAD',fx_rate_to_base='1',confidence='0.12345678')),
        'valuation.model':('val-model',dict(scenario_id='fin-scenario',period_id=period,code='V01',method='dcf',version_no=1,valuation_date='2026-02-28',equity_weight='0.65432109',debt_weight='0.34567891',discount_rate='0.12345678',net_debt='-100.1234')),
        'valuation.cash_flow':('val-flow',dict(model_id='val-model',flow_date='2027-02-28',flow_type='fcff',amount='-1000.1234',currency_code='EUR',fx_rate_to_base='10.1234567890')),
        'valuation.comparable':('val-comp',dict(model_id='val-model',comparable_name='Societe fictive',observed_on='2026-02-15',currency_code='MAD',ebitda='-12.1234',source_reference='Recette')),
        'valuation.adjustment':('val-adjust',dict(model_id='val-model',label='Ajustement',amount='-10.1234',reason='Recette')),
        'reporting.analysis_note':('fin-note',dict(period_id=period,module_code='finance',subject='Analyse',finding='Constat fictif')),
    }
    for form,(rid,vals) in fixtures.items():
        rows[form]=[row(rid,vals,'co','fy')]
    return state


def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td)
        a,e=cl['admin'],cl['editor']; current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current(); state=add_financial(add_treasury(copy.deepcopy(raw['state'])))
        put=e.put(url,headers=H,json={'revision':raw['revision'],'state':state})
        assert put.status_code==200,put.text
        raw=current();s,rev=raw['state'],raw['revision'];p=u.prepare(s,wid,rev);report=p['report']['analysis_history']
        assert report['counts']==dict.fromkeys(ap.FINANCIAL_SPECS,1),report
        assert not report['excluded'] and not report['tax_or_valuation_certified'] and not report['forecast_recalculated']
        assert a.get(url+'/unified-projection').raise_for_status().json()==p['report']
        for form,field,value,reason in [
            ('tax.obligation','rule_id','unknown','unmapped_field'),('tax.return_header','status','fake','invalid_or_unsupported_value'),
            ('tax.vat_detail','vat_rate','1.01','invalid_or_unsupported_value'),('tax.income_tax_adjustment','amount','-1','invalid_or_unsupported_value'),
            ('tax.tax_payment','return_id','absent','reference_not_projected'),('tax.tax_audit','closed_on','2026-01-01','invalid_or_unsupported_value'),
            ('planning.assumption','minimum_value','2','invalid_or_unsupported_value'),('planning.assumption','distribution_parameters','{"x":1}','unmapped_field'),
            ('planning.revenue_driver','volume','0.1234567','invalid_or_unsupported_value'),('planning.cost_driver','scenario_id','absent','reference_not_projected'),
            ('planning.working_capital_driver','collection_profile','{"x":1}','unmapped_field'),('planning.capex_plan','planned_date','2027-01-01','invalid_or_unsupported_value'),
            ('planning.financing_plan','maturity_date','2026-01-01','invalid_or_unsupported_value'),('planning.cash_flow_plan','expected_date','2026-03-01','invalid_or_unsupported_value'),
            ('valuation.model','debt_weight','0.5','invalid_or_unsupported_value'),('valuation.cash_flow','fx_rate_to_base','0','invalid_or_unsupported_value'),
            ('valuation.cash_flow','fx_rate_to_base',None,'invalid_or_unsupported_value'),('valuation.cash_flow','flow_date','2026-02-28','invalid_or_unsupported_value'),('planning.cash_flow_plan','fx_rate_to_base','2','invalid_or_unsupported_value'),('valuation.comparable','sector_code','unknown','unmapped_field'),
            ('valuation.adjustment','amount','-10.12345','invalid_or_unsupported_value'),('reporting.analysis_note','owner_id','unknown','user_reference')]:
            bad=copy.deepcopy(s);bad['rows'][form][0]['values'][field]=value
            rep=u.prepare(bad,wid,rev)['report']['analysis_history']
            assert rep['excluded'].get(form+'.'+reason)==1,(form,field,rep)
            assert form not in rep['counts']
        def check(engine):
            with engine.begin() as conn:
                proof=reader.read_verified(conn,s,wid,rev)['evidence']['migration_readback']
                assert proof['tables_checked']==99 and all(proof['rows_by_table'][t]==1 for t in ap.FINANCIAL_SPECS)
                for sql in ("UPDATE tax.obligation SET rule_id=1", "UPDATE tax.return_header SET reference='19'", "UPDATE tax.vat_detail SET deductible_ratio='0.12345679'", "UPDATE tax.income_tax_adjustment SET amount='100.1235'", "UPDATE tax.tax_payment SET return_id=NULL", "UPDATE tax.tax_audit SET state='closed'", "UPDATE planning.assumption SET distribution_parameters='{}'", "UPDATE planning.revenue_driver SET volume='100.123455'", "UPDATE planning.cost_driver SET fte='1.234568'", "UPDATE planning.working_capital_driver SET dso_days='45.123455'", "UPDATE planning.capex_plan SET priority=5", "UPDATE planning.financing_plan SET annual_rate='0.03245679'", "UPDATE planning.cash_flow_plan SET debt_schedule_id=NULL", "UPDATE valuation.model SET equity_weight='0.6'", "UPDATE valuation.cash_flow SET fx_rate_to_base='10.1234567891'", "UPDATE valuation.comparable SET sector_code='X'", "UPDATE valuation.adjustment SET amount='10.1234'", "UPDATE reporting.analysis_note SET owner_id=999", "INSERT INTO valuation.adjustment(id,company_id) VALUES(999,1)"):
                    tx=conn.begin_nested()
                    try:
                        conn.execute(text(sql))
                        try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Changed target accepted '+sql)
                        except ValueError:pass
                    finally:tx.rollback()
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                assert Decimal(conn.execute(text('SELECT fx_rate_to_base FROM valuation.cash_flow')).scalar_one())==Decimal('10.1234567890')
                print('PASS RC22 finance readback:',proof['tables_checked'],'tables;',proof['rows_checked'],'rows;',proof['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=check)
        assert current()['state']==s and current()['revision']==rev
        c._engine.dispose();c._engine=None
        print('PASS RC22 18 financial forms; 22 invalid source cases and 19 target alterations refused; no official posting')

if __name__=='__main__':main()

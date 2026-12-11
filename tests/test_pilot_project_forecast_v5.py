"""Conditional project forecast arithmetic and strict coverage tests."""
import unittest
from decimal import Decimal as D
from fastapi import HTTPException
from backend import pilot_project_forecast as f

def fixture():
    src=dict(digest='b'*64,project_id='p',cutoff='2026-03-31',actual_selected_cost='100.01',
        contracts=[dict(id='m',reference='Synthetic',start_date='2026-01-01',reference_hint={'remaining_cost':'999'})],
        unit_plan=None,review_issues=['stock_capex_review'])
    q=dict(revision=1,scenario_id='s',cutoff_period_id='mar',project_id='p',
           source_digest='a'*64,rules=[],shares=[],allocation_reason='',unit_basis='none')
    body=f.Forecast(cost_request=q,cost_digest='c'*64,source_digest=src['digest'],
         completion_date='2026-12-31',reference='Synthetic',complementary_incurred_cost='20',
         complementary_reason='Distinct historical costs',contracts=[dict(contract_id='m',remaining_cost='40',reason='Reviewed')],
         other=[dict(category=k,to_engage='10' if k=='construction' else '0',
                     other_remaining='5' if k=='autre' else '0',reason='Reviewed') for k in sorted(f.cost.CATEGORIES)],
         full_life_budget='170',budget_reason='Synthetic full-life budget',project_revenue_ht='250',
         unit_revenues=[],coverage_confirmed=True)
    return src,body

class ForecastTests(unittest.TestCase):
    def test_exact_cost_margin_and_no_implicit_reference(self):
        src,body=fixture();m=f.calculate(src,body)['metrics']
        self.assertEqual(D(m['remaining_cost']),D('55'))
        self.assertEqual(D(m['cost_at_completion']),D('175.01'))
        self.assertEqual(D(m['cost_variance']),D('5.01'))
        self.assertEqual(D(m['forecast_margin']),D('74.99'))
        self.assertEqual(D(m['forecast_margin_pct']),D('30.00'))
        self.assertIsNone(m['realized_margin'])
    def test_unknown_and_unconfirmed(self):
        for case in ('past','contract','actual','coverage','revenue'):
            src,body=fixture()
            if case=='past':body.complementary_incurred_cost=None
            elif case=='contract':body.contracts[0].remaining_cost=None
            elif case=='actual':src['actual_selected_cost']=None
            elif case=='coverage':body.coverage_confirmed=False
            else:body.project_revenue_ht=None
            m=f.calculate(src,body)['metrics']
            self.assertIsNone(m['forecast_margin'])
            if case!='revenue':self.assertIsNone(m['cost_at_completion'])
    def test_unit_conservation(self):
        src,body=fixture()
        src['unit_plan']=dict(units=[dict(id='u1',code='A',weight='1',allocated_cost='50.01'),
                                   dict(id='u2',code='B',weight='1',allocated_cost='50.00')])
        body.project_revenue_ht=None
        body.unit_revenues=[f.UnitRevenue(unit_id='u1',revenue_ht='125'),f.UnitRevenue(unit_id='u2',revenue_ht='125')]
        d=f.calculate(src,body)
        self.assertEqual(sum(D(x['cost_at_completion']) for x in d['unit_estimates']),D('175.01'))
        self.assertEqual(sum(D(x['margin']) for x in d['unit_estimates']),D('74.99'))
        body.project_revenue_ht='250'
        with self.assertRaises(HTTPException):f.calculate(src,body)
    def test_reject_incomplete_duplicate_stale_future(self):
        for case in ('missing','duplicate','stale','future','reason','category'):
            src,body=fixture()
            if case=='missing':body.contracts=[]
            elif case=='duplicate':body.contracts*=2
            elif case=='stale':body.source_digest='d'*64
            elif case=='future':src['contracts'][0]['start_date']='2027-01-01'
            elif case=='reason':body.contracts[0].reason=' '
            else:body.other.pop()
            with self.assertRaises(HTTPException):f.calculate(src,body)
if __name__=='__main__':unittest.main()

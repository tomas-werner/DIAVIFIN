"""Pure design calculator tests: exact cents, scope and non-additivity."""
import unittest
from decimal import Decimal as D
from fastapi import HTTPException
from backend import pilot_cost_price as m

def fixture():
    def line(id,amount,project=None,exclusion=None,account='a'):
        return dict(id=id,entry_id='e'+id,period_id='m',account_id=account,
                    account_code='6111000000',account_name='Synthetic',project_id=project,
                    cost_center_id='cc',cost_center_code='CC',label='Synthetic',
                    amount=amount,exclusion=exclusion)
    src=dict(digest='a'*64,project_id='p1',start='2026-01-01',cutoff='2026-01-31',
             accounts=[dict(id='a')],projects=[dict(id='p1',code='P1'),dict(id='p2',code='P2')],
             lines=[line('x','100.00','p1'),line('y','10.01'),line('z','-0.01'),
                    line('q','500.00','p1','capital_or_stock_mixed')],
             property_units=[dict(id='u1',code='A',label='A',surface='40'),
                             dict(id='u2',code='B',label='B',surface='60')],
             property_issues=[],capital_movements=[dict(kind='stock'),dict(kind='immobilisation')])
    body=m.Calculation(revision=1,scenario_id='s',cutoff_period_id='m',project_id='p1',
        source_digest=src['digest'],rules=[dict(account_id='a',category='construction',justification='Synthetic')],
        shares=[dict(project_id='p1',weight='1'),dict(project_id='p2',weight='1')],
        allocation_reason='Synthetic key',unit_basis='m2')
    return src,body

class CostTests(unittest.TestCase):
    def test_exact_cost_and_unit_split(self):
        src,body=fixture();r=m.calculate(src,body)
        self.assertEqual(D(r['total_selected_cost']),D('110'))
        self.assertEqual(D(r['total_allocated']),D('110'))
        self.assertEqual(D(r['project_cost']),D('105'))
        self.assertEqual(D(r['excluded_charge_total']),D('500'))
        self.assertEqual(sum(D(x['allocated_cost']) for x in r['unit_result']['units']),D('105'))
        self.assertEqual(D(r['unit_result']['cost_per_basis']),D('1.05'))
        self.assertEqual(r['stock_movement_count'],1)
        self.assertFalse(r['certified_inventory_valuation'])
    def test_unassigned_without_weights(self):
        src,body=fixture();body.shares=[];r=m.calculate(src,body)
        self.assertEqual(D(r['project_cost']),D('100'))
        self.assertEqual(D(r['unassigned_cost']),D('10'))
    def test_unknown_not_zero(self):
        src,body=fixture();src['lines']=[];src['accounts']=[];body.rules=[]
        r=m.calculate(src,body)
        self.assertIsNone(r['project_cost'])
        self.assertIsNone(r['unit_result']['cost_per_basis'])
    def test_no_double_distribution_and_invalid_scope(self):
        for case in ('stale','duplicate','foreign','missing_surface','unjustified'):
            src,body=fixture()
            if case=='stale':body.source_digest='b'*64
            elif case=='duplicate':body.rules*=2
            elif case=='foreign':body.shares[0].project_id='foreign'
            elif case=='missing_surface':src['property_units'][0]['surface']=None
            else:body.allocation_reason=' '
            with self.assertRaises(HTTPException):m.calculate(src,body)
    def test_detailed_units(self):
        src,body=fixture()
        src['property_units'][0].update(program_id='pg',building='A')
        src['property_units'][1].update(program_id='pg',building='B')
        base=m.calculate(src,body)
        detail=m.DetailedCalculation(**body.model_dump(),cost_digest=base['digest'],
            unit_assignments=[dict(line_id='x',unit_id='u1',justification='Synthetic direct')],
            category_bases=[dict(category='construction',basis='m2',justification='Synthetic surface')])
        r=m.detailed_units(src,detail)
        self.assertEqual(D(r['units'][0]['direct_cost']),D('100'))
        self.assertEqual(sum(D(x['allocated_cost']) for x in r['units']),D('105'))
        self.assertEqual(sum(D(x['allocated_cost']) for x in r['buildings']),D('105'))
        self.assertTrue(r['category_costs_conserved'])
        self.assertFalse(r['production_authorized'])
        detail.unit_assignments[0].line_id='y'
        with self.assertRaises(HTTPException):m.detailed_units(src,detail)
        detail.unit_assignments[0].line_id='x'
        detail.cost_digest='f'*64
        with self.assertRaises(HTTPException):m.detailed_units(src,detail)

    def test_negative_cent_conservation(self):
        r=m.split(D('-0.01'),{'a':'1','b':'1','c':'1'})
        self.assertEqual(sum(r.values()),D('-0.01'))
        self.assertEqual(r['a'],D('-0.01'))

if __name__=='__main__':unittest.main()

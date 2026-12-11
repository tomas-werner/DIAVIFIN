"""Synthetic exact arithmetic and scope tests for commitment reconciliation."""
import unittest
from decimal import Decimal
from types import SimpleNamespace
from fastapi import HTTPException
from backend import budget_commitment_reconciliation as m
from backend import accounting_ledger as l

def row(id,values,year='fy',status='approved',**extra):
    return dict(id=id,company='co',year=year,status=status,values=values,**extra)

def fixture():
    records={
      'a':(l.ACCOUNT,row('a',dict(code='6111000000',name='Synthetic expense'),year='')),
      'e':(l.ENTRY,row('e',dict(accounting_date='2026-03-15',piece_reference='P1'),ledger_version=1)),
      'l1':(l.LINE,row('l1',dict(entry_id='e',account_id='a',project_id='p',debit='300',credit='0',label='Synthetic'),ledger_version=1)),
      'l2':(l.LINE,row('l2',dict(entry_id='e',account_id='a',project_id='p',debit='0',credit='50',label='Credit'),ledger_version=1)),
      'l3':(l.LINE,row('l3',dict(entry_id='e',account_id='a',project_id='p',debit='100',credit='0',label='Other charge'),ledger_version=1)),
    }
    source=dict(company_id='co',project=dict(id='p'),year_id='fy',digest='a'*64,actual_entered='350',
      monthly=[dict(actual_in_scope=True,actual='350',actual_line_ids=['l1','l2','l3'],
      period=dict(id='p1',start_date='2026-03-01',end_date='2026-03-31'))],
      contracts=[dict(id='c1',reference='M1',after_horizon=False),
                 dict(id='c2',reference='M2',after_horizon=False)])
    inventory=m.actual_inventory(records,source)
    body=SimpleNamespace(inventory_digest=inventory['digest'],
      envelopes=[m.Envelope(contract_id='c1',committed_cost='1000.0001',reason='Synthetic'),
                 m.Envelope(contract_id='c2',committed_cost='100',reason='Synthetic')],
      assignments=[m.Assignment(line_id='l1',contract_id='c1'),m.Assignment(line_id='l2',contract_id='c1')])
    return records,source,inventory,body

class ReconciliationTests(unittest.TestCase):
    def test_exact_signed_and_unassigned(self):
        _,_,inv,body=fixture()
        r=m.calculate(inv,body)
        self.assertEqual(Decimal(r['actual_assigned']),Decimal('250'))
        self.assertEqual(Decimal(r['unassigned_actual']),Decimal('100'))
        self.assertEqual(Decimal(r['remaining_commitments']),Decimal('850.0001'))
        self.assertEqual(r['unassigned_count'],1)
        self.assertFalse(r['production_authorized'])
    def completion_fixture(self):
        _,src,inv,body=fixture()
        src.update(revision=7,scenario=dict(id='base'),cutoff='2026-03-31',
                   horizon_end='2026-12-31',budget_scope='working',
                   budget_entered='2000',budget_missing_grains=0)
        src['monthly'][0]['budget']='2000'
        body.source_digest=src['digest']
        body.other_committed_cost='100'
        body.other_reason='Synthetic other commitment'
        body.uncommitted_future_cost='200'
        body.uncommitted_reason='Synthetic future costs'
        body.coverage_confirmed=True
        body.coverage_reason='Explicit scenario assumption'
        return src,inv,body

    def test_completion_exact_conservation(self):
        src,inv,body=self.completion_fixture()
        r=m.completion_preview(src,inv,body)
        self.assertEqual(Decimal(r['actual_entered']),Decimal('350'))
        self.assertEqual(Decimal(r['actual_assigned']),Decimal('250'))
        self.assertEqual(Decimal(r['actual_unassigned']),Decimal('100'))
        self.assertEqual(Decimal(r['future_cost_estimate']),Decimal('1150.0001'))
        self.assertEqual(Decimal(r['cost_at_completion']),Decimal('1500.0001'))
        self.assertEqual(Decimal(r['budget_available_before_uncommitted']),Decimal('699.9999'))
        self.assertEqual(Decimal(r['variance_at_completion']),Decimal('499.9999'))
        self.assertEqual(Decimal(r['projected_overrun']),Decimal(0))
        self.assertTrue(r['actuals_conserved'])
        self.assertFalse(r['production_authorized'])
        self.assertFalse(r['accounting_coverage_certified'])
        body.uncommitted_future_cost='900'
        r=m.completion_preview(src,inv,body)
        self.assertEqual(Decimal(r['projected_overrun']),Decimal('200.0001'))

    def test_completion_unknown_and_scope(self):
        src,inv,body=self.completion_fixture()
        body.coverage_confirmed=False
        r=m.completion_preview(src,inv,body)
        self.assertIsNone(r['cost_at_completion'])
        self.assertIsNone(r['variance_at_completion'])
        body.coverage_confirmed=True
        src['budget_missing_grains']=1
        r=m.completion_preview(src,inv,body)
        self.assertIsNotNone(r['cost_at_completion'])
        self.assertIsNone(r['variance_at_completion'])
        self.assertFalse(r['budget_grid_complete'])
        src['budget_missing_grains']=0
        src['monthly'][0]['budget']=None
        self.assertIsNone(m.completion_preview(src,inv,body)['variance_at_completion'])
        body.source_digest='f'*64
        with self.assertRaises(HTTPException):m.completion_preview(src,inv,body)

    def test_overrun_not_negative_commitment(self):
        _,_,inv,body=fixture()
        body.envelopes[0].committed_cost='200'
        r=m.calculate(inv,body)
        self.assertEqual(Decimal(r['rows'][0]['remaining_cost']),Decimal(0))
        self.assertEqual(Decimal(r['recognized_overruns']),Decimal('50'))
    def test_negative_actual(self):
        _,_,inv,body=fixture()
        body.assignments=body.assignments[1:]
        r=m.calculate(inv,body)
        self.assertTrue(r['rows'][0]['negative_actual'])
        self.assertEqual(Decimal(r['rows'][0]['remaining_cost']),Decimal('1050.0001'))
    def test_reject_duplicate_missing_foreign_stale(self):
        for case in ('duplicate','missing','foreign','stale','future','empty_reason'):
            _,_,inv,body=fixture()
            if case=='duplicate':body.assignments.append(body.assignments[0])
            elif case=='missing':body.envelopes.pop()
            elif case=='foreign':body.assignments.append(m.Assignment(line_id='outside',contract_id='c1'))
            elif case=='stale':body.inventory_digest='b'*64
            elif case=='future':inv['contracts'][0]['after_horizon']=True
            elif case=='empty_reason':body.envelopes[0].reason=' '
            with self.assertRaises(HTTPException):m.calculate(inv,body)
    def test_reject_bad_source(self):
        for case in ('duplicate','amount','project','unapproved','future'):
            records,src,_,_=fixture()
            if case=='duplicate':src['monthly'][0]['actual_line_ids'].append('l1')
            elif case=='amount':src['monthly'][0]['actual']='351'
            elif case=='project':records['l1'][1]['values']['project_id']='other'
            elif case=='unapproved':records['l1'][1]['status']='draft'
            elif case=='future':src['monthly'][0]['actual_in_scope']=False
            with self.assertRaises(HTTPException):m.actual_inventory(records,src)

if __name__=='__main__':unittest.main()

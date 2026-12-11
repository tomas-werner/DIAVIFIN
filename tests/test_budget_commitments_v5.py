"""Synthetic arithmetic and fail-closed checks for the design simulation."""
from decimal import Decimal as D
from types import SimpleNamespace
import unittest
from fastapi import HTTPException
from backend import budget_commitments as m

class CommitmentTests(unittest.TestCase):
    def test_exact_available(self):
        r=m.metrics(D('1200000'),D('650000'),D('300000'),D('100000'),True)
        self.assertEqual(D(r['available_to_engage']),D('150000'))
        self.assertEqual(D(r['actual_plus_commitments']),D('1050000'))
        self.assertEqual(D(r['overcommitted']),D(0))

    def test_overcommitted(self):
        r=m.metrics(D('100'),D('60'),D('70'),D('0'),True)
        self.assertEqual(D(r['budget_available_signed']),D('-30'))
        self.assertEqual(D(r['overcommitted']),D('30'))
        self.assertEqual(D(r['available_to_engage']),D(0))

    def test_missing_and_unconfirmed(self):
        for budget,actual,confirmed in [(None,D(0),True),(D(100),None,True),(D(100),D(10),False)]:
            r=m.metrics(budget,actual,D(20),D(0),confirmed)
            self.assertIsNone(r['available_to_engage'])
            self.assertIsNone(r['overcommitted'])

    def fixture(self):
        src=dict(digest='a'*64,revision=1,budget_entered='1200',actual_entered='500',
                 contracts=[dict(id='c1',reference='Synthetic',after_horizon=False)])
        body=SimpleNamespace(source_digest=src['digest'],estimates=[SimpleNamespace(contract_id='c1',remaining_cost='300',reason='Source fictive')],
                             other_commitments='100',other_reason='Autre source fictive',coverage_confirmed=True,coverage_reason='Hypothèse fictive')
        return src,body

    def test_explicit_remainder(self):
        src,body=self.fixture()
        self.assertEqual(D(m.simulate(src,body)['metrics']['available_to_engage']),D('300'))

    def test_missing_duplicate_stale_and_future(self):
        for case in ('missing','duplicate','stale','future','blank'):
            src,body=self.fixture()
            if case=='missing':body.estimates=[]
            elif case=='duplicate':body.estimates*=2
            elif case=='stale':body.source_digest='b'*64
            elif case=='future':src['contracts'][0]['after_horizon']=True
            elif case=='blank':body.estimates[0].reason=' '
            with self.assertRaises(HTTPException):m.simulate(src,body)

if __name__=='__main__':unittest.main()

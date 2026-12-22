"""Synthetic arithmetic and fail-closed checks for the design simulation."""
from decimal import Decimal as D
from types import SimpleNamespace
import unittest
from fastapi import HTTPException
from backend import budget_commitments as m

class CommitmentTests(unittest.TestCase):
    def test_server_limits(self):
        from unittest.mock import patch
        from backend.commitment_limits import enforce, evaluate
        src=dict(budget_entered='200000',actual_entered='150000')
        with patch.dict('os.environ',DIAVIFIN_BUDGET_LIMIT_MODE='block',DIAVIFIN_BUDGET_WARNING_PERCENT='90'):
            self.assertEqual(enforce(src,'29999.9999')['status'],'within')
            self.assertEqual(enforce(src,'30000')['status'],'warning')
            self.assertEqual(enforce(src,'50000')['status'],'warning')
            self.assertEqual(evaluate(src,'70000')['excess'],'20000')
            for s,r in [(src,'50000.0001'),(dict(src,budget_missing_grains=1),'0'),
                        (dict(src,budget_entered='0'),'0'),(dict(src,actual_entered=None),'0')]:
                with self.assertRaises(HTTPException) as ctx:
                    enforce(s,r)
                self.assertEqual(ctx.exception.status_code,409)
        with patch.dict('os.environ',DIAVIFIN_BUDGET_LIMIT_MODE='warn'):
            self.assertFalse(enforce(src,'70000')['blocked'])
        with patch.dict('os.environ',DIAVIFIN_BUDGET_LIMIT_MODE='off'):
            with self.assertRaises(HTTPException):
                enforce(src,'0')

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

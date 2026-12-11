"""Tests du raccordement documentaire, sans connexion ni données réelles."""
import unittest
from unittest.mock import patch
from datetime import date
from decimal import Decimal
from backend import market_commitment_evidence as m

def r(i,form,v,company='co',year='y',status='approved'):
    return i,(form,dict(id=i,company=company,year=year,status=status,values=v))
def fixture():
    records=dict([
        r('ct',m.CONTRACT,dict(party_id='sup',project_id='p',start_date='2026-01-01',currency_code='MAD')),
        r('sup',m.bc.PARTY,dict(is_supplier=True)),
        r('i',m.bc.INV,dict(contract_id='ct',party_id='sup',project_id='p',direction='purchase',invoice_date='2026-02-01',currency_code='MAD',fx_rate_to_base='1',invoice_kind='invoice',invoice_number='F1')),
        r('line',m.bc.LINE,dict(invoice_id='i',project_id='p')),
        r('per','core.period',dict(start_date='2026-02-01',end_date='2026-02-28')),
        r('d1',m.PROGRESS,dict(contract_id='ct',project_id='p',period_id='per',measured_on='2026-02-28',certified_amount='100')),
        r('d2',m.PROGRESS,dict(contract_id='ct',project_id='p',period_id='per',measured_on='2026-02-28',certified_amount='200')),
        r('foreign',m.bc.INV,dict(contract_id='ct'),company='other')
    ])
    cycle=dict(invoices=[dict(id='i',eligible=True,net='100',tax='20',gross='120')],
               allocations=[dict(invoice_id='i',date='2026-02-15',status='approved',valid=True,type='payment',source_id='pay',amount='60')])
    return records,cycle
class EvidenceTests(unittest.TestCase):
    def calculate(self,records,cycle):
        with patch.object(m.bc,'analyze',return_value=(cycle,{},{})) as analyze:
            result=m.evidence(records,'co','p',[dict(id='ct')],date(2026,2,28))['ct']
            self.assertNotIn('foreign',analyze.call_args.args[0])
            return result
    def test_separate_bases(self):
        records,cycle=fixture()
        result=self.calculate(records,cycle)
        self.assertEqual(Decimal(result['net_invoiced_ht']),Decimal(100))
        self.assertEqual(Decimal(result['payment_allocated_ttc']),Decimal(60))
        self.assertEqual(Decimal(result['open_invoice_ttc']),Decimal(60))
        self.assertEqual(len(result['progress']),2)
        self.assertIsNone(result['certified_cumulative_ht'])
        self.assertIsNone(result['remaining_contract_ht'])
    def test_wrong_project_and_currency(self):
        for field,value in [('project_id','other'),('currency_code','EUR')]:
            records,cycle=fixture();records['i'][1]['values'][field]=value
            result=self.calculate(records,cycle)
            self.assertIsNone(result['net_invoiced_ht'])
            self.assertFalse(result['invoices'][0]['eligible'])
    def test_external_credit_does_not_reduce_balance(self):
        records,cycle=fixture()
        cycle['allocations'].append(dict(invoice_id='i',date='2026-02-15',status='approved',valid=True,type='credit',source_id='external',amount='20'))
        result=self.calculate(records,cycle)
        self.assertIsNone(result['open_invoice_ttc'])
    def test_future_payment_not_counted(self):
        records,cycle=fixture()
        cycle['allocations'][0]['date']='2026-03-01'
        result=self.calculate(records,cycle)
        self.assertEqual(Decimal(result['payment_allocated_ttc']),Decimal(0))
        self.assertEqual(Decimal(result['open_invoice_ttc']),Decimal(120))
if __name__=='__main__':unittest.main()

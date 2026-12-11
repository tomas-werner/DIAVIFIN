"""Tests synthétiques du raccordement du calculateur détaillé."""
import unittest
from copy import deepcopy
from fastapi import HTTPException
from pydantic import ValidationError
from backend import market_detail_design as m

def inputs():
    item=dict(item_code='A',contracted_quantity='1000',unit_price_ht='1000',tax_fraction='0.2')
    newitem=dict(item,contracted_quantity='1100')
    source=dict(digest='a'*64,revision=1,cutoff='2027-02-28',
                contracts=[dict(id='market',reference='M01',start_date='2027-01-01',
                                recorded_currency='MAD',documentary_evidence=dict(net_invoiced_ht='100'))])
    revs=[dict(revision_no=1,effective_on='2027-01-01',reference='M01',document_id=1,items=[item]),
          dict(revision_no=2,effective_on='2027-02-01',reference='AV1',document_id=2,items=[newitem])]
    base=dict(advance_no=None,amount_ht=None,amount_tax=None,reason='hypothèse fictive')
    adjustments=[dict(base,line_no=1,kind='retention_withheld',settlement_ttc='10000',document_id=4),
                 dict(base,line_no=2,kind='advance_recovery',advance_no=1,settlement_ttc='20000',document_id=5),
                 dict(base,line_no=3,kind='penalty',settlement_ttc='5000',document_id=6)]
    certs=[dict(certificate_no=1,revision_no=1,measured_on='2027-01-31',period_start='2027-01-01',period_end='2027-01-31',
                reference='D1',document_id=3,lines=[dict(item_code='A',period_quantity='300')],adjustments=[]),
           dict(certificate_no=2,revision_no=2,measured_on='2027-02-28',period_start='2027-02-01',period_end='2027-02-28',
                reference='D2',document_id=7,lines=[dict(item_code='A',period_quantity='200')],adjustments=adjustments)]
    data=dict(reference='fictif',revisions=revs,certificates=certs,
              advances=[dict(advance_no=1,payment_id=1,paid_on='2027-01-10',document_id=8,amount_ttc='50000')])
    return source,data

class MarketDesignTests(unittest.TestCase):
    def calculate(self,src,data):
        return m.preview(src,'market',m.Snapshot.model_validate(data),src['digest'])

    def test_exact_engine_reuse(self):
        src,data=inputs();before=deepcopy(data)
        d=self.calculate(src,data);r=d['report']
        self.assertEqual(data,before)
        self.assertEqual(r['current_contract_ht'],'1100000.00')
        self.assertEqual(r['cumulative_certified_ht'],'500000.00')
        self.assertEqual(r['certificates'][1]['net_to_pay'],'205000.00')
        self.assertEqual(r['remaining_quantity_estimate_ht'],'600000.00')
        self.assertEqual(r['retention_outstanding'],'10000.00')
        self.assertEqual(r['advance_outstanding'],'30000.00')
        self.assertEqual(d['documentary_comparison']['net_invoiced_ht'],'100')
        self.assertFalse(d['approval_authorized'])
        self.assertFalse(d['source_completeness_verified'])

    def test_documentary_comparison(self):
        src,data=inputs()
        evidence=src['contracts'][0]['documentary_evidence']
        evidence.update(net_invoiced_ht='400000',invoiced_ttc='500000',
                        credit_ttc='20000',payment_allocated_ttc='250000',
                        credit_allocated_ttc='10000',open_invoice_ttc='240000')
        d=self.calculate(src,data)['documentary_comparison']
        self.assertEqual(d['certified_gross_ttc'],'600000.00')
        self.assertEqual(d['net_visible_invoice_ttc'],'480000')
        self.assertEqual(d['certified_minus_visible_invoice_ht'],'100000.00')
        self.assertEqual(d['certified_minus_visible_invoice_ttc'],'120000.00')
        self.assertTrue(d['visible_invoice_settlement_equation'])
        self.assertFalse(d['certificate_invoice_links_verified'])
        self.assertFalse(d['actual_cash_balance_verified'])
        evidence['open_invoice_ttc']='240001'
        with self.assertRaises(HTTPException):self.calculate(src,data)
        evidence['open_invoice_ttc']=None
        self.assertIsNone(self.calculate(src,data)['documentary_comparison']['visible_invoice_settlement_equation'])
        evidence['credit_ttc']=None
        self.assertIsNone(self.calculate(src,data)['documentary_comparison']['net_visible_invoice_ttc'])
        evidence['eligible_credit_count']=0
        self.assertEqual(self.calculate(src,data)['documentary_comparison']['net_visible_invoice_ttc'],'500000')

    def test_scope_and_revision(self):
        src,data=inputs();snap=m.Snapshot.model_validate(data)
        with self.assertRaises(HTTPException):m.preview(src,'other',snap,src['digest'])
        with self.assertRaises(HTTPException):m.preview(src,'market',snap,'b'*64)
        src['contracts'][0]['recorded_currency']='EUR'
        with self.assertRaises(HTTPException):self.calculate(src,data)

    def test_quantity_and_cutoff(self):
        for case in ('quantity','cutoff','advance'):
            src,data=inputs()
            if case=='quantity':data['certificates'][1]['lines'][0]['period_quantity']='9999'
            elif case=='cutoff':data['certificates'][1]['period_end']='2027-03-01'
            else:data['certificates'][1]['adjustments'][1]['settlement_ttc']='60000'
            with self.assertRaises(HTTPException):self.calculate(src,data)

    def test_no_client_validation_claim(self):
        src,data=inputs();data['revisions'][0]['state']='validated'
        with self.assertRaises(ValidationError):self.calculate(src,data)

if __name__=='__main__':unittest.main()

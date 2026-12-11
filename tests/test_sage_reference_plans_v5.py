"""Synthetic tests of the two ten-digit reference import planners."""
from types import SimpleNamespace
import unittest
from fastapi import HTTPException
from backend import import_center as ic
from backend import accounting_ledger as l

def req(kind, raw):
    return SimpleNamespace(kind=kind, csv_text=raw, period_id='', bank_account_id='',
                           start_date='', end_date='', opening_balance='', closing_balance='')

def source(header, rows):
    return ';'.join(header) + '\n' + '\n'.join(';'.join(x) for x in rows)

def account(code='4411000000', name='Compte fictif'):
    return (code,name,'4','liability','credit','supplier','1')

def existing(values, cid='company-a', rid='account-a'):
    return {rid: (l.ACCOUNT, dict(id=rid, company=cid, year='', values=values))}

class ReferencePlanTests(unittest.TestCase):
    def test_create_and_exact_match(self):
        r=req('accounts',source(ic.ACCOUNT_HEADER,[account()]))
        planned,_=ic.account_plan({},'company-a',r)
        self.assertEqual(planned[0]['action'],'create')
        self.assertEqual(planned[0]['values']['code'],'4411000000')
        matched,_=ic.account_plan(existing(planned[0]['values']),'company-a',r)
        self.assertEqual(matched[0]['action'],'match')
        changed=req('accounts',source(ic.ACCOUNT_HEADER,[account(name='Autre')]))
        with self.assertRaises(HTTPException):
            ic.account_plan(existing(planned[0]['values']),'company-a',changed)

    def test_invalid_length_and_duplicates(self):
        for rows in ([account('44110000')],[account(),account()]):
            with self.assertRaises(HTTPException):
                ic.account_plan({},'company-a',req('accounts',source(ic.ACCOUNT_HEADER,rows)))

    def test_party_leading_zero_and_link(self):
        rec=existing(dict(code='4411000000',active=True))
        raw=source(ic.PARTY_HEADER,[('0000000001','Tiers fictif','0','1','','4411000000')])
        planned,_=ic.party_plan(rec,'company-a',req('sage_parties',raw))
        self.assertEqual(planned[0]['values']['code'],'0000000001')
        self.assertEqual(planned[0]['values']['account_id'],'account-a')
        with self.assertRaises(HTTPException):
            ic.party_plan(rec,'company-b',req('sage_parties',raw))

    def test_party_missing_or_short_code(self):
        for code, general in (('123','4411000000'),('0000000001','')):
            raw=source(ic.PARTY_HEADER,[(code,'Tiers fictif','0','1','',general)])
            with self.assertRaises(HTTPException):
                ic.party_plan({},'company-a',req('sage_parties',raw))

if __name__ == '__main__':
    unittest.main()

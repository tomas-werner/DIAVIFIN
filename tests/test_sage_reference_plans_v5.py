"""Synthetic tests of the two ten-digit reference import planners."""
from types import SimpleNamespace
from io import BytesIO
from base64 import b64encode
from openpyxl import load_workbook
from backend import source_formats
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

    def test_account_workbook_roundtrip(self):
        r=req('accounts',source(ic.ACCOUNT_HEADER,[account(name='=Intitule litteral')]))
        planned,_=ic.account_plan({},'company-a',r)
        records=existing(planned[0]['values'])
        data=ic.reference_plan_workbook(records,'company-a','accounts')
        wb=load_workbook(BytesIO(data),data_only=False)
        self.assertEqual(wb.active['B2'].data_type,'s')
        self.assertEqual(wb.active['B2'].value,'=Intitule litteral')
        wb.close()
        spec=source_formats.SourceFile(filename='plan.xlsx',content_b64=b64encode(data).decode(),
                                      mapping={field:i for i,field in enumerate(ic.ACCOUNT_HEADER,1)})
        result,_=source_formats.prepare(spec,'accounts',True)
        imported,_=ic.account_plan(records,'company-a',req('accounts',result['csv_text']))
        self.assertEqual(imported[0]['action'],'match')

    def test_party_workbook_preserves_zeros(self):
        records=existing(dict(code='4411000000',active=True))
        raw=source(ic.PARTY_HEADER,[('0000000001','Tiers fictif','0','1','','4411000000')])
        planned,_=ic.party_plan(records,'company-a',req('sage_parties',raw))
        records['party-a']=(ic.PARTY,dict(id='party-a',company='company-a',year='',values=planned[0]['values']))
        data=ic.reference_plan_workbook(records,'company-a','sage_parties')
        wb=load_workbook(BytesIO(data),data_only=False)
        self.assertEqual(wb.active['A2'].value,'0000000001')
        self.assertEqual(wb.active['A2'].data_type,'s')
        wb.close()
        spec=source_formats.SourceFile(filename='tiers.xlsx',content_b64=b64encode(data).decode(),
                                      mapping={field:i for i,field in enumerate(ic.PARTY_HEADER,1)})
        result,_=source_formats.prepare(spec,'sage_parties',True)
        imported,_=ic.party_plan(records,'company-a',req('sage_parties',result['csv_text']))
        self.assertEqual(imported[0]['action'],'match')

    def test_export_refuses_legacy_and_other_company(self):
        records=existing(dict(code='4411',active=True))
        with self.assertRaises(HTTPException):
            ic.reference_plan_workbook(records,'company-a','accounts')
        with self.assertRaises(HTTPException):
            ic.reference_plan_workbook(records,'company-b','accounts')

class ExplicitGroupingTests(unittest.TestCase):
    def test_prefix_requires_real_parent_link(self):
        from backend import account_code_policy as p
        def account(rid,code,**kw):
            return (p.ACCOUNT,dict(id=rid,company='co',year='',values=dict(code=code,active=True,**kw)))
        records={'short':account('short','61110000'),'leaf':account('leaf','6111000000')}
        report=p.inspect(records,'co',10,10)
        self.assertFalse(report['compatible'])
        self.assertEqual(report['issues_by_reason'],{'group_without_explicit_child':1})
        records['leaf']=account('leaf','6111000000',parent_id='short')
        self.assertTrue(p.inspect(records,'co',10,10)['compatible'])
        records['line']=(l.LINE,dict(id='line',company='co',year='fy',values=dict(account_id='short')))
        self.assertFalse(p.inspect(records,'co',10,10)['compatible'])
    def test_independent_lengths_and_leading_zero(self):
        from backend import account_code_policy as p
        self.assertTrue(p.exact('0000000001',10))
        self.assertFalse(p.exact('00000001',10))
        self.assertFalse(p.exact(1234567890,10))
        self.assertFalse(p.exact('１２３４５６７８９０',10))
        records={
            'a':(p.ACCOUNT,dict(id='a',company='co',year='',values=dict(code='44110000',active=True))),
            't':(p.PARTY,dict(id='t',company='co',year='',values=dict(code='0000000001',account_id='a')))}
        self.assertTrue(p.inspect(records,'co',8,10)['compatible'])
        self.assertFalse(p.inspect(records,'co',10,10)['compatible'])

class AuxiliaryTests(unittest.TestCase):
    def test_auxiliary_reference_and_collective(self):
        from backend import account_code_policy as p
        def rec(form,rid,**values):
            return (form,dict(id=rid,company='co',year='',values=values))
        records={'a':rec(p.ACCOUNT,'a',code='4411000000',active=True,auxiliary_type='supplier'),
                 'b':rec(p.ACCOUNT,'b',code='6111000000',active=True),
                 't':rec(p.PARTY,'t',code='0000000001',account_id='a',is_supplier=True),
                 'j':rec(l.LINE,'j',account_id='a',auxiliary_code='0000000001')}
        self.assertTrue(p.inspect(records,'co',10,10)['compatible'])
        for aux,aid,reason in [('', 'a','journal_auxiliary_required'),('1','a','journal_auxiliary_format'),('0000000002','a','journal_auxiliary_unknown'),('0000000001','b','journal_auxiliary_account_mismatch')]:
            records['j']=rec(l.LINE,'j',account_id=aid,auxiliary_code=aux)
            self.assertIn(reason,p.inspect(records,'co',10,10)['issues_by_reason'])

if __name__ == '__main__':
    unittest.main()

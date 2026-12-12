"""Synthetic offline workbook checks; no company data."""
import tempfile,unittest
from datetime import date
from pathlib import Path
from openpyxl import Workbook
from tools import budget_monthly_workbook as b


class TestMonthlyWorkbook(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'synthetic.xlsx'
    def tearDown(self):self.tmp.cleanup()
    def make(self,rows):
        w=Workbook();s=w.active;s.title='Budget';s.cell(4,1,'Mois')
        for i,v in enumerate(b.HEADERS,1):s.cell(4,i,v)
        for row in rows:s.append(row)
        w.save(self.path);w.close();return b.inspect_workbook(self.path)
    def row(self):return [date(2027,1,1),'Synthetic','6121000000','Nature','P1','CC1',100.01,0,'=G5-H5','Evidence','=1']
    def export(self,d):return b.payload(d,'Synthetic','scenario',3,'budget',True)
    def test_exact_amount_and_explicit_zero(self):
        d=self.make([self.row()]);q=self.export(d);self.assertEqual(q['lines'][0]['debit'],'100.01');self.assertEqual(q['lines'][0]['credit'],'0.00')
        self.assertEqual(b.report(d)['groups'][0]['candidate'],1)
    def test_blank_placeholder(self):
        r=self.row()
        for i in (4,5,6,7,9):r[i]=None
        d=self.make([r]);self.assertEqual(b.report(d)['groups'][0]['not_entered'],1)
        with self.assertRaises(ValueError):self.export(d)
    def test_incomplete_amount(self):
        r=self.row();r[7]=None;d=self.make([r]);self.assertTrue(d['errors'])
        with self.assertRaises(ValueError):self.export(d)
    def test_formula_in_input(self):
        r=self.row();r[6]='=1+1';d=self.make([r]);self.assertEqual(d['errors'][0]['reason'],'formula_in_input')
    def test_numeric_code(self):
        r=self.row();r[2]=6121000000;self.assertTrue(self.make([r])['errors'])
    def test_duplicate(self):
        d=self.make([self.row(),self.row()]);self.assertEqual(d['errors'][0]['reason'],'duplicate_grain')
        with self.assertRaises(ValueError):self.export(d)
    def test_invalid_money(self):
        for v in (-1,1.001,True,'NaN','1,25'):
            with self.subTest(v=v):
                r=self.row();r[6]=v;self.assertTrue(self.make([r])['errors'])
    def test_currency_and_exercise(self):
        d=self.make([self.row()]);
        with self.assertRaises(ValueError):b.payload(d,'Synthetic','scenario',3,'budget',False)
        r=self.row();r[0]=date(2028,1,1);d=self.make([self.row(),r])
        with self.assertRaises(ValueError):self.export(d)

if __name__=='__main__':unittest.main()

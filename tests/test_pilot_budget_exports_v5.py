"""Export contract: correct grain, decimals, missing values, Excel safety."""
import csv
import io
import json
import unittest
import zipfile
from hashlib import sha256
from decimal import Decimal
from openpyxl import load_workbook
from backend import budget_dashboard as bd, pilot_budget_exports as ex, pilot_cash_forecast as cf
from test_pilot_cash_forecast_v5 import fixture, calc

def budget_fixture():
    p=dict(id='month',label='March',start_date='2026-03-01',end_date='2026-03-31')
    s=dict(id='s',code='0001',revision=1,status='draft')
    r=dict(period_id='month',account_id='a',account_code='6111000000',account_name='=HYPERLINK("https://example.invalid")',
        project_id='',project_code='',cost_center_id='',cost_center_code='',budget='100.0001',
        actual=None,forecast='110.0001',rolling_forecast='110.0001',rolling_source='forecast',
        budget_id='b',forecast_id='f',actual_line_ids=[],actual_delta=None,actual_delta_pct=None,
        forecast_delta='10',forecast_delta_pct='9.99999000001',rolling_delta='10',rolling_delta_pct='9.99999000001')
    summary=bd.aggregate([r])
    return dict(company_id='co',currency='MAD',revision=1,digest='a'*64,budget_scenario=s,forecast_scenario=s,
        budget_scope='working',actual_through_period_id='before',rows=[r],monthly=[dict(period=p,actual_in_scope=False,
        summary=summary,excluded=None)],summary=summary,year_to_date=bd.aggregate([]))

class ExportTests(unittest.TestCase):
    def test_budget_grain_and_excel(self):
        d=ex.budget_dataset('wid',budget_fixture())
        self.assertEqual(len(d['tables']['BudgetDetail']),1)
        self.assertEqual(len(d['tables']['MonthlySummary']),2)
        self.assertEqual(len(d['tables']['Totals']),4)
        w=load_workbook(io.BytesIO(ex.xlsx(d)),data_only=False)
        sh=w['BudgetDetail'];cols={c.value:c.column for c in sh[1]}
        self.assertEqual(sh.cell(2,cols['account_code']).data_type,'s')
        self.assertEqual(sh.cell(2,cols['account_code']).value,'6111000000')
        self.assertEqual(sh.cell(2,cols['account_name']).data_type,'s')
        self.assertEqual(sh.cell(2,cols['account_name']).value,budget_fixture()['rows'][0]['account_name'])
        self.assertIsNone(sh.cell(2,cols['actual']).value)
        self.assertEqual(sh.cell(2,cols['budget_exact']).value,'100.0001')
        self.assertEqual(sh.cell(2,cols['budget']).data_type,'n')
        p=w['Periods'];cols={c.value:c.column for c in p[1]}
        self.assertEqual(p.cell(2,cols['start_date']).value.date().isoformat(),'2026-03-01')
        s=w['Source'];cols={c.value:c.column for c in s[1]}
        self.assertEqual(s.cell(2,cols['scenario_code']).value,'0001')
    def test_cash_zip_manifest_and_no_double_count(self):
        state,q=fixture();src=cf.source(state,'co',q);r=calc(src)
        d=ex.cash_dataset('wid',src,r)
        with zipfile.ZipFile(io.BytesIO(ex.csv_zip(d))) as z:
            m=json.loads(z.read('manifest.json'))
            self.assertEqual(m['digest'],d['digest'])
            for name,h in m['files_sha256'].items():self.assertEqual(sha256(z.read(name)).hexdigest(),h)
            records=list(csv.DictReader(io.StringIO(z.read('CashFlows.csv').decode('utf-8-sig')),delimiter=';'))
            self.assertEqual(sum(Decimal(x['amount']) for x in records if x['eligible']=='true' and x['direction']=='incoming'),Decimal('1500.0001'))
            self.assertEqual(len(d['tables']['OpenItems']),1)
            self.assertEqual(d['tables']['OpenItems'][0]['aging_bucket'],'not_due')
            self.assertEqual(len(d['tables']['AgingBuckets']),12)
            self.assertEqual(len(d['tables']['AgingTotals']),2)
            self.assertEqual(sum(Decimal(x['open']) for x in d['tables']['AgingBuckets']),Decimal('1200'))
            self.assertEqual(sum(Decimal(x['open']) for x in d['tables']['AgingTotals']),Decimal('1200'))
            self.assertEqual(m['schema']['OpenItems']['days_overdue'],'integer')
            daily=list(csv.DictReader(io.StringIO(z.read('CashDaily.csv').decode('utf-8-sig')),delimiter=';'))
            self.assertEqual(len(daily),61)
            self.assertEqual(Decimal(daily[-1]['closing_cash']),Decimal(r['metrics']['closing_cash']))
            self.assertEqual(sum(Decimal(x['incoming']) for x in daily),Decimal(r['metrics']['total_incoming']))
            self.assertEqual(m['schema']['CashDaily']['date'],'date')
            self.assertIn('OpeningReview.csv',z.namelist())
            self.assertIn('DebtSchedules.csv',z.namelist())
            self.assertIn('DebtPayments.csv',z.namelist())
            self.assertIn('OpeningBookLinks.csv',z.namelist())
            self.assertIn('OpeningIssues.csv',z.namelist())
            self.assertEqual(d['tables']['CashTotals'][0]['opening_basis'],'manual')
            self.assertIsNone(d['tables']['CashTotals'][0]['opening_book_total'])
            self.assertEqual(m['schema']['CashTotals']['first_daily_shortfall_date'],'date')
            self.assertIn('Periods.period_id 1:N CashDaily.period_id',m['relationships'])
        w=load_workbook(io.BytesIO(ex.xlsx(d)),data_only=True)
        self.assertIn('CashDaily',w.sheetnames)
        self.assertFalse(d['powerbi_execution_verified'])
    def test_csv_escaping_and_negative_decimal(self):
        rows=[dict(code='0000000001',label='  =1+1',amount='-10.0001',missing=None)]
        data=ex.csv_table(ex.fields('code label',money='amount missing'),rows,'d')
        r=next(csv.DictReader(io.StringIO(data.decode('utf-8-sig')),delimiter=';'))
        self.assertEqual(r['code'],'0000000001')
        self.assertEqual(r['label'],"'  =1+1")
        self.assertEqual(r['amount'],'-10.0001')
        self.assertEqual(r['missing'],'')
    def test_duplicate_grain_rejected(self):
        r=budget_fixture();r['rows']*=2
        with self.assertRaises(ValueError):ex.budget_dataset('wid',r)

if __name__=='__main__':unittest.main()

"""Synthetic only: generate export via actual backend, then mutate it."""
import csv
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
import zipfile
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.modules.budgeting.application.recipe_contract import check_comparison, RecipeFailure
from backend.modules.budgeting.infrastructure.report_export import export_comparison
from tests.test_budget_dossier_contract import comparison_fixture
from tools.verify_budget_bi import verify, verify_series


def digest(b):
    return hashlib.sha256(b).hexdigest()


def mutate(raw, name, edit):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries = {n:z.read(n) for n in z.namelist()}
    data = list(csv.reader(io.StringIO(entries[name].decode('utf-8-sig')), delimiter=';'))
    edit(data)
    out = io.StringIO(newline='')
    csv.writer(out, delimiter=';', quoting=csv.QUOTE_ALL).writerows(data)
    entries[name] = out.getvalue().encode('utf-8-sig')
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        for n,b in entries.items(): z.writestr(n,b)
    return stream.getvalue()


class Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'synthetic.zip'
        self.body, self.report = comparison_fixture()
        self.report['rows'][0]['actual_line_ids'] = ['9007199254740993', '9007199254740994']
        check_comparison(self.body, self.report)
        _, self.raw = export_comparison(self.report, 'csv')

    def run_verify(self, raw=None, **kw):
        raw = self.raw if raw is None else raw
        self.path.write_bytes(raw)
        return verify(self.path, kw.get('sha256',digest(raw)),kw.get('fingerprint',self.report['fingerprint']))

    def test_roundtrip(self):
        r = self.run_verify()
        self.assertEqual(r['rows'],5)
        self.assertEqual(r['journal_links'],5)
        self.assertEqual(r['comparable_totals_MAD'], {'budget':'-100.00','actual':'-120.00','delta':'-20.00'})
        self.assertFalse(r['production_authorized'])

    def month(self, period, offset, reuse=None, **changes):
        _, report = comparison_fixture()
        report.update(period=period, fingerprint=digest(str(offset).encode()), **changes)
        for row in report['rows']:
            if row['budget_line_id'] and reuse != 'budget':
                row['budget_line_id'] = str(int(row['budget_line_id']) + offset)
            if reuse != 'journal':
                row['actual_line_ids'] = [str(int(v) + offset) for v in row['actual_line_ids']]
        _, raw = export_comparison(report, 'csv')
        path = self.path.with_name(f'{offset}.zip')
        path.write_bytes(raw)
        return path, digest(raw), report['fingerprint']

    def test_year_boundary_and_unmatched(self):
        result = verify_series([self.month('2027-12-01', 0), self.month('2028-01-01', 100)])
        self.assertEqual(result['comparable_totals_MAD'],
                         dict(budget='-200.00', actual='-240.00', delta='-40.00'))
        self.assertEqual(result['unmatched_totals_MAD'], dict(budget_only='100.00', actual_only='14.00'))
        self.assertEqual(result['journal_links'], 8)
        self.assertFalse(result['production_authorized'])

    def test_series_rejections(self):
        first = self.month('2028-01-01', 0)
        for changes in [dict(reuse='budget'), dict(reuse='journal'), dict(company_id='2'),
                        dict(scenario_id='3'), dict(cycle=2), dict(approved_fingerprint='d'*64),
                        dict(plan_type='forecast')]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                verify_series([first, self.month('2028-02-01', 100, **changes)])
        for period in ('2028-01-01', '2028-03-01', '2027-12-01'):
            with self.subTest(period=period), self.assertRaises(ValueError):
                verify_series([first, self.month(period, 100)])
        with self.assertRaises(ValueError):
            verify_series([])

    def test_digest(self):
        with self.assertRaises(ValueError): self.run_verify(sha256='d'*64)

    def test_fingerprint(self):
        with self.assertRaises(ValueError): self.run_verify(fingerprint='d'*64)

    def test_altered_report(self):
        for name,edit in [
            ('Contexte.csv',lambda t:t.append(t[1])),
            ('Contexte.csv',lambda t:next(r for r in t if r[0]=='production_authorized').__setitem__(1,'true')),
            ('Contexte.csv',lambda t:next(r for r in t if r[0]=='comparable_actual').__setitem__(1,'0.00')),
            ('Comparaison.csv',lambda t:t.append(t[1].copy())),
            ('Comparaison.csv',lambda t:t[1].__setitem__(0,'d'*64)),
            ('Comparaison.csv',lambda t:t[1].__setitem__(1,'6111')),
            ('Comparaison.csv',lambda t:t[1].__setitem__(2,'=1+1')),
            ('Comparaison.csv',lambda t:t[1].__setitem__(t[0].index('delta'),'999.00')),
            ('Comparaison.csv',lambda t:t[4].__setitem__(t[0].index('actual'),'0.00')),
            ('Justificatifs.csv',lambda t:t[1].__setitem__(0,'d'*64)),
            ('Justificatifs.csv',lambda t:t.append(t[1].copy())),
            ('Justificatifs.csv',lambda t:t.__delitem__(slice(1,3))),
        ]:
            with self.subTest(name=name), self.assertRaises((ValueError,RecipeFailure)):
                self.run_verify(mutate(self.raw,name,edit))

    def test_extra_file(self):
        stream = io.BytesIO(self.raw)
        with zipfile.ZipFile(stream, 'a') as z: z.writestr('extra.csv','x')
        with self.assertRaises(ValueError): self.run_verify(stream.getvalue())

if __name__ == '__main__': unittest.main(verbosity=2)

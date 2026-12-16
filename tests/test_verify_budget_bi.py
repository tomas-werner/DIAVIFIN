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
from tools.verify_budget_bi import verify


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

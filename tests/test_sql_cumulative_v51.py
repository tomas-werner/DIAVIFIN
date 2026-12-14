"""Synthetic Git fixtures for an exact, fail-closed cumulative SQL generator."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.sql_cumulative_v51 import generate, render_section, write_outputs, OLD_TITLE, FOOTER, OPT_IN
from tools.sql_kit_inventory_v51 import KIT, SETUP, ORIGINALS, REPORT, CUMULATIVE, DISTRIBUTION


class CumulativeTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.git('init', '-q')
        self.paths = ['database/base.sql', 'database/migrations/021_demo.sql']
        self.old = [b'-- neutral\nBEGIN;\nCREATE TABLE fictional (id int);\nCOMMIT;\n',
                    b'BEGIN;\nSELECT 1;\nCOMMIT;\n']
        self.new = b'BEGIN;\nSELECT 2;\nCOMMIT;\n'
        rows = []
        self.markers = []
        for i, (path, data) in enumerate(zip(self.paths, self.old), 1):
            self.put(path, data)
            self.put(ORIGINALS+path, data)
            rows.append({'order': i, 'file': path, 'sha256': hashlib.sha256(data).hexdigest()})
            self.markers.append(f'-- === {i:02d}/2 {path} ===\n')
        self.header = OLD_TITLE+'BEGIN;\nDO $$ BEGIN NULL; END $$;\n\n'
        self.template = self.header+''.join(m+render_section(d) for m,d in zip(self.markers,self.old))+FOOTER
        for name in DISTRIBUTION:
            self.mirror(name, json.dumps({'installation_sources': rows}).encode() if name == REPORT else
                        self.template.encode() if name == CUMULATIVE else b'-- neutral diagnostic\n')
        self.put(self.paths[1], self.new)
        self.sha = self.commit()
        self.template_blob = self.blob(self.sha, KIT+CUMULATIVE)
        self.known_drift = {self.paths[1]: (self.blob(self.sha, ORIGINALS+self.paths[1]), self.blob(self.sha, self.paths[1]))}

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.root), *args], stderr=subprocess.PIPE).decode().strip()

    def blob(self, sha, path):
        return self.git('rev-parse', sha+':'+path)

    def put(self, path, data):
        dest = self.root/path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    def mirror(self, name, data):
        self.put(KIT+name, data)
        self.put(SETUP+name, data)

    def commit(self):
        self.git('add','--all')
        self.git('-c','user.name=Recipe','-c','user.email=recipe@example.invalid','commit','-qm','neutral')
        return self.git('rev-parse','HEAD')

    def build(self, sha=None, template_blob=None):
        return generate(self.root, sha or self.sha, expected_count=2, known_drift=self.known_drift,
                        template_blob=template_blob or self.template_blob)

    def test_exact_commit_current_sources_and_guard(self):
        self.put(self.paths[1], b'uncommitted content')
        payload, proof = self.build()
        sql = payload.decode()
        self.assertIn(self.sha, sql)
        self.assertIn(OPT_IN, sql)
        self.assertLess(sql.index(OPT_IN), sql.index('CREATE TABLE fictional'))
        self.assertIn('SELECT 2;', sql)
        self.assertNotIn('SELECT 1;', sql)
        self.assertEqual(sql.count('\nBEGIN;\n'), 1)
        self.assertEqual(sql.count('\nCOMMIT;\n'), 1)
        self.assertEqual(proof['historical_sections_reproduced'], 2)
        self.assertEqual(proof['sql_sha256'], hashlib.sha256(payload).hexdigest())
        self.assertEqual(proof['sources'][1]['sha256'], hashlib.sha256(self.new).hexdigest())
        self.assertFalse(proof['production_authorized'])
        self.assertFalse(proof['physical_postgresql_verified'])
        self.assertEqual(self.build(), (payload, proof))

    def test_no_overwrite(self):
        payload, proof = self.build()
        out = self.root/'new-recipe'
        write_outputs(out,payload,proof)
        self.assertEqual((out/'installation-v51-synthetic.sql').read_bytes(),payload)
        self.assertEqual(json.loads((out/'manifest.json').read_text()),proof)
        with self.assertRaises(FileExistsError):
            write_outputs(out,b'changed',{})
        self.assertEqual((out/'installation-v51-synthetic.sql').read_bytes(),payload)

    def test_template_blob_change(self):
        self.mirror(CUMULATIVE,(self.template+'-- modified\n').encode())
        with self.assertRaisesRegex(ValueError,'template changed'):
            self.build(self.commit())

    def test_historical_section_mismatch(self):
        self.mirror(CUMULATIVE,self.template.replace('SELECT 1;','SELECT 99;').encode())
        sha = self.commit()
        with self.assertRaisesRegex(ValueError,'section not reproducible'):
            self.build(sha,self.blob(sha,KIT+CUMULATIVE))

    def test_bad_envelope(self):
        self.mirror(CUMULATIVE,self.template.replace(OLD_TITLE,'-- unreviewed title\n').encode())
        sha = self.commit()
        with self.assertRaisesRegex(ValueError,'template envelope'):
            self.build(sha,self.blob(sha,KIT+CUMULATIVE))

    def test_transaction_boundaries(self):
        for text in (b'SELECT 1;\n',b'BEGIN;\nCOMMIT;\nCOMMIT;\n',b'BEGIN;\r\nCOMMIT;\r\n'):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError,'transaction boundaries'):
                render_section(text)

    def test_unknown_drift(self):
        self.put(self.paths[0], b'BEGIN;\nSELECT 5;\nCOMMIT;\n')
        with self.assertRaisesRegex(ValueError,'divergence changed'):
            self.build(self.commit())

    def test_mutable_ref(self):
        with self.assertRaisesRegex(ValueError,'Exact 40-character'):
            self.build('HEAD')


if __name__ == '__main__':
    unittest.main(verbosity=2)

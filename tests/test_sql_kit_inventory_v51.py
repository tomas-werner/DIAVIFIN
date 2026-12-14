"""Synthetic Git fixtures: historical integrity, ordering and fail-closed drift."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.sql_kit_inventory_v51 import audit, KIT, ORIGINALS, SETUP, REPORT, CUMULATIVE, DISTRIBUTION


class InventoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.git('init', '-q')
        self.paths = ['database/base.sql', 'database/migrations/021_demo.sql']
        self.payloads = [b'-- neutral foundation\n', b'-- neutral upgrade\n']
        rows = []
        for i, (path, data) in enumerate(zip(self.paths, self.payloads), 1):
            self.put(path, data)
            self.put(ORIGINALS + path, data)
            rows.append({'order': i, 'file': path, 'sha256': hashlib.sha256(data).hexdigest()})
        self.manifest = json.dumps({'installation_sources': rows}).encode()
        self.cumulative = b''.join(f'-- === {i:02d}/2 {p} ===\n'.encode() for i, p in enumerate(self.paths, 1))
        for name in DISTRIBUTION:
            self.mirror(name, self.manifest if name == REPORT else self.cumulative if name == CUMULATIVE else b'-- diagnostic\n')
        self.put(self.paths[1], b'-- corrected upgrade\n')
        self.sha = self.commit()
        self.drift = {self.paths[1]: (self.blob(ORIGINALS+self.paths[1]), self.blob(self.paths[1]))}

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.root), *args], stderr=subprocess.PIPE).decode().strip()

    def put(self, name, data):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def mirror(self, name, data):
        self.put(KIT + name, data)
        self.put(SETUP + name, data)

    def commit(self):
        self.git('add', '--all')
        self.git('-c', 'user.name=Recipe', '-c', 'user.email=recipe@example.invalid', 'commit', '-qm', 'neutral')
        return self.git('rev-parse', 'HEAD')

    def blob(self, path):
        return self.git('rev-parse', self.sha + ':' + path)

    def verify(self, sha=None):
        return audit(self.root, sha or self.sha, expected_count=2, known_drift=self.drift)

    def test_exact_commit_and_known_drift(self):
        self.put(self.paths[0], b'ignored working tree')
        result = self.verify()
        self.assertEqual((result['identical_count'], result['known_divergence_count']), (1, 1))
        self.assertTrue(result['historical_checksums_verified'])
        self.assertTrue(result['cumulative_section_order_verified'])
        self.assertFalse(result['production_authorized'])
        self.assertFalse(result['sql_executed'])
        self.assertFalse(result['current_installation_verified'])

    def test_unexpected_drift(self):
        self.put(self.paths[0], b'unreviewed current change')
        with self.assertRaisesRegex(ValueError, 'divergence changed'):
            self.verify(self.commit())

    def test_archive_checksum(self):
        self.put(ORIGINALS+self.paths[0], b'changed archive')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.verify(self.commit())

    def test_cumulative_order(self):
        self.mirror(CUMULATIVE, b'\n'.join(reversed(self.cumulative.splitlines()))+b'\n')
        with self.assertRaisesRegex(ValueError, 'section order'):
            self.verify(self.commit())

    def test_distribution_drift(self):
        self.put(KIT+CUMULATIVE, b'changed cumulative')
        with self.assertRaisesRegex(ValueError, 'distribution mismatch'):
            self.verify(self.commit())

    def test_current_missing(self):
        (self.root/self.paths[0]).unlink()
        with self.assertRaisesRegex(ValueError, 'Current source missing'):
            self.verify(self.commit())

    def test_mutable_ref(self):
        with self.assertRaisesRegex(ValueError, 'Exact 40-character'):
            self.verify('HEAD')

    def test_manifest_escape(self):
        manifest = json.loads(self.manifest)
        manifest['installation_sources'][0]['file'] = 'database/../private/example.sql'
        self.mirror(REPORT, json.dumps(manifest).encode())
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            self.verify(self.commit())


if __name__ == '__main__':
    unittest.main(verbosity=2)

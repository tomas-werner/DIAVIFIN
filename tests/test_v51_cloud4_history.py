"""Offline Cloud4 populated-history plan and evidence regression tests."""
import copy
from hashlib import sha256
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import v51_cloud4_history as h
from tools import recipe_postgres_rc301 as runner

COMMIT = 'a' * 40


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        paths = [f'database/m{i:02}.sql' for i in range(33)]
        self.data = {p: ('-- ' + p).encode() for p in paths}
        self.data[h.SHELL] = b'psql -X -v ON_ERROR_STOP=1 -f m00.sql\n'
        self.steps = (('bash', h.SHELL),) + tuple(('psql', p) for p in paths[1:]) + tuple(('python', f'tests/f{i}.py', '--postgres') for i in range(14)) + (h.OUTSIDE,)
        for step in self.steps[1:-1]:
            self.data.setdefault(step[1], b'# fixture')
        for p, v in self.data.items():
            dest = self.root / p
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes(v)
        self.sources = [{'order': i+1, 'source': p, 'sha256': sha256(self.data[p]).hexdigest()} for i,p in enumerate(paths)]
        self.tables = {name: (i+1, sha256(name.encode()).hexdigest()) for i,name in enumerate(sorted(h.CLOUD4))}

    def plan(self, *, commit=COMMIT, sources=None, steps=None):
        return h.plan(self.root, commit, self.sources if sources is None else sources,
                      self.steps if steps is None else steps, self.data.__getitem__)

    def test_valid_plan_excludes_market(self):
        p = self.plan()
        self.assertEqual(len(p['steps']), 47)
        self.assertNotIn(h.OUTSIDE, p['steps'])
        self.assertEqual(p, self.plan())

    def test_wrong_commit(self):
        with self.assertRaises(ValueError): self.plan(commit='main')

    def test_wrong_source_order(self):
        s = copy.deepcopy(self.sources)
        s[1]['source'], s[2]['source'] = s[2]['source'], s[1]['source']
        with self.assertRaises(ValueError): self.plan(sources=s)

    def test_wrong_source_hash(self):
        s = copy.deepcopy(self.sources); s[0]['sha256'] = '0'*64
        with self.assertRaises(ValueError): self.plan(sources=s)

    def test_wrong_profile_boundary(self):
        with self.assertRaises(ValueError): self.plan(steps=self.steps[:-1])

    def test_wrong_execution_order(self):
        s = list(self.steps); s[1],s[2] = s[2],s[1]
        with self.assertRaises(ValueError): self.plan(steps=tuple(s))

    def test_changed_working_file(self):
        (self.root/self.steps[2][1]).write_text('changed')
        with self.assertRaises(ValueError): self.plan()

    def test_symlink_refused(self):
        p = self.root/self.steps[2][1]; dest = p.with_suffix('.other'); p.rename(dest); p.symlink_to(dest)
        with self.assertRaises(ValueError): self.plan()

    def test_wrong_command(self):
        s = list(self.steps); s[-2] = ('bash','tests/other.sh')
        with self.assertRaises(ValueError): self.plan(steps=tuple(s))

    def test_valid_snapshot(self):
        out = h.compare(self.tables,self.tables)
        self.assertEqual(out['tables_populated_and_compared'],15)
        self.assertEqual(out['rows_compared'],120)

    def test_missing_or_empty_tables(self):
        name = next(iter(self.tables)); missing = dict(self.tables); del missing[name]
        with self.assertRaises(ValueError): h.snapshot(missing)
        with self.assertRaises(ValueError): h.snapshot({**self.tables,name:(0,'1'*64)})
        with self.assertRaises(ValueError): h.snapshot({**self.tables,name:(1,sha256(b'[]').hexdigest())})
        with self.assertRaises(ValueError): h.snapshot({**self.tables,'cloud4.unknown':(1,'1'*64)})

    def test_changed_history(self):
        name = next(iter(self.tables))
        with self.assertRaises(ValueError): h.compare(self.tables,{**self.tables,name:(10,'1'*64)})

    def test_environment_isolated(self):
        p = self.plan(); seen = []
        def task(report,label,cmd,env,timeout):
            self.assertEqual(env['PGHOST'],'127.0.0.1')
            self.assertEqual(env['PGDATABASE'],h.DATABASE)
            self.assertEqual(env['DIAVIFIN_CLOUD_MIRROR'],'0')
            self.assertEqual(env['DIAVIFIN_RECIPE_NO_DOTENV'],'1')
            self.assertNotIn('AWS_SECRET_ACCESS_KEY',env)
            self.assertNotIn('NEON_API_KEY',env)
            self.assertNotIn('UNRELATED_SECRET',env)
            seen.append(cmd); report['steps'].append({'status':'passed'}); return True
        with patch.dict(os.environ,{'AWS_SECRET_ACCESS_KEY':'fake','NEON_API_KEY':'fake','UNRELATED_SECRET':'fake'}),patch.object(runner,'task',side_effect=task):
            self.assertEqual(h.populate(p,54321,'a'*48,self.root/'fixture',Path('/tmp/bin')),47)
        self.assertEqual(len(seen),47)

    def test_failed_step_stops(self):
        with patch.object(runner,'task',return_value=False) as task:
            with self.assertRaises(ValueError): h.populate(self.plan(),54321,'a'*48,self.root/'fixture',Path('/tmp/bin'))
        self.assertEqual(task.call_count,1)


if __name__ == '__main__':
    unittest.main(verbosity=2)

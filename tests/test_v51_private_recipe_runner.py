"""Offline guard tests; no database, keys, or network required."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import v51_private_recipe_runner as runner


class RunnerTests(unittest.TestCase):
    def test_pinned_url(self):
        host = 'ep-example.c-1.us-east-2.aws.neon.tech'
        db = 'diavifin_test_pilot'
        role = 'recipe_loader'
        raw = f'postgresql+psycopg://{role}:fake-secret@{host}/{db}?sslmode=verify-full&channel_binding=require'
        self.assertEqual(runner.checked_url(raw, host, db, role), raw)
        for bad in (raw.replace(host, 'ep-other.c-1.us-east-2.aws.neon.tech'),
                    raw.replace(host, host.replace('ep-example', 'ep-example-pooler')),
                    raw.replace(db, 'production'), raw.replace(role, 'owner'),
                    raw.replace('verify-full', 'require'),
                    raw.replace('&channel_binding=require', ''), raw+'&sslmode=verify-full',
                    raw+'&options=-csearch_path=evil', raw+'#fragment',
                    raw.replace(':fake-secret', '')):
            with self.subTest(case=bad.split('?')[-1]):
                with self.assertRaises(runner.GuardError):
                    runner.checked_url(bad, host, db, role)
        for args in ((None, db, role), (host, 'production', role), (host, db, None)):
            with self.assertRaises(runner.GuardError):
                runner.checked_url(raw, *args)

    def test_child_environment(self):
        with patch.dict(os.environ, {'DIAVIFIN_DATABASE_URL': 'forbidden',
                                      'DATABASE_URL': 'forbidden', 'PGPASSWORD': 'forbidden',
                                      'CLOUDINARY_API_SECRET': 'forbidden'}):
            env = runner.child_env(Path('/private/recipe'))
        self.assertFalse(any(k in env for k in ('DIAVIFIN_DATABASE_URL','DATABASE_URL','PGPASSWORD','CLOUDINARY_API_SECRET')))
        self.assertEqual(env['DIAVIFIN_RECIPE_NO_DOTENV'], '1')

    def test_private_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            root.chmod(0o700)
            self.assertEqual(runner.private_path(root, True), root)
            root.chmod(0o755)
            with self.assertRaises(runner.GuardError):
                runner.private_path(root, True)

    def test_short_sha_refused_before_git(self):
        with patch.object(runner.subprocess, 'run') as proc:
            with self.assertRaises(runner.GuardError):
                runner.checked_checkout(Path('/private/repo'), '2ddf5cb4')
            proc.assert_not_called()


if __name__ == '__main__':
    unittest.main()

"""Offline configuration checks, safe public contract and source packaging."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.cloud_config import ConfigError, load_project_env
from backend.cloudinary_storage import MirrorError
from backend.configure_env import provision
from backend.project_config import configuration_report, public_config, validate_runtime
from tools.package_release import safe_files

PG = 'postgresql://synthetic:private-sentinel@neon.example/diavifin_test_cloud?sslmode=verify-full&sslrootcert=system&channel_binding=require'

class ProjectConfigTests(unittest.TestCase):
    def test_templates_and_provisioning(self):
        local = dotenv_values(ROOT/'.env.example', interpolate=False)
        neon = dotenv_values(ROOT/'.env.neon.example', interpolate=False)
        self.assertEqual(set(local),set(neon))
        for env in (local,neon):
            self.assertEqual(env['DIAVIFIN_BUDGET_LIMIT_MODE'],'warn')
            self.assertEqual(env['DIAVIFIN_BUDGET_WARNING_PERCENT'],'100')
        self.assertEqual(validate_runtime(local),(8080,None,None))
        with self.assertRaises(ConfigError): validate_runtime(neon)
        self.assertEqual(validate_runtime({**neon,'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_DATABASE_URL':PG})[1],PG.replace('postgresql://','postgresql+psycopg://'))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for t in ('.env.example','.env.neon.example'):
                (root/t).write_bytes((ROOT/t).read_bytes())
            self.assertTrue(provision('neon',root))
            self.assertEqual((root/'.env').read_bytes(),(root/'.env.neon.example').read_bytes())
            if os.name == 'posix':self.assertEqual((root/'.env').stat().st_mode&0o777,0o600)
            (root/'.env').write_text('PRIVATE_SENTINEL=keep-original\n')
            self.assertFalse(provision('local',root))
            self.assertEqual((root/'.env').read_text(),'PRIVATE_SENTINEL=keep-original\n')

    def test_dotenv_is_literal_atomic_and_os_precedes(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {'DIAVIFIN_PORT':'8081'}, clear=True):
            p = Path(td)/'.env'
            p.write_text('DIAVIFIN_PORT=9999\nSECRET="a${DIAVIFIN_PORT}b"\n')
            self.assertTrue(load_project_env(p))
            self.assertEqual(os.environ['DIAVIFIN_PORT'],'8081')
            self.assertEqual(os.environ['SECRET'],'a${DIAVIFIN_PORT}b')
            for invalid in ('A=1\nA=2\n','A=1\nBAD="unterminated-private-sentinel\n','A=1\nVALUE\n'):
                p.write_text(invalid)
                with self.assertRaises(ConfigError) as err:load_project_env(p)
                self.assertNotIn('private-sentinel',str(err.exception))
                self.assertNotIn('A',os.environ)
            os.environ['DIAVIFIN_RECIPE_NO_DOTENV']='1'
            self.assertFalse(load_project_env())
            if os.name=='posix':
                link=Path(td)/'linked.env';link.symlink_to(p)
                with self.assertRaises(ConfigError):load_project_env(link)

    def test_fail_closed_and_public_contract(self):
        base = {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_PORT':'8080','DIAVIFIN_PUBLIC_ENV_LABEL':'demonstration'}
        for extra in ({'DIAVIFIN_BUDGET_LIMIT_MODE':'disabled'},
                      {'DIAVIFIN_BUDGET_WARNING_PERCENT':'101'},
                      {'DIAVIFIN_BUDGET_WARNING_PERCENT':'0'},
                      {'DIAVIFIN_PORT':'0'}, {'DIAVIFIN_PORT':'abc'}, {'DIAVIFIN_DEPLOYMENT_MODE':'production'},
                      {'DIAVIFIN_PUBLIC_ENV_LABEL':'private-sentinel'}, {'DIAVIFIN_REQUIRE_MFA':'true'},
                      {'DIAVIFIN_ENABLE_LEDGER_PROJECTION':'1'}, {'DATABASE_URL':PG},
                      {'DIAVIFIN_DB_MODE':'postgresql'}, {'DIAVIFIN_DB_MODE':'postgresql','DIAVIFIN_DATABASE_URL':PG}):
            with self.assertRaises(ConfigError):validate_runtime({**base,**extra})
        with self.assertRaises(MirrorError):validate_runtime({**base,'DIAVIFIN_CLOUD_MIRROR':'1'})
        env={**base,'CLOUDINARY_API_SECRET':'private-sentinel','CLOUDINARY_URL':'cloudinary://private-sentinel@private.example','DIAVIFIN_BACKUP_KEY_FILE':'private-sentinel'}
        d=public_config('local-only',env)
        self.assertEqual(set(d),{'app','release','environment_label','scope','api_base_path','production_authorized'})
        self.assertEqual(d['environment_label'],'Demonstration')
        self.assertNotIn('private-sentinel',json.dumps(d))
        r=configuration_report(env,dotenv_loaded=True)
        self.assertFalse(r['network_checked']);self.assertFalse(r['production_authorized'])
        self.assertNotIn('private-sentinel',json.dumps(r))
        from tools.audit_rc304 import audit
        self.assertEqual(audit()['api']['public_read_only_routes'], ['/api/health','/api/public-config'])

    def test_packaging_allowlist(self):
        # Synthetic files only, nested in source tree to exercise extension rules.
        with tempfile.TemporaryDirectory(prefix='config-test-',dir=ROOT/'frontend') as td:
            p=Path(td)
            for name in ('.env','.env.local.example','test.env','dummy.key'):(p/name).write_text('FAKE=synthetic\n')
            (p/'secrets').mkdir();(p/'secrets'/'reader.json').write_text('{}')
            files={f.as_posix() for f in safe_files(public_recipe=True)}
            self.assertIn('.env.example',files);self.assertIn('.env.neon.example',files)
            self.assertFalse(any(f.startswith(p.relative_to(ROOT).as_posix()+'/') for f in files))

if __name__=='__main__':unittest.main()

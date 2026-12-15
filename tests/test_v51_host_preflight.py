import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import v51_host_preflight as p

CANDIDATE = 'a' * 40


class PreflightTests(unittest.TestCase):
    def test_metadata_regular_private(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'key'
            f.write_bytes(b'0' * 32)
            f.chmod(0o600)
            self.assertTrue(p.private_metadata(f, os.geteuid(), size=32))
            self.assertFalse(p.private_metadata(f, os.geteuid(), size=31))
            self.assertFalse(p.private_metadata(f, os.geteuid()+1, size=32))
            f.chmod(0o644)
            self.assertFalse(p.private_metadata(f, os.geteuid()))

    def test_metadata_links_and_dirs(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            f = d / 'key'
            f.write_bytes(b'0' * 32)
            f.chmod(0o600)
            symlink = d / 'symlink'
            symlink.symlink_to(f)
            self.assertFalse(p.private_metadata(symlink, os.geteuid()))
            os.link(f, d/'hardlink')
            self.assertFalse(p.private_metadata(f, os.geteuid()))
            self.assertTrue(p.private_metadata(d, os.geteuid(), directory=True))

    def scenario(self, endpoint='unix:///var/run/docker.sock', security=None, port='', env=None, sha=None, encrypted=True):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            repo = root/'repo'; repo.mkdir()
            (repo/'compose.neon-private.yaml').write_text('services: {}\n')
            volume = root/'volume'; volume.mkdir()
            def cmd(args, timeout=8):
                calls.append(args)
                if 'rev-parse' in args:
                    return True, str(repo) if '--show-toplevel' in args else CANDIDATE
                if 'status' in args: return True, ''
                if 'context' in args:
                    return True, endpoint if 'inspect' in args else 'default'
                if 'info' in args:
                    return True, '\n'.join(json.dumps(x) for x in ['linux','Ubuntu',security or []])
                if 'compose' in args: return True, 'Docker Compose'
                if 'ss' in args: return True, port
                return False, ''
            with patch.object(p,'VOLUME',volume), patch.object(p,'command',side_effect=cmd), patch.object(p.shutil,'which',return_value='/usr/bin/fake'), patch.object(p.stat,'S_ISSOCK',return_value=True), patch.object(p.os,'geteuid',return_value=1000), patch.dict(os.environ,env or {},clear=True):
                # Simulate the existence of the native socket without touching a daemon.
                orig_stat = Path.stat
                def st(path,*a,**kw):
                    if path == Path('/var/run/docker.sock'): return type('S',(),{'st_mode':stat.S_IFSOCK})()
                    return orig_stat(path,*a,**kw)
                with patch.object(Path,'stat',st):
                    result = p.inspect(repo, sha or CANDIDATE, volume, encrypted)
        return result, calls

    def test_nominal_simulated(self):
        r,c = self.scenario()
        self.assertEqual(r['status'],'ready_for_operator_review')
        self.assertFalse(r['deployment_executed'])
        self.assertFalse(r['production_authorized'])
        self.assertTrue(r['external_gates_not_verified'])
        self.assertTrue(any(x[:3]==p.DOCKER for x in c))

    def test_remote_endpoint_no_daemon_call(self):
        r,c = self.scenario(endpoint='tcp://remote:2376')
        self.assertEqual(r['status'],'blocked')
        self.assertFalse(any('info' in x for x in c))

    def test_docker_overrides_no_daemon_call(self):
        r,c = self.scenario(env={'DOCKER_HOST':'ssh://elsewhere'})
        self.assertEqual(r['status'],'blocked')
        self.assertFalse(any('context' in x or 'info' in x for x in c))

    def test_rootless_and_userns_rejected(self):
        for security in (['name=rootless'],['name=userns']):
            with self.subTest(security=security):
                r,c = self.scenario(security=security)
                self.assertEqual(r['status'],'blocked')
                self.assertFalse(any('compose' in x for x in c))

    def test_busy_port_rejected(self):
        r,c = self.scenario(port='LISTEN 0 128 127.0.0.1:8443 0.0.0.0:*')
        self.assertEqual(r['status'],'blocked')

    def test_layout_metadata_only(self):
        with patch.object(p.os, 'geteuid', return_value=0), patch.object(p, 'private_metadata', return_value=True) as meta, patch.object(p, 'command') as cmd:
            r = p.inspect_layout(CANDIDATE, p.VOLUME, True, 1000)
            self.assertEqual(r['status'], 'ready_for_operator_review')
            self.assertEqual(meta.call_count, 10)
            cmd.assert_not_called()
            self.assertEqual(meta.call_args.args, (p.ENV_FILE, 1000))
        with patch.object(p.os, 'geteuid', return_value=0), patch.object(p, 'private_metadata', return_value=False):
            self.assertEqual(p.inspect_layout(CANDIDATE, p.VOLUME, True, 1000)['status'], 'blocked')

    def test_layout_nonroot_no_file_inspection(self):
        with patch.object(p.os, 'geteuid', return_value=1000), patch.object(p, 'private_metadata') as meta, patch.object(p, 'command') as cmd:
            self.assertEqual(p.inspect_layout(CANDIDATE, p.VOLUME, True, 1000)['status'], 'blocked')
            meta.assert_not_called()
            cmd.assert_not_called()

    def test_infrastructure_root_no_commands(self):
        with patch.object(p.os, 'geteuid', return_value=0), patch.object(p, 'command') as cmd:
            self.assertEqual(p.inspect(Path('/repo'), CANDIDATE, p.VOLUME, True)['status'], 'blocked')
            cmd.assert_not_called()

    def test_bad_sha_and_missing_attestation(self):
        for kwargs in ({'sha':'0'*40},{'encrypted':False}):
            with self.subTest(kwargs=kwargs):
                r,c = self.scenario(**kwargs)
                self.assertEqual(r['status'],'blocked')

    def test_inherited_target_overrides_removed(self):
        proc = subprocess.CompletedProcess(['git'],0,stdout='ok',stderr='')
        with patch.dict(os.environ, {'GIT_DIR':'wrong','DOCKER_HOST':'wrong'}, clear=True), patch.object(p.subprocess,'run',return_value=proc) as run:
            self.assertEqual(p.command(['git','status']),(True,'ok'))
            env = run.call_args.kwargs['env']
            self.assertNotIn('GIT_DIR',env)
            self.assertNotIn('DOCKER_HOST',env)
            self.assertEqual(env['GIT_OPTIONAL_LOCKS'],'0')

if __name__ == '__main__':
    unittest.main(verbosity=2)

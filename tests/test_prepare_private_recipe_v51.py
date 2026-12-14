"""Synthetic offline initialization; no hosted database or provider calls."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix='prepare-private-recipe-') as td:
        parent = Path(td)
        target = parent/'new'
        sentinel = parent/'never-touch.sqlite3'
        sentinel.write_bytes(b'not a database')
        env = {**os.environ,'DIAVIFIN_DATABASE_URL':'sqlite:///'+str(sentinel),
               'DATABASE_URL':'postgresql+psycopg://synthetic:never@invalid.example/production',
               'DIAVIFIN_HOSTED_NEON_RECIPE':'1','DIAVIFIN_CLOUD_MIRROR':'1',
               'CLOUDINARY_API_SECRET':'never-use-this-sentinel'}
        cmd = [sys.executable,'-m','tools.v51_prepare_private_recipe','--synthetic-only','--destination']
        def call(path):
            return subprocess.run(cmd+[str(path)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=120)
        result = call(target)
        assert result.returncode==0, result.stdout
        r=json.loads(result.stdout)
        assert r['tables']==19 and r['coverage']['active_accounts']==5 and r['coverage']['workspaces']==2
        assert r['budget_draft_lines']==12 and r['budget_draft_mad']=='1200.00' and not r['budget_approved']
        assert r['sessions']==0 and r['cross_workspace_access_refused'] and not r['neon_written'] and not r['production_authorized']
        assert r==json.loads((target/'report.json').read_text())
        assert sentinel.read_bytes()==b'not a database'
        for p in target.rglob('*'):
            assert not p.is_symlink() and p.stat().st_mode & 0o077 == 0
        passwords=json.loads((target/'credentials/passwords.json').read_text())
        otp=json.loads((target/'credentials/totp.json').read_text())
        assert len(set(passwords.values()))==len(set(otp.values()))==5
        assert not any(v in result.stdout+result.stderr for v in [*passwords.values(),*otp.values(),'never-use-this-sentinel'])
        db=target/'data/recipe.sqlite3'
        before=hashlib.sha256(db.read_bytes()).digest()
        assert call(target).returncode==1 and hashlib.sha256(db.read_bytes()).digest()==before
        assert call('relative-recipe').returncode==1
        link=parent/'linked';link.symlink_to(target, target_is_directory=True)
        assert call(link/'child').returncode==1 and not (target/'child').exists()
        public=parent/'public';public.mkdir(mode=0o755);public.chmod(0o755)
        assert call(public/'child').returncode==1 and not (public/'child').exists()
        assert sentinel.read_bytes()==b'not a database'
    print('PASS private initialization: actual pilot, encrypted backup, MFA, isolation, private credentials and refusal of unsafe destinations')


if __name__=='__main__':
    main()

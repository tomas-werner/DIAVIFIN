"""Synthetic Linux backup job: encrypted publication, freshness and isolated recovery."""
import hashlib,json,os,sqlite3,sys,tempfile
from urllib.parse import quote
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import backup_job as job,collaboration as c
from backend.archive_key import init_key
from backend.encrypted_backup import provision
from tests.test_business_cycle_rc16 import fixture
from tests.test_business_integration_rc7 import H


def rejects(fn,*args):
    try:fn(*args)
    except (ValueError,OSError):return
    raise AssertionError('Expected rejection')


def main():
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);repo=d/'repo';scratch=d/'scratch';repo.mkdir(mode=0o700);scratch.mkdir(mode=0o700)
        os.environ.update(DIAVIFIN_ARCHIVE_KEY_FILE=str(d/'archive.key'),DIAVIFIN_BACKUP_KEY_FILE=str(d/'backup.key'))
        init_key();provision();wrong=provision(d/'wrong.key')
        db,ids,clients,wid,url,adm,_=fixture(td)
        # Include the new policy history in the backup.
        a=clients['admin'];x=a.put(adm+'/workflow-policy',headers=H,json={'expected_version':0,'rules':{'accounting.journal_entry':{'reviewers':[ids['admin']], 'approvers':[ids['admin']], 'distinct':False,'threshold_mad':None,'senior_approvers':[]}},'reason':'Synthetic recipe'});x.raise_for_status()
        a.post(url+'/vault',headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps({'name':'fixture.pdf','category':'other','scope':'team','reference':'TEST'}))},content=b'%PDF-1.7\nSynthetic fixture\n%%EOF').raise_for_status()
        c.engine().dispose();before=hashlib.sha256(db.read_bytes()).hexdigest()
        assert job.status(repo,24)['state']=='missing'
        with job.exclusive(repo):rejects(job.create,db,repo,scratch)
        scratch.chmod(0o755);rejects(job.create,db,repo,scratch);scratch.chmod(0o700)
        r=job.create(db,repo,scratch);run=repo/r['run_id'];assert set(p.name for p in run.iterdir())=={'snapshot.dfb','receipt.json'}
        assert r['tables_checked']==19 and r['integrity']['workflow_versions_verified']==1 and r['integrity']['documents_verified']==1 and r['revoked_sessions']>0
        assert not list(scratch.iterdir()) and job.status(repo,24)['healthy']
        assert job.status(repo,1e-12)['state']=='stale'
        assert job.reverify(repo,scratch,r['run_id'])['restoration_verified']
        os.environ['DIAVIFIN_BACKUP_KEY_FILE']=str(wrong);rejects(job.reverify,repo,scratch,r['run_id'])
        os.environ['DIAVIFIN_BACKUP_KEY_FILE']=str(d/'backup.key')
        # Corrupt ciphertext and make sure status and reverify fail closed.
        p=run/'snapshot.dfb';raw=p.read_bytes();p.write_bytes(raw[:-1]+bytes([raw[-1]^1]));assert job.status(repo,24)['state']=='invalid_latest';rejects(job.reverify,repo,scratch,r['run_id']);p.write_bytes(raw)
        # Broken DB must not publish a run, and the staging directory must be cleaned.
        broken=d/'broken.sqlite3'
        with sqlite3.connect(broken) as conn:conn.execute('create table broken(id integer)')
        rejects(job.create,broken,repo,scratch)
        assert len([p for p in repo.iterdir() if p.is_dir()])==1 and not list(scratch.iterdir())
        r2=job.create(db,repo,scratch);assert r2['run_id']!=r['run_id'] and job.status(repo,24)['run_id']==r2['run_id'] and run.is_dir()
        # No fallback to a healthy older backup when the most recent one is corrupt.
        p2=repo/r2['run_id']/'snapshot.dfb';p2.write_bytes(b'bad');assert job.status(repo,24)['state']=='invalid_latest'
        assert not list(scratch.iterdir())
        assert hashlib.sha256(db.read_bytes()).hexdigest()==before
        print('PASS RC30.3 encrypted backup job '+json.dumps({k:r[k] for k in ('bytes','backup_ms','restore_and_verify_ms','tables_checked','revoked_sessions','elapsed_ms')},sort_keys=True))

if __name__=='__main__':main()

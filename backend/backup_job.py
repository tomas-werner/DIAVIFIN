"""RC30.3: Linux pilot SQLite backup recipe. No production authorization.
The OS operator must protect both volumes, provision independent keys outside
those volumes, and use a separate service account. Never deletes old backups.
"""
import argparse
from contextlib import contextmanager, closing
from datetime import datetime, timezone
try:
    import fcntl
except ImportError:
    fcntl = None
    import msvcrt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import tempfile
import time

from .archive_key import key_path, load_key
from .encrypted_backup import backup_key_path, read_key, seal, open_backup
from .commissioning import inspect_sqlite

SCHEMA='diavifin.backup-job.rc303.v1'
RUN=re.compile(r'\d{8}T\d{6}\.\d{6}Z-[0-9a-f]{24}')


def utc():
    return datetime.now(timezone.utc)


def private_dir(path):
    p=Path(path)
    if not p.is_absolute() or p.is_symlink():
        raise ValueError('Absolute, nonlinked private directory required')
    p=p.resolve(strict=True)
    if not p.is_dir():
        raise ValueError('Private directory required')
    if hasattr(os, 'geteuid') and (p.stat().st_uid != os.geteuid() or p.stat().st_mode & 0o077):
        raise ValueError('Directory must be owned by operator and private (0700)')
    return p


def outside(p,d):
    return p!=d and d not in p.parents


def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def fsync_dir(p):
    if hasattr(os, 'O_DIRECTORY'):
        fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|getattr(os,'O_NOFOLLOW',0))
        try:os.fsync(fd)
        finally:os.close(fd)


@contextmanager
def exclusive(repo):
    fd=os.open(repo/'.rc303.lock',os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        else:
            msvcrt.locking(fd,msvcrt.LK_NBLCK,1)
        yield
    finally:os.close(fd)


def validate_paths(repo,scratch,source=None):
    repo,scratch=private_dir(repo),private_dir(scratch)
    if not outside(repo,scratch) or not outside(scratch,repo):raise ValueError('Separate directory trees required')
    for key in (key_path(),backup_key_path()):
        if not key.is_absolute() or key.is_symlink() or not key.is_file():raise ValueError('Explicit independent key files required')
        if not all(outside(key.resolve(),d) for d in (repo,scratch)):raise ValueError('Keys must be stored outside backup and scratch')
    load_key();read_key()
    if source is not None:
        p=Path(source)
        if not p.is_absolute() or p.is_symlink() or not p.is_file():raise ValueError('Explicit SQLite file required')
        source=p.resolve(strict=True)
        if not all(outside(source,d) for d in (repo,scratch)):raise ValueError('Source must be separate')
        with source.open('rb') as f:
            if f.read(16)!=b'SQLite format 3\x00':raise ValueError('Not a SQLite database')
    return repo,scratch,source


def create(source,repo,scratch):
    """Use SQLite online backup API, then authenticate and restore a disposable copy.
    Publication is atomic within the repository; source is never restored over.
    A successful report is not a measurement of production RPO/RTO.
    """
    repo,scratch,source=validate_paths(repo,scratch,source)
    with exclusive(repo):
        started=utc();start=time.monotonic();run_id=started.strftime('%Y%m%dT%H%M%S.%fZ')+'-'+secrets.token_hex(12)
        with tempfile.TemporaryDirectory(prefix='.rc303-',dir=repo) as stage_name, tempfile.TemporaryDirectory(prefix='rc303-',dir=scratch) as work_name:
            stage,work=Path(stage_name),Path(work_name)
            encrypted=stage/'snapshot.dfb';candidate=work/'candidate.sqlite3'
            t=time.monotonic();written=seal(source,encrypted,scratch=work);backup_ms=round((time.monotonic()-t)*1000,1)
            t=time.monotonic();restored=open_backup(encrypted,candidate,scratch=work);inspected=inspect_sqlite(candidate)
            with closing(sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True)) as db:
                if db.execute('SELECT count(*) FROM pilot_sessions').fetchone()[0]:raise ValueError('Restored sessions not revoked')
            if any(written.get(k)!=v or restored.get(k)!=v for k,v in inspected['integrity'].items()):raise ValueError('Verified backup and restored counts differ')
            restore_ms=round((time.monotonic()-t)*1000,1)
            report={'schema':SCHEMA,'run_id':run_id,'started_utc':started.isoformat(),'verified_utc':utc().isoformat(),
                'sha256':digest(encrypted),'bytes':encrypted.stat().st_size,'backup_ms':backup_ms,'restore_and_verify_ms':restore_ms,
                'tables_checked':inspected['schema']['tables_checked'],'integrity':inspected['integrity'],'revoked_sessions':restored['revoked_sessions'],
                'elapsed_ms':round((time.monotonic()-start)*1000,1),'restoration_verified':True,'production_authorized':False}
            fd=os.open(stage/'receipt.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w',encoding='utf-8') as f:
                json.dump(report,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
            fsync_dir(stage)
            final=repo/run_id
            if final.exists():raise FileExistsError('Run ID collision')
            # Linux rename, one writer under lock. Private owned repository assumed.
            stage.rename(final);fsync_dir(repo)
            return report


def read_receipt(run):
    if not RUN.fullmatch(run.name) or run.is_symlink() or not run.is_dir():raise ValueError('Invalid backup directory')
    if set(x.name for x in run.iterdir())!={'snapshot.dfb','receipt.json'}:raise ValueError('Unexpected backup assets')
    for p in (run/'receipt.json',run/'snapshot.dfb'):
        if p.is_symlink() or not p.is_file() or (hasattr(os,'geteuid') and p.stat().st_mode&0o077):raise ValueError('Invalid backup asset')
    r=json.loads((run/'receipt.json').read_text(encoding='utf-8'))
    if r.get('schema')!=SCHEMA or r.get('run_id')!=run.name or r.get('restoration_verified') is not True or r.get('production_authorized') is not False:raise ValueError('Invalid receipt')
    p=run/'snapshot.dfb'
    if p.stat().st_size!=r['bytes'] or digest(p)!=r['sha256']:raise ValueError('Backup hash mismatch')
    start,end=map(datetime.fromisoformat,[r['started_utc'],r['verified_utc']])
    if start.tzinfo is None or end.tzinfo is None or start>end or end>utc():raise ValueError('Invalid backup dates')
    return r


def status(repo,max_age_hours):
    if not 0<max_age_hours<=24*365:raise ValueError('Invalid freshness threshold')
    repo=private_dir(repo)
    with exclusive(repo):
        runs=sorted((p for p in repo.iterdir() if RUN.fullmatch(p.name)),key=lambda p:p.name,reverse=True)
        base={'schema':SCHEMA,'scope':'local_backup_receipt_and_hash_check_only','production_authorized':False,'max_age_hours':max_age_hours,'runs':len(runs),'staging_directories':sum(p.name.startswith('.rc303-') and p.is_dir() for p in repo.iterdir())}
        if not runs:return {**base,'healthy':False,'state':'missing'}
        try:r=read_receipt(runs[0]);age=(utc()-datetime.fromisoformat(r['started_utc'])).total_seconds()/3600
        except (ValueError,OSError,KeyError,TypeError):return {**base,'healthy':False,'state':'invalid_latest'}
        return {**base,'healthy':age<=max_age_hours,'state':'fresh' if age<=max_age_hours else 'stale','run_id':r['run_id'],'age_hours':round(age,6),'sha256_verified':True}


def reverify(repo,scratch,run_id):
    repo,scratch,_=validate_paths(repo,scratch)
    if not RUN.fullmatch(run_id):raise ValueError('Invalid run ID')
    with exclusive(repo):
        r=read_receipt(repo/run_id)
        with tempfile.TemporaryDirectory(prefix='rc303-reverify-',dir=scratch) as td:
            work=Path(td);dest=work/'candidate.sqlite3';t=time.monotonic()
            restored=open_backup(repo/run_id/'snapshot.dfb',dest,scratch=work)
            checked=inspect_sqlite(dest)
            with closing(sqlite3.connect(dest.as_uri()+'?mode=ro',uri=True)) as db:
                if db.execute('SELECT count(*) FROM pilot_sessions').fetchone()[0]:raise ValueError('Restored sessions not revoked')
            if checked['integrity']!=r['integrity'] or restored['revoked_sessions']!=r['revoked_sessions'] or checked['schema']['tables_checked']!=r['tables_checked']:raise ValueError('Receipt and restore differ')
            return {'schema':SCHEMA,'run_id':run_id,'restoration_verified':True,'restore_and_verify_ms':round((time.monotonic()-t)*1000,1),'production_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='cmd',required=True)
    for cmd in ('create','status','reverify'):
        a=sub.add_parser(cmd);a.add_argument('--repository',type=Path,required=True)
        if cmd!='status':
            a.add_argument('--scratch',type=Path,required=True);a.add_argument('--recipe-only',action='store_true',required=True,help='Operator acknowledges isolated recipe and encrypted scratch volume')
        if cmd=='create':a.add_argument('--source',type=Path,required=True)
        if cmd=='status':a.add_argument('--max-age-hours',type=float,required=True)
        if cmd=='reverify':a.add_argument('--run-id',required=True)
    a=p.parse_args()
    try:
        r=create(a.source,a.repository,a.scratch) if a.cmd=='create' else status(a.repository,a.max_age_hours) if a.cmd=='status' else reverify(a.repository,a.scratch,a.run_id)
        print(json.dumps(r,indent=2));return 0 if r.get('healthy',True) else 1
    except Exception as e:
        print(json.dumps({'success':False,'error_type':type(e).__name__,'production_authorized':False}));return 1

if __name__=='__main__':raise SystemExit(main())

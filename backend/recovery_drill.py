"""RC20: offline SQLite recovery exercise on an existing synthetic database.
The operator must stop the server and use a restricted encrypted scratch volume.
This is NOT a production backup or a PostgreSQL recovery test.
"""
import argparse,hashlib,json,os,sqlite3,tempfile,time
from pathlib import Path
from contextlib import closing
from .commissioning import inspect_sqlite
from .encrypted_backup import seal,open_backup


def file_hash(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def fingerprint(path):
    # A WAL/journal may contain data absent from the main DB. For this offline
    # drill require no nonempty sidecar; never checkpoint or change the source.
    for suffix in ('-wal','-journal'):
        s=Path(str(path)+suffix)
        if s.exists() and s.stat().st_size:raise ValueError('Stop server and checkpoint the synthetic database first')
    return file_hash(path)


def drill(source,scratch):
    src=Path(source).resolve(strict=True);scratch=Path(scratch).resolve(strict=True)
    if not src.is_file() or not scratch.is_dir():raise ValueError('Existing source and scratch directory required')
    if os.name=='posix' and scratch.stat().st_mode&0o077:raise ValueError('Scratch directory must be private (0700)')
    before=fingerprint(src);initial=inspect_sqlite(src);t0=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='diavifin-drill-',dir=scratch) as td:
        # seal/open_backup use tempfile internally. Keep their staging on the
        # SAME restricted scratch volume; reset tempfile.tempdir even on failure.
        previous=tempfile.tempdir;tempfile.tempdir=td
        try:
            dest=Path(td)/'backup.dfb';candidate=Path(td)/'restored.sqlite3'
            t=time.monotonic();seal(src,dest);backup_ms=round((time.monotonic()-t)*1000,1)
            t=time.monotonic();result=open_backup(dest,candidate);restored=inspect_sqlite(candidate);restore_ms=round((time.monotonic()-t)*1000,1)
            with closing(sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True)) as c:
                sessions=c.execute('SELECT count(*) FROM pilot_sessions').fetchone()[0]
            if sessions or initial!=restored:raise ValueError('Restored candidate differs or contains live sessions')
            report={'scope':'offline_synthetic_sqlite_drill','backup_bytes':dest.stat().st_size,'backup_ms':backup_ms,'restore_and_verify_ms':restore_ms,'revoked_sessions':result['revoked_sessions'],'tables_checked':restored['schema']['tables_checked'],'integrity_verified':True,'production_authorized':False}
        finally:tempfile.tempdir=previous
    if fingerprint(src)!=before:raise ValueError('Source changed during drill; result invalid')
    report.update(source_unchanged=True,temporary_candidate_removed=True,elapsed_ms=round((time.monotonic()-t0)*1000,1))
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',required=True,type=Path);p.add_argument('--scratch',required=True,type=Path);p.add_argument('--synthetic-offline',action='store_true');a=p.parse_args()
    if not a.synthetic_offline:p.error('Explicit synthetic offline acknowledgement required')
    try:print(json.dumps(drill(a.source,a.scratch),indent=2));return 0
    except Exception as e:print(json.dumps({'success':False,'error_type':type(e).__name__,'production_authorized':False}));return 1
if __name__=='__main__':raise SystemExit(main())

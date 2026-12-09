"""Native PostgreSQL normalized recipe backup; encrypted custom-format dump.
Never connects to a production-named DB. No owner/ACL restore or automatic cutover.
"""
import argparse, hashlib, json, os, secrets, shutil, subprocess, tempfile
from pathlib import Path
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from backend.encrypted_backup import read_key
from backend.backup_job import private_dir, validate_paths, digest, fsync_dir
from backend.pg_recipe_url import recipe_url
from backend.cloud_config import load_project_env

MAGIC = b'DIAVIFIN-PGDUMP-RC065\x00'
CHUNK = 1024 * 1024


def private_file(p):
    p = Path(p)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():
        raise ValueError('Private regular file required (0600).')
    if hasattr(os, 'geteuid') and (p.stat().st_mode & 0o077 or p.stat().st_uid != os.geteuid()):
        raise ValueError('Private regular file required (0600).')
    private_dir(p.parent)
    return p


def output_path(p):
    p = Path(p)
    if not p.is_absolute() or p.exists() or p.is_symlink():
        raise ValueError('New absolute destination required.')
    return private_dir(p.parent) / p.name


def _write(p):
    return os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600), 'wb')


def encrypt_dump(src, dst, key):
    with src.open('rb') as f:
        if f.read(5) != b'PGDMP':
            raise ValueError('Not a custom-format PostgreSQL dump.')
    header = MAGIC + secrets.token_bytes(12)
    cipher = Cipher(algorithms.AES(key), modes.GCM(header[-12:])).encryptor()
    cipher.authenticate_additional_data(header)
    out = _write(dst)  # Exclusive creation: never clean up a destination we did not create.
    try:
        with out, src.open('rb') as f:
            out.write(header)
            for chunk in iter(lambda: f.read(CHUNK), b''):
                out.write(cipher.update(chunk))
            out.write(cipher.finalize()); out.write(cipher.tag)
            out.flush(); os.fsync(out.fileno())
    except BaseException:
        dst.unlink(missing_ok=True); raise


def decrypt_dump(src, dst, key):
    # Never publish plaintext at an operator-visible path; caller uses private scratch.
    with src.open('rb') as f:
        header = f.read(len(MAGIC)+12)
        if len(header) != len(MAGIC)+12 or not header.startswith(MAGIC):
            raise ValueError('Invalid encrypted dump.')
        remaining = f.seek(0, 2)-len(header)-16
        if remaining < 5: raise ValueError('Truncated dump.')
        f.seek(-16, 2); tag = f.read(16); f.seek(len(header))
        cipher = Cipher(algorithms.AES(key), modes.GCM(header[-12:], tag)).decryptor()
        cipher.authenticate_additional_data(header)
        out = _write(dst)  # On FileExistsError, preserve the pre-existing file.
        try:
            with out:
                while remaining:
                    b = f.read(min(CHUNK, remaining))
                    if not b: raise ValueError('Truncated dump.')
                    remaining -= len(b); out.write(cipher.update(b))
                out.write(cipher.finalize()); out.flush(); os.fsync(out.fileno())
            with dst.open('rb') as check:
                if check.read(5) != b'PGDMP': raise ValueError('Invalid plaintext format.')
        except BaseException:
            dst.unlink(missing_ok=True); raise


def url_for(value, target=False):
    u = recipe_url(value)
    prefix = 'diavifin_test_restore_' if target else 'diavifin_test_normalized_'
    if not u.database.startswith(prefix) or len(u.database) == len(prefix):
        raise ValueError('Explicit normalized source or distinct restoration recipe DB required.')
    if '-pooler' in u.host.lower(): raise ValueError('Direct PostgreSQL connection required.')
    return u


def pg_env(u, work, readonly):
    # Do not inherit libpq service, options, password or host overrides.
    e = {k:v for k,v in os.environ.items() if not k.startswith('PG')}
    def esc(v):
        v = str(v)
        if '\n' in v or '\r' in v or '\x00' in v: raise ValueError('Invalid libpq credential.')
        return v.replace('\\', '\\\\').replace(':', '\\:')
    p = work / ('source.pgpass' if readonly else 'target.pgpass')
    fields = (u.host, u.port or 5432, u.database, u.username, u.password)
    with _write(p) as f: f.write((':'.join(map(esc, fields))+'\n').encode())
    e.update(PGHOST=u.host, PGPORT=str(u.port or 5432), PGDATABASE=u.database, PGUSER=u.username,
             PGPASSFILE=str(p), PGSSLMODE=u.query.get('sslmode','require'), PGCONNECT_TIMEOUT='10',
             PGOPTIONS='-c default_transaction_read_only=on' if readonly else '')
    for k in ('sslrootcert','channel_binding'):
        if k in u.query: e['PG'+k.upper()] = u.query[k]
    return e


def run(args, env=None):
    if not shutil.which(args[0]): raise ValueError('Required PostgreSQL client not installed.')
    result = subprocess.run(args, env=env, capture_output=True, timeout=3600, check=False)
    if result.returncode: raise ValueError('PostgreSQL client failed; consult authorized DBA in private.')
    return result.stdout


def inspect_db(u, env, empty=False):
    q = """SELECT current_database(),current_setting('server_version_num'),current_setting('server_encoding'),
        (SELECT count(*) FROM pg_namespace WHERE nspname NOT IN ('public','information_schema','pg_catalog') AND nspname !~ '^pg_'),
        (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'),
        (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public'),
        (SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='public'),
        (SELECT count(*) FROM pg_extension WHERE extname<>'plpgsql'),
        CASE WHEN to_regclass('public.pilot_sessions') IS NULL THEN 0 ELSE 1 END,
        CASE WHEN to_regclass('core.company') IS NULL THEN 0 ELSE 1 END"""
    v = run(['psql','-X','-A','-t','-F','|','-v','ON_ERROR_STOP=1','--no-password','-c',q],env).decode().strip().split('|')
    if len(v)!=10 or v[0]!=u.database or int(v[1])<140000 or v[2]!='UTF8' or v[8]!='0': raise ValueError('Unexpected database identity or pilot database.')
    if empty and any(int(x) for x in v[3:]): raise ValueError('Restore target is not empty.')
    if not empty and v[9]!='1': raise ValueError('Normalized source model missing.')
    return {'database_verified':True,'server_version_num':int(v[1]),'non_system_schemas':int(v[3])}


def verify_dump(archive, scratch):
    with tempfile.TemporaryDirectory(prefix='pg-check-',dir=scratch) as td:
        dump=Path(td)/'data.dump'; decrypt_dump(archive,dump,read_key())
        run(['pg_restore','--list',str(dump)])
        return {'authenticated':True,'toc_readable':True,'physical_restore_verified':False}


def create(archive, scratch, source):
    archive=output_path(archive)
    if archive.suffix!='.pgdfb': raise ValueError('Expected .pgdfb destination.')
    _,scratch,_=validate_paths(archive.parent,scratch)
    u=url_for(source)
    with tempfile.TemporaryDirectory(prefix='pg-backup-',dir=scratch) as td, tempfile.TemporaryDirectory(prefix='.pg-stage-',dir=archive.parent) as sd:
        work=Path(td); dump=work/'native.dump'; sealed=Path(sd)/'sealed.pgdfb'; recovered=work/'recovered.dump'
        env=pg_env(u,work,True); info=inspect_db(u,env)
        run(['pg_dump','--format=custom','--no-password','--file',str(dump)],env)
        run(['pg_restore','--list',str(dump)])
        encrypt_dump(dump,sealed,read_key()); decrypt_dump(sealed,recovered,read_key())
        if digest(dump)!=digest(recovered): raise ValueError('Dump readback mismatch.')
        os.link(sealed,archive);fsync_dir(archive.parent)
    return {**info,'status':'encrypted_native_dump_verified','sha256':digest(archive),'bytes':archive.stat().st_size,'physical_restore_verified':False,'production_authorized':False}


def restore(archive,scratch,target):
    archive=private_file(archive);_,scratch,_=validate_paths(archive.parent,scratch)
    u=url_for(target,True)
    with tempfile.TemporaryDirectory(prefix='pg-restore-',dir=scratch) as td:
        work=Path(td); dump=work/'native.dump'; decrypt_dump(archive,dump,read_key()); run(['pg_restore','--list',str(dump)])
        env=pg_env(u,work,False);inspect_db(u,env,empty=True)
        # No --clean, --create, or owner/ACL replay. Requires an exclusively reserved isolated target.
        run(['pg_restore','--dbname',u.database,'--no-password','--single-transaction','--exit-on-error','--no-owner','--no-acl','--no-tablespaces',str(dump)],env)
        info=inspect_db(u,env)
    return {**info,'status':'native_restore_completed','native_restore_completed':True,'physical_restore_verified':False,'business_reconciliation_verified':False,'roles_acl_verified':False,'production_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['create','verify','restore']);p.add_argument('--archive',type=Path,required=True);p.add_argument('--scratch',type=Path,required=True);p.add_argument('--recipe-only',action='store_true',required=True)
    a=p.parse_args()
    try:
        load_project_env()
        if a.action=='create': r=create(a.archive,a.scratch,os.getenv('DIAVIFIN_RC065_PG_SOURCE_URL',''))
        elif a.action=='restore': r=restore(a.archive,a.scratch,os.getenv('DIAVIFIN_RC065_PG_RESTORE_URL',''))
        else:
            archive=private_file(a.archive);_,scratch,_=validate_paths(archive.parent,a.scratch);r=verify_dump(archive,scratch)
        print(json.dumps({**r,'production_authorized':False},indent=2));return 0
    except Exception as exc:
        print(json.dumps({'status':'failed','error_type':type(exc).__name__,'production_authorized':False}));return 1

if __name__=='__main__':raise SystemExit(main())

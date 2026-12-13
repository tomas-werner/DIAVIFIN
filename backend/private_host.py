"""RC13 private Linux host for synthetic SQLite, reached through SSH forwarding.
No dotenv load, public listener, automatic provisioning or production approval.
"""
import argparse
import json
import os
from pathlib import Path
import stat
import re
import sys
from .release import RELEASE
from .cloud6_host import serve, tls_health


def private_path(value, *, directory=False):
    p=Path(value)
    if not p.is_absolute() or p.resolve(strict=True)!=p or p.is_symlink():
        raise ValueError('Absolute canonical private path required')
    st=p.stat()
    if st.st_uid!=os.geteuid() or st.st_mode & 0o077 or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)):
        raise ValueError('Private owned path required')
    if not directory and st.st_nlink!=1:
        raise ValueError('Hardlinked private file refused')
    return p


def profile(env):
    from .cloud_config import database_url
    from sqlalchemy.engine import make_url
    from .db_runtime import runtime_limits
    from .project_config import public_label
    required={'DIAVIFIN_DEPLOYMENT_MODE':'tls-pilot','DIAVIFIN_SYNTHETIC_PILOT':'1',
              'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_REQUIRE_MFA':'1','DIAVIFIN_REQUIRE_READ_POLICY':'1',
              'DIAVIFIN_REQUIRE_WRITE_POLICY':'1','DIAVIFIN_CLOUD_MIRROR':'0'}
    if any(env.get(k)!=v for k,v in required.items()):raise ValueError('Restricted native recipe profile required')
    for flag in ('DIAVIFIN_HOSTED_NEON_RECIPE','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST','DIAVIFIN_ENABLE_NORMALIZED_RECIPE','DIAVIFIN_ENABLE_LEDGER_PROJECTION'):
        if env.get(flag,'0')!='0':raise ValueError('SQL projection disabled in private recipe')
    for name in ('DATABASE_URL','DIAVIFIN_INTERNAL_PROXY_TOKEN','DIAVIFIN_NORMALIZED_DATABASE_URL',
                 'DIAVIFIN_RESTORE_DATABASE_URL','DIAVIFIN_CLOUD4_DATABASE_URL','DIAVIFIN_MIGRATION_TARGET_URL',
                 'DIAVIFIN_LEDGER_WRITER_URL','DIAVIFIN_UNIFIED_READER_URL','DIAVIFIN_NORMALIZED_READER_CONFIG',
                 'DIAVIFIN_LEDGER_READER_CONFIG','CLOUDINARY_URL','CLOUDINARY_CLOUD_NAME','CLOUDINARY_API_KEY','CLOUDINARY_API_SECRET'):
        if env.get(name):raise ValueError('Unrelated cloud configuration refused')
    def port(value):
        if not re.fullmatch(r'[1-9][0-9]{3,4}',value or '') or not 1024<=int(value)<=65535:
            raise ValueError('Invalid private listener port')
        return int(value)
    api_port=port(env.get('DIAVIFIN_PORT'))
    origin=re.fullmatch(r'https://localhost:([0-9]{4,5})',env.get('DIAVIFIN_PILOT_ORIGIN',''))
    if not origin:raise ValueError('Only exact localhost HTTPS authority allowed')
    tls_port=port(origin.group(1))
    if api_port==tls_port:raise ValueError('Separate ports required')
    public_label(env);runtime_limits(env)
    data=private_path(env.get('DIAVIFIN_PRIVATE_DATA_DIR',''),directory=True)
    keys=private_path(env.get('DIAVIFIN_PRIVATE_KEY_DIR',''),directory=True)
    tls=private_path(env.get('DIAVIFIN_PRIVATE_TLS_DIR',''),directory=True)
    if any(a==b or a in b.parents or b in a.parents for a,b in ((data,keys),(data,tls),(keys,tls))):
        raise ValueError('Separate private directory trees required')
    url=make_url(database_url(env) or 'sqlite://')
    db=private_path(data/'recipe.sqlite3')
    if url.drivername!='sqlite' or url.host or url.query or url.database!=str(db):raise ValueError('Existing dedicated recipe database required')
    archive=private_path(keys/'archive.key');backup=private_path(keys/'backup.key')
    if env.get('DIAVIFIN_ARCHIVE_KEY_FILE')!=str(archive) or env.get('DIAVIFIN_BACKUP_KEY_FILE')!=str(backup):raise ValueError('Explicit key paths required')
    if archive.stat().st_size!=32 or backup.stat().st_size!=32 or archive.read_bytes()==backup.read_bytes():raise ValueError('Independent 32-byte keys required')
    return {'api_port':api_port,'tls_port':tls_port,'cert':str(private_path(tls/'server.pem')), 'key':str(private_path(tls/'server.key')), 'ca':str(private_path(tls/'ca.pem'))}


def main():
    p=argparse.ArgumentParser(description=__doc__);g=p.add_mutually_exclusive_group();g.add_argument('--check',action='store_true');g.add_argument('--health',action='store_true');a=p.parse_args()
    try:
        paths=profile(os.environ)
        if a.health:
            ok=tls_health(port=paths['tls_port'],ca=paths['ca'])
        elif a.check:
            from .commissioning import assess
            ok=assess(require_configured=True)['tls_recipe_precheck_passed']
        else:
            return serve(bind='127.0.0.1',**paths)
        print(json.dumps({'release':RELEASE,'scope':'private_synthetic_sqlite','check':'https_health' if a.health else 'commissioning','passed':bool(ok),'production_authorized':False}))
        return 0 if ok else 1
    except Exception as exc:
        print(json.dumps({'release':RELEASE,'scope':'private_synthetic_sqlite','passed':False,'error_type':type(exc).__name__,'production_authorized':False}),file=sys.stderr)
        return 1

if __name__=='__main__':raise SystemExit(main())

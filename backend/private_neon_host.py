"""Private Neon HTTPS recipe, portable across Linux hosts; never production."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
from .private_host import private_path
from .cloud6_host import serve, tls_health
from .release import RELEASE

REQUIRED={'DIAVIFIN_DEPLOYMENT_MODE':'tls-pilot','DIAVIFIN_SYNTHETIC_PILOT':'1',
          'DIAVIFIN_HOSTED_NEON_RECIPE':'1','DIAVIFIN_DB_MODE':'postgresql',
          'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_REQUIRE_MFA':'1',
          'DIAVIFIN_REQUIRE_READ_POLICY':'1','DIAVIFIN_REQUIRE_WRITE_POLICY':'1',
          'DIAVIFIN_PUBLIC_ENV_LABEL':'recette'}
LOOPBACK={'localhost','127.0.0.1','::1'}


def profile(env, *, allow_child_proxy=False):
    """No dotenv, provisioning, host choice, database writes or production DSN."""
    from .cloud_config import database_url
    from .pg_recipe_url import recipe_url
    from .db_runtime import runtime_limits
    from .cloudinary_storage import config
    if any(env.get(k)!=v for k,v in REQUIRED.items()):
        raise ValueError('Explicit private synthetic Neon profile required')
    if env.get('DIAVIFIN_ENABLE_NORMALIZED_RECIPE','0')!='0' or env.get('DIAVIFIN_ENABLE_LEDGER_PROJECTION','0')!='0':
        raise ValueError('Separate projections not enabled in hosted recipe')
    for name in ('DATABASE_URL','DIAVIFIN_NORMALIZED_DATABASE_URL',
                 'DIAVIFIN_RESTORE_DATABASE_URL','DIAVIFIN_CLOUD4_DATABASE_URL',
                 'DIAVIFIN_MIGRATION_TARGET_URL','DIAVIFIN_LEDGER_WRITER_URL',
                 'DIAVIFIN_UNIFIED_READER_URL','DIAVIFIN_NORMALIZED_READER_CONFIG',
                 'DIAVIFIN_LEDGER_READER_CONFIG'):
        if env.get(name):raise ValueError('Unrelated SQL connection refused')
    token=env.get('DIAVIFIN_INTERNAL_PROXY_TOKEN','')
    if token and (not allow_child_proxy or not re.fullmatch(r'[0-9a-f]{64}',token)):
        raise ValueError('Supervisor must generate its own proxy token')
    u=recipe_url(database_url(env))
    if u.host in LOOPBACK or '-pooler' in u.host.lower() or u.query.get('sslmode')!='verify-full' or u.query.get('channel_binding')!='require':
        raise ValueError('Remote direct PostgreSQL with verified TLS and channel binding required')
    runtime_limits(env)
    def port(value):
        if not re.fullmatch(r'[1-9][0-9]{3,4}',value or '') or not 1024<=int(value)<=65535:
            raise ValueError('Invalid private listener port')
        return int(value)
    api_port=port(env.get('DIAVIFIN_PORT'))
    origin=re.fullmatch(r'https://localhost:([0-9]{4,5})',env.get('DIAVIFIN_PILOT_ORIGIN',''))
    if not origin:raise ValueError('Private localhost HTTPS only')
    tls_port=port(origin.group(1))
    if origin.group(1)!=str(tls_port) or api_port==tls_port:raise ValueError('Separate canonical ports required')
    data=private_path(env.get('DIAVIFIN_PRIVATE_DATA_DIR',''),directory=True)
    keys=private_path(env.get('DIAVIFIN_PRIVATE_KEY_DIR',''),directory=True)
    tls=private_path(env.get('DIAVIFIN_PRIVATE_TLS_DIR',''),directory=True)
    scratch=private_path(env.get('TMPDIR',''),directory=True)
    dirs=(data,keys,tls,scratch)
    if any(a==b or a in b.parents or b in a.parents for i,a in enumerate(dirs) for b in dirs[i+1:]):
        raise ValueError('Separate private directory trees required')
    archive=private_path(keys/'archive.key')
    backup=private_path(keys/'backup.key')
    if env.get('DIAVIFIN_ARCHIVE_KEY_FILE')!=str(archive) or env.get('DIAVIFIN_BACKUP_KEY_FILE')!=str(backup):
        raise ValueError('Explicit existing key paths required')
    if archive.stat().st_size!=32 or backup.stat().st_size!=32 or archive.read_bytes()==backup.read_bytes():
        raise ValueError('Independent existing keys required')
    mirror=config(env)
    if mirror and not mirror[0].startswith('diavifin-recipe-'):
        raise ValueError('Dedicated recipe Cloudinary namespace required')
    return {'api_port':api_port,'tls_port':tls_port,
            'cert':str(private_path(tls/'server.pem')),
            'key':str(private_path(tls/'server.key')),
            'ca':str(private_path(tls/'ca.pem'))}


def assess_hosted():
    """Only read-only physical checks; no account creation, upload or repair."""
    from .cloud_config import database_url
    from .cloudinary_storage import config, CloudinaryMirror
    from .db_runtime import runtime_limits
    from .preflight import check
    from .schema_guard import verify_existing_remote_pilot
    from .commissioning import coverage
    from .collaboration import meta
    from sqlalchemy import create_engine, text
    engine=None
    checks={}
    counts=None
    error=None
    try:
        profile(os.environ,allow_child_proxy=True)
        checks['explicit_profile']=True
        d=check()
        checks.update(runtime=bool(d['runtime_ready']),
                      ocr=bool(d['ocr_french_english_ready']),
                      archive_key=bool(d['archive_key_available']),
                      backup_key=bool(d['independent_backup_key_available']))
        url=database_url()
        engine=create_engine(url,**runtime_limits().engine_options(url))
        with engine.connect().execution_options(isolation_level='REPEATABLE READ') as conn:
            with conn.begin():
                verify_existing_remote_pilot(conn,url,meta)
                checks['verified_remote_schema_role_tls']=True
                checks['read_only']=conn.execute(text("SELECT current_setting('transaction_read_only')")).scalar_one()=='on'
                if not checks['read_only']:raise RuntimeError('Read-only commissioning required')
                counts=coverage(conn)
                checks.update(accounts_configured=counts['active_admins']>0 and counts['workspaces']>0,
                              all_active_mfa=counts['active_accounts']>0 and counts['active_without_mfa']==0,
                              explicit_reads=counts['active_memberships']>0 and counts['missing_read_policies']==0,
                              explicit_writes=counts['missing_write_policies']==0,
                              independent_review=counts['workspaces']>0 and counts['workspaces_without_distinct_review_candidate']==0)
        mirror=config()
        if mirror:checks['mirror_ping']=CloudinaryMirror(mirror).ping() is True
    except Exception as exc:
        error=type(exc).__name__
    finally:
        if engine is not None:engine.dispose()
    return {'release':RELEASE,'scope':'private_synthetic_neon','checks':checks,'coverage':counts,
            'inspection_error_type':error,'tls_recipe_precheck_passed':error is None and bool(checks) and all(checks.values()),
            'production_authorized':False,'normalized_migration_validated':False,'cloudinary_restore_verified':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group()
    g.add_argument('--check',action='store_true')
    g.add_argument('--health',action='store_true')
    a=p.parse_args()
    try:
        paths=profile(os.environ)
        if a.check:
            report=assess_hosted()
            print(json.dumps(report,indent=2))
            return int(not report['tls_recipe_precheck_passed'])
        if a.health:
            passed=tls_health(port=paths['tls_port'],ca=paths['ca'])
            print(json.dumps({'scope':'private_synthetic_neon','https_health':bool(passed),'production_authorized':False}))
            return int(not passed)
        # Reuse the authenticated proxy supervisor and the same commissioning
        # check in the API lifespan. Both listeners remain on loopback.
        return serve(bind='127.0.0.1',**paths)
    except Exception as exc:
        print(json.dumps({'scope':'private_synthetic_neon','error_type':type(exc).__name__,
                          'production_authorized':False}),file=sys.stderr)
        return 1


if __name__=='__main__':raise SystemExit(main())

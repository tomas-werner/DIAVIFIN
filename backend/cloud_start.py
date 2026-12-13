"""Explicit .env-aware local recipe launcher. No public bind or production grant."""
import argparse
import json
import os
import sys
from .cloud_config import load_project_env, ROOT, ConfigError
from .project_config import configuration_report, validate_runtime
from .release import RELEASE


def inspect_pilot_target(conn):
    """Metadata-only diagnostic, aligned with the PostgreSQL bootstrap guard.

    An empty public schema alone is not an empty database. A normalized or
    authentication database must never appear eligible for pilot bootstrap.
    """
    from sqlalchemy import inspect, text
    if conn.dialect.name!='postgresql':raise ValueError('PostgreSQL target required')
    if conn.execute(text('SELECT current_schema()')).scalar_one()!='public':
        return 'incompatible','unexpected_search_path'
    inspector=inspect(conn)
    if any(not x.startswith('pg_') for x in set(inspector.get_schema_names())-{'public','information_schema'}):
        return 'incompatible','separate_non_pilot_schemas'
    present=set(inspector.get_table_names(schema='public'))
    if not present:
        objects=conn.execute(text("SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'")).scalar_one()
        return ('incompatible','nonempty_public_schema') if objects else ('empty','empty_pilot_candidate')
    from .pilot_transfer import exact_schema
    from .collaboration import meta
    from .schema_guard import reject_legacy_group_history
    try:
        reject_legacy_group_history(conn,meta,present)
    except RuntimeError:
        return 'incompatible','group_budget_candidate_requires_explicit_verification'
    try:exact_schema(conn)
    except (ValueError,RuntimeError):return 'incompatible','pilot_schema_mismatch'
    return 'compatible','pilot_schema_verified'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group()
    group.add_argument('--check',action='store_true',help='Configuration and read-only SQL diagnostic; no bootstrap')
    group.add_argument('--config-only',action='store_true',help='Offline configuration diagnostic; no network or bootstrap')
    a=p.parse_args()
    os.chdir(ROOT)
    try:
        loaded=load_project_env()
        from .cloudinary_storage import MirrorError, CloudinaryMirror
        from sqlalchemy import create_engine, text
        from sqlalchemy.engine import make_url
        import importlib.util
        port,url,cfg=validate_runtime()
        if a.config_only:
            print(json.dumps(configuration_report(dotenv_loaded=loaded),indent=2))
            return 0
        pg=bool(url and make_url(url).get_backend_name()=='postgresql')
        if pg and importlib.util.find_spec('psycopg') is None:
            raise ConfigError('Driver psycopg absent : installer backend/requirements-cloud.txt.')
        if cfg and importlib.util.find_spec('cloudinary') is None:
            raise ConfigError('SDK Cloudinary absent : installer backend/requirements-cloud.txt.')
        result={'release':RELEASE,'database':'postgresql' if pg else 'sqlite','postgresql_connected':False,'cloudinary_configured':bool(cfg),'cloudinary_connected':None,'postgresql_pilot_schema':'not_checked','postgresql_target_layout':'not_checked','postgresql_read_only_check':False,'cloudinary_upload_verified':False,'production_authorized':False}
        if pg:
            eng=create_engine(url,hide_parameters=True,connect_args={'connect_timeout':5})
            try:
                with eng.connect() as conn:
                    remote=make_url(url).host not in {'127.0.0.1','::1','localhost'}
                    if a.check and remote:
                        from .pilot_transfer import meta
                        from .schema_guard import verify_existing_remote_pilot
                        verify_existing_remote_pilot(conn,url,meta)
                        result.update(postgresql_connected=True,postgresql_pilot_schema='compatible',
                                      postgresql_target_layout='pilot_schema_verified',
                                      postgresql_read_only_check=True,postgresql_remote_tls_verified=True)
                    elif a.check:
                        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                        conn.execute(text("SET LOCAL statement_timeout = '15s'"))
                        conn.execute(text("SET LOCAL lock_timeout = '3s'"))
                        result['postgresql_read_only_check']=conn.execute(text("SELECT current_setting('transaction_read_only')")).scalar_one()=='on'
                        if not result['postgresql_read_only_check']:raise RuntimeError('Read-only diagnostic required.')
                    if not (a.check and remote):
                        db, schema, ver, encoding=conn.execute(text("SELECT current_database(),current_schema(),current_setting('server_version_num')::int,current_setting('server_encoding')")).one()
                        if db!=make_url(url).database or schema!='public' or ver<140000 or encoding!='UTF8':
                            raise RuntimeError('Recette PostgreSQL incompatible.')
                        result['postgresql_connected']=True
                        if a.check:
                            result['postgresql_pilot_schema'],result['postgresql_target_layout']=inspect_pilot_target(conn)

            finally:eng.dispose()
        if a.check:
            if cfg:
                try:
                    result['cloudinary_connected']=CloudinaryMirror(cfg).ping()
                except MirrorError:
                    result['cloudinary_connected']=False
            print(json.dumps(result,indent=2))
            return int(result['cloudinary_connected'] is False or result['postgresql_pilot_schema']=='incompatible')
        # Guarded bootstrap at startup, never a silent SQLite fallback.
        from . import collaboration as c
        from .server import app
        c.engine()
        import uvicorn
        print('DIAVIFIN '+RELEASE+' : http://127.0.0.1:'+str(port)+'/collaboration',flush=True)
        uvicorn.run(app,host='127.0.0.1',port=port,access_log=False,proxy_headers=False)
        return 0
    except Exception as exc:
        # Do not echo arbitrary exceptions or URLs. Only controlled configuration messages are safe.
        from .cloudinary_storage import MirrorError
        if isinstance(exc,(ConfigError,MirrorError)):
            print('DIAVIFIN : '+str(exc),file=sys.stderr)
            return 1
        print('DIAVIFIN : verification/echec de demarrage ('+type(exc).__name__+'). Verifier .env, URL de recette, TLS, schema et dependances.',file=sys.stderr)
        return 1

if __name__=='__main__':raise SystemExit(main())

"""Explicit .env-aware local recipe launcher. No public bind or production grant."""
import argparse
import json
import os
import sys
from .cloud_config import load_project_env, ROOT, ConfigError
from .project_config import configuration_report, validate_runtime
from .release import RELEASE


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
        from sqlalchemy import create_engine, text, inspect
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
        result={'release':RELEASE,'database':'postgresql' if pg else 'sqlite','postgresql_connected':False,'cloudinary_configured':bool(cfg),'cloudinary_connected':None,'postgresql_pilot_schema':'not_checked','cloudinary_upload_verified':False,'production_authorized':False}
        if pg:
            eng=create_engine(url,hide_parameters=True,connect_args={'connect_timeout':5})
            try:
                with eng.connect() as conn:
                    db, schema, ver, encoding=conn.execute(text("SELECT current_database(),current_schema(),current_setting('server_version_num')::int,current_setting('server_encoding')")).one()
                    if db!=make_url(url).database or schema!='public' or ver<140000 or encoding!='UTF8':
                        raise RuntimeError('Recette PostgreSQL incompatible.')
                    result['postgresql_connected']=True
                    if a.check:
                        from .pilot_transfer import exact_schema
                        present=set(inspect(conn).get_table_names(schema='public'))
                        if not present:
                            objects=conn.execute(text("SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'")).scalar_one()
                            result['postgresql_pilot_schema']='incompatible' if objects else 'empty'
                        else:
                            try:
                                exact_schema(conn)
                                result['postgresql_pilot_schema']='compatible'
                            except (ValueError,RuntimeError):
                                result['postgresql_pilot_schema']='incompatible'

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

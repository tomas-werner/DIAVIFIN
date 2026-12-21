"""Explicit local synthetic profile for the same FastAPI application.

Nothing is installed by importing this module. Never use an operator's .env,
an implicit database, a remote listener, a second store or an automatic DDL.
"""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import tempfile

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url

from .db_runtime import runtime_limits
from .pg_recipe_url import recipe_url

DATABASE='diavifin_test_rc301_group_budget_api'


def target(env):
    required={'DIAVIFIN_RECIPE_NO_DOTENV':'1','DIAVIFIN_SYNTHETIC_PILOT':'1',
              'DIAVIFIN_GROUP_BUDGET_REOPEN_RECIPE':'1','DIAVIFIN_CLOUD_MIRROR':'0'}
    if (any(env.get(k)!=v for k,v in required.items()) or env.get('DIAVIFIN_DEPLOYMENT_MODE','local')!='local'
            or any(env.get(k) for k in ('DATABASE_URL','CLOUDINARY_URL','PGHOSTADDR','PGSERVICE','PGOPTIONS',
                'DIAVIFIN_MIGRATION_TARGET_URL','DIAVIFIN_NORMALIZED_READER_CONFIG','DIAVIFIN_LEDGER_READER_CONFIG'))
            or env.get('DIAVIFIN_BUDGET_READ_PROFILE','off')!='off'
            or any(env.get(k,'0')!='0' for k in ('DIAVIFIN_ENABLE_NORMALIZED_RECIPE','DIAVIFIN_ENABLE_LEDGER_PROJECTION'))):
        raise ValueError('Explicit isolated synthetic profile required')
    url=make_url(env.get('DIAVIFIN_DATABASE_URL',''))
    if env.get('DIAVIFIN_DB_MODE')!=url.get_backend_name():
        raise ValueError('Explicit matching database mode required')
    if url.drivername=='postgresql+psycopg':
        url=recipe_url(url)
        if (env.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or url.host not in ('127.0.0.1','::1')
                or url.database!=DATABASE):
            raise ValueError('Dedicated local PostgreSQL required')
    elif url.drivername=='sqlite':
        path=Path(url.database or '')
        if (url.query or url.host or url.username or url.password or not path.is_absolute()
                or path.name!='group-budget.sqlite3' or not path.is_file() or path.resolve()!=path
                or path.stat().st_nlink!=1 or not path.is_relative_to(Path(tempfile.gettempdir()).resolve())):
            raise ValueError('Disposable SQLite candidate required')
    else:
        raise ValueError('Unsupported database')
    return url


@contextmanager
def connection_pool():
    url=target(os.environ)
    limits=runtime_limits()
    options=limits.engine_options(url)
    if url.drivername=='sqlite':
        # An absent file must never result in an empty database.
        import sqlite3
        uri=Path(url.database).as_uri()+'?mode=rw'
        options['creator']=lambda:sqlite3.connect(uri,uri=True,check_same_thread=False)
    engine=create_engine(url,**options)
    if url.drivername=='sqlite':
        @event.listens_for(engine,'connect')
        def connect(dbapi,_):
            dbapi.execute('PRAGMA foreign_keys=ON')
            dbapi.execute(f'PRAGMA busy_timeout={limits.lock_timeout_ms}')
    try:yield engine
    finally:engine.dispose()


def prepare(engine):
    """Explicit additive operation on a stopped, synthetic 19-table copy only."""
    from . import group_budget_schema as gs
    from .pilot_transfer import exact_schema, verify_contents
    from .collaboration import meta
    if engine.url!=target(os.environ):raise ValueError('Target mismatch')
    with engine.begin() as conn:
        if conn.dialect.name=='sqlite':conn.exec_driver_sql('BEGIN IMMEDIATE')
        else:conn.exec_driver_sql('SET LOCAL search_path TO public, pg_catalog')
        exact_schema(conn)
        gs.verify_receipts(conn,meta)
        verify_contents(conn)
        candidate=gs.migrate_candidate(conn)
        exact_schema(conn,metadata=candidate)
        if gs.verify_receipts(conn,candidate):raise ValueError('Unexpected existing history')


def open_candidate(engine,*,serve=False):
    from . import collaboration as c, group_budget_schema as gs, group_budget_history as gh
    from .deployment import settings
    from .server import app
    from .group_budget_history_api import make_router
    if engine.url!=target(os.environ) or settings.tls:
        raise ValueError('Unexpected recipe target')
    with c._engine_lock:
        history='/api/collab/group-budget/intercompany/history'
        if c._engine is not None or any(getattr(r,'path',None)==history for r in app.routes):
            raise ValueError('Start a fresh interpreter')
        proof=gs.verify_candidate_engine(engine,check_contents=True)
        if serve:
            app.include_router(make_router(gs.candidate_metadata().tables[gh.TABLE]))
            app.openapi_schema=None
            c._engine=engine
    return proof


def main():
    parser=argparse.ArgumentParser(description='Historique budgétaire sur copie locale fictive dédiée')
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check',action='store_true',help='Vérifier le candidat existant en lecture seule')
    mode.add_argument('--add-history',action='store_true',help='Ajouter la table à une copie de recette arrêtée')
    mode.add_argument('--serve',action='store_true',help='Démarrer le serveur local après contrôle')
    args=parser.parse_args()
    try:
        port=int(os.getenv('DIAVIFIN_PORT','8080'))
        if not 1024<=port<=65535:raise ValueError('Invalid port')
        with connection_pool() as engine:
            if args.add_history:prepare(engine)
            proof=open_candidate(engine,serve=args.serve)
            print(json.dumps(proof),flush=True)
            if args.serve:
                import uvicorn
                from .server import app
                uvicorn.run(app,host='127.0.0.1',port=port,access_log=False,proxy_headers=False)
        return 0
    except Exception as exc:
        print('Recette locale refusée ('+type(exc).__name__+'). Vérifiez le profil et la copie.',file=sys.stderr)
        return 1


if __name__=='__main__':raise SystemExit(main())

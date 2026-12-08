"""Explicit operator synchronization of existing encrypted vault objects.
No SQL mutation, no deletion, no public URL, no plaintext sent to Cloudinary.
Includes withdrawn documents because the vault preserves historical evidence.
"""
import argparse
import json
import os
from .cloud_config import load_project_env, ROOT
from .cloudinary_storage import config, CloudinaryMirror, MirrorError, envelope


def sync(engine, mirror, documents, key, decrypt):
    from sqlalchemy import select
    counts={'verified':0,'failed':0}
    # Iterate row by row. Verify local AEAD and plaintext digest before mirroring.
    with engine.connect() as conn:
        with conn.execute(select(documents).execution_options(stream_results=True,max_row_buffer=1)).mappings() as rows:
            for row in rows:
                try:
                    decrypt(row,key)
                    if mirror.put_verified(envelope(row['nonce'],row['ciphertext']))!='verified':
                        raise MirrorError('Verification distante absente.')
                    counts['verified']+=1
                except (ValueError,MirrorError):
                    counts['failed']+=1
    return counts


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--apply',action='store_true',required=True,help='Explicitly send encrypted copies of all vault documents to the configured cloud')
    p.parse_args()
    os.chdir(ROOT);load_project_env()
    try:
        cfg=config()
        if cfg is None:raise MirrorError('Copie desactivee.')
        from .cloud_config import database_url
        from .collaboration import DB_PATH, meta
        from .document_vault import documents, decrypt
        from .archive_key import load_key
        from . import financial_server  # register complete pilot model
        from .schema_guard import check_schema
        from sqlalchemy import create_engine, inspect, text
        url=database_url()
        # Do not bootstrap a missing database during a backup operation.
        if not url:
            if not DB_PATH.is_file():raise MirrorError('Base absente.')
            url='sqlite:///'+DB_PATH.as_posix()
        if url.startswith('sqlite:'):
            from sqlalchemy.engine import make_url
            from pathlib import Path
            db=make_url(url).database
            if not db or not Path(db).is_file():raise MirrorError('Base SQLite absente.')
        engine=create_engine(url,hide_parameters=True,**({'connect_args':{'connect_timeout':5}} if url.startswith('postgresql') else {}))
        try:
            with engine.connect() as conn:
                if engine.dialect.name=='postgresql':
                    from sqlalchemy.engine import make_url
                    db,schema,version,encoding=conn.execute(text("SELECT current_database(),current_schema(),current_setting('server_version_num')::int,current_setting('server_encoding')")).one()
                    if db!=make_url(url).database or schema!='public' or version<140000 or encoding!='UTF8' or set(inspect(conn).get_table_names(schema='public'))!=set(meta.tables):
                        raise MirrorError('Base de recette incompatible.')
                check_schema(conn,meta)
            report=sync(engine,CloudinaryMirror(cfg),documents,load_key(),decrypt)
        finally:engine.dispose()
        print(json.dumps({**report,'production_authorized':False}));return int(report['failed']>0)
    except Exception as exc:
        print(json.dumps({'status':'failed','error_type':type(exc).__name__,'production_authorized':False}));return 1

if __name__=='__main__':raise SystemExit(main())

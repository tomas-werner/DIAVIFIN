"""Explicit operator synchronization of existing encrypted vault objects.
No SQL mutation, no deletion, no public URL, no plaintext sent to Cloudinary.
Includes withdrawn documents because the vault preserves historical evidence.
"""
import argparse
import json
import os
from .cloud_config import load_project_env, ROOT
from .cloudinary_storage import config, CloudinaryMirror, MirrorError, envelope, MAGIC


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


def verify_mirror_copy(source, mirror, key):
    """Read-only reconciliation of a frozen pilot SQLite copy and its mirror.

    A successful check proves the remote ciphertext can be read and decrypted
    using the copied SQL metadata and existing archive key. It is not disaster
    recovery of a lost SQL database, nor an independent backup inventory.
    No plaintext is written, no uploads are performed, no row IDs are reported.
    """
    from pathlib import Path
    from sqlalchemy import create_engine, select, text
    from sqlalchemy.engine import URL
    from .document_vault import documents, decrypt
    from .pilot_transfer import exact_schema
    from .recovery_drill import fingerprint
    # Ensure the complete pilot metadata is loaded before checking its schema.
    from . import financial_server
    source=Path(source)
    if not source.is_absolute() or source.is_symlink() or not source.is_file():
        raise MirrorError('Copie SQLite figee, absolue et non liee requise.')
    source=source.resolve(strict=True)
    if os.name=='posix' and (source.stat().st_mode & 0o077):
        raise MirrorError('Permissions privees de la copie requises.')
    if not isinstance(key,bytes) or len(key)!=32:
        raise MirrorError('Cle du coffre invalide.')
    before=fingerprint(source)
    counts=dict(documents_checked=0,withdrawn_documents=0,verified=0,
        local_integrity_failed=0,remote_read_failed=0,remote_integrity_failed=0)
    engine=create_engine(URL.create('sqlite',database=source.as_uri()+'?mode=ro',query={'uri':'true'}),
        hide_parameters=True)
    try:
        with engine.connect() as conn:
            conn.execute(text('PRAGMA query_only=ON'))
            conn.exec_driver_sql('BEGIN')
            if conn.execute(text('PRAGMA query_only')).scalar_one()!=1:
                raise MirrorError('Connexion en lecture seule requise.')
            exact_schema(conn)
            expected=conn.execute(text('SELECT count(*) FROM '+documents.name)).scalar_one()
            with conn.execute(select(documents).execution_options(stream_results=True,max_row_buffer=1)).mappings() as rows:
                for row in rows:
                    counts['documents_checked']+=1
                    counts['withdrawn_documents']+=int(row['withdrawn'])
                    try:
                        decrypt(row,key)
                        payload=envelope(bytes(row['nonce']),bytes(row['ciphertext']))
                    except (ValueError,TypeError,MirrorError):
                        counts['local_integrity_failed']+=1
                        continue
                    try:
                        remote=mirror.read_verified(payload)
                    except (ValueError,MirrorError):
                        counts['remote_read_failed']+=1
                        continue
                    try:
                        # Reconstruct the document from the remote envelope,
                        # rather than decrypting the local ciphertext again.
                        if not isinstance(remote,bytes) or remote!=payload:
                            raise ValueError('Remote ciphertext mismatch')
                        candidate=dict(row)
                        candidate['nonce']=remote[len(MAGIC):len(MAGIC)+12]
                        candidate['ciphertext']=remote[len(MAGIC)+12:]
                        decrypt(candidate,key)
                    except (ValueError,TypeError,MirrorError):
                        counts['remote_integrity_failed']+=1
                        continue
                    counts['verified']+=1
            if counts['documents_checked']!=expected:
                raise MirrorError('Inventaire documentaire incomplet.')
    finally:
        engine.dispose()
        if fingerprint(source)!=before:
            raise MirrorError('Copie source modifiee ; rapport invalide.')
    failed=sum(counts[k] for k in ('local_integrity_failed','remote_read_failed','remote_integrity_failed'))
    if counts['verified']+failed!=counts['documents_checked']:
        raise MirrorError('Inventaire non reconcilie.')
    return dict(scope='frozen_pilot_vault_mirror_readback',**counts,failed=failed,
        all_source_documents_verified=counts['documents_checked']>0 and failed==0,
        source_unchanged=True,remote_upload_performed=False,remote_inventory_complete=False,
        whole_database_restore_verified=False,production_authorized=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--apply',action='store_true',help='Explicitly send encrypted copies of all vault documents to the configured cloud')
    mode.add_argument('--verify-only',action='store_true',help='Read and decrypt remote vault objects against a frozen private SQLite copy; no upload')
    p.add_argument('--source-copy',help='Absolute path to the frozen private SQLite copy (verify-only)')
    a=p.parse_args()
    if a.verify_only!=bool(a.source_copy):
        p.error('--verify-only requires --source-copy; --apply does not accept it')
    os.chdir(ROOT);load_project_env()
    try:
        cfg=config()
        if cfg is None:raise MirrorError('Copie desactivee.')
        if a.verify_only:
            from .archive_key import load_key
            result=verify_mirror_copy(a.source_copy,CloudinaryMirror(cfg),load_key())
            print(json.dumps(result));return int(not result['all_source_documents_verified'])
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

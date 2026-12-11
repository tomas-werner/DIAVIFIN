"""Encrypted, portable backup of the 19 canonical pilot tables from PostgreSQL.
Recipe only. Consistent read-only snapshot; restore to a distinct empty test DB.
Not a cluster backup: roles, grants, extensions and non-pilot schemas are excluded.
Private encrypted scratch volume and independent keys are required.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import URL
from .cloud_config import ROOT, database_url, load_project_env
from .pg_recipe_url import recipe_url
from .pilot_transfer import exact_schema, fingerprint, meta, copy_into, verified_source
from .encrypted_backup import seal, open_backup, read_key, backup_key_path
from .archive_key import key_path, load_key
from .restore_copy import verify


class BackupError(ValueError):
    """Controlled non-secret error."""


def private_dir(path):
    p = Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_dir():
        raise BackupError('Repertoire prive existant, absolu, non lie requis.')
    p = p.resolve(strict=True)
    if os.name == 'posix' and (p.stat().st_uid != os.geteuid() or p.stat().st_mode & 0o077):
        raise BackupError('Repertoire prive appartenant a operateur (0700) requis.')
    return p


def outside(path, directory):
    return path != directory and directory not in path.parents


def prepare_paths(scratch, archive):
    scratch = private_dir(scratch)
    archive = Path(archive)
    if not archive.is_absolute() or archive.is_symlink() or archive.suffix != '.dfb':
        raise BackupError('Chemin absolu .dfb non lie requis.')
    parent = private_dir(archive.parent)
    archive = parent / archive.name
    if not outside(parent, scratch) or not outside(scratch, parent):
        raise BackupError('Separer les repertoires sauvegarde et travail.')
    for key in (key_path(), backup_key_path()):
        if key.is_symlink() or not key.is_file() or not all(outside(key.resolve(), d) for d in (parent, scratch)):
            raise BackupError('Cles existantes et distinctes hors volumes de sauvegarde/travail requises.')
    load_key(); read_key()
    return scratch, archive


def sqlite_engine(path):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    engine = create_engine(URL.create('sqlite', database=str(path)), hide_parameters=True)
    @event.listens_for(engine, 'connect')
    def fk(db, _):
        db.execute('PRAGMA foreign_keys=ON')
    return engine


def snapshot_to_sqlite(source, path, *, metadata=None):
    """Source connection must already be in a consistent read-only transaction.
    Copy all pilot rows except live sessions; compare per-table typed fingerprints.
    The caller manages private temporary storage. No source mutation.
    """
    metadata=meta if metadata is None else metadata
    exact_schema(source,metadata=metadata)
    target = sqlite_engine(path)
    counts = {}
    try:
        with target.begin() as dst:
            dst.exec_driver_sql('BEGIN IMMEDIATE')
            metadata.create_all(dst)
            exact_schema(dst,metadata=metadata)
            for table in metadata.sorted_tables:
                if table.name == 'pilot_sessions':
                    counts[table.name] = 0
                    if fingerprint(dst, table)[0] != 0:
                        raise BackupError('Sessions non vides dans instantane.')
                    continue
                expected = fingerprint(source, table, insert_into=dst)
                if expected != fingerprint(dst, table):
                    raise BackupError('Divergence de copie dans '+table.name)
                counts[table.name] = expected[0]
            if dst.exec_driver_sql('PRAGMA foreign_key_check').fetchone():
                raise BackupError('Cles etrangeres incoherentes.')
    finally:
        target.dispose()
    with closing(sqlite3.connect(path)) as conn:
        integrity = verify(conn)
    return {'tables': counts, 'integrity': integrity, 'sessions_excluded': True}


def parity(left, right, *, metadata=None):
    """Verify all selected schema table fingerprints between isolated files."""
    metadata=meta if metadata is None else metadata
    a = create_engine(URL.create('sqlite', database=str(left)), hide_parameters=True)
    b = create_engine(URL.create('sqlite', database=str(right)), hide_parameters=True)
    try:
        with a.connect() as src, b.connect() as dst:
            exact_schema(src,metadata=metadata); exact_schema(dst,metadata=metadata)
            if any(fingerprint(src,t) != fingerprint(dst,t) for t in metadata.sorted_tables):
                raise BackupError('Divergence apres dechiffrement et restauration locale.')
    finally:
        a.dispose(); b.dispose()


def publish_verified(snapshot, encrypted, candidate, archive, report, work, *, metadata=None):
    sealed = seal(snapshot, encrypted, scratch=work)
    restored = open_backup(encrypted, candidate, scratch=work)
    parity(snapshot, candidate,metadata=metadata)
    if any(sealed.get(k) != v or restored.get(k) != v for k,v in report['integrity'].items()) or restored['revoked_sessions'] != 0:
        raise BackupError('Rapports de sauvegarde incoherents.')
    # Atomic no-overwrite publication, on the same filesystem. No plaintext here.
    os.link(encrypted, archive)
    if os.name == 'posix':
        fd = os.open(archive.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)


def backup_engine(engine, source_database, archive, scratch, *, metadata=None):
    """Internal core; PostgreSQL only, no implicit source or bootstrap."""
    if engine.dialect.name != 'postgresql':
        raise BackupError('Source PostgreSQL obligatoire.')
    scratch, archive = prepare_paths(scratch, archive)
    if archive.exists():
        raise BackupError('Sauvegarde deja existante : aucun ecrasement.')
    with tempfile.TemporaryDirectory(prefix='diavifin-pg-', dir=scratch) as td, tempfile.TemporaryDirectory(prefix='.dfb-stage-', dir=archive.parent) as stage:
        work = Path(td); snapshot = work/'pilot.sqlite3'; candidate = work/'candidate.sqlite3'
        encrypted = Path(stage)/'snapshot.dfb'
        with engine.connect().execution_options(isolation_level='REPEATABLE READ') as conn:
            with conn.begin():
                conn.execute(text('SET TRANSACTION READ ONLY'))
                conn.execute(text("SET LOCAL statement_timeout = '120s'"))
                identity = conn.execute(text("SELECT current_database(), current_schema(), current_setting('server_version_num')::int, current_setting('server_encoding')")).one()
                if identity[0] != source_database or identity[1] != 'public' or identity[2] < 140000 or identity[3] != 'UTF8':
                    raise BackupError('Identite PostgreSQL incompatible.')
                if any(not name.startswith('pg_') for name in set(inspect(conn).get_schema_names())-{'public','information_schema','pg_catalog'}):
                    raise BackupError('La source doit etre une base pilote separee.')
                conn.execute(text('SET LOCAL search_path TO public, pg_catalog'))
                report = snapshot_to_sqlite(conn, snapshot,metadata=metadata)
        publish_verified(snapshot, encrypted, candidate, archive, report, work,metadata=metadata)
    return {'status':'encrypted_pilot_snapshot', 'bytes':archive.stat().st_size, **report,
            'local_decrypt_readback_verified':True, 'postgresql_restore_verified':False,
            'production_authorized':False}


def restore_target(source_url, target_url):
    if not target_url:
        raise BackupError('DIAVIFIN_RESTORE_DATABASE_URL manquante.')
    src, dst = recipe_url(source_url), recipe_url(target_url)
    # Distinct database name even on separate hosts: avoids ambiguous aliases.
    if not dst.database.startswith('diavifin_test_restore_') or dst.database == src.database:
        raise BackupError('Cible nouvelle diavifin_test_restore_* distincte obligatoire.')
    return dst


def restore_engine(archive, scratch, target, expected_database, *, metadata=None):
    if target.dialect.name != 'postgresql' or not expected_database.startswith('diavifin_test_restore_'):
        raise BackupError('Cible PostgreSQL de restauration isolee obligatoire.')
    scratch, archive = prepare_paths(scratch, archive)
    if not archive.is_file():
        raise BackupError('Sauvegarde absente.')
    if os.name == 'posix' and archive.stat().st_mode & 0o077:
        raise BackupError('Sauvegarde privee (0600) requise.')
    with tempfile.TemporaryDirectory(prefix='diavifin-pg-restore-', dir=scratch) as td:
        candidate = Path(td)/'candidate.sqlite3'
        report = open_backup(archive, candidate, scratch=td)
        with verified_source(candidate, scratch=td,metadata=metadata) as (src, _):
            # Existing transfer: refuses nonempty target, transactional DDL and
            # exact typed fingerprints before commit; sessions always absent.
            result = copy_into(src, target, expected_database,metadata=metadata)
    return {**result, 'status':'isolated_postgresql_restore_verified', 'postgresql_restore_verified':True,
            'integrity':{k:v for k,v in report.items() if k not in {'candidate','status'}}, 'production_authorized':False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['create','restore'])
    p.add_argument('--archive', type=Path, required=True)
    p.add_argument('--scratch', type=Path, required=True, help='Private encrypted scratch volume')
    p.add_argument('--recipe-only', action='store_true', required=True, help='Synthetic data and isolated target; scratch encrypted')
    args = p.parse_args()
    os.chdir(ROOT)
    engine = None
    try:
        load_project_env()
        url = database_url()
        if not url or not url.startswith('postgresql+psycopg://'):
            raise BackupError('DIAVIFIN_DATABASE_URL PostgreSQL de recette requise.')
        if args.action == 'create':
            source = recipe_url(url)
            engine = create_engine(source, hide_parameters=True, connect_args={'connect_timeout':5})
            result = backup_engine(engine, source.database, args.archive, args.scratch)
        else:
            target = restore_target(url, os.getenv('DIAVIFIN_RESTORE_DATABASE_URL'))
            engine = create_engine(target, hide_parameters=True, connect_args={'connect_timeout':5})
            result = restore_engine(args.archive, args.scratch, engine, target.database)
        print(json.dumps(result, indent=2)); return 0
    except Exception as exc:
        # No exception details from drivers, paths or encryption libraries.
        print(json.dumps({'status':'failed','error_type':type(exc).__name__,
                          'reason':str(exc) if type(exc) is BackupError else 'Verifier configuration, cles, integrite, schema et acces.',
                          'production_authorized':False}), file=sys.stderr)
        return 1
    finally:
        if engine is not None: engine.dispose()

if __name__ == '__main__': raise SystemExit(main())

"""RC14: verified one-way pilot copy. Only synthetic PostgreSQL targets via CLI.
Preserves the canonical pilot (not a normalized mapping). No automatic cutover.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.types import Boolean, Integer, LargeBinary, String, Text
from .server import app  # register every pilot table, including vault and proofs
from .collaboration import meta
from .schema_guard import check_schema
from . import group_budget_schema as group_schema
from .restore_copy import restore_copy
from .pg_recipe_url import recipe_url, supported_recipe_version

EXPECTED = 19
BATCH_ROWS = 64
BATCH_BYTES = 8 * 1024 * 1024


def exact_schema(conn, *, metadata=None):
    metadata=meta if metadata is None else metadata
    from .group_budget_schema import expected_count
    if len(metadata.tables) != expected_count(metadata):
        raise ValueError('Version du modele pilote inattendue.')
    inspector = inspect(conn)
    schema = 'public' if conn.dialect.name == 'postgresql' else None
    if set(inspector.get_table_names(schema=schema)) != set(metadata.tables):
        raise ValueError('Tables pilotes manquantes ou supplementaires.')
    check_schema(conn, metadata)
    for t in metadata.sorted_tables:
        if {c['name'] for c in inspector.get_columns(t.name, schema=schema)} != set(t.c.keys()):
            raise ValueError('Colonnes non couvertes dans ' + t.name)


def value_bytes(col, value):
    """Typed, length-prefixed representation. No rounding or JSON reserialization."""
    if value is None:
        if not col.nullable:
            raise ValueError('Valeur requise absente.')
        return b'N'
    if isinstance(col.type, Boolean):
        if type(value) is not bool:
            raise ValueError('Booleen invalide.')
        return b'B1' if value else b'B0'
    if isinstance(col.type, Integer):
        if type(value) is not int or not -(2**31) <= value < 2**31:
            raise ValueError('Entier hors plage PostgreSQL INTEGER.')
        return b'I' + str(value).encode('ascii')
    if isinstance(col.type, LargeBinary):
        if not isinstance(value, (bytes, bytearray, memoryview)):
            raise ValueError('Valeur binaire invalide.')
        return b'X' + bytes(value)
    if isinstance(col.type, (String, Text)):
        if not isinstance(value, str) or '\x00' in value:
            raise ValueError('Texte invalide pour PostgreSQL.')
        if col.type.length is not None and len(value) > col.type.length:
            raise ValueError('Texte trop long pour la colonne cible.')
        return b'T' + value.encode('utf-8')
    raise ValueError('Type SQL non couvert : ' + col.name)


def fingerprint(conn, table, insert_into=None):
    # SQL order for text keys may differ by database collation. Digest each row,
    # then combine sorted fixed-width row digests; multiplicity is retained.
    # Memory is proportional to number of rows, not document or snapshot size.
    digests = []
    batch = []
    size = 0
    count = 0
    with conn.execute(select(table).execution_options(stream_results=True, max_row_buffer=1)).mappings() as result:
        for row in result:
            payload = dict(row)
            h = hashlib.sha256()
            row_size = 0
            for col in table.columns:
                b = value_bytes(col, payload[col.name]); row_size += len(b)
                h.update(len(b).to_bytes(8, 'big')); h.update(b)
            digests.append(h.digest()); count += 1
            if insert_into is not None:
                if batch and (len(batch) >= BATCH_ROWS or size + row_size > BATCH_BYTES):
                    insert_into.execute(table.insert(), batch); batch = []; size = 0
                batch.append(payload); size += row_size
    if batch:
        insert_into.execute(table.insert(), batch)
    combined = hashlib.sha256(table.name.encode('utf-8') + b'\x00')
    for d in sorted(digests):
        combined.update(d)
    return count, combined.hexdigest()


@contextmanager
def verified_source(path, *, scratch=None, metadata=None):
    """Online SQLite backup into private temp location, verified and session-free.
    Source is never modified. Keep original archive/MFA key available separately.
    """
    metadata=meta if metadata is None else metadata
    path = Path(path)
    with tempfile.TemporaryDirectory(prefix='diavifin-transfer-', dir=scratch) as td:
        candidate = Path(td) / 'candidate.sqlite3'
        report = restore_copy(path, candidate)
        # SQLite accepts values that strict PostgreSQL columns reject. In
        # particular Boolean coercion in SQLAlchemy must not hide bad 0/1 values.
        with closing(sqlite3.connect(candidate.resolve().as_uri()+'?mode=ro', uri=True)) as raw:
            for t in metadata.sorted_tables:
                for col in t.columns:
                    if isinstance(col.type, Boolean):
                        if raw.execute(f'SELECT 1 FROM "{t.name}" WHERE "{col.name}" NOT IN (0,1) OR typeof("{col.name}") NOT IN (\'integer\',\'null\') LIMIT 1').fetchone():
                            raise ValueError('Booleen source non canonique dans '+t.name)
        source = create_engine('sqlite:///'+str(candidate))
        try:
            with source.connect() as conn:
                exact_schema(conn,metadata=metadata)
                report.pop('candidate', None)
                yield conn, report
        finally:
            source.dispose()


def plan(path, *, group_history=False):
    metadata=group_schema.candidate_metadata() if group_history else meta
    with verified_source(path,metadata=metadata) as (src, report):
        group_schema.verify_receipts(src,metadata)
        counts = {t.name:fingerprint(src,t)[0] for t in metadata.sorted_tables}
        return {'status':'source_verified_only','tables':counts,'total_rows':sum(counts.values()),
                'sessions_revoked_in_candidate':report['revoked_sessions'],'source_integrity':report,
                'production_authorized':False}


def verify_migration_login(conn, metadata):
    """Hosted preinstalled copy: a dedicated restricted LOGIN, never runtime/owner.
    PostgreSQL 18 uses MAINTAIN; PostgreSQL 16 needs UPDATE for the same lock.
    This checks the current database, not permissions in other databases.
    """
    version = conn.execute(text("SELECT current_setting('server_version_num')::int")).scalar_one()
    if not supported_recipe_version(version):
        raise ValueError('Version PostgreSQL de recette non prise en charge.')
    safe = conn.execute(text("""
        SELECT current_user = session_user AND r.rolcanlogin
            AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication)
            AND NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_roles p
                WHERE (p.rolsuper OR p.rolbypassrls OR p.rolcreatedb OR p.rolcreaterole
                       OR p.rolreplication OR left(p.rolname,3)='pg_')
                  AND pg_has_role(current_user,p.oid,'MEMBER')
            )
            AND NOT pg_has_role(current_user,d.datdba,'MEMBER')
            AND NOT (has_schema_privilege(current_user,'public','CREATE')
                     OR has_database_privilege(current_user,current_database(),'CREATE')
                     OR has_database_privilege(current_user,current_database(),'TEMP'))
            AND NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind IN ('r','p')
                  AND pg_has_role(current_user,c.relowner,'MEMBER')
            )
        FROM pg_catalog.pg_roles r, pg_catalog.pg_database d
        WHERE r.rolname=current_user AND d.datname=current_database()
    """)).scalar_one()
    if not safe:
        raise ValueError('Compte de migration LOGIN non proprietaire et restreint requis.')
    lock_privilege = 'MAINTAIN' if version >= 170000 else 'UPDATE'
    allowed = {'SELECT', 'INSERT', lock_privilege}
    privileges = ('SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER')
    if version >= 170000:
        privileges += ('MAINTAIN',)
    acl = text("""
        SELECT has_table_privilege(current_user,:table_name,:privilege),
               has_table_privilege(current_user,:table_name,:grant_privilege)
    """)
    for table in metadata.sorted_tables:
        name = 'public.' + table.name
        for privilege in privileges:
            actual, grantable = conn.execute(acl, {
                'table_name':name, 'privilege':privilege,
                'grant_privilege':privilege+' WITH GRANT OPTION',
            }).one()
            if bool(actual) != (privilege in allowed) or grantable:
                raise ValueError('Habilitations du compte de migration non conformes.')
        # Refuse column-only UPDATE/REFERENCES that table-level checks may miss.
        for privilege in ('UPDATE','REFERENCES'):
            if privilege not in allowed and conn.execute(text(
                "SELECT has_any_column_privilege(current_user,:table_name,:privilege)"
            ), {'table_name':name,'privilege':privilege}).scalar_one():
                raise ValueError('Habilitations de colonne non conformes.')


def verify_preinstalled_empty(dst, metadata, *, exclusive=True):
    """Inspect an offline recipe; actual transfer MUST hold exclusive locks."""
    exact_schema(dst,metadata=metadata)
    if exclusive:
        names=', '.join('public."'+t.name+'"' for t in metadata.sorted_tables)
        dst.execute(text('LOCK TABLE '+names+' IN ACCESS EXCLUSIVE MODE'))
        exact_schema(dst,metadata=metadata)
    unsafe=dst.execute(text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND (
                c.relkind NOT IN ('r','i','I') OR c.relrowsecurity OR c.relforcerowsecurity
                OR EXISTS (SELECT 1 FROM pg_catalog.pg_trigger g WHERE g.tgrelid=c.oid AND NOT g.tgisinternal)
                OR EXISTS (SELECT 1 FROM pg_catalog.pg_constraint k WHERE k.conrelid=c.oid AND NOT k.convalidated)
                OR EXISTS (SELECT 1 FROM pg_catalog.pg_index i WHERE i.indexrelid=c.oid AND (NOT i.indisvalid OR NOT i.indisready))
            )
        ) OR EXISTS (
            SELECT 1 FROM pg_catalog.pg_proc p
            JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname='public'
        )
    """)).scalar_one()
    if unsafe:
        raise ValueError('Comportement SQL supplementaire dans la cible preinstallee.')
    for table in metadata.sorted_tables:
        if dst.execute(select(next(iter(table.c))).limit(1)).first() is not None:
            raise ValueError('La cible preinstallee doit etre integralement vide.')


def verify_direct_recipe_transport(conn, url):
    """Local disposable CI is allowed; hosted access requires verified TLS."""
    if url.host not in {'localhost','127.0.0.1','::1'}:
        if ('-pooler' in url.host.lower() or url.query.get('sslmode')!='verify-full'
                or url.query.get('channel_binding')!='require'
                or not conn.connection.driver_connection.pgconn.ssl_in_use):
            raise ValueError('Connexion directe TLS et channel binding verifies requis.')


def check_preinstalled_target(target_url):
    """Read-only preflight of the exact 19-table target using the loader LOGIN.

    This is a snapshot, not an exclusive reservation or a test of the source.
    Transfer repeats the checks with exclusive locks in its write transaction.
    """
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1':
        raise ValueError('Accord explicite de recette synthetique requis.')
    u=recipe_url(target_url)
    engine=create_engine(u, pool_pre_ping=True, hide_parameters=True, connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            conn.execute(text('SET LOCAL search_path TO public, pg_catalog'))
            conn.execute(text('SET LOCAL row_security = off'))
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            conn.execute(text("SET LOCAL statement_timeout = '120s'"))
            verify_direct_recipe_transport(conn,u)
            info=conn.execute(text("SELECT current_database(), current_setting('server_version_num')::int, current_setting('server_encoding'), current_user=session_user, current_setting('transaction_read_only'), current_schema()")).one()
            if (info[0]!=u.database or not supported_recipe_version(info[1])
                    or tuple(info[2:])!=('UTF8',True,'on','public')):
                raise ValueError('Identite de recette incompatible.')
            if any(not s.startswith('pg_') for s in set(inspect(conn).get_schema_names())-{'public','information_schema'}):
                raise ValueError('Cible pilote distincte requise.')
            if len(meta.tables)!=EXPECTED:
                raise ValueError('Version du modele pilote inattendue.')
            verify_migration_login(conn,meta)
            verify_preinstalled_empty(conn,meta,exclusive=False)
            return {'status':'empty_target_preflight_passed','tables_checked':EXPECTED,
                    'server_version_num':info[1], 'read_only':True,
                    'restricted_migration_login':True,'empty_target':True,
                    'remote_tls_verified':u.host not in {'localhost','127.0.0.1','::1'},
                    'exclusive_locks_tested':False,'transfer_executed':False,
                    'production_authorized':False}
    finally:
        engine.dispose()


def verify_contents(conn):
    """Semantic readback on the reserved destination, before commit.

    The transaction is still private. Check credentials and documents one at
    a time, with no plaintext, user identifiers or workspace names in reports.
    """
    from . import collaboration as c, document_vault as vault, mfa, pilot_repository as repo
    from .commissioning import coverage
    from .archive_key import load_key
    checks=coverage(conn)
    workspaces=documents=credentials=0
    for space in conn.execute(select(c.spaces).execution_options(yield_per=1)).mappings():
        repo.verify_head(conn,space)
        repo.verify_history(conn,space)
        workspaces+=1
    deposits={}
    withdrawals=set()
    for w,d,actor,action in conn.execute(select(vault.events.c.workspace_id,vault.events.c.document_id,
            vault.events.c.actor_id,vault.events.c.action).where(vault.events.c.action.in_(['deposit','withdraw']))):
        if action=='deposit':
            if (w,d) in deposits:raise ValueError('Duplicate deposit')
            deposits[w,d]=actor
        else:
            if (w,d) in withdrawals:raise ValueError('Duplicate withdrawal')
            withdrawals.add((w,d))
    for row in conn.execute(select(vault.documents).execution_options(yield_per=1)).mappings():
        key=(row['workspace_id'],row['id'])
        if deposits.pop(key,None)!=row['actor_id'] or (key in withdrawals)!=row['withdrawn']:
            raise ValueError('Invalid document history')
        withdrawals.discard(key)
        vault.decrypt(row,load_key())
        documents+=1
    if deposits or withdrawals:raise ValueError('Orphaned document event')
    for row in conn.execute(select(c.mfa_credentials)).mappings():
        if row['last_counter']<0:raise ValueError('Invalid MFA counter')
        mfa.decrypt_secret(row)
        credentials+=1
    return dict(workspace_histories=workspaces,documents=documents,mfa_credentials=credentials,
                access_coverage=checks)


def copy_into(src, target, expected_database=None, *, metadata=None, preinstalled_empty=False):
    """Internal testable core. Target must be a new, exclusively reserved DB.
    SQLite target is only a local algorithm test; CLI refuses SQLite targets.
    """
    metadata=meta if metadata is None else metadata
    exact_schema(src,metadata=metadata)
    versions=group_schema.verify_receipts(src,metadata)
    candidate=group_schema.expected_count(metadata)==20
    if candidate and target.dialect.name=='postgresql':
        if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1'
                or target.url.host not in ('localhost','127.0.0.1','::1')
                or expected_database!=target.url.database):
            raise ValueError('Disposable local PostgreSQL required')
    with target.begin() as dst:
        if preinstalled_empty and (dst.dialect.name!='postgresql' or len(metadata.tables)!=EXPECTED):
            raise ValueError('Le mode preinstalle exige le registre PostgreSQL historique de 19 tables.')
        if dst.dialect.name == 'postgresql':
            if preinstalled_empty:
                dst.execute(text('SET TRANSACTION ISOLATION LEVEL READ COMMITTED'))
                dst.execute(text('SET LOCAL row_security = off'))
                verify_direct_recipe_transport(dst,target.url)
            if not expected_database or not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}',expected_database):
                raise ValueError('Cible PostgreSQL de recette requise.')
            info = dst.execute(text("SELECT current_database(), current_setting('server_version_num')::int, current_setting('server_encoding'), current_user = session_user")).one()
            if info[0]!=expected_database or info[1]<140000 or info[2]!='UTF8' or not info[3] or ((preinstalled_empty or candidate) and not supported_recipe_version(info[1])):
                raise ValueError('Identite, version ou encodage PostgreSQL incompatible.')
            dst.execute(text('SET LOCAL search_path TO public, pg_catalog'))
            dst.execute(text("SET LOCAL lock_timeout = '5s'"))
            dst.execute(text("SET LOCAL statement_timeout = '120s'"))
            if not dst.execute(text('SELECT pg_try_advisory_xact_lock(19704321,14)')).scalar_one():
                raise ValueError('Une autre migration est en cours.')
            schemas = set(inspect(dst).get_schema_names()) - {'public','information_schema','pg_catalog'}
            if any(not s.startswith('pg_') for s in schemas):
                raise ValueError('La cible contient des schemas non pilotes.')
            if not preinstalled_empty and dst.execute(text("SELECT (SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public') + (SELECT count(*) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public') + (SELECT count(*) FROM pg_catalog.pg_type t JOIN pg_catalog.pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='public')")).scalar_one():
                raise ValueError('Le schema public de la cible doit etre vide.')
        elif dst.dialect.name == 'sqlite':
            # Explicit BEGIN: SQLite legacy driver otherwise auto-commits DDL.
            dst.exec_driver_sql('BEGIN IMMEDIATE')
            if not dst.exec_driver_sql('PRAGMA foreign_keys').scalar_one():
                raise ValueError('Controle des cles etrangeres requis.')
        else:
            raise ValueError('Dialecte non pris en charge.')
        if preinstalled_empty:
            if target.url.host not in {'localhost','127.0.0.1','::1'}:
                verify_migration_login(dst,metadata)
            verify_preinstalled_empty(dst,metadata)
        else:
            inspector=inspect(dst)
            if inspector.get_table_names() or inspector.get_view_names():
                raise ValueError('La cible doit etre vide ; aucune fusion ou ecrasement.')
            metadata.create_all(dst)
            exact_schema(dst,metadata=metadata)
        copied={}
        for table in metadata.sorted_tables:
            expected=fingerprint(src,table,insert_into=dst)
            actual=fingerprint(dst,table)
            if expected != actual:
                raise ValueError('Divergence apres relecture : '+table.name)
            copied[table.name]=expected[0]
        if group_schema.verify_receipts(dst,metadata)!=versions:
            raise ValueError('Group budget journal mismatch after transfer')
        if copied['pilot_sessions'] != 0:
            raise ValueError('Les sessions ne doivent pas etre transferees.')
        if dst.dialect.name=='sqlite' and dst.exec_driver_sql('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Cles etrangeres cible incoherentes.')
        contents=verify_contents(dst)
        # Deferred constraints, if any, must also pass before commit.
        if dst.dialect.name=='postgresql':
            dst.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
    return {'status':'verified_candidate_committed','tables':copied,'total_rows':sum(copied.values()),
            'readback_match':True,'verified_contents':contents,'target_dialect':target.dialect.name,'production_authorized':False}


def transfer(path, target_url, *, preinstalled_empty=False, group_history=False):
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1':
        raise ValueError('Accord explicite de recette synthetique requis.')
    u=recipe_url(target_url)
    if group_history and (preinstalled_empty or u.host not in ('127.0.0.1','localhost','::1')):
        raise ValueError('Group history requires a fresh local recipe database')
    metadata=group_schema.candidate_metadata() if group_history else meta
    # Never use DIAVIFIN_DATABASE_URL as a target or fallback.
    engine=create_engine(u, pool_pre_ping=True, hide_parameters=True, connect_args={'connect_timeout':5})
    try:
        with verified_source(path,metadata=metadata) as (src, report):
            result=copy_into(src,engine,u.database,metadata=metadata,preinstalled_empty=preinstalled_empty)
            if group_history:
                result.update(group_schema.verify_candidate_engine(engine))
            result['preinstalled_empty_target']=preinstalled_empty
            result['sessions_revoked_in_candidate']=report['revoked_sessions']
            result['source_integrity']=report
            return result
    finally:
        engine.dispose()


if __name__=='__main__':
    p=argparse.ArgumentParser(description='RC14 : transfert verifie du pilote, source synthetique et cible jetable uniquement')
    p.add_argument('--source',type=Path)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--apply-synthetic',action='store_true',help='Copier dans une base de recette vide (aucune activation)')
    mode.add_argument('--check-target',action='store_true',help='Controler la cible preinstallee vide en lecture seule, sans transfert')
    p.add_argument('--preinstalled-empty',action='store_true',help='Registre de recette deja installe, vide et arrete; aucune DDL')
    p.add_argument('--group-history',action='store_true',help='Source de recette à 20 tables, cible locale neuve uniquement')
    a=p.parse_args()
    if a.group_history and (a.preinstalled_empty or a.check_target):
        p.error('--group-history exige une source et exclut les cibles préinstallées')
    if a.preinstalled_empty and not a.apply_synthetic:
        p.error('--preinstalled-empty exige --apply-synthetic')
    if a.check_target and a.source is not None:
        p.error('--check-target ne prend pas de source')
    if not a.check_target and a.source is None:
        p.error('--source est obligatoire pour le plan ou le transfert')
    try:
        if a.check_target:
            r=check_preinstalled_target(os.environ.get('DIAVIFIN_MIGRATION_TARGET_URL',''))
        elif a.apply_synthetic:
            r=transfer(a.source,os.environ.get('DIAVIFIN_MIGRATION_TARGET_URL',''),preinstalled_empty=a.preinstalled_empty,group_history=a.group_history)
        else:
            r=plan(a.source,group_history=a.group_history)
        print(json.dumps(r,indent=2,ensure_ascii=False))
    except Exception as e:
        # Do not log SQLAlchemy exception strings, DSNs, SQL values or source rows.
        print(json.dumps({'status':'refused_or_failed','error_type':type(e).__name__,'production_authorized':False}))
        raise SystemExit(1)

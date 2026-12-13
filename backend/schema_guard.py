"""Check physical pilot schema against authoritative SQLAlchemy metadata.
Never repairs existing columns/constraints; missing whole tables may be added
by the existing additive bootstrap. Not a full database consistency audit.
"""
import os, re
from sqlalchemy import inspect, UniqueConstraint, text
from sqlalchemy.schema import CreateTable, CreateIndex
from sqlalchemy.dialects import postgresql


def _column_type(column_type, dialect):
    return ' '.join(column_type.compile(dialect=dialect).upper().split())


def _referenced_schema(schema, dialect):
    # PostgreSQL inspector may omit the default schema. Never equate a
    # different schema containing a same-named table with public.
    return schema or ('public' if dialect.name == 'postgresql' else None)


def _fk_action(action):
    return (action or 'NO ACTION').upper()


def _actual_fk(fk, dialect):
    options = fk.get('options') or {}
    return (tuple(fk['constrained_columns']),
            _referenced_schema(fk.get('referred_schema'), dialect),
            fk['referred_table'], tuple(fk['referred_columns']),
            _fk_action(options.get('ondelete')), _fk_action(options.get('onupdate')))


def _expected_fk(fk, dialect):
    return (tuple(e.parent.name for e in fk.elements),
            _referenced_schema(fk.referred_table.schema, dialect),
            fk.referred_table.name, tuple(e.column.name for e in fk.elements),
            _fk_action(fk.ondelete), _fk_action(fk.onupdate))


def _full_index(index):
    return not any('where' in key for key in (index.get('dialect_options') or {}))


def _physical_foreign_keys(connection, inspector, name, schema):
    dialect = connection.dialect
    if dialect.name == 'sqlite':
        # PRAGMA is authoritative for actions on inline REFERENCES; the SQLite
        # SQLAlchemy reflector can omit those actions when parsing DDL text.
        groups = {}
        rows = connection.exec_driver_sql(
            'SELECT id, seq, "table", "from", "to", on_update, on_delete '
            'FROM pragma_foreign_key_list(?) ORDER BY id, seq', (name,)
        )
        for identifier, _, table, source, target, update, delete in rows:
            fk = groups.setdefault(identifier, {
                'constrained_columns': [], 'referred_table': table,
                'referred_columns': [], 'options': {'onupdate': update, 'ondelete': delete},
            })
            fk['constrained_columns'].append(source)
            fk['referred_columns'].append(target)
        return {_actual_fk(fk, dialect) for fk in groups.values()}
    fk_options = {'postgresql_ignore_search_path': True} if schema else {}
    return {_actual_fk(fk, dialect) for fk in inspector.get_foreign_keys(name, schema=schema, **fk_options)}


def check_schema(connection, metadata, allow_missing_tables=False):
    inspector = inspect(connection)
    dialect = connection.dialect
    schema = 'public' if dialect.name == 'postgresql' else None
    present = set(inspector.get_table_names(schema=schema))
    errors = []
    for table in metadata.sorted_tables:
        name = table.name
        if name not in present:
            if not allow_missing_tables:
                errors.append(name + ': missing table')
            continue
        actual = {c['name']: c for c in inspector.get_columns(name, schema=schema)}
        for column in table.columns:
            found = actual.get(column.name)
            qualified = name + '.' + column.name
            if found is None:
                errors.append(qualified + ': missing column')
                continue
            if _column_type(column.type, dialect) != _column_type(found['type'], dialect):
                errors.append(qualified + ': incompatible type')
            if not column.nullable and found['nullable']:
                errors.append(qualified + ': nullable instead of required')
            if column.nullable and not found['nullable']:
                errors.append(qualified + ': required instead of nullable')
        pk = inspector.get_pk_constraint(name, schema=schema)
        if tuple(pk.get('constrained_columns') or ()) != tuple(c.name for c in table.primary_key.columns):
            errors.append(name + ': primary key mismatch')
        foreign_keys = _physical_foreign_keys(connection, inspector, name, schema)
        for fk in table.foreign_key_constraints:
            key = _expected_fk(fk, dialect)
            if key not in foreign_keys:
                errors.append(name + ': missing or incompatible foreign key ' + ','.join(key[0]))
        indexes = [idx for idx in inspector.get_indexes(name, schema=schema) if _full_index(idx)]
        uniques = {frozenset(u['column_names']) for u in inspector.get_unique_constraints(name, schema=schema)}
        uniques.update(frozenset(idx['column_names']) for idx in indexes if idx['unique'])
        for constraint in table.constraints:
            if isinstance(constraint, UniqueConstraint):
                key = frozenset(c.name for c in constraint.columns)
                if key not in uniques:
                    errors.append(name + ': missing unique key ' + ','.join(c.name for c in constraint.columns))
        # Additional columns are tolerated only if they cannot require unprovided values.
        for extra in set(actual) - set(table.columns.keys()):
            column = actual[extra]
            if not column['nullable'] and column.get('default') is None and not column.get('computed') and not column.get('identity'):
                errors.append(name + '.' + extra + ': unexpected required column')
        actual_indexes = {tuple(idx['column_names']) for idx in indexes}
        for index in table.indexes:
            if tuple(c.name for c in index.columns) not in actual_indexes:
                errors.append(name + ': missing index ' + index.name)
    if errors:
        raise RuntimeError('Pilot schema incompatible; use an isolated backup and a migration. ' + '; '.join(errors[:20]))
    return {'tables_checked': len(set(metadata.tables) & present),
            'tables_expected': len(metadata.tables), 'compatible': True}


def reject_legacy_group_history(conn, metadata, present):
    """Refuse the legacy contract when group history or its audit evidence exists."""
    if 'pilot_group_budget_snapshots' in metadata.tables:
        return
    if 'pilot_group_budget_snapshots' in present:
        raise RuntimeError('Group budget history requires an explicit verified candidate; no legacy bootstrap.')
    if 'pilot_admin_events' in present:
        # Qualify the authoritative schema; never consult a shadow audit table.
        schema = 'public' if conn.dialect.name == 'postgresql' else 'main'
        if conn.execute(text(
                "SELECT count(*) FROM " + schema + ".pilot_admin_events "
                "WHERE action='group_budget_snapshot_created'")).scalar_one():
            raise RuntimeError('Group budget history requires an explicit verified candidate; no legacy bootstrap.')



def verify_existing_remote_pilot(conn, url, metadata):
    """Fail closed before using a hosted recipe. Never bootstrap or grant rights."""
    from .pg_recipe_url import recipe_url, supported_recipe_version
    from .postgres_readiness import inspect_runtime
    u=recipe_url(url)
    if (conn.dialect.name!='postgresql' or
            os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or
            u.host in {'127.0.0.1','::1','localhost'} or
            '-pooler' in u.host.lower() or u.query.get('sslmode')!='verify-full' or
            len(metadata.tables)!=19):
        raise RuntimeError('Dedicated existing remote PostgreSQL recipe required.')
    # Check the client-to-endpoint TLS leg, not the database server's
    # pg_stat_ssl (a hosted proxy may terminate TLS before the database).
    if not conn.connection.driver_connection.pgconn.ssl_in_use:
        raise RuntimeError('Verified remote TLS connection required.')
    # Must be the first SQL operation of this transaction.
    report=inspect_runtime(conn,u.database)
    if not report['recipe_runtime_ready'] or not supported_recipe_version(report['server_version_num']):
        raise RuntimeError('Remote recipe schema or restricted service role refused.')
    i=inspect(conn)
    if any(not x.startswith('pg_') for x in set(i.get_schema_names())-{'public','information_schema'}):
        raise RuntimeError('Separate pilot database required.')
    present=set(i.get_table_names(schema='public'))
    if present!=set(metadata.tables):
        raise RuntimeError('Existing complete pilot schema required.')
    reject_legacy_group_history(conn,metadata,present)
    return {'tables_checked':len(present),'tables_expected':len(metadata.tables),'compatible':True,
            'remote_tls_verified':True}

def bootstrap(engine,metadata):
    # Do not publish an engine with incomplete initialization. Check existing
    # tables before any additive creation, then verify the complete schema.
    with engine.begin() as conn:
        if conn.dialect.name=='postgresql':
            if engine.url.host not in {'127.0.0.1','::1','localhost'}:
                return verify_existing_remote_pilot(conn,engine.url,metadata)
            # RC14: never silently recreate a dropped permission/audit table.
            # Only an entirely empty, explicitly opted-in test DB can bootstrap.
            info=conn.execute(text("SELECT current_database(), current_setting('server_version_num')::int, current_setting('server_encoding')")).one()
            if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or
                    not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}',info[0]) or info[1]<140000 or info[2]!='UTF8'):
                raise RuntimeError('PostgreSQL is limited to explicit disposable RC14 recipe databases.')
            # Runtime SQL must resolve the pilot tables in public, not a shadow schema.
            if conn.execute(text('SELECT current_schema()')).scalar_one()!='public':
                raise RuntimeError('Pilot schema must be public.')
            i=inspect(conn)
            if any(not x.startswith('pg_') for x in set(i.get_schema_names())-{'public','information_schema'}):
                raise RuntimeError('Pilot database must be separate from the normalized financial target.')
            present=set(i.get_table_names(schema='public'))
            reject_legacy_group_history(conn,metadata,present)
            if not present:
                if conn.execute(text("SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'")).scalar_one():
                    raise RuntimeError('Public schema is not empty.')
                if len(metadata.tables)!=19:raise RuntimeError('Incomplete pilot model.')
                metadata.create_all(conn)
            elif present!=set(metadata.tables):
                raise RuntimeError('PostgreSQL pilot has missing or unexpected tables; no automatic repair.')
            return check_schema(conn,metadata)
        # A configured workflow must never silently disappear through additive bootstrap.
        present=set(inspect(conn).get_table_names())
        if 'pilot_workflow_policies' not in present and 'pilot_admin_events' in present:
            if conn.execute(text("SELECT count(*) FROM pilot_admin_events WHERE action='workflow_policy_set'")).scalar_one():
                raise RuntimeError('Workflow policy table missing; restore verified backup.')
        # Do not let the 19-table runtime open a migrated group history,
        # or a database from which that history has disappeared. The candidate
        # must be verified and opened explicitly; legacy bootstrap cannot repair it.
        reject_legacy_group_history(conn,metadata,present)
        # SQLite retains backward-compatible additive bootstrap for earlier pilots.
        check_schema(conn,metadata,allow_missing_tables=True)
        metadata.create_all(conn)
        return check_schema(conn,metadata)


def postgres_ddl(metadata):
    d=postgresql.dialect();s=['-- RC12 canonical pilot schema: compiled from SQLAlchemy metadata.', '-- Empty disposable database ONLY. Not the normalized financial foundation.', '-- Not a migration of existing tables; no execution implied.', 'BEGIN;']
    for t in metadata.sorted_tables:
        s.append(str(CreateTable(t).compile(dialect=d)).strip()+';')
        for idx in sorted(t.indexes,key=lambda i:i.name):s.append(str(CreateIndex(idx).compile(dialect=d)).strip()+';')
    s.append('COMMIT;');return '\n\n'.join(s)+'\n'

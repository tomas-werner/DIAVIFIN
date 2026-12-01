"""Check physical pilot schema against authoritative SQLAlchemy metadata.
Never repairs existing columns/constraints; missing whole tables may be added
by the existing additive bootstrap. Not a full database consistency audit.
"""
import os, re
from sqlalchemy import inspect, UniqueConstraint, text
from sqlalchemy.schema import CreateTable, CreateIndex
from sqlalchemy.dialects import postgresql


def check_schema(connection, metadata, allow_missing_tables=False):
    i=inspect(connection);present=set(i.get_table_names());errors=[]
    dialect=connection.dialect
    def typ(t):return ' '.join(t.compile(dialect=dialect).upper().split())
    for table in metadata.sorted_tables:
        n=table.name
        if n not in present:
            if not allow_missing_tables:errors.append(n+': missing table')
            continue
        actual={c['name']:c for c in i.get_columns(n)}
        for col in table.columns:
            c=actual.get(col.name)
            if c is None:errors.append(n+'.'+col.name+': missing column');continue
            if typ(col.type)!=typ(c['type']):errors.append(n+'.'+col.name+': incompatible type')
            if not col.nullable and c['nullable']:errors.append(n+'.'+col.name+': nullable instead of required')
        if tuple(i.get_pk_constraint(n).get('constrained_columns') or ())!=tuple(x.name for x in table.primary_key.columns):errors.append(n+': primary key mismatch')
        fks={(tuple(x['constrained_columns']),x['referred_table'],tuple(x['referred_columns']),str((x.get('options') or {}).get('ondelete') or 'NO ACTION').upper()) for x in i.get_foreign_keys(n)}
        for fk in table.foreign_key_constraints:
            key=(tuple(e.parent.name for e in fk.elements),fk.referred_table.name,tuple(e.column.name for e in fk.elements),str(fk.ondelete or 'NO ACTION').upper())
            if key not in fks:errors.append(n+': missing foreign key '+','.join(key[0]))
        indexes=i.get_indexes(n)
        uniques={frozenset(u['column_names']) for u in i.get_unique_constraints(n)}|{frozenset(u['column_names']) for u in indexes if u['unique'] and not any('where' in k for k in (u.get('dialect_options') or {}))}
        for uq in table.constraints:
            if isinstance(uq,UniqueConstraint) and frozenset(x.name for x in uq.columns) not in uniques:errors.append(n+': missing unique key '+','.join(x.name for x in uq.columns))
        # Additional columns are tolerated only if they cannot require unprovided values.
        for k in set(actual)-set(table.columns.keys()):
            col=actual[k]
            if not col['nullable'] and col.get('default') is None and not col.get('computed') and not col.get('identity'):errors.append(n+'.'+k+': unexpected required column')
        actual_indexes={tuple(x['column_names']) for x in indexes if not any('where' in k for k in (x.get('dialect_options') or {}))}
        for idx in table.indexes:
            if tuple(x.name for x in idx.columns) not in actual_indexes:errors.append(n+': missing index '+idx.name)
    if errors:raise RuntimeError('Pilot schema incompatible; use an isolated backup and a migration. '+ '; '.join(errors[:20]))
    return {'tables_checked':len(set(metadata.tables)&present),'tables_expected':len(metadata.tables),'compatible':True}


def bootstrap(engine,metadata):
    # Do not publish an engine with incomplete initialization. Check existing
    # tables before any additive creation, then verify the complete schema.
    with engine.begin() as conn:
        if conn.dialect.name=='postgresql':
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

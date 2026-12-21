"""Candidate 20-table metadata, isolated from the operational pilot."""
from sqlalchemy import MetaData
from .pg_recipe_url import supported_recipe_version
from . import collaboration as c, group_budget_history as h

def candidate_metadata():
    from . import document_vault, financial_server
    if len(c.meta.tables)!=19:raise ValueError('Unexpected legacy contract')
    m=MetaData()
    for t in c.meta.sorted_tables:t.to_metadata(m)
    h.register(m)
    return m

def expected_count(metadata):
    # Only the canonical 19-table contract or its exact isolated extension.
    names=set(c.meta.tables)
    if len(names)!=19:raise ValueError('Unexpected canonical schema')
    if set(metadata.tables)==names:return 19
    if set(metadata.tables)==names|{h.TABLE}:return 20
    raise ValueError('Unexpected candidate schema')


def migrate_candidate(conn):
    """Add the candidate table ONLY on a transaction in a disposable recipe.

    No automatic bootstrap and no modification of the canonical metadata.
    Callers own the transaction, including rollback on any failed readback.
    """
    import os
    from sqlalchemy import text
    from .pilot_transfer import exact_schema, fingerprint
    if not conn.in_transaction():
        raise ValueError('Transaction required')
    if conn.dialect.name=='postgresql':
        import re
        u=conn.engine.url
        if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1'
                or u.host not in ('127.0.0.1','localhost','::1')
                or not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}',u.database or '')):
            raise ValueError('Disposable local PostgreSQL required')
        db,version,encoding,owner=conn.execute(text(
            "SELECT current_database(),current_setting('server_version_num')::int,current_setting('server_encoding'),current_user=session_user")).one()
        if db!=u.database or not supported_recipe_version(version) or encoding!='UTF8' or not owner:
            raise ValueError('Unexpected test database identity')
        conn.execute(text('SET LOCAL search_path TO public, pg_catalog'))
        if not conn.execute(text('SELECT pg_try_advisory_xact_lock(19704321,20)')).scalar_one():
            raise ValueError('Concurrent candidate migration')
    elif conn.dialect.name=='sqlite':
        if not conn.connection.driver_connection.in_transaction or not conn.exec_driver_sql('PRAGMA foreign_keys').scalar_one():
            raise ValueError('Explicit SQLite transaction and foreign keys required')
    else:
        raise ValueError('Unsupported dialect')
    exact_schema(conn,metadata=c.meta)
    markers=conn.execute(text("SELECT count(*) FROM pilot_admin_events WHERE action='group_budget_snapshot_created'")).scalar_one()
    if markers:raise ValueError('History markers without table')
    before={t.name:fingerprint(conn,t) for t in c.meta.sorted_tables}
    candidate=candidate_metadata()
    candidate.tables[h.TABLE].create(conn,checkfirst=False)
    exact_schema(conn,metadata=candidate)
    if any(fingerprint(conn,t)!=before[t.name] for t in c.meta.sorted_tables):
        raise ValueError('Legacy table changed during additive migration')
    if fingerprint(conn,candidate.tables[h.TABLE])[0]!=0:
        raise ValueError('Candidate history is not empty')
    return candidate


def verify_existing_candidate(conn,*,check_contents=False):
    """Read-only preflight of a pre-existing, isolated 20-table candidate.

    The caller must supply a stable read snapshot. Never create missing
    tables or alter grants, and never register the runtime metadata.
    """
    import os
    import re
    from sqlalchemy import select, text
    from .pilot_transfer import exact_schema
    if not conn.in_transaction():
        raise ValueError('Read transaction required')
    if conn.dialect.name=='postgresql':
        u=conn.engine.url
        if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1'
                or u.host not in ('127.0.0.1','localhost','::1')
                or not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}',u.database or '')):
            raise ValueError('Disposable local PostgreSQL required')
        db,version,encoding,readonly,isolation,namespace=conn.execute(text(
            "SELECT current_database(),current_setting('server_version_num')::int,"
            "current_setting('server_encoding'),current_setting('transaction_read_only'),"
            "current_setting('transaction_isolation'),current_schema()")).one()
        if (db!=u.database or not supported_recipe_version(version) or encoding!='UTF8'
                or readonly!='on' or isolation not in ('repeatable read','serializable')
                or namespace!='public'):
            raise ValueError('Read-only PostgreSQL 16 or 18 snapshot required')
    elif conn.dialect.name=='sqlite':
        if (not conn.connection.driver_connection.in_transaction
                or not conn.exec_driver_sql('PRAGMA foreign_keys').scalar_one()
                or not conn.exec_driver_sql('PRAGMA query_only').scalar_one()):
            raise ValueError('Explicit read-only SQLite snapshot required')
    else:
        raise ValueError('Unsupported dialect')
    candidate=candidate_metadata()
    exact_schema(conn,metadata=candidate)
    count=verify_receipts(conn,candidate)
    if check_contents:
        from .pilot_transfer import verify_contents
        verify_contents(conn)
    return dict(tables_verified=20,group_budget_versions_verified=count,
                production_authorized=False,operational_activation=False)


def verify_receipts(conn,metadata):
    """Check the complete journal, including markers left behind by a dropped table."""
    from sqlalchemy import select
    count=expected_count(metadata)
    markers=conn.execute(select(c.actions.c.target,c.actions.c.actor_id).where(
        c.actions.c.action==h.AUDIT_ACTION)).mappings().all()
    if count==19:
        if markers:raise ValueError('Group budget history missing from source or target')
        return 0
    table=metadata.tables[h.TABLE]
    with conn.execute(select(table).order_by(table.c.scope_key,table.c.version_no)
            .execution_options(stream_results=True,max_row_buffer=1)).mappings() as rows:
        return h.verify_inventory(rows,markers)


def verify_candidate_engine(engine,*,check_contents=False):
    """Check a previously migrated candidate via an independent read transaction.

    Does not bootstrap or publish an engine, mount routes, or authorize a
    write. Call before opening an explicitly isolated recipe application.
    """
    from sqlalchemy import text
    with engine.connect() as conn:
        if conn.dialect.name=='postgresql':
            with conn.begin():
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                return verify_existing_candidate(conn,check_contents=check_contents)
        if conn.dialect.name!='sqlite':
            raise ValueError('Unsupported dialect')
        previous=conn.exec_driver_sql('PRAGMA query_only').scalar_one()
        conn.rollback()
        try:
            conn.exec_driver_sql('PRAGMA query_only=ON')
            conn.exec_driver_sql('BEGIN')
            return verify_existing_candidate(conn,check_contents=check_contents)
        finally:
            conn.rollback()
            # Preserve the prior connection policy even after a failed check.
            try:
                conn.exec_driver_sql('PRAGMA query_only='+('ON' if previous else 'OFF'))
                conn.rollback()
            except Exception:
                conn.invalidate()
                raise

"""Candidate 20-table metadata, isolated from the operational pilot."""
from sqlalchemy import MetaData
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
        if db!=u.database or not 160000<=version<170000 or encoding!='UTF8' or not owner:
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

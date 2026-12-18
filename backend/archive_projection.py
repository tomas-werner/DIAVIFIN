"""Verified archive transactions, dedicated local disposable PostgreSQL only."""
import os
from sqlalchemy import text


_TARGETS = {
    'intercompany': ('sector.intercompany_transaction', 'pilot_bridge.intercompany_identity'),
    'basis': ('accounting.analysis_basis, accounting.mapping_release, accounting.balance_snapshot, '
              'accounting.balance_line, accounting.statement_snapshot, accounting.statement_line, '
              'accounting.mapping_rule, accounting.account', 'pilot_bridge.analysis_candidate'),
    'workflow': ('core.app_user, core.organization_member, core.company_access, workflow.task, '
                 'workflow.work_log, workflow.review_event', 'pilot_bridge.workflow_identity'),
    'reports': ('reporting.report_snapshot', 'pilot_bridge.report_snapshot_identity'),
    'references': ('reference.currency, reference.sector', 'pilot_bridge.private_exchange_rate'),
    'documents': ('documents.document', 'pilot_bridge.document_metadata_identity'),
}


def require_private_table(conn, table):
    # A custom default grant to another role must fail even after REVOKE PUBLIC.
    exposed = conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_class c CROSS JOIN LATERAL "
        "pg_catalog.aclexplode(coalesce(c.relacl,pg_catalog.acldefault('r',c.relowner))) a "
        "WHERE c.oid=to_regclass(:t) AND a.grantee<>c.relowner "
        "UNION ALL SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_attribute col "
        "ON col.attrelid=c.oid CROSS JOIN LATERAL pg_catalog.aclexplode(col.attacl) a "
        "WHERE c.oid=to_regclass(:t) AND NOT col.attisdropped AND a.grantee<>c.relowner)"), {'t':table}).scalar_one()
    if exposed:
        raise ValueError('Unexpected grant on private archive table')


def seal_rows(conn, kind, constraints, rows):
    """Create and seal the entire private batch in the caller's transaction."""
    table = _TARGETS[kind][1]
    guard = table + '_guard'
    conn.execute(text('CREATE TABLE ' + table + ' (' + constraints + ')'))
    conn.execute(text('REVOKE ALL ON ' + table + ' FROM PUBLIC'))
    columns = tuple(rows[0])
    conn.execute(text('INSERT INTO ' + table + ' (' + ','.join(columns) + ') VALUES ('
                      + ','.join(':'+k for k in columns) + ')'), rows)
    conn.execute(text('CREATE FUNCTION ' + guard + '() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS '
                      "'BEGIN RAISE EXCEPTION ''Archived source sealed'' USING ERRCODE=''55000''; END;'"))
    conn.execute(text('REVOKE ALL ON FUNCTION ' + guard + '() FROM PUBLIC'))
    conn.execute(text('CREATE TRIGGER archive_immutable BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE '
                      'ON ' + table + ' FOR EACH STATEMENT EXECUTE FUNCTION ' + guard + '()'))
    conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))


def verify_seal(conn, kind, expected):
    from .normalized_bridge import state_digest
    table = _TARGETS[kind][1]
    require_private_table(conn, table)
    sealed = conn.execute(text(
        "SELECT count(*) FROM pg_catalog.pg_trigger WHERE tgrelid=to_regclass(:t) "
        "AND tgname='archive_immutable' AND tgfoid=to_regprocedure(:f) "
        "AND tgenabled='O' AND tgtype=62 AND NOT tgisinternal"),
        {'t': table, 'f': table+'_guard()'}).scalar_one()
    if sealed != 1:
        raise ValueError('Missing archive protection')
    actual = conn.execute(text('SELECT * FROM ' + table)).mappings()
    expected = sorted(expected, key=lambda x:x['source_token'])
    if sorted((dict(row) for row in actual), key=lambda x:x['source_token']) != expected:
        raise ValueError('Archive identity mismatch')
    return state_digest(expected)


def _archive_batch(conn, kind, project, archive, scratch, source, workspace, revision, *, write=False):
    target, registry = _TARGETS[kind]
    from . import normalized_journal_rehearsal as journal
    from .migration_preservation import verified_journal_snapshot
    journal._guard(conn)
    if conn.dialect.name != 'postgresql' or conn.in_nested_transaction():
        raise ValueError('Dedicated local PostgreSQL transaction required')
    if (conn.engine.url.drivername != 'postgresql+psycopg'
            or conn.connection.driver_connection.info.hostaddr != '127.0.0.1'
            or conn.execute(text('SELECT current_user,session_user')).one() != ('diavifin_test','diavifin_test')):
        raise ValueError('Unexpected archive recipe connection')
    mode = conn.execute(text("SELECT current_setting('transaction_read_only')")).scalar_one()
    if mode != ('off' if write else 'on'):
        raise ValueError('Invalid archive transaction mode')
    if write:
        if not conn.execute(text('SELECT pg_try_advisory_xact_lock(17462108, 501)')).scalar_one():
            raise ValueError('Another publication is in progress')
        conn.execute(text('LOCK TABLE pilot_bridge.projection_manifest, pilot_bridge.source_map, '
                          'core.company, core.fiscal_year, core.period, ' + target + ' '
                          'IN SHARE ROW EXCLUSIVE MODE NOWAIT'))
        if conn.execute(text('SELECT to_regclass(:t) IS NOT NULL'), {'t': registry}).scalar_one():
            raise ValueError('Projection identity registry already exists')
    with verified_journal_snapshot(archive, scratch, source, workspace, revision) as (snap, _, evidence):
        result = project(conn, snap, workspace, write)
        return dict(**result, archive_sha256=evidence['archive_sha256'],
                    source_sha256=evidence['source_sha256'], source_revision=revision)


def _recipe_engine(engine):
    """Refuse other endpoints before opening a database connection."""
    url = engine.url
    if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1'
            or url.drivername != 'postgresql+psycopg' or url.host != '127.0.0.1'
            or url.database != 'diavifin_test_rc301_v4_migration' or url.query
            or url.username != 'diavifin_test' or not url.port or not 1024 <= url.port <= 65535
            or any(os.getenv(k) for k in ('PGHOSTADDR','PGSERVICE','PGOPTIONS'))):
        raise ValueError('Dedicated local archive recipe required')


def verify(engine, kind, project, archive, scratch, source, workspace, expected_revision):
    _recipe_engine(engine)
    with engine.begin() as conn:
        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        return _archive_batch(conn, kind, project, archive, scratch, source, workspace, expected_revision)


def publish(engine, kind, project, archive, scratch, source, workspace, expected_revision, *,
            confirm_disposable=False):
    if confirm_disposable is not True or engine.dialect.name != 'postgresql':
        raise ValueError('Explicit disposable PostgreSQL recipe confirmation required')
    args = (kind, project, archive, scratch, source, workspace, expected_revision)
    _recipe_engine(engine)
    with engine.begin() as conn:
        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
        written = _archive_batch(conn, *args, write=True)
    engine.dispose()
    try:
        checked = verify(engine, *args)
        if checked != written:
            raise ValueError('Reopened archive batch differs from committed proof')
    except Exception as exc:
        raise RuntimeError('Archive batch committed but unverified. Quarantine the disposable target. Do not retry.') from exc
    return dict(**checked, publication_committed=True, fresh_connection_verified=True,
                source_of_truth='pilot_register')

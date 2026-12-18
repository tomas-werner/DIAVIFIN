"""Durable journal recipe restricted to a dedicated disposable local database.

The pilot remains authoritative. Never use as a production publisher.
The only public entry accepts a private authenticated archive and frozen copy.
No HTTP route, grants, official posting, or automatic deletion on failure.
"""
from sqlalchemy import text
from . import normalized_journal_rehearsal as j, unified_read as reader
from . import journal_persistence_readback as readback


def _seal_bank_map(conn, state, plan, company, ids, line_map):
    """Bind the normalized draft to its pilot ID in the journal savepoint."""
    j._guard(conn)
    if conn.dialect.name != 'postgresql' or not conn.in_nested_transaction():
        raise ValueError('Dedicated PostgreSQL savepoint required')
    rows = readback._bank_identities(conn, state, plan, company, ids, line_map)
    table = readback.BANK_MAP
    conn.execute(text(f"""CREATE TABLE {table} (
        workspace_id text NOT NULL, company_id bigint NOT NULL, source_revision integer NOT NULL,
        source_sha256 text NOT NULL, source_reconciliation_id text NOT NULL CHECK (source_reconciliation_id <> ''),
        target_reconciliation_id bigint NOT NULL, source_transaction_id text NOT NULL,
        target_transaction_id bigint NOT NULL, source_line_id text NOT NULL, target_line_id bigint NOT NULL,
        PRIMARY KEY (workspace_id, source_reconciliation_id), UNIQUE (company_id, target_reconciliation_id),
        FOREIGN KEY (workspace_id,company_id,source_revision,source_sha256)
            REFERENCES {j.HISTORY_TABLE}(workspace_id,company_id,source_revision,source_state_sha256),
        FOREIGN KEY (workspace_id,source_line_id) REFERENCES {j.LINE_MAP}(workspace_id,source_line_id),
        FOREIGN KEY (company_id,target_line_id) REFERENCES {j.LINE_MAP}(company_id,target_line_id),
        FOREIGN KEY (company_id,target_transaction_id) REFERENCES treasury.bank_transaction(company_id,id),
        FOREIGN KEY (company_id,target_reconciliation_id) REFERENCES treasury.reconciliation(company_id,id)
    )"""))
    conn.execute(text('REVOKE ALL ON ' + table + ' FROM PUBLIC'))
    if rows:
        cols = readback.BANK_COLS
        conn.execute(text('INSERT INTO ' + table + ' (' + ','.join(cols) + ') VALUES ('
                          + ','.join(':' + k for k in cols) + ')'), rows)
    conn.execute(text('CREATE TRIGGER journal_identity_immutable BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON '
                      + table + ' FOR EACH STATEMENT EXECUTE FUNCTION ' + j.MAP_GUARD + '()'))
    return readback._verify_bank_map(conn, rows)


def _stage_snapshot(conn,state,workspace,revision,manifest):
    """Private transaction helper, also exercised with synthetic fixtures.

    The caller owns the outer transaction. The savepoint rolls back every
    staged object on failure. Synthetic manifests do not authenticate history.
    """
    j._guard(conn)
    if conn.dialect.name!='postgresql' or conn.in_nested_transaction():
        raise ValueError('Dedicated PostgreSQL outer transaction required')
    if conn.execute(text("SELECT current_setting('transaction_read_only')")).scalar_one()!='off':
        raise ValueError('Writable disposable transaction required')
    # Serialize cooperating publishers without waiting. The table locks also
    # exclude concurrent direct writes to the manifest and journal tables.
    # A conflict or stale repeatable-read snapshot must fail, not retry silently.
    if not conn.execute(text('SELECT pg_try_advisory_xact_lock(17462108, 501)')).scalar_one():
        raise ValueError('Journal recipe already in progress')
    conn.execute(text('LOCK TABLE pilot_bridge.projection_manifest, '+j.ENTRY+','+j.LINE+','+j.RECON+
        ' IN SHARE ROW EXCLUSIVE MODE NOWAIT'))
    j._empty(conn);j._mapping_registry_absent(conn);j._history_registry_absent(conn)
    if conn.execute(text('SELECT to_regclass(:name) IS NOT NULL'), {'name': readback.BANK_MAP}).scalar_one():
        raise ValueError('Bank allocation identity registry must not preexist')
    history=j.validate_history_manifest(manifest,state,workspace,revision)
    plan=j.prepare(state,workspace,revision)
    readback._bank_sources(state, plan)
    baseline=reader.read_verified(conn,state,workspace,revision)
    company=conn.execute(text('SELECT company_id FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),
        {'w':workspace}).scalar_one()
    ids=dict(conn.execute(text('SELECT source_id,target_id FROM pilot_bridge.source_map WHERE workspace_id=:w AND source_revision=:r'),
        {'w':workspace,'r':revision}).all())
    with conn.begin_nested():
        hp=j._stage_history_manifest(conn,state,workspace,revision,manifest)
        entries,lines,bank=j._stage(conn,plan,company,ids)
        conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
        j.verify(conn,entries,lines);j.verify_bank(conn,bank)
        mp=j._rehearse_mapping_registry(conn,plan,company,ids,bind_history=True)
        binding=j._verify_history_mapping_binding(conn,manifest,workspace,revision)
        em,lm=j._resolve_source_mapping(conn,plan,company,ids)
        bank_digest = _seal_bank_map(conn, state, plan, company, ids, lm)
        seal=dict(singleton=1,workspace_id=workspace,company_id=company,source_revision=revision,
            source_sha256=plan['source_sha256'],entry_count=len(em),line_count=len(lm),
            mapping_sha256=j._registry_digest(em,lm))
        rows=[dict(workspace_id=workspace,company_id=company,manifest_sha256=manifest['manifest_sha256'],**r)
            for r in history]
        j._verify_mapping_registry(conn,em,lm);j._verify_registry_seal(conn,seal)
        j._verify_history_rows(conn,rows)
        j.verify(conn,entries,lines);j.verify_bank(conn,bank)
        if not (hp['history_seal_verified'] and mp['registry_seal_verified'] and binding['history_mapping_fk_verified']):
            raise ValueError('Incomplete journal persistence proof')
    # Internal cleanup/readback context only. Never return IDs from public API.
    return dict(plan=plan,company=company,ids=ids,baseline=baseline,entries=entries,lines=lines,
        bank=bank,bank_mapping_sha256=bank_digest,entry_map=em,line_map=lm,seal=seal,history=rows)


def publish_from_archive(engine,archive,scratch,source,workspace,expected_revision,*,start_revision=0,confirm_disposable=False):
    """Commit a single sealed draft snapshot ONLY on the isolated PG recipe.

    Explicit confirmation and existing normalized projection are mandatory.
    The archive context finishes its integrity checks before the SQL commit.
    After commit, independently reopen and verify from the authenticated archive.
    Failure after commit is reported distinctly and requires discarding or
    quarantining the disposable target; it is not an automatic rollback.
    """
    from .migration_preservation import verified_journal_snapshot
    if confirm_disposable is not True or engine.dialect.name!='postgresql':
        raise ValueError('Explicit disposable PostgreSQL recipe confirmation required')
    try:
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            j._guard(conn)
            with verified_journal_snapshot(archive,scratch,source,workspace,expected_revision,
                    start_revision=start_revision) as (snap,manifest,evidence):
                staged=_stage_snapshot(conn,snap['workspaces'][workspace]['state'],workspace,expected_revision,manifest)
                seal=staged['seal']
    except Exception:
        # Database context rolls back failures before commit. If the
        # connection fails during COMMIT, outcome can be uncertain; never
        # promise rollback or retry automatically.
        raise
    try:
        engine.dispose()
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            result=readback.verify_from_archive(conn,archive,scratch,source,workspace,expected_revision,
                start_revision=start_revision)
            if (result['mapping_sha256']!=seal['mapping_sha256'] or
                result['entry_rows_verified']!=seal['entry_count'] or
                result['line_rows_verified']!=seal['line_count'] or
                result['bank_mapping_sha256'] != staged['bank_mapping_sha256'] or
                result['bank_source_ids_verified'] != len(staged['bank']) or
                any(result['archive_handoff'][k]!=evidence[k] for k in ('archive_sha256','source_sha256','history_manifest_sha256'))):
                raise ValueError('Committed journal proof mismatch')
    except Exception as exc:
        raise RuntimeError('Disposable journal committed but readback failed; quarantine or discard target, do not retry publication') from exc
    return dict(scope='durable_single_snapshot_disposable_postgresql',publication_committed=True,
        fresh_connection_readback_verified=True,entry_rows_persisted=result['entry_rows_verified'],
        line_rows_persisted=result['line_rows_verified'],bank_rows_persisted=result['bank_rows_verified'],
        source_of_truth='pilot_register',readback=result,official_posting=False,
        historical_approval_transferred=False,production_authorized=False)

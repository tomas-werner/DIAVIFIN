"""Retain typed source facts separately from imported draft metadata.

Only the private, disposable projection owns this evidence. No reader grant,
approval, activation, role or additional business row is derived from it.
"""

from collections import Counter
import os

from sqlalchemy import text

from .normalized_bridge import VALUE_COLUMNS

PARTY = 'operations.party'

ORIGIN_TABLES = frozenset(t for t, columns in VALUE_COLUMNS.items() if 'source_type' in columns) | {'accounting.journal'}
KINDS = ('manual', 'api', 'calculated', 'import')

# The source map already binds each source ID to one table, SQL ID and hash.
# Keep this table private to the operator. No change to the business schema.
DDL = """
CREATE TABLE pilot_bridge.source_provenance (
    workspace_id text NOT NULL,
    source_id text NOT NULL,
    source_revision integer NOT NULL CHECK (source_revision >= 0),
    company_id bigint NOT NULL REFERENCES core.company(id),
    target_table text NOT NULL,
    target_id bigint NOT NULL,
    party_active boolean,
    original_kind text,
    PRIMARY KEY (workspace_id, source_id),
    UNIQUE (target_table, target_id),
    FOREIGN KEY (workspace_id, source_id)
        REFERENCES pilot_bridge.source_map(workspace_id, source_id),
    CHECK (party_active IS NULL OR target_table = 'operations.party'),
    CHECK (party_active IS NOT NULL OR original_kind IS NOT NULL),
    CHECK (original_kind IS NULL OR original_kind IN ('manual','api','calculated','import')
        OR (original_kind = 'matching_v4' AND target_table = 'operations.payment_allocation'))
)
"""


def prepare(records, base_rows, company):
    """Keep explicit source facts, including False. Never infer missing values."""
    rows = []
    for row in base_rows:
        table, sid = row['table'], row['source_id']
        if table not in ORIGIN_TABLES:
            continue
        form, source = records[sid]
        if form != table or source.get('deleted') or source.get('company') != company:
            raise ValueError('Périmètre de provenance source incorrect.')
        v = source['values']
        active = v.get('active') if table == PARTY else None
        kind = v.get('source_type')
        if active == '':
            active = None
        if kind == '':
            kind = None
        if active is None and kind is None:
            continue
        if active is not None and type(active) is not bool:
            raise ValueError('Statut actif du tiers non booléen.')
        # The matching service emits a pilot-only kind. Never write it to
        # the core.source_kind enum of the imported draft.
        matching = table == 'operations.payment_allocation' and kind == 'matching_v4'
        if kind is not None and (type(kind) is not str or (kind not in KINDS and not matching)):
            raise ValueError('Origine de saisie inconnue.')
        rows.append(dict(source_id=sid, target_table=table, party_active=active, original_kind=kind))
    return rows


def counts(rows):
    fields = Counter()
    for row in rows:
        if row['party_active'] is not None:
            fields[PARTY + '.active'] += 1
        if row['original_kind'] is not None:
            fields[row['target_table'] + '.source_type'] += 1
    return dict(fields)


def insert(conn, rows, ids, company, workspace, revision):
    if not rows:
        return
    if conn.dialect.name == 'postgresql':
        if (os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1'
                or not conn.in_transaction() or not conn.scalar(text("""
                    SELECT current_database() ~ '^diavifin_test_[A-Za-z0-9_]+$'
                       AND to_regclass('public.pilot_records') IS NULL
                       AND NOT EXISTS (SELECT 1 FROM pilot_bridge.projection_manifest)
                """))):
            raise ValueError('Conservation des origines réservée à une base jetable vide.')
        conn.execute(text(DDL))
    elif conn.dialect.name != 'sqlite' or not conn.in_transaction():
        raise ValueError('Transaction de recette requise.')
    # The SQLite test adapter supplies its own in-memory table.
    conn.execute(text("""
        INSERT INTO pilot_bridge.source_provenance
            (workspace_id, source_id, source_revision, company_id,
             target_table, target_id, party_active, original_kind)
        VALUES (:workspace, :source_id, :revision, :company,
                :target_table, :target_id, :party_active, :original_kind)
    """), [dict(r, workspace=workspace, revision=revision, company=company,
                target_id=ids[r['source_id']]) for r in rows])


def verify(conn, records, base_rows, source_company, ids, company, workspace, revision):
    """Read the whole single-workspace table, so scope changes cannot hide rows."""
    rows = prepare(records, base_rows, source_company)
    exists = ("SELECT to_regclass('pilot_bridge.source_provenance') IS NOT NULL"
              if conn.dialect.name == 'postgresql' else
              "SELECT count(*) FROM pilot_bridge.sqlite_master WHERE name='source_provenance'")
    if not conn.scalar(text(exists)):
        if rows:
            raise ValueError('Table de provenance source absente.')
        return None
    actual = conn.execute(text("""
        SELECT workspace_id, source_id, source_revision, company_id,
               target_table, target_id, party_active, original_kind
        FROM pilot_bridge.source_provenance
    """)).mappings().all()
    by_id = {r['source_id']: r for r in actual}
    if len(actual) != len(by_id) or set(by_id) != {r['source_id'] for r in rows}:
        raise ValueError('Identités de provenance source divergentes.')
    for row in rows:
        sid = row['source_id']
        expected = dict(row, workspace_id=workspace, source_revision=revision,
                        company_id=company, target_id=ids[sid])
        if dict(by_id[sid]) != expected:
            raise ValueError('Contenu de provenance source divergent.')
    if rows:
        return dict(rows_checked=len(rows), fields=counts(rows))

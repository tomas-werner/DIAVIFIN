"""Static cross-layer audit plus schema drift regressions against disposable SQLite."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sqlalchemy import Column, ForeignKey, Integer, MetaData, Table, create_engine, text
from sqlalchemy.dialects import postgresql
from backend.schema_guard import check_schema, _actual_fk, _expected_fk
from tools.audit_cloud7 import audit, relation_details, build_inventory


def guard_regression():
    metadata = MetaData()
    parent = Table('parent', metadata, Column('id', Integer, primary_key=True))
    child = Table('child', metadata, Column('id', Integer, primary_key=True),
                  Column('parent_id', ForeignKey(parent.c.id), nullable=True))
    engine = create_engine('sqlite://')
    try:
        metadata.create_all(engine)
        with engine.connect() as conn:
            assert check_schema(conn, metadata)['compatible']
        with engine.begin() as conn:
            conn.execute(text('DROP TABLE child'))
            conn.execute(text('CREATE TABLE child (id INTEGER NOT NULL PRIMARY KEY, parent_id INTEGER NOT NULL REFERENCES parent(id) ON UPDATE CASCADE)'))
            try:
                check_schema(conn, metadata)
                raise AssertionError('Incompatible FK or nullability accepted')
            except RuntimeError as exc:
                assert 'required instead of nullable' in str(exc)
                assert 'incompatible foreign key' in str(exc)
    finally:
        engine.dispose()
    dialect = postgresql.dialect()
    fk = next(iter(child.foreign_key_constraints))
    actual = {'constrained_columns': ['parent_id'], 'referred_table': 'parent',
              'referred_columns': ['id'], 'options': {}}
    assert _actual_fk(actual, dialect) == _expected_fk(fk, dialect)
    assert _actual_fk({**actual, 'referred_schema': 'shadow'}, dialect) != _expected_fk(fk, dialect)


def relation_regression():
    inv = build_inventory(False)
    # A reversed target order must not be accepted as a tenant-aligned FK.
    inv.fks.append(('accounting.journal_line', ('company_id', 'account_id'),
                    'accounting.account', ('id', 'company_id')))
    _, errors, _ = relation_details(inv)
    assert any('FK company key alignment' in e for e in errors)
    inv = build_inventory(False)
    inv.fks.append(inv.fks[0])
    assert relation_details(inv)[2]


def page_regression():
    # Compare the bindings of the real page factory, never arbitrary file URLs.
    from dataclasses import replace
    from tempfile import TemporaryDirectory
    from backend.web.navigation import PAGES, WORKSPACE
    from backend.web.pages import build_page_router
    from tools.audit_rc312 import audit_ui_assets

    with TemporaryDirectory() as td:
        root = Path(td)
        routes = build_page_router(root).routes
        (root / 'frontend').mkdir()
        for page in PAGES:
            directory = root if page.path == WORKSPACE else root / 'frontend'
            (directory / page.asset).touch()
        assets, errors = audit_ui_assets(routes, root)
        assert not errors and len(assets) == len(PAGES), errors
        _, errors = audit_ui_assets(routes[:-1], root)
        assert errors == ['Missing UI route: ' + routes[-1].path]
        _, errors = audit_ui_assets([*routes, routes[-1]], root)
        assert errors == ['Duplicate UI route: ' + routes[-1].path]
        wrong = (replace(PAGES[0], asset=PAGES[1].asset), *PAGES[1:])
        assert wrong[0].asset != PAGES[0].asset
        _, errors = audit_ui_assets(routes, root, wrong)
        assert len(errors) == 1 and 'UI file differs from catalogue' in errors[0]
        (root / 'DIAVIFIN.html').unlink()
        _, errors = audit_ui_assets(routes, root)
        assert errors == ['Missing UI asset: DIAVIFIN.html']


def main():
    page_regression()
    guard_regression()
    relation_regression()
    report = audit()
    assert report['static_checks_passed'], report['errors']
    assert report['normalized_sql']['tables'] == 150
    assert report['normalized_sql']['foreign_keys'] == 727
    assert report['pilot_tables'] == 19
    assert len(report['relationships']) == 727
    review = report['index_review']
    assert review['new_indexes'] == 36
    assert review['after_uncovered'] < review['before_uncovered']
    assert review['priority_remaining'] == 0
    assert not report['postgresql_executed'] and not report['production_authorized']
    print('PASS Cloud7: full SQL inventory, index coverage, tenant pairing, duplicate checks, API/frontend wiring and schema drift refusal.')


if __name__ == '__main__':
    main()

"""Isolated additive schema, audited receipts and portable encrypted restore.

SQLite default; --postgres requires a fresh local disposable PostgreSQL 16 or 18
database explicitly supplied by the isolated recipe. Never a runtime DSN.
"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from sqlalchemy import create_engine, select, text, insert, delete, update
from sqlalchemy.exc import DBAPIError
from fastapi import HTTPException

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.server import app
from backend import collaboration as c, group_budget_history as h, group_budget_schema as s
from backend.statement_builder import digest
from backend.cloud_backup import snapshot_to_sqlite, publish_verified, parity
from backend.pilot_transfer import exact_schema, fingerprint, verified_source, copy_into
from backend.restore_copy import verify
from backend.archive_key import init_key
from backend.encrypted_backup import provision
from backend.pg_recipe_url import recipe_url
from backend.schema_guard import bootstrap
from tests.test_pilot_transfer_rc14 import sqlite_target

def refuse(fn,kind=ValueError):
    try:fn()
    except kind:return
    raise AssertionError('Invalid operation accepted')

def fixture():
    scope=[dict(workspace_id=w,company_id='company-'+w,budget_scenario_id='b',
        forecast_scenario_id='f',actual_through_period_id='p',budget_scope='working') for w in ('a','b')]
    assumptions=dict(portfolio=dict(members=[dict({k:v for k,v in x.items() if k!='company_id'},revision=1) for x in scope]),
        gross_digest='a'*64,confirm_reciprocity=True,matches=[{'reference':'synthetic'}])
    def report(amount):
        row=dict(horizon='full_horizon',category='charges',budget_entered=amount,
            actual_entered=None,forecast_entered='110',rolling_forecast_entered=None,
            actual_delta=None,forecast_delta='10',rolling_delta=None)
        r=dict(kind='group_budget_adjusted',production_authorized=False,tables=dict(
            Source=[dict(gross_digest='a'*64,reciprocity_declared=True)],
            Members=[dict(x,revision=1) for x in scope],Matches=[{'reference':'synthetic'}],
            GrossGroupTotals=[dict(row,budget_entered='100')],NetGroupTotals=[row]))
        r['digest']=digest(r);return r
    return scope,assumptions,report

def permission_check(engine,table):
    # The role is created inside a rollback-only transaction, scoped to this
    # fresh local recipe cluster. Exercise actual permission errors, not only
    # privilege metadata. The owner is never used as runtime evidence.
    with engine.connect() as conn:
        tx=conn.begin()
        try:
            conn.execute(text('CREATE ROLE diavifin_group_history_recipe NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'))
            conn.execute(text('GRANT USAGE ON SCHEMA public TO diavifin_group_history_recipe'))
            conn.execute(text('GRANT SELECT, INSERT ON pilot_group_budget_snapshots, pilot_admin_events TO diavifin_group_history_recipe'))
            conn.execute(text('SET LOCAL ROLE diavifin_group_history_recipe'))
            for name in (h.TABLE,'pilot_admin_events'):
                for privilege in ('SELECT','INSERT'):
                    assert conn.execute(text('SELECT has_table_privilege(current_user,:name,:priv)'),dict(name=name,priv=privilege)).scalar_one()
                for privilege in ('UPDATE','DELETE','TRUNCATE'):
                    assert not conn.execute(text('SELECT has_table_privilege(current_user,:name,:priv)'),dict(name=name,priv=privilege)).scalar_one()
            assert conn.execute(select(table.c.version_no)).scalars().all()
            for sql in ('UPDATE pilot_group_budget_snapshots SET payload=payload','DELETE FROM pilot_group_budget_snapshots',
                        'DELETE FROM pilot_admin_events','TRUNCATE pilot_group_budget_snapshots'):
                sp=conn.begin_nested()
                try:
                    refuse(lambda:conn.execute(text(sql)),DBAPIError)
                finally:sp.rollback()
        finally:tx.rollback()

def reopen(engine):
    # Drop pooled connections before the independent snapshot check.
    engine.dispose()
    return s.verify_candidate_engine(engine)


def main(postgres=False):
    # The version check must stay explicit: no implicit acceptance of untested majors.
    for version in (160000,160012,169999,180000,180007,189999):
        assert s.supported_recipe_version(version),version
    for version in (150999,159999,170000,179999,190000,200000,True,None,'180007',180007.0):
        assert not s.supported_recipe_version(version),version
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);scratch=root/'scratch';repo=root/'repo'
        scratch.mkdir(mode=0o700);repo.mkdir(mode=0o700)
        engine=None;target=None
        with patch.dict(os.environ,{'DIAVIFIN_ARCHIVE_KEY_FILE':str(root/'archive.key'),
            'DIAVIFIN_BACKUP_KEY_FILE':str(root/'backup.key'),'DIAVIFIN_CLOUD_MIRROR':'0'},clear=False):
            init_key();provision()
            try:
                if postgres:
                    if os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1':raise ValueError('Explicit recipe required')
                    u=recipe_url(os.environ['DIAVIFIN_TEST_DATABASE_URL'])
                    if u.host not in ('127.0.0.1','localhost','::1'):raise ValueError('Local test cluster required')
                    engine=create_engine(u,hide_parameters=True)
                else:engine=sqlite_target(root/'source.sqlite3')
                with engine.begin() as conn:
                    if postgres:
                        from sqlalchemy import inspect
                        assert conn.execute(text('SELECT current_database()')).scalar_one()==u.database
                        assert not inspect(conn).get_table_names(schema='public')
                    else:conn.exec_driver_sql('BEGIN IMMEDIATE')
                    c.meta.create_all(conn)
                    exact_schema(conn)
                    conn.execute(insert(c.users).values(id='actor',login='synthetic-recipe',name='Synthetic',
                        password='not-an-authentication-fixture',admin=False,active=True))
                    conn.execute(insert(c.sessions).values(digest='f'*64,user_id='actor',expires=2000000000))
                    old={t.name:fingerprint(conn,t) for t in c.meta.sorted_tables}
                    candidate=s.migrate_candidate(conn)
                    assert len(c.meta.tables)==19 and len(candidate.tables)==20
                    assert old=={t.name:fingerprint(conn,t) for t in c.meta.sorted_tables}
                    refuse(lambda:exact_schema(conn))
                    table=candidate.tables[h.TABLE];scope,assumptions,report=fixture()
                    r1=report('90');r2=report('80')
                    one=h.append_audited(conn,table,assumptions,r1,'Synthetic V1',0,r1['digest'],'actor')
                    two=h.append_audited(conn,table,assumptions,r2,'Synthetic V2',1,r2['digest'],'actor')
                    assert two['previous_digest']==one['receipt_digest']
                    assert h.verify_audit(conn,table,scope)==2
                    refuse(lambda:h.append_audited(conn,table,assumptions,r2,'stale',0,r2['digest'],'actor'),HTTPException)
                # A legacy restart cannot silently adopt the candidate.
                refuse(lambda:bootstrap(engine,c.meta),RuntimeError)
                with engine.connect() as conn:
                    refuse(lambda:s.verify_existing_candidate(conn))
                assert reopen(engine)==dict(tables_verified=20,group_budget_versions_verified=2,
                    production_authorized=False,operational_activation=False)
                if postgres:permission_check(engine,table)
                snap=scratch/'snapshot.sqlite3';archive=repo/'snapshot.dfb';restored=scratch/'restored.sqlite3'
                with engine.connect() as conn:
                    original=fingerprint(conn,table)
                    result=snapshot_to_sqlite(conn,snap,metadata=candidate)
                assert len(result['tables'])==20 and result['tables'][h.TABLE]==2
                assert result['tables']['pilot_sessions']==0 and result['integrity']['group_budget_versions_verified']==2
                publish_verified(snap,repo/'stage.dfb',restored,archive,result,scratch,metadata=candidate)
                target=sqlite_target(scratch/'copy.sqlite3')
                with verified_source(restored,scratch=scratch,metadata=candidate) as (src,proof):
                    assert proof['group_budget_versions_verified']==2
                    assert copy_into(src,target,metadata=candidate)['tables']==result['tables']
                    refuse(lambda:copy_into(src,target,metadata=candidate))
                parity(restored,scratch/'copy.sqlite3',metadata=candidate)
                assert reopen(target)['group_budget_versions_verified']==2
                from backend.pilot_transfer import plan
                from sqlalchemy import inspect
                assert plan(restored,group_history=True)['tables'][h.TABLE]==2
                refuse(lambda:plan(restored))
                empty=sqlite_target(scratch/'rejected.sqlite3')
                try:
                    # A matching schema and perfectly copied bytes alone cannot
                    # establish completeness. Leave the original intact.
                    with target.connect() as src:
                        src.execute(delete(table).where(table.c.version_no==2))
                        refuse(lambda:copy_into(src,empty,metadata=candidate))
                        assert not inspect(empty).get_table_names()
                        src.rollback()
                finally:
                    empty.dispose()
                # The actual copied candidate must refuse legacy bootstrap,
                # including when the history table is missing but markers remain.
                refuse(lambda:bootstrap(target,c.meta),RuntimeError)
                with target.begin() as conn:
                    conn.exec_driver_sql('DROP TABLE pilot_group_budget_snapshots')
                refuse(lambda:bootstrap(target,c.meta),RuntimeError)
                refuse(lambda:reopen(target))
                with target.connect() as src:
                    refuse(lambda:s.verify_receipts(src,c.meta))
                with engine.connect() as conn:
                    assert fingerprint(conn,table)==original
                    assert conn.execute(select(c.sessions.c.digest)).scalar_one()=='f'*64
                # A missing tail, a modified payload, an absent table, or an
                # extra marker must each be rejected on an independent copy.
                with closing(sqlite3.connect(restored)) as conn:
                    for sql in ('DELETE FROM pilot_group_budget_snapshots WHERE version_no=2',
                                "UPDATE pilot_group_budget_snapshots SET payload='{}' WHERE version_no=1",
                                'DROP TABLE pilot_group_budget_snapshots',
                                "DELETE FROM pilot_admin_events WHERE action='group_budget_snapshot_created'"):
                        conn.execute('BEGIN')
                        try:
                            conn.execute(sql);refuse(lambda:verify(conn))
                        finally:conn.rollback()
                    assert verify(conn)['group_budget_versions_verified']==2
                # A deleted head is not a valid restart, even though its table
                # and the remaining row still match the physical schema.
                with engine.begin() as conn:
                    saved=dict(conn.execute(select(table).where(table.c.version_no==2)).mappings().one())
                    conn.execute(delete(table).where(table.c.version_no==2))
                try:refuse(lambda:reopen(engine))
                finally:
                    with engine.begin() as conn:conn.execute(insert(table).values(**saved))
                assert reopen(engine)['group_budget_versions_verified']==2
                # A missing entire candidate table leaves exactly the 19 legacy
                # tables. The persistent markers must still block startup on
                # PostgreSQL as well as SQLite. Use only this disposable fixture.
                with engine.begin() as conn:
                    saved_rows=[dict(r) for r in conn.execute(select(table)).mappings()]
                    assert len(saved_rows)==2
                    table.drop(conn)
                    assert conn.execute(text(
                        "SELECT count(*) FROM pilot_admin_events WHERE action='group_budget_snapshot_created'")).scalar_one()==2
                try:
                    refuse(lambda:bootstrap(engine,c.meta),RuntimeError)
                    refuse(lambda:reopen(engine))
                    if postgres:
                        from backend.cloud_start import inspect_pilot_target
                        with engine.connect() as conn:
                            with conn.begin():
                                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                                assert inspect_pilot_target(conn)==('incompatible','group_budget_candidate_requires_explicit_verification')
                finally:
                    with engine.begin() as conn:
                        table.create(conn,checkfirst=False)
                        conn.execute(insert(table),saved_rows)
                assert reopen(engine)['group_budget_versions_verified']==2
                with engine.connect() as conn:
                    assert fingerprint(conn,table)==original
                print('PASS candidate 19-to-20 migration, read-only restart preflight, legacy startup refusal, encrypted roundtrip and missing/altered receipt rejection; dialect='+engine.dialect.name)
            finally:
                if target is not None:target.dispose()
                if engine is not None:engine.dispose()

if __name__=='__main__':
    main('--postgres' in sys.argv)

"""CI-only actual PostgreSQL diagnostic. Never uses the user's Neon service."""
import json
import os
from pathlib import Path
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine, inspect, text
from backend.pg_recipe_url import recipe_url
from backend.cloud6_preflight import assess_postgres
from backend.cloud_start import inspect_pilot_target
from tests.test_cloud6_deployment import seed


def main():
    source=os.environ.get('DIAVIFIN_CLOUD6_CI_URL','')
    if not source or os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1':raise SystemExit('Cloud6 CI PostgreSQL fixture absent; not executed.')
    u=recipe_url(source)
    if u.host not in {'127.0.0.1','localhost','::1'} or u.database!='diavifin_test_cloud6_ci':raise SystemExit('CI loopback database only.')
    owner=create_engine(u,hide_parameters=True)
    env={'DIAVIFIN_DB_MODE':'postgresql','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_DATABASE_URL':source}
    try:
        with owner.connect() as conn:
            assert not inspect(conn).get_table_names()
            assert inspect_pilot_target(conn)==('empty','empty_pilot_candidate')
            assert conn.execute(text("SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'")).scalar_one()==0
        # Rehearse misleading empty public schema in a transaction that rolls
        # back. No normalized tables or real data are created or migrated.
        with owner.connect() as conn:
            tx=conn.begin()
            try:
                conn.execute(text('CREATE SCHEMA core'))
                assert not inspect(conn).get_table_names(schema='public')
                assert inspect_pilot_target(conn)==('incompatible','separate_non_pilot_schemas')
            finally:tx.rollback()
        with owner.connect() as conn:
            tx=conn.begin()
            try:
                conn.execute(text('CREATE VIEW public.synthetic_guard_view AS SELECT 1 AS value'))
                assert not inspect(conn).get_table_names(schema='public')
                assert inspect_pilot_target(conn)==('incompatible','nonempty_public_schema')
            finally:tx.rollback()
        r=assess_postgres(env);assert not r['diagnostic_passed'] and r['schema']=='empty_or_incomplete'
        with owner.connect() as conn:assert not inspect(conn).get_table_names(),'Diagnostic created objects'
        with tempfile.TemporaryDirectory() as td:seed(Path(td),source)
        with owner.connect() as conn:
            conn.execute(text('SET TRANSACTION READ ONLY'))
            assert inspect_pilot_target(conn)==('compatible','pilot_schema_verified')
            assert conn.execute(text("SELECT current_setting('transaction_read_only')")).scalar_one()=='on'
        with owner.begin() as conn:
            conn.execute(text("CREATE ROLE cloud6_reader LOGIN PASSWORD 'synthetic-cloud6-reader-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"))
            conn.execute(text('GRANT USAGE ON SCHEMA public TO cloud6_reader'))
            conn.execute(text('GRANT SELECT ON ALL TABLES IN SCHEMA public TO cloud6_reader'))
        reader=u.set(username='cloud6_reader',password='synthetic-cloud6-reader-only').render_as_string(hide_password=False)
        r=assess_postgres({**env,'DIAVIFIN_DATABASE_URL':reader})
        assert r['diagnostic_passed'] and r['checks']['read_only_transaction'] and r['coverage']['workspaces']==2 and not r['tls_pilot_authorized'] and not r['production_authorized'],json.dumps(r)
        assert not assess_postgres(env)['checks']['role_not_elevated']
        print('PASS real PostgreSQL diagnostic: empty database unmodified, exact schema, MFA and explicit grants, non-elevated role, read-only transaction, no production authorization.')
    finally:owner.dispose()

if __name__=='__main__':main()

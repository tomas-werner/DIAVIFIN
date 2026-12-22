"""Read-only assessment of a separately provisioned PostgreSQL service account.

No bootstrap or server startup. No application data in output.
"""

import argparse
import json
import os
import re
import sys
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def profile(env):
    for flag in ("REQUIRE_MFA", "REQUIRE_READ_POLICY", "REQUIRE_WRITE_POLICY"):
        if env.get("DIAVIFIN_" + flag) != "1":
            raise ValueError("Missing mandatory access policy")
    for flag in (
        "SYNTHETIC_PILOT",
        "HOSTED_NEON_RECIPE",
        "ALLOW_DISPOSABLE_PG_TEST",
        "ENABLE_NORMALIZED_RECIPE",
        "ENABLE_LEDGER_PROJECTION",
    ):
        if env.get("DIAVIFIN_" + flag, "0") != "0":
            raise ValueError("Conflicting recipe flag")
    url = make_url(env.get("DIAVIFIN_AUDIT_SERVICE_URL", ""))
    if (
        url.drivername != "postgresql+psycopg"
        or not url.username
        or not url.password
        or not re.fullmatch(r"[A-Za-z0-9.-]+", url.host or "")
        or "-pooler" in url.host.lower()
        or not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", url.database or "")
        or url.database.startswith("diavifin_test_")
        or url.database in ("postgres", "template0", "template1")
        or url.query.get("sslmode") != "verify-full"
        or url.query.get("channel_binding") != "require"
        or set(url.query) - {"sslmode", "sslrootcert", "channel_binding"}
        or any(not isinstance(value, str) for value in url.query.values())
    ):
        raise ValueError("Explicit, verified service connection required")
    return url


def inspect_service(conn, url):
    from .postgres_readiness import inspect_runtime

    # Must be the first SQL operation. inspect_runtime sets transaction read only.
    report = inspect_runtime(conn, url.database)
    checks = dict(
        schema_and_role=report["recipe_runtime_ready"],
        pg18=report["server_version_num"] // 10000 == 18,
        tls=bool(conn.connection.driver_connection.pgconn.ssl_in_use),
    )
    checks["read_only"] = conn.scalar(text("SHOW transaction_read_only")) == "on"
    checks["no_role_switch"] = not conn.scalar(
        text("""
        SELECT EXISTS (SELECT FROM pg_catalog.pg_roles r WHERE r.rolname <> session_user
                       AND pg_has_role(session_user,r.oid,'SET'))""")
    )
    checks["no_definer_execution"] = not conn.scalar(
        text("""
        SELECT EXISTS (SELECT FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
           WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog','information_schema')
             AND has_schema_privilege(session_user,n.oid,'USAGE')
             AND has_function_privilege(session_user,p.oid,'EXECUTE'))""")
    )
    checks["no_user_schema_create"] = not conn.scalar(
        text("""
        SELECT EXISTS (SELECT FROM pg_catalog.pg_namespace n WHERE n.nspname !~ '^pg_'
            AND has_schema_privilege(session_user,n.oid,'CREATE'))""")
    )
    checks["no_indirect_write"] = not conn.scalar(
        text("""
        SELECT EXISTS (SELECT FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='public' AND ((c.relkind IN ('v','m','f') AND
              has_table_privilege(session_user,c.oid,'INSERT,UPDATE,DELETE'))
           OR (c.relname='pilot_workflow_policies' AND has_any_column_privilege(session_user,c.oid,'UPDATE'))))""")
    )
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--connect",
        action="store_true",
        help="Check the configured service with read-only queries",
    )
    args = parser.parse_args()
    checks = {}
    try:
        url = profile(os.environ)
        checks["configuration"] = True
        if args.connect:
            engine = create_engine(
                url,
                hide_parameters=True,
                connect_args={
                    "connect_timeout": 5,
                    "options": "-c default_transaction_read_only=on -c statement_timeout=15000 -c search_path=public",
                },
            )
            try:
                with engine.begin() as conn:
                    checks.update(inspect_service(conn, url))
            finally:
                engine.dispose()
    except Exception as exc:
        checks["completed"] = False
        print(type(exc).__name__, file=sys.stderr)
    print(
        json.dumps(
            dict(
                checks=checks,
                database_checked="read_only" in checks,
                https_verified=False,
                mfa_enrolment_verified=False,
                production_authorized=False,
            )
        )
    )
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())

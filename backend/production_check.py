"""Read-only assessment of a separately provisioned PostgreSQL service account.

No bootstrap or server startup. No application data in output.
"""

import argparse
import json
import os
import re
import sys
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url


def profile(env, *, key="DIAVIFIN_AUDIT_SERVICE_URL"):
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
    url = make_url(env.get(key, ""))
    if (
        url.drivername != "postgresql+psycopg"
        or not url.username
        or not url.password
        or not re.fullmatch(r"[A-Za-z0-9.-]+", url.host or "")
        or url.port is not None and not 1 <= url.port <= 65535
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


def account_checks(conn):
    from .commissioning import coverage

    counts = coverage(conn)
    return {
        "active_administration": counts["active_admins"] > 0,
        "workspace_members": counts["workspaces"] > 0 and counts["active_memberships"] > 0,
        "mfa_registered": counts["active_accounts"] > 0 and not counts["active_without_mfa"],
        "explicit_grants": counts["active_memberships"] > 0 and not (
            counts["missing_read_policies"] or counts["missing_write_policies"]
        ),
        "separate_budget_actors": counts["workspaces"] > 0 and not counts["workspaces_without_budget_path"],
    }


def inspect_service(conn, url, *, accounts=True):
    from .postgres_readiness import inspect_runtime

    # Must be the first SQL operation. inspect_runtime sets transaction read only.
    report = inspect_runtime(conn, url.database)
    checks = dict(
        schema_and_role=report["recipe_runtime_ready"],
        pg18=report["server_version_num"] // 10000 == 18,
        tls=bool(conn.connection.driver_connection.pgconn.ssl_in_use),
    )
    checks["read_only"] = conn.scalar(text("SHOW transaction_read_only")) == "on"
    from .registry_privileges import isolated_login
    if checks["pg18"]:
        checks.update(isolated_login(conn))
        checks["login_matches"] = conn.scalar(text("SELECT current_user")) == url.username
        checks["dedicated_schema"] = all(
            name.startswith("pg_") or name in {"public", "information_schema"}
            for name in inspect(conn).get_schema_names()
        )
    if all(checks.values()):
        from .pilot_transfer import verify_registry_objects
        verify_registry_objects(conn)
        if accounts:
            checks.update(account_checks(conn))
    return checks


def review_access(kind):
    """Inspect either dedicated login before installing user accounts or starting HTTPS."""
    from .private_registry import database_target, connection_pool
    from .registry_privileges import database_scope

    if kind not in {"service", "loader"}:
        raise ValueError("Unknown registry profile")
    url = database_target(os.environ, loader=kind == "loader")
    engine = connection_pool(url)
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
            with conn.begin():
                if kind == "loader":
                    from .registry_onboarding import verify_loader
                    conn.execute(text("SET TRANSACTION READ ONLY"))
                    verify_loader(conn, url)
                elif not all(inspect_service(conn, url, accounts=False).values()):
                    raise ValueError("Unexpected service profile")
                scope = database_scope(conn)
                return dict(profile=kind, registry_grants_verified=True, read_only=True,
                            database_scope=scope, accounts_checked=False, production_authorized=False)
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--access", choices=("service", "loader"),
                       help="Contrôler le profil PostgreSQL avant la préparation des comptes")
    group.add_argument(
        "--connect",
        action="store_true",
        help="Check the configured service with read-only queries",
    )
    args = parser.parse_args()
    checks = {}
    try:
        if args.access:
            print(json.dumps(review_access(args.access)))
            return 0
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
                mfa_enrolment_verified=checks.get("mfa_registered", False),
                production_authorized=False,
            )
        )
    )
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())

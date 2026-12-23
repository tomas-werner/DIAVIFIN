"""One-time account and ACL installation from an offline, blank local registry.

Never loads arbitrary financial workspaces or merges records. Defaults to a
read-only inspection. The loader is deliberately separate from the web service.
"""
import argparse
import json
import os
from pathlib import Path
import sys

from sqlalchemy import inspect, text

from . import collaboration as c
from .pilot_transfer import (
    fingerprint, verified_source, verify_contents, verify_migration_login,
    verify_preinstalled_empty,
)
from .private_host import private_path
from .private_registry import connection_pool, database_target
from .registry_setup import clean_accounts
from .registry_privileges import database_scope


def verify_loader(dst, url, *, apply=False):
    """Check the target inside the caller's read-only audit or installation transaction."""
    info = dst.execute(text("""
        SELECT current_database(), current_user, current_setting('server_version_num')::int / 10000,
               current_schema(), current_setting('server_encoding'), current_setting('transaction_read_only')
    """)).one()
    if (tuple(info) != (url.database, url.username, 18, "public", "UTF8", "off" if apply else "on")
            or not dst.connection.driver_connection.pgconn.ssl_in_use
            or any(not name.startswith("pg_") and name not in ("public", "information_schema")
                   for name in inspect(dst).get_schema_names())):
        raise ValueError("Unexpected registry target")
    verify_migration_login(dst, c.meta)
    verify_preinstalled_empty(dst, c.meta, exclusive=apply)


def install(source, *, apply=False):
    if os.environ.get("DIAVIFIN_DEPLOYMENT_MODE") != "local":
        raise ValueError("Dedicated offline provisioning process required")
    url = database_target(os.environ, loader=True)
    path = private_path(source)
    scratch = private_path(os.environ.get("TMPDIR", ""), directory=True)
    key = private_path(os.environ.get("DIAVIFIN_ARCHIVE_KEY_FILE", ""))
    if scratch in key.parents or scratch in path.parents or path == key:
        raise ValueError("Separate temporary storage required")
    with verified_source(path, scratch=scratch) as (src, _):
        clean_accounts(src)
        engine = connection_pool(url)
        try:
            with engine.begin() as dst:
                if not apply:
                    dst.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
                else:
                    # After waiting for locks, observe the latest committed target.
                    dst.execute(text("SET TRANSACTION ISOLATION LEVEL READ COMMITTED"))
                verify_loader(dst, url, apply=apply)
                scope = database_scope(dst)
                if apply:
                    for table in c.meta.sorted_tables:
                        if fingerprint(src, table, insert_into=dst) != fingerprint(dst, table):
                            raise ValueError("Registry readback mismatch")
                    clean_accounts(dst)
                    verify_contents(dst)
                    dst.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        finally:
            engine.dispose()
    return dict(tables_checked=19, accounts_installed=apply, read_only=not apply, database_scope=scope,
                business_data_imported=False, production_authorized=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--install-accounts", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(install(args.source, apply=args.install_accounts)))
        return 0
    except Exception as exc:
        print(json.dumps({"error_type": type(exc).__name__, "production_authorized": False}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

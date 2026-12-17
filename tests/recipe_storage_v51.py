"""Private storage for the V5.1 pilot and normalized projection rehearsals."""

from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from sqlalchemy import create_engine
from backend import collaboration as c
from backend.pg_recipe_url import recipe_url, supported_recipe_version

PILOTS = {"v51-load", "v51-sage", "v51-forms"}
PROJECTION = "v51-sage-projection"


def local_url(profile):
    """Only the disposable database generated for this specific recipe."""
    if profile not in PILOTS | {PROJECTION} or os.getenv("DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST") != "1":
        raise RuntimeError("Explicit disposable PostgreSQL recipe required.")
    u = recipe_url(os.getenv("DIAVIFIN_TEST_DATABASE_URL", ""))
    if (
        u.host != "127.0.0.1"
        or u.port is None
        or not 1024 <= u.port <= 65535
        or u.database != "diavifin_test_rc301_" + profile.replace("-", "_")
        or u.username != "diavifin_test"
        or u.query
        or any(os.getenv(k) for k in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS"))
    ):
        raise RuntimeError("Dedicated local database for this recipe required.")
    return u


def checked_target(profile):
    u = local_url(profile)
    probe = create_engine(u, hide_parameters=True, connect_args={"connect_timeout": 5})
    try:
        with probe.connect() as conn:
            # Check the client endpoint. A local Docker port maps to a different
            # address inside the isolated container.
            peer = conn.connection.driver_connection.info.hostaddr
            db, user, version, schema = conn.exec_driver_sql(
                "SELECT current_database(), current_user, current_setting('server_version_num')::int, "
                "current_schema()"
            ).one()
            if (
                (db, user, peer, schema) != (u.database, u.username, u.host, "public")
                or not supported_recipe_version(version)
            ):
                raise RuntimeError("Unexpected disposable PostgreSQL server.")
            if profile in PILOTS:
                if conn.exec_driver_sql(
                    "SELECT EXISTS (SELECT 1 FROM pg_class WHERE relnamespace='public'::regnamespace)"
                ).scalar_one():
                    raise RuntimeError("Empty PostgreSQL pilot required.")
            elif conn.exec_driver_sql(
                "SELECT EXISTS (SELECT 1 FROM core.organization) OR "
                "EXISTS (SELECT 1 FROM ledger_projection.snapshot) OR "
                "to_regnamespace('pilot_bridge') IS NOT NULL"
            ).scalar_one():
                raise RuntimeError("Unused normalized target required.")
    finally:
        probe.dispose()
    return u


@contextmanager
def isolated_pilot(profile, postgres):
    if not __debug__ or profile not in PILOTS or c._engine is not None:
        raise RuntimeError("Start a fresh Python process with assertions enabled.")
    with (
        TemporaryDirectory() as td,
        patch.dict(os.environ, DIAVIFIN_RECIPE_NO_DOTENV="1", DIAVIFIN_CLOUD_MIRROR="0"),
    ):
        if postgres:
            url = checked_target(profile).render_as_string(hide_password=False)
        else:
            url = "sqlite:///" + str(Path(td) / "isolated.sqlite3")
        mode = "postgresql" if postgres else "sqlite"
        os.environ.update(DIAVIFIN_DATABASE_URL=url, DIAVIFIN_DB_MODE=mode)
        try:
            if c.engine().dialect.name != mode:
                raise RuntimeError("Wrong pilot backend.")
            yield mode
        finally:
            if c._engine is not None:
                c._engine.dispose()
                c._engine = None

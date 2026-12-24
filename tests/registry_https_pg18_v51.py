"""End-to-end check with a new loopback-only PG18 cluster. No external target."""
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time

import httpx
import psycopg
from psycopg import sql
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DB = "diavifin_isolated"
ORIGIN = "https://localhost:"
API = "/api/collab"
H = {"X-DIAVIFIN-Request": "workspace"}


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def run(args, *, env=None, ok=True):
    result = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, timeout=100)
    assert (result.returncode == 0) == ok, (args[:3], result.returncode, result.stderr[-350:])
    return result.stdout


def audit_profiles(db):
    from tools.prepare_production_registry import audit_statements
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    for stmt in audit_statements(DB, "diavifin_web", "diavifin_load"):
        cursor = db.execute(stmt)
    rows = [dict(zip([c.name for c in cursor.description], row)) for row in cursor.fetchall()]
    assert len(rows) == 2
    assert all(r["restricted_nologin"] and r["target_connect"] and not r["target_create_or_temp"] for r in rows)
    return {row["profile"]: row for row in rows}


@contextmanager
def live_server(td, api, service, tls, origin):
    with (td / "server.log").open("a") as log:
        proc = subprocess.Popen(api + ["--serve"], cwd=ROOT, env=service, stdout=log, stderr=log)
        try:
            ctx = ssl.create_default_context(cafile=str(tls / "ca.pem"))
            with httpx.Client(base_url=origin, trust_env=False, verify=ctx, timeout=8) as client:
                for _ in range(150):
                    if proc.poll() is not None:
                        raise AssertionError("Private server stopped")
                    try:
                        response = client.get("/api/health")
                        if response.status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(.2)
                else:
                    raise AssertionError("Private server did not start")
                yield client, response, ctx
        finally:
            proc.terminate()
            proc.wait(timeout=15)


def exercise(td, tls, port_pg, owner, owner_pw):
    from tools.prepare_production_registry import statements
    from backend import mfa
    options = dict(host="127.0.0.1", port=port_pg, user=owner, password=owner_pw,
                   sslmode="verify-full", sslrootcert=str(tls / "ca.pem"), channel_binding="require")
    with psycopg.connect(**options, dbname="postgres", autocommit=True) as db:
        assert db.info.server_version // 10000 == 18
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB)))
    keys, scratch, backups = (td / p for p in ("keys", "tmp", "archives"))
    for directory in (keys, scratch, backups):
        directory.mkdir(mode=0o700)
    for name in ("archive", "backup"):
        (keys / (name + ".key")).write_bytes(secrets.token_bytes(32))
    os.environ["DIAVIFIN_ARCHIVE_KEY_FILE"] = str(keys / "archive.key")
    from tests.test_registry_setup_v51 import seed
    (td / "accounts").mkdir(mode=0o700)
    source = td / "accounts" / "users.sqlite3"
    passwords, tokens = seed(source)
    pw, secret = passwords["manager"], tokens["manager"]
    print("PASS offline enrollment of 9 accounts for two independent workspaces", flush=True)
    env = {k:v for k,v in os.environ.items() if not k.startswith(("DIAVIFIN_", "PG"))}
    env.update(DIAVIFIN_ARCHIVE_KEY_FILE=str(keys / "archive.key"), DIAVIFIN_BACKUP_KEY_FILE=str(keys / "backup.key"),
               DIAVIFIN_PRIVATE_KEY_DIR=str(keys), DIAVIFIN_PRIVATE_TLS_DIR=str(tls), TMPDIR=str(scratch),
               DIAVIFIN_DB_MODE="postgresql", DIAVIFIN_REGISTRY_NAME=DB, DIAVIFIN_REQUIRE_MFA="1",
               DIAVIFIN_REQUIRE_READ_POLICY="1", DIAVIFIN_REQUIRE_WRITE_POLICY="1")
    urls = {}
    with psycopg.connect(**options, dbname=DB) as db:
        ddl = list(statements(DB, "diavifin_web", "diavifin_load"))
        for query in ddl:
            db.execute(query)
    with psycopg.connect(**options, dbname=DB) as db:
        initial = audit_profiles(db)
        assert all(r["direct_members"] == 0 and r["other_databases"] == 1
                   and r["with_connect"] == r["with_temp"] == 1 and not r["with_create"]
                   for r in initial.values())
    with psycopg.connect(**options, dbname=DB) as db:
        # Model the administrative grant received by an ordinary CREATEROLE owner.
        db.execute(sql.SQL("GRANT diavifin_web, diavifin_load TO {} WITH ADMIN TRUE, INHERIT FALSE, SET FALSE")
                   .format(sql.Identifier(owner)))
        for group in ("web", "load"):
            login = "login_" + group
            password = secrets.token_urlsafe(38)
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(login), sql.Literal(password)))
            db.execute(sql.SQL("GRANT {} TO {} WITH INHERIT TRUE, SET FALSE").format(
                sql.Identifier("diavifin_" + group), sql.Identifier(login)))
            urls[group] = URL.create("postgresql+psycopg", username=login, password=password, host="127.0.0.1",
                port=port_pg, database=DB, query={k:options[k] for k in ("sslmode","sslrootcert","channel_binding")}
            ).render_as_string(hide_password=False)
    loader = dict(env, DIAVIFIN_DEPLOYMENT_MODE="local", DIAVIFIN_LOADER_URL=urls["load"])
    origin = ORIGIN + str(port())
    service = dict(env, DIAVIFIN_DEPLOYMENT_MODE="tls-registry", DIAVIFIN_SERVICE_URL=urls["web"],
                   DIAVIFIN_REGISTRY_ORIGIN=origin)
    api = [sys.executable, "-m", "backend.private_registry"]
    setup = [sys.executable, "-m", "backend.registry_onboarding", "--source", str(source)]
    access = [sys.executable, "-m", "backend.production_check", "--access"]
    for kind, config in (("service", service), ("loader", loader)):
        result = json.loads(run(access + [kind], env=config))
        assert result["read_only"] and not result["accounts_checked"] and result["registry_grants_verified"]
        assert result["database_scope"]["with_connect"] == result["database_scope"]["with_temp"] == 1
        assert "login_" not in str(result) and DB not in str(result)
    run(access + ["service"], env=dict(service, DIAVIFIN_SERVICE_URL=urls["load"]), ok=False)
    with psycopg.connect(**options, dbname=DB) as db:
        db.execute("REVOKE CONNECT,TEMP ON DATABASE postgres FROM PUBLIC")
    with psycopg.connect(**options, dbname=DB) as db:
        assert all(r["login_members"] == r["owner_admin_only"] == 1 and not r["other_memberships"]
                   and not r["with_connect"] and not r["with_temp"] for r in audit_profiles(db).values())
    print("PASS read-only scope review for NOLOGIN profiles and real logins before loading", flush=True)
    run(api + ["--check"], env=service, ok=False)
    # A changed workspace or a history from a business dossier must never pass.
    import sqlite3
    dirty = td / "changed.sqlite3"
    dirty.write_bytes(source.read_bytes())
    with sqlite3.connect(dirty) as replica:
        replica.execute("UPDATE pilot_workspaces SET revision=1")
    run(setup[:-1] + [str(dirty), "--install-accounts"], env=loader, ok=False)
    dirty.write_bytes(source.read_bytes())
    with sqlite3.connect(dirty) as replica:
        replica.execute("PRAGMA application_id=0")
    run(setup[:-1] + [str(dirty)], env=loader, ok=False)
    run(setup[:-1] + [str(dirty), "--install-accounts"], env=loader, ok=False)
    check = json.loads(run(setup, env=loader))
    assert check["read_only"] and not check["database_scope"]["with_connect"]
    with psycopg.connect(**options, dbname=DB) as db:
        assert db.execute("SELECT count(*) FROM pilot_users").fetchone()[0] == 0
    run(setup + ["--install-accounts"], env=dict(loader, DIAVIFIN_LOADER_URL=urls["web"]), ok=False)
    assert json.loads(run(setup + ["--install-accounts"], env=loader))["accounts_installed"]
    run(setup + ["--install-accounts"], env=loader, ok=False)
    with psycopg.connect(**options, dbname=DB) as db:
        assert db.execute("SELECT count(*) FROM pilot_users").fetchone()[0] == 9
        assert db.execute("SELECT count(*) FROM pilot_sessions").fetchone()[0] == 0
        db.execute("REVOKE diavifin_load FROM login_load")
        db.execute("ALTER ROLE login_load NOLOGIN")
    with psycopg.connect(**options, dbname=DB) as db:
        after = audit_profiles(db)
        assert after["service"]["login_members"] == 1 and after["loader"]["login_members"] == 0
        assert after["loader"]["owner_admin_only"] == 1
    run(access + ["loader"], env=loader, ok=False)
    report = json.loads(run(api + ["--check"], env=service))
    assert report["registry_checked"] and report["certificate_verified"] and not report["https_verified"]
    run(api + ["--check"], env=dict(service, DIAVIFIN_SERVICE_URL=urls["load"]), ok=False)
    run(api + ["--check"], env=dict(service, DIAVIFIN_REQUIRE_MFA="0"), ok=False)
    print("PASS PG18 verified TLS, empty target, restricted one-time account setup, wrong role and MFA refusals", flush=True)
    with live_server(td, api, service, tls, origin) as (client, response, ctx):
        assert response.json()["scope"] == "tls-registry"
        assert json.loads(run(api + ["--health"], env=service))["https_verified"]
        assert client.get("/api/health", headers={"X-Forwarded-Proto":"https"}).status_code == 403
        assert client.get("/api/health", headers={"Origin":"https://other.invalid"}).status_code == 403
        assert client.get("/openapi.json").status_code == 404
        assert client.get(API + "/me").status_code == 401
        assert client.get("/api/public-config").json()["scope"] == "tls-registry"
        credentials = dict(login="manager", password=pw)
        assert client.post(API + "/login", headers=H, json=credentials).status_code == 403
        headers = dict(H, Origin=origin)
        assert client.post(API + "/login", headers=headers, json=credentials).status_code in (401,403)
        credentials["otp"] = mfa.code_at(secret, int(time.time())//30)
        response = client.post(API + "/login", headers=headers, json=credentials)
        assert response.status_code == 200 and "secure" in response.headers["set-cookie"].lower()
        assert client.get(API + "/workspaces").json() == []
        client.headers.update(headers)
        workspaces = client.get(API + "/admin").json()["workspaces"]
        assert len(workspaces) == 2
        assert client.post(API + "/login", headers=headers, json=credentials).status_code == 401
        from tests.test_registry_setup_v51 import exercise_budget
        with ExitStack() as stack:
            clients = {"manager": client}
            for name in ("editor", "checker", "director", "reader", "editor2"):
                user = stack.enter_context(httpx.Client(base_url=origin, trust_env=False,
                                          verify=ctx, timeout=12, headers=headers))
                otp = mfa.code_at(tokens[name], int(time.time()) // 30)
                user.post(API + "/login", json=dict(login=name, password=passwords[name], otp=otp)).raise_for_status()
                clients[name] = user
            wid, receipt = exercise_budget(clients)
    with live_server(td, api, service, tls, origin) as (client, response, ctx):
        assert response.json()["scope"] == "tls-registry"
        # This second user hasn't used an OTP since enrollment.
        name = "checker2"
        client.post(API + "/login", headers=headers, json=dict(
            login=name, password=passwords[name], otp=mfa.code_at(tokens[name], int(time.time()) // 30)
        )).raise_for_status()
        assert client.get(API + "/workspaces/" + wid).status_code == 404
        assert len(client.get(API + "/workspaces").json()) == 1
    print("PASS HTTPS restart with preserved cross-company isolation", flush=True)
    archive = backups / "test.dfb"
    result = json.loads(run(api + ["--backup", str(archive)], env=service))
    assert result["tables"] == 19 and result["backup_verified"]
    run(api + ["--backup", str(archive)], env=service, ok=False)
    from backend.cloud_backup import restore_engine
    from sqlalchemy import create_engine
    restore = "diavifin_test_restore_registry"
    with psycopg.connect(**options, dbname="postgres", autocommit=True) as db:
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(restore)))
    os.environ["DIAVIFIN_BACKUP_KEY_FILE"] = env["DIAVIFIN_BACKUP_KEY_FILE"]
    recovery = create_engine(URL.create("postgresql+psycopg", username=owner, password=owner_pw,
        host="127.0.0.1", port=port_pg, database=restore,
        query={k:options[k] for k in ("sslmode","sslrootcert","channel_binding")}), hide_parameters=True)
    try:
        report = restore_engine(archive, scratch, recovery, restore)
        assert report["postgresql_restore_verified"] and report["readback_match"]
        assert report["tables"]["pilot_sessions"] == 0 and report["tables"]["pilot_users"] == 9
        assert report["tables"]["pilot_workspaces"] == 2 and report["tables"]["pilot_records"] >= 6
        from sqlalchemy import select
        from backend import collaboration as c
        from backend.budget_approval import approval_receipt
        with recovery.connect() as conn:
            dossier = conn.execute(select(c.spaces).where(c.spaces.c.id == wid)).mappings().one()
            proof = approval_receipt(conn, wid, json.loads(dossier["state"]), dossier["company_id"], "sc")
            assert proof["digest"] == receipt
    finally:
        recovery.dispose()
    print("PASS isolated PostgreSQL restoration with 9 accounts, 2 workspaces, budget entries and no sessions", flush=True)
    print("PASS private HTTPS, origin, MFA and replay, budget ACLs, encrypted snapshot and readback", flush=True)


def main():
    os.umask(0o077)
    for name in list(os.environ):
        if name.startswith(("PG", "DIAVIFIN_")) or name == "DATABASE_URL":
            del os.environ[name]
    os.environ["DIAVIFIN_RECIPE_NO_DOTENV"] = "1"
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp).resolve()
        tls = td / "tls"
        tls.mkdir(mode=0o700)
        key, cert = tls / "server.key", tls / "server.pem"
        run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=localhost",
             "-addext","subjectAltName=DNS:localhost,IP:127.0.0.1","-keyout",str(key),"-out",str(cert)])
        (tls / "ca.pem").write_bytes(cert.read_bytes())
        pg, password, owner, port_pg = td / "pg", secrets.token_urlsafe(32), "fixture_owner", port()
        (td / "secret").write_text(password)
        run(["initdb","-D",str(pg),"-U",owner,"--pwfile="+str(td/"secret"),"--auth-host=scram-sha-256",
             "--auth-local=peer","--locale=C","--encoding=UTF8","--no-sync"])
        (pg / "server.key").write_bytes(key.read_bytes())
        (pg / "server.crt").write_bytes(cert.read_bytes())
        ctl = ["pg_ctl", "-D", str(pg)]
        run(ctl + ["-l",str(td/"pg.log"),"-o",f"-h 127.0.0.1 -p {port_pg} -k '' -c ssl=on","-w","start"])
        try:
            exercise(td, tls, port_pg, owner, password)
        finally:
            run(ctl + ["-m","fast","-w","stop"])


if __name__ == "__main__":
    main()

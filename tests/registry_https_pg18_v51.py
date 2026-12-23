"""End-to-end check with a new loopback-only PG18 cluster. No external target."""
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


def seed(source, pw):
    from backend import collaboration as c, mfa
    from backend.server import app
    from fastapi.testclient import TestClient

    os.environ["DIAVIFIN_DATABASE_URL"] = "sqlite:///" + str(source)
    ids = {who: c.create_account(who, "Synthetic " + who, pw, who == "manager")
           for who in ("manager", "editor", "director")}
    a = TestClient(app)
    a.post(API + "/login", headers=H, json=dict(login="manager", password=pw)).raise_for_status()
    wid = a.post(API + "/admin/workspaces", headers=H, json=dict(label="Empty")).json()["id"]
    root = API + "/admin/workspaces/" + wid
    for who, acts in (("editor", ["create", "edit", "submit"]), ("manager", ["review"]), ("director", ["approve"])):
        uid = ids[who]
        if who != "manager":
            a.put(root + "/members", headers=H, json=dict(
                user_id=uid, role="editor" if who == "editor" else "reviewer")).raise_for_status()
        path = root + "/members/" + uid
        a.put(path + "/read-policy", headers=H, json=dict(mode="full")).raise_for_status()
        a.put(path + "/write-policy", headers=H, json=dict(restricted=True, families={"17": acts})).raise_for_status()
    rule = dict(reviewers=[ids["manager"]], approvers=[ids["director"]])
    a.put(root + "/workflow-policy", headers=H, json=dict(
        expected_version=0, reason="Synthetic validation", rules={"planning.scenario": rule})).raise_for_status()
    second = int(time.time()) - 60
    tokens = {name: secrets.token_bytes(20) for name in ids}
    for name, secret in tokens.items():
        mfa.enroll(name, pw, secret, mfa.code_at(secret, second // 30), second)
    c.engine().dispose()
    return root, tokens["manager"]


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
    source = td / "users.sqlite3"
    pw = secrets.token_urlsafe(27)
    workspace, secret = seed(source, pw)
    source.chmod(0o600)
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
    run(api + ["--check"], env=service, ok=False)
    # A changed workspace or a history from a business dossier must never pass.
    import sqlite3
    dirty = td / "changed.sqlite3"
    dirty.write_bytes(source.read_bytes())
    with sqlite3.connect(dirty) as replica:
        replica.execute("UPDATE pilot_workspaces SET revision=1")
    run(setup[:-1] + [str(dirty), "--install-accounts"], env=loader, ok=False)
    assert json.loads(run(setup, env=loader))["read_only"]
    with psycopg.connect(**options, dbname=DB) as db:
        assert db.execute("SELECT count(*) FROM pilot_users").fetchone()[0] == 0
    run(setup + ["--install-accounts"], env=dict(loader, DIAVIFIN_LOADER_URL=urls["web"]), ok=False)
    assert json.loads(run(setup + ["--install-accounts"], env=loader))["accounts_installed"]
    run(setup + ["--install-accounts"], env=loader, ok=False)
    with psycopg.connect(**options, dbname=DB) as db:
        assert db.execute("SELECT count(*) FROM pilot_users").fetchone()[0] == 3
        assert db.execute("SELECT count(*) FROM pilot_sessions").fetchone()[0] == 0
    assert json.loads(run(api + ["--check"], env=service))["registry_checked"]
    run(api + ["--check"], env=dict(service, DIAVIFIN_SERVICE_URL=urls["load"]), ok=False)
    run(api + ["--check"], env=dict(service, DIAVIFIN_REQUIRE_MFA="0"), ok=False)
    print("PASS PG18 verified TLS, empty target, restricted one-time account setup, wrong role and MFA refusals", flush=True)
    with (td / "server.log").open("w") as log:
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
                assert client.get(workspace + "/access-matrix").json()["budget_path"]
                assert client.post(API + "/login", headers=headers, json=credentials).status_code == 401
        finally:
            proc.terminate()
            proc.wait(timeout=15)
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
        assert report["tables"]["pilot_sessions"] == 0 and report["tables"]["pilot_users"] == 3
    finally:
        recovery.dispose()
    print("PASS isolated PostgreSQL restoration with 3 accounts and no sessions", flush=True)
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

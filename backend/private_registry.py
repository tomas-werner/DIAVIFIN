"""Private, direct HTTPS launcher for a separately installed PostgreSQL registry.

The default action checks the existing installation. No DDL, role provisioning,
dotenv, migration, proxy trust, automatic public bind or implicit SQLite fallback.
"""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import sys

from sqlalchemy import create_engine

from .db_runtime import runtime_limits
from .private_host import private_path
from .production_check import inspect_service, profile


def database_target(env, *, loader=False):
    key = "DIAVIFIN_LOADER_URL" if loader else "DIAVIFIN_SERVICE_URL"
    for other in ("DATABASE_URL", "PGHOSTADDR", "PGOPTIONS", "PGSERVICE", "PGSERVICEFILE",
                  "PGTARGETSESSIONATTRS", "DIAVIFIN_AUDIT_SERVICE_URL",
                  "DIAVIFIN_SERVICE_URL" if loader else "DIAVIFIN_LOADER_URL"):
        if env.get(other):
            raise ValueError("Conflicting database configuration")
    if any(v and k.startswith("DIAVIFIN_") and k != key and
           (k.endswith("_URL") or k.endswith("_READER_CONFIG")) for k, v in env.items()):
        raise ValueError("Separate registry process required")
    if (env.get("DIAVIFIN_DB_MODE") != "postgresql"
            or env.get("DIAVIFIN_CLOUD_MIRROR", "0") != "0"
            or env.get("DIAVIFIN_BUDGET_READ_PROFILE", "off") != "off"
            or env.get("DIAVIFIN_INTERNAL_PROXY_TOKEN")):
        raise ValueError("Dedicated PostgreSQL configuration required")
    url = profile(env, key=key)
    if (not re.fullmatch(r"diavifin_[a-z][a-z0-9_]{0,52}", url.database)
            or url.database != env.get("DIAVIFIN_REGISTRY_NAME")):
        raise ValueError("Registry name mismatch")
    return url


def service_paths(env):
    if env.get("DIAVIFIN_DEPLOYMENT_MODE") != "tls-registry":
        raise ValueError("Private registry profile required")
    origin = re.fullmatch(r"https://localhost:([1-9][0-9]{3,4})", env.get("DIAVIFIN_REGISTRY_ORIGIN", ""))
    if not origin or not 1024 <= int(origin[1]) <= 65535:
        raise ValueError("Private localhost HTTPS only")
    scratch, keys, tls = dirs = [
        private_path(env.get(k, ""), directory=True) for k in
        ("TMPDIR", "DIAVIFIN_PRIVATE_KEY_DIR", "DIAVIFIN_PRIVATE_TLS_DIR")
    ]
    if any(a == b or a in b.parents or b in a.parents for i, a in enumerate(dirs) for b in dirs[i + 1:]):
        raise ValueError("Separate private directories required")
    for key in ("archive", "backup"):
        path = private_path(keys / (key + ".key"))
        if env.get(f"DIAVIFIN_{key.upper()}_KEY_FILE") != str(path):
            raise ValueError("Dedicated key paths required")
    return dict(port=int(origin[1]), scratch=scratch, cert=private_path(tls / "server.pem"),
                key=private_path(tls / "server.key"), ca=private_path(tls / "ca.pem"))


def verify_tls_config(paths):
    """Exercise the local certificate, private key, trust chain and hostname.

    Memory BIOs perform a real TLS handshake without opening any socket. This
    is a certificate preflight, not proof that the deployed listener is live.
    """
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(paths["cert"], paths["key"])
    client_ctx = ssl.create_default_context(cafile=str(paths["ca"]))
    client_in, client_out, server_in, server_out = (ssl.MemoryBIO() for _ in range(4))
    client = client_ctx.wrap_bio(client_in, client_out, server_hostname="localhost")
    server = server_ctx.wrap_bio(server_in, server_out, server_side=True)
    complete = [False, False]
    for _ in range(16):
        for i, peer in enumerate((client, server)):
            if not complete[i]:
                try:
                    peer.do_handshake()
                    complete[i] = True
                except ssl.SSLWantReadError:
                    pass
        if all(complete):
            return
        outgoing = client_out.read(), server_out.read()
        if not any(outgoing):
            break
        if outgoing[0]:
            server_in.write(outgoing[0])
        if outgoing[1]:
            client_in.write(outgoing[1])
    raise ValueError("Incomplete private TLS certificate verification")


def connection_pool(url):
    options = runtime_limits().engine_options(url)
    options["connect_args"]["options"] += " -c search_path=public -c row_security=off"
    return create_engine(url, **options)


def checked_engine(*, maintenance=False):
    """The service uses the same pool it inspected, never a bootstrap connection."""
    from .deployment import settings
    from .preflight import check
    from .pilot_transfer import verify_contents

    url = database_target(os.environ)
    paths = service_paths(os.environ)
    if not settings.registry or settings.origin != os.environ["DIAVIFIN_REGISTRY_ORIGIN"]:
        raise ValueError("Unexpected deployment configuration")
    checks = check()
    if not (checks["archive_key_available"] and checks["independent_backup_key_available"]):
        raise ValueError("Independent keys required")
    if not maintenance:
        if not (checks["runtime_ready"] and checks["ocr_french_english_ready"]):
            raise ValueError("Runtime unavailable")
        verify_tls_config(paths)
    engine = connection_pool(url)
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
            with conn.begin():
                report = inspect_service(conn, url, accounts=not maintenance)
                if not all(report.values()):
                    raise ValueError("Registry access or readiness checks failed")
                if not maintenance:
                    verify_contents(conn)
        return engine
    except Exception:
        engine.dispose()
        raise


def health(paths):
    from .release import RELEASE
    client = http.client.HTTPSConnection("localhost", paths["port"], timeout=5,
                                         context=ssl.create_default_context(cafile=str(paths["ca"])))
    try:
        client.request("GET", "/api/health")
        response = client.getresponse()
        return response.status == 200 and json.loads(response.read(8192)) == {
            "app": "DIAVIFIN", "release": RELEASE, "scope": "tls-registry"
        }
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true")
    group.add_argument("--health", action="store_true")
    group.add_argument("--backup", type=Path, metavar="ARCHIVE.dfb")
    group.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        paths = service_paths(os.environ)
        if args.health:
            ok = health(paths)
            print(json.dumps({"https_verified": ok, "production_authorized": False}))
            return int(not ok)
        if args.serve:
            import uvicorn
            from .server import app
            # The lifespan verifies the DB and account policies before admission.
            server = uvicorn.Server(uvicorn.Config(
                app, host="127.0.0.1", port=paths["port"], proxy_headers=False,
                ssl_certfile=str(paths["cert"]), ssl_keyfile=str(paths["key"]),
                access_log=False, server_header=False, limit_concurrency=24,
                lifespan="on", log_level="warning",
            ))
            server.run()
            return int(not server.started)
        engine = checked_engine(maintenance=bool(args.backup))
        try:
            if args.backup:
                from .cloud_backup import backup_engine
                result = backup_engine(engine, engine.url.database, args.backup, paths["scratch"])
                print(json.dumps({"backup_verified": result["local_decrypt_readback_verified"],
                                  "tables": len(result["tables"]), "production_authorized": False}))
            else:
                print(json.dumps({"registry_checked": True, "read_only": True, "certificate_verified": True,
                                  "https_verified": False,
                                  "production_authorized": False}))
        finally:
            engine.dispose()
        return 0
    except Exception as exc:
        print(json.dumps({"error_type": type(exc).__name__, "production_authorized": False}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

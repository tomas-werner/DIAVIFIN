"""Offline negative cases for SQL ordering, private profile and staged release."""

from pathlib import Path
import json
import sys
import tempfile
import ssl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.production_check import profile
from backend.private_registry import database_target, verify_tls_config
from tools.prepare_production_registry import statements
from tools.frontend_sources import read_sources
from tools import candidate_integrity as ci, migration_versions as mv


def reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("Expected refusal")


def certificate_preflight():
    """Real in-memory TLS with valid and independently invalid certificates."""
    from datetime import datetime, timedelta, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    now = datetime.now(timezone.utc)
    def issue(name, *, issuer=None, expired=False):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        ca = issuer is None
        builder = (x509.CertificateBuilder().subject_name(subject)
                   .issuer_name(subject if ca else issuer[0].subject)
                   .public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(days=3))
                   .not_valid_after(now + timedelta(days=-1 if expired else 2))
                   .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
        if not ca:
            builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        return builder.sign(key if ca else issuer[1], hashes.SHA256()), key

    ca = issue("Synthetic test CA")
    wrong_ca = issue("Untrusted test CA")
    leaf = issue("localhost", issuer=ca)
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        paths = {name:base / name for name in ("cert", "key", "ca")}
        def write(server, authority, *, key=None):
            paths["cert"].write_bytes(server[0].public_bytes(serialization.Encoding.PEM))
            paths["key"].write_bytes((key or server[1]).private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            paths["ca"].write_bytes(authority[0].public_bytes(serialization.Encoding.PEM))

        write(leaf, ca)
        verify_tls_config(paths)
        for invalid, trust in ((issue("wrong.invalid", issuer=ca), ca),
                               (leaf, wrong_ca), (issue("localhost", issuer=ca, expired=True), ca)):
            write(invalid, trust)
            # The old load-only check accepted these three configurations.
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(paths["cert"], paths["key"])
            ssl.create_default_context(cafile=str(paths["ca"]))
            try:
                verify_tls_config(paths)
            except ssl.SSLCertVerificationError:
                pass
            else:
                raise AssertionError("Invalid TLS certificate accepted")
        write(leaf, ca, key=wrong_ca[1])
        try:
            verify_tls_config(paths)
        except ssl.SSLError:
            pass
        else:
            raise AssertionError("Mismatched TLS private key accepted")
    print("PASS offline TLS handshake: trusted localhost, wrong name, wrong CA, expiry and wrong key")


def main():
    certificate_preflight()
    runtime_config = read_sources(ci.ROOT / "frontend")["runtime-config.js"]
    assert "tls-registry" in runtime_config and "Registre privé" in runtime_config
    args = ("diavifin_live", "diavifin_app", "diavifin_loader")
    sql = list(statements(*args))
    assert sum(s.startswith("CREATE TABLE") for s in sql) == 19
    assert sum(s.startswith("CREATE ROLE") and " NOLOGIN " in s for s in sql) == 2
    assert not any(s.startswith(("INSERT ", "DROP ", "DELETE ", "UPDATE ", "COPY ")) for s in sql)
    assert all("pilot_workflow_policies" not in s for s in sql if s.startswith("GRANT UPDATE"))
    for db in ("postgres", "diavifin_test_demo", "diavifin_bad;--", "diavifin_"+"x"*55):
        reject(list, statements(db, *args[1:]))
    reject(list, statements(args[0], args[1], args[1]))
    reject(list, statements(args[0], args[1], "public"))
    env = dict(
        DIAVIFIN_REQUIRE_MFA="1",
        DIAVIFIN_REQUIRE_READ_POLICY="1",
        DIAVIFIN_REQUIRE_WRITE_POLICY="1",
    )
    key = "DIAVIFIN_AUDIT_SERVICE_URL"
    url = "postgresql+psycopg://service:synthetic@db.example.invalid/finance?sslmode=verify-full&channel_binding=require"
    env[key] = url
    assert profile(env).database == "finance"
    runtime = {k:v for k,v in env.items() if k != key}
    runtime.update(DIAVIFIN_SERVICE_URL=url.replace("/finance", "/diavifin_live"),
                   DIAVIFIN_REGISTRY_NAME="diavifin_live",DIAVIFIN_DB_MODE="postgresql")
    assert database_target(runtime).database=="diavifin_live"
    for k,v in (("DIAVIFIN_REGISTRY_NAME","diavifin_other"),("DIAVIFIN_LOADER_URL",url),
                ("DIAVIFIN_DATABASE_URL","sqlite:///fallback.db"),("PGHOSTADDR","127.0.0.1"),
                ("DIAVIFIN_CLOUD_MIRROR","1"),("DIAVIFIN_HOSTED_NEON_RECIPE","1"),
                ("DIAVIFIN_DB_MODE","auto"),("DIAVIFIN_INTERNAL_PROXY_TOKEN","1"*64)):
        reject(database_target, {**runtime, k:v})
    for k in (
        "DIAVIFIN_REQUIRE_MFA",
        "DIAVIFIN_REQUIRE_READ_POLICY",
        "DIAVIFIN_REQUIRE_WRITE_POLICY",
    ):
        reject(profile, {**env, k: "0"})
    reject(profile, {**env, "DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST": "1"})
    for bad in (
        url.replace("verify-full", "require"),
        url.replace("finance", "diavifin_test_fake"),
        url.replace("db.", "db-pooler."),
        url + "&options=bad",
        url.replace("require", "prefer"),
    ):
        reject(profile, {**env, key: bad})
    lock = json.loads((mv.ROOT / mv.LOCK).read_text())
    assert len(lock) == 33 and mv.check_files() == lock[-1]["revision"]
    inputs = [
        dict(order=i, source=r["path"], sha256=r["sha256"])
        for i, r in enumerate(lock, 1)
    ]
    reject(mv.verify, lock, inputs[::-1])
    reject(mv.verify, lock, inputs[:-1])
    inputs[1]["sha256"] = "0" * 64
    reject(mv.verify, lock, inputs)
    result = ci.verify()
    assert result["unchanged"] + result["revised"] + result["consolidated"] == 1306
    assert not result["historical_register_verified"]
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        directory = base / "docs/patrimoine"
        directory.mkdir(parents=True)
        (directory / "BASELINE_ALPHA.sha256").write_bytes(
            (ci.ROOT / "docs/patrimoine/BASELINE_ALPHA.sha256").read_bytes()
        )
        (base / ci.DELTA).write_bytes((ci.ROOT / ci.DELTA).read_bytes())
        reject(ci.verify, base)
    print("PASS 33 SQL revisions, service profile refusals and Alpha delta", result)


if __name__ == "__main__":
    main()

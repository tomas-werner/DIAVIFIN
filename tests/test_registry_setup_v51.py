"""Private offline setup, no network or live configuration. Synthetic identities only."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def refuse(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except HTTPException as exc:
        assert exc.status_code == 503
        return
    except (ValueError, OSError):
        return
    raise AssertionError("Expected refusal")


def seed(source, *, before_mfa=None):
    """Two independent teams, with separate administration and approved-only readers."""
    from backend import mfa, registry_setup as setup
    logins = ["manager", "editor", "checker", "director", "reader",
              "editor2", "checker2", "director2", "reader2"]
    passwords = {name: secrets.token_urlsafe(27) for name in logins}
    answers, hidden = [], []
    for name in logins:
        if name in ("editor", "editor2"):
            answers.append("Company " + name)
        answers.extend([name, "Synthetic " + name])
        hidden.extend([passwords[name]] * 2)
    with patch("builtins.input", side_effect=answers), patch("getpass.getpass", side_effect=hidden):
        result = setup.create_source(source, workspaces=2, reader=True)
    assert result["workspaces"] == 2 and result["accounts"] == result["mfa_pending"] == 9
    assert not result["ready_for_loader_check"] and not result["production_authorized"]
    assert source.stat().st_mode & 0o777 == 0o600
    if before_mfa:
        before_mfa(source)
    tokens = {name: secrets.token_bytes(20) for name in logins}
    old = int(time.time()) - 90
    with setup.local_engine(source, "rw") as engine:
        for name in logins:
            secret = tokens[name]
            mfa.enroll(name, passwords[name], secret, mfa.code_at(secret, old // 30), old, engine=engine)
    stable = source.read_bytes()
    assert setup.inspect_source(source)["ready_for_loader_check"]
    assert stable == source.read_bytes()
    assert all(p.encode() not in stable for p in passwords.values())
    assert all(s not in stable for s in tokens.values())
    return passwords, tokens


def exercise_budget(clients):
    """Run through the API on a disposable copy using the actual prepared ACLs."""
    from decimal import Decimal
    from tests.test_records import row
    a, e, r, d, reader, outside = [clients[k] for k in ("manager", "editor", "checker", "director", "reader", "editor2")]
    base = "/api/collab"
    work = e.get(base + "/workspaces").json()
    assert len(work) == 1
    wid = work[0]["id"]
    url = base + "/workspaces/" + wid
    adm = base + "/admin/workspaces/" + wid
    assert a.get(url).status_code == outside.get(url).status_code == 404
    assert reader.get(url).status_code == 403
    assert e.get(adm + "/access-matrix").status_code == 403
    matrix = a.get(adm + "/access-matrix").json()
    assert matrix["budget_path"] and len(matrix["members"]) == 4
    members = {m["login"]: m for m in matrix["members"]}
    assert all(m["read_explicit"] and m["write_explicit"] and not m["admin"] for m in members.values())
    assert members["reader"]["read"]["approved_only"]
    assert members["reader"]["write"] == {"families": {}, "special": []}
    filtered = url + "/filtered/records?form_code=planning.budget_line"
    assert reader.get(url + "/filtered/records?form_code=accounting.account").status_code == 404
    state = e.get(url).json()["state"]
    assert not state["rows"]
    state["rows"] = {
        "core.company": [row("co", dict(code="SYN", legal_name="Synthetic", currency_code="MAD",
                                        country_code="MA", accounting_standard="CGNC"))],
        "core.fiscal_year": [row("fy", dict(label="2027", start_date="2027-01-01", end_date="2027-12-31"), "co")],
        "core.period": [row("month", dict(fiscal_year_id="fy", period_type="month", label="Jan",
                                        start_date="2027-01-01", end_date="2027-01-31"), "co", "fy")],
        "core.project": [row("project", dict(code="P", name="Synthetic project", status="planned",
                                start_date="2027-01-01", end_date="2027-12-31"), "co")],
        "core.cost_center": [row("centre", dict(code="C", name="Synthetic centre", active=True), "co")],
        "accounting.account": [row("cost", dict(code="6121000000", name="Synthetic cost",
                                    account_class="6", nature="expense", active=True), "co")],
    }
    # Setting up the reference data is a separate, explicit grant, removed immediately after use.
    assert e.put(url, json=dict(revision=0, state=state)).status_code == 403
    original = members["editor"]["write"]
    acl = adm + "/members/" + members["editor"]["id"] + "/write-policy"
    a.put(acl, json=dict(restricted=True, families={"01": ["create"], "02": ["create"]})).raise_for_status()
    e.put(url, json=dict(revision=0, state=state)).raise_for_status()
    a.put(acl, json=dict(restricted=True, **original)).raise_for_status()
    state = e.get(url).json()["state"]
    state["rows"]["planning.scenario"] = [row("sc", dict(code="S", label="Budget", revision=1,
        scenario_type="base", start_date="2027-01-01", end_date="2027-01-31"), "co", "fy")]
    e.put(url, json=dict(revision=1, state=state)).raise_for_status()
    request = dict(revision=2, scenario_id="sc", plan_type="budget", lines=[
        dict(month="2027-01", account_code="6121000000", project_code="P", cost_center_code="C",
             debit="125.34", credit="0", justification="Test")])
    preview = e.post(url + "/budget-builder/monthly-preview", json=request)
    preview.raise_for_status()
    assert preview.json()["can_create"]
    e.post(url + "/budget-builder/monthly-create-drafts",
           json=dict(request, digest=preview.json()["digest"])).raise_for_status()
    assert reader.get(filtered).json()["total"] == 0

    def transition(who, action, revision, status=200):
        choice = dict(revision=revision, scenario_id="sc")
        preview = who.post(url + "/budget-approval/preview", json=choice)
        preview.raise_for_status()
        result = who.post(url + "/budget-approval/action",
                          json=dict(choice, action=action, digest=preview.json()["digest"]))
        assert result.status_code == status, (action, result.status_code, result.text[:200])

    transition(e, "submit", 3)
    transition(e, "review", 4, 403)
    transition(d, "review", 4, 403)
    transition(r, "review", 4)
    transition(r, "approve", 5, 403)
    assert reader.get(filtered).json()["total"] == 0
    transition(d, "approve", 5)
    receipt = d.post(url + "/budget-approval/receipt", json=dict(revision=6, scenario_id="sc")).json()
    assert receipt["historical_approval_recorded"] and len(receipt["timeline"]) == 3
    assert [t["actor_id"] for t in receipt["timeline"]] == [members[k]["id"] for k in ("editor","checker","director")]
    data = reader.get(filtered).json()
    assert data["total"] == 1 and set(data["rows"][0]) == {"amount", "plan_type", "currency_code"}
    assert Decimal(data["rows"][0]["amount"]) == Decimal("125.34")
    assert outside.get(filtered).status_code == 404
    a.put(adm + "/members", json=dict(user_id=members["reader"]["id"], role="none")).raise_for_status()
    assert reader.get(filtered).status_code == 404
    print("PASS separate administrator, cross-company denial, three budget actors, filtered reader and revocation", flush=True)
    return wid, receipt["digest"]


def main():
    for key in list(os.environ):
        if key.startswith(("DIAVIFIN_", "PG")) or key == "DATABASE_URL":
            del os.environ[key]
    os.environ.update(DIAVIFIN_RECIPE_NO_DOTENV="1", DIAVIFIN_REQUIRE_MFA="1",
                      DIAVIFIN_REQUIRE_READ_POLICY="1", DIAVIFIN_REQUIRE_WRITE_POLICY="1")
    from backend import registry_setup as setup
    from backend.registry_onboarding import clean_accounts
    from backend.pilot_transfer import verified_source
    from backend.archive_key import init_key
    from tools.prepare_production_registry import audit_statements
    args = ("diavifin_here", "diavifin_runtime", "diavifin_load")
    plan = list(audit_statements(*args))
    assert "has_database_privilege" in plan[-1] and "pg_auth_members" in plan[-1]
    assert all(not q.startswith(("CREATE ", "ALTER ", "DROP ", "REVOKE ", "GRANT ")) for q in plan)
    refuse(list, audit_statements(args[0], args[1], args[1]))
    with tempfile.TemporaryDirectory() as td:
        root = Path(td).resolve()
        src, keys = root / "data", root / "keys"
        src.mkdir(mode=0o700)
        key = init_key(keys / "archive.key")
        os.environ["DIAVIFIN_ARCHIVE_KEY_FILE"] = str(key)
        source = src / "roster.sqlite3"
        with patch.dict(os.environ, {"DIAVIFIN_SERVICE_URL": "postgresql://unused"}):
            refuse(setup.create_source, source)
        with patch.object(sys, "argv", ["setup", "--source", str(source), "--create"]), \
                redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            assert setup.main() == 1
        assert not source.exists()
        with patch("builtins.input", side_effect=["admin", "Test", "Test", "ADMIN"]), \
                patch("getpass.getpass", return_value=secrets.token_urlsafe(27)):
            refuse(setup.create_source, source)
        assert not list(src.iterdir())
        with patch("builtins.input", side_effect=["admin", "Test"]), \
                patch("getpass.getpass", side_effect=[secrets.token_urlsafe(27), secrets.token_urlsafe(27)]):
            refuse(setup.create_source, source)
        assert not list(src.iterdir())

        def pending(path):
            with verified_source(path, scratch=root) as (conn, _):
                refuse(clean_accounts, conn)
            with patch.object(sys, "argv", ["setup", "--source", str(path)]), redirect_stdout(StringIO()) as out:
                assert setup.main() == 1
            assert json.loads(out.getvalue())["mfa_pending"] == 9

        passwords, tokens = seed(source, before_mfa=pending)
        refuse(setup.create_source, source)
        with verified_source(source, scratch=root) as (conn, _):
            clean_accounts(conn)
        with patch.dict(os.environ, {"DIAVIFIN_ARCHIVE_KEY_FILE": str(init_key(keys / "different.key"))}):
            refuse(setup.inspect_source, source)
        with patch.object(sys, "argv", ["setup", "--source", str(source), "--check"]), \
                redirect_stdout(StringIO()) as out:
            assert setup.main() == 0
            assert "manager" not in out.getvalue() and "Company" not in out.getvalue()
        link = src / "alias.sqlite3"
        link.symlink_to(source)
        refuse(setup.inspect_source, link)
        bad = src / "modified.sqlite3"
        for change in (
            "UPDATE pilot_workspaces SET revision=1",
            "DELETE FROM pilot_read_policies",
            """UPDATE pilot_read_policies SET policy='{"mode":"full","forms":{},"approved_only":true,"edit_snapshot":null}'""",
            """UPDATE pilot_write_policies SET policy='{"families":{},"special":["imports"]}'
               WHERE user_id IN (SELECT id FROM pilot_users WHERE login='reader')""",
            "UPDATE pilot_workflow_policies SET reason='Unexpected change'",
            "UPDATE pilot_users SET admin=1",
            "PRAGMA application_id=0",
            "CREATE VIEW unexpected AS SELECT id FROM pilot_users",
            """CREATE TRIGGER unexpected AFTER UPDATE ON pilot_users
               BEGIN SELECT 1; END""",
        ):
            bad.write_bytes(source.read_bytes())
            bad.chmod(0o600)
            with sqlite3.connect(bad) as db:
                db.execute(change)
            db.close()
            refuse(setup.inspect_source, bad)
            if change.startswith(("CREATE VIEW", "CREATE TRIGGER")):
                # The shared restoration guard must refuse before any write.
                try:
                    with verified_source(bad, scratch=root):
                        raise AssertionError("Unexpected SQLite behaviour accepted")
                except ValueError:
                    pass
            elif ("pilot_read_policies SET" in change or "pilot_write_policies SET" in change
                    or change.startswith("PRAGMA application_id")):
                with verified_source(bad, scratch=root) as (conn, _):
                    refuse(clean_accounts, conn)

        # A valid-looking registry with an erased preparation marker must not
        # bypass the exact initial role checks at installation.
        bad.write_bytes(source.read_bytes())
        with sqlite3.connect(bad) as db:
            db.execute("PRAGMA application_id=0")
            db.execute("""UPDATE pilot_write_policies SET policy='{"families":{},"special":["imports"]}'
                WHERE user_id IN (SELECT id FROM pilot_users WHERE login='reader')""")
        db.close()
        with verified_source(bad, scratch=root) as (conn, _):
            refuse(clean_accounts, conn)
        print("PASS offline accounts, two workspaces, mandatory MFA, role separation, atomic creation and read-only checks")
        from fastapi.testclient import TestClient
        from backend.server import app
        from backend import collaboration as c, mfa
        copy = root / "isolated.sqlite3"
        copy.write_bytes(source.read_bytes())
        os.environ["DIAVIFIN_DATABASE_URL"] = "sqlite:///" + str(copy)
        clients = {}
        for name in ("manager", "editor", "checker", "director", "reader", "editor2"):
            client = clients[name] = TestClient(app, headers={"X-DIAVIFIN-Request": "workspace"})
            client.post("/api/collab/login", json=dict(login=name, password=passwords[name],
                         otp=mfa.code_at(tokens[name], int(time.time()) // 30))).raise_for_status()
        exercise_budget(clients)
        for client in clients.values():
            client.close()
        c.engine().dispose()


if __name__ == "__main__":
    main()

"""Checks shared by the ten-digit rehearsal and its disposable SQL profile."""

from copy import deepcopy
from unittest.mock import patch

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend import account_code_policy as policy
from backend import code_policy_projection as codes
from backend import cutover_readiness, unified_read
from backend import party_account_links as links
from backend import unified_projection as unified
from tests.test_records import row


def reference_fixture(snapshot, with_policy):
    """Independent historical lengths, one parent and an explicit advance account."""
    state = deepcopy(snapshot["state"])
    src = state["rows"]
    state["rows"] = {k: src[k] for k in ("core.company", "accounting.account", "operations.party")}
    target = state["rows"]
    accounts = target["accounting.account"]
    by_id = {r["id"]: r["values"] for r in accounts}
    by_id["receivable"].update(code="34210000", parent_id="group")
    by_id["sales"].update(code="71110000")
    target["operations.party"][0]["values"]["code"] = "000001"
    accounts.append(
        row(
            "group",
            {"code": "3421", "name": "Group", "account_class": "3", "nature": "asset", "active": True},
            "co",
        )
    )
    accounts.append(
        row(
            "advance",
            {
                "code": "44210000",
                "name": "Advance",
                "account_class": "4",
                "nature": "liability",
                "auxiliary_type": "customer",
                "active": True,
            },
            "co",
        )
    )
    if with_policy:
        p = deepcopy(src[policy.FORM][0])
        p["values"].update(general_length=8, party_length=6)
        p["values"]["receipt_digest"] = policy.seal(p["values"])
        target[policy.FORM] = [p]
        v = {
            "engine": links.ENGINE,
            "party_id": "customer",
            "account_id": "advance",
            "party_code": "000001",
            "account_code": "44210000",
            "purpose": "customer_advance",
            "source_reference": "Synthetic advance",
            "author_id": "synthetic",
            "source_revision": snapshot["revision"] - 1,
        }
        v["digest"] = links.seal(v)
        target[links.FORM] = [row("link", v, "co")]
    return state


def preview(snapshot, wid, check):
    rev = snapshot["revision"]
    legacy = reference_fixture(snapshot, False)
    historic = reference_fixture(snapshot, True)
    no_rule = unified.prepare(legacy, wid, rev)
    check(
        "no_rule_inferred", not no_rule["code_policy_rows"] and "account_code_policy" not in no_rule["report"]
    )
    other = unified.prepare(historic, wid, rev)
    check(
        "separate_historical_lengths_and_explicit_link",
        [r["table"] for r in other["code_policy_rows"]] == [codes.POLICY, codes.LINK]
        and other["report"]["coverage"]["unmapped"] == 0,
    )
    inventory = cutover_readiness.inventory(snapshot["state"], wid, rev)
    check(
        "inventory_covers_policy",
        inventory["totals"]["projection_candidate"] == 13
        and inventory["rows_by_form"][policy.FORM] == {"projection_candidate": 1},
    )

    def reject(name, state, edit):
        modified = deepcopy(state)
        edit(modified["rows"])
        try:
            unified.prepare(modified, wid, rev)
        except ValueError:
            check(name, True)
        else:
            raise AssertionError(name)

    def reseal(rows, **kwargs):
        val = rows[policy.FORM][0]["values"]
        val.update(**kwargs)
        val["receipt_digest"] = policy.seal(val)

    main = snapshot["state"]

    def omit_return(rows):
        ack = next(
            r
            for r in rows["imports.batch"]
            if r["values"]["target_code"] == "integration.sage_reconciliation.rc281"
        )
        ack["values"]["source_document_id"] = "unmapped"

    reject("unmapped_return_refused", main, omit_return)
    reject("missing_policy_for_attested_batch", main, lambda r: r.pop(policy.FORM))
    reject("wrong_policy_digest", main, lambda r: r[policy.FORM][0]["values"].update(receipt_digest="0" * 64))
    reject("different_sealed_rule_from_batch", main, lambda r: reseal(r, source_reference="Other"))
    reject("wrong_company_policy", main, lambda r: r[policy.FORM][0].update(company="elsewhere"))
    reject("duplicate_policy", main, lambda r: r[policy.FORM].append(dict(r[policy.FORM][0], id="dup")))
    reject("future_policy", historic, lambda r: reseal(r, source_revision=rev))
    reject(
        "short_postable_code", historic, lambda r: r["accounting.account"][1]["values"].update(code="7111")
    )
    reject("implicit_parent", historic, lambda r: r["accounting.account"][0]["values"].pop("parent_id"))
    reject(
        "non_ascii_party_code",
        main,
        lambda r: r["operations.party"][0]["values"].update(code="０００００００００１"),
    )
    reject("numeric_party_code", main, lambda r: r["operations.party"][0]["values"].update(code=1))
    reject("tampered_extra_link", historic, lambda r: r[links.FORM][0]["values"].update(party_code="000002"))


def extra_fixture(engine, target, snapshot, wid, check):
    # Exercise actual SQL inside a real transaction, then discard this second
    # dataset before the main ten-digit example is committed.
    class DiscardFixture(Exception):
        pass

    original = unified.migration.verify
    for configured in (False, True):

        def inspect(conn, plan, ids, company, configured=configured, **kw):
            original(conn, plan, ids, company, **kw)
            installed = conn.exec_driver_sql(
                "SELECT to_regclass('pilot_bridge.account_code_policy') IS NOT NULL"
            ).scalar_one()
            if not configured:
                check("legacy_sql_has_no_rule", not installed)
            else:
                assert installed
                actual = conn.exec_driver_sql("""
                    SELECT q.general_length,q.party_length,p.code,a.code,x.purpose,x.source_party_id,x.source_account_id
                    FROM pilot_bridge.account_code_policy q JOIN pilot_bridge.party_account_link x USING(company_id)
                    JOIN operations.party p ON p.id=x.party_id AND p.company_id=x.company_id
                    JOIN accounting.account a ON a.id=x.account_id AND a.company_id=x.company_id""").one()
                check(
                    "historical_lengths_and_advance_sql",
                    tuple(actual) == (8, 6, "000001", "44210000", "customer_advance", "customer", "advance"),
                )
            raise DiscardFixture

        with patch.object(unified.migration, "verify", inspect):
            try:
                unified.apply_synthetic(
                    reference_fixture(snapshot, configured), wid, snapshot["revision"], target
                )
            except DiscardFixture:
                pass
            else:
                raise AssertionError("Secondary rehearsal was not discarded")
        with engine.connect() as conn:
            assert conn.exec_driver_sql(
                "SELECT to_regnamespace('pilot_bridge') IS NULL AND NOT EXISTS (SELECT FROM core.organization)"
            ).scalar_one()


def readback(conn, snapshot, wid, cid, check):
    state, rev = snapshot["state"], snapshot["revision"]
    source = state["rows"][policy.FORM][0]
    got = dict(
        conn.execute(text("SELECT * FROM pilot_bridge.account_code_policy WHERE company_id=:c"), {"c": cid})
        .mappings()
        .one()
    )
    key = got.pop("id")
    check(
        "policy_fields_exact_after_commit",
        got
        == dict(
            source["values"], company_id=cid, workspace_id=wid, projected_revision=rev, source_id=source["id"]
        ),
    )
    actual = conn.execute(
        text("""SELECT target_table,target_id,source_status,row_sha256 FROM pilot_bridge.source_map
        WHERE workspace_id=:w AND source_id=:s AND source_revision=:r"""),
        {"w": wid, "s": source["id"], "r": rev},
    ).one()
    check(
        "policy_mapping_exact",
        tuple(actual) == (codes.POLICY, key, source["status"], unified.legacy.sha(source)),
    )
    proof = unified_read.read_verified(conn, state, wid, rev)
    check(
        "independent_unified_read",
        proof["evidence"]["account_code_policy"]["rows_verified"] == 1
        and proof["evidence"]["account_code_policy"]["triggers_verified"] == 8
        and proof["evidence"]["source_map_rows"] == 10
        and proof["journal_total"] == 2
        and not proof["production_authorized"]
        and not proof["complete_migration"],
    )


def constraints(engine, snapshot, wid, cid, check):
    # All attempts (including valid inserts) are rolled back.
    with engine.connect() as conn:

        def rejected(name, query, code="23514", **params):
            try:
                with conn.begin_nested():
                    conn.execute(text(query), {"c": cid, **params})
            except DBAPIError as exc:
                check(name, getattr(exc.orig, "sqlstate", None) == code)
            else:
                raise AssertionError(name)

        account = """INSERT INTO accounting.account(company_id,code,name,account_class,nature)
                     VALUES (:c,:n,'Sample','6','expense')"""
        party = """INSERT INTO operations.party(company_id,code,legal_name,is_customer,account_id)
                   SELECT :c,:n,'Sample',true,id FROM accounting.account WHERE company_id=:c AND code='3421000000'"""
        for name, value in (
            ("short", "6111"),
            ("long", "61110000000"),
            ("non_ascii", "６１１１００００００"),
        ):
            rejected("sql_account_" + name, account, n=value)
        rejected("sql_party_short", party, n="000002")
        rejected("sql_party_non_ascii", party, n="０００００００００２")
        rejected(
            "sql_account_renumbering",
            "UPDATE accounting.account SET code='7111000001' WHERE company_id=:c AND code='7111000000'",
        )
        rejected("sql_party_renumbering", "UPDATE operations.party SET code='0000000002' WHERE company_id=:c")
        rejected(
            "sql_inactive_collective",
            "UPDATE accounting.account SET active=false WHERE company_id=:c AND code='3421000000'",
        )
        rejected(
            "sql_wrong_collective",
            "UPDATE operations.party SET account_id=(SELECT id FROM accounting.account WHERE company_id=:c AND code='7111000000') WHERE company_id=:c",
        )
        rejected(
            "sql_policy_immutable",
            "UPDATE pilot_bridge.account_code_policy SET party_length=8 WHERE company_id=:c",
            "P0001",
        )
        rejected(
            "sql_policy_delete_denied",
            "DELETE FROM pilot_bridge.account_code_policy WHERE company_id=:c",
            "P0001",
        )
        rejected("sql_link_edit_frozen", "DELETE FROM pilot_bridge.party_account_link", "P0001")
        # A second company without a rule keeps its own legacy format.
        foreign = conn.execute(
            text("""INSERT INTO core.company(organization_id,code,legal_name)
            SELECT organization_id,'OTHER51','Other synthetic' FROM core.company WHERE id=:c RETURNING id"""),
            {"c": cid},
        ).scalar_one()
        conn.execute(text(account), {"c": foreign, "n": "6111"})
        check(
            "sql_other_company_keeps_standard",
            conn.execute(
                text("SELECT code FROM accounting.account WHERE company_id=:c"), {"c": foreign}
            ).scalar_one()
            == "6111",
        )
        conn.rollback()

        # Unposted, disposable draft. Roll back even the valid line.
        draft = conn.execute(
            text("""INSERT INTO accounting.journal_entry
          (company_id,journal_id,period_id,entry_number,accounting_date,label)
          SELECT e.company_id,e.journal_id,e.period_id,'TEMP-51',e.accounting_date,'Test'
          FROM ledger_projection.entry e WHERE e.company_id=:c RETURNING id"""),
            {"c": cid},
        ).scalar_one()
        line = """INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,auxiliary_code,label,debit)
          SELECT :c,:entry,1,id,:aux,'Test',1234.56 FROM accounting.account WHERE company_id=:c AND code='3421000000'"""
        rejected("sql_journal_missing_party", line, entry=draft, aux=None)
        rejected("sql_journal_unknown_party", line, entry=draft, aux="0000000999")
        conn.execute(text(line), {"c": cid, "entry": draft, "aux": "0000000001"})
        check(
            "sql_journal_exact_party",
            conn.execute(
                text("SELECT auxiliary_code FROM accounting.journal_line WHERE entry_id=:e"), {"e": draft}
            ).scalar_one()
            == "0000000001",
        )
        conn.rollback()
        conn.execute(text(account), {"c": cid, "n": "6111000000"})
        conn.execute(text(party), {"c": cid, "n": "0000000002"})
        check(
            "sql_valid_new_codes",
            conn.execute(
                text("SELECT count(*) FROM operations.party WHERE company_id=:c AND code='0000000002'"),
                {"c": cid},
            ).scalar_one()
            == 1,
        )
        conn.rollback()
        conn.execute(
            text("""UPDATE pilot_bridge.projection_manifest
              SET summary=jsonb_set(summary,'{rc312_unified,account_code_policy,party_length}','8'::jsonb)
              WHERE company_id=:c"""),
            {"c": cid},
        )
        try:
            unified_read.read_verified(conn, snapshot["state"], wid, snapshot["revision"])
        except ValueError:
            check("sql_changed_manifest_detected", True)
        else:
            raise AssertionError("Altered policy summary accepted")
        conn.rollback()
        conn.exec_driver_sql("ALTER TABLE operations.party DISABLE TRIGGER check_party_codes")
        try:
            unified_read.read_verified(conn, snapshot["state"], wid, snapshot["revision"])
        except ValueError as exc:
            check("inactive_rule_detected", "Contrôles SQL" in str(exc))
        else:
            raise AssertionError("Missing check not detected")
        conn.rollback()

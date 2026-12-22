"""Reconciliation from uploaded source, including negative and non-posting tests."""

import csv
import io
import json
import sys
import tempfile
import zipfile
from copy import deepcopy
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c
from backend.sage_intake import parse, plan
from backend.sage_distribution import diagnose
from backend.sage_reconciliation import analyse, monthly_controls
from tests.test_sage_intake_rc11 import setup, request
from tests.test_sage_distribution_v4 import post, RAW_SALE


CENTRAL = (
    "11110000\t010126\tRAN\t001\tCapital\t\t\t100\t-100\n"
    "51410000\t010126\tRAN\t001\tBanque\t\t100\t\t100\n"
    "51410000\t280226\tBQ 1\t\tCentralisation mois de févr.26\t\t12,34\t\t112,34\n"
    "51410000\t280226\tBQ 1\t\tCentralisation mois de févr.26\t\t\t4,01\t108,33\n"
    "61110000\t010226\tBQ 1\t0003\tSortie\t\t4,01\t\t4,01\n"
    "71110000\t030226\tBQ 1\t0004\tEntrée\t\t\t12,34\t-12,34"
).encode("cp850")

MIXED = CENTRAL + (
    "\n61230000\t020226\tACH\t004\t=Test\t\t5\t\t5\n"
    "44110000\t020226\tACH\t010\t=Test\t\t\t5\t-5\n"
    "44110000\t040226\tOD\t023\tTiers\tA\t2\t\t-3\n"
    "44110000\t040226\tOD\t023\tTiers\tB\t\t2\t-5"
).encode("cp850")


def checks():
    rows = []
    summary, _ = parse(MIXED, "cp850", date(2026, 1, 1), date(2026, 2, 28), detail=rows)
    summary["currency"] = "MAD"
    original = deepcopy(rows)
    assert summary["eligible"]

    def check(s, src):
        return monthly_controls(s, src)[0]

    assert len(check(summary, rows)) == 1
    for overrides in (
        dict(blocking_counts={"RUNNING_BALANCE": 1}),
        dict(currency="EUR"),
        dict(invalid_accounts=["51410000"]),
        dict(period_start="2026-02-02"),
        dict(period_end="2026-02-27"),
        dict(opening_code="BQ 1"),
    ):
        assert not check({**summary, **overrides}, rows)
    for index, change in (
        (2, dict(label="Centralisation mois de mars26")),
        (2, dict(label="Centralisation mois de févr.25")),
        (2, dict(label="Centralisation mois de févr.26 X")),
        (2, dict(date="2026-02-27")),
        (2, dict(account_code="51610000")),
        (2, dict(matching_code="A")),
        (3, dict(piece="ref")),
        (3, dict(credit=0, debit=40100)),
        (4, dict(piece="")),
        (4, dict(account_code="51410000")),
        (5, dict(journal="BQ1")),
        (5, dict(date="2026-01-31")),
        (5, dict(credit=123399)),
    ):
        src = deepcopy(rows)
        src[index].update(change)
        assert not check(summary, src), change
    # A net match with offsetting one-cent differences on both sides must fail.
    src = deepcopy(rows)
    src[2]["debit"] += 100
    src[3]["credit"] += 100
    assert not check(summary, src)
    # A single direction is allowed. Retain the complete referenced group.
    src = [rows[i] for i in (2, 5)]
    assert len(check(dict(summary, lines=2), src)) == 1
    # Never consume a balanced independent entry in the same journal/month.
    src = deepcopy(rows)
    for r in src[-2:]:
        r["journal"] = "BQ 1"
    src[2]["debit"] += 20000
    src[3]["credit"] += 20000
    assert not check(summary, src)

    def evaluate(src):
        groups = []
        diagnose(src, collect=groups.append)
        return analyse(dict(summary, lines=len(src)), src, groups)

    counts, _, by_line, items, review = evaluate(rows)
    assert counts["review_groups"] == 3 and counts["candidate_pairs"] == 1
    assert counts["review_with_matching_code"] == counts["review_without_matching_code"] == 2
    assert set(by_line) == {3, 4, 5, 6} and set(review) == {7, 8, 9, 10}
    assert items[0]["candidate_piece"] == "010" and items[1]["candidate_piece"] == "004"
    assert items[0]["reason"] == "ecarts_opposes_meme_libelle"
    assert items[2]["reason"] == "compte_unique" and rows == original
    # Candidate uniqueness is bilateral. Do not net by day alone.
    for changes in (
        dict(journal="ACH2"),
        dict(date="2026-02-03"),
        dict(account_code="61230000"),
    ):
        src = deepcopy(rows)
        src[7].update(changes)
        assert evaluate(src)[0]["candidate_pairs"] == 0
    assert (
        evaluate(rows + [dict(rows[7], source_line=11, piece="009")])[0][
            "candidate_pairs"
        ]
        == 0
    )
    src = deepcopy(rows)
    src[7]["label"] = "autre"
    assert evaluate(src)[3][0]["reason"] == "ecarts_opposes_libelles_distincts"


def integration():
    with tempfile.TemporaryDirectory() as folder:
        _, _, clients, _, url, _ = setup(folder)
        editor = clients["editor"]
        before = editor.get(url).json()
        for raw in (CENTRAL, MIXED):
            response = request(editor, url, raw=raw).raise_for_status().json()
            s, d = response["summary"], response["distribution"]
            assert s["eligible"] and not d["eligible"]
            assert (
                d["issue_counts"]["CENTRALIZED_JOURNAL"] == 1
                and "GROUP_FIELDS" not in d["issue_counts"]
            )
            assert d["group_diagnostic"]["counts"]["missing_piece_lines"] == 2
            totals = d["reconciliation"]["counts"]
            assert totals["counter_lines"] == 2 and totals["monthly_groups"] == 2
            assert totals["monthly_lines"] == 4 and totals["ordinary_lines"] == 2
            assert totals["missing_lines"] == 0 and totals["review_lines"] == (
                4 if raw == MIXED else 0
            )
            assert (
                d["issue_counts"].get("UNBALANCED_GROUP", 0) == totals["review_groups"]
            )
            post(editor, url, raw, response, 422)

        def export(actor, blob, full="true"):
            return request(
                actor,
                url,
                "diagnostic-export",
                raw=blob,
                preview_id=s["preview_id"],
                revision=s["workspace_revision"],
                include_ledger=full,
            )

        assert export(clients["viewer"], MIXED).status_code == 403
        assert export(clients["outside"], MIXED).status_code == 404
        assert export(editor, MIXED + b"\n").status_code == 409
        with zipfile.ZipFile(io.BytesIO(export(editor, MIXED, "false").content)) as z:
            assert "Grand_livre.csv" not in z.namelist()
        response = export(editor, MIXED).raise_for_status()
        assert response.headers["cache-control"] == "no-store"
        with zipfile.ZipFile(io.BytesIO(response.content)) as z:

            def rows(name):
                return list(
                    csv.DictReader(
                        io.StringIO(z.read(name + ".csv").decode("utf-8-sig")),
                        delimiter=";",
                    )
                )

            ledger = rows("Grand_livre")
            (proof,) = rows("Centralisations")
            assert [int(x["source_line"]) for x in ledger] == list(range(1, 11))
            assert proof["counter_debit"] == proof["detail_credit"] == "12.3400"
            assert proof["counter_credit"] == proof["detail_debit"] == "4.0100"
            assert [x["control_id"] for x in ledger if x["control_id"]] == [
                proof["control_id"]
            ] * 4
            assert ledger[2]["piece"] == "" and ledger[4]["date"] == "2026-02-01"
            assert ledger[4]["piece"] == "0003" and ledger[6]["label"] == "'=Test"
            assert (
                ledger[8]["matching_code"] == "A" and ledger[9]["matching_code"] == "B"
            )
            assert rows("A_verifier") == ledger[6:] and len(rows("Lignes")) == 8
            summary = rows("Synthese")[0]
            assert summary["candidate_pairs"] == "1"
            assert summary["review_with_matching_code"] == summary["review_without_matching_code"] == "2"
        assert editor.get(url).json() == before
        saved = post(editor, url, MIXED, request(editor, url, raw=MIXED).json(), detailed="false")
        history = editor.get(url + "/sage-intake").raise_for_status().json()["receipts"]
        record = editor.get(url + "/sage-intake/receipts/" + saved["batch_id"]).raise_for_status().json()
        assert history[0]["review_at_import"] == record["receipt"]["review_at_import"] == totals
        assert not record["journal"] and record["matches_original"]
        assert all(type(count) is int for count in totals.values())
        assert "Tiers" not in str(record["receipt"]) and "=Test" not in str(record["receipt"])
    c.engine().dispose()
    c._engine = None
    print(
        "PASS Sage monthly control, gross cross-checks, isolated exceptions, protected exports, no postings"
    )


def relettering():
    """Only the exact receipt may resume detail; a changed code never duplicates a balance."""
    with tempfile.TemporaryDirectory() as folder:
        _, _, clients, _, url, _ = setup(folder)
        editor = clients["editor"]
        first = request(editor, url, raw=RAW_SALE).raise_for_status()
        assert first.headers["cache-control"] == "no-store"
        # A session expiring between the first authorization and the workspace
        # lock may not read receipts, preview or persist data.
        original_lock = c.lock_accounts

        def expire(conn, *ids):
            original_lock(conn, *ids)
            conn.execute(c.sessions.update().where(c.sessions.c.user_id.in_(ids)).values(expires=1))

        before = editor.get(url).json()
        with patch.object(c, "lock_accounts", expire):
            assert editor.get(url + "/sage-intake").status_code == 401
            assert request(editor, url, raw=RAW_SALE).status_code == 401
            post(editor, url, RAW_SALE, first.json(), 401, detailed="false")
        assert editor.get(url).json() == before
        saved = post(editor, url, RAW_SALE, first.json(), detailed="false")
        endpoint = url + "/sage-intake/receipts/" + saved["batch_id"]
        original = editor.get(endpoint).raise_for_status()
        assert original.headers["cache-control"] == "no-store"
        assert original.json()["receipt"]["review_at_import"]["review_lines"] == 0
        with patch.object(c, "lock_accounts", expire):
            assert editor.get(endpoint).status_code == 401
        before = editor.get(url).json()
        for code in (b"", b"l1", b"002"):
            alternate = RAW_SALE.replace(b"\tL1\t", b"\t" + code + b"\t", 1)
            alternate = b"\r\n".join(alternate.splitlines()[1:] + alternate.splitlines()[:1])
            result = request(editor, url, raw=alternate).raise_for_status().json()
            s, d = result["summary"], result["distribution"]
            assert s["duplicate_import"] and s["matching_only_change"] and not s["equivalent_export"]
            assert not s["eligible"] and not d["eligible"] and not d["recovery_batch_id"]
            assert d["issue_counts"]["MATCHING_ONLY_CHANGE"] == 1
            assert s["journal_content_sha256"] != first.json()["summary"]["journal_content_sha256"]
            for mode in ("true", "false"):
                post(editor, url, alternate, result, 422, detailed=mode)
        assert editor.get(url).json() == before and editor.get(endpoint).json() == original.json()
        for field in (b"P001", b"Vente"):
            revised = alternate.replace(field, field + b"2")
            other = request(editor, url, raw=revised).raise_for_status().json()["summary"]
            assert other["eligible"] and not other["matching_only_change"]
        # Never backfill an old fingerprint by assuming a group or a balance
        # uniquely identifies the label, original code or number of occurrences.
        legacy = deepcopy(before["state"])
        batch = legacy["rows"]["imports.batch"][0]
        old = json.loads(batch["values"]["mapping"])
        old.pop("journal_without_matching_sha256")
        batch["values"]["mapping"] = c.dumps(old)
        assert plan(legacy, 2, RAW_SALE, "cp850", "period", "RAN")[0]["duplicate_import"]
        exact = request(editor, url, raw=RAW_SALE).raise_for_status().json()
        assert exact["distribution"]["recovery_batch_id"] == saved["batch_id"]
        assert not post(editor, url, RAW_SALE, exact)["balance_created"]
        assert len(editor.get(url).json()["state"]["rows"]["accounting.balance_snapshot"]) == 1
    c.engine().dispose()
    c._engine = None
    print("PASS matching-only changes, session expiry, no reimport and exact recovery")


if __name__ == "__main__":
    checks()
    integration()
    relettering()

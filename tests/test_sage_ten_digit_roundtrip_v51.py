"""Synthetic, local Sage exchange rehearsal; no native Sage access."""

import csv
import copy
import hashlib
import io
import zipfile
import json
from pathlib import Path
import sys
from decimal import Decimal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from backend import collaboration as c, sage_exchange as sx, sage_supervision as ss
from backend.server import app
from tests.test_records import H, row
from tests import code_policy_projection_v51 as policy_tests
from tests.recipe_storage_v51 import isolated_pilot, checked_target, PROJECTION
from backend import account_code_policy, unified_projection as unified


def verify_projection(target, snapshot, wid, plan, receipts, check):
    """Use a separate, pre-provisioned disposable target and read after commit."""
    from sqlalchemy import create_engine, text
    from unittest.mock import patch
    from backend import ledger_bridge

    state, revision = snapshot["state"], snapshot["revision"]
    digest = plan["report"]["source_state_sha256"]
    engine = create_engine(target, hide_parameters=True)
    try:
        # A late readback failure must undo receipts, ledger, seal and references.
        class RejectReadback(Exception):
            pass

        with patch.object(unified.migration, "verify", side_effect=RejectReadback):
            try:
                unified.apply_synthetic(state, wid, revision, target)
            except RejectReadback:
                pass
            else:
                raise AssertionError("Expected transaction rollback")
        with engine.connect() as conn:
            check(
                "late_failure_rolled_back",
                conn.exec_driver_sql(
                    "SELECT NOT EXISTS (SELECT FROM core.organization) "
                    "AND NOT EXISTS (SELECT FROM imports.batch) "
                    "AND NOT EXISTS (SELECT FROM ledger_projection.snapshot) "
                    "AND NOT EXISTS (SELECT FROM ledger_projection.seal) "
                    "AND to_regnamespace('pilot_bridge') IS NULL"
                ).scalar_one(),
            )
        policy_tests.extra_fixture(engine, target, snapshot, wid, check)
        outcome = unified.apply_synthetic(state, wid, revision, target)
        check(
            "committed_synthetic_projection",
            outcome["status"] == "synthetic_import_committed" and outcome["production_authorized"] is False,
        )
        with engine.begin() as conn:
            cid = conn.execute(
                text(
                    "SELECT company_id FROM pilot_bridge.projection_manifest WHERE workspace_id=:w "
                    "AND source_revision=:r AND source_state_sha256=:d"
                ),
                dict(w=wid, r=revision, d=digest),
            ).scalar_one()
            policy_tests.readback(conn, snapshot, wid, cid, check)
            book = ledger_bridge.read_snapshot(conn, wid, revision, digest, cid, 0, 10, plan=plan["ledger"])
            proof = book["reconciliation"]
            check(
                "sealed_ledger_readback",
                proof["status"] == "verified"
                and proof["entry_rows_verified"] == 1
                and proof["line_rows_verified"] == len(book["items"]) == 2
                and not book["official_posting"],
            )
            parties = conn.execute(
                text(
                    "SELECT p.code, a.code FROM operations.party p JOIN accounting.account a "
                    "ON (p.company_id, p.account_id) = (a.company_id, a.id) WHERE p.company_id=:cid"
                ),
                {"cid": cid},
            ).all()
            check("collective_and_party_readback", parties == [("0000000001", "3421000000")])
            rows = conn.execute(
                text(
                    "SELECT m.source_id, b.mapping FROM imports.batch b JOIN pilot_bridge.source_map m "
                    "ON m.target_table='imports.batch' AND m.target_id=b.id WHERE b.company_id=:cid "
                    "AND m.workspace_id=:w AND m.source_revision=:r"
                ),
                dict(cid=cid, w=wid, r=revision),
            ).all()
            check("both_receipts_exact_after_commit", len(rows) == 2 and dict(rows) == receipts)
            replay = ledger_bridge.publish(conn, wid, "co", revision, digest, plan["ledger"])
            check("same_revision_already_published", replay["status"] == "already_published")
        policy_tests.constraints(engine, snapshot, wid, cid, check)
        with engine.connect() as conn:
            check(
                "single_snapshot_no_official_posting",
                conn.exec_driver_sql(
                    "SELECT (SELECT count(*) FROM ledger_projection.snapshot)=1 "
                    "AND (SELECT count(*) FROM ledger_projection.line)=2 "
                    "AND (SELECT count(*) FROM ledger_projection.entry e JOIN accounting.journal j "
                    "ON j.id=e.journal_id AND j.company_id=e.company_id WHERE e.journal_code='VT 1' AND j.code='VT 1')=1 "
                    "AND (SELECT count(*) FROM imports.batch)=2 "
                    "AND NOT EXISTS (SELECT FROM accounting.journal_entry)"
                ).scalar_one(),
            )
    finally:
        engine.dispose()


def main(output=None, postgres=False, projection=False):
    if not __debug__ or (postgres and projection):
        raise RuntimeError("One recipe mode and active assertions are required.")
    if output and output.exists():
        raise FileExistsError("Choose a new private output directory.")
    target = checked_target(PROJECTION) if projection else None
    checks = []

    def check(name, value):
        assert value, name
        checks.append(name)

    with isolated_pilot("v51-sage", postgres) as backend:
        clients = {}
        ids = {}
        password = "Synthetic-recipe-only-1!"
        for role in ("admin", "editor", "viewer", "outside"):
            ids[role] = c.create_account("sage51-" + role, role, password, role == "admin")
            client = TestClient(app)
            client.post(
                "/api/collab/login", headers=H, json={"login": "sage51-" + role, "password": password}
            ).raise_for_status()
            clients[role] = client
        a, e, v, o = [clients[k] for k in ("admin", "editor", "viewer", "outside")]
        res = (
            a.post(
                "/api/collab/admin/workspaces", headers=H, json={"label": "SAGE synthetic 10-digit rehearsal"}
            )
            .raise_for_status()
            .json()
        )
        wid = res["id"]
        url = "/api/collab/workspaces/" + wid
        adm = "/api/collab/admin/workspaces/" + wid
        for role in ("editor", "viewer"):
            a.put(adm + "/members", headers=H, json={"user_id": ids[role], "role": role}).raise_for_status()

        def rr(i, values, year=""):
            return row(i, values, "co", year)

        state = c.empty_state()
        state["rows"] = {
            "core.company": [
                row(
                    "co",
                    dict(
                        code="SYN51",
                        legal_name="Synthetic Sage company",
                        currency_code="MAD",
                        country_code="MA",
                        accounting_standard="CGNC",
                    ),
                )
            ],
            "core.fiscal_year": [
                rr("fy", dict(label="2027", start_date="2027-01-01", end_date="2027-12-31"))
            ],
            "core.period": [
                rr(
                    "jan",
                    dict(
                        fiscal_year_id="fy",
                        period_type="month",
                        label="Jan",
                        start_date="2027-01-01",
                        end_date="2027-01-31",
                    ),
                    "fy",
                )
            ],
            "accounting.account": [
                rr(
                    "receivable",
                    dict(
                        code="3421000000",
                        name="Synthetic customer",
                        account_class="3",
                        nature="asset",
                        active=True,
                        auxiliary_type="customer",
                    ),
                ),
                rr(
                    "sales",
                    dict(
                        code="7111000000",
                        name="Synthetic sale",
                        account_class="7",
                        nature="income",
                        active=True,
                    ),
                ),
            ],
            "operations.party": [
                rr(
                    "customer",
                    dict(
                        code="0000000001",
                        legal_name="Synthetic customer",
                        account_id="receivable",
                        is_customer=True,
                        is_supplier=False,
                    ),
                )
            ],
            "accounting.journal": [rr("vt", dict(code="VT 1", name="Synthetic sales", journal_type="sale"))],
        }
        a.put(url, headers=H, json={"revision": 0, "state": state}).raise_for_status()

        def current():
            return a.get(url).raise_for_status().json()

        def rev():
            return current()["revision"]

        def post(who, path, body, status=200):
            r = who.post(url + path, headers=H, json=body)
            assert r.status_code == status, (path, r.status_code, r.text[:1000])
            return r.json()

        p = dict(
            revision=rev(), general_length=10, party_length=10, source_reference="Synthetic reference only"
        )
        preview = post(a, "/account-code-policy/preview", p)
        check("ten_digit_policy_compatible", preview["can_activate"])
        receipt = post(
            a, "/account-code-policy/activate", dict(p, preview_digest=preview["digest"], confirm=True)
        )
        check(
            "ten_digit_policy_activated",
            receipt["policy"]["general_length"] == receipt["policy"]["party_length"] == 10,
        )
        ledger = "/accounting-ledger"
        exchange = "/sage-exchange"
        request = dict(
            revision=rev(),
            year_id="fy",
            period_id="jan",
            journal_id="vt",
            accounting_date="2027-01-15",
            piece_date="2027-01-15",
            piece_reference="SYN-001",
            entry_number="SYN-001",
            label="Synthetic sale",
            lines=[
                dict(
                    account_id="receivable",
                    label="Receivable",
                    debit="1234.56",
                    credit="0",
                    auxiliary_code="0000000001",
                ),
                dict(account_id="sales", label="Sale", debit="0", credit="1234.56"),
            ],
        )
        for aux in ("", "1", "0000000002"):
            bad = copy.deepcopy(request)
            bad["lines"][0]["auxiliary_code"] = aux
            post(e, ledger + "/entries", bad, 422)
            check("invalid_auxiliary_" + (aux or "missing") + "_atomic", rev() == request["revision"])
        eid = post(e, ledger + "/entries", request)["id"]
        check("draft_not_exportable", e.get(url + exchange).json()["candidate_count"] == 0)
        for who, action in ((e, "submit"), (a, "review"), (a, "approve")):
            post(who, ledger + "/entries/" + eid + "/action", dict(revision=rev(), action=action))
        approved = current()
        before = unified.prepare(approved["state"], wid, approved["revision"])["ledger"]
        body = dict(
            revision=rev(),
            year_id="fy",
            target_dossier="SAGE-FICTIF-51",
            mapping_reference="Synthetic plan only",
            entry_ids=[eid],
            accounts=[
                dict(source_id="receivable", external_code="3421000000"),
                dict(source_id="sales", external_code="7111000000"),
            ],
            journals=[dict(source_id="vt", external_code="VT")],
            confirm_checked_no_duplicate=True,
            confirm_same_auxiliary_codes=True,
        )
        bad = copy.deepcopy(body)
        bad["accounts"][0]["external_code"] = "3421"
        post(e, exchange + "/preview", bad, 422)
        post(e, exchange + "/preview", dict(body, confirm_same_auxiliary_codes=False), 422)
        check("mapping_policy_rejections_atomic", rev() == body["revision"])
        # Only an explicit declaration may pair identical, unique ten-digit codes.
        from base64 import b64encode
        columns = a.get(url + exchange + "/supervision").json()["balance_csv_columns"]
        raw = (";".join(columns)+"\n3421000000;0;0;1234,56;0;1234,56;0\n"
               "7111000000;0;0;0;1234,56;0;1234,56\n").encode()
        balance = dict(revision=rev(), year_id="fy", period_id="jan", target_dossier=body["target_dossier"],
                       confirm_independent=True, confirm_coverage=True, evidence_reference="Synthetic CSV",
                       mapping_reference=body["mapping_reference"], csv_base64=b64encode(raw).decode())
        assert not post(a, exchange+"/balance-preview", balance)["match_on_declared_scope"]
        balance["confirm_identical_codes"]=True
        linked = post(a, exchange+"/balance-preview", balance)
        assert linked["match_on_declared_scope"] and linked["identical_pairs"]==body["accounts"]
        assert rev()==body["revision"] and not linked["official_posting"] and not linked["saved"]
        # Independent nine-column file, including a netted opening and accented text.
        tsv = ("3421000000\t010127\tRAN\tOP\tÀ nouveau\t\t25\t\t25\r\n"
               "3421000000\t010127\tRAN\tOP\tReprise\t\t\t25\t0\r\n"
               "3421000000\t150127\tVT\tV1\tVente\t\t1234,5600\t\t1234,56\r\n"
               "7111000000\t150127\tVT\tV1\tVente\t\t\t1234,56\t-1234,56\r\n")
        def journal(text=tsv, encoding="cp850"):
            data = text.encode({"windows1252":"cp1252", "utf8":"utf-8-sig"}.get(encoding, encoding))
            req = {k:v for k,v in balance.items() if k!="csv_base64"}
            return dict(req, encoding=encoding, opening_code="RAN", journal_base64=b64encode(data).decode())
        compare = exchange+"/balance-preview"
        for encoding in ("cp850","windows1252","utf8"):
            result = post(a, compare, journal(encoding=encoding))
            assert result["match_on_declared_scope"] and result["rows"]==linked["rows"]
            assert result["journal_source"]["piece_groups"]==2 and result["input_rows"]==4
            assert result["journal_source"]["first_date"]=="2027-01-01"
            assert result["journal_source"]["last_date"]=="2027-01-15"
            assert "À nouveau" not in json.dumps(result,ensure_ascii=False)
        # Identical trial balances can mask a changed voucher or a net-zero opening.
        core=tsv.replace('V1','SYN-001')
        strict=dict(journal(core),compare_pieces=True,journals=body['journals'])
        exact=post(a,compare,strict)
        assert not exact['match_on_declared_scope'] and exact['piece_check']['matched_lines']==2
        assert exact['piece_check']['gap_count']==2 and all(g['opening'] for g in exact['piece_check']['preview'])
        post(a,compare,dict(strict,journals=body['journals']*2),409)
        missing=post(a,compare,dict(strict,journals=[]))
        assert missing['piece_check']['missing_journals']==['vt'] and not missing['match_on_declared_scope']
        for edited in [core.replace('SYN-001','OTHER'),core.replace('150127','160127')]:
            relaxed=post(a,compare,journal(edited))
            assert relaxed['match_on_declared_scope']
            changed=post(a,compare,dict(journal(edited),compare_pieces=True,journals=body['journals']))
            assert not changed['match_on_declared_scope'] and 'piece_differences' in changed['blockers']
            assert changed['piece_check']['matched_lines']==0 and changed['piece_check']['gap_count']==6
        source = journal()
        matched = post(a, compare, source)
        assert matched["file_sha256"]==hashlib.sha256(tsv.encode("cp850")).hexdigest()
        for flag in ("confirm_identical_codes","confirm_coverage","confirm_independent"):
            assert not post(a, compare, dict(source, **{flag:False}))["match_on_declared_scope"]
        assert not post(a, compare, journal(tsv.replace("1234,56","1234,55")))["match_on_declared_scope"]
        for bad_source in (tsv.replace("\tV1\t","\t\t"), tsv.replace("\tV1\t","\tV2\t",1),
                           tsv.replace("3421000000","3421"), tsv.replace("150127","010227"),
                           tsv.replace("-1234,56","0"), tsv.replace("25","25,0001"),
                           tsv.replace("RAN","OD"), tsv+tsv):
            post(a, compare, journal(bad_source), 422)
        for bad in (dict(source,opening_code=" "),dict(source,journal_base64="!"),dict(source,**balance)):
            post(a, compare, bad, 422)
        post(v, compare, source, 403)
        post(o, compare, source, 404)
        post(a, compare, dict(source,revision=rev()-1), 409)
        export = dict(selection=source, report_sha256=matched["sha256"], format="xlsx")
        download = url+exchange+"/balance-export"
        proof=dict(selection=strict,report_sha256=exact['sha256'],format='xlsx')
        book=load_workbook(io.BytesIO(a.post(download,headers=H,json=proof).raise_for_status().content))
        assert book['PieceGaps'].max_row==3 and book['PieceCheck'].max_row==2
        book.close()
        post(a,exchange+'/balance-export',dict(proof,selection=dict(strict,compare_pieces=False,journals=[])),409)
        split=''.join(core.splitlines(keepends=True)[:2])+''.join(
            f'3421000000\t150127\tVT\tP{i}\tD\t\t1\t\t{i}\r\n'
            f'7111000000\t150127\tVT\tP{i}\tC\t\t\t1\t-{i}\r\n' for i in range(1,31))
        many=dict(journal(split),compare_pieces=True,journals=body['journals'])
        gaps=post(a,compare,many)
        assert gaps['piece_check']['gap_count']==64 and len(gaps['piece_check']['preview'])==50
        checked=dict(selection=many,format='csv',report_sha256=gaps['sha256'])
        with zipfile.ZipFile(io.BytesIO(a.post(download,headers=H,json=checked).raise_for_status().content)) as z:
            assert len(z.read('PieceGaps.csv').splitlines())==65
        workbook = load_workbook(io.BytesIO(a.post(download,headers=H,json=export).raise_for_status().content))
        headers, values = workbook["Journal"].values
        metadata = dict(zip(headers,values))
        assert metadata["opening_lines"]==2 and metadata["encoding"]=="cp850"
        content = a.post(download,headers=H,json=dict(export,format="csv")).raise_for_status().content
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            assert matched["file_sha256"].encode() in archive.read("Source.csv")
            assert b"cp850" in archive.read("Journal.csv")
        post(a, exchange+"/balance-export", dict(export,selection=journal(tsv.replace("Vente","Ventes"))),409)
        post(v, exchange+"/balance-export", export,403)
        # An attestation cannot override an existing receipt for the same file.
        from fastapi import HTTPException
        from backend.sage_intake import MARKER
        rec = c.record_map(approved["state"])
        # Independent in-memory case with a genuine two-account opening.
        # Do not modify the persisted two-line fixture consumed by projection tests.
        opening=copy.deepcopy(rec)
        opening['an']=('accounting.journal',rr('an',dict(code='AN',name='Opening',journal_type='opening')))
        opening['bank']=('accounting.account',rr('bank',dict(code='5141000000',name='Bank',account_class='5',nature='asset')))
        entries,lines=ss.l.group(opening)
        header=copy.deepcopy(entries[eid])
        header['id']='opening'
        header['values'].update(accounting_date='2027-01-01',piece_date='2027-01-01',
                                piece_reference='OP',entry_number='OP',journal_id='an')
        opening['opening']=('accounting.journal_entry',header)
        for original in lines[eid]:
            debit=original['values']['account_id']=='receivable'
            line=copy.deepcopy(original)
            line['id']='open-'+line['id']
            line['values'].update(entry_id='opening',debit='25' if debit else '0',credit='0' if debit else '25')
            if not debit:
                line['values']['account_id']='bank'
                line['ledger_account_code']='5141000000'
            opening[line['id']]=('accounting.journal_line',line)
        text=core.replace('3421000000\t010127\tRAN\tOP\tReprise\t\t\t25\t0',
                          '5141000000\t010127\tRAN\tOP\tReprise\t\t\t25\t-25')
        text=text.replace('1234,5600\t\t1234,56','1234,5600\t\t1259,56')
        query=dict(journal(text),compare_pieces=True,journals=[*body['journals'],dict(source_id='an',external_code='RAN')])
        clean=ss._balance_report(opening,'co',ss.JournalFile(**query))
        assert clean['match_on_declared_scope'] and clean['piece_check']['matched_lines']==4
        assert not clean['piece_check']['preview'] and not clean['piece_check']['gap_count']
        saved_source = dict(engine=MARKER,sha256=matched["file_sha256"])
        rec["prior"] = ("imports.batch",row("prior",dict(mapping=json.dumps(saved_source)),"co","fy"))
        try:
            ss._balance_report(rec,"co",ss.JournalFile(**source))
        except HTTPException as exc:
            assert exc.status_code==409
        else:
            raise AssertionError("An imported file cannot be independent")
        assert current()==approved and not matched["saved"] and not matched["official_posting"]
        package = post(e, exchange + "/preview", body)
        check(
            "mapping_and_auxiliary_attestation",
            package["auxiliary_mapping"]["pairs"] == [["0000000001", "3421000000"]]
            and package["auxiliary_mapping"]["confirmed"],
        )
        saved = post(e, exchange + "/packages", dict(body, preview_sha256=package["sha256"]))
        pid = saved["id"]
        linked = post(a, exchange+"/balance-preview", dict(balance,revision=rev()))
        assert linked["match_on_declared_scope"] and linked["identical_pairs"]==[]
        post(a,compare,dict(strict,revision=rev(),journals=[dict(source_id='vt',external_code='WRONG')]),409)
        reused=post(a,compare,dict(strict,revision=rev(),journals=[]))
        assert reused['piece_check']['matched_lines']==2 and not reused['piece_check']['missing_journals']
        check("not_automatically_transmitted", saved["official_posting"] is False)
        path = url + exchange + "/packages/" + pid
        doc = e.get(path).raise_for_status().json()
        book_raw = e.get(path, params={"format": "xlsx"}).raise_for_status().content
        check(
            "sealed_package_exact",
            doc["sha256"] == sx.digest({k: z for k, z in doc.items() if k not in ("sha256", "package_id")}),
        )
        wb = load_workbook(io.BytesIO(book_raw), data_only=False)
        sheet = wb["Ecritures"]
        cols = {cell.value: cell.column for cell in sheet[1]}
        check(
            "xlsx_account_and_party_preserved",
            sheet.cell(2, cols["account"]).value == "3421000000"
            and sheet.cell(2, cols["account"]).data_type == "s"
            and sheet.cell(2, cols["auxiliary_code"]).value == "0000000001"
            and sheet.cell(2, cols["auxiliary_code"]).data_type == "s",
        )
        check(
            "xlsx_exact_amount",
            sheet.cell(2, cols["debit"]).value == package["lines"][0]["debit"]
            and Decimal(sheet.cell(2, cols["debit"]).value) == Decimal("1234.56")
            and sheet.cell(2, cols["debit"]).data_type == "s",
        )
        wb.close()
        check("reserved_entry_not_exportable", e.get(url + exchange).json()["candidate_count"] == 0)
        check("outside_access_denied", o.get(path).status_code == 404 and v.get(path).status_code == 403)
        ret = [
            {
                **{k: x[k] for k in ("source_line_id", *ss.RETURN_FIELDS)},
                "external_entry_id": "SYN-EXT-00001",
                "external_line_id": "900719925474099" + str(i),
            }
            for i, x in enumerate(package["lines"], 3)
        ]

        def csv_text(rows):
            buf = io.StringIO(newline="")
            w = csv.DictWriter(buf, fieldnames=ss.RETURN_COLUMNS, delimiter=";")
            w.writeheader()
            w.writerows(rows)
            return buf.getvalue()

        scope = dict(revision=rev(), package_id=pid, package_sha256=package["sha256"])
        retpath = exchange + "/return-file-preview"
        commitpath = exchange + "/return-file-reconcile"
        for field, value in [
            ("account", "3421"),
            ("auxiliary_code", "1"),
            ("debit", "1234.55"),
            ("piece_date", "2027-01-16"),
            ("source_line_id", "other"),
            ("external_line_id", ret[1]["external_line_id"]),
        ]:
            bad = copy.deepcopy(ret)
            bad[0][field] = value
            diag = post(a, retpath, dict(scope, file_text=csv_text(bad)))
            check(
                "return_mismatch_" + field,
                not diag["ready_for_independent_attestation"] and rev() == scope["revision"],
            )
        text = csv_text(ret)
        post(e, retpath, dict(scope, file_text=text), 403)
        diag = post(a, retpath, dict(scope, file_text=text))
        check(
            "neutral_return_ready",
            diag["ready_for_independent_attestation"]
            and diag["text_sha256"] == hashlib.sha256(text.encode()).hexdigest(),
        )
        ack = dict(
            scope,
            file_text=text,
            preview_sha256=diag["preview_sha256"],
            evidence_reference="Synthetic independent return simulation",
            confirm_independent_return=True,
        )
        post(a, commitpath, dict(ack, preview_sha256="0" * 64), 409)
        check("stale_return_refused", rev() == scope["revision"])
        result = post(a, commitpath, ack)
        check("independent_reconciliation_not_posting", result["official_posting"] is False)
        check("no_reexport", e.get(url + exchange).json()["candidate_count"] == 0)
        check("unchanged_posted_count", a.get(url + ledger).json()["posted_count"] == 1)
        check(
            "exact_debit_credit",
            sum(Decimal(x["debit"]) for x in package["lines"])
            == sum(Decimal(x["credit"]) for x in package["lines"])
            == Decimal("1234.56"),
        )
        snapshot = current()
        records = c.record_map(snapshot["state"])
        packages, acknowledgments, *_ = sx.verify_receipts(records)
        check("one_package_one_return", set(packages) == set(acknowledgments) == {pid})
        ack_row, saved_ack = acknowledgments[pid]
        check(
            "independent_return_sealed",
            ack_row["id"] == result["id"]
            and saved_ack["actor_id"] == ids["admin"]
            and saved_ack["sha256"] == result["sha256"]
            and saved_ack["return_file"]["text_sha256"] == diag["text_sha256"],
        )
        check(
            "persisted_external_ids_and_values",
            saved_ack["lines"] == sorted(ret, key=lambda x: x["source_line_id"]),
        )
        post(a, commitpath, dict(ack, revision=snapshot["revision"]), 409)
        check("return_replay_refused_without_change", current() == snapshot)

        plan = unified.prepare(snapshot["state"], wid, snapshot["revision"])
        check(
            "approved_ledger_unchanged",
            plan["ledger"] == before
            and before["entry_count"] == 1
            and before["line_count"] == 2
            and before["total_debit"] == before["total_credit"] == Decimal("1234.56"),
        )
        projected = {
            line["source_line_id"]: (
                line["source_entry_id"],
                line["account_code"],
                line["auxiliary_code"],
                line["debit"],
                line["credit"],
            )
            for line in plan["ledger"]["lines"]
        }
        check(
            "exact_exchange_to_ledger",
            projected
            == {
                line["source_line_id"]: (
                    line["source_entry_id"],
                    line["account"],
                    line["auxiliary_code"],
                    Decimal(line["debit"]),
                    Decimal(line["credit"]),
                )
                for line in package["lines"]
            },
        )
        coverage = plan["report"]["coverage"]
        policy = account_code_policy.current(records, "co")["values"]
        check(
            "policy_mapped_for_disposable_projection",
            coverage["active"] == 13
            and coverage["projected"] == 13
            and coverage["unmapped"] == 0
            and coverage["by_form"][account_code_policy.FORM]["projected"] == 1
            and plan["report"]["account_code_policy"]["production_authorized"] is False
            and policy["receipt_digest"] == package["auxiliary_mapping"]["policy_digest"]
            and plan["report"]["cutover"]["production_cutover"] is False,
        )
        policy_tests.preview(snapshot, wid, check)
        if projection:
            verify_projection(
                target, snapshot, wid, plan, {pid: packages[pid][1], result["id"]: saved_ack}, check
            )
        report = dict(
            status="PASS",
            checks=checks,
            check_count=len(checks),
            pilot_backend=backend,
            scope="synthetic neutral Sage exchange",
            postgresql_projection_executed=projection,
            source_records=coverage["active"],
            projection_candidates=coverage["projected"],
            pilot_only_records=coverage["unmapped"],
            native_sage_executed=False,
            production_authorized=False,
        )
        if output:
            output.mkdir(parents=True, mode=0o700)
            (output / "package.json").write_text(
                json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (output / "package.xlsx").write_bytes(book_raw)
            (output / "retour-fictif.csv").write_bytes(text.encode("utf-8"))
            (output / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--postgres", action="store_true")
    mode.add_argument("--projection", action="store_true")
    args = parser.parse_args()
    main(args.output, args.postgres, args.projection)

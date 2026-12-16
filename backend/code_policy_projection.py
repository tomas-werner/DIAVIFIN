"""Company numbering rules on a frozen, disposable unified projection only."""

import os
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import text

from . import account_code_policy as policy
from . import legacy_normalization as legacy
from . import party_account_links as links
from . import sage_exchange as sage

POLICY = "pilot_bridge.account_code_policy"
LINK = "pilot_bridge.party_account_link"
DDL = Path(__file__).parent / "modules/accounting/infrastructure/project_code_policy.sql"

# All identifiers used in SQL are constants. Keep pilot actor identifiers as
# evidence only, never as foreign keys to normalized users or as permissions.
COMMON = ("engine", "author_id", "source_reference", "source_revision")
COLUMNS = {
    POLICY: COMMON + ("general_length", "party_length", "preview_digest", "receipt_digest"),
    LINK: COMMON
    + ("party_code", "account_code", "purpose", "digest", "source_party_id", "source_account_id"),
}


def _row(source, table, revision):
    values = dict(source["values"])
    if type(revision) is not int or values["source_revision"] >= revision:
        raise ValueError("Révision de configuration postérieure au dossier.")
    refs = {}
    if table == LINK:
        for name in ("party_id", "account_id"):
            refs[name] = values.pop(name)
            values["source_" + name] = refs[name]
    if set(values) != set(COLUMNS[table]):
        raise ValueError("Champs de configuration incomplets.")
    return {
        "table": table,
        "source_id": source["id"],
        "source_status": source["status"],
        "sha256": legacy.sha(source),
        "values": values,
        "references": refs,
    }


def prepare(records, cid, revision, imports):
    """Preserve existing opt-in rules only. Never infer settings from a receipt."""
    try:
        row = policy.current(records, cid)
        packages, returns = {}, {}
        if any(code == sage.BATCH and sage.marker(r) for code, r in records.values()):
            packages, returns, *_ = sage.verify_receipts(records)
        if row is None:
            if any("auxiliary_mapping" in package for _, package in packages.values()):
                raise ValueError("Reçu Sage sans politique de numérotation.")
            return []
        v = row["values"]
        policy.assert_compatible(records, cid, v["general_length"], v["party_length"])
        covered = {r["source_id"] for r in imports}
        for sid, (batch, package) in packages.items():
            # A historical batch may predate policy activation. Its content
            # cannot certify the later rule and must not be retrofitted.
            at = package["source_revision"]
            if batch["company"] != cid or at >= revision:
                raise ValueError("Périmètre du lot Sage incompatible.")
            if at < v["source_revision"] and "auxiliary_mapping" not in package:
                continue
            if sid in returns:
                ack, details = returns[sid]
                if ack["id"] not in covered or details["source_revision"] >= revision:
                    raise ValueError("Retour Sage hors projection.")
            proof = package.get("auxiliary_mapping")
            if (
                at <= v["source_revision"]
                or sid not in covered
                or not proof
                or proof["policy_digest"] != v["receipt_digest"]
                or proof["general_length"] != v["general_length"]
                or proof["party_length"] != v["party_length"]
            ):
                raise ValueError("Attestation Sage et politique incompatibles.")
        rows = [_row(row, POLICY, revision)]
        for group in links.links(records, cid).values():
            rows.extend(_row(item, LINK, revision) for item in group.values())
        return rows
    except (KeyError, AttributeError, TypeError, HTTPException, ValueError) as exc:
        raise ValueError("Politique de numérotation, rattachement ou reçu Sage incohérent.") from exc


def summary(rows):
    if not rows:
        return None
    v = rows[0]["values"]
    return {
        "general_length": v["general_length"],
        "party_length": v["party_length"],
        "additional_links": len(rows) - 1,
        "scope": "disposable_projection_only",
        "production_authorized": False,
    }


def _values(row, ids, wid, revision, company):
    return dict(
        workspace_id=wid,
        company_id=company,
        projected_revision=revision,
        source_id=row["source_id"],
        **row["values"],
        **{key: ids[sid] for key, sid in row["references"].items()},
    )


def insert(conn, rows, ids, company, wid, revision):
    if not rows:
        return
    if (
        os.getenv("DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST") != "1"
        or conn.dialect.name != "postgresql"
        or not conn.in_transaction()
    ):
        raise ValueError("Transaction PostgreSQL de recette requise.")
    conn.exec_driver_sql(DDL.read_text(encoding="utf-8"))
    for row in rows:
        table = row["table"]
        refs = {"party_id", "account_id"} if table == LINK else set()
        if (
            table not in COLUMNS
            or set(row["values"]) != set(COLUMNS[table])
            or set(row["references"]) != refs
            or row["source_id"] in ids
        ):
            raise ValueError("Correspondance de numérotation incorrecte.")
        values = _values(row, ids, wid, revision, company)
        cols = ", ".join(values)
        binds = ", ".join(":" + k for k in values)
        target = conn.execute(
            text(f"INSERT INTO {table} ({cols}) VALUES ({binds}) RETURNING id"), values
        ).scalar_one()
        ids[row["source_id"]] = target
        conn.execute(
            text("""INSERT INTO pilot_bridge.source_map
            (workspace_id,source_revision,source_id,target_table,target_id,source_status,row_sha256)
            VALUES (:w,:r,:s,:t,:id,:status,:digest)"""),
            {
                "w": wid,
                "r": revision,
                "s": row["source_id"],
                "t": table,
                "id": target,
                "status": row["source_status"],
                "digest": row["sha256"],
            },
        )
    # The two evidence tables are now complete. Freeze them in this transaction.
    for table in COLUMNS:
        conn.exec_driver_sql(
            f"CREATE TRIGGER freeze_rows BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
            f"ON {table} FOR EACH STATEMENT EXECUTE FUNCTION ledger_projection.no_mutation()"
        )


def verify(conn, rows, ids, company, wid, revision):
    """Called before commit and on a fresh, verified read of the same snapshot."""
    if not rows:
        return None
    for table in COLUMNS:
        want = {
            ids[row["source_id"]]: _values(row, ids, wid, revision, company)
            for row in rows
            if row["table"] == table
        }
        # A unified recipe contains one and only one company. Extra evidence
        # in a different scope is also a mismatch.
        got = {}
        for record in conn.execute(text(f"SELECT * FROM {table}")).mappings():
            d = dict(record)
            key = d.pop("id")
            got[key] = d
        if got != want:
            raise ValueError("Relecture de la numérotation divergente.")
    protected = conn.exec_driver_sql("""
        WITH expected(rel, name, fn) AS (VALUES
            ('pilot_bridge.account_code_policy','freeze_rows','ledger_projection.no_mutation()'),
            ('pilot_bridge.party_account_link','freeze_rows','ledger_projection.no_mutation()'),
            ('accounting.account','keep_account_code','pilot_bridge.keep_projected_code()'),
            ('operations.party','keep_party_code','pilot_bridge.keep_projected_code()'),
            ('accounting.account','check_account_codes','pilot_bridge.check_projected_codes()'),
            ('operations.party','check_party_codes','pilot_bridge.check_projected_codes()'),
            ('accounting.journal_line','check_journal_codes','pilot_bridge.check_projected_codes()'),
            ('ledger_projection.line','check_projection_codes','pilot_bridge.check_projected_codes()')
        )
        SELECT count(*) FROM expected e JOIN pg_catalog.pg_trigger t
          ON t.tgrelid=to_regclass(e.rel) AND t.tgname=e.name AND t.tgfoid=to_regprocedure(e.fn)
         WHERE NOT t.tgisinternal AND t.tgenabled IN ('O','A')""").scalar_one()
    if protected != 8:
        raise ValueError("Contrôles SQL de numérotation incomplets.")
    conn.execute(text("SELECT pilot_bridge.verify_account_codes(:company)"), {"company": company})
    return dict(**summary(rows), verified=True, rows_verified=len(rows), triggers_verified=protected)

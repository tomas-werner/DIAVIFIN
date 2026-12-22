"""Read-only checks of Sage i7 treasury centralisation and outstanding pieces.

The original detail, including dates and empty references, stays authoritative.
A monthly cross-check is never a replacement entry or an approval to post.
"""

from calendar import monthrange
from collections import defaultdict
from datetime import date
from re import fullmatch
from unicodedata import normalize


_MONTHS = (
    ("janv.", "janvier"),
    ("févr.", "février"),
    ("mars",),
    ("avr.", "avril"),
    ("mai",),
    ("juin", "jui."),
    ("juil.", "juillet"),
    ("août",),
    ("sept.", "septembre"),
    ("oct.", "octobre"),
    ("nov.", "novembre"),
    ("déc.", "décembre"),
)
_PREFIX = "centralisation mois de "


def _label(row):
    return normalize("NFC", row["label"]).casefold()


def _check_month(month, journal, rows, start, end):
    """Require an entire month, a unique counter account and both gross equalities."""
    from .sage_intake import dec

    first = date.fromisoformat(month + "-01")
    last = first.replace(day=monthrange(first.year, first.month)[1])
    if start > first.isoformat() or end < last.isoformat():
        return
    closing = [r for r in rows if not r["piece"]]
    detail = [r for r in rows if r["piece"]]
    if not 1 <= len(closing) <= 2 or not detail:
        return
    account = closing[0]["account_code"]
    if not fullmatch(r"(?:5141|5161)[0-9]{0,12}", account):
        return
    labels = {_PREFIX + name + month[2:4] for name in _MONTHS[first.month - 1]}
    if any(
        r["date"] != last.isoformat()
        or r["account_code"] != account
        or r["matching_code"]
        or _label(r) not in labels
        for r in closing
    ):
        return
    if len({bool(r["debit"]) for r in closing}) != len(closing):
        return
    if any(
        (r["debit"] > 0) == (r["credit"] > 0)
        or r["debit"] % 100
        or r["credit"] % 100
        or not fullmatch(r"[1-8][0-9]{3,15}", r["account_code"])
        for r in rows
    ):
        return
    gaps = defaultdict(int)
    for r in detail:
        if r["account_code"].startswith(("5141", "5161")) or _label(r).startswith(
            _PREFIX
        ):
            return
        gaps[r["date"], r["piece"]] += r["debit"] - r["credit"]
    # Mixed journals might include independent entries. Never absorb those.
    if 0 in gaps.values():
        return
    dd, dc = (sum(r[k] for r in detail) for k in ("debit", "credit"))
    cd, cc = (sum(r[k] for r in closing) for k in ("debit", "credit"))
    if (dd, dc) != (cc, cd):
        return
    return dict(
        month_end=last.isoformat(),
        journal=journal,
        counter_account=account,
        detail_lines=len(detail),
        counter_lines=len(closing),
        piece_groups=len(gaps),
        detail_debit=dec(dd),
        detail_credit=dec(dc),
        counter_debit=dec(cd),
        counter_credit=dec(cc),
    )


def monthly_controls(summary, source):
    """Join only within one export, journal and civil month. All units are exact."""
    from .accounting_ledger import valid_journal_code

    checks, by_line = [], {}
    if (
        summary["blocking_counts"]
        or summary.get("invalid_accounts")
        or summary.get("currency") != "MAD"
        or len(source) != summary["lines"]
    ):
        return checks, by_line
    months = defaultdict(list)
    for row in source:
        months[row["date"][:7], row["journal"]].append(row)
    for (month, journal), rows in sorted(months.items()):
        if (
            journal == summary["opening_code"]
            or journal == "AN"
            or not valid_journal_code(journal)
        ):
            continue
        check = _check_month(
            month, journal, rows, summary["period_start"], summary["period_end"]
        )
        if check:
            check["control_id"] = len(checks) + 1
            checks.append(check)
            for r in rows:
                by_line[r["source_line"]] = check["control_id"]
    return checks, by_line


def analyse(summary, source, anomalies, *, monthly=None):
    """Classify each line once. Opposite gaps are leads, even with equal labels."""
    checks, by_line = (
        monthly if monthly is not None else monthly_controls(summary, source)
    )
    lines = {r["source_line"]: r for r in source}
    if len(lines) != len(source):
        raise ValueError("Repeated source line")
    pending = []
    buckets = defaultdict(list)
    for group in anomalies:
        if group["source_lines"][0] in by_line:
            continue
        item = {**group, "candidate_piece": None, "reason": "compte_unique"}
        pending.append(item)
        if "imbalanced_groups" in group["flags"]:
            item["reason"] = "ecart"
            gap = sum(
                lines[n]["debit"] - lines[n]["credit"] for n in group["source_lines"]
            )
            buckets[group["date"], group["journal"], gap].append(item)
    pairs = 0
    if not summary["blocking_counts"] and not summary.get("invalid_accounts"):
        for (day, journal, gap), group in buckets.items():
            other = buckets.get((day, journal, -gap), [])
            if (
                gap <= 0
                or len(group) != 1
                or len(other) != 1
                or journal == summary["opening_code"]
            ):
                continue
            a, b = group[0], other[0]
            rows = [lines[n] for n in a["source_lines"] + b["source_lines"]]
            if len({r["account_code"] for r in rows}) < 2:
                continue
            reason = (
                "ecarts_opposes_meme_libelle"
                if len({r["label"] for r in rows}) == 1
                else "ecarts_opposes_libelles_distincts"
            )
            a.update(candidate_piece=b["piece"], reason=reason)
            b.update(candidate_piece=a["piece"], reason=reason)
            pairs += 1
    missing = 0
    for r in source:
        if not r["piece"] and r["source_line"] not in by_line:
            pending.append(
                dict(
                    date=r["date"],
                    journal=r["journal"],
                    piece=None,
                    source_lines=[r["source_line"]],
                    reason="piece_absente",
                    gap=None,
                    candidate_piece=None,
                )
            )
            missing += 1
    pending.sort(
        key=lambda x: (x["date"], x["journal"], x["piece"] or "", x["source_lines"][0])
    )
    review = {n: x for x in pending for n in x["source_lines"]}
    if by_line.keys() & review.keys() or len(review) != sum(
        len(x["source_lines"]) for x in pending
    ):
        raise ValueError("Inconsistent reconciliation scope")
    with_code = sum(bool(lines[n]["matching_code"]) for n in review)
    counts = dict(
        monthly_checks=len(checks),
        monthly_lines=len(by_line),
        counter_lines=sum(c["counter_lines"] for c in checks),
        monthly_groups=sum(c["piece_groups"] for c in checks),
        ordinary_lines=len(source) - len(by_line) - len(review),
        review_lines=len(review),
        review_with_matching_code=with_code,
        review_without_matching_code=len(review) - with_code,
        missing_lines=missing,
        review_groups=len(pending) - missing,
        balanced_single_account_groups=sum(
            x["reason"] == "compte_unique" for x in pending
        ),
        imbalanced_groups=sum(
            "imbalanced_groups" in x.get("flags", ()) for x in pending
        ),
        candidate_pairs=pairs,
    )
    return counts, checks, by_line, pending, review


def preview(summary, source, anomalies, monthly):
    counts, checks, _, pending, _ = analyse(summary, source, anomalies, monthly=monthly)
    keys = (
        "date",
        "journal",
        "piece",
        "reason",
        "candidate_piece",
        "source_lines",
        "gap",
    )
    return dict(
        counts=counts,
        monthly_preview=checks[:100],
        review_preview=[{k: x[k] for k in keys} for x in pending[:100]],
    )

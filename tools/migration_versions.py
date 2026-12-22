"""Ordered SQL revisions for the 162-table test installation. No replay on live data."""

from hashlib import sha256
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
LOCK = "database/v51_revisions.json"


def revisions(sources):
    parent = None
    rows = []
    for number, item in enumerate(sources, 1):
        if item["order"] != number:
            raise ValueError("SQL order mismatch")
        path = item["source"]
        checksum = item["sha256"]
        revision = sha256(
            json.dumps([parent, path, checksum], separators=(",", ":")).encode()
        ).hexdigest()
        rows.append(dict(revision=revision, parent=parent, path=path, sha256=checksum))
        parent = revision
    if len(set(r["path"] for r in rows)) != len(rows) or not rows:
        raise ValueError("Missing or repeated SQL revision")
    return rows


def verify(lock, sources):
    rows = revisions(sources)
    if lock != rows:
        raise ValueError(
            "Changed, missing or unordered SQL revision. Review the migration chain."
        )
    return rows[-1]["revision"]


def check_files(root=ROOT):
    rows = json.loads((root / LOCK).read_text(encoding="utf-8"))
    sources = []
    for i, r in enumerate(rows, 1):
        path = root / r["path"]
        if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
            raise ValueError("Invalid SQL path")
        sources.append(
            dict(
                order=i, source=r["path"], sha256=sha256(path.read_bytes()).hexdigest()
            )
        )
    return verify(rows, sources)

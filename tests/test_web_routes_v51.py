"""Exercise the shared page registry with real sessions on an isolated pilot."""

import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from starlette.routing import Match
from backend import collaboration
from backend.server import app, auxiliary_access
from backend.web.navigation import Access, PAGES, WORKSPACE, workspace_pages
from tests.test_business_integration_rc7 import grant, setup


# Independent contract: a policy edit must not silently open a protected screen.
MEMBER = set(
    """integration-center workbench form-center real-estate finance-center
management-center commercial-center accounting-center accounting-ledger fpa-review
analytic-budget""".split()
)
INDEXED = set(
    """governance-center operations-center reporting-center analysis-data-center
financial-automation budget-commitments auxiliary-ledger party-account-links account-code-policy
budget-approval cash-forecast cost-price budget-revision budget-dashboard budget-workbench
budget-builder financial-diagnostic financial-scoring fiscal-risk tax-calendar""".split()
)


def check_registration():
    by_path = {r.path: r for r in app.routes if "GET" in (r.methods or set())}
    assert len({p.name for p in PAGES}) == len({p.path for p in PAGES}) == 72
    assert {p.path for p in PAGES if p.access is Access.MEMBER} == {WORKSPACE + "/" + key for key in MEMBER}
    assert {p.path for p in PAGES if p.access is Access.INDEXED} == {WORKSPACE + "/" + key for key in INDEXED}
    assert {p.path for p in PAGES if p.access is Access.SIGNED_IN} == {"/group-budget"}
    assert workspace_pages() == {
        path.removeprefix(WORKSPACE + "/") for path in by_path if path.startswith(WORKSPACE + "/")
    }
    for page in PAGES:
        route = by_path[page.path]
        assert route.name == page.name and route.include_in_schema is page.in_schema
        scope = dict(type="http", method="GET", path=page.path.format(workspace_id="test"))
        assert [r for r in app.routes if r.matches(scope)[0] == Match.FULL] == [route]
    tools = {"/api/ocr", "/api/document-review", "/api/xlsx", "/api/export/{fmt}"}
    assert tools == {
        r.path
        for r in app.routes
        if "POST" in (r.methods or set()) and any(d.call is auxiliary_access for d in r.dependant.dependencies)
    }


def exercise(td):
    _, ids, clients, wid, url, admin_url, _ = setup(td)
    admin, editor, outside = (clients[key] for key in ("admin", "editor", "outside"))
    before = admin.get(url).json()
    with TestClient(app) as anon:
        for page in PAGES:
            path = page.path.format(workspace_id=wid)
            anonymous = anon.get(path)
            if page.access is Access.SHELL:
                assert anonymous.status_code == 200, path
            else:
                assert anonymous.status_code == 401, path
            if page.access in (Access.MEMBER, Access.INDEXED):
                assert outside.get(path).status_code == 404, path
            result = editor.get(path)
            assert result.status_code == 200, (path, result.status_code)
            source = ROOT if page.path == WORKSPACE else ROOT / "frontend"
            assert result.content == (source / page.asset).read_bytes(), path
            assert result.headers["cache-control"] == "no-store"
    assert before == admin.get(url).json()
    grant(admin, admin_url, ids["editor"])
    for slug in MEMBER | INDEXED:
        response = editor.get(f"/workspace/{wid}/{slug}")
        assert response.status_code == 403, (slug, response.status_code)
    assert editor.get(f"/workspace/{wid}/read").status_code == 200
    for client in clients.values():
        client.close()


def main():
    check_registration()
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ):
        os.environ.pop("DIAVIFIN_TEST_DATABASE_URL", None)
        assert collaboration._engine is None, "Use a fresh recipe process"
        try:
            exercise(td)
        finally:
            if collaboration._engine is not None:
                collaboration._engine.dispose()
    print("PASS 72 Web pages, 31 workspace access policies, group login, 4 tool dependencies")


if __name__ == "__main__":
    main()

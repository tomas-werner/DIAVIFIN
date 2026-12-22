"""Translate the static navigation catalogue into authenticated FastAPI routes."""

from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from backend import collaboration
from backend.web.navigation import Access, Page, PAGES, WORKSPACE


def _endpoint(page: Page, root: Path):
    # The offline workspace is the only HTML file outside frontend/.
    if Path(page.asset).name != page.asset or not page.asset.endswith(".html"):
        raise ValueError(f"Invalid page asset for {page.name}")
    workspace = page.path == WORKSPACE or page.path.startswith(WORKSPACE + "/")
    location = root if page.path == WORKSPACE else root / "frontend"
    file = location / page.asset

    def render():
        return FileResponse(file, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})

    if page.access is Access.SHELL:
        if not workspace:
            return render

        def workspace_shell(workspace_id: str):
            return render()

        return workspace_shell

    if not workspace and page.access is Access.SIGNED_IN:

        def signed_in(user=Depends(collaboration.require_user)):
            return render()

        return signed_in

    if workspace and page.access in (Access.MEMBER, Access.INDEXED):

        def protected(workspace_id: str, user=Depends(collaboration.require_user)):
            with collaboration.engine().begin() as conn:
                if page.access is Access.INDEXED:
                    collaboration.indexed_read(conn, workspace_id, user)
                else:
                    collaboration.access(conn, workspace_id, user)
            return render()

        return protected

    raise ValueError(f"Incompatible page policy for {page.name}")


def build_page_router(root: Path) -> APIRouter:
    router = APIRouter()
    paths, names = set(), set()
    for page in PAGES:
        if page.path in paths or page.name in names:
            raise ValueError(f"Duplicate page registration for {page.name}")
        paths.add(page.path)
        names.add(page.name)
        endpoint = _endpoint(page, root)
        endpoint.__name__ = page.name
        router.add_api_route(
            page.path, endpoint, methods=["GET"], name=page.name, include_in_schema=page.in_schema
        )
    return router

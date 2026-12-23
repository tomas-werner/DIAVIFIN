"""DIAVIFIN FastAPI entry point for local use and the private TLS recipe.
Run from project root: python -m backend.server. Never bind publicly.
"""

# A local direct module launch must use the same .env-aware entrypoint as the
# Windows/Linux scripts. TLS recipe processes deliberately use OS env only.
if __name__ == "__main__":
    import os

    if os.getenv("DIAVIFIN_DEPLOYMENT_MODE") == "tls-registry":
        raise SystemExit("Utiliser python -m backend.private_registry --serve")
    if os.getenv("DIAVIFIN_DEPLOYMENT_MODE", "local") != "tls-pilot":
        from backend.cloud_start import main

        raise SystemExit(main())

from pathlib import Path
from contextlib import asynccontextmanager
import shutil
import re
from fastapi import FastAPI, Request, Depends
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeout

from backend.db_runtime import failure_status
from backend.deployment import settings, BodyAdmission
from backend.collaboration import require_user
from backend.web import exports, intake
from backend.web.features import register_features
from backend.web.pages import build_page_router

ROOT = Path(__file__).resolve().parent.parent

# Retain the Python entry points used by existing local clients.
Report = exports.Report
validate_report = exports.validate_report
protect_excel = exports.protect_excel
export = exports.export
document_review = intake.document_review
extract = intake.extract
extract_document = intake.extract_document
read_limited = intake.read_limited
read_workbook = intake.read_workbook
review_document = intake.review_document
worksheet_extent = intake.worksheet_extent
xlsx = intake.xlsx
XLSX_MAX_ROWS, XLSX_MAX_COLS = intake.XLSX_MAX_ROWS, intake.XLSX_MAX_COLS
XLSX_MAX_CELLS, XLSX_MAX_TEXT = intake.XLSX_MAX_CELLS, intake.XLSX_MAX_TEXT


@asynccontextmanager
async def recipe_lifespan(app):
    if settings.registry:
        from backend.collaboration import engine
        from starlette.concurrency import run_in_threadpool

        try:
            registry = await run_in_threadpool(engine)
        except Exception:
            raise RuntimeError("Registre privé indisponible. Exécuter le diagnostic privé.") from None
        try:
            yield
        finally:
            await run_in_threadpool(registry.dispose)
        return
    if settings.tls:
        from backend.commissioning import assess
        from starlette.concurrency import run_in_threadpool

        if settings.hosted_neon_recipe and not settings.proxy_token:
            raise RuntimeError("Hosted recipe requires its authenticated local proxy.")
        report = await run_in_threadpool(assess, require_configured=True)
        if not report["tls_recipe_precheck_passed"]:
            raise RuntimeError(
                "Recette TLS refusee. Verifier le profil et executer le diagnostic de mise en service."
            )
        if settings.hosted_neon_recipe:
            from backend.collaboration import engine

            await run_in_threadpool(engine)
    yield


app = FastAPI(
    lifespan=recipe_lifespan,
    title="DIAVIFIN recipe tools",
    version="3.0.0rc32.0",
    docs_url=None if settings.tls else "/docs",
    openapi_url=None if settings.tls else "/openapi.json",
    redoc_url=None,
)
app.add_middleware(BodyAdmission)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.hosts)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI's default errors include rejected input. Never echo passwords,
    # OTPs, imported records or other sensitive values in a validation response.
    return JSONResponse(
        {"detail": "Données invalides : vérifier les champs et le format de la requête."}, status_code=422
    )


@app.exception_handler(DBAPIError)
@app.exception_handler(PoolTimeout)
async def database_failure(request: Request, exc):
    code = failure_status(exc)
    detail = (
        "Base temporairement indisponible. Actualiser et verifier le resultat avant de relancer."
        if code == 503
        else "Erreur de base de donnees. Controle administrateur requis."
    )
    return JSONResponse({"detail": detail}, status_code=code)


def auxiliary_access(request: Request):
    if settings.tls:
        return require_user(request)


@app.middleware("http")
async def local_only(request: Request, call_next):
    # Upstream stays loopback; the configured proxy must overwrite forwarded headers.
    if not request.client or request.client.host not in (
        {"127.0.0.1", "::1"} if settings.tls else {"127.0.0.1", "::1", "testclient"}
    ):
        return JSONResponse({"detail": "Local upstream only."}, status_code=403)
    origin = request.headers.get("origin")
    if settings.tls:
        if settings.registry:
            if (request.scope["scheme"] != "https"
                    or any(k.lower().startswith("x-forwarded-") or k.lower() in (
                        "forwarded", "x-diavifin-proxy-token", "x-real-ip"
                    ) for k in request.headers)
                    or len(request.headers.getlist("host")) != 1
                    or len(request.headers.getlist("origin")) > 1):
                return JSONResponse({"detail": "Direct HTTPS required."}, status_code=403)
        elif (not settings.proxy_authorized(request.headers.get("x-diavifin-proxy-token", ""))
              or request.headers.get("x-forwarded-proto") != "https"):
            return JSONResponse({"detail": "HTTPS proxy required."}, status_code=403)
        if request.headers.get("host", "").lower() != settings.authority:
            return JSONResponse({"detail": "Host denied."}, status_code=403)
        if (origin and origin != settings.origin) or (
            request.method not in {"GET", "HEAD", "OPTIONS"} and origin != settings.origin
        ):
            return JSONResponse({"detail": "Origin denied."}, status_code=403)
    elif origin and not re.fullmatch(r"https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?", origin):
        return JSONResponse({"detail": "Origin denied."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "frame-ancestors 'none'; base-uri 'self'; object-src 'none'; form-action 'self'"
    )
    if settings.tls:
        response.headers["Strict-Transport-Security"] = "max-age=86400"
    return response


@app.get("/")
def index():
    if settings.tls:
        return RedirectResponse("/collaboration", status_code=303)
    return FileResponse(ROOT / "DIAVIFIN.html", media_type="text/html; charset=utf-8")


@app.get("/api/public-config", include_in_schema=False)
def runtime_public_config():
    from .project_config import public_config

    return public_config(settings.mode if settings.tls else "local-only")


@app.get("/assets/runtime-config.js", include_in_schema=False)
def runtime_config_asset():
    return FileResponse(ROOT / "frontend" / "runtime-config.js", media_type="text/javascript; charset=utf-8")


@app.get("/api/health")
def health():
    from .release import RELEASE

    if settings.registry:
        return {"app": "DIAVIFIN", "scope": settings.mode, "release": RELEASE}
    return {
        "app": "DIAVIFIN",
        "version": "3.0-rc32.0",
        "release": RELEASE,
        "scope": "tls-pilot" if settings.tls else "local-only",
        "tesseract": bool(shutil.which("tesseract")),
        "financial_server": bool(shutil.which("node")),
    }


# Local tools have a separate TLS access requirement. Business APIs retain
# their own per-operation dependencies and are mounted before HTML views.
app.include_router(intake.router, dependencies=[Depends(auxiliary_access)])
app.include_router(exports.router, dependencies=[Depends(auxiliary_access)])
register_features(app)
app.include_router(build_page_router(ROOT))


if __name__ == "__main__":
    import os, uvicorn

    port = int(os.environ.get("DIAVIFIN_PORT", "8080"))
    if not 1024 <= port <= 65535:
        raise SystemExit("DIAVIFIN_PORT : port compris entre 1024 et 65535.")
    uvicorn.run(app, host="127.0.0.1", port=port, access_log=False, proxy_headers=False)

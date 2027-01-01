import os
import mimetypes
from typing import Optional
from contextlib import asynccontextmanager
import uvicorn
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.config import get_repo_root, settings
from app.database import get_engine, get_db, get_session_factory
from app.models import Base, User
from app.auth import require_admin, verify_csrf
from app.api.projects import router as projects_router
from app.api.models import router as models_router
from app.api.llm import router as llm_router
from app.api.auth import router as auth_router
from app.api.account import router as account_router
from app.api.users import router as users_router
from app.api.viewpoints import router as viewpoints_router
from app.api.checks import router as checks_router
from app.api.issues import router as issues_router
from app.api.comparison import router as comparison_router
from app.api.areas import router as areas_router
from app.api.sales import router as sales_router
from app.api.kpis import router as kpis_router
from app.api.data_health import router as data_health_router
from app.api.gis import router as gis_router
from app.api.programme import router as programme_router
from app.api.fix_pack import router as fix_pack_router
from app.api.revisions import router as revisions_router
from app.api.cost import router as cost_router
from app.api.tours import router as tours_router
from app.api.ai_settings import router as ai_settings_router
from app.api.audit import router as audit_router
from app.api.firm_access import router as firm_access_router
from app.api.handover import router as handover_router
from app.api.concepts import router as concepts_router
from app.api.decisions import router as decisions_router
from app.api.drift import router as drift_router
from app.api.boq import router as boq_router
from app.api.schedules import router as schedules_router
from app.api.boards import router as boards_router
from app.api.acc import router as acc_router
from app.api.share import public_router as share_public_router, router as share_router
from app.api.bridge import bridge_router, router as api_tokens_router
from app.api.ai_changes import router as ai_changes_router
from app.api.snagging import router as snagging_router
from app import models_snagging  # noqa: F401
from app.audit import AuditMiddleware
from app.tenancy import ensure_default_firm, firm_guard
from app.api.design_options import router as design_options_router
from app.api.weekly_report import router as weekly_report_router
from app.api.info_status import router as info_status_router
from app.api.ids import router as ids_router
from app.api.fm import router as fm_router
from app.api.onboarding import router as onboarding_router
from app.api.preferences import router as preferences_router
from app.worker import start_background_worker, stop_background_worker
from app.logging_config import setup_structured_logging, StructuredLoggingMiddleware
from app.diagnostics import perform_integrity_check, get_system_diagnostics

# Ensure proper MIME types for ES module workers and WebAssembly on all platforms (especially Windows)
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/wasm", ".wasm")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.account_link import check_config
    check_config()   # web version (MT_HOSTED=1) refuses to start half-configured
    # Ensure database tables and runtime folders exist
    settings.ensure_directories()
    setup_structured_logging(settings.logs_dir)

    engine = get_engine()
    Base.metadata.create_all(engine)
    # Ensure backward-compatible schema migrations on SQLite (older in-house databases only; a server database
    # such as PostgreSQL is created complete by create_all / Alembic)
    if settings.is_sqlite:
        with engine.connect() as conn:
            cursor = conn.exec_driver_sql("PRAGMA table_info(projects)")
            cols = {row[1] for row in cursor.fetchall()}
            if "is_confidential" not in cols and len(cols) > 0:
                conn.exec_driver_sql("ALTER TABLE projects ADD COLUMN is_confidential BOOLEAN DEFAULT 0 NOT NULL")
                conn.commit()

            cursor_m = conn.exec_driver_sql("PRAGMA table_info(model_files)")
            cols_m = {row[1] for row in cursor_m.fetchall()}
            if len(cols_m) > 0:
                if "version" not in cols_m:
                    conn.exec_driver_sql("ALTER TABLE model_files ADD COLUMN version INTEGER DEFAULT 1 NOT NULL")
                if "parent_model_id" not in cols_m:
                    conn.exec_driver_sql("ALTER TABLE model_files ADD COLUMN parent_model_id INTEGER REFERENCES model_files(id) ON DELETE SET NULL")
                if "is_latest" not in cols_m:
                    conn.exec_driver_sql("ALTER TABLE model_files ADD COLUMN is_latest BOOLEAN DEFAULT 1 NOT NULL")
                conn.commit()

            # Platform F2 / F4: firm and AI columns on older databases (only ALTER when a column is missing)
            added = False
            for table, col, ddl in (("projects", "org_id", "INTEGER REFERENCES organisations(id)"),
                                    ("users", "org_id", "INTEGER REFERENCES organisations(id)"),
                                    ("projects", "ai_enabled", "BOOLEAN"),
                                    ("organisations", "ai_enabled", "BOOLEAN"),
                                    ("organisations", "ai_monthly_token_budget", "INTEGER"),
                                    ("jobs", "locked_by", "VARCHAR(100)"),
                                    ("jobs", "heartbeat_at", "DATETIME"),
                                    ("sessions", "active_org_id", "INTEGER"),
                                    ("concept_versions", "on_site", "BOOLEAN NOT NULL DEFAULT 0"),
                                    ("concept_versions", "place_x", "FLOAT NOT NULL DEFAULT 0"),
                                    ("concept_versions", "place_y", "FLOAT NOT NULL DEFAULT 0"),
                                    ("concept_versions", "place_rot_deg", "FLOAT NOT NULL DEFAULT 0"),
                                    ("concept_versions", "placement_source", "VARCHAR(10) NOT NULL DEFAULT 'none'"),
                                    ("concept_versions", "placement_note", "TEXT NOT NULL DEFAULT ''"),
                                    ("model_files", "info_status", "VARCHAR(10)"),
                                    ("model_files", "info_revision", "VARCHAR(20)"),
                                    ("handover_documents", "info_status", "VARCHAR(10)"),
                                    ("handover_documents", "info_revision", "VARCHAR(20)"),
                                    ("issues", "markup_json", "TEXT"),
                                    ("issues", "concept_version_id", "INTEGER"),
                                    ("issue_comments", "markup_json", "TEXT"),
                                    ("issue_comments", "viewpoint_data", "TEXT"),
                                    ("issue_comments", "snapshot_png_base64", "TEXT"),
                                    ("concept_decisions", "cited_markup_ids_json", "TEXT NOT NULL DEFAULT '[]'")):
                tcols = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()}
                if tcols and col not in tcols:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
                    added = True
            if added:
                conn.commit()

    # Perform startup file-db integrity check
    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        ensure_default_firm(db)  # Platform F2: existing projects and users go in the default firm
        perform_integrity_check(db)
    finally:
        db.close()

    # Start the background job worker inside this server, unless separate worker processes run the queue
    # (MT_WORKER_MODE=external: `python -m app.worker_main`, see app/worker_main.py)
    if os.getenv("MT_WORKER_MODE", "inprocess").strip().lower() != "external":
        start_background_worker()
    yield
    # Stop worker gracefully on shutdown
    stop_background_worker()


app = FastAPI(
    title="Masterplan Twin API",
    description="Local backend API for Masterplan Twin platform",
    version="0.1.0",
    lifespan=lifespan,
)

class _HostedUploadTooLarge(Exception):
    pass


class HostedUploadLimitMiddleware:
    """In hosted mode (MT_HOSTED=1), reject oversized model uploads early before buffering into memory."""

    # Small allowance for multipart/form-data boundaries and form fields around the file payload.
    _MULTIPART_HEADER_SLACK = 8192
    _CHUNKED_SLACK = 65536

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        from app.account_link import hosted

        if (
            scope.get("type") != "http"
            or not hosted()
            or scope.get("method") != "POST"
            or scope.get("path") != "/api/models/upload"
        ):
            await self.app(scope, receive, send)
            return

        max_bytes = settings.max_upload_size_bytes
        msg = settings.hosted_upload_limit_message

        # 1. Early check using Content-Length before reading a single byte of the body.
        for key, value in scope.get("headers") or ():
            if key.lower() == b"content-length":
                try:
                    content_length = int(value.decode("ascii").strip())
                except (ValueError, UnicodeDecodeError):
                    content_length = -1
                if content_length > max_bytes + self._MULTIPART_HEADER_SLACK:
                    resp = JSONResponse({"detail": msg}, status_code=413)
                    await resp(scope, receive, send)
                    return
                break

        # 2. Guard chunked/unknown-length uploads while streaming before the route runs.
        seen = 0
        response_started = False

        async def guarded_receive():
            nonlocal seen
            message = await receive()
            if message.get("type") == "http.request":
                seen += len(message.get("body") or b"")
                if seen > max_bytes + self._CHUNKED_SLACK:
                    raise _HostedUploadTooLarge()
            return message

        async def tracking_send(message):
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, guarded_receive, tracking_send)
        except _HostedUploadTooLarge:
            if not response_started:
                resp = JSONResponse({"detail": msg}, status_code=413)
                await resp(scope, receive, send)


# Structured request logging middleware
app.add_middleware(StructuredLoggingMiddleware)
# Platform: audit trail of changes and exports (app/audit.py)
app.add_middleware(AuditMiddleware)
# Hosted low-memory guard: reject oversized model uploads before reading body into memory
app.add_middleware(HostedUploadLimitMiddleware)

# Vite dev runs on port 5173; production is served from 127.0.0.1:8810 (same origin, no CORS needed)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Health endpoints
@app.get("/health")
@app.get("/api/health")
def get_health():
    from app.account_link import process_rss_mb

    return {
        "status": "ok",
        "app": "Masterplan Twin",
        "version": "0.1.0",
        "host": "127.0.0.1",
        "port": 8810,
        "memory_mb": process_rss_mb(),
    }


@app.get("/api/health/details")
def get_health_details(
    db: Session = Depends(get_db),
    _admin: Optional[User] = Depends(require_admin),
):
    """Comprehensive system diagnostics, disk usage, queue, LLM usage, and versions (admin only when sign-in is on).
    Desktop version only: on the web version every person is the admin of their own firm, and this shows the whole server."""
    from app.account_link import hosted

    if hosted():
        raise HTTPException(status_code=403, detail="Server details are not shown on the web version.")
    return get_system_diagnostics(db)


# Include all API routers BEFORE static files mount
# Every project router: the firm guard (ids in the path/query belong to the caller's firm or guest projects) and the
# CSRF check for anything that changes data (verify_csrf ignores GET/HEAD/OPTIONS and sign-in-off mode). Review
# 2026-11-09: 21 older routes had no CSRF check; at router level no route can miss it again.
PROTECTED = [Depends(firm_guard), Depends(verify_csrf)]
app.include_router(auth_router)
app.include_router(account_router)
app.include_router(users_router, dependencies=PROTECTED)
app.include_router(viewpoints_router, dependencies=PROTECTED)
app.include_router(checks_router, dependencies=PROTECTED)
app.include_router(issues_router, dependencies=PROTECTED)
app.include_router(comparison_router, dependencies=PROTECTED)
app.include_router(areas_router, dependencies=PROTECTED)
app.include_router(data_health_router, dependencies=PROTECTED)
app.include_router(gis_router, dependencies=PROTECTED)
app.include_router(sales_router, dependencies=PROTECTED)
app.include_router(programme_router, dependencies=PROTECTED)
app.include_router(fix_pack_router, dependencies=PROTECTED)
app.include_router(revisions_router, dependencies=PROTECTED)
app.include_router(cost_router, dependencies=PROTECTED)
app.include_router(tours_router, dependencies=PROTECTED)
app.include_router(ai_settings_router, dependencies=PROTECTED)
app.include_router(audit_router, dependencies=PROTECTED)
app.include_router(firm_access_router, dependencies=[Depends(firm_guard)])  # its routes check CSRF themselves (accept works signed out)
app.include_router(handover_router, dependencies=PROTECTED)
app.include_router(concepts_router, dependencies=PROTECTED)
app.include_router(decisions_router, dependencies=PROTECTED)
app.include_router(drift_router, dependencies=PROTECTED)
app.include_router(boq_router, dependencies=PROTECTED)
app.include_router(schedules_router, dependencies=PROTECTED)
app.include_router(boards_router, dependencies=PROTECTED)
app.include_router(acc_router, dependencies=PROTECTED)
app.include_router(share_router, dependencies=PROTECTED)
app.include_router(share_public_router)
app.include_router(api_tokens_router, dependencies=PROTECTED)
app.include_router(ai_changes_router, dependencies=PROTECTED)
# read-only model bridge: GET only, so no CSRF; the firm guard keeps a signed-in caller inside their own
# firm (it steps aside for a key, which carries its own project scope), and each route checks the key itself
app.include_router(bridge_router, dependencies=[Depends(firm_guard)])
app.include_router(snagging_router, dependencies=PROTECTED)
app.include_router(design_options_router, dependencies=PROTECTED)
app.include_router(kpis_router, dependencies=PROTECTED)
app.include_router(projects_router, dependencies=PROTECTED)
app.include_router(models_router, dependencies=PROTECTED)
app.include_router(llm_router, dependencies=PROTECTED)
app.include_router(weekly_report_router, dependencies=PROTECTED)
app.include_router(info_status_router, dependencies=PROTECTED)
app.include_router(ids_router, dependencies=PROTECTED)
app.include_router(fm_router, dependencies=PROTECTED)
app.include_router(onboarding_router, dependencies=PROTECTED)
app.include_router(preferences_router, dependencies=PROTECTED)

# Important: the StaticFiles mount at "/" must stay the LAST route registered in main.py,
# after every /api router, or it will shadow the API.
dist_dir = get_repo_root() / "web" / "dist"
if dist_dir.exists():
    app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="static")


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8810, reload=False)

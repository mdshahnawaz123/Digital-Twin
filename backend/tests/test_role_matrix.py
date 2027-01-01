"""Role Matrix Test: Every API Route x Every Role (Phase P1 / Bridge Task T-004).

Enforces:
1. Every APIRoute registered in FastAPI is explicitly catalogued in the expected access matrix.
   No route can be added without an explicit minimum role.
2. Every route is verified against all 4 roles (signed_out, viewer, editor, admin) with MT_AUTH_ENABLED=true.
   - Below minimum role: 401 (signed out) or 403 (insufficient permissions).
   - At or above minimum role: not 401/403 (200, 201, 204, 400, 404, 422 are acceptable).
3. Field masking & confidentiality: viewer role never receives price or cost information across:
   - /units, /units/{key}, /sales/availability, sales export Excel, /commercial/import (403),
   - /cost, /cost/cashflow, /cost/export.xlsx, /cost/template (403).
"""

from pathlib import Path
import io
import openpyxl
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.main import app
from app.database import get_session_factory
from app.models import Project, ModelFile, User
from app.auth import hash_password, create_user_session
from app.sample_generator import generate_all_samples
from app.worker import process_model_job
from app.unit_register import build_unit_register, import_commercial_data
from app.cost import import_rates

# Explicitly skipped SPA / docs / static endpoints
EXPLICIT_SKIPPED_ROUTES = {
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
    "/openapi.json",
}

# Role hierarchy
ROLE_LEVELS = {
    "signed_out": 0,
    "public": 0,
    "viewer": 1,
    "editor": 2,
    "admin": 3,
}

# Expected minimum role for every API route
ROLE_MATRIX = {
    # Public endpoints
    ("GET", "/health"): "public",
    ("GET", "/api/health"): "public",
    ("POST", "/api/auth/login"): "public",
    ("POST", "/api/auth/logout"): "public",
    ("GET", "/api/auth/status"): "public",
    ("GET", "/api/auth/rea"): "public",            # web version: starts a session from the REA account (404 on the local install)
    ("POST", "/internal/delete-user"): "public",   # web version: account service key only, no browser session (404 locally)
    ("POST", "/internal/account-summary"): "public",   # the same
    ("GET", "/api/account/copy.zip"): "viewer",   # web version: one's own projects (404 locally)

    # Admin only
    ("GET", "/api/health/details"): "admin",
    ("GET", "/api/users"): "admin",
    ("POST", "/api/users"): "admin",
    ("DELETE", "/api/users/{user_id}"): "admin",
    ("PATCH", "/api/users/{user_id}/role"): "admin",
    ("DELETE", "/api/projects/{project_id}"): "admin",
    ("DELETE", "/api/models/{model_id}"): "admin",
    ("GET", "/api/firm/ai"): "admin",
    ("PATCH", "/api/firm/ai"): "admin",
    ("GET", "/api/firm/ai/usage"): "admin",
    ("GET", "/api/firm/audit"): "admin",
    ("GET", "/api/firm/audit.csv"): "admin",
    # Platform F2 step 2: memberships, guests, invitations
    ("GET", "/api/firm/members"): "admin",
    ("DELETE", "/api/firm/members/{member_id}"): "admin",
    ("GET", "/api/projects/{project_id}/guests"): "admin",
    ("DELETE", "/api/projects/{project_id}/guests/{guest_user_id}"): "admin",
    ("POST", "/api/firm/invitations"): "admin",
    ("GET", "/api/firm/invitations"): "admin",
    ("DELETE", "/api/firm/invitations/{invitation_id}"): "admin",
    ("GET", "/api/me/firms"): "viewer",
    ("POST", "/api/me/firm"): "viewer",
    ("POST", "/api/invitations/accept"): "public",
    # Handover pack
    ("GET", "/api/projects/{project_id}/handover/summary"): "viewer",
    ("GET", "/api/projects/{project_id}/handover/documents"): "viewer",
    ("POST", "/api/projects/{project_id}/handover/documents"): "editor",
    ("PATCH", "/api/projects/{project_id}/handover/documents/{document_id}"): "editor",
    ("DELETE", "/api/projects/{project_id}/handover/documents/{document_id}"): "editor",
    ("GET", "/api/projects/{project_id}/handover/documents/{document_id}/file"): "viewer",
    ("GET", "/api/projects/{project_id}/handover/cobie.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/handover/qr-labels.pdf"): "viewer",
    # Buyer / investor share links
    ("POST", "/api/projects/{project_id}/share-links"): "editor",
    ("GET", "/api/projects/{project_id}/share-links"): "editor",
    ("DELETE", "/api/projects/{project_id}/share-links/{link_id}"): "editor",
    ("POST", "/api/share/open"): "public",
    ("GET", "/api/share/me"): "public",
    # Concepts from REA Spacio
    ("POST", "/api/projects/{project_id}/concepts"): "editor",
    ("POST", "/api/projects/{project_id}/concepts/pull-live"): "editor",
    ("POST", "/api/projects/{project_id}/concepts/seed-studio"): "editor",
    ("GET", "/api/projects/{project_id}/concepts/context"): "viewer",
    ("GET", "/api/projects/{project_id}/concepts/context/download"): "viewer",
    ("GET", "/api/projects/{project_id}/concepts"): "viewer",
    ("GET", "/api/projects/{project_id}/landscape/metrics"): "viewer",
    ("GET", "/api/projects/{project_id}/clashes"): "viewer",
    ("GET", "/api/projects/{project_id}/fire-egress"): "viewer",
    ("GET", "/api/projects/{project_id}/carbon"): "viewer",
    ("POST", "/api/projects/{project_id}/ve-simulator"): "viewer",
    ("GET", "/api/projects/{project_id}/operations/telemetry"): "viewer",
    ("GET", "/api/projects/{project_id}/units/{unit_key}/sheet.pdf"): "viewer",
    ("GET", "/api/projects/{project_id}/authority-dossier.pdf"): "viewer",
    # Model bridge (bridge.py)
    ("POST", "/api/api-tokens"): "admin",
    ("GET", "/api/api-tokens"): "admin",
    ("DELETE", "/api/api-tokens/{token_id}"): "admin",
    ("GET", "/api/bridge/ping"): "viewer",
    ("GET", "/api/bridge/models"): "viewer",
    ("GET", "/api/bridge/models/{model_id}/concept-outline"): "viewer",
    ("GET", "/api/bridge/markups"): "viewer",
    ("GET", "/api/projects/{project_id}/concepts/{concept_id}"): "viewer",
    ("GET", "/api/projects/{project_id}/concepts/{concept_id}/compare"): "viewer",
    ("GET", "/api/projects/{project_id}/concepts/{concept_id}/file"): "editor",
    ("POST", "/api/projects/{project_id}/concepts/{concept_id}/to-register"): "editor",
    ("POST", "/api/projects/{project_id}/concepts/{concept_id}/site"): "editor",
    ("POST", "/api/projects/{project_id}/concepts/{concept_id}/placement"): "editor",
    ("GET", "/api/projects/{project_id}/grid"): "viewer",
    ("POST", "/api/projects/{project_id}/grid"): "admin",
    ("GET", "/api/projects/{project_id}/decisions"): "viewer",
    ("POST", "/api/projects/{project_id}/decisions"): "editor",
    ("GET", "/api/projects/{project_id}/decisions/{decision_id}"): "viewer",
    ("POST", "/api/projects/{project_id}/decisions/{decision_id}/decide"): "admin",
    ("POST", "/api/projects/{project_id}/decisions/{decision_id}/withdraw"): "editor",
    ("GET", "/api/projects/{project_id}/handover/decisions.pdf"): "viewer",
    # ISO 19650 information status
    ("GET", "/api/projects/{project_id}/info-status"): "viewer",
    ("GET", "/api/projects/{project_id}/info-status/history"): "viewer",
    ("PATCH", "/api/projects/{project_id}/info-status/models/{model_id}"): "editor",
    ("PATCH", "/api/projects/{project_id}/info-status/documents/{document_id}"): "editor",
    ("POST", "/api/projects/{project_id}/issues/import-clashes"): "editor",
    # Facility management
    ("GET", "/api/projects/{project_id}/fm/assets"): "viewer",
    ("GET", "/api/projects/{project_id}/fm/assets.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/fm/assets/{global_id}"): "viewer",
    ("PATCH", "/api/projects/{project_id}/fm/assets/{global_id}"): "editor",
    ("POST", "/api/projects/{project_id}/fm/assets/{global_id}/service"): "editor",
    ("POST", "/api/projects/{project_id}/fm/assets/{global_id}/ticket"): "editor",
    # IDS checks
    ("GET", "/api/projects/{project_id}/ids"): "viewer",
    ("POST", "/api/projects/{project_id}/ids"): "editor",
    ("DELETE", "/api/projects/{project_id}/ids/{ids_id}"): "editor",
    ("GET", "/api/projects/{project_id}/ids/{ids_id}/report"): "viewer",
    ("GET", "/api/projects/{project_id}/ids/{ids_id}/report.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/drift"): "viewer",
    ("POST", "/api/projects/{project_id}/drift/pair"): "editor",
    ("GET", "/api/projects/{project_id}/boq"): "viewer",
    ("GET", "/api/projects/{project_id}/boq.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/boq/elements"): "viewer",
    ("GET", "/api/projects/{project_id}/same-type"): "viewer",
    ("GET", "/api/projects/{project_id}/boq/versions"): "viewer",
    ("GET", "/api/projects/{project_id}/boq/changes"): "viewer",
    ("POST", "/api/projects/{project_id}/materials/prepare"): "viewer",
    ("GET", "/api/projects/{project_id}/materials/status"): "viewer",
    ("GET", "/api/projects/{project_id}/materials"): "viewer",
    ("GET", "/api/projects/{project_id}/materials/elements"): "viewer",
    ("GET", "/api/projects/{project_id}/materials.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/schedules/categories"): "viewer",
    ("GET", "/api/projects/{project_id}/schedules/fields"): "viewer",
    ("POST", "/api/projects/{project_id}/schedules/run"): "viewer",
    ("POST", "/api/projects/{project_id}/schedules/export.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/schedules"): "viewer",
    ("POST", "/api/projects/{project_id}/schedules"): "editor",
    ("DELETE", "/api/projects/{project_id}/schedules/{schedule_id}"): "editor",
    ("POST", "/api/projects/{project_id}/boards/chart"): "viewer",
    ("POST", "/api/projects/{project_id}/boards/elements"): "viewer",
    ("GET", "/api/projects/{project_id}/boards/values"): "viewer",
    ("POST", "/api/projects/{project_id}/boards/export.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/boards"): "viewer",
    ("POST", "/api/projects/{project_id}/boards"): "editor",
    ("DELETE", "/api/projects/{project_id}/boards/{board_id}"): "editor",
    ("POST", "/api/projects/{project_id}/boards/templates"): "editor",
    ("DELETE", "/api/projects/{project_id}/boards/templates/{template_id}"): "editor",
    ("GET", "/api/acc/status"): "viewer",
    ("PUT", "/api/acc/app"): "admin",
    ("POST", "/api/acc/login"): "editor",
    ("GET", "/api/acc/callback"): "editor",
    ("POST", "/api/acc/logout"): "editor",
    ("GET", "/api/acc/hubs"): "editor",
    ("GET", "/api/acc/hubs/{hub_id}/projects"): "editor",
    ("GET", "/api/acc/hubs/{hub_id}/projects/{acc_project}/folders"): "editor",
    ("GET", "/api/acc/projects/{acc_project}/folders/{folder_id}"): "editor",
    ("GET", "/api/projects/{project_id}/acc/sets"): "viewer",
    ("POST", "/api/projects/{project_id}/acc/sets"): "editor",
    ("DELETE", "/api/projects/{project_id}/acc/sets/{set_id}"): "editor",
    ("POST", "/api/projects/{project_id}/acc/sets/{set_id}/import-geometry"): "editor",
    ("POST", "/api/projects/{project_id}/acc/sets/{set_id}/read-parameters"): "editor",
    ("POST", "/api/projects/{project_id}/acc/sets/{set_id}/link"): "editor",
    ("GET", "/api/projects/{project_id}/acc/sets/{set_id}/report"): "editor",
    ("GET", "/api/projects/{project_id}/acc/element"): "viewer",
    ("POST", "/api/projects/{project_id}/acc/sets/{set_id}/own-project"): "editor",
    ("POST", "/api/projects/{project_id}/acc/sets/{set_id}/reread"): "editor",
    ("POST", "/api/models/{model_id}/reprocess"): "editor",
    ("POST", "/api/models/{model_id}/own-project"): "editor",
    ("PATCH", "/api/projects/{project_id}/ai"): "admin",

    # Editor + Admin
    ("POST", "/api/projects"): "editor",
    ("POST", "/api/models/upload"): "editor",
    ("PATCH", "/api/models/{model_id}/placement"): "editor",
    ("PATCH", "/api/projects/{project_id}"): "editor",
    ("POST", "/api/projects/{project_id}/live-import"): "editor",
    ("POST", "/api/projects/{project_id}/export/gis"): "editor",
    ("POST", "/api/projects/{project_id}/viewpoints"): "editor",
    ("DELETE", "/api/viewpoints/{viewpoint_id}"): "editor",
    ("POST", "/api/projects/{project_id}/checks/run"): "editor",
    ("POST", "/api/projects/{project_id}/issues"): "editor",
    ("POST", "/api/projects/{project_id}/ai-changes/{change_id}/undo"): "editor",
    ("PATCH", "/api/issues/{issue_id}"): "editor",
    ("DELETE", "/api/issues/{issue_id}"): "editor",
    ("POST", "/api/issues/{issue_id}/comments"): "editor",
    ("POST", "/api/projects/{project_id}/issues/import-bcf"): "editor",
    ("PUT", "/api/projects/{project_id}/units/mapping"): "editor",
    ("POST", "/api/projects/{project_id}/units/rebuild"): "editor",
    ("POST", "/api/projects/{project_id}/units/excel-schedule"): "editor",
    ("POST", "/api/projects/{project_id}/commercial/import"): "editor",
    ("GET", "/api/projects/{project_id}/programme/template"): "editor",
    ("POST", "/api/projects/{project_id}/programme/import"): "editor",
    ("DELETE", "/api/projects/{project_id}/programme"): "editor",
    ("POST", "/api/projects/{project_id}/fix-pack/snapshot"): "editor",
    ("POST", "/api/projects/{project_id}/revisions/baseline"): "editor",
    ("GET", "/api/projects/{project_id}/cost/template"): "editor",
    ("POST", "/api/projects/{project_id}/cost/rates/import"): "editor",
    ("GET", "/api/projects/{project_id}/cost"): "editor",
    ("GET", "/api/projects/{project_id}/cost/cashflow"): "editor",
    ("GET", "/api/projects/{project_id}/cost/export.xlsx"): "editor",
    ("POST", "/api/projects/{project_id}/tours"): "editor",
    ("DELETE", "/api/projects/{project_id}/tours/{tour_id}"): "editor",
    ("POST", "/api/projects/{project_id}/kpis/snapshot"): "editor",
    ("POST", "/api/projects/{project_id}/issues/{issue_id}/photos"): "editor",
    ("DELETE", "/api/projects/{project_id}/issues/{issue_id}/photos/{photo_id}"): "editor",

    # Onboarding (T-022) & Preferences (T-023)
    ("GET", "/api/onboarding"): "viewer",
    ("POST", "/api/onboarding/ensure-demo"): "editor",
    ("POST", "/api/onboarding/guide"): "viewer",
    ("GET", "/api/preferences"): "viewer",
    ("PATCH", "/api/preferences"): "viewer",

    # Viewer + Editor + Admin
    ("GET", "/api/auth/me"): "viewer",
    ("GET", "/api/design-options/config"): "viewer",
    ("GET", "/api/design-options/status"): "viewer",
    ("GET", "/api/issues/{issue_id}"): "viewer",
    ("GET", "/api/issues/{issue_id}/snapshot"): "viewer",
    ("GET", "/api/issues/{issue_id}/comments/{comment_id}/snapshot"): "viewer",
    ("GET", "/api/llm/status"): "viewer",
    ("GET", "/api/llm/providers"): "viewer",
    ("GET", "/api/llm/mcp-config"): "viewer",
    ("POST", "/api/llm/setup-claude-mcp"): "admin",
    ("POST", "/api/llm/connect-local"): "admin",
    ("POST", "/api/llm/connect-cloud"): "admin",
    ("GET", "/api/models/compare"): "viewer",
    ("GET", "/api/models/compare/export-excel"): "viewer",
    ("GET", "/api/models/{model_id}"): "viewer",
    ("GET", "/api/models/{model_id}/elements"): "viewer",
    ("GET", "/api/models/{model_id}/elements/{global_id}"): "viewer",
    ("GET", "/api/models/{model_id}/frag"): "viewer",
    ("GET", "/api/models/{model_id}/spaces"): "viewer",
    ("GET", "/api/models/{model_id}/tree"): "viewer",
    ("GET", "/api/models/{model_id}/versions"): "viewer",
    ("GET", "/api/projects"): "viewer",
    ("GET", "/api/projects/{project_id}"): "viewer",
    ("GET", "/api/people"): "viewer",
    ("GET", "/api/projects/{project_id}/buildings-overview"): "viewer",
    ("GET", "/api/projects/{project_id}/checks"): "viewer",
    ("GET", "/api/projects/{project_id}/checks/export-excel"): "viewer",
    ("GET", "/api/projects/{project_id}/checks/summary"): "viewer",
    ("GET", "/api/projects/{project_id}/data-health"): "viewer",
    ("GET", "/api/projects/{project_id}/export-excel"): "viewer",
    ("GET", "/api/projects/{project_id}/fix-pack"): "viewer",
    ("GET", "/api/projects/{project_id}/fix-pack/bcf"): "viewer",
    ("GET", "/api/projects/{project_id}/fix-pack/excel"): "viewer",
    ("GET", "/api/projects/{project_id}/issues"): "viewer",
    ("GET", "/api/projects/{project_id}/ai-changes"): "viewer",
    ("GET", "/api/projects/{project_id}/issues/export-bcf"): "viewer",
    ("GET", "/api/projects/{project_id}/issues/{issue_id}/photos"): "viewer",
    ("GET", "/api/projects/{project_id}/issues/{issue_id}/photos/{photo_id}"): "viewer",
    ("GET", "/api/projects/{project_id}/issues/{issue_id}/photos/{photo_id}/thumb"): "viewer",
    ("GET", "/api/projects/{project_id}/snags.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/kpis"): "viewer",
    ("GET", "/api/projects/{project_id}/kpis/export.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/kpis/history"): "viewer",
    ("GET", "/api/projects/{project_id}/kpis/summary.pdf"): "viewer",
    ("GET", "/api/projects/{project_id}/location"): "viewer",
    ("GET", "/api/projects/{project_id}/models"): "viewer",
    ("GET", "/api/projects/{project_id}/programme"): "viewer",
    ("GET", "/api/projects/{project_id}/programme/links"): "viewer",
    ("GET", "/api/projects/{project_id}/programme/scurve"): "viewer",
    ("GET", "/api/projects/{project_id}/programme/status"): "viewer",
    ("GET", "/api/projects/{project_id}/phasing/timeline"): "viewer",
    ("GET", "/api/projects/{project_id}/properties"): "viewer",
    ("GET", "/api/projects/{project_id}/property-values"): "viewer",
    ("GET", "/api/projects/{project_id}/revisions/report"): "viewer",
    ("GET", "/api/projects/{project_id}/revisions/report.pdf"): "viewer",
    ("GET", "/api/projects/{project_id}/revisions/report.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/revisions/snapshots"): "viewer",
    ("GET", "/api/projects/{project_id}/sales/availability"): "viewer",
    ("GET", "/api/projects/{project_id}/sales/availability/export"): "viewer",
    ("GET", "/api/projects/{project_id}/search"): "viewer",
    ("GET", "/api/projects/{project_id}/spaces/dashboard"): "viewer",
    ("GET", "/api/projects/{project_id}/spaces/export-excel"): "viewer",
    ("GET", "/api/projects/{project_id}/tours"): "viewer",
    ("GET", "/api/projects/{project_id}/ai"): "viewer",
    ("GET", "/api/projects/{project_id}/tours/{tour_id}"): "viewer",
    ("GET", "/api/projects/{project_id}/units"): "viewer",
    ("GET", "/api/projects/{project_id}/units/mapping"): "viewer",
    ("GET", "/api/projects/{project_id}/units/schedule-template.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/units/{unit_key}"): "viewer",
    ("GET", "/api/projects/{project_id}/weekly-report.pdf"): "viewer",
    ("GET", "/api/projects/{project_id}/weekly-report.xlsx"): "viewer",
    ("GET", "/api/projects/{project_id}/viewpoints"): "viewer",
    ("GET", "/api/viewpoints/{viewpoint_id}"): "viewer",
    ("POST", "/api/projects/{project_id}/ask"): "viewer",
    ("POST", "/api/projects/{project_id}/export-excel"): "viewer",
    ("POST", "/api/projects/{project_id}/query"): "viewer",
}


def _collect_app_routes():
    """Traverse all routes and included routers registered in FastAPI app."""
    routes = []

    def extract(r_list, prefix=""):
        for r in r_list:
            if isinstance(r, APIRoute):
                if r.path in EXPLICIT_SKIPPED_ROUTES:
                    continue
                for m in r.methods:
                    if m in ("OPTIONS", "HEAD"):
                        continue
                    routes.append((m.upper(), prefix + r.path))
            elif hasattr(r, "original_router") and hasattr(r.original_router, "routes"):
                pfx = getattr(r.include_context, "prefix", "") if hasattr(r, "include_context") else ""
                extract(r.original_router.routes, prefix + pfx)
            elif hasattr(r, "routes"):
                extract(r.routes, prefix)

    extract(app.routes)
    return sorted(set(routes))


def test_every_api_route_is_in_role_matrix():
    """Ensures no route registered in FastAPI can be omitted from the role matrix."""
    app_routes = _collect_app_routes()
    for method, path in app_routes:
        if (method, path) not in ROLE_MATRIX:
            pytest.fail(f"Route ({method}, {path}) is not in the role matrix. Add this route to the role matrix.")

    # Also verify no obsolete routes in ROLE_MATRIX
    app_routes_set = set(app_routes)
    for method, path in ROLE_MATRIX.keys():
        assert (method, path) in app_routes_set, f"Obsolete route in role matrix: ({method}, {path})"


@pytest.fixture
def matrix_test_env(tmp_path, monkeypatch):
    """Sets up an isolated database with users for all roles, a test project, and processed sample A."""
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    samples = generate_all_samples(tmp_path / "samples")

    db = get_session_factory()()
    try:
        # Create users
        users = {}
        for role in ("admin", "editor", "viewer"):
            u = User(username=f"matrix_{role}", password_hash=hash_password("MatrixP@ss1"), role=role)
            db.add(u)
            db.commit()
            db.refresh(u)
            sess = create_user_session(db, u)
            users[role] = {"session_id": sess.id, "csrf_token": sess.csrf_token}

        # Extra probe user for user deletion/role update tests
        probe_user = User(username="matrix_probe_user", password_hash=hash_password("MatrixP@ss1"), role="viewer")
        db.add(probe_user)
        db.commit()
        db.refresh(probe_user)

        # Create project and model A
        proj = Project(name="Role Matrix Project")
        db.add(proj)
        db.commit()
        db.refresh(proj)

        fp = Path(samples["A"]["filepath"])
        m = ModelFile(
            project_id=proj.id,
            name="A",
            filename=fp.name,
            ifc_path=str(fp.resolve()),
            sha256="matrix_sample_a",
            status="uploaded",
        )
        db.add(m)
        db.commit()
        db.refresh(m)

        process_model_job(m.id, db)
        build_unit_register(db, proj.id)

        # Retrieve a unit key
        units_res = db.query(Project).filter(Project.id == proj.id).first()
        from app.models import Unit
        unit_obj = db.query(Unit).filter(Unit.project_id == proj.id).first()
        unit_key = unit_obj.unit_key if unit_obj else "Unit 101"

        return {
            "project_id": proj.id,
            "model_id": m.id,
            "unit_key": unit_key,
            "probe_user_id": probe_user.id,
            "users": users,
        }
    finally:
        db.close()


def test_role_matrix_access_enforcement(matrix_test_env):
    """Calls every API route as signed out, viewer, editor, and admin.

    Asserts below minimum role -> 401 or 403; at or above -> not 401/403.
    """
    env = matrix_test_env
    proj_id = env["project_id"]
    model_id = env["model_id"]
    unit_key = env["unit_key"]
    probe_uid = env["probe_user_id"]
    users = env["users"]

    roles_to_test = ["signed_out", "viewer", "editor", "admin"]
    app_routes = _collect_app_routes()

    for method, path_pattern in app_routes:
        min_role = ROLE_MATRIX[(method, path_pattern)]
        min_level = ROLE_LEVELS[min_role]

        # Parameter substitution
        # Use dummy 999999 for destructive DELETE endpoints to preserve test fixture integrity
        is_delete = method == "DELETE"
        path = (
            path_pattern
            .replace("{project_id}", "999999" if (is_delete and path_pattern.endswith("/{project_id}")) else str(proj_id))
            .replace("{model_id}", "999999" if is_delete else str(model_id))
            .replace("{user_id}", "999999" if is_delete else str(probe_uid))
            .replace("{unit_key}", unit_key)
            .replace("{global_id}", "dummy_global_id")
            .replace("{viewpoint_id}", "1")
            .replace("{issue_id}", "1")
            .replace("{tour_id}", "0" * 32)
            .replace("{member_id}", "999999")
            .replace("{guest_user_id}", "999999")
            .replace("{invitation_id}", "999999")
            .replace("{document_id}", "999999")
            .replace("{link_id}", "999999")
            .replace("{concept_id}", "999999")
            .replace("{photo_id}", "999999")
            .replace("{decision_id}", "999999")
            .replace("{schedule_id}", "nope")
            .replace("{board_id}", "nope")
            .replace("{set_id}", "nope")
            .replace("{hub_id}", "b.nope")
            .replace("{acc_project}", "b.nope")
            .replace("{folder_id}", "nope")
            .replace("{template_id}", "nope")
            .replace("{token_id}", "999999")
        )

        for role in roles_to_test:
            client = TestClient(app)
            headers = {}

            # Don't destroy sessions with logout in the loop
            if path_pattern == "/api/auth/logout" and role != "signed_out":
                db = get_session_factory()()
                try:
                    temp_u = User(username=f"tmp_logout_{role}", password_hash=hash_password("p"), role=role)
                    db.add(temp_u)
                    db.commit()
                    temp_sess = create_user_session(db, temp_u)
                    client.cookies.set("session_id", temp_sess.id)
                    headers["X-CSRF-Token"] = temp_sess.csrf_token
                finally:
                    db.close()
            elif role != "signed_out":
                sess_info = users[role]
                client.cookies.set("session_id", sess_info["session_id"])
                headers["X-CSRF-Token"] = sess_info["csrf_token"]

            # Perform request
            if method == "GET":
                resp = client.get(path, headers=headers)
            elif method == "POST":
                resp = client.post(path, json={}, headers=headers)
            elif method == "PUT":
                resp = client.put(path, json={}, headers=headers)
            elif method == "PATCH":
                resp = client.patch(path, json={}, headers=headers)
            elif method == "DELETE":
                resp = client.delete(path, headers=headers)
            else:
                pytest.fail(f"Unhandled method: {method}")

            current_level = ROLE_LEVELS.get(role, -1)

            if current_level < min_level:
                if role == "signed_out":
                    assert resp.status_code in (401, 403), (
                        f"Expected 401/403 for signed_out on {method} {path_pattern}, got {resp.status_code}"
                    )
                else:
                    assert resp.status_code == 403, (
                        f"Expected 403 for {role} on {method} {path_pattern} (min {min_role}), got {resp.status_code}"
                    )
            else:
                assert resp.status_code not in (401, 403), (
                    f"Unexpected {resp.status_code} for {role} on {method} {path_pattern} (min {min_role}): {resp.text[:200]}"
                )


def test_viewer_never_sees_price_or_cost(matrix_test_env):
    """Confirms that as viewer, /units, /commercial, /cost*, and sales exports never expose price keys."""
    env = matrix_test_env
    proj_id = env["project_id"]
    unit_key = env["unit_key"]
    viewer_info = env["users"]["viewer"]
    admin_info = env["users"]["admin"]

    # 1. Populate commercial data with price using admin
    db = get_session_factory()()
    try:
        csv_commercial = f"unit_key,status,price,notes\n{unit_key},sold,1500000,Confidential Buyer\n".encode("utf-8")
        import_commercial_data(db, proj_id, csv_commercial, "commercial.csv", mode="commit")

        csv_rates = (
            b"Code,Description,Category,Type filter,Building,Level,Measure,Rate\n"
            b"W1,Blockwork,Walls,,,,m2,120\n"
        )
        import_rates(db, proj_id, csv_rates, "rates.csv", mode="commit")
    finally:
        db.close()

    # 2. Check as viewer
    v_client = TestClient(app)
    v_client.cookies.set("session_id", viewer_info["session_id"])
    v_headers = {"X-CSRF-Token": viewer_info["csrf_token"]}

    # /units: list of units
    r_units = v_client.get(f"/api/projects/{proj_id}/units")
    assert r_units.status_code == 200
    units_data = r_units.json()["units"]
    target_unit = next((u for u in units_data if u["unit_key"] == unit_key), None)
    assert target_unit is not None
    assert target_unit["price"] is None, "Viewer must not see price value in /units"
    assert target_unit["notes"] is None, "Viewer must not see notes value in /units"

    # /units/{unit_key}: single unit
    r_single = v_client.get(f"/api/projects/{proj_id}/units/{unit_key}")
    assert r_single.status_code == 200
    assert r_single.json()["price"] is None, "Viewer must not see price in /units/{key}"
    assert r_single.json()["notes"] is None, "Viewer must not see notes in /units/{key}"

    # /sales/availability
    r_avail = v_client.get(f"/api/projects/{proj_id}/sales/availability")
    assert r_avail.status_code == 200
    avail_data = r_avail.json()
    for summary_row in avail_data.get("summary", []):
        assert summary_row.get("total_price") is None, "Viewer must not see total_price in availability summary"

    # /sales/availability/export
    r_export = v_client.get(f"/api/projects/{proj_id}/sales/availability/export")
    assert r_export.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_export.content))
    for sheetname in wb.sheetnames:
        sheet = wb[sheetname]
        for row in sheet.iter_rows(values_only=True):
            for cell_val in row:
                if cell_val is not None:
                    assert "1500000" not in str(cell_val), "Viewer export Excel leaked price value"
                    # Header shouldn't include 'Price' or 'Total Price'
                    if isinstance(cell_val, str):
                        assert "Total Price" not in cell_val, f"Viewer export Excel leaked column: {cell_val}"

    # Commercial import is forbidden for viewer
    r_comm_import = v_client.post(
        f"/api/projects/{proj_id}/commercial/import",
        files={"file": ("c.csv", b"unit_key,price\n1,100", "text/csv")},
        headers=v_headers,
    )
    assert r_comm_import.status_code == 403, "Viewer must be forbidden from /commercial/import"

    # Cost endpoints forbidden for viewer
    assert v_client.get(f"/api/projects/{proj_id}/cost").status_code == 403
    assert v_client.get(f"/api/projects/{proj_id}/cost/cashflow").status_code == 403
    assert v_client.get(f"/api/projects/{proj_id}/cost/export.xlsx").status_code == 403
    assert v_client.get(f"/api/projects/{proj_id}/cost/template").status_code == 403
    assert v_client.post(f"/api/projects/{proj_id}/cost/rates/import", headers=v_headers).status_code == 403

    # 3. Verify admin DOES see price and cost normally
    a_client = TestClient(app)
    a_client.cookies.set("session_id", admin_info["session_id"])
    r_admin_units = a_client.get(f"/api/projects/{proj_id}/units")
    assert r_admin_units.status_code == 200
    admin_target = next((u for u in r_admin_units.json()["units"] if u["unit_key"] == unit_key), None)
    assert admin_target is not None
    assert admin_target["price"] == 1500000.0, "Admin must see price in /units"

    assert a_client.get(f"/api/projects/{proj_id}/cost").status_code == 200

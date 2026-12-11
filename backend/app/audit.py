"""Platform: audit trail.

One middleware records every successful change (POST / PUT / PATCH / DELETE with a 2xx answer) and every export or
download (GET of a route ending in .xlsx/.pdf/.zip/.csv/.bcfzip, "export", "bcf", "frag" or "template"): time, firm,
user, the route pattern as the action, the project and object ids from the path, and the status. Request bodies are
never stored (they can hold prices or personal data). Sign-in itself is recorded by the route pattern of /login.

Append-only: there is no route that edits or deletes entries. A failure to write an entry never fails the request
(it is logged), so read-only runs (the overnight guard) keep working.
"""
import logging
import re
from typing import Optional

from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

logger = logging.getLogger("masterplan.audit")

_EXPORT_RE = re.compile(r"(\.(xlsx|pdf|zip|csv|bcfzip)$)|(/(export[^/]*|bcf|frag|template)$)")
_ID_PARAMS = ("model_id", "issue_id", "viewpoint_id", "user_id", "tour_id", "unit_key")


def should_audit(method: str, route_path: str, status: int) -> bool:
    if not (200 <= status < 300) or not route_path.startswith("/api/"):
        return False
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        return True
    return method == "GET" and bool(_EXPORT_RE.search(route_path))


def _write(scope_route: str, method: str, path_params: dict, status: int, cookies: dict, audit_username: Optional[str] = None) -> None:
    from app.database import get_session_factory
    from app.models import AuditEntry, ModelFile, Project, User, UserSession
    from app.tenancy import default_firm_id

    db = get_session_factory()()
    try:
        user: Optional[User] = None
        sid = cookies.get("session_id")
        if sid:
            sess = db.query(UserSession).filter(UserSession.id == sid).first()
            user = db.get(User, sess.user_id) if sess else None
        pid = path_params.get("project_id")
        try:
            pid = int(pid) if pid is not None else None
        except (TypeError, ValueError):
            pid = None
        if pid is None and "model_id" in path_params:
            try:
                mid = int(path_params["model_id"])
                m = db.get(ModelFile, mid)
                if m is not None:
                    pid = m.project_id
            except Exception:
                pass
        org = user.org_id if user is not None and user.org_id is not None else None
        if org is None and pid is not None:
            p = db.get(Project, pid)
            org = p.org_id if p is not None else None
        if org is None:
            org = default_firm_id(db)
        ids = " ".join(f"{k}={path_params[k]}" for k in _ID_PARAMS if k in path_params)[:500]
        final_username = audit_username or (user.username if user else "(not signed in / sign-in off)")
        db.add(AuditEntry(org_id=org, user_id=user.id if user else None,
                          username=final_username[:100],
                          method=method, action=scope_route[:255], project_id=pid, object_ids=ids, status=status))
        db.commit()
    except Exception as e:  # noqa: BLE001 - never fail the request because of the audit trail
        db.rollback()
        logger.warning(f"Audit entry not written ({method} {scope_route}): {e}")
    finally:
        db.close()


class AuditMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        route = request.scope.get("route")
        route_path = getattr(route, "path", None) or ""
        if should_audit(request.method, route_path, response.status_code):
            audit_username = getattr(request.state, "audit_username", None)
            await run_in_threadpool(_write, route_path, request.method, dict(request.scope.get("path_params") or {}),
                                    response.status_code, dict(request.cookies), audit_username=audit_username)
        return response

"""T-018: Hosted low-memory guards (MT_HOSTED=1) — upload size cap, single heavy-job slot,
charge-only-on-success, peak RSS logging, /api/health memory_mb, and unchanged in-house mode.
"""
import logging
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import account_link as al
from app.auth import create_user_session, hash_password
from app.config import settings
from app.database import get_session_factory
from app.main import app
from app.models import Project, User

KEY = "k" * 40
ACCT = {"id": "c" * 32, "name": "Cara Tester", "email": "cara@example.com"}

MINIMAL_IFC = (
    b"ISO-10303-21;\n"
    b"HEADER;\n"
    b"FILE_DESCRIPTION(('ViewDefinition [CoordinationView]'),'2;1');\n"
    b"FILE_NAME('t018_min.ifc','2026-12-09T00:00:00',(''),(''),'','','');\n"
    b"FILE_SCHEMA(('IFC4'));\n"
    b"ENDSEC;\n"
    b"DATA;\n"
    b"#1=IFCPROJECT('0t01800000000000000001',$,'Test',$,$,$,$,$,$);\n"
    b"ENDSEC;\n"
    b"END-ISO-10303-21;\n"
)


@pytest.fixture
def hosted_env(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    monkeypatch.setenv("MT_HOSTED", "1")
    monkeypatch.setenv("MT_PUBLIC_ORIGIN", "https://twin.example.com")
    monkeypatch.setenv("ACCOUNT_URL", "https://account.example.com")
    monkeypatch.setenv("ACCOUNT_SERVICE_KEY", KEY)
    state = {"credits": 10, "usage": [], "session_calls": 0}

    def fake_post(path, body):
        if body.get("token") != "tok-cara":
            return 401, {"detail": "not signed in"}
        st = {
            "user": ACCT,
            "credits": state["credits"],
            "free_credits": 500,
            "subscription": {"active": False},
            "can_run": state["credits"] > 0,
        }
        if path == "/internal/session":
            state["session_calls"] += 1
            return 200, st
        if path == "/internal/usage":
            state["usage"].append((body["app"], body["action"]))
            if state["credits"] <= 0:
                return 402, {
                    **st,
                    "message": "Your 500 free credits are used up.",
                    "subscribe_url": "https://account.example.com/billing/subscribe",
                }
            state["credits"] -= 1
            return 200, {**st, "allowed": True, "credits": state["credits"]}
        return 404, {}

    monkeypatch.setattr(al, "_post", fake_post)
    al._cache.clear()
    yield state
    al._cache.clear()


def _signed_in_client():
    c = TestClient(app, follow_redirects=False, base_url="https://testserver")
    c.cookies.set("rea_session", "tok-cara")
    r = c.get("/api/auth/rea", params={"next": "/"})
    assert r.status_code == 303, r.text
    st = c.get("/api/auth/status").json()
    return c, {"X-CSRF-Token": st["csrf_token"]}


def test_default_hosted_upload_limit_is_150_mb(monkeypatch):
    monkeypatch.setenv("MT_HOSTED", "1")
    monkeypatch.delenv("MT_MAX_UPLOAD_MB", raising=False)
    assert settings.max_upload_mb_hosted == 150
    assert settings.max_upload_size_bytes == 150 * 1024 * 1024
    assert settings.hosted_upload_limit_message == (
        "This model is larger than the web version allows (150 MB). Use the desktop version for big models."
    )


def test_hosted_oversized_upload_413_early_and_no_credit_charged(hosted_env, monkeypatch):
    monkeypatch.setenv("MT_MAX_UPLOAD_MB", "1")
    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Oversize Early"}, headers=h).json()["id"]

    # 1.1 MB payload exceeds Content-Length early check (> 1 MB + 8 KB slack)
    big_payload = MINIMAL_IFC + (b" " * (1024 * 1024 + 100 * 1024))
    r = c.post(
        "/api/models/upload",
        data={"project_id": str(pid)},
        files={"file": ("too_big.ifc", big_payload, "application/octet-stream")},
        headers=h,
    )
    assert r.status_code == 413, r.text
    assert r.json()["detail"] == (
        "This model is larger than the web version allows (1 MB). Use the desktop version for big models."
    )
    assert hosted_env["usage"] == []
    assert hosted_env["credits"] == 10


def test_hosted_oversized_upload_streaming_413_and_no_credit_charged(hosted_env, monkeypatch):
    monkeypatch.setenv("MT_MAX_UPLOAD_MB", "1")
    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Oversize Stream"}, headers=h).json()["id"]

    # Slightly over 1 MB (within 8 KB multipart header slack) -> caught during streaming write
    borderline_payload = MINIMAL_IFC + (b" " * (1024 * 1024 + 512 - len(MINIMAL_IFC)))
    r = c.post(
        "/api/models/upload",
        data={"project_id": str(pid)},
        files={"file": ("borderline.ifc", borderline_payload, "application/octet-stream")},
        headers=h,
    )
    assert r.status_code == 413, r.text
    assert r.json()["detail"] == (
        "This model is larger than the web version allows (1 MB). Use the desktop version for big models."
    )
    assert hosted_env["usage"] == []
    assert hosted_env["credits"] == 10


def test_hosted_busy_slot_returns_503_retry_after_and_no_credit(hosted_env):
    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Slot Busy"}, headers=h).json()["id"]

    assert al._heavy_slot.acquire(blocking=False)
    try:
        r_boq = c.get(f"/api/projects/{pid}/boq.xlsx")
        assert r_boq.status_code == 503, r_boq.text
        assert r_boq.headers.get("retry-after") == "30"
        assert r_boq.json()["detail"] == "Another heavy job is running. Try again in a minute."

        r_up = c.post(
            "/api/models/upload",
            data={"project_id": str(pid)},
            files={"file": ("small.ifc", MINIMAL_IFC, "application/octet-stream")},
            headers=h,
        )
        assert r_up.status_code == 503, r_up.text
        assert r_up.headers.get("retry-after") == "30"
        assert r_up.json()["detail"] == "Another heavy job is running. Try again in a minute."
    finally:
        al._heavy_slot.release()

    # Zero credits charged while busy
    assert hosted_env["usage"] == []
    assert hosted_env["credits"] == 10

    # Once free, the export succeeds and charges exactly 1 credit
    r_ok = c.get(f"/api/projects/{pid}/boq.xlsx")
    assert r_ok.status_code == 200, r_ok.text
    assert hosted_env["usage"] == [("twin", "export boq")]
    assert hosted_env["credits"] == 9


def test_hosted_errors_do_not_charge_credits_and_release_slot(hosted_env, monkeypatch):
    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Error Free"}, headers=h).json()["id"]

    # 1. Invalid IFC (400) -> 0 credits
    r_bad = c.post(
        "/api/models/upload",
        data={"project_id": str(pid)},
        files={"file": ("not_ifc.ifc", b"NOT AN IFC HEADER", "application/octet-stream")},
        headers=h,
    )
    assert r_bad.status_code == 400
    assert hosted_env["usage"] == []

    # 2. Missing project (404) -> 0 credits
    r_404 = c.get("/api/projects/9999999/boq.xlsx")
    assert r_404.status_code == 404
    assert hosted_env["usage"] == []

    # 3. Unexpected 500 inside route -> 0 credits and slot is released
    import app.api.boq as boq_api

    def boom(*_a, **_kw):
        raise RuntimeError("simulated export crash")

    monkeypatch.setattr(boq_api, "boq_xlsx", boom)
    c_no_raise = TestClient(app, raise_server_exceptions=False, base_url="https://testserver")
    c_no_raise.cookies.update(c.cookies)
    r_500 = c_no_raise.get(f"/api/projects/{pid}/boq.xlsx")
    assert r_500.status_code == 500
    assert hosted_env["usage"] == []
    assert hosted_env["credits"] == 10
    assert not al._heavy_slot.locked()


def test_hosted_success_charges_one_credit_and_logs_peak_rss(hosted_env, caplog):
    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Success Charge"}, headers=h).json()["id"]

    with caplog.at_level(logging.INFO, logger="masterplan_twin.hosted"):
        r = c.get(f"/api/projects/{pid}/boq.xlsx")
    assert r.status_code == 200, r.text
    assert hosted_env["usage"] == [("twin", "export boq")]
    assert hosted_env["credits"] == 9
    assert any("heavy_job action=export boq ok=True" in rec.message and "rss_peak_mb=" in rec.message for rec in caplog.records)


def test_inhouse_mode_unchanged(monkeypatch):
    monkeypatch.delenv("MT_HOSTED", raising=False)
    monkeypatch.setenv("MT_MAX_UPLOAD_MB", "1")
    # In-house keeps the 2 GB default (ignores hosted MT_MAX_UPLOAD_MB)
    assert settings.max_upload_size_bytes == 2 * 1024 * 1024 * 1024

    c = TestClient(app)
    pid = c.post("/api/projects", json={"name": "InHouse Project"}).json()["id"]

    # Holding _heavy_slot does NOT block in-house exports
    assert al._heavy_slot.acquire(blocking=False)
    try:
        r = c.get(f"/api/projects/{pid}/boq.xlsx")
        assert r.status_code == 200, r.text
    finally:
        al._heavy_slot.release()


def test_health_includes_memory_mb_and_details_stays_admin_only(monkeypatch):
    c = TestClient(app)
    for ep in ("/health", "/api/health"):
        r = c.get(ep)
        assert r.status_code == 200
        body = r.json()
        assert "memory_mb" in body
        assert isinstance(body["memory_mb"], (int, float))
        assert body["memory_mb"] > 0

    # Admin-only details stay admin-only
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        viewer = User(username="t018_viewer", password_hash=hash_password("pw"), role="viewer", created_at=datetime.utcnow())
        db.add(viewer)
        db.commit()
        tok = create_user_session(db, viewer).id
    finally:
        db.close()

    assert c.get("/api/health/details").status_code == 401
    assert c.get("/api/health/details", cookies={"session_id": tok}).status_code == 403

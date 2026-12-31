"""T-021: Credit charging edge cases in hosted mode (MT_HOSTED=1):
1. Account service down (5xx/timeout) during charge after a successful route returns 200 with the file,
   records the unpaid charge in pending_credit_charges, and retries with backoff using the same request_id.
2. Repeated retries never double-charge (verified against both mock and real platform/account use_credit).
3. IFC upload whose background conversion fails charges nothing (while 0-credit users are still refused 402 up front).
4. IFC upload whose background conversion succeeds charges exactly 1 credit.
5. In-house mode (MT_HOSTED unset) is completely unchanged.
6. Alembic migration d1f2a3b4c5e6 is single-head, idempotent after create_all(), and has a working downgrade.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app import account_link as al
from app.database import get_session_factory
from app.main import app
from app.models import Base, ModelFile, PendingCreditCharge
from app.sample_generator import generate_all_samples
from app.worker import process_next_queued_job

KEY = "k" * 40
ACCT = {"id": "d" * 32, "name": "Dana Tester", "email": "dana@example.com"}

BROKEN_IFC = (
    b"ISO-10303-21;\n"
    b"HEADER;\n"
    b"FILE_DESCRIPTION(('broken'),'2;1');\n"
    b"ENDSEC;\n"
    b"DATA;\n"
    b"NOT VALID STEP SYNTAX AT ALL ###\n"
    b"ENDSEC;\n"
    b"END-ISO-10303-21;\n"
)


@pytest.fixture
def hosted_state(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    monkeypatch.setenv("MT_HOSTED", "1")
    monkeypatch.setenv("MT_PUBLIC_ORIGIN", "https://twin.example.com")
    monkeypatch.setenv("ACCOUNT_URL", "https://account.example.com")
    monkeypatch.setenv("ACCOUNT_SERVICE_KEY", KEY)

    state = {
        "credits": 10,
        "usage_down": False,
        "usage_calls": [],
        "settled_rids": set(),
    }

    def fake_post(path, body):
        if path == "/internal/usage-by-user":
            # T-037: settled by account id with the service key; no session token involved
            if body.get("user_id") != ACCT["id"]:
                return 404, {"detail": "No such account."}
        elif state.get("signed_out") or body.get("token") != "tok-dana":
            return 401, {"detail": "not signed in"}
        st = {
            "user": ACCT,
            "credits": state["credits"],
            "free_credits": 500,
            "subscription": {"active": False},
            "can_run": state["credits"] > 0,
        }
        if path == "/internal/session":
            return 200, st
        if path in ("/internal/usage", "/internal/usage-by-user"):
            rid = body["request_id"]
            state["usage_calls"].append((body["app"], body["action"], rid))
            if state["usage_down"]:
                return 503, {"detail": "The account service could not be reached."}
            if rid in state["settled_rids"]:
                return 200, {**st, "allowed": True, "charged": True, "repeat": True, "credits": state["credits"]}
            if state["credits"] <= 0:
                return 402, {
                    **st,
                    "message": "Your 500 free credits are used up.",
                    "subscribe_url": "https://account.example.com/billing/subscribe",
                }
            state["credits"] -= 1
            state["settled_rids"].add(rid)
            return 200, {**st, "allowed": True, "charged": True, "credits": state["credits"]}
        return 404, {}

    monkeypatch.setattr(al, "_post", fake_post)
    al._cache.clear()
    # Clean any leftover pending rows from prior tests
    db = get_session_factory()()
    try:
        db.query(PendingCreditCharge).delete()
        db.commit()
    finally:
        db.close()
    yield state
    al._cache.clear()


def _signed_in_client():
    c = TestClient(app, follow_redirects=False, base_url="https://testserver")
    c.cookies.set("rea_session", "tok-dana")
    r = c.get("/api/auth/rea", params={"next": "/"})
    assert r.status_code == 303, r.text
    st = c.get("/api/auth/status").json()
    return c, {"X-CSRF-Token": st["csrf_token"]}


def test_alembic_single_head_and_migration_roundtrip(monkeypatch, tmp_path):
    from app.database import get_engine

    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1, f"Expected a single Alembic head, got {heads}"
    assert script.get_revision("d1f2a3b4c5e6") is not None

    # 1. Idempotent upgrade after create_all(), then downgrade and upgrade again (same pattern as test_s1_migration)
    assert "pending_credit_charges" in inspect(get_engine()).get_table_names()
    command.stamp(cfg, "c9e5a1b3f4d6")
    command.upgrade(cfg, "d1f2a3b4c5e6")
    assert "pending_credit_charges" in inspect(get_engine()).get_table_names()

    command.downgrade(cfg, "c9e5a1b3f4d6")
    assert "pending_credit_charges" not in inspect(get_engine()).get_table_names()

    command.upgrade(cfg, "d1f2a3b4c5e6")
    assert "pending_credit_charges" in inspect(get_engine()).get_table_names()
    cols = {c["name"] for c in inspect(get_engine()).get_columns("pending_credit_charges")}
    assert {"request_id", "username", "action", "model_id", "status", "attempts", "next_retry_at"} <= cols


def test_charge_failure_after_success_returns_200_and_retries_once(hosted_state):
    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Charge Outage"}, headers=h).json()["id"]

    # Account service session check works, but /internal/usage is down (503)
    hosted_state["usage_down"] = True
    r = c.get(f"/api/projects/{pid}/boq.xlsx")
    assert r.status_code == 200, r.text
    assert len(r.content) > 100
    assert hosted_state["credits"] == 10
    assert len(hosted_state["usage_calls"]) == 1
    first_rid = hosted_state["usage_calls"][0][2]

    # Unpaid charge is recorded in DB
    db = get_session_factory()()
    try:
        rows = db.query(PendingCreditCharge).all()
        assert len(rows) == 1
        row = rows[0]
        assert row.status == "pending"
        assert row.action == "export boq"
        assert row.username == "rea:" + ACCT["id"]
        assert row.attempts == 1
        assert row.request_id == first_rid
        assert row.next_retry_at > row.created_at
    finally:
        db.close()

    # Not due yet at created_at -> retry_pending_charges does nothing
    assert al.retry_pending_charges(now_dt=datetime.utcnow() - timedelta(seconds=10)) == 0
    assert hosted_state["credits"] == 10

    # Account service recovers and backoff elapses -> retried and charged exactly once
    hosted_state["usage_down"] = False
    future = datetime.utcnow() + timedelta(seconds=30)
    assert al.retry_pending_charges(now_dt=future) == 1
    assert hosted_state["credits"] == 9
    assert len(hosted_state["usage_calls"]) == 2
    assert hosted_state["usage_calls"][1][2] == first_rid

    # Settled row has token wiped and subsequent retries do nothing
    db = get_session_factory()()
    try:
        row = db.query(PendingCreditCharge).one()
        assert row.status == "charged"
        assert row.attempts == 2
        assert row.charged_at is not None
    finally:
        db.close()

    assert al.retry_pending_charges(now_dt=future + timedelta(minutes=10)) == 0
    assert hosted_state["credits"] == 9


def test_repeated_retries_never_double_charge_with_real_account_service(monkeypatch, tmp_path):
    """Proves end-to-end against platform/account's real use_credit() that replaying the same request_id
    (e.g. after a network timeout on response) never double-charges the user."""
    import importlib.util
    import types

    repo_root = Path(__file__).resolve().parents[2]
    acct_app_dir = repo_root / "platform" / "account" / "app"
    pkg_name = "_rea_acct_testpkg"
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(acct_app_dir)]
        sys.modules[pkg_name] = pkg
        for mod_name in ("config", "db", "security", "providers", "service"):
            spec = importlib.util.spec_from_file_location(f"{pkg_name}.{mod_name}", acct_app_dir / f"{mod_name}.py")
            mod = importlib.util.module_from_spec(spec)
            sys.modules[f"{pkg_name}.{mod_name}"] = mod
            spec.loader.exec_module(mod)

    acct_db_mod = sys.modules[f"{pkg_name}.db"]
    acct_svc_mod = sys.modules[f"{pkg_name}.service"]
    Ledger = acct_db_mod.Ledger
    AcctUser = acct_db_mod.User
    make_engine = acct_db_mod.make_engine
    make_sessionmaker = acct_db_mod.make_sessionmaker
    use_credit = acct_svc_mod.use_credit

    eng = make_engine(f"sqlite:///{(tmp_path / 'acct.sqlite').as_posix()}")
    AcctSession = make_sessionmaker(eng)
    adb = AcctSession()
    acct_user = AcctUser(email="repeat@example.com", name="Repeat User", credits=5, free_granted=True)
    adb.add(acct_user)
    adb.commit()
    adb.refresh(acct_user)

    monkeypatch.setenv("MT_HOSTED", "1")
    call_count = {"n": 0}

    def flaky_post(path, body):
        assert path == "/internal/usage-by-user"
        assert body["user_id"] == acct_user.id and "token" not in body
        call_count["n"] += 1
        # First call commits on account service, then simulates a network timeout on the way back!
        res = use_credit(adb, acct_user, body["app"], body["action"], body["request_id"])
        adb.commit()
        if call_count["n"] == 1:
            return 503, {"detail": "simulated timeout after commit"}
        return 200, res

    monkeypatch.setattr(al, "_post", flaky_post)
    db = get_session_factory()()
    try:
        db.query(PendingCreditCharge).delete()
        now_dt = datetime.utcnow()
        row = PendingCreditCharge(
            request_id="idem-test-req-0001",
            username=f"rea:{acct_user.id}",
            action="export boq",
            status="pending",
            attempts=0,
            created_at=now_dt,
            next_retry_at=now_dt,
        )
        db.add(row)
        db.commit()

        # Attempt 1: account commits (-1 credit -> 4), Twin sees 503 and schedules retry
        assert al.retry_pending_charges(db=db, now_dt=now_dt + timedelta(seconds=1)) == 1
        adb.refresh(acct_user)
        assert acct_user.credits == 4
        db.refresh(row)
        assert row.status == "pending"

        # Attempt 2: Twin retries with the EXACT SAME request_id -> account returns repeat=True, credits stay 4!
        assert al.retry_pending_charges(db=db, now_dt=now_dt + timedelta(seconds=60)) == 1
        adb.refresh(acct_user)
        assert acct_user.credits == 4
        db.refresh(row)
        assert row.status == "charged"

        # Attempt 3: no more pending charges
        assert al.retry_pending_charges(db=db, now_dt=now_dt + timedelta(minutes=10)) == 0
        assert adb.query(Ledger).filter(Ledger.user_id == acct_user.id).count() == 1
    finally:
        db.close()
        adb.close()
        eng.dispose()


def test_failed_ifc_conversion_charges_nothing(hosted_state):
    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Failed Conv"}, headers=h).json()["id"]

    r = c.post(
        "/api/models/upload",
        data={"project_id": str(pid)},
        files={"file": ("broken_body.ifc", BROKEN_IFC, "application/octet-stream")},
        headers=h,
    )
    assert r.status_code == 202, r.text
    mid = r.json()["id"]

    # Upload accepted, credit NOT charged yet
    assert hosted_state["credits"] == 10
    assert hosted_state["usage_calls"] == []

    # Worker runs conversion -> fails -> deferred charge is cancelled, 0 credits spent
    assert process_next_queued_job() is True
    db = get_session_factory()()
    try:
        m = db.get(ModelFile, mid)
        assert m is not None and m.status == "failed"
        pcc = db.query(PendingCreditCharge).filter(PendingCreditCharge.model_id == mid).one()
        assert pcc.status == "cancelled"
    finally:
        db.close()

    assert hosted_state["credits"] == 10
    assert hosted_state["usage_calls"] == []


def test_successful_ifc_conversion_charges_exactly_one_credit_and_zero_credits_refused(hosted_state, tmp_path):
    samples = generate_all_samples(tmp_path)
    ifc_bytes = Path(samples["A"]["filepath"]).read_bytes()

    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Success Conv"}, headers=h).json()["id"]

    r = c.post(
        "/api/models/upload",
        data={"project_id": str(pid)},
        files={"file": ("sample_a.ifc", ifc_bytes, "application/octet-stream")},
        headers=h,
    )
    assert r.status_code == 202, r.text
    mid = r.json()["id"]

    # Deferred: 0 credits spent until worker finishes
    assert hosted_state["credits"] == 10
    assert hosted_state["usage_calls"] == []

    # Worker converts successfully -> charges exactly 1 credit
    assert process_next_queued_job() is True
    db = get_session_factory()()
    try:
        m = db.get(ModelFile, mid)
        assert m is not None and m.status == "ready"
        pcc = db.query(PendingCreditCharge).filter(PendingCreditCharge.model_id == mid).one()
        assert pcc.status == "charged"
        assert pcc.attempts == 1
    finally:
        db.close()

    assert hosted_state["credits"] == 9
    assert len(hosted_state["usage_calls"]) == 1
    assert hosted_state["usage_calls"][0][:2] == ("twin", "ifc upload")

    # Free user at 0 credits is still refused early (402) at upload time
    hosted_state["credits"] = 0
    r_zero = c.post(
        "/api/models/upload",
        data={"project_id": str(pid)},
        files={"file": ("blocked.ifc", BROKEN_IFC, "application/octet-stream")},
        headers=h,
    )
    assert r_zero.status_code == 402
    assert len(hosted_state["usage_calls"]) == 1


def test_inhouse_mode_unchanged_for_pending_charges(monkeypatch):
    monkeypatch.delenv("MT_HOSTED", raising=False)
    monkeypatch.delenv("MT_AUTH_ENABLED", raising=False)

    db = get_session_factory()()
    try:
        db.query(PendingCreditCharge).delete()
        db.commit()
    finally:
        db.close()

    c = TestClient(app)
    pid = c.post("/api/projects", json={"name": "InHouse T021"}).json()["id"]
    assert c.get(f"/api/projects/{pid}/boq.xlsx").status_code == 200
    assert al.retry_pending_charges() == 0

    db = get_session_factory()()
    try:
        assert db.query(PendingCreditCharge).count() == 0
    finally:
        db.close()


# ---------------------------------------------------------------- T-037: no user session tokens at rest

def test_t037_session_token_column_dropped_and_migration_roundtrip():
    from sqlalchemy import text

    from app.database import get_engine

    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1 and script.get_revision("a4c6e8f0b2d1") is not None
    assert "session_token" not in PendingCreditCharge.__table__.c

    eng = get_engine()
    cols = lambda: {c["name"] for c in inspect(eng).get_columns("pending_credit_charges")}  # noqa: E731
    command.stamp(cfg, "f3b4c5d6e7a8")
    if "session_token" not in cols():
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE pending_credit_charges ADD COLUMN session_token VARCHAR(256)"))
    assert "session_token" in cols()
    command.upgrade(cfg, "a4c6e8f0b2d1")
    assert "session_token" not in cols()
    command.downgrade(cfg, "f3b4c5d6e7a8")
    assert "session_token" in cols()
    command.upgrade(cfg, "head")
    assert "session_token" not in cols()


def test_t037_conversion_finishing_after_sign_out_is_charged_once(hosted_state, tmp_path):
    samples = generate_all_samples(tmp_path)
    ifc_bytes = Path(samples["A"]["filepath"]).read_bytes()
    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Signed Out Conv"}, headers=h).json()["id"]
    r = c.post("/api/models/upload", data={"project_id": str(pid)},
               files={"file": ("sample_a.ifc", ifc_bytes, "application/octet-stream")}, headers=h)
    assert r.status_code == 202, r.text
    mid = r.json()["id"]

    hosted_state["signed_out"] = True          # the user's session ends before the worker finishes
    assert process_next_queued_job() is True
    db = get_session_factory()()
    try:
        pcc = db.query(PendingCreditCharge).filter(PendingCreditCharge.model_id == mid).one()
        assert pcc.status == "charged" and pcc.attempts == 1
    finally:
        db.close()
    assert hosted_state["credits"] == 9
    assert hosted_state["usage_calls"][-1][:2] == ("twin", "ifc upload")
    # a retry pass afterwards charges nothing more
    assert al.retry_pending_charges(now_dt=datetime.utcnow() + timedelta(hours=1)) == 0
    assert hosted_state["credits"] == 9


def test_t037_rows_without_a_rea_account_fail_without_calling_the_service(hosted_state):
    db = get_session_factory()()
    try:
        now_dt = datetime.utcnow()
        row = PendingCreditCharge(request_id="noacct-req-0001", username="local-admin", action="export boq",
                                  status="pending", attempts=0, created_at=now_dt, next_retry_at=now_dt)
        db.add(row)
        db.commit()
        calls_before = len(hosted_state["usage_calls"])
        assert al.retry_pending_charges(db=db, now_dt=now_dt + timedelta(seconds=1)) == 1
        db.refresh(row)
        assert row.status == "failed" and "account id" in row.last_error
        assert len(hosted_state["usage_calls"]) == calls_before
    finally:
        db.close()


def test_phase3_the_same_press_is_paid_once(hosted_state):
    """A download that broke off and is asked for again at once carries the same request id: the account service charges it once."""
    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Same press"}, headers=h).json()["id"]
    al._presses.clear()
    url = f"/api/projects/{pid}/boq.xlsx"
    assert [c.get(url).status_code for _ in range(2)] == [200, 200] and hosted_state["credits"] == 9
    assert c.get(f"/api/projects/{pid}/materials.xlsx").status_code == 200 and hosted_state["credits"] == 8       # another file is another action
    for k, (at, rid) in list(al._presses.items()):
        al._presses[k] = (at - al.SAME_PRESS_S - 1, rid)
    assert c.get(url).status_code == 200 and hosted_state["credits"] == 7                                         # later it is a new export


def test_phase3_the_app_may_name_the_press(hosted_state):
    c, h = _signed_in_client()
    pid = c.post("/api/projects", json={"name": "Named press"}, headers=h).json()["id"]
    url, al_id = f"/api/projects/{pid}/boq.xlsx", {"X-Request-Id": "press-0001"}
    assert [c.get(url, headers=al_id).status_code for _ in range(2)] == [200, 200] and hosted_state["credits"] == 9
    assert c.get(url, headers={"X-Request-Id": "press-0002"}).status_code == 200 and hosted_state["credits"] == 8
    assert c.get(f"/api/projects/{pid}/materials.xlsx", headers=al_id).status_code == 200 and hosted_state["credits"] == 7      # a number is never taken over by another action


def test_phase3_refused_or_failed_work_is_never_charged(hosted_state):
    c, h = _signed_in_client()
    assert c.get("/api/projects/999999/boq.xlsx").status_code == 404 and hosted_state["credits"] == 10
    assert not hosted_state["usage_calls"]

"""Platform F4: the AI gateway policy (confidential, firm/project switch, monthly budget per firm, daily limit, key),
the firm admin settings and usage routes, and that a refused question never reaches the provider."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.ai_gateway import ai_refusal, firm_tokens_this_month
from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.llm.service import set_override_provider
from app.main import app
from app.models import LLMUsage, Organisation, Project, User


class CountingProvider:
    """Stands in for a cloud provider; counts calls (it must never be reached when AI is refused)."""
    calls = 0

    def translate(self, *a, **k):
        CountingProvider.calls += 1
        raise RuntimeError("provider reached")

    def __getattr__(self, name):  # any other provider method also counts as a call
        def f(*a, **k):
            CountingProvider.calls += 1
            raise RuntimeError("provider reached")
        return f


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("MT_AI_DEFAULT_ON", "true")
    CountingProvider.calls = 0
    set_override_provider(CountingProvider())
    db = get_session_factory()()
    try:
        a, b = Organisation(name="AI A"), Organisation(name="AI B")
        db.add_all([a, b])
        db.commit()
        pa, pb, pc = Project(name="PA", org_id=a.id), Project(name="PB", org_id=b.id), Project(name="PC", org_id=a.id, is_confidential=True)
        db.add_all([pa, pb, pc])
        db.commit()
        yield {"db": db, "a": a, "b": b, "pa": pa, "pb": pb, "pc": pc}
    finally:
        set_override_provider(None)
        db.close()


def _use(db, project, tokens):
    db.add(LLMUsage(project_id=project.id, provider="test", model="m", input_tokens=tokens, output_tokens=0, latency_ms=1))
    db.commit()


def test_policy_order(env, monkeypatch):
    db, a, pa, pc = env["db"], env["a"], env["pa"], env["pc"]
    assert ai_refusal(db, pa) is None
    assert ai_refusal(db, pc)["code"] == "confidential"
    a.ai_enabled = False
    db.commit()
    assert ai_refusal(db, pa)["code"] == "firm_off"
    a.ai_enabled = None
    monkeypatch.setenv("MT_AI_DEFAULT_ON", "false")  # a platform install: firms without a setting start off
    db.commit()
    assert ai_refusal(db, pa)["code"] == "firm_off"
    a.ai_enabled = True
    pa.ai_enabled = False
    db.commit()
    assert ai_refusal(db, pa)["code"] == "project_off"
    pa.ai_enabled = None
    db.commit()
    assert ai_refusal(db, pa) is None


def test_monthly_budget_counts_only_the_firms_own_projects_this_month(env):
    db, a, pa, pb = env["db"], env["a"], env["pa"], env["pb"]
    a.ai_monthly_token_budget = 1000
    db.commit()
    _use(db, pb, 5000)  # another firm's use does not count
    old = LLMUsage(project_id=pa.id, provider="t", model="m", input_tokens=9000, output_tokens=0, latency_ms=1,
                   created_at=datetime(2020, 1, 15))  # last month's (long ago) use does not count
    db.add(old)
    db.commit()
    _use(db, pa, 600)
    assert firm_tokens_this_month(db, a.id) == 600 and ai_refusal(db, pa) is None
    _use(db, pa, 400)
    r = ai_refusal(db, pa)
    assert r["code"] == "budget" and "1,000" in r["message"]


def test_ask_is_refused_before_any_provider_call(env):
    db, a, pa = env["db"], env["a"], env["pa"]
    a.ai_enabled = False
    db.commit()
    r = TestClient(app).post(f"/api/projects/{pa.id}/ask", json={"question": "how many units?"})
    assert r.status_code == 200 and "switched off for your firm" in r.json()["answer"]
    assert CountingProvider.calls == 0


def test_firm_admin_routes_are_firm_scoped(env, monkeypatch):
    db, a, b, pa, pb = env["db"], env["a"], env["b"], env["pa"], env["pb"]
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    users = {}
    for key, org, role in (("a_admin", a, "admin"), ("b_admin", b, "admin"), ("a_editor", a, "editor")):
        u = User(username=f"f4_{key}", password_hash=hash_password("F4-Passw0rd!"), role=role, org_id=org.id)
        db.add(u)
        db.commit()
        s = create_user_session(db, u)
        c = TestClient(app)
        c.cookies.set("session_id", s.id)
        users[key] = (c, {"X-CSRF-Token": s.csrf_token})
    c, h = users["a_admin"]
    r = c.patch("/api/firm/ai", json={"ai_enabled": False, "ai_monthly_token_budget": 50000}, headers=h)
    assert r.status_code == 200 and r.json()["effective"] is False
    db.expire_all()
    assert db.get(Organisation, a.id).ai_enabled is False and db.get(Organisation, b.id).ai_enabled is None
    assert c.patch("/api/firm/ai", json={"ai_monthly_token_budget": -5}, headers=h).status_code == 400
    assert c.patch("/api/firm/ai", json={"ai_enabled": "yes"}, headers=h).status_code == 400
    _use(db, pa, 1234)
    _use(db, pb, 999)
    u = c.get("/api/firm/ai/usage", headers=h).json()
    assert u["tokens"] == 1234 and [p["name"] for p in u["projects"]] == ["PA"] and u["budget"] == 50000
    assert "question" not in str(u)
    # project switch: own project yes, another firm's project is invisible (404 from the F2 guard)
    assert c.patch(f"/api/projects/{pa.id}/ai", json={"ai_enabled": False}, headers=h).status_code == 200
    assert c.patch(f"/api/projects/{pb.id}/ai", json={"ai_enabled": False}, headers=h).status_code == 404
    ce, he = users["a_editor"]
    assert ce.patch("/api/firm/ai", json={"ai_enabled": True}, headers=he).status_code == 403
    assert ce.get(f"/api/projects/{pa.id}/ai", headers=he).json()["reason"]["code"] == "firm_off"

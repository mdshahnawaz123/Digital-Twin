"""Decision Room: compare two or three concept versions, approve one with a reason; the record then never changes."""
import io
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.main import app
from app.models import Project, User

FIX = Path(__file__).parent / "fixtures" / "concepts"
V1, V2 = (FIX / "tower_v1.concept.json").read_bytes(), (FIX / "tower_v2.concept.json").read_bytes()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    monkeypatch.setenv("MT_SPACIO_DIR", os.getenv("MT_TEST_SPACIO_DIR") or "/nonexistent-spacio")
    db = get_session_factory()()
    try:
        users = {}
        for role in ("admin", "editor", "viewer"):
            u = User(username=f"dr_{role}", password_hash=hash_password("DrPassw0rd!"), role=role)
            db.add(u)
            db.commit()
            s = create_user_session(db, u)
            users[role] = {"sid": s.id, "csrf": s.csrf_token}
        p, q = Project(name="Decision project"), Project(name="Other")
        db.add_all([p, q])
        db.commit()
        return {"project": p.id, "other": q.id, "users": users}
    finally:
        db.close()


def _c(env, role):
    c = TestClient(app)
    c.cookies.set("session_id", env["users"][role]["sid"])
    return c, {"X-CSRF-Token": env["users"][role]["csrf"]}


def _two(env):
    c, h = _c(env, "editor")
    pid = env["project"]
    ids = [c.post(f"/api/projects/{pid}/concepts", headers=h, files={"file": ("x.json", io.BytesIO(b), "application/json")}).json()["id"] for b in (V1, V2)]
    return c, h, pid, ids


def test_open_compare_decide_and_the_record_is_fixed(env):
    c, h, pid, (v1, v2) = _two(env)
    r = c.post(f"/api/projects/{pid}/decisions", json={"title": "Tower height for the board", "concept_ids": [v1, v2]}, headers=h)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "open" and d["created_by"] == "dr_editor" and [o["label"] for o in d["options"]] == ["v1 · Option B", "v2 · Option B"]
    rows = {x["key"]: x for x in d["rows"]}
    assert rows["units"]["values"] == [180, 160] and rows["units"]["mark"] == {"index": [0], "kind": "highest"}
    assert rows["parking_margin"]["values"][0] == 888 - 638
    assert rows["green_pct"]["values"][0] == 11.11 and "trees" in rows
    assert rows["gfa"]["mark"] is None, "no marker where more is not plainly wanted"
    assert "profit" in rows and rows["total_cost"]["mark"]["kind"] == "lowest"
    # viewers see the comparison without money
    cv, hv = _c(env, "viewer")
    seen = cv.get(f"/api/projects/{pid}/decisions/{d['id']}", headers=hv).json()
    assert not any(x.get("money") for x in seen["rows"]) and "profit" not in {x["key"] for x in seen["rows"]}
    # only admins decide; a reason is required
    url = f"/api/projects/{pid}/decisions/{d['id']}/decide"
    assert c.post(url, json={"concept_id": v2, "reason": "Fewer floors, better margin"}, headers=h).status_code == 403
    ca, ha = _c(env, "admin")
    assert ca.post(url, json={"concept_id": v2, "reason": "ok"}, headers=ha).status_code == 400
    assert ca.post(url, json={"concept_id": 999999, "reason": "Fewer floors is safer"}, headers=ha).status_code == 400
    r = ca.post(url, json={"concept_id": v2, "reason": "Two fewer floors on Tower A: lower risk with the authority."}, headers=ha)
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "decided" and done["decided_by"] == "dr_admin" and done["chosen_label"] == "v2 · Option B"
    assert done["reason"].startswith("Two fewer floors")
    # the approved option goes on the site
    assert {x["id"]: x["on_site"] for x in c.get(f"/api/projects/{pid}/concepts", headers=h).json()} == {v1: False, v2: True}
    # fixed: cannot decide again or withdraw; the figures stay as they were
    assert ca.post(url, json={"concept_id": v1, "reason": "Changed my mind entirely"}, headers=ha).status_code == 409
    assert c.post(f"/api/projects/{pid}/decisions/{d['id']}/withdraw", headers=h).status_code == 409
    again = cv.get(f"/api/projects/{pid}/decisions/{d['id']}", headers=hv).json()
    assert again["options"][1]["outputs_hash"] and {x["key"]: x for x in again["rows"]}["units"]["values"] == [180, 160]
    assert [x["status"] for x in cv.get(f"/api/projects/{pid}/decisions", headers=hv).json()] == ["decided"]


def test_rules_for_opening_and_withdrawing(env):
    c, h, pid, (v1, v2) = _two(env)
    base = f"/api/projects/{pid}/decisions"
    assert c.post(base, json={"title": "One", "concept_ids": [v1]}, headers=h).status_code == 400
    assert c.post(base, json={"title": "Same twice", "concept_ids": [v1, v1]}, headers=h).status_code == 400
    assert c.post(base, json={"title": "x", "concept_ids": [v1, v2]}, headers=h).status_code == 400
    assert c.post(base, json={"title": "Wrong project", "concept_ids": [v1, 999999]}, headers=h).status_code == 404
    cv, hv = _c(env, "viewer")
    assert cv.post(base, json={"title": "Viewer try", "concept_ids": [v1, v2]}, headers=hv).status_code == 403
    assert c.post(base, json={"title": "No token", "concept_ids": [v1, v2]}).status_code == 403
    d = c.post(base, json={"title": "Withdraw me", "concept_ids": [v1, v2]}, headers=h).json()
    assert c.post(f"{base}/{d['id']}/withdraw", headers=h).json()["status"] == "withdrawn"
    ca, ha = _c(env, "admin")
    assert ca.post(f"{base}/{d['id']}/decide", json={"concept_id": v1, "reason": "Too late for this one"}, headers=ha).status_code == 409
    # another project's decision is not reachable through this project
    assert c.get(f"/api/projects/{env['other']}/decisions/{d['id']}", headers=h).status_code == 404


def test_decide_without_putting_on_site(env):
    c, h, pid, (v1, v2) = _two(env)
    d = c.post(f"/api/projects/{pid}/decisions", json={"title": "Quiet decision", "concept_ids": [v2, v1]}, headers=h).json()
    ca, ha = _c(env, "admin")
    r = ca.post(f"/api/projects/{pid}/decisions/{d['id']}/decide", json={"concept_id": v1, "reason": "Keep all 180 homes for now", "show_on_site": False}, headers=ha)
    assert r.status_code == 200 and r.json()["chosen_label"] == "v1 · Option B"
    assert not any(x["on_site"] for x in c.get(f"/api/projects/{pid}/concepts", headers=h).json())


def test_approved_decisions_travel_with_the_handover_pack(env):
    """2026-11-09: COBie Document sheet rows (ApprovalBy = who approved) and the design decisions PDF."""
    import openpyxl
    c, h, pid, (v1, v2) = _two(env)
    d = c.post(f"/api/projects/{pid}/decisions", json={"title": "Tower height for the board", "concept_ids": [v1, v2]}, headers=h).json()
    c.post(f"/api/projects/{pid}/decisions", json={"title": "Still open, not in the pack", "concept_ids": [v1, v2]}, headers=h)
    ca, ha = _c(env, "admin")
    ca.post(f"/api/projects/{pid}/decisions/{d['id']}/decide", json={"concept_id": v2, "reason": "Two fewer floors: lower risk."}, headers=ha)
    wb = openpyxl.load_workbook(io.BytesIO(c.get(f"/api/projects/{pid}/handover/cobie.xlsx", headers=h).content), read_only=True)
    rows = list(wb["Document"].iter_rows(values_only=True))
    head = rows[0]
    dec = [dict(zip(head, r)) for r in rows[1:] if r[head.index("Category")] == "Design decision"]
    assert len(dec) == 1, dec
    assert dec[0]["Name"] == "Tower height for the board" and dec[0]["ApprovalBy"] == "dr_admin" and dec[0]["Stage"] == "Concept"
    assert "Approved v2 · Option B. Why: Two fewer floors" in dec[0]["Description"]
    # the PDF: everyone may download it; money only for editors and admins
    cv, hv = _c(env, "viewer")
    for client, hdr in ((c, h), (cv, hv)):
        r = client.get(f"/api/projects/{pid}/handover/decisions.pdf", headers=hdr)
        assert r.status_code == 200 and r.content[:5] == b"%PDF-" and r.headers["content-type"] == "application/pdf"
    from pypdf import PdfReader
    text_ed = "".join(p.extract_text() for p in PdfReader(io.BytesIO(c.get(f"/api/projects/{pid}/handover/decisions.pdf", headers=h).content)).pages)
    text_vw = "".join(p.extract_text() for p in PdfReader(io.BytesIO(cv.get(f"/api/projects/{pid}/handover/decisions.pdf", headers=hv).content)).pages)
    assert "Tower height for the board" in text_ed and "dr_admin" in text_ed and "Two fewer floors" in text_ed
    assert "Still open" not in text_ed, "only approved decisions"
    assert "Profit" in text_ed and "Profit" not in text_vw and "Homes" in text_vw

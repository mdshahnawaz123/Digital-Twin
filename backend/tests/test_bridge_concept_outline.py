"""Model bridge: the concept outline REA Spacio reads from a processed IFC model, and the read-only key.

The fixture builds real sample IFC files and runs the normal import, so the outline is measured from actual
geometry rather than a stub.

Firm scoping of these routes (a signed-in caller must not reach another firm's model) is covered by
test_f2_firms.test_every_route_hides_another_firms_objects, which walks every route carrying a model or
project id; the bridge router runs under the same firm guard as the rest.
"""
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

try:  # the outline needs the same geometry packages as the GIS export; missing ones must fail, never skip
    import shapely  # noqa: F401
except ImportError as e:  # pragma: no cover
    raise ImportError("The bridge needs the geometry packages: backend\\.venv\\Scripts\\pip install -r backend\\requirements.txt") from e

from app.auth import create_user_session, hash_password
from app.concept_outline import CONTRACT, OutlineError, concept_outline
from app.database import get_session_factory
from app.main import app
from app.models import ApiToken, ModelFile, Project, User
from app.sample_generator import generate_all_samples
from app.unit_register import build_unit_register
from app.worker import process_model_job


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    samples = generate_all_samples(tmp_path / "samples")
    db = get_session_factory()()
    try:
        admin = User(username="br_admin", password_hash=hash_password("BrPassw0rd!"), role="admin")
        viewer = User(username="br_viewer", password_hash=hash_password("BrPassw0rd!"), role="viewer")
        db.add_all([admin, viewer])
        db.commit()
        sess = {r.role: create_user_session(db, r) for r in (admin, viewer)}
        main = Project(name="Bridge project")
        secret = Project(name="Secret project", is_confidential=True)
        db.add_all([main, secret])
        db.commit()
        ids = {}
        for key, project in (("A", main), ("B", secret)):
            fp = samples[key]["filepath"]
            m = ModelFile(project_id=project.id, name=f"Model {key}", filename=str(fp).split("/")[-1],
                          ifc_path=str(fp), sha256=f"bridge_{key}", status="uploaded")
            db.add(m)
            db.commit()
            process_model_job(m.id, db)
            ids[key] = m.id
        build_unit_register(db, main.id)
        return {"main": main.id, "secret": secret.id, "model": ids["A"], "secret_model": ids["B"],
                "sess": {k: (v.id, v.csrf_token) for k, v in sess.items()}}
    finally:
        db.close()


def _client(env, role="admin"):
    c = TestClient(app)
    sid, csrf = env["sess"][role]
    c.cookies.set("session_id", sid)
    return c, {"X-CSRF-Token": csrf}


def _make_token(env, **kw):
    c, h = _client(env)
    r = c.post("/api/api-tokens", headers=h, json={"label": "REA Spacio", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _outline(env, model_id=None, **params):
    db = get_session_factory()()
    try:
        m = db.query(ModelFile).filter(ModelFile.id == (model_id or env["model"])).first()
        return concept_outline(db, m, **params)
    finally:
        db.close()


# ------------------------------------------------------------------ the outline itself
def test_outline_has_storeys_footprints_and_matches_its_own_numbers(env):
    out = _outline(env)
    assert out["contract"] == CONTRACT
    assert out["units_of_length"] == "m"
    assert out["model"]["id"] == env["model"] and out["model"]["status"] == "ready"
    assert out["project"]["id"] == env["main"]

    storeys = out["storeys"]
    assert storeys, "the sample model has storeys"
    assert [s["elevation"] for s in storeys] == sorted(s["elevation"] for s in storeys), "storeys come in order, lowest first"
    with_outline = [s for s in storeys if s["outline"]]
    assert with_outline, "at least one storey has a footprint from its slabs"
    for s in with_outline:
        assert s["outline_source"] == "slabs"
        assert s["area"] > 1.0
        ring = s["outline"][0]["outer"]
        assert len(ring) >= 3 and all(len(p) == 2 for p in ring)
        # the area is computed from the coordinates that were actually sent
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        box = (max(xs) - min(xs)) * (max(ys) - min(ys))
        assert s["area"] <= box + 1e-6, "a footprint cannot be bigger than its own bounding box"
    for s in storeys:
        if not s["outline"]:
            assert s["outline_source"] == "none" and s["area"] == 0.0

    # the report counts what was returned, and says what it skipped
    rep = out["report"]
    assert rep["storeys"] == len(storeys)
    assert rep["storeys_with_outline"] == len(with_outline)
    assert rep["spaces"] == sum(len(s["spaces"]) for s in storeys)
    assert isinstance(rep["skipped"], list) and rep["skipped_total"] >= len(rep["skipped"])

    b = out["building"]
    assert b["outline"] and b["area"] >= max(s["area"] for s in with_outline) - 0.5, "the building covers every storey"
    assert b["storeys"] == len(storeys)
    if b["height"] is not None:
        assert b["height"] > 0


def test_coordinates_are_local_metres_and_the_real_position_is_reported_beside_them(env):
    """The outline arrives in small local metres; where the model really sits is reported, not folded in."""
    db = get_session_factory()()
    try:
        m = db.query(ModelFile).filter(ModelFile.id == env["model"]).first()
        m.easting, m.northing, m.crs = 300000.0, 2700000.0, "Dubai Local Transverse Mercator"
        m.rotation_deg, m.georef_source = 12.5, "ifc"
        db.commit()
        out = concept_outline(db, m)
    finally:
        db.close()
    g = out["georeference"]
    assert (g["easting"], g["northing"], g["crs"]) == (300000.0, 2700000.0, "Dubai Local Transverse Mercator")
    assert g["rotation_deg"] == 12.5 and g["source"] == "ifc"
    pts = [p for s in out["storeys"] for r in s["outline"] for p in r["outer"]]
    assert pts, "there is geometry to check"
    assert max(abs(v) for p in pts for v in p) < 1000, "outlines are local metres, not survey-grid coordinates"
    # [0, 0] is a point of the model, stated, and it is the middle of the plan extent
    o = out["origin"]
    assert "model_x" in o and "model_y" in o and o["note"]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    assert abs((min(xs) + max(xs)) / 2) < 1.0 and abs((min(ys) + max(ys)) / 2) < 1.0


def test_spaces_carry_their_home_and_units_are_listed(env):
    out = _outline(env, spaces=True, units=True)
    spaces = [sp for s in out["storeys"] for sp in s["spaces"]]
    assert spaces, "the sample model has rooms"
    for sp in spaces:
        assert sp["outline"] and sp["area"] > 0
        assert sp["global_id"]
    assert out["units"], "the unit register was built, so homes are listed"
    keys = {u["unit_key"] for u in out["units"]}
    linked = [sp for sp in spaces if sp["unit_key"]]
    assert linked, "at least one room says which home it belongs to"
    assert all(sp["unit_key"] in keys for sp in linked)
    for u in out["units"]:
        assert u["unit_type"] and u["total_m2"] >= 0

    # asked for neither: nothing invented
    plain = _outline(env, spaces=False, units=False)
    assert all(s["spaces"] == [] for s in plain["storeys"]) and plain["units"] == []
    assert plain["report"]["spaces"] == 0


def test_simplify_and_space_cap_are_honest(env):
    fine = _outline(env, simplify=0.0)
    coarse = _outline(env, simplify=2.0)
    count = lambda o: sum(len(r["outer"]) for s in o["storeys"] for r in s["outline"])  # noqa: E731
    assert count(coarse) <= count(fine), "a coarser tolerance never adds points"
    assert fine["report"]["simplify_m"] == 0.0 and coarse["report"]["simplify_m"] == 2.0

    cut = _outline(env, max_spaces=1)
    kept = sum(len(s["spaces"]) for s in cut["storeys"])
    assert kept <= 1
    full = _outline(env)
    if full["report"]["spaces"] > 1:
        assert cut["report"]["spaces_cut_off"] is True, "a cut list says it was cut"
    assert full["report"]["spaces_cut_off"] is False


def test_a_model_that_is_not_ready_has_no_outline(env):
    db = get_session_factory()()
    try:
        m = db.query(ModelFile).filter(ModelFile.id == env["model"]).first()
        m.status = "processing"
        db.commit()
        with pytest.raises(OutlineError) as e:
            concept_outline(db, m)
        assert "not ready" in str(e.value).lower()
    finally:
        db.close()


# ------------------------------------------------------------------ the key
def test_key_is_shown_once_stored_hashed_and_opens_the_bridge(env):
    made = _make_token(env)
    token = made["token"]
    assert len(token) > 20 and made["scope"] == "models:read" and made["revoked"] is False

    db = get_session_factory()()
    try:
        rows = db.query(ApiToken).all()
        assert len(rows) == 1 and rows[0].token_hash != token and len(rows[0].token_hash) == 64
    finally:
        db.close()

    c, h = _client(env)
    listed = c.get("/api/api-tokens", headers=h).json()
    assert listed and "token" not in listed[0], "the key itself is never listed again"

    anon = TestClient(app)
    bearer = {"Authorization": f"Bearer {token}"}
    ping = anon.get("/api/bridge/ping", headers=bearer)
    assert ping.status_code == 200 and ping.json()["contract"] == CONTRACT and ping.json()["via"] == "token"

    models = anon.get("/api/bridge/models", headers=bearer)
    assert models.status_code == 200
    ids = [m["id"] for m in models.json()]
    assert env["model"] in ids
    assert all(m["has_outline"] == (m["status"] == "ready") for m in models.json())

    got = anon.get(f"/api/bridge/models/{env['model']}/concept-outline", headers=bearer)
    assert got.status_code == 200 and got.json()["contract"] == CONTRACT


def test_bridge_refuses_without_a_key_and_after_revoke_or_expiry(env):
    token = _make_token(env)["token"]
    anon = TestClient(app)
    assert anon.get("/api/bridge/ping").status_code == 401, "no key and no session: refused"
    assert anon.get("/api/bridge/ping", headers={"Authorization": "Bearer not-a-key"}).status_code == 401

    db = get_session_factory()()
    try:
        row = db.query(ApiToken).first()
        row.scope = "something:else"
        db.commit()
        assert anon.get("/api/bridge/ping", headers={"Authorization": f"Bearer {token}"}).status_code == 403
        row.scope = "models:read"
        row.expires_at = datetime.utcnow() - timedelta(minutes=1)
        db.commit()
        assert anon.get("/api/bridge/ping", headers={"Authorization": f"Bearer {token}"}).status_code == 401
        row.expires_at = None
        db.commit()
        assert anon.get("/api/bridge/ping", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    finally:
        db.close()

    c, h = _client(env)
    tid = c.get("/api/api-tokens", headers=h).json()[0]["id"]
    assert c.delete(f"/api/api-tokens/{tid}", headers=h).status_code == 204
    assert anon.get("/api/bridge/ping", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert c.get("/api/api-tokens", headers=h).json()[0]["revoked"] is True


def test_key_use_is_recorded(env):
    token = _make_token(env)["token"]
    anon = TestClient(app)
    for _ in range(3):
        anon.get("/api/bridge/ping", headers={"Authorization": f"Bearer {token}"})
    db = get_session_factory()()
    try:
        row = db.query(ApiToken).first()
        assert row.use_count == 3 and row.last_used_at is not None
    finally:
        db.close()


def test_a_key_for_one_project_reads_only_that_project(env):
    token = _make_token(env, project_id=env["main"])["token"]
    anon = TestClient(app)
    bearer = {"Authorization": f"Bearer {token}"}
    assert anon.get("/api/bridge/ping", headers=bearer).json()["project_id"] == env["main"]
    ids = [m["id"] for m in anon.get("/api/bridge/models", headers=bearer).json()]
    assert ids == [env["model"]]
    assert anon.get(f"/api/bridge/models/{env['secret_model']}/concept-outline", headers=bearer).status_code == 404


def test_a_confidential_project_needs_a_key_made_for_it(env):
    wide = _make_token(env)["token"]
    anon = TestClient(app)
    listed = anon.get("/api/bridge/models", headers={"Authorization": f"Bearer {wide}"}).json()
    assert env["secret_model"] not in [m["id"] for m in listed], "a key for everything skips confidential projects"
    assert anon.get(f"/api/bridge/models/{env['secret_model']}/concept-outline",
                    headers={"Authorization": f"Bearer {wide}"}).status_code == 404

    named = _make_token(env, project_id=env["secret"])["token"]
    r = anon.get(f"/api/bridge/models/{env['secret_model']}/concept-outline",
                 headers={"Authorization": f"Bearer {named}"})
    assert r.status_code == 200 and r.json()["project"]["id"] == env["secret"]


def test_only_an_admin_makes_keys_and_a_session_may_read(env):
    c, h = _client(env, "viewer")
    assert c.post("/api/api-tokens", headers=h, json={"label": "no"}).status_code == 403
    assert c.get("/api/api-tokens", headers=h).status_code == 403
    # a signed-in person can read the bridge without a key
    assert c.get("/api/bridge/ping").json()["via"] == "session"
    assert c.get(f"/api/bridge/models/{env['model']}/concept-outline").status_code == 200

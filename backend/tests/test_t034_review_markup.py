"""T-034: Design review markup — backend API, BCF 2.1 XSD export with snapshot & viewpoint,
design-option & decision links, and viewer (403) vs guest reviewer (201) role checks."""
import base64
import io
import json
import os
import zipfile
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient

from app.bcf.bcf_service import get_markup_schema, get_version_schema, get_visinfo_schema
from app.database import get_session_factory
from app.models import ConceptVersion
from tests.test_f2_firms import _client, two_firms  # noqa: F401  (pytest fixture)
from tests.test_f2_guests import _accept_new, _invite, _sign_in

# Small valid 2x2 red PNG (distinct from the 1x1 transparent fallback)
SAMPLE_MARKUP_PNG = base64.b64encode(
    bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a73"
        "0000001449444154789c63f8cfc0c0f09f8181010000171f03fe5c2379fb0000000049454e44ae426082"
    )
).decode("ascii")

SAMPLE_MARKUP_JSON = {
    "schema": "mt-markup/1.0",
    "version": 1,
    "shapes": [
        {"id": "s1", "tool": "arrow", "color": "#ef4444", "strokeWidth": 3, "points": [[0.2, 0.3], [0.55, 0.45]]},
        {"id": "s2", "tool": "cloud", "color": "#f59e0b", "strokeWidth": 2.5, "points": [[0.4, 0.4], [0.7, 0.65]]},
        {"id": "s3", "tool": "text", "color": "#ffffff", "strokeWidth": 2, "points": [[0.42, 0.38]], "text": "Check setback"},
    ],
}

SAMPLE_VIEWPOINT = {
    "camera_position": {"x": 42.5, "y": 28.0, "z": 61.2},
    "camera_target": {"x": 10.0, "y": 5.0, "z": 12.0},
    "projection": "Perspective",
}


def test_alembic_single_head_and_roundtrip(tmp_path):
    import subprocess, sys
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    heads = ScriptDirectory.from_config(cfg).get_heads()
    assert len(heads) == 1, f"Expected single Alembic head, got {heads}"
    assert heads[0] == "b5d7f9a1c3e2"

    env = os.environ.copy()
    env["MT_DATA_DIR"] = str(tmp_path / "alembic_data")
    for args in (["upgrade", "head"], ["downgrade", "a4c6e8f0b2d1"], ["upgrade", "head"]):
        r = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=str(backend_dir), env=env, capture_output=True, text=True)
        assert r.returncode == 0, f"alembic {args} failed: {r.stderr}"


def test_create_read_markup_issue_bcf_and_decision_citation(two_firms):  # noqa: F811
    a = two_firms["A"]
    ca, ha = _client(a["users"]["admin"])
    pid = a["project"]

    # Seed two ConceptVersions (design options) in project A
    with get_session_factory()() as db:
        cv1 = ConceptVersion(
            project_id=pid,
            version_no=1,
            option_name="Option A",
            package_id="pkg-a",
            storage_key="concepts/concept_a.json",
            inputs_hash="a" * 64,
            outputs_hash="b" * 64,
            totals_json=json.dumps({"gfa": 12000, "units": 90}),
            finance_json=json.dumps({}),
            verified=True,
        )
        cv2 = ConceptVersion(
            project_id=pid,
            version_no=2,
            option_name="Option B",
            package_id="pkg-b",
            storage_key="concepts/concept_b.json",
            inputs_hash="c" * 64,
            outputs_hash="d" * 64,
            totals_json=json.dumps({"gfa": 14500, "units": 110}),
            finance_json=json.dumps({}),
            verified=True,
        )
        db.add_all([cv1, cv2])
        db.commit()
        db.refresh(cv1)
        db.refresh(cv2)
        cv1_id, cv2_id = cv1.id, cv2.id

    # 1. Create markup issue linked to design option cv1 and an IFC GlobalId
    r_create = ca.post(
        f"/api/projects/{pid}/issues",
        json={
            "title": "Facade setback revision cloud",
            "description": "Arrow + cloud on north elevation",
            "viewpoint_data": SAMPLE_VIEWPOINT,
            "linked_elements": [{"model_id": 1, "global_id": "2O2Fr$t4X7Zf8NOew3FLOH"}],
            "snapshot_png_base64": f"data:image/png;base64,{SAMPLE_MARKUP_PNG}",
            "markup_json": SAMPLE_MARKUP_JSON,
            "concept_version_id": cv1_id,
        },
        headers=ha,
    )
    assert r_create.status_code == 201, r_create.text
    created = r_create.json()
    issue_id = created["id"]
    assert created["markup_json"]["schema"] == "mt-markup/1.0"
    assert len(created["markup_json"]["shapes"]) == 3
    assert created["concept_version_id"] == cv1_id
    assert created["viewpoint_data"]["camera_position"]["x"] == 42.5

    # 2. Filter issues by design option (concept_version_id) and has_markup=true
    r_opt1 = ca.get(f"/api/projects/{pid}/issues?concept_version_id={cv1_id}&has_markup=true", headers=ha)
    assert r_opt1.status_code == 200
    assert [i["id"] for i in r_opt1.json()] == [issue_id]
    r_opt2 = ca.get(f"/api/projects/{pid}/issues?concept_version_id={cv2_id}&has_markup=true", headers=ha)
    assert r_opt2.status_code == 200 and r_opt2.json() == []

    # 3. Save a follow-up markup as a comment on the existing issue
    r_cmt = ca.post(
        f"/api/issues/{issue_id}/comments",
        json={
            "comment": "Updated arrow after parapet tweak",
            "markup_json": SAMPLE_MARKUP_JSON,
            "viewpoint_data": SAMPLE_VIEWPOINT,
            "snapshot_png_base64": f"data:image/png;base64,{SAMPLE_MARKUP_PNG}",
        },
        headers=ha,
    )
    assert r_cmt.status_code == 201, r_cmt.text
    cmt = r_cmt.json()
    assert cmt["markup_json"]["schema"] == "mt-markup/1.0"
    assert cmt["viewpoint_data"]["camera_position"]["x"] == 42.5
    assert SAMPLE_MARKUP_PNG in (cmt["snapshot_png_base64"] or "")

    # 4. BCF 2.1 export validates strictly against version.xsd, markup.xsd, visinfo.xsd
    #    and embeds the burnt-in snapshot.png + viewpoint.bcfv camera & GlobalId
    r_bcf = ca.get(f"/api/projects/{pid}/issues/export-bcf", headers=ha)
    assert r_bcf.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_bcf.content), "r") as zf:
        names = zf.namelist()
        assert "bcf.version" in names
        get_version_schema().validate(zf.read("bcf.version").decode("utf-8"))
        topic_guid = created["guid"]
        markup_xml = zf.read(f"{topic_guid}/markup.bcf").decode("utf-8")
        vis_xml = zf.read(f"{topic_guid}/viewpoint.bcfv").decode("utf-8")
        snap_bytes = zf.read(f"{topic_guid}/snapshot.png")
        get_markup_schema().validate(markup_xml)
        get_visinfo_schema().validate(vis_xml)
        assert snap_bytes == base64.b64decode(SAMPLE_MARKUP_PNG)
        assert "42.5000" in vis_xml and "2O2Fr$t4X7Zf8NOew3FLOH" in vis_xml

    # 5. Decision can cite markups
    r_dec = ca.post(
        f"/api/projects/{pid}/decisions",
        json={
            "title": "Select north facade option",
            "concept_ids": [cv1_id, cv2_id],
            "cited_markup_ids": [issue_id],
        },
        headers=ha,
    )
    assert r_dec.status_code == 201, r_dec.text
    dec = r_dec.json()
    assert dec["cited_markup_ids"] == [issue_id]
    assert len(dec["cited_markups"]) == 1 and dec["cited_markups"][0]["title"] == "Facade setback revision cloud"


def test_markup_role_checks_viewer_403_guest_reviewer_201(two_firms):  # noqa: F811
    a = two_firms["A"]
    pid = a["project"]

    # Invite a guest viewer (no review rights) and a guest editor (review rights)
    inv_v = _invite(a, kind="guest", role="viewer", project_id=pid)
    assert _accept_new(inv_v["token"], "markup_viewer").status_code == 200
    cv, hv = _client(_sign_in("markup_viewer"))

    inv_e = _invite(a, kind="guest", role="editor", project_id=pid)
    assert _accept_new(inv_e["token"], "markup_reviewer").status_code == 200
    ce, he = _client(_sign_in("markup_reviewer"))

    payload = {
        "title": "Guest review sketch",
        "viewpoint_data": SAMPLE_VIEWPOINT,
        "snapshot_png_base64": f"data:image/png;base64,{SAMPLE_MARKUP_PNG}",
        "markup_json": SAMPLE_MARKUP_JSON,
    }

    # Viewer MUST receive 403
    assert cv.post(f"/api/projects/{pid}/issues", json=payload, headers=hv).status_code == 403

    # Guest reviewer (editor) MUST succeed (201) and be able to add markup comments (201)
    r_ge = ce.post(f"/api/projects/{pid}/issues", json=payload, headers=he)
    assert r_ge.status_code == 201, r_ge.text
    issue_id = r_ge.json()["id"]

    r_ge_cmt = ce.post(
        f"/api/issues/{issue_id}/comments",
        json={"comment": "Second pass cloud", "markup_json": SAMPLE_MARKUP_JSON},
        headers=he,
    )
    assert r_ge_cmt.status_code == 201, r_ge_cmt.text

    # Viewer trying to comment MUST receive 403
    assert cv.post(f"/api/issues/{issue_id}/comments", json={"comment": "Denied"}, headers=hv).status_code == 403

    # A snapshot must be image data: it is shown back in an <img src> to everyone on the project (review 2026-12-11)
    for bad in ('x" onerror="alert(1)', "javascript:alert(1)", "data:text/html;base64,PHNjcmlwdD4="):
        r_bad = ce.post(f"/api/issues/{issue_id}/comments", json={"comment": "x", "snapshot_png_base64": bad}, headers=he)
        assert r_bad.status_code == 422, (bad, r_bad.status_code)
        assert ce.post(f"/api/projects/{pid}/issues", json={**payload, "snapshot_png_base64": bad}, headers=he).status_code == 422
    big = "data:image/png;base64," + "A" * 6_000_001
    assert ce.post(f"/api/issues/{issue_id}/comments", json={"comment": "x", "snapshot_png_base64": big}, headers=he).status_code == 422
    ok = ce.post(f"/api/issues/{issue_id}/comments",
                 json={"comment": "x", "snapshot_png_base64": f"data:image/png;base64,{SAMPLE_MARKUP_PNG}"}, headers=he)
    assert ok.status_code == 201, ok.text


def test_bridge_markups_endpoint_respects_token_and_confidentiality(two_firms):  # noqa: F811
    from app.main import app as mt_app
    from app.models import Project

    a = two_firms["A"]
    ca, ha = _client(a["users"]["admin"])
    pid = a["project"]

    # Create a markup issue in project A
    r_mk = ca.post(
        f"/api/projects/{pid}/issues",
        json={
            "title": "Bridge visible markup",
            "snapshot_png_base64": f"data:image/png;base64,{SAMPLE_MARKUP_PNG}",
            "markup_json": SAMPLE_MARKUP_JSON,
        },
        headers=ha,
    )
    assert r_mk.status_code == 201, r_mk.text

    # Create a confidential project in Firm A with its own markup issue
    r_cp = ca.post("/api/projects", json={"name": "Secret Tower", "is_confidential": True}, headers=ha)
    assert r_cp.status_code == 201, r_cp.text
    cpid = r_cp.json()["id"]
    assert ca.post(
        f"/api/projects/{cpid}/issues",
        json={"title": "Confidential markup", "markup_json": SAMPLE_MARKUP_JSON},
        headers=ha,
    ).status_code == 201

    # Issue a firm-wide read-only bridge token (models:read)
    r_tok = ca.post("/api/api-tokens", json={"label": "Spacio Bridge", "scope": "models:read"}, headers=ha)
    assert r_tok.status_code == 201, r_tok.text
    raw_token = r_tok.json()["token"]

    # Unauthenticated request without token -> 401
    anon = TestClient(mt_app)
    assert anon.get("/api/bridge/markups").status_code == 401

    # Token reads non-confidential markup and NEVER sees confidential project's markup
    r_list = anon.get("/api/bridge/markups", headers={"Authorization": f"Bearer {raw_token}"})
    assert r_list.status_code == 200, r_list.text
    rows = r_list.json()
    titles = [x["title"] for x in rows]
    assert "Bridge visible markup" in titles
    assert "Confidential markup" not in titles
    hit = next(x for x in rows if x["title"] == "Bridge visible markup")
    assert hit["markup_shape_count"] == 3
    assert hit["is_sheet_markup"] is False
    assert str(hit["snapshot_png_base64"]).startswith("data:image/png;base64,")


def test_issue_and_comment_snapshot_urls_and_lightweight_list(two_firms):  # noqa: F811
    a, b = two_firms["A"], two_firms["B"]
    ca, ha = _client(a["users"]["admin"])
    cb, hb = _client(b["users"]["admin"])
    pid = a["project"]

    r_iss = ca.post(
        f"/api/projects/{pid}/issues",
        json={
            "title": "Snapshot URL test",
            "snapshot_png_base64": f"data:image/png;base64,{SAMPLE_MARKUP_PNG}",
            "markup_json": SAMPLE_MARKUP_JSON,
        },
        headers=ha,
    )
    assert r_iss.status_code == 201, r_iss.text
    iss = r_iss.json()
    iid = iss["id"]
    assert iss["snapshot_url"] == f"/api/issues/{iid}/snapshot"

    r_cmt = ca.post(
        f"/api/issues/{iid}/comments",
        json={
            "comment": "Comment with markup snapshot",
            "snapshot_png_base64": f"data:image/png;base64,{SAMPLE_MARKUP_PNG}",
            "markup_json": SAMPLE_MARKUP_JSON,
        },
        headers=ha,
    )
    assert r_cmt.status_code == 201, r_cmt.text
    cid = r_cmt.json()["id"]
    assert r_cmt.json()["snapshot_url"] == f"/api/issues/{iid}/comments/{cid}/snapshot"

    # Default list endpoint omits base64 blobs on both issues and comments, keeping snapshot_url
    rows = ca.get(f"/api/projects/{pid}/issues", headers=ha).json()
    row = next(x for x in rows if x["id"] == iid)
    assert row["snapshot_png_base64"] is None
    assert row["snapshot_url"] == f"/api/issues/{iid}/snapshot"
    assert row["comments"][0]["snapshot_png_base64"] is None
    assert row["comments"][0]["snapshot_url"] == f"/api/issues/{iid}/comments/{cid}/snapshot"

    # Explicit include_snapshots=true restores inline base64
    rows_full = ca.get(f"/api/projects/{pid}/issues?include_snapshots=true", headers=ha).json()
    row_full = next(x for x in rows_full if x["id"] == iid)
    assert SAMPLE_MARKUP_PNG in (row_full["snapshot_png_base64"] or "")

    # Dedicated snapshot endpoints serve binary PNG with nosniff
    for url in (f"/api/issues/{iid}/snapshot", f"/api/issues/{iid}/comments/{cid}/snapshot"):
        resp = ca.get(url, headers=ha)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("image/png")
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.content[:8] == b"\x89PNG\r\n\x1a\n"

        # Cross-firm caller is blocked by firm_guard
        other = cb.get(url, headers=hb)
        assert other.status_code in (403, 404)

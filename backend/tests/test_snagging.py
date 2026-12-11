"""Tests for site snagging: photo attachments, EXIF/GPS stripping, mobile thumbnails, roles, isolation, and Excel export (T-013)."""
from datetime import datetime, timedelta
import io
import os
import openpyxl
from PIL import Image
import pytest
from fastapi.testclient import TestClient

from app.database import get_session_factory
from app.models import Issue, ProjectGuest, User
from app.models_snagging import IssuePhoto
from app.storage import get_storage
from tests.test_f2_firms import _client, two_firms  # noqa: F401  (fixture)
from tests.test_f2_guests import _accept_new, _invite, _sign_in


def _make_jpeg_with_gps(width=600, height=400, color="orange") -> bytes:
    img = Image.new("RGB", (width, height), color=color)
    exif = img.getexif()
    exif[0x0112] = 1  # Normal orientation
    exif[0x010E] = "Test Snag Photo"
    gps_ifd = exif.get_ifd(0x8825)
    gps_ifd[1] = "N"
    gps_ifd[2] = 25.1972  # Latitude
    gps_ifd[3] = "E"
    gps_ifd[4] = 55.2744  # Longitude
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def _create_snag(client, headers, project_id, title="Cracked tile in corridor", **kwargs):
    body = {
        "title": title,
        "description": kwargs.get("description", "Needs inspection"),
        "status": kwargs.get("status", "open"),
        "priority": kwargs.get("priority", "high"),
        "topic_type": "Snag",
        "assigned_to": kwargs.get("assigned_to", "contractor_bob"),
        "due_date": kwargs.get("due_date", "2026-11-20T12:00:00"),
        "linked_elements": kwargs.get("linked_elements", [{"global_id": "3A7x9y", "name": "Floor:Tile"}]),
    }
    r = client.post(f"/api/projects/{project_id}/issues", json=body, headers=headers)
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_snagging_upload_list_serve_delete(two_firms):
    a = two_firms["A"]
    c, h = _client(a["users"]["editor"])
    snag = _create_snag(c, h, a["project"], title="Water leak on ceiling")
    issue_id = snag["id"]

    # 1. Upload photo with GPS metadata
    jpeg_bytes = _make_jpeg_with_gps(800, 600, color="teal")
    r_up = c.post(
        f"/api/projects/{a['project']}/issues/{issue_id}/photos",
        files={"file": ("site_photo.jpg", jpeg_bytes, "image/jpeg")},
        headers=h,
    )
    assert r_up.status_code == 201, r_up.text
    p = r_up.json()
    photo_id = p["id"]
    assert p["issue_id"] == issue_id
    assert p["project_id"] == a["project"]
    assert p["content_type"] == "image/jpeg"
    assert p["width"] == 800
    assert p["height"] == 600
    assert p["size"] > 0
    assert "url" in p and "thumb_url" in p

    # 2. Serve image and verify EXIF / GPS is completely stripped
    r_img = c.get(f"/api/projects/{a['project']}/issues/{issue_id}/photos/{photo_id}", headers=h)
    assert r_img.status_code == 200
    assert r_img.headers.get("x-content-type-options") == "nosniff"
    served_pil = Image.open(io.BytesIO(r_img.content))
    served_exif = served_pil.getexif()
    assert 0x8825 not in served_exif, "GPS IFD must be stripped"
    assert not served_exif.get_ifd(0x8825), "GPS IFD must be empty"

    # 3. Serve thumbnail and verify dimensions <= 400px
    r_thumb = c.get(f"/api/projects/{a['project']}/issues/{issue_id}/photos/{photo_id}/thumb", headers=h)
    assert r_thumb.status_code == 200
    thumb_pil = Image.open(io.BytesIO(r_thumb.content))
    assert max(thumb_pil.size) <= 400
    assert thumb_pil.size[0] == 400 or thumb_pil.size[1] == 400

    # 4. List photos
    r_list = c.get(f"/api/projects/{a['project']}/issues/{issue_id}/photos", headers=h)
    assert r_list.status_code == 200
    items = r_list.json()
    assert len(items) == 1
    assert items[0]["id"] == photo_id

    # 5. Delete photo
    r_del = c.delete(f"/api/projects/{a['project']}/issues/{issue_id}/photos/{photo_id}", headers=h)
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True

    # 6. Verify subsequent requests return 404
    assert c.get(f"/api/projects/{a['project']}/issues/{issue_id}/photos/{photo_id}", headers=h).status_code == 404
    assert c.get(f"/api/projects/{a['project']}/issues/{issue_id}/photos/{photo_id}/thumb", headers=h).status_code == 404
    assert len(c.get(f"/api/projects/{a['project']}/issues/{issue_id}/photos", headers=h).json()) == 0


def test_snagging_file_validation(two_firms):
    a = two_firms["A"]
    c, h = _client(a["users"]["editor"])
    snag = _create_snag(c, h, a["project"], title="Validation test snag")
    issue_id = snag["id"]

    # Invalid MIME / not an image -> 400
    r_bad = c.post(
        f"/api/projects/{a['project']}/issues/{issue_id}/photos",
        files={"file": ("bad.txt", b"plain text is not an image", "text/plain")},
        headers=h,
    )
    assert r_bad.status_code == 400

    # Exceeds 15 MB limit -> 413
    big_bytes = b"0" * (15 * 1024 * 1024 + 1024)
    r_big = c.post(
        f"/api/projects/{a['project']}/issues/{issue_id}/photos",
        files={"file": ("large.jpg", big_bytes, "image/jpeg")},
        headers=h,
    )
    assert r_big.status_code == 413


def test_snagging_isolation_and_404s(two_firms):
    a, b = two_firms["A"], two_firms["B"]
    ca, ha = _client(a["users"]["editor"])
    cb, hb = _client(b["users"]["editor"])

    snag_a = _create_snag(ca, ha, a["project"], title="Firm A snag")
    snag_b = _create_snag(cb, hb, b["project"], title="Firm B snag")

    jpeg_bytes = _make_jpeg_with_gps(200, 200)
    p_a = ca.post(
        f"/api/projects/{a['project']}/issues/{snag_a['id']}/photos",
        files={"file": ("a.jpg", jpeg_bytes, "image/jpeg")},
        headers=ha,
    ).json()

    # Firm B cannot access Firm A's photo -> 404
    assert cb.get(f"/api/projects/{a['project']}/issues/{snag_a['id']}/photos/{p_a['id']}", headers=hb).status_code == 404
    assert cb.delete(f"/api/projects/{a['project']}/issues/{snag_a['id']}/photos/{p_a['id']}", headers=hb).status_code == 404

    # Firm A using photo_id on wrong issue_id -> 404
    assert ca.get(f"/api/projects/{a['project']}/issues/99999/photos/{p_a['id']}", headers=ha).status_code == 404
    assert ca.delete(f"/api/projects/{a['project']}/issues/99999/photos/{p_a['id']}", headers=ha).status_code == 404


def test_snagging_roles_and_guest_permissions(two_firms):
    a = two_firms["A"]
    # 1. Invite guest editor
    inv_ed = _invite(a, kind="guest", role="editor", project_id=a["project"])
    assert _accept_new(inv_ed["token"], "contractor_ed").status_code == 200
    c_ed, h_ed = _client(_sign_in("contractor_ed"))

    # Guest editor creates snag & uploads photo
    snag = _create_snag(c_ed, h_ed, a["project"], title="Snag from contractor")
    jpeg = _make_jpeg_with_gps(300, 300)
    r_up = c_ed.post(
        f"/api/projects/{a['project']}/issues/{snag['id']}/photos",
        files={"file": ("c.jpg", jpeg, "image/jpeg")},
        headers=h_ed,
    )
    assert r_up.status_code == 201
    photo_id = r_up.json()["id"]

    # 2. Invite guest viewer
    inv_vi = _invite(a, kind="guest", role="viewer", project_id=a["project"])
    assert _accept_new(inv_vi["token"], "inspector_vi").status_code == 200
    c_vi, h_vi = _client(_sign_in("inspector_vi"))

    # Guest viewer can list and serve, but CANNOT post or delete photos
    assert c_vi.get(f"/api/projects/{a['project']}/issues/{snag['id']}/photos", headers=h_vi).status_code == 200
    assert c_vi.get(f"/api/projects/{a['project']}/issues/{snag['id']}/photos/{photo_id}", headers=h_vi).status_code == 200
    assert (
        c_vi.post(
            f"/api/projects/{a['project']}/issues/{snag['id']}/photos",
            files={"file": ("v.jpg", jpeg, "image/jpeg")},
            headers=h_vi,
        ).status_code
        == 403
    )
    assert c_vi.delete(f"/api/projects/{a['project']}/issues/{snag['id']}/photos/{photo_id}", headers=h_vi).status_code == 403

    # 3. Expired guest gets 404
    db = get_session_factory()()
    try:
        u_ed = db.query(User).filter(User.username == "contractor_ed").one()
        db.query(ProjectGuest).filter(ProjectGuest.user_id == u_ed.id).update(
            {ProjectGuest.expires_at: datetime.utcnow() - timedelta(days=1)}
        )
        db.commit()
    finally:
        db.close()
    assert c_ed.get(f"/api/projects/{a['project']}/issues/{snag['id']}/photos", headers=h_ed).status_code == 404


def test_snags_excel_export(two_firms):
    a = two_firms["A"]
    c, h = _client(a["users"]["editor"])

    snag1 = _create_snag(c, h, a["project"], title="Door alignment issue", status="open", priority="normal")
    snag2 = _create_snag(c, h, a["project"], title="HVAC duct missing insulation", status="closed", priority="critical")

    # Add photo to snag1
    jpeg = _make_jpeg_with_gps(200, 200)
    c.post(
        f"/api/projects/{a['project']}/issues/{snag1['id']}/photos",
        files={"file": ("d1.jpg", jpeg, "image/jpeg")},
        headers=h,
    )

    # Viewer downloads excel
    cv, hv = _client(a["users"]["viewer"])
    r_xl = cv.get(f"/api/projects/{a['project']}/snags.xlsx", headers=hv)
    assert r_xl.status_code == 200
    assert "openxmlformats" in r_xl.headers["content-type"]

    wb = openpyxl.load_workbook(io.BytesIO(r_xl.content))
    assert "Snags" in wb.sheetnames
    ws = wb["Snags"]

    headers = [cell.value for cell in ws[1]]
    expected_headers = [
        "Title",
        "Status",
        "Priority",
        "Assignee",
        "Due Date",
        "Element",
        "Photo Count",
        "Created By",
    ]
    assert headers == expected_headers

    # Check that snag1 and snag2 are present
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    assert len(rows) >= 2
    titles = [r[0] for r in rows]
    assert "Door alignment issue" in titles
    assert "HVAC duct missing insulation" in titles

    for r in rows:
        if r[0] == "Door alignment issue":
            assert r[6] == 1  # Photo count


def test_snagging_with_s3_storage(two_firms, monkeypatch):
    moto = pytest.importorskip("moto")
    import boto3

    with moto.mock_aws():
        s3 = boto3.client("s3", region_name="me-central-1")
        s3.create_bucket(Bucket="mt-snag-test", CreateBucketConfiguration={"LocationConstraint": "me-central-1"})

        monkeypatch.setenv("MT_STORAGE", "s3")
        monkeypatch.setenv("MT_S3_BUCKET", "mt-snag-test")
        monkeypatch.setenv("MT_S3_PREFIX", "snags-s3")

        a = two_firms["A"]
        c, h = _client(a["users"]["editor"])
        snag = _create_snag(c, h, a["project"], title="S3 snag storage test")

        jpeg = _make_jpeg_with_gps(400, 300)
        r_up = c.post(
            f"/api/projects/{a['project']}/issues/{snag['id']}/photos",
            files={"file": ("s3_photo.jpg", jpeg, "image/jpeg")},
            headers=h,
        )
        assert r_up.status_code == 201
        p = r_up.json()
        photo_id = p["id"]

        # Confirm served from S3
        r_img = c.get(f"/api/projects/{a['project']}/issues/{snag['id']}/photos/{photo_id}", headers=h)
        assert r_img.status_code == 200
        assert len(r_img.content) > 0

        # Confirm thumbnail served from S3
        r_th = c.get(f"/api/projects/{a['project']}/issues/{snag['id']}/photos/{photo_id}/thumb", headers=h)
        assert r_th.status_code == 200

        # Delete photo from S3
        r_del = c.delete(f"/api/projects/{a['project']}/issues/{snag['id']}/photos/{photo_id}", headers=h)
        assert r_del.status_code == 200


def test_snagging_csrf_pixel_limit_and_damaged_images(two_firms):  # noqa: F811  (pytest fixture)
    """Review fixes (Claude, T-013): upload and delete need the CSRF token like every other change; photos over
    60 megapixels and damaged images are refused with a clear 400 instead of using lots of memory or failing later."""
    a = two_firms["A"]
    c, h = _client(a["users"]["editor"])
    issue_id = _create_snag(c, h, a["project"], title="Review checks")["id"]
    url = f"/api/projects/{a['project']}/issues/{issue_id}/photos"
    ok = _make_jpeg_with_gps(400, 300)
    assert c.post(url, files={"file": ("p.jpg", ok, "image/jpeg")}).status_code == 403  # no CSRF header
    photo = c.post(url, files={"file": ("p.jpg", ok, "image/jpeg")}, headers=h).json()
    assert c.delete(f"{url}/{photo['id']}").status_code == 403
    assert c.delete(f"{url}/{photo['id']}", headers=h).status_code == 200
    # a small file that would decode to 81 megapixels
    buf = io.BytesIO()
    Image.new("L", (9000, 9000), color=0).save(buf, format="PNG", optimize=True)
    assert len(buf.getvalue()) < 15 * 1024 * 1024
    r = c.post(url, files={"file": ("huge.png", buf.getvalue(), "image/png")}, headers=h)
    assert r.status_code == 400 and "megapixels" in r.json()["detail"]
    # a damaged JPEG (header only)
    r = c.post(url, files={"file": ("cut.jpg", ok[:200], "image/jpeg")}, headers=h)
    assert r.status_code == 400

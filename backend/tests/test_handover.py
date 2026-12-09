"""Handover pack: documents on elements and units (local and S3 storage), COBie workbook, QR label sheets."""
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.main import app
from app.models import Element, ModelFile, Project, PropertyRecord, Unit, User
from app.sample_generator import generate_all_samples
from app.worker import process_model_job

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture
def hp(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    samples = generate_all_samples(tmp_path / "samples")
    db = get_session_factory()()
    try:
        users = {}
        for role in ("admin", "editor", "viewer"):
            u = User(username=f"ho_{role}", password_hash=hash_password("HoPassw0rd!"), role=role)
            db.add(u)
            db.commit()
            s = create_user_session(db, u)
            users[role] = {"sid": s.id, "csrf": s.csrf_token}
        p = Project(name="Handover tower")
        db.add(p)
        db.commit()
        fp = Path(samples["A"]["filepath"])
        m = ModelFile(project_id=p.id, name="A", filename=fp.name, ifc_path=str(fp.resolve()), sha256="ho_a", status="uploaded")
        db.add(m)
        db.commit()
        process_model_job(m.id, db)
        # equipment the sample model does not have: two pumps of one type, a door, and a wall (not an asset)
        rows = [("PUMP0000000000000000001", "IfcPump", "Grundfos:CR 10:1001"), ("PUMP0000000000000000002", "IfcPump", "Grundfos:CR 10:1002"),
                ("DOOR0000000000000000001", "IfcDoor", "Door Single:900x2100:2001"), ("WALL0000000000000000009", "IfcWall", "Basic Wall:200mm:3001")]
        for i, (gid, t, name) in enumerate(rows):
            db.add(Element(model_id=m.id, global_id=gid, express_id=900000 + i, ifc_type=t, name=name, storey="Level 1"))
        for gid in ("PUMP0000000000000000001", "PUMP0000000000000000002"):
            db.add_all([
                PropertyRecord(model_id=m.id, global_id=gid, pset="Pset_ManufacturerTypeInformation", name="Manufacturer", value_text="Grundfos"),
                PropertyRecord(model_id=m.id, global_id=gid, pset="Pset_ManufacturerOccurrence", name="SerialNumber", value_text=f"SN-{gid[-1]}"),
                PropertyRecord(model_id=m.id, global_id=gid, pset="Other", name="Cost", value_num=12500.0),
                PropertyRecord(model_id=m.id, global_id=gid, pset="Commercial", name="Price", value_num=99000.0),
            ])
        db.add(Unit(project_id=p.id, unit_key="T1-101", sort_key="T1-101", building="T1", storey="L1", unit_type="2BR",
                    key_source="excel", model_id=m.id))
        db.commit()
        return {"project": p.id, "model": m.id, "users": users}
    finally:
        db.close()


def _c(env, role):
    c = TestClient(app)
    u = env["users"][role]
    c.cookies.set("session_id", u["sid"])
    return c, {"X-CSRF-Token": u["csrf"]}


def _upload(c, h, pid, links, name="pump_warranty.pdf", data=PDF, doc_type="warranty", title="Pump warranty"):
    return c.post(f"/api/projects/{pid}/handover/documents", headers=h,
                  files={"file": (name, data, "application/pdf")},
                  data={"title": title, "doc_type": doc_type, "links": json.dumps(links)})


def _sheet(xlsx: bytes, name: str):
    ws = load_workbook(io.BytesIO(xlsx), read_only=True)[name]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    return rows[0], rows[1:]


def test_documents_on_elements_and_units(hp, monkeypatch):
    monkeypatch.setenv("MT_PUBLIC_URL", "http://127.0.0.1:8810")  # the office PC's own address
    pid, mid = hp["project"], hp["model"]
    c, h = _c(hp, "editor")
    links = [{"kind": "element", "model_id": mid, "global_id": "PUMP0000000000000000001"},
             {"kind": "element", "model_id": mid, "global_id": "PUMP0000000000000000002"},
             {"kind": "unit", "unit_key": "T1-101"}]
    r = _upload(c, h, pid, links)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["doc_type_label"] == "Warranty" and len(doc["links"]) == 3 and doc["links"][0]["label"] == "Grundfos:CR 10:1001"

    v, vh = _c(hp, "viewer")
    by_el = v.get(f"/api/projects/{pid}/handover/documents", params={"model_id": mid, "global_id": "PUMP0000000000000000002"}, headers=vh).json()
    assert [d["id"] for d in by_el] == [doc["id"]]
    assert [d["id"] for d in v.get(f"/api/projects/{pid}/handover/documents", params={"unit_key": "T1-101"}, headers=vh).json()] == [doc["id"]]
    assert v.get(f"/api/projects/{pid}/handover/documents", params={"unit_key": "nope"}, headers=vh).json() == []
    f = v.get(f"/api/projects/{pid}/handover/documents/{doc['id']}/file", headers=vh)
    assert f.status_code == 200 and f.content == PDF and f.headers["content-type"] == "application/pdf"
    assert f.headers["x-content-type-options"] == "nosniff" and f.headers["content-disposition"].startswith("inline")

    s = v.get(f"/api/projects/{pid}/handover/summary", headers=vh).json()
    assert (s["documents"], s["units_total"], s["units_with_documents"], s["elements_with_documents"], s["assets_total"]) == (1, 1, 1, 2, 3)
    assert s["qr_phone_reachable"] is False and s["qr_base"] == "http://127.0.0.1:8810"  # a phone cannot open 127.0.0.1

    # viewers read only; editors relink and delete
    assert _upload(v, vh, pid, []).status_code == 403
    assert v.delete(f"/api/projects/{pid}/handover/documents/{doc['id']}", headers=vh).status_code == 403
    r = c.patch(f"/api/projects/{pid}/handover/documents/{doc['id']}", headers=h,
                json={"title": "Pump warranty (5 years)", "links": [{"kind": "unit", "unit_key": "T1-101"}]})
    assert r.status_code == 200 and r.json()["title"] == "Pump warranty (5 years)" and len(r.json()["links"]) == 1
    assert c.delete(f"/api/projects/{pid}/handover/documents/{doc['id']}", headers=h).status_code == 200
    assert v.get(f"/api/projects/{pid}/handover/documents/{doc['id']}/file", headers=vh).status_code == 404


def test_upload_rules(hp):
    pid, mid = hp["project"], hp["model"]
    c, h = _c(hp, "editor")
    assert _upload(c, h, pid, [], name="evil.html", data=b"<script>alert(1)</script>").status_code == 400
    assert _upload(c, h, pid, [], name="x.exe", data=b"MZ").status_code == 400
    assert _upload(c, h, pid, [], name="empty.pdf", data=b"").status_code == 400
    assert _upload(c, h, pid, [], doc_type="secret").status_code == 400
    assert _upload(c, h, pid, [{"kind": "element", "model_id": mid, "global_id": "NOPE"}]).status_code == 400
    assert _upload(c, h, pid, [{"kind": "element", "model_id": 999999, "global_id": "PUMP0000000000000000001"}]).status_code == 400
    assert _upload(c, h, pid, [{"kind": "unit", "unit_key": "Z-999"}]).status_code == 400
    import app.api.handover as ho
    old = ho.MAX_BYTES
    ho.MAX_BYTES = 1000
    try:
        assert _upload(c, h, pid, [], data=PDF + b"0" * 2000).status_code == 413
    finally:
        ho.MAX_BYTES = old
    # a Word file is served as a download, never inline
    r = _upload(c, h, pid, [], name="manual.docx", data=b"PK\x03\x04docx", doc_type="om_manual")
    f = c.get(f"/api/projects/{pid}/handover/documents/{r.json()['id']}/file", headers=h)
    assert f.headers["content-disposition"].startswith("attachment") and "wordprocessingml" in f.headers["content-type"]


def test_document_of_another_project_is_not_found(hp):
    pid = hp["project"]
    c, h = _c(hp, "editor")
    doc = _upload(c, h, pid, []).json()
    other = c.post("/api/projects", json={"name": "Other"}, headers=h).json()["id"]
    assert c.get(f"/api/projects/{other}/handover/documents/{doc['id']}/file", headers=h).status_code == 404
    assert c.delete(f"/api/projects/{other}/handover/documents/{doc['id']}", headers=h).status_code == 404
    assert c.patch(f"/api/projects/{other}/handover/documents/{doc['id']}", json={"title": "x"}, headers=h).status_code == 404


def test_cobie_workbook(hp):
    pid, mid = hp["project"], hp["model"]
    c, h = _c(hp, "editor")
    _upload(c, h, pid, [{"kind": "element", "model_id": mid, "global_id": "PUMP0000000000000000001"}, {"kind": "unit", "unit_key": "T1-101"}])
    _upload(c, h, pid, [], name="as_built.pdf", doc_type="drawing", title="As-built set")
    x = c.get(f"/api/projects/{pid}/handover/cobie.xlsx", headers=h)
    assert x.status_code == 200 and x.headers["content-disposition"].endswith('COBie_Handover_tower.xlsx"')
    wb = load_workbook(io.BytesIO(x.content), read_only=True)
    assert wb.sheetnames == ["Instruction", "Contact", "Facility", "Floor", "Space", "Type", "Component", "System", "Document", "Attribute"]

    head, comps = _sheet(x.content, "Component")
    assert head[:5] == ["Name", "CreatedBy", "CreatedOn", "TypeName", "Space"]
    names = sorted(r[0] for r in comps)
    assert len(comps) == 3  # 2 pumps + 1 door; the wall is not a managed asset
    assert any(n.startswith("Grundfos:CR 10:1001") for n in names) and len(set(names)) == 3
    pump = next(r for r in comps if r[8] == "PUMP0000000000000000001")
    assert pump[3] == "Grundfos:CR 10" and pump[7] == "IfcPump" and pump[9] == "SN-1" and pump[4] == "Level 1"
    _, types = _sheet(x.content, "Type")
    t = next(r for r in types if r[0] == "Grundfos:CR 10")
    assert t[3] == "IfcPump" and t[6] == "Grundfos"
    _, floors = _sheet(x.content, "Floor")
    assert floors and all(r[5] == "IfcBuildingStorey" for r in floors)
    _, spaces = _sheet(x.content, "Space")
    assert spaces and all(r[7] == "IfcSpace" for r in spaces)
    _, docs = _sheet(x.content, "Document")
    assert sorted((r[0], r[6]) for r in docs) == [("As-built set", "Facility"), ("Pump warranty", "Component"), ("Pump warranty", "Space")]
    _, attrs = _sheet(x.content, "Attribute")
    assert ("Manufacturer", "Grundfos") in {(r[0], r[6]) for r in attrs}
    assert any(r[0] == "Cost" for r in attrs)  # an editor sees cost
    _, all_comps = _sheet(c.get(f"/api/projects/{pid}/handover/cobie.xlsx?include=all", headers=h).content, "Component")
    assert any(r[7] == "IfcWall" for r in all_comps)


def test_cobie_has_no_price_or_cost_for_viewers(hp):
    v, vh = _c(hp, "viewer")
    x = v.get(f"/api/projects/{hp['project']}/handover/cobie.xlsx", headers=vh)
    assert x.status_code == 200
    _, attrs = _sheet(x.content, "Attribute")
    assert attrs and not [r for r in attrs if any(w in (r[0] + r[3]).lower() for w in ("price", "cost"))]
    assert "99000" not in str(attrs) and "12500" not in str(attrs)


def test_qr_labels(hp, monkeypatch):
    from pypdf import PdfReader

    pid, mid = hp["project"], hp["model"]
    c, h = _c(hp, "editor")
    _upload(c, h, pid, [{"kind": "element", "model_id": mid, "global_id": "PUMP0000000000000000001"}])
    monkeypatch.setenv("MT_PUBLIC_URL", "https://twin.example-firm.ae/")
    assert c.get(f"/api/projects/{pid}/handover/summary", headers=h).json()["qr_phone_reachable"] is True
    for which, expect in (("units", "T1-101"), ("documented", "Grundfos:CR 10:1001")):
        r = c.get(f"/api/projects/{pid}/handover/qr-labels.pdf?which={which}", headers=h)
        assert r.status_code == 200 and r.content.startswith(b"%PDF")
        text = PdfReader(io.BytesIO(r.content)).pages[0].extract_text().replace("\n", "")  # names wrap over lines
        assert expect in text and "Handover tower" in text
    from app.handover import handover_url
    assert handover_url("https://twin.example-firm.ae/", pid, "unit:T1 101") == f"https://twin.example-firm.ae/?project={pid}&handover=unit:T1%20101"
    assert c.get(f"/api/projects/{pid}/handover/qr-labels.pdf?which=bad", headers=h).status_code == 422


def test_documents_work_with_s3_storage(hp, monkeypatch):
    boto3 = pytest.importorskip("boto3")
    moto = pytest.importorskip("moto")
    with moto.mock_aws():
        boto3.client("s3", region_name="me-central-1").create_bucket(
            Bucket="mt-handover-test", CreateBucketConfiguration={"LocationConstraint": "me-central-1"})
        monkeypatch.setenv("AWS_DEFAULT_REGION", "me-central-1")
        monkeypatch.setenv("MT_STORAGE", "s3")
        monkeypatch.setenv("MT_S3_BUCKET", "mt-handover-test")
        c, h = _c(hp, "editor")
        doc = _upload(c, h, hp["project"], []).json()
        keys = [o["Key"] for o in boto3.client("s3", region_name="me-central-1").list_objects_v2(Bucket="mt-handover-test").get("Contents", [])]
        assert len(keys) == 1 and "/handover/" in keys[0] and keys[0].endswith(".pdf")
        assert c.get(f"/api/projects/{hp['project']}/handover/documents/{doc['id']}/file", headers=h).content == PDF
        assert c.delete(f"/api/projects/{hp['project']}/handover/documents/{doc['id']}", headers=h).status_code == 200
        assert boto3.client("s3", region_name="me-central-1").list_objects_v2(Bucket="mt-handover-test").get("KeyCount") == 0

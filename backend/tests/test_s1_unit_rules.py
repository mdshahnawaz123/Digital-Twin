"""S1 unit register rules (app/unit_rules.py) on a synthetic project shaped like P2001:
explicit room Numbers, a template floor + an inferred floor, townhouse containers, balcony tags, Revit Areas,
precedence model-explicit > excel > model-inferred, commercial data kept across rebuilds, and API permissions."""
import io
import json

import openpyxl
import pytest
from fastapi.testclient import TestClient

import app.unit_rules as rules
from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.main import app
from app.models import Element, ModelFile, Project, PropertyRecord, Unit, UnitCommercial, User
from app.unit_register import build_unit_register, import_commercial_data, merge_excel_schedule, query_units

MAPPING = {
    "number_fields": ["Identity Data.Number"],
    "rules": [
        {"kind": "room_number", "storey_pattern": "^TOWER 9 - ", "number_pattern": "^T9-\\d{2}-\\d{3}$", "building": "Tower 9"},
        {"kind": "building_container", "building_pattern": "^Building (\\d+)\\b", "min": 11, "max": 89,
         "type_pattern": "BED", "key_format": "Building {n}"},
        {"kind": "infer_from_template", "template_storey": "TOWER 9 - 3rd-FFL",
         "target_storey_pattern": "^TOWER 9 - ([4-9])th-FFL$", "key_format": "T9-{level:02d}-{suffix}", "tolerance_m": 0.30},
    ],
    "balcony_tags": [{"pattern": "^9-(\\d{1,2}?)(\\d{2})$", "storey_pattern": "^TOWER 9 - "}],
}

# gid: (storey, building, name, number, type, area, centroid, category)
ROOMS = {
    # template floor 3: two explicit units + balconies
    "F3_LIV1": ("TOWER 9 - 3rd-FFL", "Building 1", "LIVING", "T9-03-001", "1 BED-A", 30.0, (0, 0), None),
    "F3_BED1": ("TOWER 9 - 3rd-FFL", "Building 1", "BEDROOM", "T9-03-001", "1 BED-A", 15.0, (5, 0), None),
    "F3_LIV2": ("TOWER 9 - 3rd-FFL", "Building 1", "LIVING", "T9-03-002", "2 BED-A", 40.0, (20, 0), None),
    "F3_BAL1": ("TOWER 9 - 3rd-FFL", "Building 1", "BALCONY", "9-301", "", 6.0, (0, -5), None),
    "F3_BAL9": ("TOWER 9 - 3rd-FFL", "Building 1", "BALCONY", "1489", "", 5.0, (20, -5), None),
    # floor 4 (no Numbers): unit 001 matches exactly; unit 002's LIVING moved 1 m -> must NOT be inferred
    "F4_LIV1": ("TOWER 9 - 4th-FFL", "Building 1", "LIVING", "", "1 BED-A", 30.0, (0.1, 0.05), None),
    "F4_BED1": ("TOWER 9 - 4th-FFL", "Building 1", "BEDROOM", "", "1 BED-A", 15.0, (5.0, 0.2), None),
    "F4_LIV2": ("TOWER 9 - 4th-FFL", "Building 1", "LIVING", "", "2 BED-A", 40.0, (21.0, 0), None),
    # townhouses
    "TH12_A": ("Level 01", "Building 12 (2 levels)", "LIVING", "1", "2 BED-A", 50.0, (100, 0), None),
    "TH12_B": ("Level 01", "Building 12 (2 levels)", "BEDROOM", "2", "2 BED-A", 20.0, (105, 0), None),
    "TH13_A": ("Level 01", "Building 13 (2 levels)", "LIVING", "1", "1 BED-A", 40.0, (200, 0), None),
    "TH13_B": ("Level 01", "Building 13 (2 levels)", "BEDROOM", "2", "2 BED-A", 20.0, (205, 0), None),
    "TH05_A": ("Level 01", "Building 5 (core)", "SHAFT", "", "SHAFTS", 3.0, (300, 0), None),
    # a Revit Area (zoning) must never become a unit
    "AREA_1": ("TOWER 9 - 3rd-FFL", "Building 1", "USABLE AREA", "T9-03-099", "", 999.0, (0, 0), "Areas"),
}


def _seed():
    db = get_session_factory()()
    try:
        p = Project(name="Rules Test Project")
        db.add(p)
        db.commit()
        m = ModelFile(project_id=p.id, name="T9", filename="RULES-AR-0000001.ifc", ifc_path="x.ifc", sha256="rules", status="ready")
        db.add(m)
        db.commit()
        for i, (gid, (st, b, name, num, typ, area, _c, cat)) in enumerate(ROOMS.items()):
            db.add(Element(model_id=m.id, global_id=gid, ifc_type="IfcSpace", name=name, storey=st, building=b, express_id=i + 1))
            props = [("Identity Data", "Name", name, None), ("Dimensions", "Area", None, area)]
            if num:
                props.append(("Identity Data", "Number", num, None))
            if typ:
                props.append(("Identity Data", "Department", typ, None))
            if cat:
                props.append(("Other", "Category", cat, None))
            for ps, n, vt, vn in props:
                db.add(PropertyRecord(model_id=m.id, global_id=gid, pset=ps, name=n, value_text=vt, value_num=vn))
        db.commit()
        rules.save_mapping(db, p.id, MAPPING)
        return p.id
    finally:
        db.close()


@pytest.fixture
def project(monkeypatch):
    monkeypatch.setattr(rules, "space_centroids", lambda model, gids: {g: ROOMS[g][6] for g in gids if g in ROOMS})
    return _seed()


def _units(db, pid):
    return {u.unit_key: u for u in db.query(Unit).filter(Unit.project_id == pid).all()}


def test_rules_explicit_inferred_townhouse_balcony_and_missing(project):
    db = get_session_factory()()
    try:
        res = build_unit_register(db, project)
        u = _units(db, project)
        assert set(u) == {"T9-03-001", "T9-03-002", "T9-04-001", "Building 12"}
        assert u["T9-03-001"].key_source == "model-explicit"
        # explicit balcony tag 9-301 -> T9-03-001 (unit 01 on level 3); balcony 1489 has no tag -> unassigned
        assert set(json.loads(u["T9-03-001"].member_element_guids)) == {"F3_LIV1", "F3_BED1", "F3_BAL1"}
        assert u["T9-03-001"].balcony_area == 6.0 and u["T9-03-001"].internal_area == 45.0 and u["T9-03-001"].total_area == 51.0
        assert [b["number"] for b in res["unassigned_balconies"]] == ["1489"]
        # inferred only where every template room matched uniquely within 0.30 m
        assert u["T9-04-001"].key_source == "model-inferred"
        assert set(json.loads(u["T9-04-001"].member_element_guids)) == {"F4_LIV1", "F4_BED1"}
        assert u["T9-04-001"].source_note == "inferred from TOWER 9 - 3rd-FFL layout"
        missing = {m["unit_key"]: m for m in res["missing"]}
        assert missing["T9-04-002"]["rooms_failed"] == ["LIVING"]
        # townhouse with one type = unit; mixed types = reported missing; building 5 below min = ignored
        assert u["Building 12"].unit_type == "2 BED-A" and u["Building 12"].source_note == "model-explicit (building)"
        assert "Building 13" in missing and "Building 5" not in missing
        # the Revit Area never becomes a unit
        assert "T9-03-099" not in u
        assert res["explicit_count"] == 3 and res["inferred_count"] == 1 and res["missing_count"] == 2
    finally:
        db.close()


def test_precedence_explicit_over_excel_over_inferred_and_commercial_kept(project):
    db = get_session_factory()()
    try:
        build_unit_register(db, project)
        csv = ("unit_key,building (tower),level,unit_type,internal_area_m2,balcony_area_m2,total_area_m2\n"
               "T9-03-001,Tower 9,TOWER 9 - 3rd-FFL,1 BED-X,60,0,60\n"      # conflicts with the model
               "T9-04-001,Tower 9,TOWER 9 - 4th-FFL,1 BED-REV,47,0,47\n"    # overrides the inferred unit
               "T7-02-001,Tower 7,TOWER 7 - 2nd-FFL,2 BED-A,90,8,98\n"      # Excel-only (no rooms)
               "<FILL: T7-xx-xxx>,Tower 7,TOWER 7 - 3rd-FFL,,,,\n")
        rep = merge_excel_schedule(db, project, csv.encode(), "schedule.csv")
        assert rep["rejected_count"] == 1 and rep["conflicts_count"] == 1
        assert rep["conflicts"][0]["unit_key"] == "T9-03-001"
        import_commercial_data(db, project, b"unit_key,status,price\nT9-04-001,sold,900000\nT7-02-001,reserved,1000\n",
                               "c.csv", mode="commit")
        u = _units(db, project)
        assert u["T9-03-001"].unit_type == "1 BED-A" and u["T9-03-001"].key_source == "model-explicit"
        assert u["T9-04-001"].unit_type == "1 BED-REV" and u["T9-04-001"].key_source == "excel"
        assert u["T7-02-001"].source_note == "no room geometry – from Excel schedule"
        assert u["T7-02-001"].building == "Tower 7"  # the template header "building (tower)" is understood

        # rebuild: excel still wins over inferred (keeps the inferred rooms for 3D), excel-only stays,
        # commercial data survives
        res = build_unit_register(db, project)
        db.expire_all()
        u = _units(db, project)
        assert u["T9-04-001"].key_source == "excel" and u["T9-04-001"].unit_type == "1 BED-REV"
        assert set(json.loads(u["T9-04-001"].member_element_guids)) == {"F4_LIV1", "F4_BED1"}
        assert "T7-02-001" in u and res["excel_over_inferred"] == ["T9-04-001"]
        st = {x["unit_key"]: x["status"] for x in query_units(db, project)["units"]}
        assert st["T9-04-001"] == "sold" and st["T7-02-001"] == "reserved"
        assert st["T9-03-002"] == "no_status"  # no commercial data is never shown as available
    finally:
        db.close()


def test_model_explicit_replaces_excel_row_when_rooms_arrive(project):
    db = get_session_factory()()
    try:
        merge_excel_schedule(db, project, b"unit_key,building,level,unit_type,total_area_m2\nT9-03-002,Tower 9,L3,2 BED-Z,10\n", "s.csv")
        import_commercial_data(db, project, b"unit_key,status\nT9-03-002,sold\n", "c.csv", mode="commit")
        res = build_unit_register(db, project)
        u = _units(db, project)
        assert u["T9-03-002"].key_source == "model-explicit" and u["T9-03-002"].unit_type == "2 BED-A"
        assert res["replaced_excel"] == ["T9-03-002"] and res["conflicts"][0]["unit_key"] == "T9-03-002"
        assert {x["unit_key"]: x["status"] for x in query_units(db, project)["units"]}["T9-03-002"] == "sold"
    finally:
        db.close()


def test_commit_rejects_unknown_and_invalid_rows_and_preview_writes_nothing(project):
    db = get_session_factory()()
    try:
        build_unit_register(db, project)
        csv = b"unit_key,status,price\nT9-03-001,sold,1\nNOPE-1,sold,2\nT9-03-002,maybe,3\nBuilding 12,,4\n"
        pre = import_commercial_data(db, project, csv, "c.csv", mode="preview")
        assert pre["preview_rows"] == [{"unit_key": "T9-03-001", "status": "sold"}]
        assert db.query(UnitCommercial).count() == 0
        rep = import_commercial_data(db, project, csv, "c.csv", mode="commit")
        assert {r.unit_key for r in db.query(UnitCommercial).all()} == {"T9-03-001"}
        assert rep["unknown_keys"] == ["NOPE-1"] and len(rep["invalid_statuses"]) == 2
    finally:
        db.close()


def _session_for(role: str, client: TestClient) -> str:
    db = get_session_factory()()
    try:
        u = User(username=f"s1_{role}", password_hash=hash_password("Passw0rd!x"), role=role)
        db.add(u)
        db.commit()
        sess = create_user_session(db, u)
        client.cookies.set("session_id", sess.id)
        return sess.csrf_token
    finally:
        db.close()


def test_api_permissions_viewer_cannot_import_and_sees_no_price(project, monkeypatch):
    db = get_session_factory()()
    try:
        build_unit_register(db, project)
        import_commercial_data(db, project, b"unit_key,status,price,notes\nT9-03-001,sold,1500000,VIP buyer\n", "c.csv", mode="commit")
    finally:
        db.close()
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    anon = TestClient(app)
    assert anon.get(f"/api/projects/{project}/units").status_code == 401
    viewer = TestClient(app)
    csrf = _session_for("viewer", viewer)
    units = viewer.get(f"/api/projects/{project}/units").json()["units"]
    u1 = next(u for u in units if u["unit_key"] == "T9-03-001")
    assert u1["status"] == "sold" and u1["price"] is None and u1["notes"] is None
    assert viewer.get(f"/api/projects/{project}/units/T9-03-001").json()["price"] is None
    files = {"file": ("c.csv", b"unit_key,status\nT9-03-001,available\n", "text/csv")}
    for path in ("commercial/import?mode=commit", "commercial/import?mode=preview", "units/excel-schedule"):
        assert viewer.post(f"/api/projects/{project}/{path}", files=files, headers={"X-CSRF-Token": csrf}).status_code == 403
    assert viewer.post(f"/api/projects/{project}/units/rebuild", headers={"X-CSRF-Token": csrf}).status_code == 403
    xlsx = viewer.get(f"/api/projects/{project}/sales/availability/export")
    wb = openpyxl.load_workbook(io.BytesIO(xlsx.content))
    text = " ".join(str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value is not None)
    assert "1500000" not in text and "VIP buyer" not in text and "Price" not in text

    editor = TestClient(app)
    csrf_e = _session_for("editor", editor)
    u1e = next(u for u in editor.get(f"/api/projects/{project}/units").json()["units"] if u["unit_key"] == "T9-03-001")
    assert u1e["price"] == 1500000 and u1e["notes"] == "VIP buyer"
    assert editor.post(f"/api/projects/{project}/commercial/import?mode=preview", files=files,
                       headers={"X-CSRF-Token": csrf_e}).status_code == 200


def test_mapping_api_round_trip_and_validation(project):
    c = TestClient(app)
    got = c.get(f"/api/projects/{project}/units/mapping").json()
    assert got["mapping"]["rules"][0]["kind"] == "room_number"
    assert c.put(f"/api/projects/{project}/units/mapping", json={"rules": [{"kind": "nonsense"}]}).status_code == 400
    assert c.put(f"/api/projects/{project}/units/mapping", json={"rules": [{"kind": "generic"}]}).status_code == 200


def test_room_number_key_format_groups_rooms_and_is_validated():
    from app.unit_rules import validate_mapping

    ok = {"rules": [{"kind": "room_number", "number_pattern": "^(?P<home>[AB])[12]\\d\\d$", "key_format": "Home {home}"}]}
    validate_mapping(ok)
    bad = {"rules": [{"kind": "room_number", "number_pattern": "^(?P<home>[AB])\\d+$", "key_format": "Home {flat}"}]}
    with pytest.raises(ValueError):
        validate_mapping(bad)

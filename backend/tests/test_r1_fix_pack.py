"""R1: Revit fix pack - problems found from the data, stable ids, BCF 2.1 (XSD-valid, re-importable), Excel, history."""
import io
import json
import zipfile
from pathlib import Path

import openpyxl
import pytest

from app.database import get_session_factory
from app.models import Element, ModelFile, Project, PropertyRecord, SpatialStructure
from app.sample_generator import generate_all_samples
from app.worker import process_model_job


@pytest.fixture
def project(tmp_path):
    """Building A as two files (-0000001 = sample A, -0000002 = sample B) and sample C; then the problems are planted:
    A-1 rooms lose their area properties (identical 6.75 x 9.5 m boxes x 6 = placeholder rule), A-2 is moved 1.2 km,
    C loses its slabs, and one A-2 level is spelled in upper case."""
    samples = generate_all_samples(tmp_path / "samples")
    db = get_session_factory()()
    try:
        p = Project(name="R1 project")
        db.add(p)
        db.commit()
        ids = {}
        # the second file of building A is sample B (its own GlobalIds, like a real second file of a building)
        for k, fname in (("A", "R1-BLD-A-0000001.ifc"), ("B", "R1-BLD-A-0000002.ifc"), ("C", "R1-BLD-C-0000001.ifc")):
            fp = Path(samples[k]["filepath"])
            m = ModelFile(project_id=p.id, name=fname, filename=fname, ifc_path=str(fp.resolve()), sha256=f"r1_{fname}",
                          status="uploaded")
            db.add(m)
            db.commit()
            process_model_job(m.id, db)
            ids[fname] = m.id
        a1, a2, c = ids["R1-BLD-A-0000001.ifc"], ids["R1-BLD-A-0000002.ifc"], ids["R1-BLD-C-0000001.ifc"]
        space_g = [g for (g,) in db.query(Element.global_id).filter(Element.model_id == a1, Element.ifc_type == "IfcSpace")]
        db.query(PropertyRecord).filter(PropertyRecord.model_id == a1, PropertyRecord.global_id.in_(space_g),
                                        PropertyRecord.name.in_(["Area", "NetFloorArea", "GrossFloorArea"])).delete(synchronize_session=False)
        # both files placed (as after georeferencing), the second one 1.2 km off: the later file is the misplaced one
        m1 = db.get(ModelFile, a1)
        m1.place_x, m1.place_y = 10.0, 10.0
        m2 = db.get(ModelFile, a2)
        m2.place_x, m2.place_y = 1210.0, 10.0
        db.query(Element).filter(Element.model_id == c, Element.ifc_type == "IfcSlab").delete()
        st = db.query(SpatialStructure).filter(SpatialStructure.model_id == a2, SpatialStructure.kind == "storey",
                                               SpatialStructure.name == "Level 2").first()
        st.name = "LEVEL 2"
        db.commit()
        return {"pid": p.id, "a1": a1, "a2": a2, "c": c, "spaces_a1": space_g}
    finally:
        db.close()


def test_each_planted_problem_is_found_once_with_owner_and_fix(project):
    from app.fix_pack import collect_issues, summarise

    db = get_session_factory()()
    try:
        issues = collect_issues(db, project["pid"])
        cats = summarise(issues)["by_category"]
        assert cats["misplaced_model"] == 1 and cats["no_slabs"] == 1 and cats["storey_case"] == 1
        unb = [i for i in issues if i["category"] == "unbounded_room"]
        assert unb and all(i["model_id"] == project["a1"] for i in unb)
        assert {e["global_id"] for i in unb for e in i["elements"]} <= set(project["spaces_a1"])
        mis = next(i for i in issues if i["category"] == "misplaced_model")
        assert mis["model_file"] == "R1-BLD-A-0000002.ifc" and mis["severity"] == "high" and mis["owner"] == "BIM coordinator"
        assert next(i for i in issues if i["category"] == "no_slabs")["model_file"] == "R1-BLD-C-0000001.ifc"
        sc = next(i for i in issues if i["category"] == "storey_case")
        assert "'LEVEL 2'" in sc["detail"] and "'Level 2'" in sc["detail"]
        assert all(i["fix"] and i["owner"] for i in issues)
        assert [i["severity"] for i in issues] == sorted((i["severity"] for i in issues), key={"high": 0, "medium": 1, "low": 2}.get)
        assert len({i["id"] for i in issues}) == len(issues)
        assert [i["id"] for i in collect_issues(db, project["pid"])] == [i["id"] for i in issues]  # stable ids
        assert any(i["where"] for i in unb)  # located from the IFC room geometry (for the BCF camera)
    finally:
        db.close()


def test_missing_units_from_the_unit_rules_become_issues(project, monkeypatch):
    import app.unit_rules as rules
    from app.fix_pack import collect_issues

    real = rules.compute_units

    def fake(db, pid, mapping=None, rooms_out=None):
        r = real(db, pid, mapping, rooms_out)
        r["missing"].append({"unit_key": "T9-05-002", "storey": "Level 5", "reason": "rooms without a unique match",
                             "rooms_failed": ["Bed 1", "Kitchen"], "model_id": project["a1"]})
        return r

    monkeypatch.setattr(rules, "compute_units", fake)
    db = get_session_factory()()
    try:
        mu = [i for i in collect_issues(db, project["pid"]) if i["category"] == "missing_unit"]
        assert len(mu) == 1 and mu[0]["unit_key"] == "T9-05-002" and "Bed 1, Kitchen" in mu[0]["detail"]
        assert mu[0]["severity"] == "medium"
    finally:
        db.close()


def test_bcf_is_valid_and_reimports_with_the_same_topics(project):
    from app.bcf.bcf_service import import_bcf_zip
    from app.fix_pack import bcf_zip, collect_issues
    from app.models import Issue

    db = get_session_factory()()
    try:
        issues = collect_issues(db, project["pid"])
        data = bcf_zip(db, project["pid"], issues)  # every XML is XSD-validated while writing
        z = zipfile.ZipFile(io.BytesIO(data))
        topics = {n.split("/")[0] for n in z.namelist() if n.endswith("markup.bcf")}
        assert topics == {i["id"] for i in issues}
        unb = next(i for i in issues if i["category"] == "unbounded_room" and i["where"])
        vis = z.read(f"{unb['id']}/viewpoint.bcfv").decode()
        assert all(f'IfcGuid="{e["global_id"]}"' in vis for e in unb["elements"]) and "<PerspectiveCamera>" in vis
        mk = z.read(f"{unb['id']}/markup.bcf").decode()
        assert "How to fix:" in mk and "Architect" in mk
        # a second project imports the file like any BCF tool would
        other = Project(name="BCF reader")
        db.add(other)
        db.commit()
        imported = import_bcf_zip(other.id, data, db)
        assert len(imported) == len(issues)
        assert {x.guid for x in db.query(Issue).filter(Issue.project_id == other.id)} == {i["id"] for i in issues}
    finally:
        db.close()


def test_excel_and_before_after_history(project):
    from app.fix_pack import collect_issues, compare, current_issues, excel, load_history, take_snapshot

    db = get_session_factory()()
    try:
        first = current_issues(db, project["pid"])
        take_snapshot(db, project["pid"], "upload R1-BLD-A-0000002.ifc", first)
        # the BIM coordinator fixes the coordinates of A-2 and the slabs come back in C (re-export)
        m2 = db.get(ModelFile, project["a2"])
        m2.place_x = 10.0
        db.commit()
        now = current_issues(db, project["pid"])  # cache invalidated by the new placement
        c = compare(now, load_history(project["pid"]))
        assert c["fixed_since_last"] == 1 and c["new_since_last"] == 0 and len(now) == len(first) - 1
        wb = openpyxl.load_workbook(io.BytesIO(excel(db, project["pid"], now, c)))
        assert wb.sheetnames == ["Summary", "Issues", "Rooms", "How to fix"]
        assert wb["Issues"].max_row == len(now) + 1
        n_rooms = sum(len(i["elements"]) for i in now if i["category"] == "unbounded_room")
        assert wb["Rooms"].max_row == n_rooms + 1 > 1
        assert "1 fixed, 0 new" in wb["Summary"]["A3"].value
    finally:
        db.close()


def test_api_and_snapshot_after_upload(project, monkeypatch):
    from fastapi.testclient import TestClient

    from app.auth import create_user_session, hash_password
    from app.main import app
    from app.models import User
    from app.worker import run_post_upload_checks_job

    db = get_session_factory()()
    try:
        run_post_upload_checks_job(project["a2"], db)  # an upload records a snapshot
    finally:
        db.close()
    c = TestClient(app)
    r = c.get(f"/api/projects/{project['pid']}/fix-pack").json()
    assert r["summary"]["total"] == len(r["issues"]) > 0 and r["history"][-1]["reason"] == "upload R1-BLD-A-0000002.ifc"
    assert r["compare"]["baseline"]["total"] >= 1
    assert c.get(f"/api/projects/{project['pid']}/fix-pack/bcf").content[:2] == b"PK"
    assert c.get(f"/api/projects/{project['pid']}/fix-pack/excel").content[:2] == b"PK"

    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        u = User(username="r1_viewer", password_hash=hash_password("Passw0rd!x"), role="viewer")
        db.add(u)
        db.commit()
        sess = create_user_session(db, u)
    finally:
        db.close()
    v = TestClient(app)
    v.cookies.set("session_id", sess.id)
    assert v.get(f"/api/projects/{project['pid']}/fix-pack").status_code == 200
    assert v.post(f"/api/projects/{project['pid']}/fix-pack/snapshot", headers={"X-CSRF-Token": sess.csrf_token}).status_code == 403

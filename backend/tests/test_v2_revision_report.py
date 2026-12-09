"""V2: revision change report - baseline, a real revised IFC (unit removed, area changed, model moved), report, exports."""
import io
from pathlib import Path

import openpyxl
import pytest

from app.database import get_session_factory
from app.models import ModelFile, Project
from app.sample_generator import generate_all_samples
from app.unit_register import build_unit_register, import_commercial_data
from app.worker import process_model_job, run_post_upload_checks_job


def _revise_ifc(src: Path, dst: Path) -> None:
    """Revision 2 of sample A: room 'Unit 302' deleted, 'Unit 101' NetFloorArea + GrossFloorArea set to 150 m²."""
    import ifcopenshell
    import ifcopenshell.api

    f = ifcopenshell.open(str(src))
    for sp in f.by_type("IfcSpace"):
        if sp.Name == "Unit 302":
            ifcopenshell.api.run("root.remove_product", f, product=sp)
        elif sp.Name == "Unit 101":
            for rel in sp.IsDefinedBy or []:
                pset = getattr(rel, "RelatingPropertyDefinition", None)
                if pset is not None and pset.is_a("IfcPropertySet") and pset.Name == "Pset_SpaceCommon":
                    ifcopenshell.api.run("pset.edit_pset", f, pset=pset, properties={"NetFloorArea": 150.0, "GrossFloorArea": 150.0})
    f.write(str(dst))


@pytest.fixture
def project(tmp_path):
    samples = generate_all_samples(tmp_path / "samples")
    db = get_session_factory()()
    try:
        p = Project(name="V2 project")
        db.add(p)
        db.commit()
        fp = Path(samples["A"]["filepath"])
        m1 = ModelFile(project_id=p.id, name="A", filename="V2-BLD-A.ifc", ifc_path=str(fp.resolve()), sha256="v2_a1", status="uploaded")
        db.add(m1)
        db.commit()
        process_model_job(m1.id, db)
        build_unit_register(db, p.id)
        r = import_commercial_data(db, p.id, b"unit_key,status,price\nUnit 302,sold,1000000\nUnit 101,reserved,900000\nUnit 201,available,800000\n",
                                   "c.csv", mode="commit")
        assert r["status"] == "committed"
        rev = tmp_path / "A_rev2.ifc"
        _revise_ifc(fp, rev)
        return {"pid": p.id, "m1": m1.id, "rev": rev}
    finally:
        db.close()


def _upload_revision(db, pid, m1_id, rev: Path, move_x: float = 5.0) -> int:
    old = db.get(ModelFile, m1_id)
    old.is_latest = False
    m2 = ModelFile(project_id=pid, name="A", filename="V2-BLD-A.ifc", ifc_path=str(rev.resolve()), sha256="v2_a2",
                   status="uploaded", version=2, parent_model_id=m1_id, is_latest=True)
    db.add(m2)
    db.commit()
    process_model_job(m2.id, db)  # places the model from its own georeferencing
    m2 = db.get(ModelFile, m2.id)
    m2.place_x = (m2.place_x or 0) + move_x  # then the coordinator moves it (manual placement)
    db.commit()
    run_post_upload_checks_job(m2.id, db)  # rebuilds the register and saves the "after upload" snapshot
    return m2.id


def test_report_finds_the_revision_unit_changes_and_flags_sold_units(project):
    from app.revision_report import list_snapshots, report, take_snapshot

    db = get_session_factory()()
    try:
        pid = project["pid"]
        with pytest.raises(Exception, match="No baseline"):
            report(db, pid)
        base = take_snapshot(db, pid, "before sending the fix pack", kind="baseline")
        assert len(base["units"]) == 6 and base["units"]["Unit 302"]["status"] == "sold"
        assert "price" not in str(base["units"]["Unit 302"])  # statuses only, never prices
        _upload_revision(db, pid, project["m1"], project["rev"])
        kinds = [s["kind"] for s in list_snapshots(pid)]
        assert kinds == ["baseline", "auto"]  # the upload saved its own snapshot

        r = report(db, pid)  # default: latest baseline -> now
        assert r["before"]["id"] == base["id"]
        rev = next(m for m in r["models"] if m["change"] == "revised")
        assert "new revision v1 → v2" in rev["details"] and any(d.startswith("moved 5.0 m") for d in rev["details"])
        assert rev["elements"]["removed"] == 1 and rev["elements"]["added"] == 0  # the deleted room
        assert any(d.startswith("element counts") and "Space -1" in d for d in rev["details"])
        u = {x["unit_key"]: x for x in r["units"]}
        assert u["Unit 302"]["change"] == "removed" and u["Unit 302"]["sold_affected"]
        assert u["Unit 101"]["change"] == "changed" and u["Unit 101"]["sold_affected"]
        assert any("total area" in w and "150" in w for w in u["Unit 101"]["what"])
        assert "Unit 201" not in u  # unchanged
        assert {x["unit_key"] for x in r["sold_affected"]} == {"Unit 302", "Unit 101"}
        assert r["kpis"]["delta"]["units"] == -1
        # the same report between the two snapshots (after = the upload snapshot)
        auto = list_snapshots(pid)[-1]["id"]
        assert {x["unit_key"] for x in report(db, pid, base["id"], auto)["units"]} == set(u)
    finally:
        db.close()


def test_exports_and_api_roles(project, monkeypatch):
    from fastapi.testclient import TestClient

    from app.auth import create_user_session, hash_password
    from app.main import app
    from app.models import User
    from app.revision_report import excel, pdf, report

    pid = project["pid"]
    c = TestClient(app)
    assert c.get(f"/api/projects/{pid}/revisions/report").status_code == 400  # no baseline yet: clear message
    b = c.post(f"/api/projects/{pid}/revisions/baseline")
    assert b.status_code == 200 and b.json()["units"] == 6
    db = get_session_factory()()
    try:
        _upload_revision(db, pid, project["m1"], project["rev"])
        r = report(db, pid)
        wb = openpyxl.load_workbook(io.BytesIO(excel("V2 project", r)))
        assert wb.sheetnames == ["Summary", "Units", "Models", "Fix pack"]
        assert wb["Units"].max_row == len(r["units"]) + 1
        summary = [str(row[0].value) for row in wb["Summary"].iter_rows()]
        assert any("Sold / reserved units affected: 2" in x for x in summary), summary
        data = pdf("V2 project", r)
        assert data[:4] == b"%PDF" and len(data) > 2000
    finally:
        db.close()
    assert c.get(f"/api/projects/{pid}/revisions/report.xlsx").content[:2] == b"PK"
    assert c.get(f"/api/projects/{pid}/revisions/report.pdf").content[:4] == b"%PDF"
    assert len(c.get(f"/api/projects/{pid}/revisions/snapshots").json()["snapshots"]) == 2
    assert c.get(f"/api/projects/{pid}/revisions/report", params={"before": "../../db/masterplan"}).status_code == 400

    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        u = User(username="v2_viewer", password_hash=hash_password("Passw0rd!x"), role="viewer")
        db.add(u)
        db.commit()
        sess = create_user_session(db, u)
    finally:
        db.close()
    v = TestClient(app)
    v.cookies.set("session_id", sess.id)
    assert v.get(f"/api/projects/{pid}/revisions/report").status_code == 200
    assert "price" not in v.get(f"/api/projects/{pid}/revisions/report").text.lower()
    assert v.post(f"/api/projects/{pid}/revisions/baseline", headers={"X-CSRF-Token": sess.csrf_token}).status_code == 403


def test_superseded_versions_are_not_part_of_the_project(project):
    """Regression (found by V2): after a revision upload, only the latest version of each model counts in the unit
    register, Data Health, the spaces dashboard and the smart filter. Old versions stay stored for Compare."""
    from fastapi.testclient import TestClient

    from app.main import app
    from app.models import Unit

    pid = project["pid"]
    db = get_session_factory()()
    try:
        m2 = _upload_revision(db, pid, project["m1"], project["rev"])
        keys = sorted(k for (k,) in db.query(Unit.unit_key).filter(Unit.project_id == pid))
        assert keys == ["Unit 101", "Unit 102", "Unit 201", "Unit 202", "Unit 301"]  # v2 only, Unit 302 gone
        assert db.get(ModelFile, project["m1"]) is not None  # v1 still stored (Compare needs it)
    finally:
        db.close()
    c = TestClient(app)
    health = c.get(f"/api/projects/{pid}/data-health").json()
    assert [h["model_id"] for h in health] == [m2]
    dash = c.get(f"/api/projects/{pid}/spaces/dashboard").json()
    assert dash["rooms_total_count"] == 5  # v1 had 6 rooms: they are not counted again
    q = c.post(f"/api/projects/{pid}/query", json={"match": "all", "conditions": [], "ifc_class": "IfcSpace"})
    assert q.status_code == 200, q.text
    assert q.json()["count"] == 5 and {i["model_id"] for i in q.json()["items"]} == {m2}

"""Detailed BOQ export: elements grouped by section and type with count, length, area and volume (2026-11-09)."""
import io
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.auth import create_user_session, hash_password
from app.boq import collect, is_other_physical, summary, type_label
from app.database import get_session_factory
from app.main import app
from app.models import Element, ModelFile, Project, PropertyRecord, User
from app.sample_generator import generate_all_samples
from app.worker import process_model_job


@pytest.fixture
def project(tmp_path):
    samples = generate_all_samples(tmp_path / "samples")
    db = get_session_factory()()
    try:
        p = Project(name="BOQ project")
        db.add(p)
        db.commit()
        for k in ("A", "B"):
            fp = Path(samples[k]["filepath"])
            m = ModelFile(project_id=p.id, name=k, filename=fp.name, ifc_path=str(fp.resolve()), sha256=f"boq_{k}", status="uploaded")
            db.add(m)
            db.commit()
            process_model_job(m.id, db)
        return p.id
    finally:
        db.close()


def test_type_names():
    assert type_label("Basic Wall: 200mm Block", "x", "IfcWall") == "Basic Wall: 200mm Block"
    assert type_label(None, "Basic Wall:200mm Block:123456", "IfcWall") == "Basic Wall: 200mm Block"
    assert type_label("", "South Wall", "IfcWall") == "South Wall"
    assert type_label(None, None, "IfcSlab") == "IfcSlab"
    assert is_other_physical("IfcChimney") and not is_other_physical("IfcOpeningElement")
    assert not is_other_physical("IfcWall") and not is_other_physical("IfcWallType") and not is_other_physical("IfcRelAggregates")


def test_groups_add_up_to_the_elements(project):
    from app.cost import element_quantities

    db = get_session_factory()()
    try:
        q = element_quantities(db, project)
        rows = collect(db, project)["rows"]
        measured = [r for r in rows if r["source"] != "count only"]
        assert len(measured) == len(q)
        s = summary(db, project)
        assert s["elements"] == len(rows) and s["types"] >= 2
        walls = next(x for x in s["sections"] if x["section"] == "Walls")
        assert walls["unit"] == "m²" and walls["count"] == sum(1 for e in q if e["ifc_type"].startswith("IfcWall"))
        assert walls["area"] == pytest.approx(sum(e["area"] or 0 for e in q if e["ifc_type"].startswith("IfcWall")), rel=1e-6)
        assert walls["main_qty"] == pytest.approx(walls["area"], rel=1e-6)
        slabs = next(x for x in s["sections"] if x["section"] == "Floors and slabs")
        assert slabs["volume"] > 0 and slabs["area"] > 0
    finally:
        db.close()


def test_family_and_type_property_wins_and_unmeasured_classes_are_counted(project):
    db = get_session_factory()()
    try:
        m = db.query(ModelFile).filter(ModelFile.project_id == project).first()
        wall = db.query(Element).filter(Element.model_id == m.id, Element.ifc_type == "IfcWall").first()
        db.add(PropertyRecord(model_id=m.id, global_id=wall.global_id, pset="Other", name="Family and Type", value_text="Basic Wall: 250mm RC"))
        db.add(Element(model_id=m.id, global_id="C" * 22, express_id=999999, ifc_type="IfcChimney", name="Chimney:Std:77", storey="Roof"))
        db.commit()
        from app.cost import _QCACHE
        _QCACHE.clear()
        rows = collect(db, project)["rows"]
        assert any(r["type"] == "Basic Wall: 250mm RC" and r["global_id"] == wall.global_id for r in rows)
        ch = next(r for r in rows if r["ifc_type"] == "IfcChimney")
        assert ch["section"].startswith("Other") and ch["type"] == "Chimney: Std" and ch["source"] == "count only"
    finally:
        db.close()


def test_excel_export_sheets_and_roles(project, monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        u = User(username="boq_viewer", password_hash=hash_password("BoqPassw0rd!"), role="viewer")
        db.add(u)
        db.commit()
        s = create_user_session(db, u)
    finally:
        db.close()
    c = TestClient(app)
    assert c.get(f"/api/projects/{project}/boq.xlsx").status_code == 401
    c.cookies.set("session_id", s.id)
    r = c.get(f"/api/projects/{project}/boq.xlsx")  # quantities, no prices: viewers may export
    assert r.status_code == 200 and r.headers["content-disposition"].endswith('_BOQ.xlsx"')
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Summary", "BOQ by type", "By building & level", "Elements", "How measured"]
    head = [c.value for c in wb["BOQ by type"][1]]
    assert head[:7] == ["Item", "Section", "Type (Family: Type)", "IFC class", "Unit", "Main quantity", "Count"]
    items = [row for row in wb["BOQ by type"].iter_rows(min_row=2, values_only=True)]
    assert any(str(x[0]).startswith("07.") for x in items), "walls get item numbers in section 07"
    assert any(str(x[2]).startswith("Subtotal Walls") for x in items)
    assert not any("cost" in str(v).lower() or "aed" in str(v).lower() for row in wb["BOQ by type"].iter_rows(values_only=True) for v in row)
    n_el = wb["Elements"].max_row - 1
    summ = c.get(f"/api/projects/{project}/boq").json()
    assert n_el == summ["elements"]
    # one building only, and without the element list
    b = summ["buildings"][0]
    r2 = c.get(f"/api/projects/{project}/boq.xlsx", params={"building": b, "elements": "false"})
    wb2 = openpyxl.load_workbook(io.BytesIO(r2.content))
    assert "Elements" not in wb2.sheetnames
    assert all(row[0] == b for row in wb2["By building & level"].iter_rows(min_row=2, values_only=True))


def test_an_element_with_some_quantities_but_not_its_main_one_is_measured_for_that_one(project):
    """2026-11-09, P2001: slabs with only Qto NetVolume had no area (stair landings and roofs exported as slabs)."""
    from app.cost import _QCACHE, element_quantities

    db = get_session_factory()()
    try:
        slabs = (db.query(Element).join(ModelFile, ModelFile.id == Element.model_id)
                 .filter(ModelFile.project_id == project, Element.ifc_type == "IfcSlab").limit(2).all())
        assert len(slabs) == 2
        a, b = slabs
        db.add(PropertyRecord(model_id=a.model_id, global_id=a.global_id, pset="Qto_SlabBaseQuantities", name="NetVolume", value_num=41.5))
        db.add(PropertyRecord(model_id=b.model_id, global_id=b.global_id, pset="Qto_SlabBaseQuantities", name="GrossArea", value_num=150.0))
        db.add(PropertyRecord(model_id=b.model_id, global_id=b.global_id, pset="Qto_SlabBaseQuantities", name="GrossVolume", value_num=45.0))
        db.commit()
        _QCACHE.clear()
        q = {(e["model_id"], e["global_id"]): e for e in element_quantities(db, project)}
        ea, eb = q[(a.model_id, a.global_id)], q[(b.model_id, b.global_id)]
        assert ea["volume"] == 41.5, "the model's own volume is kept"
        assert ea["area"] == pytest.approx(140.0, rel=0.02), "area measured from the geometry (14 x 10 m slab)"
        assert ea["source"] == "model+geometry"
        assert eb["area"] == 150.0 and eb["volume"] == 45.0 and eb["source"] == "model", "IFC gross quantities are read"
    finally:
        db.close()


def test_elements_for_the_3d_view(project):
    db = get_session_factory()()
    try:
        s = summary(db, project)
        walls = next(x for x in s["sections"] if x["section"] == "Walls")
        wt = next(t for t in s["by_type"] if t["section_no"] == walls["section_no"])
    finally:
        db.close()
    import json as _json
    c = TestClient(app)
    groups = [{"key": "w", "section_no": walls["section_no"]}, {"key": "t", "section_no": wt["section_no"], "type": wt["type"]}]
    r = c.get(f"/api/projects/{project}/boq/elements", params={"groups": _json.dumps(groups)}).json()
    g = {x["key"]: x for x in r["groups"]}
    assert g["w"]["count"] == walls["count"] and sum(len(v) for v in g["w"]["models"].values()) == walls["count"]
    assert g["t"]["count"] == wt["count"] <= walls["count"]
    assert all(len(gid) == 22 for v in g["w"]["models"].values() for gid in v)
    assert c.get(f"/api/projects/{project}/boq/elements", params={"groups": "nope"}).status_code == 400
    assert c.get(f"/api/projects/{project}/boq/elements", params={"groups": "[]"}).status_code == 400


def test_same_type_and_same_class(project):
    db = get_session_factory()()
    try:
        m = db.query(ModelFile).filter(ModelFile.project_id == project).order_by(ModelFile.id).first()
        walls = db.query(Element).filter(Element.model_id == m.id, Element.ifc_type == "IfcWall").order_by(Element.id).limit(3).all()
        a, b, c = walls
        for w in (a, b):
            db.add(PropertyRecord(model_id=m.id, global_id=w.global_id, pset="Other", name="Family and Type", value_text="Basic Wall: 250mm RC"))
        db.commit()
        n_walls = db.query(Element).join(ModelFile, ModelFile.id == Element.model_id).filter(
            ModelFile.project_id == project, Element.ifc_type == "IfcWall").count()
        slab = db.query(Element).filter(Element.model_id == m.id, Element.ifc_type == "IfcSlab").first()
        other = Project(name="Other")
        db.add(other)
        db.commit()
        other_id = other.id
        mid, ga, gb, gs = m.id, a.global_id, b.global_id, slab.global_id
    finally:
        db.close()
    c_ = TestClient(app)
    r = c_.get(f"/api/projects/{project}/same-type", params={"model_id": mid, "global_id": ga}).json()
    assert r["label"] == "Basic Wall: 250mm RC" and r["count"] == 2 and r["how"] == "Revit Family and Type"
    assert sorted(r["models"][str(mid)]) == sorted([ga, gb])
    r2 = c_.get(f"/api/projects/{project}/same-type", params={"model_id": mid, "global_id": ga, "scope": "class"}).json()
    assert r2["count"] == n_walls and r2["label"] == "IfcWall"
    r3 = c_.get(f"/api/projects/{project}/same-type", params={"model_id": mid, "global_id": gs}).json()
    assert r3["count"] >= 1 and r3["how"] == "same IFC class and name"
    assert c_.get(f"/api/projects/{other_id}/same-type", params={"model_id": mid, "global_id": ga}).status_code == 404
    assert c_.get(f"/api/projects/{project}/same-type", params={"model_id": mid, "global_id": "nope"}).status_code == 404


def test_same_type_from_revit_names_without_the_property():
    """'Family:Type:12345' names: every element named 'Family:Type:<any id>' of the same class."""
    from app.boq import _ID_TAIL
    assert _ID_TAIL.sub("", "Basic Wall:200mm Block:123456") == "Basic Wall:200mm Block"

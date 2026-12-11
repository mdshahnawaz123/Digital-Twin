"""Revit-style schedules: categories, fields, filter, sort, itemize or group, totals, Excel, saved schedules, roles."""
import io
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.main import app
from app.models import Element, ModelFile, Project, PropertyRecord, User
from app.sample_generator import generate_all_samples
from app.worker import process_model_job

SEP = "\u001f"


@pytest.fixture
def project(tmp_path):
    samples = generate_all_samples(tmp_path / "samples")
    db = get_session_factory()()
    try:
        p = Project(name="Schedule project")
        db.add(p)
        db.commit()
        for k in ("A", "B"):
            fp = Path(samples[k]["filepath"])
            m = ModelFile(project_id=p.id, name=k, filename=fp.name, ifc_path=str(fp.resolve()), sha256=f"sch_{k}", status="uploaded")
            db.add(m)
            db.commit()
            process_model_job(m.id, db)
        # Revit-style parameters on the walls of model A: Category, Family and Type, Fire Rating, Cost
        m = db.query(ModelFile).filter(ModelFile.project_id == p.id).order_by(ModelFile.id).first()
        walls = db.query(Element).filter(Element.model_id == m.id, Element.ifc_type == "IfcWall").order_by(Element.id).all()
        for i, w in enumerate(walls):
            ft = "Basic Wall: 200mm Block" if i % 2 == 0 else "Basic Wall: 250mm RC"
            for ps, n, vt, vn in (("Other", "Category", "Walls", None), ("Other", "Family and Type", ft, None),
                                  ("Identity Data", "Fire Rating", "60 MIN" if i % 3 == 0 else "", None),
                                  ("Identity Data", "Cost", None, 100.0 + i)):
                db.add(PropertyRecord(model_id=m.id, global_id=w.global_id, pset=ps, name=n, value_text=vt, value_num=vn))
        db.commit()
        return {"id": p.id, "walls": len(walls)}
    finally:
        db.close()


def _viewer(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        u = User(username="sch_viewer", password_hash=hash_password("SchPassw0rd!"), role="viewer")
        db.add(u)
        db.commit()
        s = create_user_session(db, u)
        c = TestClient(app)
        c.cookies.set("session_id", s.id)
        return c, {"X-CSRF-Token": s.csrf_token}
    finally:
        db.close()


def test_categories_and_fields(project):
    c = TestClient(app)
    cats = {x["key"]: x for x in c.get(f"/api/projects/{project['id']}/schedules/categories").json()}
    assert cats["rvt:Walls"]["count"] == project["walls"] and cats["rvt:Walls"]["source"] == "Revit category"
    assert "ifc:IfcSlab" in cats and "ifc:IfcWall" in cats  # model B walls have no Revit category
    f = {x["id"]: x for x in c.get(f"/api/projects/{project['id']}/schedules/fields", params={"category": "rvt:Walls"}).json()}
    assert {"b:count", "b:family_type", "b:level", "q:area"} <= set(f)
    assert f[f"p:Identity Data{SEP}Fire Rating"]["group"] == "Identity Data"
    assert f[f"p:Identity Data{SEP}Cost"]["numeric"] is True


def test_grouped_by_type_with_count_and_totals_like_revit(project):
    c = TestClient(app)
    spec = {"category": "rvt:Walls", "fields": ["b:family_type", "b:count", "q:area"], "sort": [{"field": "b:family_type"}], "itemize": False}
    r = c.post(f"/api/projects/{project['id']}/schedules/run", json={"spec": spec}).json()
    assert r["row_count"] == 2 and r["elements"] == project["walls"]
    assert [row["cells"][0] for row in r["rows"]] == ["Basic Wall: 200mm Block", "Basic Wall: 250mm RC"]
    assert sum(row["cells"][1] for row in r["rows"]) == project["walls"] == r["totals"][1]
    assert r["totals"][2] == pytest.approx(sum(row["cells"][2] for row in r["rows"]))
    # filter: only fire-rated, itemized, sorted by cost descending
    spec2 = {"category": "rvt:Walls", "fields": ["b:guid", "b:family_type", f"p:Identity Data{SEP}Cost"],
             "filters": [{"field": f"p:Identity Data{SEP}Fire Rating", "op": "equals", "value": "60 min"}],
             "sort": [{"field": f"p:Identity Data{SEP}Cost", "desc": True}]}
    r2 = c.post(f"/api/projects/{project['id']}/schedules/run", json={"spec": spec2}).json()
    costs = [row["cells"][2] for row in r2["rows"]]
    assert r2["elements"] == (project["walls"] + 2) // 3 and costs == sorted(costs, reverse=True)
    # a row's elements for the 3D view
    items = c.post(f"/api/projects/{project['id']}/schedules/run", json={"spec": spec, "row": 0}).json()["models"]
    assert sum(len(v) for v in items.values()) == r["rows"][0]["cells"][1]
    # <varies> for text that differs within a group
    spec3 = {"category": "rvt:Walls", "fields": ["b:family_type", "b:guid"], "sort": [{"field": "b:family_type"}], "itemize": False}
    r3 = c.post(f"/api/projects/{project['id']}/schedules/run", json={"spec": spec3}).json()
    assert r3["rows"][0]["cells"][1] == "<varies>"


def test_excel_and_saved_schedules(project):
    c = TestClient(app)
    spec = {"category": "rvt:Walls", "fields": ["b:family_type", "b:count", "q:area"], "sort": [{"field": "b:family_type"}],
            "itemize": False, "totals": True}
    x = c.post(f"/api/projects/{project['id']}/schedules/export.xlsx", json={"spec": spec, "name": "WV_Wall Schedule"})
    assert x.status_code == 200
    ws = openpyxl.load_workbook(io.BytesIO(x.content)).active
    assert ws["A1"].value == "<WV_Wall Schedule>" and [ws.cell(4, j).value for j in (1, 2, 3)] == ["Family and Type", "Count", "Area (m²)"]
    last = [ws.cell(ws.max_row, j).value for j in (1, 2)]
    assert last == ["Grand total", project["walls"]]
    s = c.post(f"/api/projects/{project['id']}/schedules", json={"name": "WV_Wall Schedule", "spec": spec}).json()
    assert [x["name"] for x in c.get(f"/api/projects/{project['id']}/schedules").json()] == ["WV_Wall Schedule"]
    c.post(f"/api/projects/{project['id']}/schedules", json={"name": "wv_wall schedule", "spec": spec})  # same name: replaced
    assert len(c.get(f"/api/projects/{project['id']}/schedules").json()) == 1
    assert c.delete(f"/api/projects/{project['id']}/schedules/{s['id']}").status_code == 200
    assert c.get(f"/api/projects/{project['id']}/schedules").json() == []
    assert c.post(f"/api/projects/{project['id']}/schedules/run", json={"spec": {"category": "rvt:Walls", "fields": ["x:bad"]}}).status_code == 400


def test_viewers_do_not_get_cost_fields(project, monkeypatch):
    c, h = _viewer(monkeypatch)
    f = {x["id"] for x in c.get(f"/api/projects/{project['id']}/schedules/fields", params={"category": "rvt:Walls"}, headers=h).json()}
    assert f"p:Identity Data{SEP}Cost" not in f and f"p:Identity Data{SEP}Fire Rating" in f
    bad = {"category": "rvt:Walls", "fields": [f"p:Identity Data{SEP}Cost"]}
    assert c.post(f"/api/projects/{project['id']}/schedules/run", json={"spec": bad}, headers=h).status_code == 400
    ok = {"category": "rvt:Walls", "fields": ["b:family_type", "b:count"], "itemize": False}
    assert c.post(f"/api/projects/{project['id']}/schedules/run", json={"spec": ok}, headers=h).status_code == 200
    assert c.post(f"/api/projects/{project['id']}/schedules", json={"name": "x", "spec": ok}, headers=h).status_code == 403

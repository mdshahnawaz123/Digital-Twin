"""C3: 5D cost - quantities (model properties or IFC geometry), rate matching, totals, cash flow, roles."""
import io
from datetime import date, timedelta
from pathlib import Path

import openpyxl
import pytest

from app.database import get_session_factory
from app.models import ModelFile, Project
from app.sample_generator import generate_all_samples
from app.worker import process_model_job


@pytest.fixture
def project(tmp_path):
    samples = generate_all_samples(tmp_path / "samples")
    db = get_session_factory()()
    try:
        p = Project(name="C3 project")
        db.add(p)
        db.commit()
        for k in ("A", "B"):
            fp = Path(samples[k]["filepath"])
            m = ModelFile(project_id=p.id, name=k, filename=fp.name, ifc_path=str(fp.resolve()), sha256=f"c3_{k}", status="uploaded")
            db.add(m)
            db.commit()
            process_model_job(m.id, db)
        return p.id
    finally:
        db.close()


def _csv(rows):
    return ("Code,Description,Category,Type filter,Building,Level,Measure,Rate\n" +
            "\n".join(",".join(str(v) for v in r) for r in rows) + "\n").encode()


RATES = [
    ["W1", "Blockwork walls", "Walls", "", "", "", "m2", 100],
    ["W2", "North facade walls", "Walls", "North Wall", "", "", "m2", 250],
    ["S1", "Concrete slabs", "Structure", "", "", "", "m3", 1000],
]


def test_quantities_from_geometry_when_the_model_has_none(project):
    from app.cost import element_quantities

    db = get_session_factory()()
    try:
        q = element_quantities(db, project)
        a_walls = [e for e in q if e["series"] == "sample_building_a" and e["ifc_type"] == "IfcWall" and "South Wall" in e["name"]]
        assert a_walls and all(e["source"] == "geometry" for e in a_walls)
        w = a_walls[0]  # 14 m long, 3.2 m high, 0.25 m thick
        assert w["length"] == pytest.approx(14.0, abs=0.05)
        assert w["area"] == pytest.approx(14.0 * 3.2, rel=0.02)
        assert w["volume"] == pytest.approx(14.0 * 3.2 * 0.25, rel=0.02)
        s = next(e for e in q if e["series"] == "sample_building_a" and e["ifc_type"] == "IfcSlab")  # 14 x 10 x 0.3
        assert s["area"] == pytest.approx(140.0, rel=0.02) and s["volume"] == pytest.approx(42.0, rel=0.02)
        assert all(e["count"] == 1 for e in q)
    finally:
        db.close()


def test_rates_most_specific_line_wins_and_totals_add_up(project):
    from app.cost import cost_summary, element_quantities, import_rates

    db = get_session_factory()()
    try:
        bad = RATES + [["X1", "bad", "Walls", "", "", "", "furlong", 5], ["", "no code", "", "", "", "", "nr", 1]]
        pv = import_rates(db, project, _csv(bad), "r.csv", "preview")
        assert pv["rows_error"] == 2 and pv["status"] == "preview"
        with pytest.raises(Exception, match="2 row"):
            import_rates(db, project, _csv(bad), "r.csv", "commit")
        res = import_rates(db, project, _csv(RATES), "r.csv", "commit")
        assert res["status"] == "committed"
        q = element_quantities(db, project)
        walls = [e for e in q if e["ifc_type"] in ("IfcWall", "IfcWallStandardCase")]
        north = [e for e in walls if "north wall" in e["name"].lower()]
        slabs = [e for e in q if e["ifc_type"] == "IfcSlab"]
        expected = sum(e["area"] * 250 for e in north) + sum(e["area"] * 100 for e in walls if e not in north) + \
            sum(e["volume"] * 1000 for e in slabs)
        s = cost_summary(db, project)
        lines = {l["code"]: l for l in s["lines"]}
        assert lines["W2"]["elements"] == len(north) > 0 and lines["W1"]["elements"] == len(walls) - len(north)
        assert s["total_cost"] == pytest.approx(expected, rel=1e-6)
        assert sum(b["cost"] for b in s["by_building"]) == pytest.approx(s["total_cost"], abs=0.05)
        assert sum(b["cost"] for b in s["by_level"]) == pytest.approx(s["total_cost"], abs=0.05)
        assert s["unpriced_elements"] == len(q) - len(walls) - len(slabs)  # spaces etc. have no line
        assert {b["building"] for b in s["by_building"]} == {"sample_building_a", "sample_building_b"}
    finally:
        db.close()


def test_cash_flow_spreads_cost_over_the_programme(project):
    from app.cost import cash_flow, cost_summary, import_rates
    from app.programme import import_programme, template_rows

    db = get_session_factory()()
    try:
        import_rates(db, project, _csv(RATES), "r.csv", "commit")
        with pytest.raises(Exception, match="programme"):
            cash_flow(db, project)
        d0 = date(2027, 1, 4)
        trs = template_rows(db, project)
        head = "Activity ID,Building,Level,Category,Planned Start,Planned Finish,Actual Start,Actual Finish,% Complete"
        lines = []
        for i, r in enumerate(trs):
            ps = d0 + timedelta(days=10 * i)
            pf = ps + timedelta(days=30)
            done = i < len(trs) // 2
            lines.append(",".join(str(x) for x in [r["activity_id"], r["building"], r["level"], r["category"], ps, pf,
                                                    ps + timedelta(days=5) if done else "", pf + timedelta(days=5) if done else "",
                                                    100 if done else ""]))
        dd = d0 + timedelta(days=10 * len(trs) // 2 + 20)
        import_programme(db, project, (head + "\n" + "\n".join(lines) + "\n").encode(), "p.csv", "commit", dd)
        cf = cash_flow(db, project)
        total = cost_summary(db, project)["total_cost"]
        assert cf["scheduled_cost"] + cf["unscheduled_cost"] == pytest.approx(total, abs=0.05)
        assert cf["unscheduled_cost"] == pytest.approx(0, abs=0.01)  # the template covers every element
        cum = [m["planned_cum"] for m in cf["months"]]
        assert cum == sorted(cum) and cum[-1] == pytest.approx(cf["scheduled_cost"], rel=1e-6)
        assert sum(m["planned"] for m in cf["months"]) == pytest.approx(cf["scheduled_cost"], rel=1e-6)
        earned = [m for m in cf["months"] if m["earned_cum"] is not None]
        assert earned and all(m["month"] <= dd.strftime("%Y-%m") for m in earned)
        assert 0 < cf["earned_to_date"] <= cf["planned_to_data_date"] + 0.01  # actual dates are 5 days late
    finally:
        db.close()


def test_api_editor_only_and_exports(project, monkeypatch):
    from fastapi.testclient import TestClient

    from app.auth import create_user_session, hash_password
    from app.main import app
    from app.models import User

    c = TestClient(app)
    t = c.get(f"/api/projects/{project}/cost/template")
    assert t.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(t.content))
    cats = [r[2] for r in wb["Rates"].iter_rows(min_row=2, values_only=True)]
    assert "Walls" in cats and "Structure" in cats
    assert c.get(f"/api/projects/{project}/cost").json() == {"imported": False}
    r = c.post(f"/api/projects/{project}/cost/rates/import", params={"mode": "commit"}, files={"file": ("r.csv", _csv(RATES), "text/csv")})
    assert r.status_code == 200, r.text
    g = c.get(f"/api/projects/{project}/cost").json()
    assert g["imported"] and g["total_cost"] > 0 and g["currency"] == "AED"
    x = c.get(f"/api/projects/{project}/cost/export.xlsx")
    assert x.status_code == 200 and "Lines" in openpyxl.load_workbook(io.BytesIO(x.content)).sheetnames
    assert c.get(f"/api/projects/{project}/cost/cashflow").status_code == 400  # no programme yet: clear message

    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        u = User(username="c3_viewer", password_hash=hash_password("Passw0rd!x"), role="viewer")
        db.add(u)
        db.commit()
        sess = create_user_session(db, u)
    finally:
        db.close()
    v = TestClient(app)
    v.cookies.set("session_id", sess.id)
    for path in ("cost", "cost/cashflow", "cost/export.xlsx", "cost/template"):
        assert v.get(f"/api/projects/{project}/{path}").status_code == 403, path


def test_revit_lengths_in_millimetres_are_converted(project):
    """Revit writes Dimensions.Length in the project unit (mm) next to m² / m³ areas and volumes: detected per model."""
    from app.cost import element_quantities
    from app.models import Element, PropertyRecord

    db = get_session_factory()()
    try:
        m = db.query(ModelFile).filter(ModelFile.project_id == project).first()
        walls = db.query(Element).filter(Element.model_id == m.id, Element.ifc_type == "IfcWall").all()
        for i, w in enumerate(walls):
            db.add(PropertyRecord(model_id=m.id, global_id=w.global_id, pset="Dimensions", name="Length", value_num=6750.0 + i))
            db.add(PropertyRecord(model_id=m.id, global_id=w.global_id, pset="Dimensions", name="Area", value_num=22.0))
        db.commit()
        q = {e["global_id"]: e for e in element_quantities(db, project)}
        w = q[walls[0].global_id]
        assert w["length"] == pytest.approx(6.75) and w["area"] == 22.0 and w["source"] != "geometry"
    finally:
        db.close()

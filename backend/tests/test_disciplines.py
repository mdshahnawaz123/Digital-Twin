"""Discipline from the file name (ISO 19650 role codes), in the model list and as a built-in schedule / board field."""
from fastapi.testclient import TestClient

from app.disciplines import ORDER, discipline_code, discipline_of
from app.main import app
from tests.test_schedules import project  # noqa: F401  (fixture)


def test_codes_from_iso19650_style_names():
    cases = {"P1001-MDL-ABC0001-AR-0000101.ifc": "Architecture", "P1001-MDL-2VA2954-ST-0000101.ifc": "Structure",
             "P1001-MDL-2VA2954-ME-0000101.ifc": "Mechanical", "P1001-MDL-2VA2954-EL-0000101.ifc": "Electrical",
             "P1001-MDL-2VA2954-PL-0000101.ifc": "Plumbing & drainage", "P1001-MDL-2VA2954-FP-0000101.ifc": "Fire protection",
             "P1001-MDL-2VA2954-ID-0000101.ifc": "Interiors", "P1001-MDL-2VA2954-IT-0000101.ifc": "ICT & security",
             "P1001-MDL-2VA2954-LI-0000101.ifc": "Lighting", "P1001-MDL-2VA2953-VT-0000001.ifc": "Vertical transport",
             "P5001-MDL-2DR0229-FC-0008001.ifc": "Facade", "P5001-MDL-2DR0229-BM-1001001.nwd": "Federated",
             "PRJ-ORG-ZZ-01-M3-S-0001.ifc": "Structure",        # single-letter role (BS 1192 / ISO 19650)
             "Tower_Structural_Model.ifc": "Structure", "sample_building_a.ifc": "Other", "model.ifc": "Other"}
    for name, want in cases.items():
        assert discipline_of(name) == want, name
    assert discipline_code("P1001-MDL-ABC0001-AR-0000101.ifc") == "AR"
    assert all(discipline_of(n) in ORDER for n in cases)


def test_discipline_in_model_list_and_schedules(project):  # noqa: F811
    c = TestClient(app)
    pid = project["id"]
    models = c.get(f"/api/projects/{pid}/models").json()
    assert models and all("discipline" in m for m in models)
    fields = c.get(f"/api/projects/{pid}/schedules/fields", params={"category": "ifc:IfcWall"}).json()
    assert any(f["id"] == "b:discipline" for f in fields)
    r = c.post(f"/api/projects/{pid}/boards/chart", json={"card": {"kind": "bar", "category": "ifc:IfcWall", "group_by": "b:discipline"}}).json()
    assert sum(g["measure"] for g in r["groups"]) == r["total"] > 0 and {g["value"] for g in r["groups"]} <= set(ORDER)

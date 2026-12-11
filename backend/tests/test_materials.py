"""Material quantities read from the IFC (layer sets, single materials, constituents) and quantity changes between two
model versions (2026-11-10)."""
import io
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import materials as mats
from app.database import get_session_factory
from app.main import app
from app.models import ModelFile, Project
from app.sample_generator import generate_all_samples
from app.worker import process_model_job


def _with_materials(src: str, dst: Path) -> Path:
    f = ifcopenshell.open(src)
    run = ifcopenshell.api.run
    plaster, block, concrete = (run("material.add_material", f, name=n) for n in ("Plaster", "Block", "Concrete"))
    ls = run("material.add_material_set", f, name="Block 230", set_type="IfcMaterialLayerSet")
    for mat, t in ((plaster, 0.015), (block, 0.2), (plaster, 0.015)):
        run("material.add_layer", f, layer_set=ls, material=mat).LayerThickness = t
    walls = f.by_type("IfcWall")
    run("material.assign_material", f, products=walls[:-1], type="IfcMaterialLayerSet", material=ls)
    cs = run("material.add_material_set", f, name="Mixed", set_type="IfcMaterialConstituentSet")
    for mat in (block, concrete):
        run("material.add_constituent", f, constituent_set=cs, material=mat)
    run("material.assign_material", f, products=walls[-1:], type="IfcMaterialConstituentSet", material=cs)
    run("material.assign_material", f, products=f.by_type("IfcSlab"), type="IfcMaterial", material=concrete)
    f.write(str(dst))
    return dst


@pytest.fixture
def project(tmp_path):
    samples = generate_all_samples(tmp_path / "samples")
    a_mat = _with_materials(samples["A"]["filepath"], tmp_path / "a_materials.ifc")
    db = get_session_factory()()
    try:
        p = Project(name="Materials project")
        db.add(p)
        db.commit()
        ids = {}
        for k, fp, ver in (("A", Path(samples["A"]["filepath"]), 1), ("A", a_mat, 2), ("B", Path(samples["B"]["filepath"]), 1)):
            m = ModelFile(project_id=p.id, name=k, filename=fp.name, ifc_path=str(fp.resolve()), sha256=f"mat_{k}_{ver}",
                          status="uploaded", version=ver, is_latest=(ver == 2 or k == "B"))
            db.add(m)
            db.commit()
            process_model_job(m.id, db)
            ids[(k, ver)] = m.id
        db.query(ModelFile).filter(ModelFile.id == ids[("A", 1)]).update({ModelFile.is_latest: False})
        db.commit()
        return {"id": p.id, "ids": ids}
    finally:
        db.close()


def test_layer_volumes_single_materials_and_unshared_constituents(project):
    db = get_session_factory()()
    try:
        st = mats.prepare(db, project["id"], background=False)
        assert st["ready"] == st["models"] == 2
        s = mats.summary(db, project["id"])
        from app.cost import element_quantities
        q = element_quantities(db, project["id"])
        a_walls = [e for e in q if e["ifc_type"] == "IfcWall" and e["model_id"] == project["ids"][("A", 2)]]
        layered_area = sum(e["area"] for e in sorted(a_walls, key=lambda e: e["global_id"])) - 0  # all but one wall are layered
    finally:
        db.close()
    by = {m["material"]: m for m in s["materials"]}
    assert "Block" in by and "Plaster" in by and "Concrete" in by and "Block + Concrete (no share given)" in by
    assert by["Plaster"]["volume"] == pytest.approx(by["Block"]["volume"] * 0.015 / 0.2 * 2, rel=1e-6), "two 15 mm plaster layers"
    assert by["Block"]["elements"] == len(a_walls) - 1
    assert by["Block + Concrete (no share given)"]["elements"] == 1
    asm = next(a for a in s["assemblies"] if a["section"] == "Walls")
    assert asm["total_mm"] == 230.0 and [x[1] for x in asm["layers"]] == [15.0, 200.0, 15.0]
    assert "(no material)" in by and layered_area > 0  # model B has no materials


def test_api_status_elements_excel(project):
    c = TestClient(app)
    pid = project["id"]
    assert c.post(f"/api/projects/{pid}/materials/prepare").status_code == 200
    import time
    for _ in range(100):
        if not c.get(f"/api/projects/{pid}/materials/status").json()["running"]:
            break
        time.sleep(0.1)
    st = c.get(f"/api/projects/{pid}/materials/status").json()
    assert st["ready"] == 2 and st["error"] is None
    s = c.get(f"/api/projects/{pid}/materials").json()
    blk = next(m for m in s["materials"] if m["material"] == "Block")
    els = c.get(f"/api/projects/{pid}/materials/elements", params={"material": "Block"}).json()["models"]
    assert sum(len(v) for v in els.values()) == blk["elements"]
    wb = openpyxl.load_workbook(io.BytesIO(c.get(f"/api/projects/{pid}/materials.xlsx").content))
    assert wb.sheetnames == ["Materials", "Assemblies"]
    assert any(r[0] == "Block" for r in wb["Materials"].iter_rows(min_row=5, values_only=True))
    assert any("Plaster 15 | Block 200 | Plaster 15" in str(r[5]) for r in wb["Assemblies"].iter_rows(min_row=2, values_only=True))


def test_quantity_changes_between_versions(project):
    c = TestClient(app)
    pid, ids = project["id"], project["ids"]
    v = {x["name"]: x for x in c.get(f"/api/projects/{pid}/boq/versions").json()}
    assert [x["version"] for x in v["A"]["versions"]] == [2, 1]
    same = c.get(f"/api/projects/{pid}/boq/changes", params={"base_model_id": ids[("A", 1)], "target_model_id": ids[("A", 2)]}).json()
    assert same["summary"]["added"] == same["summary"]["removed"] == 0, "materials only: no quantity change"
    diff = c.get(f"/api/projects/{pid}/boq/changes", params={"base_model_id": ids[("A", 1)], "target_model_id": ids[("B", 1)]}).json()
    assert diff["summary"]["added"] + diff["summary"]["removed"] + diff["summary"]["changed"] > 0
    w = [r for r in diff["rows"] if r["section"] == "Walls"]
    assert all(r["count_change"] == r["count_after"] - r["count_before"] for r in w)
    assert c.get(f"/api/projects/{pid}/boq/changes", params={"base_model_id": 999999, "target_model_id": ids[("A", 2)]}).status_code == 404

"""Q2: project search endpoint and IFC unit detection."""
import time

from fastapi.testclient import TestClient

from app.database import get_session_factory
from app.main import app
from app.models import ModelFile, Project, SpatialStructure
from app.search import clear_search_cache
from app.units import scan_units

client = TestClient(app)


def _seed(n_spaces_per_storey: int = 2, storeys: int = 2, buildings=("Tower 5", "Tower 6")) -> int:
    db = get_session_factory()()
    try:
        p = Project(name="Search project")
        db.add(p)
        db.commit()
        for bi, bname in enumerate(buildings):
            m = ModelFile(project_id=p.id, name=bname, filename=f"P2001-MDL-{6115 + bi}-AR-0000001.ifc", ifc_path="x",
                          sha256=f"s{bi}", status="ready")
            db.add(m)
            db.commit()
            rows = [SpatialStructure(model_id=m.id, global_id=f"B{bi}", kind="building", name=bname)]
            for s in range(storeys):
                sg = f"S{bi}_{s}"
                rows.append(SpatialStructure(model_id=m.id, global_id=sg, kind="storey", name=f"TOWER {bi + 5} - {s + 1}st-FFL", parent_global_id=f"B{bi}"))
                for u in range(n_spaces_per_storey):
                    rows.append(SpatialStructure(model_id=m.id, global_id=f"U{bi}_{s}_{u}", kind="space",
                                                 name=f"{bi + 5}-{s + 1}{u:02d}", long_name="BALCONY" if u % 2 else "LIVING",
                                                 parent_global_id=sg))
            db.add_all(rows)
            db.commit()
        clear_search_cache()
        return p.id
    finally:
        db.close()


def test_search_space_by_number_with_context():
    pid = _seed()
    r = client.get(f"/api/projects/{pid}/search", params={"q": "5-201"})
    assert r.status_code == 200
    data = r.json()
    first = data["results"][0]
    assert first["kind"] == "space" and first["name"] == "5-201"
    assert first["storey_global_id"] == "S0_1"
    assert first["storey_name"] == "TOWER 5 - 2st-FFL"
    assert first["building_name"] == "Tower 5"
    assert "Tower 5" in first["context"] and "TOWER 5 - 2st-FFL" in first["context"]


def test_search_ranks_exact_then_prefix_and_groups_kinds():
    pid = _seed()
    data = client.get(f"/api/projects/{pid}/search", params={"q": "6-1"}).json()
    names = [x["name"] for x in data["results"] if x["kind"] == "space"]
    assert names[:2] == ["6-100", "6-101"]
    # long name search and storey / model search
    assert data["totals"]["space"] == 2
    assert client.get(f"/api/projects/{pid}/search", params={"q": "balcony"}).json()["totals"]["space"] == 4
    st = client.get(f"/api/projects/{pid}/search", params={"q": "tower 6 - 1st"}).json()
    assert [x["kind"] for x in st["results"]] == ["storey"]
    md = client.get(f"/api/projects/{pid}/search", params={"q": "6116"}).json()
    assert md["results"][0]["kind"] == "model"


def test_search_empty_query_and_unknown_project():
    pid = _seed()
    assert client.get(f"/api/projects/{pid}/search", params={"q": ""}).json()["results"] == []
    assert client.get("/api/projects/99999/search", params={"q": "x"}).status_code == 404


def test_search_is_fast_at_p2001_scale():
    # ~5,000 spaces + 300 storeys over 2 models, similar to the P2001 project
    pid = _seed(n_spaces_per_storey=17, storeys=150)
    client.get(f"/api/projects/{pid}/search", params={"q": "warm"})  # builds the index
    t0 = time.perf_counter()
    for q in ("5-1201", "balcony", "TOWER 6", "6116"):
        assert client.get(f"/api/projects/{pid}/search", params={"q": q}).status_code == 200
    per_query_ms = (time.perf_counter() - t0) * 1000 / 4
    assert per_query_ms < 300, per_query_ms


def test_search_index_refreshes_when_models_change():
    pid = _seed()
    assert client.get(f"/api/projects/{pid}/search", params={"q": "7-"}).json()["totals"]["space"] == 0
    db = get_session_factory()()
    try:
        m = ModelFile(project_id=pid, name="Tower 7", filename="t7.ifc", ifc_path="x", sha256="s7", status="ready")
        db.add(m)
        db.commit()
        db.add(SpatialStructure(model_id=m.id, global_id="U7", kind="space", name="7-101", parent_global_id=None))
        db.commit()
    finally:
        db.close()
    assert client.get(f"/api/projects/{pid}/search", params={"q": "7-"}).json()["totals"]["space"] == 1


def test_scan_units_detects_millimetres_metres_and_feet():
    mm = b"#5=IFCSIUNIT(*,.LENGTHUNIT.,.MILLI.,.METRE.);\n#6=IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.);"
    assert scan_units(mm) == (0.001, 1.0)
    m = b"#5=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);"
    assert scan_units(m) == (1.0, 1.0)
    ft = b"#9=IFCCONVERSIONBASEDUNIT(#8,.LENGTHUNIT.,'FOOT',#7);"
    assert scan_units(ft)[0] == 0.3048
    assert scan_units(b"no units here") == (1.0, 1.0)


def test_project_properties_are_cached_and_refresh_when_data_changes():
    from app.api.projects import clear_properties_cache
    from app.models import PropertyRecord

    db = get_session_factory()()
    try:
        p = Project(name="Props cache project")
        db.add(p)
        db.commit()
        m = ModelFile(project_id=p.id, name="M", filename="m.ifc", ifc_path="x", sha256="h1", status="ready")
        db.add(m)
        db.commit()
        db.add_all([PropertyRecord(model_id=m.id, global_id=f"G{i}", pset="Pset_A", name="Area", value_num=float(i)) for i in range(3)])
        db.commit()
        pid, mid = p.id, m.id
    finally:
        db.close()
    clear_properties_cache()
    first = client.get(f"/api/projects/{pid}/properties").json()
    assert [(x["pset"], x["name"], x["type"], x["element_count"]) for x in first] == [("Pset_A", "Area", "numeric", 3)]
    assert client.get(f"/api/projects/{pid}/properties").json() == first  # served from the cache

    db = get_session_factory()()
    try:
        db.add(PropertyRecord(model_id=mid, global_id="G9", pset="Pset_B", name="Label", value_text="x"))
        db.commit()
    finally:
        db.close()
    after = {(x["pset"], x["name"]) for x in client.get(f"/api/projects/{pid}/properties").json()}
    assert after == {("Pset_A", "Area"), ("Pset_B", "Label")}  # new property rows invalidate the cache

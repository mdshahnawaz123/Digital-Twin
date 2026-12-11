from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.database import get_session_factory
from app.models import Project, ModelFile, Element, PropertyRecord, LiveValue

client = TestClient(app)


@pytest.fixture
def sample_project_with_units():
    """Seed a project with Building A models, units, and property sets."""
    SessionFactory = get_session_factory()
    db = SessionFactory()

    project = Project(name="Masterplan Project Step 3")
    db.add(project)
    db.commit()

    model = ModelFile(
        project_id=project.id,
        name="Building A",
        filename="sample_building_a.ifc",
        ifc_path="/dummy/a.ifc",
        sha256="dummy_sha_a",
        status="ready",
    )
    db.add(model)
    db.commit()

    # 6 units: Level 1 (101, 102), Level 2 (201, 202), Level 3 (301, 302)
    units_data = [
        {"name": "Unit 101", "gid": "GUID_U101", "type": "1BR", "beds": 1, "area": 72.0},
        {"name": "Unit 102", "gid": "GUID_U102", "type": "2BR", "beds": 2, "area": 118.0},
        {"name": "Unit 201", "gid": "GUID_U201", "type": "3BR", "beds": 3, "area": 145.0},
        {"name": "Unit 202", "gid": "GUID_U202", "type": "2BR", "beds": 2, "area": 115.5},
        {"name": "Unit 301", "gid": "GUID_U301", "type": "Penthouse", "beds": 4, "area": 220.0},
        {"name": "Unit 302", "gid": "GUID_U302", "type": "1BR", "beds": 1, "area": 75.0},
    ]

    for idx, u in enumerate(units_data):
        el = Element(
            model_id=model.id,
            global_id=u["gid"],
            express_id=100 + idx,
            ifc_type="IfcSpace",
            name=u["name"],
            storey=f"Level {(idx // 2) + 1}",
            building="Building A",
        )
        db.add(el)

        # MP_Unit properties
        p_type = PropertyRecord(
            model_id=model.id,
            global_id=u["gid"],
            pset="MP_Unit",
            name="UnitType",
            value_text=u["type"],
        )
        p_beds = PropertyRecord(
            model_id=model.id,
            global_id=u["gid"],
            pset="MP_Unit",
            name="Bedrooms",
            value_num=float(u["beds"]),
        )
        p_area = PropertyRecord(
            model_id=model.id,
            global_id=u["gid"],
            pset="MP_Unit",
            name="SaleableArea",
            value_num=float(u["area"]),
        )
        db.add_all([p_type, p_beds, p_area])

    db.commit()
    yield {"project_id": project.id, "model_id": model.id}
    db.close()


def test_get_project_properties(sample_project_with_units):
    """GET /api/projects/{id}/properties returns distinct (pset, name, type, element_count)."""
    pid = sample_project_with_units["project_id"]
    res = client.get(f"/api/projects/{pid}/properties")
    assert res.status_code == 200
    data = res.json()

    props = {f"{p['pset']}.{p['name']}": p for p in data}
    assert "MP_Unit.Bedrooms" in props
    assert props["MP_Unit.Bedrooms"]["type"] == "numeric"
    assert props["MP_Unit.Bedrooms"]["element_count"] == 6

    assert "MP_Unit.SaleableArea" in props
    assert props["MP_Unit.SaleableArea"]["type"] == "numeric"
    assert props["MP_Unit.SaleableArea"]["element_count"] == 6

    assert "MP_Unit.UnitType" in props
    assert props["MP_Unit.UnitType"]["type"] == "text"
    assert props["MP_Unit.UnitType"]["element_count"] == 6


def test_get_project_property_values(sample_project_with_units):
    """GET /api/projects/{id}/property-values returns all values for given property."""
    pid = sample_project_with_units["project_id"]
    res = client.get(f"/api/projects/{pid}/property-values?pset=MP_Unit&name=Bedrooms")
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 6
    vals = {item["global_id"]: item["value"] for item in items}
    assert vals["GUID_U101"] == 1.0
    assert vals["GUID_U102"] == 2.0
    assert vals["GUID_U201"] == 3.0


def test_query_filter_bedrooms_equals_two(sample_project_with_units):
    """POST /api/projects/{id}/query with Bedrooms = 2 returns exactly the expected units."""
    pid = sample_project_with_units["project_id"]
    payload = {
        "match": "all",
        "conditions": [
            {"pset": "MP_Unit", "name": "Bedrooms", "op": "=", "value": 2}
        ],
        "ifc_class": "IfcSpace",
    }
    res = client.post(f"/api/projects/{pid}/query", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["count"] == 2
    names = {item["name"] for item in data["items"]}
    assert names == {"Unit 102", "Unit 202"}


def test_query_filter_saleable_area_greater_than_100(sample_project_with_units):
    """POST /api/projects/{id}/query with SaleableArea > 100."""
    pid = sample_project_with_units["project_id"]
    payload = {
        "match": "all",
        "conditions": [
            {"pset": "MP_Unit", "name": "SaleableArea", "op": ">", "value": 100}
        ],
    }
    res = client.post(f"/api/projects/{pid}/query", json=payload)
    assert res.status_code == 200
    data = res.json()
    # Units with area > 100: Unit 102 (118), 201 (145), 202 (115.5), 301 (220) = 4 units
    assert data["count"] == 4
    names = {item["name"] for item in data["items"]}
    assert names == {"Unit 102", "Unit 201", "Unit 202", "Unit 301"}


def test_query_filter_contains_unittype(sample_project_with_units):
    """POST /api/projects/{id}/query with contains on UnitType."""
    pid = sample_project_with_units["project_id"]
    payload = {
        "match": "all",
        "conditions": [
            {"pset": "MP_Unit", "name": "UnitType", "op": "contains", "value": "BR"}
        ],
    }
    res = client.post(f"/api/projects/{pid}/query", json=payload)
    assert res.status_code == 200
    data = res.json()
    # 1BR, 2BR, 3BR, 2BR, 1BR (all except Penthouse) -> 5 units
    assert data["count"] == 5
    names = {item["name"] for item in data["items"]}
    assert "Unit 301" not in names


def test_query_sql_injection_attempt(sample_project_with_units):
    """Injection attempt returns 0 results and every table still exists."""
    pid = sample_project_with_units["project_id"]
    injection_payload = {
        "match": "all",
        "conditions": [
            {"pset": "MP_Unit", "name": "Bedrooms'; DROP TABLE property;--", "op": "=", "value": 2}
        ],
    }
    res = client.post(f"/api/projects/{pid}/query", json=injection_payload)
    assert res.status_code == 200
    data = res.json()
    assert data["count"] == 0

    # Verify property table still exists and data is intact
    res_check = client.get(f"/api/projects/{pid}/properties")
    assert res_check.status_code == 200
    assert len(res_check.json()) >= 3


def test_query_unknown_operator_rejected_422(sample_project_with_units):
    """Unknown operator returns 422 Unprocessable Entity."""
    pid = sample_project_with_units["project_id"]
    invalid_payload = {
        "match": "all",
        "conditions": [
            {"pset": "MP_Unit", "name": "Bedrooms", "op": "LIKE_REGEX", "value": 2}
        ],
    }
    res = client.post(f"/api/projects/{pid}/query", json=invalid_payload)
    assert res.status_code == 422


def test_live_import_csv(sample_project_with_units):
    """Import sales_A.csv: 6 matched, 1 unmatched reported, duplicate reported, re-import replaces."""
    pid = sample_project_with_units["project_id"]
    mid = sample_project_with_units["model_id"]
    repo_root = Path(__file__).resolve().parents[2]
    csv_path = repo_root / "tests" / "fixtures" / "sales_A.csv"
    assert csv_path.exists()

    with open(csv_path, "rb") as f:
        res = client.post(
            f"/api/projects/{pid}/live-import",
            files={"file": ("sales_A.csv", f, "text/csv")},
            data={"key_col": "Unit", "key_type": "Space name", "source": "sales_A.csv"},
        )
    assert res.status_code == 200
    data = res.json()
    assert data["matched_count"] == 6  # 6 units matched
    assert data["unmatched_count"] == 1  # Unit 999
    assert data["duplicate_count"] == 1  # Unit 101
    assert data["unmatched_rows"][0]["key"] == "Unit 999"
    assert data["duplicate_keys"] == ["Unit 101"]

    # Check live properties appear under GET /api/projects/{id}/properties
    props_res = client.get(f"/api/projects/{pid}/properties")
    assert props_res.status_code == 200
    props_dict = {f"{p['pset']}.{p['name']}": p for p in props_res.json()}
    assert "Live.Status" in props_dict
    assert props_dict["Live.Status"]["type"] == "text"
    assert "Live.Price_AED" in props_dict
    assert props_dict["Live.Price_AED"]["type"] == "numeric"

    # Query with Live.Status = Sold
    sold_query = {
        "match": "all",
        "conditions": [
            {"pset": "Live", "name": "Status", "op": "=", "value": "Sold"}
        ],
    }
    q_res = client.post(f"/api/projects/{pid}/query", json=sold_query)
    assert q_res.status_code == 200
    q_data = q_res.json()
    # Unit 201 and Unit 301 are Sold
    assert q_data["count"] == 2
    assert {it["name"] for it in q_data["items"]} == {"Unit 201", "Unit 301"}

    # Verify element details endpoint includes live_data
    elem_res = client.get(f"/api/models/{mid}/elements/GUID_U201")
    assert elem_res.status_code == 200
    elem_data = elem_res.json()
    assert elem_data["live_data"]["Status"] == "Sold"
    assert elem_data["live_data"]["Price_AED"] == 1300000.0
    assert elem_data["live_data"]["_source"] == "sales_A.csv"
    assert "_updated_at" in elem_data["live_data"]

    # Re-importing replaces values
    with open(csv_path, "rb") as f:
        re_res = client.post(
            f"/api/projects/{pid}/live-import",
            files={"file": ("sales_A.csv", f, "text/csv")},
            data={"key_col": "Unit", "key_type": "Space name", "source": "sales_A.csv"},
        )
    assert re_res.status_code == 200

    # Ensure no duplicated entries created in live_value table
    SessionFactory = get_session_factory()
    db = SessionFactory()
    live_count = db.query(LiveValue).filter(LiveValue.project_id == pid).count()
    # 6 unique units * 2 fields (Status, Price_AED) = 12 live_value records
    assert live_count == 12
    db.close()


@pytest.fixture
def sample_project_with_models_a_and_b():
    """Seed a project with Building A and Building B with shared space names."""
    SessionFactory = get_session_factory()
    db = SessionFactory()

    project = Project(name="Dual Model Project")
    db.add(project)
    db.commit()

    model_a = ModelFile(
        project_id=project.id,
        name="Building A",
        filename="sample_building_a.ifc",
        ifc_path="/dummy/a.ifc",
        sha256="dummy_sha_a_dual",
        status="ready",
    )
    model_b = ModelFile(
        project_id=project.id,
        name="Building B",
        filename="sample_building_b.ifc",
        ifc_path="/dummy/b.ifc",
        sha256="dummy_sha_b_dual",
        status="ready",
    )
    db.add_all([model_a, model_b])
    db.commit()

    # Building A: 6 units (Unit 101, 102, 201, 202, 301, 302)
    a_units = [
        {"name": "Unit 101", "gid": "A_U101", "beds": 1},
        {"name": "Unit 102", "gid": "A_U102", "beds": 2},
        {"name": "Unit 201", "gid": "A_U201", "beds": 3},
        {"name": "Unit 202", "gid": "A_U202", "beds": 2},
        {"name": "Unit 301", "gid": "A_U301", "beds": 4},
        {"name": "Unit 302", "gid": "A_U302", "beds": 1},
    ]
    for idx, u in enumerate(a_units):
        el = Element(
            model_id=model_a.id,
            global_id=u["gid"],
            express_id=100 + idx,
            ifc_type="IfcSpace",
            name=u["name"],
            storey=f"Level {(idx // 2) + 1}",
            building="Building A",
        )
        db.add(el)
        p_beds = PropertyRecord(
            model_id=model_a.id,
            global_id=u["gid"],
            pset="MP_Unit",
            name="Bedrooms",
            value_num=float(u["beds"]),
        )
        db.add(p_beds)

    # Building B: 3 units with matching names (Unit 101, 201, 301)
    b_units = [
        {"name": "Unit 101", "gid": "B_U101", "beds": 1},
        {"name": "Unit 201", "gid": "B_U201", "beds": 1},
        {"name": "Unit 301", "gid": "B_U301", "beds": 1},
    ]
    for idx, u in enumerate(b_units):
        el = Element(
            model_id=model_b.id,
            global_id=u["gid"],
            express_id=200 + idx,
            ifc_type="IfcSpace",
            name=u["name"],
            storey=f"Level {idx + 1}",
            building="Building B",
        )
        db.add(el)
        p_beds = PropertyRecord(
            model_id=model_b.id,
            global_id=u["gid"],
            pset="MP_Unit",
            name="Bedrooms",
            value_num=float(u["beds"]),
        )
        db.add(p_beds)

    db.commit()
    yield {
        "project_id": project.id,
        "model_a_id": model_a.id,
        "model_b_id": model_b.id,
    }
    db.close()


def test_live_import_ambiguity_and_model_scoping(sample_project_with_models_a_and_b):
    """Test ambiguity without model_id vs unique matching with model_id=A."""
    pid = sample_project_with_models_a_and_b["project_id"]
    ma_id = sample_project_with_models_a_and_b["model_a_id"]
    mb_id = sample_project_with_models_a_and_b["model_b_id"]

    repo_root = Path(__file__).resolve().parents[2]
    csv_path = repo_root / "tests" / "fixtures" / "sales_A.csv"
    assert csv_path.exists()

    # Step 1: Without model_id -> Unit 101/201/301 reported ambiguous, Unit 102/202/302 matched
    with open(csv_path, "rb") as f:
        res = client.post(
            f"/api/projects/{pid}/live-import",
            files={"file": ("sales_A.csv", f, "text/csv")},
            data={"key_col": "Unit", "key_type": "Space name", "source": "sales_A.csv"},
        )
    assert res.status_code == 200
    data = res.json()
    assert data["ambiguous_count"] == 3
    ambiguous_keys = {r["key"] for r in data["ambiguous_rows"]}
    assert ambiguous_keys == {"Unit 101", "Unit 201", "Unit 301"}
    for amb_row in data["ambiguous_rows"]:
        assert "sample_building_a.ifc" in amb_row["candidate_models"]
        assert "sample_building_b.ifc" in amb_row["candidate_models"]

    assert data["matched_count"] == 3
    matched_keys = {r["key"] for r in data["matched_rows"]}
    assert matched_keys == {"Unit 102", "Unit 202", "Unit 302"}

    # Database check: ambiguous units (101, 201, 301) must NOT be written to live_value
    SessionFactory = get_session_factory()
    db = SessionFactory()
    live_vals = db.query(LiveValue).filter(LiveValue.project_id == pid).all()
    live_gids = {lv.global_id for lv in live_vals}
    assert "A_U101" not in live_gids
    assert "B_U101" not in live_gids
    assert "A_U201" not in live_gids
    assert "B_U201" not in live_gids
    assert "A_U301" not in live_gids
    assert "B_U301" not in live_gids
    # But matched units (102, 202, 302) are written
    assert "A_U102" in live_gids
    assert "A_U202" in live_gids
    assert "A_U302" in live_gids
    db.close()

    # Step 2: With model_id=A -> all 6 of A matched, B has zero live values
    with open(csv_path, "rb") as f:
        res_a = client.post(
            f"/api/projects/{pid}/live-import",
            files={"file": ("sales_A.csv", f, "text/csv")},
            data={"key_col": "Unit", "key_type": "Space name", "source": "sales_A.csv", "model_id": ma_id},
        )
    assert res_a.status_code == 200
    data_a = res_a.json()
    assert data_a["matched_count"] == 6
    assert data_a["ambiguous_count"] == 0
    assert {r["key"] for r in data_a["matched_rows"]} == {
        "Unit 101", "Unit 102", "Unit 201", "Unit 202", "Unit 301", "Unit 302"
    }

    # B has zero live values
    db = SessionFactory()
    b_live_count = db.query(LiveValue).filter(LiveValue.model_id == mb_id).count()
    assert b_live_count == 0

    # A has all 6 units with live values
    a_live_count = db.query(LiveValue).filter(LiveValue.model_id == ma_id).count()
    assert a_live_count == 12  # 6 units * 2 fields
    db.close()


def test_query_scoped_by_model_and_global_id():
    """Two models with an identical GlobalId where only one model has Bedrooms=2 -> exactly one result."""
    SessionFactory = get_session_factory()
    db = SessionFactory()

    project = Project(name="Shared GUID Project")
    db.add(project)
    db.commit()

    m1 = ModelFile(project_id=project.id, name="Model 1", filename="m1.ifc", ifc_path="/dummy/m1.ifc", sha256="sha_m1", status="ready")
    m2 = ModelFile(project_id=project.id, name="Model 2", filename="m2.ifc", ifc_path="/dummy/m2.ifc", sha256="sha_m2", status="ready")
    db.add_all([m1, m2])
    db.commit()

    shared_gid = "IDENTICAL_GLOBAL_ID_999"

    # Both models have an element with the exact same GlobalId
    el1 = Element(model_id=m1.id, global_id=shared_gid, express_id=1, ifc_type="IfcSpace", name="Space 1")
    el2 = Element(model_id=m2.id, global_id=shared_gid, express_id=2, ifc_type="IfcSpace", name="Space 2")
    db.add_all([el1, el2])

    # Model 1 has Bedrooms = 2
    p1 = PropertyRecord(model_id=m1.id, global_id=shared_gid, pset="MP_Unit", name="Bedrooms", value_num=2.0)
    # Model 2 has Bedrooms = 3
    p2 = PropertyRecord(model_id=m2.id, global_id=shared_gid, pset="MP_Unit", name="Bedrooms", value_num=3.0)
    db.add_all([p1, p2])
    db.commit()

    query_payload = {
        "match": "all",
        "conditions": [
            {"pset": "MP_Unit", "name": "Bedrooms", "op": "=", "value": 2}
        ],
    }
    res = client.post(f"/api/projects/{project.id}/query", json=query_payload)
    assert res.status_code == 200
    data = res.json()
    assert data["count"] == 1
    assert data["items"][0]["model_id"] == m1.id
    assert data["items"][0]["global_id"] == shared_gid
    assert data["items"][0]["name"] == "Space 1"

    db.close()

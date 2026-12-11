"""
Test suite for Phase 6: Space and Area Dashboard, unit handling, groupings, and Excel export.
"""

import io
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from openpyxl import load_workbook

from app.main import app
from app.database import get_db
from app.models import Base, Project, ModelFile, SpatialStructure, PropertyRecord, Element
from app.areas import _normalize_area, get_spaces_dashboard_data, export_spaces_excel


@pytest.fixture
def client_and_db(tmp_path):
    db_file = tmp_path / "test_p6.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    session = TestingSessionLocal()

    with TestClient(app) as c:
        yield c, session

    session.close()
    app.dependency_overrides.clear()


def test_area_normalization_and_unit_conversion():
    # Regular m² values
    assert _normalize_area(120.5) == 120.5
    assert _normalize_area("45.25") == 45.25

    # mm² values (> 50,000) converted to m²
    assert _normalize_area(120_500_000.0) == 120.5
    assert _normalize_area(60_000_000.0) == 60.0

    # Explicit mm² unit strings
    assert _normalize_area(75_000_000.0, unit="mm2") == 75.0
    assert _normalize_area(75_000_000.0, unit="SQUARE_MILLIMETRE") == 75.0

    # Zero or negative
    assert _normalize_area(0.0) == 0.0
    assert _normalize_area(-10.0) == 0.0

    # Invalid / None
    assert _normalize_area(None) is None
    assert _normalize_area("invalid_number") is None


def test_spaces_dashboard_with_fixtures(client_and_db):
    client, db_session = client_and_db
    # Create test project
    project = Project(name="Phase 6 Spaces Test Project")
    db_session.add(project)
    db_session.commit()

    # Create 2 test models
    m1 = ModelFile(
        project_id=project.id,
        name="Tower A",
        filename="TowerA.ifc",
        ifc_path="data/models/m1.ifc",
        sha256="p6_hash_1",
        status="ready",
    )
    m2 = ModelFile(
        project_id=project.id,
        name="Villa B",
        filename="VillaB.ifc",
        ifc_path="data/models/m2.ifc",
        sha256="p6_hash_2",
        status="ready",
    )
    db_session.add_all([m1, m2])
    db_session.commit()

    # Model 1 spatial nodes
    site1 = SpatialStructure(model_id=m1.id, global_id="site_1", kind="site", name="Site A")
    bldg1 = SpatialStructure(model_id=m1.id, global_id="bldg_1", kind="building", name="Tower A Building", parent_global_id="site_1")
    lvl1 = SpatialStructure(model_id=m1.id, global_id="lvl_1", kind="storey", name="Level 01", parent_global_id="bldg_1")
    lvl2 = SpatialStructure(model_id=m1.id, global_id="lvl_2", kind="storey", name="Level 02", parent_global_id="bldg_1")
    sp101 = SpatialStructure(model_id=m1.id, global_id="sp_101", kind="space", name="101", long_name="OFFICE SUITE", parent_global_id="lvl_1")
    sp102 = SpatialStructure(model_id=m1.id, global_id="sp_102", kind="space", name="102", long_name="RESEARCH LAB", parent_global_id="lvl_1")
    sp201 = SpatialStructure(model_id=m1.id, global_id="sp_201", kind="space", name="201", long_name="CONFERENCE RM", parent_global_id="lvl_2")

    # Model 2 spatial nodes
    bldg2 = SpatialStructure(model_id=m2.id, global_id="bldg_2", kind="building", name="Villa B Building")
    lvlg = SpatialStructure(model_id=m2.id, global_id="lvl_g", kind="storey", name="Ground Floor", parent_global_id="bldg_2")
    spg01 = SpatialStructure(model_id=m2.id, global_id="sp_g01", kind="space", name="G01", long_name="MASTER SUITE", parent_global_id="lvl_g")

    db_session.add_all([site1, bldg1, lvl1, lvl2, sp101, sp102, sp201, bldg2, lvlg, spg01])

    # Corresponding elements for express_id
    elem101 = Element(model_id=m1.id, global_id="sp_101", express_id=101, ifc_type="IfcSpace", name="101", storey="Level 01", building="Tower A Building")
    elem102 = Element(model_id=m1.id, global_id="sp_102", express_id=102, ifc_type="IfcSpace", name="102", storey="Level 01", building="Tower A Building")
    elem201 = Element(model_id=m1.id, global_id="sp_201", express_id=201, ifc_type="IfcSpace", name="201", storey="Level 02", building="Tower A Building")
    elemg01 = Element(model_id=m2.id, global_id="sp_g01", express_id=301, ifc_type="IfcSpace", name="G01", storey="Ground Floor", building="Villa B Building")
    db_session.add_all([elem101, elem102, elem201, elemg01])

    # Properties
    # Space 101: Qto_SpaceBaseQuantities.NetFloorArea = 45.0
    p1 = PropertyRecord(model_id=m1.id, global_id="sp_101", pset="Qto_SpaceBaseQuantities", name="NetFloorArea", value_num=45.0, value_text="45.0")
    p2 = PropertyRecord(model_id=m1.id, global_id="sp_101", pset="Identity Data", name="Department", value_text="Sales")
    p3 = PropertyRecord(model_id=m1.id, global_id="sp_101", pset="Other", name="Category", value_text="Commercial")

    # Space 102: Dimensions.Area in mm² = 60,000,000 -> 60.0 m²
    p4 = PropertyRecord(model_id=m1.id, global_id="sp_102", pset="Dimensions", name="Area", value_num=60_000_000.0, value_text="60000000.0")
    p5 = PropertyRecord(model_id=m1.id, global_id="sp_102", pset="Identity Data", name="Department", value_text="Engineering")
    p6 = PropertyRecord(model_id=m1.id, global_id="sp_102", pset="Other", name="Category", value_text="Laboratories")

    # Space 201: Pset_SpaceCommon.GrossFloorArea = 120.0
    p7 = PropertyRecord(model_id=m1.id, global_id="sp_201", pset="Pset_SpaceCommon", name="GrossFloorArea", value_num=120.0, value_text="120.0")
    p8 = PropertyRecord(model_id=m1.id, global_id="sp_201", pset="Identity Data", name="Department", value_text="Sales")

    # Space G01: MP_Unit.SaleableArea = 85.0
    p9 = PropertyRecord(model_id=m2.id, global_id="sp_g01", pset="MP_Unit", name="SaleableArea", value_num=85.0, value_text="85.0")
    p10 = PropertyRecord(model_id=m2.id, global_id="sp_g01", pset="MP_Unit", name="UnitType", value_text="Residential")
    p11 = PropertyRecord(model_id=m2.id, global_id="sp_g01", pset="Identity Data", name="Department", value_text="Residential")

    db_session.add_all([p1, p2, p3, p4, p5, p6, p7, p8, p9, p10, p11])
    db_session.commit()

    # Execute dashboard calculation
    res = get_spaces_dashboard_data(db_session, project.id)

    # 1. Assert summary metrics
    summary = res["summary"]
    assert summary["total_spaces"] == 4
    assert summary["spaces_with_area"] == 4
    assert summary["total_area_m2"] == 310.0  # 45 + 60 + 120 + 85
    assert summary["average_area_m2"] == 77.5
    assert summary["building_count"] == 2

    # Sources breakdown
    sources = summary["sources"]
    assert sources.get("Qto_SpaceBaseQuantities.NetFloorArea") == 1
    assert sources.get("Dimensions.Area") == 1
    assert sources.get("Pset_SpaceCommon.GrossFloorArea") == 1
    assert sources.get("MP_Unit.SaleableArea") == 1

    # 2. Assert Grouping by Building
    bldgs = {b["name"]: b for b in res["by_building"]}
    assert "Tower A Building" in bldgs
    assert bldgs["Tower A Building"]["count"] == 3
    assert bldgs["Tower A Building"]["total_area"] == 225.0
    assert "Villa B Building" in bldgs
    assert bldgs["Villa B Building"]["count"] == 1
    assert bldgs["Villa B Building"]["total_area"] == 85.0

    # 3. Assert Grouping by Department
    depts = {d["name"]: d for d in res["by_department"]}
    assert "Sales" in depts
    assert depts["Sales"]["count"] == 2
    assert depts["Sales"]["total_area"] == 165.0  # 45 + 120
    assert "Engineering" in depts
    assert depts["Engineering"]["total_area"] == 60.0
    assert "Residential" in depts
    assert depts["Residential"]["total_area"] == 85.0

    # 4. Assert Grouping by Category
    cats = {c["name"]: c for c in res["by_category"]}
    assert "Commercial" in cats
    assert "Laboratories" in cats
    assert "Residential" in cats


def test_spaces_dashboard_and_excel_api(client_and_db):
    test_client, db_session = client_and_db
    # Setup test project
    project = Project(name="Phase 6 API Test Project")
    db_session.add(project)
    db_session.commit()

    model = ModelFile(
        project_id=project.id,
        name="Office Model",
        filename="Office.ifc",
        ifc_path="data/models/off.ifc",
        sha256="p6_off_hash",
        status="ready",
    )
    db_session.add(model)
    db_session.commit()

    sp = SpatialStructure(model_id=model.id, global_id="sp_off_1", kind="space", name="Suite 101", long_name="Lobby")
    db_session.add(sp)
    pr = PropertyRecord(model_id=model.id, global_id="sp_off_1", pset="Qto_SpaceBaseQuantities", name="NetFloorArea", value_num=250.0)
    db_session.add(pr)
    db_session.commit()

    # 1. Test Dashboard Endpoint
    resp = test_client.get(f"/api/projects/{project.id}/spaces/dashboard")
    assert resp.status_code == 200
    data = resp.json()
    assert data["project_id"] == project.id
    assert data["summary"]["total_spaces"] == 1
    assert data["summary"]["total_area_m2"] == 250.0
    assert len(data["spaces"]) == 1
    assert data["spaces"][0]["source_used"] == "Qto_SpaceBaseQuantities.NetFloorArea"

    # 2. Test Nonexistent Project returns 404
    resp_404 = test_client.get("/api/projects/999999/spaces/dashboard")
    assert resp_404.status_code == 404

    # 3. Test Excel Export Endpoint
    excel_resp = test_client.get(f"/api/projects/{project.id}/spaces/export-excel")
    assert excel_resp.status_code == 200
    assert "spreadsheetml.sheet" in excel_resp.headers["content-type"]

    # Verify openpyxl can read the streamed workbook
    wb = load_workbook(io.BytesIO(excel_resp.content))
    assert "Space Inventory" in wb.sheetnames
    assert "Area Summary" in wb.sheetnames

    ws_inv = wb["Space Inventory"]
    assert ws_inv.max_row >= 2
    assert ws_inv.cell(row=2, column=4).value == "Suite 101"
    assert ws_inv.cell(row=2, column=8).value == 250.0

    ws_sum = wb["Area Summary"]
    assert ws_sum.cell(row=1, column=1).value == "Space & Area Schedule - Executive Summary"


def test_rooms_and_areas_dataset_separation(client_and_db):
    """P6 Fix: Rooms and Revit Areas are separate datasets and never summed together."""
    test_client, db_session = client_and_db
    project = Project(name="Rooms vs Areas Separation Project")
    db_session.add(project)
    db_session.commit()

    model = ModelFile(
        project_id=project.id,
        name="Mixed Model",
        filename="Mixed.ifc",
        ifc_path="data/models/mixed.ifc",
        sha256="p6_mixed_hash",
        status="ready",
    )
    db_session.add(model)
    db_session.commit()

    # Create 2 Rooms (e.g. 50 m2 and 70 m2 = 120 m2 total)
    r1 = SpatialStructure(model_id=model.id, global_id="sp_room_1", kind="space", name="101", long_name="Office")
    r2 = SpatialStructure(model_id=model.id, global_id="sp_room_2", kind="space", name="102", long_name="Meeting")
    # Create 1 Revit Gross Building Area (e.g. 300 m2)
    a1 = SpatialStructure(model_id=model.id, global_id="sp_area_1", kind="space", name="01", long_name="Gross Level 01")
    db_session.add_all([r1, r2, a1])

    # Add Category properties
    p_r1 = PropertyRecord(model_id=model.id, global_id="sp_room_1", pset="Other", name="Category", value_text="Rooms")
    p_r1_area = PropertyRecord(model_id=model.id, global_id="sp_room_1", pset="Dimensions", name="Area", value_num=50.0)
    p_r2 = PropertyRecord(model_id=model.id, global_id="sp_room_2", pset="Other", name="Category", value_text="Rooms")
    p_r2_area = PropertyRecord(model_id=model.id, global_id="sp_room_2", pset="Dimensions", name="Area", value_num=70.0)

    p_a1 = PropertyRecord(model_id=model.id, global_id="sp_area_1", pset="Other", name="Category", value_text="Areas")
    p_a1_sch = PropertyRecord(model_id=model.id, global_id="sp_area_1", pset="Other", name="Area Scheme Id", value_text="31075")
    p_a1_type = PropertyRecord(model_id=model.id, global_id="sp_area_1", pset="Other", name="Area Type", value_text="Gross Building Area")
    p_a1_area = PropertyRecord(model_id=model.id, global_id="sp_area_1", pset="Dimensions", name="Area", value_num=300.0)

    db_session.add_all([p_r1, p_r1_area, p_r2, p_r2_area, p_a1, p_a1_sch, p_a1_type, p_a1_area])
    db_session.commit()

    # 1. Default view: Rooms only
    resp_rooms = test_client.get(f"/api/projects/{project.id}/spaces/dashboard")
    assert resp_rooms.status_code == 200
    data_rooms = resp_rooms.json()
    assert data_rooms["dataset"] == "rooms"
    assert data_rooms["summary"]["total_spaces"] == 2
    assert data_rooms["summary"]["total_area_m2"] == 120.0  # 50 + 70, strictly NO 300 m2 added!
    assert len(data_rooms["spaces"]) == 2
    room_guids = {s["global_id"] for s in data_rooms["spaces"]}
    assert room_guids == {"sp_room_1", "sp_room_2"}
    assert "sp_area_1" not in room_guids

    # Both independent totals available in metadata
    assert data_rooms["rooms_total_count"] == 2
    assert data_rooms["rooms_total_area_m2"] == 120.0
    assert data_rooms["areas_total_count"] == 1
    assert data_rooms["areas_total_area_m2"] == 300.0

    # 2. Explicit toggle: Areas only
    resp_areas = test_client.get(f"/api/projects/{project.id}/spaces/dashboard?dataset=areas")
    assert resp_areas.status_code == 200
    data_areas = resp_areas.json()
    assert data_areas["dataset"] == "areas"
    assert data_areas["summary"]["total_spaces"] == 1
    assert data_areas["summary"]["total_area_m2"] == 300.0  # Exactly 300 m2, strictly NO rooms added!
    assert len(data_areas["spaces"]) == 1
    assert data_areas["spaces"][0]["global_id"] == "sp_area_1"

    # Verify available schemes
    assert len(data_areas["available_schemes"]) == 1
    assert data_areas["available_schemes"][0]["id"] == "31075"
    assert data_areas["available_schemes"][0]["total_area_m2"] == 300.0

    # 3. Excel export for Areas
    excel_areas = test_client.get(f"/api/projects/{project.id}/spaces/export-excel?dataset=areas")
    assert excel_areas.status_code == 200
    wb_areas = load_workbook(io.BytesIO(excel_areas.content))
    assert "Area Inventory" in wb_areas.sheetnames
    ws_areas_inv = wb_areas["Area Inventory"]
    assert ws_areas_inv.cell(row=2, column=8).value == 300.0

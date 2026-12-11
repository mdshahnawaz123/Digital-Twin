"""Unit and API tests for Step S1: Unit Register & Commercial Sales View."""
import io
import json
import time
from datetime import datetime
import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.database import get_db, get_engine
from app.models import (
    Base,
    Project,
    ModelFile,
    Element,
    PropertyRecord as Property,
    Unit,
    UnitCommercial,
    CommercialImport,
    User,
    UserSession,
)
from app.auth import is_field_allowed_for_role
from app.unit_register import (
    compute_sort_key,
    build_unit_register,
    merge_excel_schedule,
    import_commercial_data,
    query_units,
    get_unit_by_key,
    get_availability_matrix,
    generate_availability_excel,
)


@pytest.fixture
def db_session():
    engine = get_engine()
    Base.metadata.create_all(engine)
    session = next(get_db())
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    return TestClient(app)


def test_compute_sort_key():
    """Rule 5: Normalized sort keys without rewriting user keys."""
    assert compute_sort_key("Building 1 (Tower 5)", "TOWER 5 - 2nd-FFL", "T5-02-005") == "T05_L02_U0005"
    assert compute_sort_key("Building 1 (Tower 5)", "TOWER 5 - 10th-FFL", "T5-10-1001") == "T05_L10_U1001"
    assert compute_sort_key("Building 11", "GROUND FLOOR", "Building 11") == "B0011_L00_U0011"
    assert compute_sort_key("Tower 2", "Level 03", "T2-03-010") == "T02_L03_U0010"
    assert compute_sort_key("Building A", "Level 1", "Unit 101") == "BA_L01_U0101"


def test_auth_role_field_permissions():
    """Verify viewer role masks price and notes in commercial/sales psets."""
    assert is_field_allowed_for_role("admin", "commercial", "price") is True
    assert is_field_allowed_for_role("admin", "commercial", "notes") is True
    assert is_field_allowed_for_role("editor", "commercial", "price") is True
    assert is_field_allowed_for_role(None, "commercial", "price") is True

    # Viewer role restrictions
    assert is_field_allowed_for_role("viewer", "commercial", "price") is False
    assert is_field_allowed_for_role("viewer", "commercial", "notes") is False
    assert is_field_allowed_for_role("viewer", "unit_commercial", "unit_price") is False
    assert is_field_allowed_for_role("viewer", "sales", "buyer_notes") is False
    assert is_field_allowed_for_role("viewer", "commercial", "status") is True
    assert is_field_allowed_for_role("viewer", "commercial", "view") is True


def test_unit_register_build_general_models(db_session):
    """Test register build from generic model spaces (e.g. Sample A/B style)."""
    proj = Project(name="Sales Test Project")
    db_session.add(proj)
    db_session.commit()

    mf = ModelFile(
        project_id=proj.id,
        name="Tower A",
        filename="tower_a.ifc",
        ifc_path="tower_a.ifc",
        sha256="testsha256a",
    )
    db_session.add(mf)
    db_session.commit()

    # Add spaces: Unit 101, Unit 102
    e1 = Element(
        model_id=mf.id,
        global_id="gid_u101_bed",
        express_id=101,
        ifc_type="IfcSpace",
        name="Bedroom",
        storey="Level 1",
        building="Tower A",
    )
    e2 = Element(
        model_id=mf.id,
        global_id="gid_u101_balc",
        express_id=102,
        ifc_type="IfcSpace",
        name="Balcony",
        storey="Level 1",
        building="Tower A",
    )
    e3 = Element(
        model_id=mf.id,
        global_id="gid_u102",
        express_id=103,
        ifc_type="IfcSpace",
        name="Unit 102",
        storey="Level 1",
        building="Tower A",
    )
    db_session.add_all([e1, e2, e3])
    db_session.commit()

    # Properties
    p1 = Property(model_id=mf.id, global_id="gid_u101_bed", pset="Identity Data", name="Number", value_text="Unit 101")
    p2 = Property(model_id=mf.id, global_id="gid_u101_bed", pset="Dimensions", name="Area", value_num=65.5)
    p3 = Property(model_id=mf.id, global_id="gid_u101_bed", pset="Identity Data", name="Department", value_text="1 BED-A")

    p4 = Property(model_id=mf.id, global_id="gid_u101_balc", pset="Identity Data", name="Number", value_text="Unit 101")
    p5 = Property(model_id=mf.id, global_id="gid_u101_balc", pset="Dimensions", name="Area", value_num=8.0)

    p6 = Property(model_id=mf.id, global_id="gid_u102", pset="Dimensions", name="Area", value_num=85.0)
    p7 = Property(model_id=mf.id, global_id="gid_u102", pset="Identity Data", name="Department", value_text="2 BED-B")

    db_session.add_all([p1, p2, p3, p4, p5, p6, p7])
    db_session.commit()

    res = build_unit_register(db_session, proj.id)
    assert res["status"] == "success"
    assert res["total_units"] == 2
    assert res["explicit_count"] == 2

    u101 = db_session.query(Unit).filter(Unit.project_id == proj.id, Unit.unit_key == "Unit 101").first()
    assert u101 is not None
    assert u101.unit_type == "1 BED-A"
    assert u101.internal_area == 65.5
    assert u101.balcony_area == 8.0
    assert u101.total_area == 73.5
    assert u101.key_source == "model-explicit"
    assert len(json.loads(u101.member_element_guids)) == 2


def test_excel_schedule_three_source_merging(db_session):
    """ADDITION 7 & Rules 1-6: Merging model-explicit > excel > model-inferred."""
    proj = Project(name="Merging Test Project")
    db_session.add(proj)
    db_session.commit()

    # Seed 1 explicit unit and 1 inferred unit
    u_explicit = Unit(
        project_id=proj.id,
        unit_key="T5-02-005",
        sort_key="T05_L02_U0005",
        building="Tower 5",
        storey="Level 02",
        unit_type="1 BED-A",
        internal_area=60.0,
        balcony_area=10.0,
        total_area=70.0,
        key_source="model-explicit",
        source_note="model-explicit (room Number)",
        member_element_guids='["gid_1", "gid_2"]',
    )
    u_inferred = Unit(
        project_id=proj.id,
        unit_key="T5-04-005",
        sort_key="T05_L04_U0005",
        building="Tower 5",
        storey="Level 04",
        unit_type="1 BED-A",
        internal_area=60.0,
        balcony_area=10.0,
        total_area=70.0,
        key_source="model-inferred",
        source_note="inferred from floor 3 layout",
        member_element_guids='["gid_3"]',
    )
    db_session.add_all([u_explicit, u_inferred])
    db_session.commit()

    # Create CSV schedule with:
    # 1. Conflicting row for T5-02-005 (explicit preserved, conflict logged)
    # 2. Overriding row for T5-04-005 (inferred overridden by excel)
    # 3. New Excel-only unit T1-01-001 (excel-only added)
    # 4. Rejected <FILL placeholder row (rejected)
    csv_content = """unit_key,building,level,unit_type,internal_area_m2,balcony_area_m2,total_area_m2
T5-02-005,Tower 5,Level 02,2 BED-LUX,95.0,15.0,110.0
T5-04-005,Tower 5,Level 04,1 BED-REVISED,62.0,12.0,74.0
T1-01-001,Tower 1,Level 01,3 BED-PENT,180.0,30.0,210.0
<FILL: T2-xx-xxx>,Tower 2,Level 01,,,
"""
    res = merge_excel_schedule(db_session, proj.id, csv_content.encode("utf-8"), "schedule.csv")

    assert res["status"] == "success"
    assert res["rejected_count"] == 1
    assert res["conflicts_count"] == 1
    assert res["overridden_inferred_count"] == 1
    assert res["added_excel_only_count"] == 1

    # Check explicit unit preserved
    db_session.expire_all()
    u_exp = db_session.query(Unit).filter(Unit.project_id == proj.id, Unit.unit_key == "T5-02-005").first()
    assert u_exp.unit_type == "1 BED-A"  # preserved, not overwritten
    assert u_exp.total_area == 70.0
    assert u_exp.key_source == "model-explicit"

    # Check inferred unit overridden
    u_inf = db_session.query(Unit).filter(Unit.project_id == proj.id, Unit.unit_key == "T5-04-005").first()
    assert u_inf.unit_type == "1 BED-REVISED"  # overridden
    assert u_inf.total_area == 74.0
    assert u_inf.key_source == "excel"
    # Excel wins over inferred; the note keeps where the rooms came from
    assert u_inf.source_note == "Excel schedule (rooms inferred from floor 3 layout)"

    # Check Excel-only unit added
    u_new = db_session.query(Unit).filter(Unit.project_id == proj.id, Unit.unit_key == "T1-01-001").first()
    assert u_new is not None
    assert u_new.key_source == "excel"
    assert u_new.source_note == "no room geometry – from Excel schedule"
    assert u_new.member_element_guids == "[]"


def test_commercial_data_import_preview_vs_commit(db_session):
    """Test preview mode (memory-only, no DB writes) vs commit mode (persists)."""
    proj = Project(name="Commercial Test Project")
    db_session.add(proj)
    db_session.commit()

    u = Unit(
        project_id=proj.id,
        unit_key="UNIT-TEST-1",
        sort_key="T01_L01_U0001",
        building="Tower 1",
        storey="Level 1",
        unit_type="1 BED",
        internal_area=50.0,
        balcony_area=5.0,
        total_area=55.0,
        key_source="model-explicit",
        member_element_guids="[]",
    )
    db_session.add(u)
    db_session.commit()

    csv_data = """unit_key,status,price,currency,view,notes
UNIT-TEST-1,reserved,1500000,AED,Sea View,Customer VIP
UNIT-UNKNOWN-9,sold,2000000,AED,Garden,Non-existent
"""
    # 1. Preview mode
    preview_res = import_commercial_data(
        db_session,
        proj.id,
        csv_data.encode("utf-8"),
        "sales.csv",
        mode="preview",
    )
    assert preview_res["status"] == "preview"
    assert preview_res["rows_total"] == 2
    assert preview_res["unknown_keys_count"] == 1
    assert "UNIT-UNKNOWN-9" in preview_res["unknown_keys"]
    assert preview_res["preview_rows"] == [{"unit_key": "UNIT-TEST-1", "status": "reserved"}]

    # Verify zero DB writes occurred in preview mode
    assert db_session.query(UnitCommercial).filter(UnitCommercial.project_id == proj.id).count() == 0
    assert db_session.query(CommercialImport).filter(CommercialImport.project_id == proj.id).count() == 0

    # 2. Commit mode
    commit_res = import_commercial_data(
        db_session,
        proj.id,
        csv_data.encode("utf-8"),
        "sales.csv",
        mode="commit",
    )
    assert commit_res["status"] == "committed"
    # only the known unit is stored; the unknown key is reported and never saved
    assert db_session.query(UnitCommercial).filter(UnitCommercial.project_id == proj.id).count() == 1
    assert commit_res["unknown_keys"] == ["UNIT-UNKNOWN-9"]
    assert db_session.query(UnitCommercial).filter(UnitCommercial.unit_key == "UNIT-UNKNOWN-9").count() == 0
    assert db_session.query(CommercialImport).filter(CommercialImport.project_id == proj.id).count() == 1

    uc = db_session.query(UnitCommercial).filter(UnitCommercial.project_id == proj.id, UnitCommercial.unit_key == "UNIT-TEST-1").first()
    assert uc.status == "reserved"
    assert uc.price == 1500000.0
    assert uc.view == "Sea View"
    assert uc.notes == "Customer VIP"


def test_sales_api_query_and_permissions(client, db_session):
    """Test GET /api/projects/{id}/units with filters and role-based masking."""
    proj = Project(name="API Sales Project")
    db_session.add(proj)
    db_session.commit()

    u = Unit(
        project_id=proj.id,
        unit_key="U-PERM-1",
        sort_key="T01_L01_U0001",
        building="Tower 1",
        storey="Level 01",
        unit_type="2 BED",
        internal_area=90.0,
        balcony_area=10.0,
        total_area=100.0,
        key_source="model-explicit",
        member_element_guids='["g1"]',
    )
    db_session.add(u)
    db_session.commit()

    uc = UnitCommercial(
        project_id=proj.id,
        unit_key="U-PERM-1",
        status="available",
        price=1250000.0,
        currency="AED",
        view="Park View",
        notes="Confidential client memo",
    )
    db_session.add(uc)
    db_session.commit()

    # Unauthenticated / default role -> sees prices
    r1 = client.get(f"/api/projects/{proj.id}/units")
    assert r1.status_code == 200
    data1 = r1.json()
    assert data1["total_count"] == 1
    unit1 = data1["units"][0]
    assert unit1["unit_key"] == "U-PERM-1"
    assert unit1["price"] == 1250000.0
    assert unit1["notes"] == "Confidential client memo"

    # Single unit endpoint
    r_single = client.get(f"/api/projects/{proj.id}/units/U-PERM-1")
    assert r_single.status_code == 200
    assert r_single.json()["price"] == 1250000.0

    # Availability endpoint
    r_avail = client.get(f"/api/projects/{proj.id}/sales/availability")
    assert r_avail.status_code == 200
    avail_rows = r_avail.json()["rows"]
    assert len(avail_rows) == 1
    assert avail_rows[0]["building"] == "Tower 1"
    assert avail_rows[0]["available"] == 1

    # Excel export endpoint
    r_export = client.get(f"/api/projects/{proj.id}/sales/availability/export")
    assert r_export.status_code == 200
    assert r_export.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    wb = openpyxl.load_workbook(io.BytesIO(r_export.content))
    assert "Availability Matrix" in wb.sheetnames
    assert "Unit Inventory" in wb.sheetnames


def test_units_query_performance(db_session):
    """Test that querying units with filters executes under 300 ms."""
    proj = Project(name="Perf Project")
    db_session.add(proj)
    db_session.commit()

    # Insert 500 units
    units = []
    commercials = []
    for i in range(1, 501):
        ukey = f"T1-{i:03d}"
        u = Unit(
            project_id=proj.id,
            unit_key=ukey,
            sort_key=f"T01_L01_U{i:04d}",
            building="Tower 1",
            storey="Level 01",
            unit_type="1 BED" if i % 2 == 0 else "2 BED",
            internal_area=50.0 + (i % 20),
            balcony_area=5.0,
            total_area=55.0 + (i % 20),
            key_source="model-explicit",
            member_element_guids="[]",
        )
        units.append(u)
        commercials.append(
            UnitCommercial(
                project_id=proj.id,
                unit_key=ukey,
                status="available" if i % 3 == 0 else "sold",
                price=1000000.0 + i * 1000,
            )
        )

    db_session.add_all(units)
    db_session.add_all(commercials)
    db_session.commit()

    t0 = time.perf_counter()
    res = query_units(db_session, proj.id, status="available", min_area=60.0)
    dur_ms = (time.perf_counter() - t0) * 1000

    assert dur_ms < 300.0, f"Query took {dur_ms:.2f} ms (expected < 300 ms)"
    assert res["total_count"] > 0

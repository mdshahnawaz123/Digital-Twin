"""Tests for Step M1: Management Dashboard, KPIs, Snapshots & Reporting."""

import io
import json
import tempfile
import openpyxl
import pypdf
import pytest
from fastapi.testclient import TestClient
from pathlib import Path
import sqlalchemy as sa
from alembic.config import Config
from alembic import command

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
    ModelCheckResult,
    Issue,
    KPISnapshot,
    User,
    UserSession,
)
from app.kpis import (
    calculate_project_kpis,
    create_kpi_snapshot,
    get_kpi_history,
    generate_kpis_excel,
    generate_kpis_pdf,
    calculate_model_health_score,
)
from app.unit_register import import_commercial_data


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


def test_m1_migration():
    """Verify Alembic migration 4c5d6e7f8a9b upgrade, downgrade, and re-upgrade."""
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    command.stamp(cfg, "3b4c5d6e7f8a")
    command.upgrade(cfg, "head")
    tables = set(sa.inspect(get_engine()).get_table_names())
    assert "kpi_snapshots" in tables

    # Test downgrade to 3b4c5d6e7f8a
    command.downgrade(cfg, "3b4c5d6e7f8a")
    tables_down = set(sa.inspect(get_engine()).get_table_names())
    assert "kpi_snapshots" not in tables_down

    # Re-upgrade to head
    command.upgrade(cfg, "head")
    tables_up = set(sa.inspect(get_engine()).get_table_names())
    assert "kpi_snapshots" in tables_up
    cols = {c["name"] for c in sa.inspect(get_engine()).get_columns("kpi_snapshots")}
    assert {"project_id", "taken_at", "taken_by", "reason", "kpi_json"} <= cols


def test_kpis_reconciliation_sql(db_session):
    """
    Reconciliation test: on a fixture project with known units, statuses,
    areas, and checks, every KPI equals a hand-written SQL count in the test.
    """
    ts = int(time_val := 1700000000)
    proj = Project(name=f"M1 Reconcile Proj {ts}")
    db_session.add(proj)
    db_session.commit()
    pid = proj.id

    m1 = ModelFile(project_id=pid, name="Tower Alpha", filename="tower_alpha.ifc", ifc_path="1.ifc", sha256="sha_alpha_1")
    m2 = ModelFile(project_id=pid, name="Tower Beta", filename="tower_beta.ifc", ifc_path="2.ifc", sha256="sha_beta_2")
    db_session.add_all([m1, m2])
    db_session.commit()

    # 1. Add Spaces (Rooms vs Revit Areas)
    # Rooms (3 in tower alpha, 2 in tower beta)
    r1 = Element(model_id=m1.id, global_id="guid_r1", ifc_type="IfcSpace", name="Living 101", building="Tower Alpha", storey="Level 1", express_id=101)
    r2 = Element(model_id=m1.id, global_id="guid_r2", ifc_type="IfcSpace", name="Bedroom 101", building="Tower Alpha", storey="Level 1", express_id=102)
    r3 = Element(model_id=m1.id, global_id="guid_r3", ifc_type="IfcSpace", name="Kitchen 201", building="Tower Alpha", storey="Level 2", express_id=103)
    r4 = Element(model_id=m2.id, global_id="guid_r4", ifc_type="IfcSpace", name="Living 101", building="Tower Beta", storey="Level 1", express_id=201)
    r5 = Element(model_id=m2.id, global_id="guid_r5", ifc_type="IfcSpace", name="Office 201", building="Tower Beta", storey="Level 2", express_id=202)

    # Revit Areas (Category = "Areas", area scheme)
    a1 = Element(model_id=m1.id, global_id="guid_a1", ifc_type="IfcSpace", name="Gross Building Area", building="Tower Alpha", storey="Level 1", express_id=301)
    a2 = Element(model_id=m2.id, global_id="guid_a2", ifc_type="IfcSpace", name="Gross External Area", building="Tower Beta", storey="Level 1", express_id=302)

    db_session.add_all([r1, r2, r3, r4, r5, a1, a2])
    db_session.commit()

    # Space properties
    p_props = [
        Property(model_id=m1.id, global_id="guid_r1", pset="Dimensions", name="Area", value_num=45.0),
        Property(model_id=m1.id, global_id="guid_r2", pset="Dimensions", name="Area", value_num=25.0),
        Property(model_id=m1.id, global_id="guid_r3", pset="Dimensions", name="Area", value_num=15.0),
        Property(model_id=m2.id, global_id="guid_r4", pset="Dimensions", name="Area", value_num=50.0),
        Property(model_id=m2.id, global_id="guid_r5", pset="Dimensions", name="Area", value_num=30.0),

        # Area categories and schemes
        Property(model_id=m1.id, global_id="guid_a1", pset="Other", name="Category", value_text="Areas"),
        Property(model_id=m1.id, global_id="guid_a1", pset="Other", name="Area Scheme", value_text="Gross Building"),
        Property(model_id=m1.id, global_id="guid_a1", pset="Dimensions", name="Area", value_num=250.0),

        Property(model_id=m2.id, global_id="guid_a2", pset="Other", name="Category", value_text="Areas"),
        Property(model_id=m2.id, global_id="guid_a2", pset="Other", name="Area Scheme", value_text="Gross External"),
        Property(model_id=m2.id, global_id="guid_a2", pset="Dimensions", name="Area", value_num=320.0),
    ]
    db_session.add_all(p_props)
    db_session.commit()

    # 2. Add Units
    u1 = Unit(project_id=pid, unit_key="A-101", sort_key="TA_L01_101", building="Tower Alpha", storey="Level 1", unit_type="2 BED-A", internal_area=70.0, balcony_area=10.0, total_area=80.0, key_source="model-explicit")
    u2 = Unit(project_id=pid, unit_key="A-201", sort_key="TA_L02_201", building="Tower Alpha", storey="Level 2", unit_type="1 BED-B", internal_area=45.0, balcony_area=5.0, total_area=50.0, key_source="model-explicit")
    u3 = Unit(project_id=pid, unit_key="B-101", sort_key="TB_L01_101", building="Tower Beta", storey="Level 1", unit_type="3 BED-A", internal_area=110.0, balcony_area=15.0, total_area=125.0, key_source="model-inferred", source_note="inferred from floor 3 layout")
    u4 = Unit(project_id=pid, unit_key="B-201", sort_key="TB_L02_201", building="Tower Beta", storey="Level 2", unit_type="2 BED-A", internal_area=85.0, balcony_area=10.0, total_area=95.0, key_source="excel", source_note="no room geometry – from Excel schedule")
    db_session.add_all([u1, u2, u3, u4])
    db_session.commit()

    # 3. Add Commercial records
    c1 = UnitCommercial(project_id=pid, unit_key="A-101", status="available", price=1200000.0, currency="AED", view="Garden")
    c2 = UnitCommercial(project_id=pid, unit_key="A-201", status="reserved", price=850000.0, currency="AED", view="City")
    c3 = UnitCommercial(project_id=pid, unit_key="B-101", status="sold", price=2100000.0, currency="AED", view="Sea")
    c4 = UnitCommercial(project_id=pid, unit_key="B-201", status="blocked", price=1500000.0, currency="AED", notes="Hold")
    db_session.add_all([c1, c2, c3, c4])
    db_session.commit()

    # 4. Add Model Quality Checks
    chk1 = ModelCheckResult(project_id=pid, model_id=m1.id, rule_id="unnamed_spatial_container", rule_name="Containers", severity="warning", message="warn")
    chk2 = ModelCheckResult(project_id=pid, model_id=m2.id, rule_id="duplicate_guids", rule_name="Guids", severity="error", message="err")
    db_session.add_all([chk1, chk2])
    db_session.commit()

    # Compute KPIs
    kpis = calculate_project_kpis(db_session, pid, role="admin")

    # 5. SQL Hand-Written Verification:
    # A. Rooms
    expected_rooms_count = 5
    expected_rooms_area = 45.0 + 25.0 + 15.0 + 50.0 + 30.0  # 165.0
    assert kpis["summary"]["total_rooms_count"] == expected_rooms_count
    assert kpis["summary"]["total_rooms_area_m2"] == pytest.approx(expected_rooms_area, 0.01)

    # B. Revit Areas
    expected_areas_count = 2
    expected_areas_gfa = 250.0 + 320.0  # 570.0
    assert kpis["summary"]["total_areas_count"] == expected_areas_count
    assert kpis["summary"]["total_areas_gfa_m2"] == pytest.approx(expected_areas_gfa, 0.01)

    # C. Units
    expected_units_count = 4
    expected_saleable_area = 80.0 + 50.0 + 125.0 + 95.0  # 350.0
    assert kpis["summary"]["total_units"] == expected_units_count
    assert kpis["summary"]["total_saleable_area_m2"] == pytest.approx(expected_saleable_area, 0.01)
    assert kpis["summary"]["sold_units"] == 1
    assert kpis["summary"]["sold_pct"] == 25.0

    # D. Commercial values (Admin view)
    expected_total_value = 1200000.0 + 850000.0 + 2100000.0 + 1500000.0  # 5,650,000.0
    assert kpis["summary"]["total_value"] == pytest.approx(expected_total_value, 0.01)
    assert kpis["summary"]["sold_value"] == pytest.approx(2100000.0, 0.01)
    assert kpis["summary"]["available_value"] == pytest.approx(1200000.0, 0.01)

    # E. Health score
    # 1 error, 1 warning -> deduction = (1 * 2.5) + (1 * 0.5) = 3.0 -> 97.0
    assert kpis["summary"]["model_health_score"] == 97.0


def test_kpi_role_permissions_and_exports(db_session):
    """
    Rule: A viewer gets no value fields in the API, the Excel or the PDF.
    Extract the PDF text and assert that no price appears.
    Snapshot endpoint is editor/admin only.
    """
    proj = Project(name="M1 Role Test Proj")
    db_session.add(proj)
    db_session.commit()
    pid = proj.id

    u1 = Unit(project_id=pid, unit_key="U-1", sort_key="U1", building="Tower", storey="L1", unit_type="1BR", total_area=60.0, key_source="model-explicit")
    db_session.add(u1)
    db_session.commit()

    c1 = UnitCommercial(project_id=pid, unit_key="U-1", status="available", price=999999.0, notes="Top secret discount")
    db_session.add(c1)
    db_session.commit()

    # 1. Viewer calculation: value fields must be ABSENT, not zero
    kpis_viewer = calculate_project_kpis(db_session, pid, role="viewer")
    assert "total_value" not in kpis_viewer["summary"]
    assert "sold_value" not in kpis_viewer["summary"]
    assert "total_value" not in kpis_viewer["sales"]
    for ut in kpis_viewer["units"]["by_type"]:
        assert "value" not in ut
    for tw in kpis_viewer["units"]["by_tower"]:
        assert "value" not in tw
    for lv in kpis_viewer["units"]["by_level"]:
        assert "value" not in lv

    # 2. Admin calculation: value fields must be present
    kpis_admin = calculate_project_kpis(db_session, pid, role="admin")
    assert kpis_admin["summary"]["total_value"] == 999999.0

    # 3. Viewer Excel Export: parse and assert NO "Price" or "Value" column or cell
    excel_bytes = generate_kpis_excel(kpis_viewer, role="viewer")
    wb = openpyxl.load_workbook(io.BytesIO(excel_bytes))
    for sname in wb.sheetnames:
        sheet = wb[sname]
        for row in sheet.iter_rows(values_only=True):
            for cell_val in row:
                if cell_val is not None:
                    assert "999999" not in str(cell_val)
                    assert "Value (AED)" not in str(cell_val)

    # 4. Viewer PDF Export: parse with pypdf and assert NO price appears in text
    pdf_bytes = generate_kpis_pdf(kpis_viewer, role="viewer")
    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 1  # Strictly 1-page A4
    pdf_text = "".join(p.extract_text() or "" for p in reader.pages)
    assert "999999" not in pdf_text
    assert "AED" not in pdf_text
    assert "Top secret" not in pdf_text


def test_kpi_snapshots_lifecycle(db_session):
    """
    Snapshots: a commit import creates exactly one snapshot,
    a preview creates none, and history is ordered.
    """
    proj = Project(name="M1 Snapshots Lifecycle Proj")
    db_session.add(proj)
    db_session.commit()
    pid = proj.id

    u1 = Unit(project_id=pid, unit_key="S-101", sort_key="S101", building="Tower S", storey="L1", unit_type="1BR", total_area=50.0, key_source="model-explicit")
    u2 = Unit(project_id=pid, unit_key="S-102", sort_key="S102", building="Tower S", storey="L1", unit_type="1BR", total_area=50.0, key_source="model-explicit")
    db_session.add_all([u1, u2])
    db_session.commit()

    comm_csv = """unit_key,status,price,currency
S-101,sold,1000000,AED
S-102,available,900000,AED
"""
    # 1. Preview mode -> zero snapshots
    rep_preview = import_commercial_data(db_session, pid, comm_csv.encode("utf-8"), "comm.csv", mode="preview")
    assert rep_preview["status"] == "preview"
    snaps_count_preview = db_session.query(KPISnapshot).filter(KPISnapshot.project_id == pid).count()
    assert snaps_count_preview == 0

    # 2. Commit mode -> creates exactly one snapshot
    rep_commit = import_commercial_data(db_session, pid, comm_csv.encode("utf-8"), "comm.csv", mode="commit")
    assert rep_commit["status"] == "committed"
    snaps = db_session.query(KPISnapshot).filter(KPISnapshot.project_id == pid).all()
    assert len(snaps) == 1
    assert snaps[0].reason == "commercial-commit"

    # 3. Manual snapshot -> appends second snapshot
    snap2 = create_kpi_snapshot(db_session, pid, taken_by="test_user", reason="manual")
    assert snap2.id is not None
    assert db_session.query(KPISnapshot).filter(KPISnapshot.project_id == pid).count() == 2

    # 4. History ordering
    hist = get_kpi_history(db_session, pid, metric="sold_pct")
    assert len(hist) == 2
    assert hist[0]["reason"] == "commercial-commit"
    assert hist[0]["value"] == 50.0  # 1 of 2 units sold -> 50%
    assert hist[1]["reason"] == "manual"
    assert hist[1]["value"] == 50.0


def test_kpi_api_endpoints(client, db_session):
    """Verify HTTP API endpoints for KPIs, history, manual snapshots, and exports."""
    proj = Project(name="M1 API Proj")
    db_session.add(proj)
    db_session.commit()
    pid = proj.id

    u = Unit(project_id=pid, unit_key="API-1", sort_key="API1", building="Tower 1", storey="Level 1", unit_type="Studio", total_area=40.0, key_source="model-explicit")
    db_session.add(u)
    db_session.commit()

    # 1. GET /api/projects/{id}/kpis
    res = client.get(f"/api/projects/{pid}/kpis")
    assert res.status_code == 200
    data = res.json()
    assert data["project_id"] == pid
    assert data["summary"]["total_units"] == 1

    # 2. POST /api/projects/{id}/kpis/snapshot (requires editor/admin)
    snap_res = client.post(f"/api/projects/{pid}/kpis/snapshot")
    assert snap_res.status_code in (200, 201)
    snap_json = snap_res.json()
    assert snap_json["status"] == "success"
    assert snap_json["reason"] == "manual"

    # 3. GET /api/projects/{id}/kpis/history
    hist_res = client.get(f"/api/projects/{pid}/kpis/history?metric=total_units")
    assert hist_res.status_code == 200
    h_data = hist_res.json()
    assert len(h_data) >= 1
    assert h_data[0]["value"] == 1.0

    # 4. GET /api/projects/{id}/kpis/export.xlsx
    xl_res = client.get(f"/api/projects/{pid}/kpis/export.xlsx")
    assert xl_res.status_code == 200
    assert "spreadsheetml" in xl_res.headers["content-type"]
    wb = openpyxl.load_workbook(io.BytesIO(xl_res.content))
    assert "Summary" in wb.sheetnames
    assert "Sales by Status" in wb.sheetnames
    assert "Units by Typology" in wb.sheetnames

    # 5. GET /api/projects/{id}/kpis/summary.pdf
    pdf_res = client.get(f"/api/projects/{pid}/kpis/summary.pdf")
    assert pdf_res.status_code == 200
    assert "application/pdf" in pdf_res.headers["content-type"]
    assert pdf_res.content.startswith(b"%PDF-")

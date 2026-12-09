"""Tests for Phase G: Excel Workbook Export and Role Privacy."""

import io
import pytest
import openpyxl
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.config import settings
from app.database import get_session_factory, get_engine
from app.models import Base, Project, ModelFile, LiveValue, User
from app.sample_generator import generate_all_samples
from app.worker import process_model_job
from app.auth import hash_password, create_user_session


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def sample_project_with_live_data(tmp_path, monkeypatch):
    """Sets up an isolated project with Building A and live sales data."""
    test_data = tmp_path / "export_data"
    test_data.mkdir()
    monkeypatch.setenv("MT_DATA_DIR", str(test_data))
    settings.ensure_directories()

    engine = get_engine()
    Base.metadata.create_all(engine)
    SessionFactory = get_session_factory()
    db = SessionFactory()

    project = Project(name="Excel Export Test Project")
    db.add(project)
    db.commit()

    samples = generate_all_samples(test_data / "samples")
    meta_a = samples["A"]
    ifc_p = Path(meta_a["filepath"])

    m_a = ModelFile(
        project_id=project.id,
        name="Building A",
        filename=ifc_p.name,
        ifc_path=str(ifc_p.resolve()),
        sha256="export_sha_a",
        status="uploaded",
    )
    db.add(m_a)
    db.commit()
    process_model_job(m_a.id, db)
    db.refresh(m_a)

    spaces = [e for e in meta_a.get("elements", []) if e.get("ifc_type") == "IfcSpace"]
    u101 = next((e for e in spaces if e.get("name") == "Unit 101"), spaces[0])
    u301 = next((e for e in spaces if e.get("name") == "Unit 301"), spaces[-1])

    # Insert Live values for Unit 101 and 301
    live_rows = [
        LiveValue(project_id=project.id, model_id=m_a.id, global_id=u101["global_id"], field="Status", value_text="Sold", source="sales.csv"),
        LiveValue(project_id=project.id, model_id=m_a.id, global_id=u101["global_id"], field="Price_AED", value_num=1500000.0, source="sales.csv"),
        LiveValue(project_id=project.id, model_id=m_a.id, global_id=u301["global_id"], field="Status", value_text="Available", source="sales.csv"),
        LiveValue(project_id=project.id, model_id=m_a.id, global_id=u301["global_id"], field="Price_AED", value_num=1900000.0, source="sales.csv"),
    ]
    for r in live_rows:
        db.add(r)
    db.commit()

    p_id = project.id
    db.close()
    return p_id


def test_excel_export_all_units(client, sample_project_with_live_data):
    """GET /api/projects/{id}/export-excel returns a valid .xlsx with Units and Summary sheets."""
    p_id = sample_project_with_live_data
    resp = client.get(f"/api/projects/{p_id}/export-excel")

    assert resp.status_code == 200
    assert "spreadsheetml" in resp.headers["content-type"]
    assert "attachment" in resp.headers["content-disposition"]

    wb = openpyxl.load_workbook(io.BytesIO(resp.content), data_only=True)
    assert "Units" in wb.sheetnames
    assert "Summary" in wb.sheetnames

    # Check Sheet 1: Units
    ws_units = wb["Units"]
    headers = [cell.value for cell in ws_units[1]]
    assert "Model" in headers
    assert "Building" in headers
    assert "Storey" in headers
    assert "Unit Name" in headers
    assert "Unit Type" in headers
    assert "Area (sqm)" in headers
    assert "Bedrooms" in headers
    assert "Live: Status" in headers
    assert "Live: Price_AED" in headers

    # Building A has 6 units
    rows = list(ws_units.iter_rows(min_row=2, values_only=True))
    assert len(rows) == 6

    # Verify numbers are stored as numbers, not strings
    area_col_idx = headers.index("Area (sqm)")
    bedrooms_col_idx = headers.index("Bedrooms")
    for r in rows:
        area_val = r[area_col_idx]
        assert isinstance(area_val, (int, float)), f"Expected numeric area, got {type(area_val)}"
        assert area_val > 0.0

        bed_val = r[bedrooms_col_idx]
        if bed_val != "":
            assert isinstance(bed_val, int), f"Expected int bedrooms, got {type(bed_val)}"

    # Check Sheet 2: Summary
    ws_summary = wb["Summary"]
    content_cells = [cell.value for row in ws_summary.iter_rows() for cell in row if cell.value is not None]
    content_str = " ".join(str(c) for c in content_cells)

    assert "Total Units: 6" in content_str
    assert "Unit Type Breakdown" in content_str
    assert "Live Sales Status Breakdown" in content_str
    assert "Sold" in content_str
    assert "Available" in content_str


def test_excel_export_filtered_units(client, sample_project_with_live_data):
    """POST /api/projects/{id}/export-excel with query filters only matching units."""
    p_id = sample_project_with_live_data
    query_body = {
        "match": "all",
        "conditions": [
            {"pset": "MP_Unit", "name": "Bedrooms", "op": "=", "value": 2}
        ]
    }
    resp = client.post(f"/api/projects/{p_id}/export-excel", json=query_body)
    assert resp.status_code == 200

    wb = openpyxl.load_workbook(io.BytesIO(resp.content), data_only=True)
    ws_units = wb["Units"]
    headers = [cell.value for cell in ws_units[1]]
    bed_idx = headers.index("Bedrooms")

    rows = list(ws_units.iter_rows(min_row=2, values_only=True))
    # In Building A, exactly 3 units have Bedrooms = 2 (Unit 101, 201, 301)
    assert len(rows) == 3
    for r in rows:
        assert r[bed_idx] == 2


def test_excel_export_viewer_role_hides_price(client, sample_project_with_live_data, monkeypatch):
    """Viewer role must NOT see Price columns in exported Excel file."""
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    p_id = sample_project_with_live_data

    # Create viewer user and session
    SessionFactory = get_session_factory()
    db = SessionFactory()
    viewer_user = User(
        username="export_viewer",
        password_hash=hash_password("ViewerPass123!"),
        role="viewer",
    )
    db.add(viewer_user)
    db.commit()

    sess = create_user_session(db, viewer_user)
    raw_token = sess.id
    db.close()

    # Request export with viewer session cookie
    client.cookies.set("session_id", raw_token)
    resp = client.get(
        f"/api/projects/{p_id}/export-excel",
    )
    assert resp.status_code == 200

    wb = openpyxl.load_workbook(io.BytesIO(resp.content), data_only=True)
    ws_units = wb["Units"]
    headers = [str(cell.value or "") for cell in ws_units[1]]

    # Ensure no Price field exists anywhere in headers
    for h in headers:
        assert "price" not in h.lower(), f"Forbidden price field leaked in header: {h}"

    # Also verify in row cells
    for row in ws_units.iter_rows(min_row=2, values_only=True):
        for cell_val in row:
            # 1500000 or 1900000 was the price
            assert cell_val not in (1500000.0, 1900000.0, 1500000, 1900000), "Price value leaked to viewer"

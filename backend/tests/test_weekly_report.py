"""Tests for L3: Weekly management report (PDF + Excel).

Verifies:
1. Data aggregation across modules (programme, cost, fix_pack, revision_report, sales).
2. Missing sources handled gracefully ("not set up yet", never an error).
3. Viewer gets NO cost or price anywhere in PDF text or Excel cells (server-enforced).
4. Editor/admin receives full cost section in PDF and "Cost" sheet in Excel.
5. Sales section reports status counts per building, never prices.
6. PDF page budget: at most 4 pages.
7. API endpoints enforce authentication and return proper attachment headers.
"""
import io
import re
from datetime import date
import openpyxl
import pypdf
import pytest
from fastapi.testclient import TestClient

from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.main import app
from app.models import ModelFile, Project, Unit, UnitCommercial, User
from app.weekly_report import build_weekly_report_data, export_excel, export_pdf


@pytest.fixture
def sample_project(tmp_path, monkeypatch):
    """Creates a test project with users for viewer, editor, and admin."""
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        proj = Project(name="Test Masterplan Weekly")
        db.add(proj)
        db.commit()
        db.refresh(proj)

        users = {}
        for role in ("admin", "editor", "viewer"):
            u = User(username=f"rep_{role}", password_hash=hash_password("Pass123!"), role=role)
            db.add(u)
            db.commit()
            db.refresh(u)
            sess = create_user_session(db, u)
            users[role] = {"session_id": sess.id, "csrf_token": sess.csrf_token}

        yield {"project_id": proj.id, "project_name": proj.name, "users": users}
    finally:
        db.close()


def test_weekly_report_missing_sources_handled(sample_project):
    """Empty project with no programme, no rates, no baseline, no units."""
    SessionFactory = get_session_factory()
    db = SessionFactory()
    pid = sample_project["project_id"]

    try:
        data_viewer = build_weekly_report_data(db, pid, role="viewer")
        assert data_viewer["project_id"] == pid
        assert data_viewer["progress"]["status"] == "not_set_up"
        assert data_viewer["cost"] is None  # Omitted for viewer
        assert data_viewer["revisions"]["status"] == "not_set_up"
        assert data_viewer["sales"]["status"] == "not_set_up"

        # PDF generation
        pdf_bytes = export_pdf(data_viewer)
        assert len(pdf_bytes) > 0
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        assert 1 <= len(reader.pages) <= 4
        full_text = " ".join(p.extract_text() for p in reader.pages)
        assert "not set up yet" in full_text
        assert "Weekly Management Report" in full_text

        # Excel generation
        xlsx_bytes = export_excel(data_viewer)
        assert len(xlsx_bytes) > 0
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
        assert "Summary" in wb.sheetnames
        assert "Progress" in wb.sheetnames
        assert "Revisions" in wb.sheetnames
        assert "Data Quality" in wb.sheetnames
        assert "Sales" in wb.sheetnames
        assert "Cost" not in wb.sheetnames  # Never present for viewer

        # Check for editor role
        data_editor = build_weekly_report_data(db, pid, role="editor")
        assert data_editor["cost"]["status"] == "not_set_up"
        xlsx_editor = export_excel(data_editor)
        wb_ed = openpyxl.load_workbook(io.BytesIO(xlsx_editor))
        assert "Cost" in wb_ed.sheetnames
        cost_sheet_text = [str(c.value) for row in wb_ed["Cost"].iter_rows() for c in row if c.value]
        assert any("not set up yet" in t for t in cost_sheet_text)
    finally:
        db.close()


def test_weekly_report_viewer_price_masking_and_sales(sample_project):
    """Project with models, units, commercial data, and rates."""
    SessionFactory = get_session_factory()
    db = SessionFactory()
    pid = sample_project["project_id"]

    try:
        # Add model
        m = ModelFile(
            project_id=pid,
            name="Tower A",
            filename="Tower_A.ifc",
            ifc_path="Tower_A.ifc",
            sha256="a" * 64,
            version=1,
            is_latest=True,
        )
        db.add(m)
        db.commit()
        db.refresh(m)

        # Add units and commercial data
        u1 = Unit(project_id=pid, model_id=m.id, unit_key="A-101", sort_key="A-101", building="Tower A", storey="Level 1", unit_type="2BR", total_area=120.0, key_source="model-explicit")
        u2 = Unit(project_id=pid, model_id=m.id, unit_key="A-102", sort_key="A-102", building="Tower A", storey="Level 1", unit_type="3BR", total_area=160.0, key_source="model-explicit")
        u3 = Unit(project_id=pid, model_id=m.id, unit_key="B-201", sort_key="B-201", building="Tower B", storey="Level 2", unit_type="1BR", total_area=85.0, key_source="model-explicit")
        db.add_all([u1, u2, u3])
        db.commit()

        c1 = UnitCommercial(project_id=pid, unit_key="A-101", status="Sold", price=2500000.0)
        c2 = UnitCommercial(project_id=pid, unit_key="A-102", status="Available", price=3200000.0)
        c3 = UnitCommercial(project_id=pid, unit_key="B-201", status="Reserved", price=1800000.0)
        db.add_all([c1, c2, c3])
        db.commit()

        # 1. Test as viewer
        data_viewer = build_weekly_report_data(db, pid, role="viewer")
        assert data_viewer["sales"]["status"] == "ok"
        assert data_viewer["sales"]["total_units"] == 3
        assert data_viewer["cost"] is None

        pdf_viewer = export_pdf(data_viewer)
        reader = pypdf.PdfReader(io.BytesIO(pdf_viewer))
        assert len(reader.pages) <= 4
        viewer_text = " ".join(p.extract_text() for p in reader.pages)

        # Viewer PDF must NOT have prices or cost
        assert "Commercial Cost" not in viewer_text
        assert "2,500,000" not in viewer_text
        assert "3,200,000" not in viewer_text
        assert "1,800,000" not in viewer_text
        assert "AED" not in viewer_text

        # Viewer Excel must NOT have prices or Cost sheet
        xlsx_viewer = export_excel(data_viewer)
        wb_v = openpyxl.load_workbook(io.BytesIO(xlsx_viewer))
        assert "Cost" not in wb_v.sheetnames
        for sheetname in wb_v.sheetnames:
            ws = wb_v[sheetname]
            for row in ws.iter_rows():
                for cell in row:
                    val = str(cell.value or "")
                    assert "2500000" not in val
                    assert "3200000" not in val
                    assert "1800000" not in val
                    assert "AED" not in val

        # Sales sheet in viewer Excel has counts
        ws_sales = wb_v["Sales"]
        sales_rows = [[cell.value for cell in r if cell.value is not None] for r in ws_sales.iter_rows()]
        # Check Tower A row
        tower_a_row = next((r for r in sales_rows if len(r) > 1 and r[0] == "Tower A"), None)
        assert tower_a_row is not None
        # Columns: Building, Available, Reserved, Sold, Blocked, No Status, Total
        assert tower_a_row[1] == 1  # Available
        assert tower_a_row[2] == 0  # Reserved
        assert tower_a_row[3] == 1  # Sold
        assert tower_a_row[6] == 2  # Total Units

        # 2. Test as editor
        data_editor = build_weekly_report_data(db, pid, role="editor")
        assert data_editor["cost"] is not None
        # When no rates sheet exists, cost status is not_set_up
        assert data_editor["cost"]["status"] == "not_set_up"

        pdf_editor = export_pdf(data_editor)
        reader_ed = pypdf.PdfReader(io.BytesIO(pdf_editor))
        assert len(reader_ed.pages) <= 4
        ed_text = " ".join(p.extract_text() for p in reader_ed.pages)
        assert "Commercial Cost" in ed_text

        xlsx_editor = export_excel(data_editor)
        wb_ed = openpyxl.load_workbook(io.BytesIO(xlsx_editor))
        assert "Cost" in wb_ed.sheetnames
    finally:
        db.close()


def test_weekly_report_api_endpoints(sample_project):
    """Verifies HTTP endpoints for PDF and Excel download."""
    client = TestClient(app)
    pid = sample_project["project_id"]
    viewer_sess = sample_project["users"]["viewer"]["session_id"]
    editor_sess = sample_project["users"]["editor"]["session_id"]

    # 1. Signed-out should be 401
    res_no_auth = client.get(f"/api/projects/{pid}/weekly-report.pdf")
    assert res_no_auth.status_code == 401

    res_no_auth_x = client.get(f"/api/projects/{pid}/weekly-report.xlsx")
    assert res_no_auth_x.status_code == 401

    # 2. Viewer access: 200 OK
    client.cookies.set("session_id", viewer_sess)
    res_pdf = client.get(f"/api/projects/{pid}/weekly-report.pdf")
    assert res_pdf.status_code == 200
    assert res_pdf.headers["content-type"] == "application/pdf"
    assert "attachment" in res_pdf.headers["content-disposition"]
    assert len(res_pdf.content) > 1000

    res_xlsx = client.get(f"/api/projects/{pid}/weekly-report.xlsx")
    assert res_xlsx.status_code == 200
    assert "openxmlformats" in res_xlsx.headers["content-type"]
    assert "attachment" in res_xlsx.headers["content-disposition"]
    assert len(res_xlsx.content) > 1000

    # 3. Editor access: 200 OK
    client.cookies.set("session_id", editor_sess)
    res_ed_pdf = client.get(f"/api/projects/{pid}/weekly-report.pdf")
    assert res_ed_pdf.status_code == 200

    res_ed_xlsx = client.get(f"/api/projects/{pid}/weekly-report.xlsx")
    assert res_ed_xlsx.status_code == 200

    # 4. Non-existent project: 404
    res_404 = client.get("/api/projects/999999/weekly-report.pdf")
    assert res_404.status_code == 404


def test_weekly_report_cost_section_auth_enabled_vs_disabled(sample_project, monkeypatch):
    """When sign-in is off, weekly report includes cost section (just as cost pages do in that mode).
    When sign-in is on, viewer never gets cost; editor and admin do.
    """
    SessionFactory = get_session_factory()
    db = SessionFactory()
    pid = sample_project["project_id"]
    client = TestClient(app)

    try:
        # Case 1: Sign-in is ON
        monkeypatch.setenv("MT_AUTH_ENABLED", "true")

        # Viewer: cost is None, omitted from PDF and Excel
        data_viewer = build_weekly_report_data(db, pid, role="viewer")
        assert data_viewer["cost"] is None
        pdf_viewer = export_pdf(data_viewer)
        reader_v = pypdf.PdfReader(io.BytesIO(pdf_viewer))
        assert "Commercial Cost" not in " ".join(p.extract_text() for p in reader_v.pages)
        wb_v = openpyxl.load_workbook(io.BytesIO(export_excel(data_viewer)))
        assert "Cost" not in wb_v.sheetnames

        # Editor: cost is present
        data_editor = build_weekly_report_data(db, pid, role="editor")
        assert data_editor["cost"] is not None
        pdf_editor = export_pdf(data_editor)
        reader_e = pypdf.PdfReader(io.BytesIO(pdf_editor))
        assert "Commercial Cost" in " ".join(p.extract_text() for p in reader_e.pages)
        wb_e = openpyxl.load_workbook(io.BytesIO(export_excel(data_editor)))
        assert "Cost" in wb_e.sheetnames

        # Admin: cost is present
        data_admin = build_weekly_report_data(db, pid, role="admin")
        assert data_admin["cost"] is not None
        pdf_admin = export_pdf(data_admin)
        reader_a = pypdf.PdfReader(io.BytesIO(pdf_admin))
        assert "Commercial Cost" in " ".join(p.extract_text() for p in reader_a.pages)
        wb_a = openpyxl.load_workbook(io.BytesIO(export_excel(data_admin)))
        assert "Cost" in wb_a.sheetnames

        # Case 2: Sign-in is OFF
        monkeypatch.setenv("MT_AUTH_ENABLED", "false")

        # Even with role="viewer" or role=None, cost is included
        data_off_viewer = build_weekly_report_data(db, pid, role="viewer")
        assert data_off_viewer["cost"] is not None
        pdf_off = export_pdf(data_off_viewer)
        reader_off = pypdf.PdfReader(io.BytesIO(pdf_off))
        assert "Commercial Cost" in " ".join(p.extract_text() for p in reader_off.pages)
        wb_off = openpyxl.load_workbook(io.BytesIO(export_excel(data_off_viewer)))
        assert "Cost" in wb_off.sheetnames

        data_off_none = build_weekly_report_data(db, pid, role=None)
        assert data_off_none["cost"] is not None

        # Over API: unauthenticated request succeeds with 200 and includes Cost sheet
        res_pdf = client.get(f"/api/projects/{pid}/weekly-report.pdf")
        assert res_pdf.status_code == 200
        reader_api = pypdf.PdfReader(io.BytesIO(res_pdf.content))
        assert "Commercial Cost" in " ".join(p.extract_text() for p in reader_api.pages)

        res_xlsx = client.get(f"/api/projects/{pid}/weekly-report.xlsx")
        assert res_xlsx.status_code == 200
        wb_api = openpyxl.load_workbook(io.BytesIO(res_xlsx.content))
        assert "Cost" in wb_api.sheetnames
    finally:
        db.close()


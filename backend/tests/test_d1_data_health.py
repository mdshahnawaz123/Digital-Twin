"""Tests for Step D1: Data Health, Completeness & Gap Closure Workflow."""

import io
import os
import tempfile
from pathlib import Path

import openpyxl
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.main import app
from app.database import get_db, get_engine
from app.models import (
    Base,
    Project,
    ModelFile,
    Element,
    PropertyRecord,
    SpatialStructure,
    Unit,
    UnitCommercial,
    Job,
)
from app.data_health import calculate_data_health, generate_unit_schedule_template
from app.sample_generator import create_sample_building
from app.unit_register import merge_excel_schedule, import_commercial_data, build_unit_register
from app.worker import run_post_upload_checks_job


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


def test_d1_migration():
    """Verify Alembic migration 5d6e7f8a9b0c upgrade, downgrade, and re-upgrade."""
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    command.stamp(cfg, "4c5d6e7f8a9b")
    command.upgrade(cfg, "head")
    cols = {c["name"] for c in sa.inspect(get_engine()).get_columns("model_files")}
    assert "health_note" in cols

    # Downgrade to 4c5d6e7f8a9b
    command.downgrade(cfg, "4c5d6e7f8a9b")
    cols_down = {c["name"] for c in sa.inspect(get_engine()).get_columns("model_files")}
    assert "health_note" not in cols_down

    # Re-upgrade to head
    command.upgrade(cfg, "head")
    cols_up = {c["name"] for c in sa.inspect(get_engine()).get_columns("model_files")}
    assert "health_note" in cols_up


def test_data_health_traffic_lights_and_georef(db_session):
    """
    Tests model data health computation:
    - Model without rooms -> RED ('No rooms in model...')
    - Model paired with >300m offset (-0002 variant) -> RED ('Misplaced model...')
    - Model with rooms and units -> GREEN ('Model healthy...')
    """
    proj = Project(name="D1 Test Project Health")
    db_session.add(proj)
    db_session.commit()

    # 1. Healthy Model (-0001)
    m1 = ModelFile(
        project_id=proj.id,
        name="Tower 2 West",
        filename="P2001-MDL-XYZ0112-AR-0000001.ifc",
        ifc_path="/tmp/6112_1.ifc",
        sha256="hash_6112_1",
        place_x=100.0,
        place_y=200.0,
    )
    # 2. Misplaced Model (-0002) at 1200m distance
    m2 = ModelFile(
        project_id=proj.id,
        name="Tower 2 East",
        filename="P2001-MDL-XYZ0112-AR-0000002.ifc",
        ifc_path="/tmp/6112_2.ifc",
        sha256="hash_6112_2",
        place_x=1150.0,
        place_y=200.0,  # ~1050m distance
    )
    # 3. Model without rooms
    m3 = ModelFile(
        project_id=proj.id,
        name="Tower 3 Shell",
        filename="P2001-MDL-XYZ0113-AR-0000001.ifc",
        ifc_path="/tmp/6113_1.ifc",
        sha256="hash_6113_1",
        place_x=300.0,
        place_y=200.0,
    )
    db_session.add_all([m1, m2, m3])
    db_session.commit()

    # Add 4 rooms with unit numbers to m1
    for i in range(1, 5):
        guid = f"sp_guid_{i}"
        el = Element(
            model_id=m1.id,
            global_id=guid,
            express_id=100 + i,
            ifc_type="IfcSpace",
            name=f"Room {i}",
            storey="Level 01",
        )
        prop = PropertyRecord(
            model_id=m1.id,
            global_id=guid,
            pset="Identity Data",
            name="Number",
            value_text="T2-01-001",  # all 4 rooms belong to one unit (same key on every room, as in Revit)
        )
        db_session.add(el)
        db_session.add(prop)

    # Register unit for m1
    unit = Unit(
        project_id=proj.id,
        unit_key="T2-01-001",
        sort_key="T2-01-001",
        building="Tower 2",
        storey="Level 01",
        unit_type="2 BED",
        total_area=120.0,
        key_source="model-explicit",
        model_id=m1.id,  # D1b: units are counted per model, not by building name
        member_element_guids='["sp_guid_1", "sp_guid_2", "sp_guid_3", "sp_guid_4"]',
    )
    db_session.add(unit)
    db_session.commit()

    health = calculate_data_health(db_session, proj.id)
    h_map = {h["filename"]: h for h in health}

    # Verify m2 is flagged misplaced (RED)
    assert h_map["P2001-MDL-XYZ0112-AR-0000002.ifc"]["status"] == "red"
    assert h_map["P2001-MDL-XYZ0112-AR-0000002.ifc"]["coordinates_ok"] is False
    assert "Misplaced" in h_map["P2001-MDL-XYZ0112-AR-0000002.ifc"]["status_reason"]
    assert "## 4. Georeferencing" in h_map["P2001-MDL-XYZ0112-AR-0000002.ifc"]["checklist_section"]

    # Verify m3 has 0 rooms (RED)
    assert h_map["P2001-MDL-XYZ0113-AR-0000001.ifc"]["status"] == "red"
    assert h_map["P2001-MDL-XYZ0113-AR-0000001.ifc"]["rooms_count"] == 0
    assert "No rooms" in h_map["P2001-MDL-XYZ0113-AR-0000001.ifc"]["status_reason"]
    assert "Step 1" in h_map["P2001-MDL-XYZ0113-AR-0000001.ifc"]["checklist_section"]

    # Verify m1 is healthy (GREEN)
    assert h_map["P2001-MDL-XYZ0112-AR-0000001.ifc"]["status"] == "green"
    assert h_map["P2001-MDL-XYZ0112-AR-0000001.ifc"]["rooms_count"] == 4
    assert h_map["P2001-MDL-XYZ0112-AR-0000001.ifc"]["rooms_with_unit_number_pct"] == 100.0


def test_excel_schedule_template_generation(db_session):
    """
    Tests dynamic in-memory schedule template generation:
    - Pre-filled known units
    - Per-level placeholder rows for missing towers
    - Sheet structure: Units, Levels, Rules
    """
    proj = Project(name="D1 Template Project")
    db_session.add(proj)
    db_session.commit()

    # Known unit
    u = Unit(
        project_id=proj.id,
        unit_key="T5-02-001",
        sort_key="T5-02-001",
        building="Tower 5",
        storey="Level 02",
        unit_type="1 BED-B",
        internal_area=68.5,
        balcony_area=12.0,
        total_area=80.5,
        key_source="model-explicit",
    )
    # Model without units (Tower 1)
    m = ModelFile(
        project_id=proj.id,
        name="Tower 1",
        filename="Tower1.ifc",
        ifc_path="/tmp/t1.ifc",
        sha256="hash_t1",
    )
    db_session.add_all([u, m])
    db_session.commit()

    # Add storeys for Tower 1
    el1 = Element(model_id=m.id, global_id="s1", express_id=1, ifc_type="IfcBuildingStorey", storey="Level 01")
    el2 = Element(model_id=m.id, global_id="s2", express_id=2, ifc_type="IfcBuildingStorey", storey="Level 02")
    db_session.add_all([el1, el2])
    db_session.commit()

    excel_bytes = generate_unit_schedule_template(db_session, proj.id)
    assert len(excel_bytes) > 1000

    wb = openpyxl.load_workbook(io.BytesIO(excel_bytes))
    assert wb.sheetnames == ["Units", "Levels", "Rules"]

    ws_units = wb["Units"]
    rows = list(ws_units.iter_rows(values_only=True))
    assert rows[0] == (
        "unit_key",
        "building (tower)",
        "level",
        "unit_type",
        "internal_area_m2",
        "balcony_area_m2",
        "total_area_m2",
        "source_note",
    )

    # Check known unit row
    t5_row = next((r for r in rows[1:] if r[0] == "T5-02-001"), None)
    assert t5_row is not None
    assert t5_row[1] == "Tower 5"
    assert t5_row[3] == "1 BED-B"
    assert t5_row[6] == 80.5

    # Check placeholder row for missing Tower 1
    fill_row = next((r for r in rows[1:] if str(r[0]).startswith("<FILL")), None)
    assert fill_row is not None
    assert fill_row[1] == "Tower 1"
    assert "Missing from 3D model" in str(fill_row[7])


def test_excel_to_model_handover_preserves_commercial_status(db_session, tmp_path):
    """
    Excel -> model handover test:
    1. Upload model v1 without rooms -> data health is RED.
    2. Import Excel schedule with unit TX-01-001 (key_source='excel').
    3. Import commercial data committing status='sold', price=1,500,000 for TX-01-001.
    4. Upload model v2 containing rooms with Number='TX-01-001'.
    5. Unit rebuild occurs:
       - Unit TX-01-001 switches to 'model-explicit'.
       - Handover note is stored in model.health_note.
       - Commercial status remains 'sold' with price=1,500,000!
    """
    proj = Project(name="D1 Handover Project")
    db_session.add(proj)
    db_session.commit()

    # 1. Model v1 without rooms
    m1 = ModelFile(
        project_id=proj.id,
        name="Tower X",
        filename="TowerX_v1.ifc",
        ifc_path="/tmp/tx_v1.ifc",
        sha256="hash_tx_v1",
        version=1,
    )
    db_session.add(m1)
    db_session.commit()

    health_v1 = calculate_data_health(db_session, proj.id)
    assert health_v1[0]["status"] == "red"
    assert health_v1[0]["rooms_count"] == 0

    # 2. Import Excel schedule with Excel-only unit
    sched_csv = (
        "unit_key,building (tower),level,unit_type,internal_area_m2,balcony_area_m2,total_area_m2\n"
        "TX-01-001,Tower X,Level 01,2 BED,90,10,100\n"
    )
    sched_res = merge_excel_schedule(db_session, proj.id, sched_csv.encode("utf-8"), "sched.csv")
    assert sched_res["added_excel_only_count"] == 1

    u_excel = db_session.query(Unit).filter(Unit.project_id == proj.id, Unit.unit_key == "TX-01-001").first()
    assert u_excel is not None
    assert u_excel.key_source == "excel"

    # 3. Commit commercial data
    comm_csv = (
        "unit_key,status,price,buyer\n"
        "TX-01-001,sold,1500000,Investor A\n"
    )
    comm_res = import_commercial_data(db_session, proj.id, comm_csv.encode("utf-8"), "comm.csv", mode="commit")
    assert comm_res["status"] == "committed"
    assert comm_res["rows_valid"] == 1

    comm = db_session.query(UnitCommercial).filter(UnitCommercial.project_id == proj.id, UnitCommercial.unit_key == "TX-01-001").first()
    assert comm is not None
    assert comm.status == "sold"
    assert comm.price == 1500000.0

    # 4. Model v2 with room geometry matching TX-01-001
    m2 = ModelFile(
        project_id=proj.id,
        name="Tower X",
        filename="TowerX_v2.ifc",
        ifc_path="/tmp/tx_v2.ifc",
        sha256="hash_tx_v2",
        version=2,
        parent_model_id=m1.id,
    )
    db_session.add(m2)
    db_session.commit()

    # Add room with unit number
    sp_el = Element(
        model_id=m2.id,
        global_id="tx_room_guid_1",
        express_id=201,
        ifc_type="IfcSpace",
        name="Living Room",
        storey="Level 01",
    )
    sp_prop = PropertyRecord(
        model_id=m2.id,
        global_id="tx_room_guid_1",
        pset="Identity Data",
        name="Number",
        value_text="TX-01-001",
    )
    sp_area = PropertyRecord(
        model_id=m2.id,
        global_id="tx_room_guid_1",
        pset="Pset_SpaceCommon",
        name="NetFloorArea",
        value_num=95.0,
    )
    db_session.add_all([sp_el, sp_prop, sp_area])
    db_session.commit()

    # 5. Run post upload checks job
    run_post_upload_checks_job(m2.id, db_session)

    # Verify handover
    u_updated = db_session.query(Unit).filter(Unit.project_id == proj.id, Unit.unit_key == "TX-01-001").first()
    assert u_updated is not None
    assert u_updated.key_source == "model-explicit"

    # Verify commercial status preserved
    comm_updated = db_session.query(UnitCommercial).filter(UnitCommercial.project_id == proj.id, UnitCommercial.unit_key == "TX-01-001").first()
    assert comm_updated is not None
    assert comm_updated.status == "sold"
    assert comm_updated.price == 1500000.0

    # Verify health note
    db_session.refresh(m2)
    assert m2.health_note is not None
    assert "now have room geometry" in m2.health_note


def test_d1_api_endpoints(client, db_session):
    """Tests GET /api/projects/{id}/data-health and template download endpoints."""
    proj = Project(name="D1 API Project")
    db_session.add(proj)
    db_session.commit()

    m = ModelFile(
        project_id=proj.id,
        name="Building 1",
        filename="Bldg1.ifc",
        ifc_path="/tmp/b1.ifc",
        sha256="hash_b1",
    )
    db_session.add(m)
    db_session.commit()

    # Data health endpoint
    r_health = client.get(f"/api/projects/{proj.id}/data-health")
    assert r_health.status_code == 200
    data = r_health.json()
    assert len(data) == 1
    assert data[0]["filename"] == "Bldg1.ifc"
    assert "status" in data[0]

    # Template download endpoint
    r_template = client.get(f"/api/projects/{proj.id}/units/schedule-template.xlsx")
    assert r_template.status_code == 200
    assert r_template.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    wb = openpyxl.load_workbook(io.BytesIO(r_template.content))
    assert "Units" in wb.sheetnames


def test_d1b_reference_is_not_a_unit_number_and_nothing_is_estimated(db_session):
    """D1b review fixes (P2001 results were wrong):
    - Pset_SpaceCommon.Reference ("BALCONY 1489") is not a unit key -> those rooms are not counted as keyed;
    - a model without rooms has "unknown" missing units, never an estimate;
    - a misplaced copy of a model does not inherit that model's units (units are counted per model_id);
    - rooms + Revit Areas but no sellable units -> grey, not green."""
    import json

    from app.unit_register import build_unit_register

    proj = Project(name="D1b")
    db_session.add(proj)
    db_session.commit()
    near = [ModelFile(project_id=proj.id, name=n, filename=f"{n}-0000001.ifc", ifc_path="x", sha256=n, place_x=x, place_y=0.0)
            for n, x in (("tower", 10.0), ("podium", 50.0), ("shell", 80.0))]
    far = ModelFile(project_id=proj.id, name="tower copy", filename="tower-0000002.ifc", ifc_path="x", sha256="far",
                    place_x=1100.0, place_y=0.0)
    db_session.add_all(near + [far])
    db_session.commit()
    tower, podium, shell = near
    rows = []
    # tower: one unit with a Number on both rooms; a balcony carrying only a Reference
    for g, name, num, ref in (("t1", "LIVING", "U-1", "LIVING U-1"), ("t2", "BEDROOM", "U-1", "BEDROOM U-1"),
                              ("t3", "BALCONY", None, "BALCONY 1489")):
        rows.append(Element(model_id=tower.id, global_id=g, express_id=len(rows) + 1, ifc_type="IfcSpace", name=name,
                            storey="L1", building="Tower"))
        rows.append(PropertyRecord(model_id=tower.id, global_id=g, pset="Pset_SpaceCommon", name="Reference", value_text=ref))
        if num:
            rows.append(PropertyRecord(model_id=tower.id, global_id=g, pset="Identity Data", name="Number", value_text=num))
    # podium: plant room + a Revit Area, no units
    for g, cat in (("p1", None), ("p2", "Areas")):
        rows.append(Element(model_id=podium.id, global_id=g, express_id=len(rows) + 1, ifc_type="IfcSpace", name="PUMP",
                            storey="B1", building="Podium"))
        rows.append(PropertyRecord(model_id=podium.id, global_id=g, pset="Pset_SpaceCommon", name="Reference", value_text="PUMP"))
        if cat:
            rows.append(PropertyRecord(model_id=podium.id, global_id=g, pset="Other", name="Category", value_text=cat))
    db_session.add_all(rows)
    db_session.commit()
    import app.unit_rules as rules

    rules.save_mapping(db_session, proj.id, {"number_fields": ["Identity Data.Number"],
                                             "rules": [{"kind": "room_number", "number_pattern": "^U-\\d+$", "building": "Tower"}]})
    build_unit_register(db_session, proj.id)

    h = {x["name"]: x for x in calculate_data_health(db_session, proj.id)}
    assert h["tower"]["rooms_count"] == 3 and h["tower"]["rooms_with_unit_number_count"] == 2
    assert h["tower"]["rooms_with_unit_number_pct"] == 66.7  # the Reference-only balcony is not keyed
    assert h["tower"]["units_explicit"] == 1 and h["tower"]["units_missing"] == 0 and h["tower"]["status"] == "green"
    assert h["tower copy"]["units_explicit"] == 0 and h["tower copy"]["coordinates_ok"] is False
    assert h["tower copy"]["status"] == "red"
    assert h["podium"]["rooms_count"] == 1 and h["podium"]["revit_areas_count"] == 1
    assert h["podium"]["status"] == "grey" and h["podium"]["units_explicit"] == 0
    assert h["shell"]["units_missing"] is None and h["shell"]["units_missing_text"] == "unknown: no rooms in model"
    assert json.dumps(h)  # serialisable for the API

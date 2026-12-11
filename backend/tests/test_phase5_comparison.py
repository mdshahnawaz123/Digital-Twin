import io
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import openpyxl

from app.main import app
from app.database import get_db
from app.models import Base, Project, ModelFile, Element, PropertyRecord
from app.comparison import compare_models, export_comparison_excel


@pytest.fixture
def client_and_db(tmp_path):
    db_file = tmp_path / "test_p5.db"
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


def test_model_version_chain_and_history(client_and_db):
    client, db = client_and_db

    proj = Project(name="Version Test Project", is_confidential=False)
    db.add(proj)
    db.commit()

    # Create v1 model
    m1 = ModelFile(
        project_id=proj.id,
        name="Tower_A",
        filename="Tower_A.ifc",
        ifc_path="fake/1.ifc",
        sha256="sha_v1_fake",
        status="ready",
        version=1,
        is_latest=True,
    )
    db.add(m1)
    db.commit()

    # Upload v2 with same name/stem
    # Mocking upload endpoint behavior by querying versions
    m2 = ModelFile(
        project_id=proj.id,
        name="Tower_A",
        filename="Tower_A.ifc",
        ifc_path="fake/2.ifc",
        sha256="sha_v2_fake",
        status="ready",
        version=2,
        parent_model_id=m1.id,
        is_latest=True,
    )
    m1.is_latest = False
    db.add(m2)
    db.commit()

    # Query versions endpoint
    res = client.get(f"/api/models/{m1.id}/versions")
    assert res.status_code == 200, res.text
    versions = res.json()
    assert len(versions) == 2
    assert versions[0]["version"] == 1
    assert versions[0]["is_latest"] is False
    assert versions[1]["version"] == 2
    assert versions[1]["is_latest"] is True

    # Same endpoint called on v2 returns identical family list
    res2 = client.get(f"/api/models/{m2.id}/versions")
    assert res2.status_code == 200
    assert len(res2.json()) == 2


def test_comparison_engine_with_v1_v2_fixtures(client_and_db):
    client, db = client_and_db

    proj = Project(name="Fixture Comparison Project", is_confidential=False)
    db.add(proj)
    db.commit()

    m1 = ModelFile(
        project_id=proj.id,
        name="Building_Core",
        filename="Building_Core_v1.ifc",
        ifc_path="fake/m1.ifc",
        sha256="sha_m1_1111",
        status="ready",
        version=1,
        is_latest=False,
    )
    m2 = ModelFile(
        project_id=proj.id,
        name="Building_Core",
        filename="Building_Core_v2.ifc",
        ifc_path="fake/m2.ifc",
        sha256="sha_m2_2222",
        status="ready",
        version=2,
        parent_model_id=1,
        is_latest=True,
    )
    db.add_all([m1, m2])
    db.commit()

    # --- Generate v1 Elements and Properties ---
    # 5 Unchanged elements
    for i in range(1, 6):
        guid = f"UNCHANGED_GUID_00{i}"
        e1 = Element(model_id=m1.id, global_id=guid, express_id=i, ifc_type="IfcBeam", name=f"Beam-0{i}")
        e2 = Element(model_id=m2.id, global_id=guid, express_id=i, ifc_type="IfcBeam", name=f"Beam-0{i}")
        p1 = PropertyRecord(model_id=m1.id, global_id=guid, pset="Pset_Dimensions", name="Length", value_text="5.0")
        p2 = PropertyRecord(model_id=m2.id, global_id=guid, pset="Pset_Dimensions", name="Length", value_text="5.0")
        db.add_all([e1, e2, p1, p2])

    # 2 Modified elements:
    # Mod 1: Name changed and structural load property modified
    guid_mod1 = "MODIFIED_GUID_001"
    e1_m1 = Element(model_id=m1.id, global_id=guid_mod1, express_id=101, ifc_type="IfcColumn", name="Column-Old")
    e2_m1 = Element(model_id=m2.id, global_id=guid_mod1, express_id=101, ifc_type="IfcColumn", name="Column-New")
    p1_m1 = PropertyRecord(model_id=m1.id, global_id=guid_mod1, pset="Pset_Structural", name="Load", value_text="100 kN")
    p2_m1 = PropertyRecord(model_id=m2.id, global_id=guid_mod1, pset="Pset_Structural", name="Load", value_text="150 kN")
    db.add_all([e1_m1, e2_m1, p1_m1, p2_m1])

    # Mod 2: Dimension Height changed from 3.0 to 3.5
    guid_mod2 = "MODIFIED_GUID_002"
    e1_m2 = Element(model_id=m1.id, global_id=guid_mod2, express_id=102, ifc_type="IfcWall", name="Wall-Core")
    e2_m2 = Element(model_id=m2.id, global_id=guid_mod2, express_id=102, ifc_type="IfcWall", name="Wall-Core")
    p1_m2 = PropertyRecord(model_id=m1.id, global_id=guid_mod2, pset="Pset_Dimensions", name="Height", value_text="3.0")
    p2_m2 = PropertyRecord(model_id=m2.id, global_id=guid_mod2, pset="Pset_Dimensions", name="Height", value_text="3.5")
    db.add_all([e1_m2, e2_m2, p1_m2, p2_m2])

    # 1 Removed element: Only exists in m1
    guid_rem = "REMOVED_GUID_001"
    e_rem = Element(model_id=m1.id, global_id=guid_rem, express_id=201, ifc_type="IfcWall", name="Partition-Old")
    p_rem = PropertyRecord(model_id=m1.id, global_id=guid_rem, pset="Pset_General", name="Phase", value_text="Temporary")
    db.add_all([e_rem, p_rem])

    # 2 Added elements: Only exist in m2
    guid_add1 = "ADDED_GUID_00001"
    guid_add2 = "ADDED_GUID_00002"
    e_add1 = Element(model_id=m2.id, global_id=guid_add1, express_id=301, ifc_type="IfcDoor", name="Door-Entrance")
    e_add2 = Element(model_id=m2.id, global_id=guid_add2, express_id=302, ifc_type="IfcWindow", name="Window-Exterior")
    db.add_all([e_add1, e_add2])

    db.commit()

    # --- Call Compare API ---
    res = client.get(f"/api/models/compare?base_model_id={m1.id}&target_model_id={m2.id}")
    assert res.status_code == 200, res.text
    data = res.json()

    # Verify Summary counts
    summary = data["summary"]
    assert summary["total_base"] == 8  # 5 unchanged + 2 modified + 1 removed
    assert summary["total_target"] == 9  # 5 unchanged + 2 modified + 2 added
    assert summary["added"] == 2
    assert summary["removed"] == 1
    assert summary["changed"] == 2
    assert summary["unchanged"] == 5

    # Verify specific element diffs
    elements = {e["global_id"]: e for e in data["elements"]}

    # Check Added
    assert elements[guid_add1]["change_type"] == "added"
    assert elements[guid_add2]["change_type"] == "added"

    # Check Removed
    assert elements[guid_rem]["change_type"] == "removed"

    # Check Changed
    mod1_item = elements[guid_mod1]
    assert mod1_item["change_type"] == "changed"
    diff_props = {pd["property_name"]: pd for pd in mod1_item["property_diffs"]}
    assert "Name" in diff_props
    assert diff_props["Name"]["old_value"] == "Column-Old"
    assert diff_props["Name"]["new_value"] == "Column-New"
    assert "Load" in diff_props
    assert diff_props["Load"]["old_value"] == "100 kN"
    assert diff_props["Load"]["new_value"] == "150 kN"

    mod2_item = elements[guid_mod2]
    assert mod2_item["change_type"] == "changed"
    assert len(mod2_item["property_diffs"]) == 1
    assert mod2_item["property_diffs"][0]["property_name"] == "Height"
    assert mod2_item["property_diffs"][0]["old_value"] == "3.0"
    assert mod2_item["property_diffs"][0]["new_value"] == "3.5"


def test_comparison_excel_export(client_and_db):
    client, db = client_and_db

    proj = Project(name="Excel Export Comparison Project", is_confidential=False)
    db.add(proj)
    db.commit()

    m1 = ModelFile(project_id=proj.id, name="Bldg_V1", filename="Bldg_V1.ifc", ifc_path="a.ifc", sha256="s1", status="ready", version=1)
    m2 = ModelFile(project_id=proj.id, name="Bldg_V2", filename="Bldg_V2.ifc", ifc_path="b.ifc", sha256="s2", status="ready", version=2)
    db.add_all([m1, m2])
    db.commit()

    # Add 1 added, 1 removed, 1 changed
    db.add_all([
        Element(model_id=m1.id, global_id="E_REM", express_id=1, ifc_type="IfcWall", name="Old Wall"),
        Element(model_id=m1.id, global_id="E_CHG", express_id=2, ifc_type="IfcDoor", name="Old Door"),
        Element(model_id=m2.id, global_id="E_CHG", express_id=2, ifc_type="IfcDoor", name="New Door"),
        Element(model_id=m2.id, global_id="E_ADD", express_id=3, ifc_type="IfcWindow", name="New Window"),
    ])
    db.commit()

    res = client.get(f"/api/models/compare/export-excel?base_model_id={m1.id}&target_model_id={m2.id}")
    assert res.status_code == 200
    assert "application/vnd.openxmlformats" in res.headers["content-type"]
    excel_bytes = res.content
    assert len(excel_bytes) > 1000

    wb = openpyxl.load_workbook(io.BytesIO(excel_bytes))
    sheet_names = wb.sheetnames
    assert "Comparison Summary" in sheet_names
    assert "Differences" in sheet_names

    ws_diff = wb["Differences"]
    rows = list(ws_diff.iter_rows(values_only=True))
    assert len(rows) >= 4  # Header + 3 diff items
    diff_types = [r[0] for r in rows[1:]]
    assert "ADDED" in diff_types
    assert "REMOVED" in diff_types
    assert "CHANGED" in diff_types

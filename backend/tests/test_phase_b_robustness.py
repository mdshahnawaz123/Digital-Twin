import io
import importlib.util
from pathlib import Path
from fastapi.testclient import TestClient

from app.config import get_repo_root
from app.database import get_session_factory
from app.main import app
from app.models import Project, ModelFile, Element, SpatialStructure, Job
from app.worker import process_model_job, process_next_queued_job

repo_root = get_repo_root()
fixture_gen_path = repo_root / "tests" / "fixtures" / "generators" / "generate_phase_b_fixtures.py"
spec = importlib.util.spec_from_file_location("phase_b_fixtures", str(fixture_gen_path))
phase_b_fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(phase_b_fixtures)

create_ifc2x3_fixture = phase_b_fixtures.create_ifc2x3_fixture
create_mm_fixture = phase_b_fixtures.create_mm_fixture
create_two_buildings_fixture = phase_b_fixtures.create_two_buildings_fixture
create_unassigned_fixture = phase_b_fixtures.create_unassigned_fixture
create_latlong_only_fixture = phase_b_fixtures.create_latlong_only_fixture
create_corrupt_fixture = phase_b_fixtures.create_corrupt_fixture
create_arabic_fixture = phase_b_fixtures.create_arabic_fixture

client = TestClient(app)


def test_ifc2x3_with_epset_mapconversion(tmp_path: Path):
    """Test 1: IFC2X3 file with ePSet_MapConversion is georeferenced with source='ifc'."""
    ifc_file = create_ifc2x3_fixture(tmp_path / "ifc2x3_geo.ifc", with_georef=True)

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        project = Project(name="IFC2X3 Geo Project")
        db.add(project)
        db.commit()

        model = ModelFile(
            project_id=project.id,
            name="Model 2X3",
            filename=ifc_file.name,
            ifc_path=str(ifc_file),
            sha256="dummy_sha_2x3_geo",
            status="uploaded",
        )
        db.add(model)
        db.commit()
        model_id = model.id

        process_model_job(model_id, db)

        m = db.get(ModelFile, model_id)
        assert m.status == "ready"
        assert m.georef_source == "ifc"
        assert m.easting == 500000.0
        assert m.northing == 2000000.0
        assert m.elevation == 12.0
        assert m.crs == "EPSG:3997"
        assert m.scale == 1.0
        assert m.place_x == 0.0
        assert m.place_y == 0.0
        assert m.place_z == 0.0
    finally:
        db.close()


def test_ifc2x3_without_georef(tmp_path: Path):
    """Test 2: IFC2X3 file without georeferencing has source='none' and warning."""
    ifc_file = create_ifc2x3_fixture(tmp_path / "ifc2x3_nogeo.ifc", with_georef=False)

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        project = Project(name="IFC2X3 NoGeo Project")
        db.add(project)
        db.commit()

        model = ModelFile(
            project_id=project.id,
            name="Model 2X3 NoGeo",
            filename=ifc_file.name,
            ifc_path=str(ifc_file),
            sha256="dummy_sha_2x3_nogeo",
            status="uploaded",
        )
        db.add(model)
        db.commit()
        model_id = model.id

        process_model_job(model_id, db)

        m = db.get(ModelFile, model_id)
        assert m.status == "ready"
        assert m.georef_source == "none"
        assert m.place_x == 0.0
        assert m.place_y == 0.0
        assert m.warning_text is not None
        assert "No IfcMapConversion" in m.warning_text
    finally:
        db.close()


def test_millimetre_length_units(tmp_path: Path):
    """Test 3: Millimetre length units scaled to metres (scale=0.001, elevations converted, 120m offset)."""
    ifc_file = create_mm_fixture(tmp_path / "mm.ifc", offset_easting=500120.0)

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        # Create project with existing masterplan origin
        project = Project(
            name="MM Project",
            origin_easting=500000.0,
            origin_northing=2000000.0,
            origin_elevation=0.0,
            origin_crs="EPSG:3997",
        )
        db.add(project)
        db.commit()

        model = ModelFile(
            project_id=project.id,
            name="MM Model",
            filename=ifc_file.name,
            ifc_path=str(ifc_file),
            sha256="dummy_sha_mm",
            status="uploaded",
        )
        db.add(model)
        db.commit()
        model_id = model.id

        process_model_job(model_id, db)

        m = db.get(ModelFile, model_id)
        assert m.status == "ready"
        assert m.georef_source == "ifc"
        assert m.scale == 0.001
        assert m.place_x == 120.0
        assert m.place_y == 0.0

        # Verify storey elevation in DB is 3.0 metres (converted from 3000 mm)
        storey = db.query(SpatialStructure).filter(
            SpatialStructure.model_id == model_id,
            SpatialStructure.kind == "storey"
        ).first()
        assert storey is not None
        assert storey.elevation == 3.0

        # Verify tree endpoint returns 3.0 metres
        res = client.get(f"/api/models/{model_id}/tree")
        assert res.status_code == 200
        tree = res.json()
        assert len(tree) > 0
        # Find storey in tree
        def find_storey(nodes):
            for n in nodes:
                if n["kind"] == "storey":
                    return n
                sub = find_storey(n.get("children", []))
                if sub:
                    return sub
            return None

        storey_node = find_storey(tree)
        assert storey_node is not None
        assert storey_node["elevation"] == 3.0
    finally:
        db.close()


def test_two_buildings_in_one_ifc(tmp_path: Path):
    """Test 4: Two IfcBuildings in one IFC file correctly partitioned into spatial tree and elements."""
    ifc_file = create_two_buildings_fixture(tmp_path / "two_bldgs.ifc")

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        project = Project(name="Multi-Building Project")
        db.add(project)
        db.commit()

        model = ModelFile(
            project_id=project.id,
            name="Two Buildings Model",
            filename=ifc_file.name,
            ifc_path=str(ifc_file),
            sha256="dummy_sha_two_bldgs",
            status="uploaded",
        )
        db.add(model)
        db.commit()
        model_id = model.id

        process_model_job(model_id, db)

        # Check DB buildings
        buildings = db.query(SpatialStructure).filter(
            SpatialStructure.model_id == model_id,
            SpatialStructure.kind == "building",
        ).all()
        assert len(buildings) == 2
        building_names = {b.name for b in buildings}
        assert "Tower North" in building_names
        assert "Tower South" in building_names

        # Check element building assignment
        wall_north = db.query(Element).filter(
            Element.model_id == model_id,
            Element.name == "Wall North 1"
        ).first()
        assert wall_north is not None
        assert wall_north.building == "Tower North"
        assert wall_north.storey == "North L1"

        wall_south = db.query(Element).filter(
            Element.model_id == model_id,
            Element.name == "Wall South 1"
        ).first()
        assert wall_south is not None
        assert wall_south.building == "Tower South"
        assert wall_south.storey == "South L1"

        # Check tree endpoint returns both buildings
        res = client.get(f"/api/models/{model_id}/tree")
        assert res.status_code == 200
        tree = res.json()
        assert len(tree) > 0
        site_node = tree[0]
        assert site_node["kind"] == "site"
        bldg_children = site_node.get("children", [])
        assert len(bldg_children) == 2
        tree_bldg_names = {b["name"] for b in bldg_children}
        assert "Tower North" in tree_bldg_names
        assert "Tower South" in tree_bldg_names
    finally:
        db.close()


def test_unassigned_elements_and_space_without_geometry(tmp_path: Path):
    """Test 5: Unassigned elements (in building directly) are grouped under 'Unassigned' node; space without geometry converts cleanly."""
    ifc_file = create_unassigned_fixture(tmp_path / "unassigned.ifc")

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        project = Project(name="Unassigned Project")
        db.add(project)
        db.commit()

        model = ModelFile(
            project_id=project.id,
            name="Unassigned Model",
            filename=ifc_file.name,
            ifc_path=str(ifc_file),
            sha256="dummy_sha_unassigned",
            status="uploaded",
        )
        db.add(model)
        db.commit()
        model_id = model.id

        process_model_job(model_id, db)

        m = db.get(ModelFile, model_id)
        assert m.status == "ready"

        # Check unassigned element in DB
        wall_bldg = db.query(Element).filter(
            Element.model_id == model_id,
            Element.name == "Wall Direct In Building"
        ).first()
        assert wall_bldg is not None
        assert wall_bldg.storey_global_id is None

        # Check tree API returns unassigned node
        res = client.get(f"/api/models/{model_id}/tree")
        assert res.status_code == 200
        tree = res.json()

        def find_kind(nodes, kind):
            for n in nodes:
                if n["kind"] == kind:
                    return n
                sub = find_kind(n.get("children", []), kind)
                if sub:
                    return sub
            return None

        unassigned_node = find_kind(tree, "unassigned")
        assert unassigned_node is not None
        assert unassigned_node["name"] == "Unassigned"
        assert unassigned_node["element_count"] >= 1
        assert wall_bldg.express_id in unassigned_node["express_ids"]
    finally:
        db.close()


def test_latlong_only_site(tmp_path: Path):
    """Test 6: Site with only GPS lat/long has georef_source='none' with lat/long in warning and no auto-conversion."""
    ifc_file = create_latlong_only_fixture(tmp_path / "latlong.ifc", lat=(25, 12, 10, 0), long=(55, 18, 20, 0))

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        project = Project(name="GPS Project")
        db.add(project)
        db.commit()

        model = ModelFile(
            project_id=project.id,
            name="GPS Model",
            filename=ifc_file.name,
            ifc_path=str(ifc_file),
            sha256="dummy_sha_gps",
            status="uploaded",
        )
        db.add(model)
        db.commit()
        model_id = model.id

        process_model_job(model_id, db)

        m = db.get(ModelFile, model_id)
        assert m.status == "ready"
        assert m.georef_source == "none"
        assert m.place_x == 0.0
        assert m.place_y == 0.0
        assert m.latitude is not None
        assert m.longitude is not None
        assert abs(m.latitude - 25.202778) < 0.001
        assert abs(m.longitude - 55.305556) < 0.001
        assert m.warning_text is not None
        assert "GPS coordinates" in m.warning_text
        assert "Lat:" in m.warning_text
    finally:
        db.close()


def test_corrupt_ifc_fails_gracefully(tmp_path: Path):
    """Test 7: Corrupt IFC file marks job and model 'failed' with error_text, and server/worker remain healthy."""
    ifc_file = create_corrupt_fixture(tmp_path / "corrupt.ifc")

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        project = Project(name="Corrupt Test Project")
        db.add(project)
        db.commit()

        # Job 1: Corrupt file
        model1 = ModelFile(
            project_id=project.id,
            name="Corrupt Model",
            filename=ifc_file.name,
            ifc_path=str(ifc_file),
            sha256="dummy_sha_corrupt",
            status="uploaded",
        )
        db.add(model1)
        db.commit()

        job1 = Job(model_id=model1.id, kind="process_ifc", status="queued")
        db.add(job1)
        db.commit()

        # Process Job 1
        processed = process_next_queued_job()
        assert processed is True

        db.refresh(model1)
        db.refresh(job1)
        assert model1.status == "failed"
        assert model1.error_text is not None and len(model1.error_text) > 0
        assert job1.status == "failed"

        # Job 2: Valid IFC2X3 file afterwards to verify worker remains healthy
        valid_ifc = create_ifc2x3_fixture(tmp_path / "valid_after_corrupt.ifc", with_georef=True)
        model2 = ModelFile(
            project_id=project.id,
            name="Valid Model",
            filename=valid_ifc.name,
            ifc_path=str(valid_ifc),
            sha256="dummy_sha_valid_after",
            status="uploaded",
        )
        db.add(model2)
        db.commit()

        job2 = Job(model_id=model2.id, kind="process_ifc", status="queued")
        db.add(job2)
        db.commit()

        processed2 = process_next_queued_job()
        assert processed2 is True

        db.refresh(model2)
        db.refresh(job2)
        assert model2.status == "ready"
        assert job2.status == "completed"
    finally:
        db.close()


def test_non_ascii_arabic_text_and_live_import(tmp_path: Path):
    """Test 8: Arabic non-ASCII space and building names round-trip in DB, tree API, and live-import matches 'وحدة 101'."""
    ifc_file = create_arabic_fixture(tmp_path / "arabic.ifc")

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        project = Project(name="مشروع دبي التجريبي")
        db.add(project)
        db.commit()

        model = ModelFile(
            project_id=project.id,
            name="نموذج الأمل",
            filename=ifc_file.name,
            ifc_path=str(ifc_file),
            sha256="dummy_sha_arabic",
            status="uploaded",
        )
        db.add(model)
        db.commit()
        model_id = model.id

        process_model_job(model_id, db)

        m = db.get(ModelFile, model_id)
        assert m.status == "ready"

        # Check DB spatial names
        spaces = db.query(SpatialStructure).filter(
            SpatialStructure.model_id == model_id,
            SpatialStructure.kind == "space",
        ).all()
        space_names = {s.name for s in spaces}
        assert "وحدة 101" in space_names
        assert "وحدة 102" in space_names

        # Check tree API
        res = client.get(f"/api/models/{model_id}/tree")
        assert res.status_code == 200
        tree_text = res.text
        assert "وحدة 101" in tree_text
        assert "وحدة 102" in tree_text
        assert "برج الأمل" in tree_text

        # Live import CSV with Arabic space names
        csv_data = (
            "SpaceName,Status,Price_AED\n"
            "وحدة 101,Available,1500000\n"
            "وحدة 102,Sold,1800000\n"
        ).encode("utf-8")

        import_res = client.post(
            f"/api/projects/{project.id}/live-import",
            data={
                "key_col": "SpaceName",
                "key_type": "Space name",
                "model_id": str(model_id),
            },
            files={"file": ("sales_arabic.csv", io.BytesIO(csv_data), "text/csv")},
        )
        assert import_res.status_code == 200
        import_data = import_res.json()
        assert import_data["matched_count"] == 2
        assert import_data["unmatched_count"] == 0
        assert import_data["ambiguous_count"] == 0

        # Query live values for Status
        status_res = client.get(
            f"/api/projects/{project.id}/property-values?pset=Live&name=Status"
        )
        assert status_res.status_code == 200
        items = status_res.json()
        assert len(items) == 2
        values = {it["value"] for it in items}
        assert "Available" in values
        assert "Sold" in values
    finally:
        db.close()

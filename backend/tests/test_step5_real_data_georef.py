import ifcopenshell
import ifcopenshell.api
import pytest
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.database import get_session_factory
from app.models import Project, ModelFile, SpatialStructure, Element
from app.worker import process_model_job, extract_ifc_georeferencing

client = TestClient(app)


def create_shared_coords_ifc(filepath: Path, x_mm: float, y_mm: float, z_mm: float, rot_deg: float = 0.0) -> Path:
    """Create a minimal IFC file with IfcSite.ObjectPlacement carrying Revit shared coordinates in mm."""
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="Project")
    ifcopenshell.api.run("unit.assign_unit", model, length={"is_metric": True, "raw": "MILLIMETERS"})

    context = ifcopenshell.api.run("context.add_context", model, context_type="Model")
    body = ifcopenshell.api.run(
        "context.add_context",
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=context,
    )

    site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="Default")
    bldg = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="")
    storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Level 01")

    # Set site placement in mm
    import math
    rad = math.radians(rot_deg)
    dx = math.cos(rad)
    dy = math.sin(rad)
    site_placement = model.createIfcLocalPlacement(
        None,
        model.createIfcAxis2Placement3D(
            model.createIfcCartesianPoint((float(x_mm), float(y_mm), float(z_mm))),
            model.createIfcDirection((0.0, 0.0, 1.0)),
            model.createIfcDirection((dx, dy, 0.0)),
        ),
    )
    site.ObjectPlacement = site_placement

    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[bldg])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=bldg, products=[storey])

    wall = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcWall", name="Wall 1")
    rep = ifcopenshell.api.run("geometry.add_wall_representation", model, context=body, length=5000.0, height=3000.0, thickness=200.0)
    ifcopenshell.api.run("geometry.assign_representation", model, product=wall, representation=rep)
    ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=[wall])

    model.write(str(filepath))
    return filepath


def create_multi_unnamed_buildings_ifc(filepath: Path) -> Path:
    """Create an IFC with 3 unnamed buildings and storeys with identical names ('Level 01', 'Level 02')."""
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="Multi Project")
    ifcopenshell.api.run("unit.assign_unit", model, length={"is_metric": True, "raw": "MILLIMETERS"})

    context = ifcopenshell.api.run("context.add_context", model, context_type="Model")
    body = ifcopenshell.api.run(
        "context.add_context",
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=context,
    )

    # 3 sites named 'Default' (like Revit export)
    for i in range(1, 4):
        site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="Default")
        bldg = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="")  # unnamed
        st1 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Level 01")
        st1.Elevation = float(0.0)
        st2 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Level 02")
        st2.Elevation = float(3600.0 * i)

        ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])
        ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[bldg])
        ifcopenshell.api.run("aggregate.assign_object", model, relating_object=bldg, products=[st1, st2])

        wall = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcWall", name=f"Wall B{i}")
        rep = ifcopenshell.api.run("geometry.add_wall_representation", model, context=body, length=4000.0, height=3000.0, thickness=200.0)
        ifcopenshell.api.run("geometry.assign_representation", model, product=wall, representation=rep)
        ifcopenshell.api.run("spatial.assign_container", model, relating_structure=st1, products=[wall])

    model.write(str(filepath))
    return filepath


def test_site_placement_georeferencing_and_overlap(tmp_path: Path):
    """Step 1 verification: Two models with identical Revit shared coordinates share project origin and overlap."""
    ifc1 = create_shared_coords_ifc(tmp_path / "model1.ifc", 481559608.0, 2761729448.0, 10000.0)
    ifc2 = create_shared_coords_ifc(tmp_path / "model2.ifc", 481559608.0, 2761729448.0, 10000.0)

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        project = Project(name="Shared Coords Project")
        db.add(project)
        db.commit()

        m1 = ModelFile(
            project_id=project.id,
            name="Model 1",
            filename=ifc1.name,
            ifc_path=str(ifc1),
            sha256="sha_shared_1",
            status="uploaded",
        )
        db.add(m1)
        db.commit()

        # Process Model 1
        process_model_job(m1.id, db)
        db.refresh(m1)
        db.refresh(project)

        assert m1.status == "ready"
        assert m1.georef_source == "site_placement"
        assert project.origin_easting == pytest.approx(481559.608, 0.01)
        assert project.origin_northing == pytest.approx(2761729.448, 0.01)
        assert project.origin_elevation == pytest.approx(10.0, 0.01)

        m2 = ModelFile(
            project_id=project.id,
            name="Model 2",
            filename=ifc2.name,
            ifc_path=str(ifc2),
            sha256="sha_shared_2",
            status="uploaded",
        )
        db.add(m2)
        db.commit()

        # Process Model 2
        process_model_job(m2.id, db)
        db.refresh(m2)

        assert m2.status == "ready"
        assert m2.georef_source == "site_placement"

        # Both models must have identical placement offsets since they share exact same coordinates
        assert m1.place_x == pytest.approx(m2.place_x, abs=1e-3)
        assert m1.place_y == pytest.approx(m2.place_y, abs=1e-3)
        assert m1.place_z == pytest.approx(m2.place_z, abs=1e-3)
        assert m1.place_rot_deg == pytest.approx(m2.place_rot_deg, abs=1e-3)

    finally:
        db.close()


def test_spatial_tree_consolidation_and_naming(tmp_path: Path):
    """Step 2 verification: Multi-building files group under file node, name unnamed buildings with levels and elev range, keep identical storey names separate."""
    ifc_multi = create_multi_unnamed_buildings_ifc(tmp_path / "multi_bldg.ifc")

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        project = Project(name="Consolidation Project")
        db.add(project)
        db.commit()

        model = ModelFile(
            project_id=project.id,
            name="Multi Model",
            filename=ifc_multi.name,
            ifc_path=str(ifc_multi),
            sha256="sha_multi_1",
            status="uploaded",
        )
        db.add(model)
        db.commit()

        process_model_job(model.id, db)

        # Query tree API
        res = client.get(f"/api/models/{model.id}/tree")
        assert res.status_code == 200
        tree = res.json()

        # Exactly 1 top-level node: the file node
        assert len(tree) == 1, f"Expected 1 top-level file node, got {len(tree)}"
        file_node = tree[0]
        assert file_node["kind"] == "file"
        assert file_node["name"] == ifc_multi.name

        # Children are the 3 consolidated buildings
        bldg_children = file_node["children"]
        assert len(bldg_children) == 3

        # Check building names follow "Building <n> (<storey count> levels, <elevation range>)"
        for idx, bldg in enumerate(bldg_children, 1):
            assert bldg["kind"] == "building"
            assert bldg["name"].startswith(f"Building {idx} (2 levels, ")
            assert "m" in bldg["name"]
            # Under each building, storeys with identical names ('Level 01', 'Level 02') exist separately
            storey_children = bldg["children"]
            assert len(storey_children) == 2
            storey_names = [st["name"] for st in storey_children]
            assert "Level 01" in storey_names
            assert "Level 02" in storey_names

        # Check DB Element building assignment
        elements = db.query(Element).filter(Element.model_id == model.id, Element.ifc_type == "IfcWall").all()
        assert len(elements) == 3
        for idx, elem in enumerate(elements, 1):
            assert elem.building.startswith(f"Building {idx}")
            assert elem.storey == "Level 01"

    finally:
        db.close()

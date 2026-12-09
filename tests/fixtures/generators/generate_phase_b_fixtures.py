"""Generators for Phase B IFC Robustness Fixtures using ifcopenshell.api."""

import math
from pathlib import Path
from typing import Optional, Tuple
import ifcopenshell
import ifcopenshell.api


def setup_owner_history_ifc2x3(model: ifcopenshell.file):
    """IFC2X3 requires person, organisation and application to create owner history."""
    person = ifcopenshell.api.run("owner.add_person", model)
    org = ifcopenshell.api.run("owner.add_organisation", model)
    ifcopenshell.api.run("owner.add_person_and_organisation", model, person=person, organisation=org)
    ifcopenshell.api.run("owner.add_application", model)


def create_ifc2x3_fixture(filepath: Path, with_georef: bool = True) -> Path:
    """Creates an IFC2X3 file with optional ePSet_MapConversion on IfcSite."""
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    model = ifcopenshell.api.run("project.create_file", version="IFC2X3")
    setup_owner_history_ifc2x3(model)

    project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="IFC2X3 Project")
    ifcopenshell.api.run("unit.assign_unit", model, length={"is_metric": True, "raw": "METERS"})

    context = ifcopenshell.api.run("context.add_context", model, context_type="Model")
    body = ifcopenshell.api.run(
        "context.add_context",
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=context,
    )

    site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="Site 2X3")
    bldg = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="Building 2X3")
    storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Level 1")

    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[bldg])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=bldg, products=[storey])

    wall = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcWall", name="Wall 2X3")
    rep = ifcopenshell.api.run("geometry.add_wall_representation", model, context=body, length=8.0, height=3.0, thickness=0.2)
    ifcopenshell.api.run("geometry.assign_representation", model, product=wall, representation=rep)
    ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=[wall])

    if with_georef:
        pset_map = ifcopenshell.api.run("pset.add_pset", model, product=site, name="ePSet_MapConversion")
        ifcopenshell.api.run("pset.edit_pset", model, pset=pset_map, properties={
            "Eastings": 500000.0,
            "Northings": 2000000.0,
            "OrthogonalHeight": 12.0,
            "XAxisAbscissa": 1.0,
            "XAxisOrdinate": 0.0,
            "Scale": 1.0,
        })
        pset_crs = ifcopenshell.api.run("pset.add_pset", model, product=site, name="ePSet_ProjectedCRS")
        ifcopenshell.api.run("pset.edit_pset", model, pset=pset_crs, properties={"Name": "EPSG:3997"})

    model.write(str(filepath))
    return filepath


def create_mm_fixture(filepath: Path, offset_easting: float = 500120.0) -> Path:
    """Creates an IFC4 file with millimetre length units and 120m Easting offset."""
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="MM Project")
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

    site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="MM Site")
    bldg = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="MM Building")
    storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Level 1")
    storey.Elevation = 3000.0  # 3000 mm = 3 m

    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[bldg])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=bldg, products=[storey])

    wall = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcWall", name="Wall MM")
    # Length 10000 mm = 10 m, height 3000 mm = 3 m, thickness 200 mm = 0.2 m
    rep = ifcopenshell.api.run("geometry.add_wall_representation", model, context=body, length=10000.0, height=3000.0, thickness=200.0)
    ifcopenshell.api.run("geometry.assign_representation", model, product=wall, representation=rep)
    ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=[wall])

    # Georeferencing: 120m Easting offset (MapConversion is in map units = metres)
    ifcopenshell.api.run("georeference.add_georeferencing", model, ifc_class="IfcMapConversion")
    map_conv = model.by_type("IfcMapConversion")[0]
    map_conv.Eastings = offset_easting
    map_conv.Northings = 2000000.0
    map_conv.OrthogonalHeight = 0.0
    map_conv.XAxisAbscissa = 1.0
    map_conv.XAxisOrdinate = 0.0
    map_conv.Scale = 1.0

    crs = model.by_type("IfcProjectedCRS")[0]
    crs.Name = "EPSG:3997"

    model.write(str(filepath))
    return filepath


def create_two_buildings_fixture(filepath: Path) -> Path:
    """Creates a single IFC file containing TWO IfcBuildings."""
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="Multi-Building Project")
    ifcopenshell.api.run("unit.assign_unit", model, length={"is_metric": True, "raw": "METERS"})

    context = ifcopenshell.api.run("context.add_context", model, context_type="Model")
    body = ifcopenshell.api.run(
        "context.add_context",
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=context,
    )

    site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="Shared Site")
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])

    # Building 1: Tower North
    bldg_a = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="Tower North")
    storey_a1 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="North L1")
    storey_a1.Elevation = 0.0
    storey_a2 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="North L2")
    storey_a2.Elevation = 3.5

    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[bldg_a])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=bldg_a, products=[storey_a1, storey_a2])

    wall_a1 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcWall", name="Wall North 1")
    rep_a1 = ifcopenshell.api.run("geometry.add_wall_representation", model, context=body, length=10.0, height=3.0, thickness=0.2)
    ifcopenshell.api.run("geometry.assign_representation", model, product=wall_a1, representation=rep_a1)
    ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey_a1, products=[wall_a1])

    wall_a2 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcWall", name="Wall North 2")
    rep_a2 = ifcopenshell.api.run("geometry.add_wall_representation", model, context=body, length=10.0, height=3.0, thickness=0.2)
    ifcopenshell.api.run("geometry.assign_representation", model, product=wall_a2, representation=rep_a2)
    ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey_a2, products=[wall_a2])

    space_a1 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSpace", name="Unit N101")
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=storey_a1, products=[space_a1])

    # Building 2: Tower South
    bldg_b = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="Tower South")
    storey_b1 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="South L1")
    storey_b1.Elevation = 0.0
    storey_b2 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="South L2")
    storey_b2.Elevation = 3.5

    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[bldg_b])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=bldg_b, products=[storey_b1, storey_b2])

    wall_b1 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcWall", name="Wall South 1")
    rep_b1 = ifcopenshell.api.run("geometry.add_wall_representation", model, context=body, length=10.0, height=3.0, thickness=0.2)
    ifcopenshell.api.run("geometry.assign_representation", model, product=wall_b1, representation=rep_b1)
    ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey_b1, products=[wall_b1])

    space_b1 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSpace", name="Unit S101")
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=storey_b1, products=[space_b1])

    # Georeferencing
    ifcopenshell.api.run("georeference.add_georeferencing", model, ifc_class="IfcMapConversion")
    map_conv = model.by_type("IfcMapConversion")[0]
    map_conv.Eastings = 500000.0
    map_conv.Northings = 2000000.0
    map_conv.OrthogonalHeight = 0.0
    map_conv.XAxisAbscissa = 1.0
    map_conv.XAxisOrdinate = 0.0

    crs = model.by_type("IfcProjectedCRS")[0]
    crs.Name = "EPSG:3997"

    model.write(str(filepath))
    return filepath


def create_unassigned_fixture(filepath: Path) -> Path:
    """Creates an IFC with an element directly under IfcBuilding and an IfcSpace without geometry."""
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="Unassigned Project")
    ifcopenshell.api.run("unit.assign_unit", model, length={"is_metric": True, "raw": "METERS"})

    context = ifcopenshell.api.run("context.add_context", model, context_type="Model")
    body = ifcopenshell.api.run(
        "context.add_context",
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=context,
    )

    site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="Site")
    bldg = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="Building")
    storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Level 1")

    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[bldg])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=bldg, products=[storey])

    # Element 1: Normal wall in storey
    wall_storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcWall", name="Wall In Storey")
    rep1 = ifcopenshell.api.run("geometry.add_wall_representation", model, context=body, length=5.0, height=3.0, thickness=0.2)
    ifcopenshell.api.run("geometry.assign_representation", model, product=wall_storey, representation=rep1)
    ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=[wall_storey])

    # Element 2: Element directly contained in Building (NOT in any storey!)
    wall_building = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcWall", name="Wall Direct In Building")
    rep2 = ifcopenshell.api.run("geometry.add_wall_representation", model, context=body, length=5.0, height=3.0, thickness=0.2)
    ifcopenshell.api.run("geometry.assign_representation", model, product=wall_building, representation=rep2)
    ifcopenshell.api.run("spatial.assign_container", model, relating_structure=bldg, products=[wall_building])

    # Element 3: IfcSpace WITHOUT any geometry representation
    space_no_geom = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSpace", name="Space Without Geometry")
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=storey, products=[space_no_geom])

    model.write(str(filepath))
    return filepath


def create_latlong_only_fixture(filepath: Path, lat: Tuple[int, int, int, int] = (25, 12, 10, 0), long: Tuple[int, int, int, int] = (55, 18, 20, 0)) -> Path:
    """Creates an IFC with only RefLatitude/RefLongitude on IfcSite (no map conversion)."""
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="LatLong Project")
    ifcopenshell.api.run("unit.assign_unit", model, length={"is_metric": True, "raw": "METERS"})

    site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="GPS Site")
    site.RefLatitude = lat
    site.RefLongitude = long
    site.RefElevation = 5.0

    bldg = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="GPS Building")
    storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Level 1")

    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[bldg])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=bldg, products=[storey])

    model.write(str(filepath))
    return filepath


def create_corrupt_fixture(filepath: Path) -> Path:
    """Creates a corrupt/truncated IFC file."""
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)
    corrupt_content = "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('Corrupted IFC test'),'2;1');\nFILE_NAME('corrupt.ifc"
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(corrupt_content)
    return filepath


def create_arabic_fixture(filepath: Path) -> Path:
    """Creates an IFC file with Arabic non-ASCII names for spaces and building."""
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="مشروع دبي")
    ifcopenshell.api.run("unit.assign_unit", model, length={"is_metric": True, "raw": "METERS"})

    context = ifcopenshell.api.run("context.add_context", model, context_type="Model")
    body = ifcopenshell.api.run(
        "context.add_context",
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=context,
    )

    site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="الموقع العام")
    bldg = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="برج الأمل")
    storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="الطابق الأول")

    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[bldg])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=bldg, products=[storey])

    wall = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcWall", name="جدار 1")
    rep = ifcopenshell.api.run("geometry.add_wall_representation", model, context=body, length=8.0, height=3.0, thickness=0.2)
    ifcopenshell.api.run("geometry.assign_representation", model, product=wall, representation=rep)
    ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=[wall])

    space1 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSpace", name="وحدة 101")
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=storey, products=[space1])

    space2 = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSpace", name="وحدة 102")
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=storey, products=[space2])

    pset1 = ifcopenshell.api.run("pset.add_pset", model, product=space1, name="MP_Unit")
    ifcopenshell.api.run("pset.edit_pset", model, pset=pset1, properties={"UnitType": "2BR", "Bedrooms": 2})

    pset2 = ifcopenshell.api.run("pset.add_pset", model, product=space2, name="MP_Unit")
    ifcopenshell.api.run("pset.edit_pset", model, pset=pset2, properties={"UnitType": "1BR", "Bedrooms": 1})

    model.write(str(filepath))
    return filepath

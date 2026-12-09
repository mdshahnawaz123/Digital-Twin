#!/usr/bin/env python3
"""Masterplan Twin - Large Masterplan Generator.

Generates realistic, scale-test IFC models for masterplan twin testing:
- MEDIUM: 5 buildings x 20 storeys x 10 units = 1,000 units (~3,500 elements)
- LARGE: 20 buildings x 30 storeys x 12 units = 7,200 units (~25,000 elements)
- SINGLE-FILE LARGE: 20 buildings x 30 storeys x 12 units in a single IFC file
"""

import argparse
import sys
import time
from pathlib import Path
from typing import Dict, Any, List

import ifcopenshell
import ifcopenshell.api


def create_building_content(
    model: ifcopenshell.file,
    site: ifcopenshell.entity_instance,
    building_name: str,
    bldg_idx: int,
    num_storeys: int,
    units_per_storey: int,
    body_context: ifcopenshell.entity_instance,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
) -> ifcopenshell.entity_instance:
    """Creates an IfcBuilding with storeys, walls, slabs, and IfcSpace units with MP_Unit properties."""
    bldg = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name=building_name)
    bldg.ElevationOfRefHeight = 0.0
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[bldg])

    for s_idx in range(num_storeys):
        floor_num = s_idx + 1
        storey_name = f"Level {floor_num:02d}"
        storey_elevation = round(s_idx * 3.5, 2)

        storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name=storey_name)
        storey.Elevation = storey_elevation
        ifcopenshell.api.run("aggregate.assign_object", model, relating_object=bldg, products=[storey])

        # Floor Slab
        slab = ifcopenshell.api.run(
            "root.create_entity", model, ifc_class="IfcSlab", name=f"{building_name} Slab L{floor_num:02d}"
        )
        ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=[slab])

        # Walls (Exterior Envelope)
        wall_names = [f"Wall North L{floor_num:02d}", f"Wall South L{floor_num:02d}"]
        for w_name in wall_names:
            wall = ifcopenshell.api.run(
                "root.create_entity", model, ifc_class="IfcWall", name=f"{building_name} {w_name}"
            )
            rep = ifcopenshell.api.run(
                "geometry.add_wall_representation",
                model,
                context=body_context,
                length=30.0,
                height=3.2,
                thickness=0.3,
            )
            ifcopenshell.api.run("geometry.assign_representation", model, product=wall, representation=rep)
            ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=[wall])

        # Spaces (Units) with MP_Unit property sets
        for u_idx in range(units_per_storey):
            unit_idx = u_idx + 1
            unit_name = f"Unit {floor_num:02d}{unit_idx:02d}"

            # Distribute unit types realistic for real estate
            if u_idx < int(units_per_storey * 0.3):
                utype, beds, area, price = "1BR", 1, 65.0, 950000 + (floor_num * 15000)
            elif u_idx < int(units_per_storey * 0.7):
                utype, beds, area, price = "2BR", 2, 95.0, 1450000 + (floor_num * 20000)
            elif u_idx < int(units_per_storey * 0.9):
                utype, beds, area, price = "3BR", 3, 145.0, 2100000 + (floor_num * 30000)
            else:
                utype, beds, area, price = "Penthouse", 4, 230.0, 3600000 + (floor_num * 50000)

            space = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSpace", name=unit_name)
            ifcopenshell.api.run("aggregate.assign_object", model, relating_object=storey, products=[space])

            pset = ifcopenshell.api.run("pset.add_pset", model, product=space, name="MP_Unit")
            ifcopenshell.api.run(
                "pset.edit_pset",
                model,
                pset=pset,
                properties={
                    "UnitType": utype,
                    "Bedrooms": beds,
                    "SaleableArea": float(area),
                    "Floor": floor_num,
                    "Price_AED": float(price),
                },
            )

    return bldg


def generate_single_file_masterplan(
    output_path: Path,
    num_buildings: int,
    num_storeys: int,
    units_per_storey: int,
    origin_easting: float = 500000.0,
    origin_northing: float = 2000000.0,
) -> Dict[str, Any]:
    """Generates a single IFC file containing all N buildings under one georeferenced site."""
    t0 = time.time()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run(
        "root.create_entity", model, ifc_class="IfcProject", name="Single-File Masterplan"
    )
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

    site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="Masterplan Site")
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])

    # Georeferencing
    ifcopenshell.api.run("georeference.add_georeferencing", model, ifc_class="IfcMapConversion")
    map_conv = model.by_type("IfcMapConversion")[0]
    map_conv.Eastings = origin_easting
    map_conv.Northings = origin_northing
    map_conv.OrthogonalHeight = 0.0
    map_conv.XAxisAbscissa = 1.0
    map_conv.XAxisOrdinate = 0.0
    map_conv.Scale = 1.0

    crs = model.by_type("IfcProjectedCRS")[0]
    crs.Name = "EPSG:3997"

    cols = 5
    for b_idx in range(num_buildings):
        col = b_idx % cols
        row = b_idx // cols
        bldg_name = f"Building {b_idx + 1:02d}"
        create_building_content(
            model=model,
            site=site,
            building_name=bldg_name,
            bldg_idx=b_idx,
            num_storeys=num_storeys,
            units_per_storey=units_per_storey,
            body_context=body,
            origin_x=col * 60.0,
            origin_y=row * 60.0,
        )

    model.write(str(output_path))
    elapsed = time.time() - t0
    filesize_bytes = output_path.stat().st_size
    element_count = len(model.by_type("IfcRoot"))

    return {
        "path": str(output_path),
        "filesize_bytes": filesize_bytes,
        "element_count": element_count,
        "generation_time_s": round(elapsed, 2),
        "num_buildings": num_buildings,
        "num_storeys": num_storeys,
        "units_per_storey": units_per_storey,
        "total_units": num_buildings * num_storeys * units_per_storey,
    }


def generate_multi_file_masterplan(
    output_dir: Path,
    num_buildings: int,
    num_storeys: int,
    units_per_storey: int,
    origin_easting: float = 500000.0,
    origin_northing: float = 2000000.0,
) -> List[Dict[str, Any]]:
    """Generates N separate georeferenced IFC files, one for each building."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    results = []
    cols = 5
    for b_idx in range(num_buildings):
        t0 = time.time()
        bldg_name = f"Building_{b_idx + 1:02d}"
        filepath = output_dir / f"{bldg_name}.ifc"

        col = b_idx % cols
        row = b_idx // cols
        easting = origin_easting + (col * 60.0)
        northing = origin_northing + (row * 60.0)

        model = ifcopenshell.api.run("project.create_file", version="IFC4")
        project = ifcopenshell.api.run(
            "root.create_entity", model, ifc_class="IfcProject", name=f"{bldg_name} Project"
        )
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

        site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name=f"{bldg_name} Site")
        ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])

        create_building_content(
            model=model,
            site=site,
            building_name=f"Building {b_idx + 1:02d}",
            bldg_idx=b_idx,
            num_storeys=num_storeys,
            units_per_storey=units_per_storey,
            body_context=body,
        )

        # Georeferencing: map conversion to masterplan world coordinates
        ifcopenshell.api.run("georeference.add_georeferencing", model, ifc_class="IfcMapConversion")
        map_conv = model.by_type("IfcMapConversion")[0]
        map_conv.Eastings = easting
        map_conv.Northings = northing
        map_conv.OrthogonalHeight = 0.0
        map_conv.XAxisAbscissa = 1.0
        map_conv.XAxisOrdinate = 0.0
        map_conv.Scale = 1.0

        crs = model.by_type("IfcProjectedCRS")[0]
        crs.Name = "EPSG:3997"

        model.write(str(filepath))
        elapsed = time.time() - t0
        filesize_bytes = filepath.stat().st_size
        element_count = len(model.by_type("IfcRoot"))

        results.append({
            "path": str(filepath),
            "building": bldg_name,
            "filesize_bytes": filesize_bytes,
            "element_count": element_count,
            "generation_time_s": round(elapsed, 2),
            "easting": easting,
            "northing": northing,
        })

    return results


def main():
    parser = argparse.ArgumentParser(description="Masterplan Twin - Large Masterplan IFC Generator")
    parser.add_argument(
        "--preset",
        choices=["medium", "large"],
        default="medium",
        help="Preset size: medium (5x20x10) or large (20x30x12)",
    )
    parser.add_argument("--single-file", action="store_true", help="Generate all buildings in one single IFC file")
    parser.add_argument("--output-dir", type=str, default="./generated_masterplans", help="Output directory")
    parser.add_argument("--buildings", type=int, default=None, help="Override number of buildings")
    parser.add_argument("--storeys", type=int, default=None, help="Override storeys per building")
    parser.add_argument("--units", type=int, default=None, help="Override units per storey")

    args = parser.parse_args()

    if args.preset == "medium":
        buildings = args.buildings or 5
        storeys = args.storeys or 20
        units = args.units or 10
    else:  # large
        buildings = args.buildings or 20
        storeys = args.storeys or 30
        units = args.units or 12

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"============================================================")
    print(f"Generating Masterplan: preset={args.preset.upper()}")
    print(f"Buildings={buildings}, Storeys={storeys}, Units/Storey={units}")
    print(f"Total Units = {buildings * storeys * units:,}")
    print(f"Single-file mode = {args.single_file}")
    print(f"Output directory = {out_dir.resolve()}")
    print(f"============================================================")

    if args.single_file:
        file_path = out_dir / f"masterplan_{args.preset}_single.ifc"
        info = generate_single_file_masterplan(
            output_path=file_path,
            num_buildings=buildings,
            num_storeys=storeys,
            units_per_storey=units,
        )
        print(f"Generated single-file: {info['path']}")
        print(f"  Filesize: {info['filesize_bytes'] / (1024*1024):.2f} MB")
        print(f"  Element count: {info['element_count']:,}")
        print(f"  Generation time: {info['generation_time_s']} s")
    else:
        results = generate_multi_file_masterplan(
            output_dir=out_dir,
            num_buildings=buildings,
            num_storeys=storeys,
            units_per_storey=units,
        )
        total_size = sum(r["filesize_bytes"] for r in results)
        total_elements = sum(r["element_count"] for r in results)
        total_time = sum(r["generation_time_s"] for r in results)
        print(f"Generated {len(results)} IFC files:")
        for r in results:
            print(f"  - {r['building']}: {r['filesize_bytes'] / 1024:.1f} KB, elements: {r['element_count']}, time: {r['generation_time_s']} s")
        print(f"Total Size: {total_size / (1024*1024):.2f} MB")
        print(f"Total Elements: {total_elements:,}")
        print(f"Total Generation Time: {total_time:.2f} s")


if __name__ == "__main__":
    main()

"""Masterplan Twin - IFC Sample Generator.

Generates realistic masterplan IFC4 sample buildings:
- Building A: 3 storeys, walls, slabs, 6 IfcSpace units with Pset_SpaceCommon and MP_Unit (UnitType, Bedrooms, SaleableArea), CRS EPSG:3997.
- Building B: 5 storeys, map conversion 120 m east of A and rotated 30°, CRS EPSG:3997.
- Building C: NO IfcMapConversion (ends with georef_source='none', placement 0,0,0 and warning).
"""

import math
from pathlib import Path
from typing import Dict, List, Optional
import ifcopenshell
import ifcopenshell.api


def make_placement_matrix(x: float = 0.0, y: float = 0.0, z: float = 0.0, rot_deg: float = 0.0) -> List[List[float]]:
    rad = math.radians(rot_deg)
    c = math.cos(rad)
    s = math.sin(rad)
    return [
        [c, -s, 0.0, x],
        [s,  c, 0.0, y],
        [0.0, 0.0, 1.0, z],
        [0.0, 0.0, 0.0, 1.0],
    ]


def create_sample_building(
    filepath: Path,
    building_name: str,
    easting: Optional[float] = None,
    northing: Optional[float] = None,
    elevation: Optional[float] = None,
    rotation_deg: float = 0.0,
    storeys_count: int = 3,
    custom_units: bool = False,
    include_map_conversion: bool = True,
    include_spaces: bool = True,
    unit_number_prefix: Optional[str] = None,
) -> Dict:
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)

    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run(
        "root.create_entity",
        model,
        ifc_class="IfcProject",
        name=f"Masterplan - {building_name}",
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

    site = ifcopenshell.api.run(
        "root.create_entity",
        model,
        ifc_class="IfcSite",
        name="Masterplan Site",
    )
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])

    # Georeferencing (IfcMapConversion + ProjectedCRS)
    if include_map_conversion and easting is not None and northing is not None:
        rad = math.radians(rotation_deg)
        cos_rot = round(math.cos(rad), 7)
        sin_rot = round(math.sin(rad), 7)

        ifcopenshell.api.run("georeference.add_georeferencing", model, ifc_class="IfcMapConversion")
        ifcopenshell.api.run(
            "georeference.edit_georeferencing",
            model,
            coordinate_operation={
                "Eastings": easting,
                "Northings": northing,
                "OrthogonalHeight": elevation if elevation is not None else 0.0,
                "XAxisAbscissa": cos_rot,
                "XAxisOrdinate": sin_rot,
                "Scale": 1.0,
            },
            projected_crs={"Name": "EPSG:3997"},
        )

    building = ifcopenshell.api.run(
        "root.create_entity",
        model,
        ifc_class="IfcBuilding",
        name=building_name,
    )
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[building])

    unit_configs = [
        {"type": "2BR", "beds": 2, "area": 115.5},
        {"type": "1BR", "beds": 1, "area": 72.0},
        {"type": "2BR", "beds": 2, "area": 118.0},
        {"type": "3BR", "beds": 3, "area": 145.0},
        {"type": "2BR", "beds": 2, "area": 115.5},
        {"type": "Penthouse", "beds": 4, "area": 220.0},
    ]

    unit_idx = 0
    created_elements: List[Dict] = []

    for s_idx in range(storeys_count):
        storey_num = s_idx + 1
        s_name = f"Level {storey_num}"
        s_height = 3.2
        z_elev = round(s_idx * s_height, 2)

        storey = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcBuildingStorey",
            name=s_name,
        )
        storey.Elevation = float(z_elev)
        ifcopenshell.api.run("aggregate.assign_object", model, relating_object=building, products=[storey])
        ifcopenshell.api.run(
            "geometry.edit_object_placement",
            model,
            product=storey,
            matrix=make_placement_matrix(0.0, 0.0, z_elev, 0.0),
        )

        # Slab (14m x 10m x 0.3m)
        slab = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcSlab",
            name=f"{building_name} {s_name} Slab",
        )
        ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=[slab])
        slab_rep = ifcopenshell.api.run(
            "geometry.add_slab_representation",
            model,
            context=body,
            depth=0.3,
            polyline=[(0.0, 0.0), (14.0, 0.0), (14.0, 10.0), (0.0, 10.0), (0.0, 0.0)],
        )
        ifcopenshell.api.run("geometry.assign_representation", model, product=slab, representation=slab_rep)
        ifcopenshell.api.run(
            "geometry.edit_object_placement",
            model,
            product=slab,
            matrix=make_placement_matrix(0.0, 0.0, z_elev, 0.0),
        )

        slab_pset = ifcopenshell.api.run("pset.add_pset", model, product=slab, name="Pset_SlabCommon")
        ifcopenshell.api.run("pset.edit_pset", model, pset=slab_pset, properties={"Thickness": 0.3, "IsExternal": False})

        created_elements.append({
            "global_id": slab.GlobalId,
            "express_id": slab.id(),
            "ifc_type": "IfcSlab",
            "name": slab.Name,
            "storey": s_name,
            "storey_global_id": storey.GlobalId,
        })

        # Perimeter walls (North, South along X = 14m; East, West along Y = 10m)
        wall_specs = [
            ("South Wall", 14.0, 0.0, 0.0, 0.0),
            ("North Wall", 14.0, 0.0, 9.75, 0.0),
            ("West Wall", 10.0, 0.25, 0.0, 90.0),
            ("East Wall", 10.0, 14.0, 0.0, 90.0),
        ]
        for w_name, w_len, wx, wy, w_rot in wall_specs:
            wall = ifcopenshell.api.run(
                "root.create_entity",
                model,
                ifc_class="IfcWall",
                name=f"{building_name} {s_name} {w_name}",
            )
            ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=[wall])
            w_rep = ifcopenshell.api.run(
                "geometry.add_wall_representation",
                model,
                context=body,
                length=w_len,
                height=s_height,
                thickness=0.25,
            )
            ifcopenshell.api.run("geometry.assign_representation", model, product=wall, representation=w_rep)
            ifcopenshell.api.run(
                "geometry.edit_object_placement",
                model,
                product=wall,
                matrix=make_placement_matrix(wx, wy, z_elev, w_rot),
            )

            w_pset = ifcopenshell.api.run("pset.add_pset", model, product=wall, name="Pset_WallCommon")
            ifcopenshell.api.run(
                "pset.edit_pset",
                model,
                pset=w_pset,
                properties={"IsExternal": True, "LoadBearing": True, "FireRating": "2HR"},
            )

            created_elements.append({
                "global_id": wall.GlobalId,
                "express_id": wall.id(),
                "ifc_type": "IfcWall",
                "name": wall.Name,
                "storey": s_name,
                "storey_global_id": storey.GlobalId,
            })

        # Spaces (extrude floor polygon, storey height - slab thickness)
        if include_spaces:
            spaces_per_storey = 2 if custom_units else 1
            for sp_sub in range(spaces_per_storey):
                u_cfg = unit_configs[unit_idx % len(unit_configs)]
                unit_idx += 1

                space_name = f"Unit {storey_num}0{sp_sub + 1}"
                space = ifcopenshell.api.run(
                    "root.create_entity",
                    model,
                    ifc_class="IfcSpace",
                    name=space_name,
                )
                ifcopenshell.api.run("aggregate.assign_object", model, relating_object=storey, products=[space])

                if spaces_per_storey == 2:
                    if sp_sub == 0:
                        sp_poly = [(0.25, 0.25), (7.0, 0.25), (7.0, 9.75), (0.25, 9.75), (0.25, 0.25)]
                    else:
                        sp_poly = [(7.0, 0.25), (13.75, 0.25), (13.75, 9.75), (7.0, 9.75), (7.0, 0.25)]
                else:
                    sp_poly = [(0.25, 0.25), (13.75, 0.25), (13.75, 9.75), (0.25, 9.75), (0.25, 0.25)]

                space_rep = ifcopenshell.api.run(
                    "geometry.add_slab_representation",
                    model,
                    context=body,
                    depth=s_height - 0.3,
                    polyline=sp_poly,
                )
                ifcopenshell.api.run("geometry.assign_representation", model, product=space, representation=space_rep)
                ifcopenshell.api.run(
                    "geometry.edit_object_placement",
                    model,
                    product=space,
                    matrix=make_placement_matrix(0.0, 0.0, z_elev + 0.3, 0.0),
                )

                # Pset_SpaceCommon
                sp_pset = ifcopenshell.api.run("pset.add_pset", model, product=space, name="Pset_SpaceCommon")
                sp_props = {"GrossFloorArea": u_cfg["area"], "NetFloorArea": u_cfg["area"] * 0.9}
                if unit_number_prefix:
                    u_key = f"{unit_number_prefix}-{storey_num:02d}-{sp_sub + 1:03d}"
                    sp_props["Reference"] = u_key
                ifcopenshell.api.run(
                    "pset.edit_pset",
                    model,
                    pset=sp_pset,
                    properties=sp_props,
                )

                if unit_number_prefix:
                    u_key = f"{unit_number_prefix}-{storey_num:02d}-{sp_sub + 1:03d}"
                    id_pset = ifcopenshell.api.run("pset.add_pset", model, product=space, name="Identity Data")
                    ifcopenshell.api.run(
                        "pset.edit_pset",
                        model,
                        pset=id_pset,
                        properties={"Number": u_key},
                    )

                # Custom pset MP_Unit
                if custom_units:
                    mp_pset = ifcopenshell.api.run("pset.add_pset", model, product=space, name="MP_Unit")
                    ifcopenshell.api.run(
                        "pset.edit_pset",
                        model,
                        pset=mp_pset,
                        properties={
                            "UnitType": u_cfg["type"],
                            "Bedrooms": int(u_cfg["beds"]),
                            "SaleableArea": float(u_cfg["area"]),
                        },
                    )

                created_elements.append({
                    "global_id": space.GlobalId,
                    "express_id": space.id(),
                    "ifc_type": "IfcSpace",
                    "name": space.Name,
                    "storey": s_name,
                    "storey_global_id": storey.GlobalId,
                })

    model.write(str(filepath))

    return {
        "filepath": str(filepath),
        "building_name": building_name,
        "project_global_id": project.GlobalId,
        "site_global_id": site.GlobalId,
        "building_global_id": building.GlobalId,
        "crs": "EPSG:3997" if include_map_conversion else None,
        "easting": easting,
        "northing": northing,
        "elevation": elevation,
        "rotation_deg": rotation_deg,
        "include_map_conversion": include_map_conversion,
        "storeys_count": storeys_count,
        "elements": created_elements,
    }


def generate_all_samples(target_dir: Path) -> Dict[str, Dict]:
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    results = {}

    # Sample A: 3 storeys, 6 IfcSpace units, custom MP_Unit, EPSG:3997
    res_a = create_sample_building(
        filepath=target_dir / "sample_building_a.ifc",
        building_name="Building A - Residential Block",
        easting=500000.0,
        northing=2700000.0,
        elevation=10.0,
        rotation_deg=0.0,
        storeys_count=3,
        custom_units=True,
        include_map_conversion=True,
    )
    results["A"] = res_a

    # Sample B: 5 storeys, 120m east of A (500120.0), rotated 30°, EPSG:3997
    res_b = create_sample_building(
        filepath=target_dir / "sample_building_b.ifc",
        building_name="Building B - Commercial Office",
        easting=500120.0,
        northing=2700000.0,
        elevation=12.0,
        rotation_deg=30.0,
        storeys_count=5,
        custom_units=False,
        include_map_conversion=True,
    )
    results["B"] = res_b

    # Sample C: NO IfcMapConversion
    res_c = create_sample_building(
        filepath=target_dir / "sample_building_c.ifc",
        building_name="Building C - Community Pavilion",
        easting=None,
        northing=None,
        elevation=None,
        rotation_deg=0.0,
        storeys_count=1,
        custom_units=False,
        include_map_conversion=False,
    )
    results["C"] = res_c

    return results


if __name__ == "__main__":
    from app.config import settings
    res = generate_all_samples(settings.uploads_dir)
    for code, m in res.items():
        print(f"Sample {code}: {m['filepath']} (storeys={m['storeys_count']}, map_conv={m['include_map_conversion']}, rot={m['rotation_deg']}°)")

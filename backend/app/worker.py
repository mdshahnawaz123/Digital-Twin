import gc
import json
import logging
import math
import os
import socket
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Any, Optional, List

import ifcopenshell
import ifcopenshell.util.element
import ifcopenshell.util.placement
import ifcopenshell.util.unit
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.config import get_repo_root, settings
from app.database import get_session_factory
from app.models import Project, ModelFile, Element, SpatialStructure, PropertyRecord, Job

logger = logging.getLogger("masterplan.worker")  # child of "masterplan": worker messages reach data/logs/masterplan.log

_worker_thread: Optional[threading.Thread] = None
_worker_stop_event = threading.Event()
_job_condition = threading.Condition()


def calculate_rotation_deg(xaxis_abscissa: Optional[float], xaxis_ordinate: Optional[float]) -> float:
    """Calculate rotation in degrees from XAxisOrdinate and XAxisAbscissa."""
    if xaxis_abscissa is None and xaxis_ordinate is None:
        return 0.0
    x = 1.0 if xaxis_abscissa is None else xaxis_abscissa
    y = 0.0 if xaxis_ordinate is None else xaxis_ordinate
    rad = math.atan2(y, x)
    deg = math.degrees(rad)
    return round((deg + 360.0) % 360.0, 4)


def dms_to_decimal(dms_tuple) -> Optional[float]:
    if not dms_tuple or len(dms_tuple) < 3:
        return None
    deg = float(dms_tuple[0])
    minutes = float(dms_tuple[1])
    sec = float(dms_tuple[2])
    microsec = float(dms_tuple[3]) if len(dms_tuple) > 3 else 0.0
    sign = -1.0 if any(float(x) < 0 for x in dms_tuple[:4]) else 1.0
    return (abs(deg) + (abs(minutes) / 60.0) + ((abs(sec) + abs(microsec) / 1e6) / 3600.0)) * sign


def extract_ifc_georeferencing(ifc: ifcopenshell.file, length_scale: float = 1.0) -> Dict[str, Any]:
    geo = {
        "has_map_conversion": False,
        "has_site_placement": False,
        "georef_source": "none",
        "crs": None,
        "easting": None,
        "northing": None,
        "elevation": None,
        "rotation_deg": 0.0,
        "scale": 1.0,
        "latitude": None,
        "longitude": None,
    }

    if length_scale == 1.0:
        try:
            detected_scale = extract_length_unit_scale(ifc)
            if detected_scale and detected_scale > 0:
                length_scale = detected_scale
        except Exception:
            pass

    # IfcSite GPS
    sites = ifc.by_type("IfcSite")
    if sites:
        site = sites[0]
        if hasattr(site, "RefLatitude") and site.RefLatitude:
            geo["latitude"] = dms_to_decimal(site.RefLatitude)
        if hasattr(site, "RefLongitude") and site.RefLongitude:
            geo["longitude"] = dms_to_decimal(site.RefLongitude)
        if hasattr(site, "RefElevation") and site.RefElevation is not None:
            geo["elevation"] = float(site.RefElevation)

    # IfcMapConversion (IFC4+)
    try:
        conversions = ifc.by_type("IfcMapConversion")
    except Exception:
        conversions = []

    if conversions:
        conv = conversions[0]
        c_east = float(conv.Eastings) if hasattr(conv, "Eastings") and conv.Eastings is not None else 0.0
        c_north = float(conv.Northings) if hasattr(conv, "Northings") and conv.Northings is not None else 0.0
        if abs(c_east) > 1e-3 or abs(c_north) > 1e-3:
            geo["has_map_conversion"] = True
            geo["georef_source"] = "ifc"
            geo["easting"] = c_east
            geo["northing"] = c_north
            if hasattr(conv, "OrthogonalHeight") and conv.OrthogonalHeight is not None:
                geo["elevation"] = float(conv.OrthogonalHeight)

            x_ord = getattr(conv, "XAxisOrdinate", None)
            x_abs = getattr(conv, "XAxisAbscissa", None)
            geo["rotation_deg"] = calculate_rotation_deg(x_abs, x_ord)

            if hasattr(conv, "Scale") and conv.Scale is not None:
                geo["scale"] = float(conv.Scale)

    # IFC2X3 fallback: check ePSet_MapConversion and ePSet_ProjectedCRS on site or project
    if not geo["has_map_conversion"]:
        candidates = list(sites) + list(ifc.by_type("IfcProject"))
        for candidate in candidates:
            try:
                psets = ifcopenshell.util.element.get_psets(candidate)
            except Exception:
                psets = {}
            for pset_name, props in psets.items():
                pname_lower = pset_name.lower()
                if "mapconversion" in pname_lower:
                    eastings = props.get("Eastings")
                    northings = props.get("Northings")
                    if eastings is not None and northings is not None:
                        geo["has_map_conversion"] = True
                        geo["georef_source"] = "ifc"
                        geo["easting"] = float(eastings)
                        geo["northing"] = float(northings)
                        if "OrthogonalHeight" in props and props["OrthogonalHeight"] is not None:
                            geo["elevation"] = float(props["OrthogonalHeight"])
                        x_abs = props.get("XAxisAbscissa")
                        x_ord = props.get("XAxisOrdinate")
                        geo["rotation_deg"] = calculate_rotation_deg(x_abs, x_ord)
                        if "Scale" in props and props["Scale"] is not None:
                            geo["scale"] = float(props["Scale"])
                elif "projectedcrs" in pname_lower:
                    crs_name = props.get("Name") or props.get("CRS") or props.get("TargetCRS")
                    if crs_name and not geo["crs"]:
                        geo["crs"] = str(crs_name)

    # Projected CRS (IFC4+)
    try:
        crs_list = ifc.by_type("IfcProjectedCRS")
    except Exception:
        crs_list = []

    if crs_list and hasattr(crs_list[0], "Name"):
        geo["crs"] = str(crs_list[0].Name)

    # Revit shared coordinates fallback from IfcSite ObjectPlacement
    if not geo["has_map_conversion"] and sites:
        for site in sites:
            placement = getattr(site, "ObjectPlacement", None)
            if placement:
                try:
                    mat = ifcopenshell.util.placement.get_local_placement(placement)
                    e = float(mat[0][3]) * length_scale
                    n = float(mat[1][3]) * length_scale
                    h = float(mat[2][3]) * length_scale
                    dx = float(mat[0][0])
                    dy = float(mat[1][0])
                    rot = calculate_rotation_deg(dx, dy)
                    if abs(e) > 1e-3 or abs(n) > 1e-3 or abs(h) > 1e-3 or abs(rot) > 1e-3:
                        geo["has_site_placement"] = True
                        geo["georef_source"] = "site_placement"
                        geo["easting"] = round(e, 4)
                        geo["northing"] = round(n, 4)
                        geo["elevation"] = round(h, 4)
                        geo["rotation_deg"] = round(rot, 4)
                        if not geo["crs"]:
                            geo["crs"] = "Revit Shared Coordinates"
                        break
                except Exception:
                    pass

    return geo


def extract_length_unit_scale(ifc: ifcopenshell.file) -> float:
    """Calculate multiplier to convert model length units into metres (e.g. 0.001 for mm)."""
    try:
        scale = ifcopenshell.util.unit.calculate_unit_scale(ifc)
        if scale and scale > 0:
            return float(scale)
    except Exception:
        pass
    return 1.0


def convert_ifc_to_frag_subprocess(ifc_path: Path, frag_path: Path) -> Dict[str, Any]:
    repo_root = get_repo_root()
    converter_script = repo_root / "tools" / "ifc2frag.mjs"

    frag_path.parent.mkdir(parents=True, exist_ok=True)

    from app.account_link import hosted

    default_old_space = "1024" if hosted() else "8192"
    max_old_space = os.environ.get("MT_NODE_MAX_OLD_SPACE", default_old_space)
    cmd = [
        "node",
        f"--max-old-space-size={max_old_space}",
        str(converter_script),
        str(ifc_path.resolve()),
        str(frag_path.resolve()),
    ]

    start_time = time.perf_counter()
    result = subprocess.run(
        cmd,
        cwd=str(repo_root / "tools"),
        capture_output=True,
        text=True,
        check=True,
    )
    elapsed_ms = (time.perf_counter() - start_time) * 1000.0

    raw_stdout = result.stdout or ""
    json_start = raw_stdout.find("{")
    json_end = raw_stdout.rfind("}")
    if json_start != -1 and json_end != -1 and json_end > json_start:
        output_data = json.loads(raw_stdout[json_start : json_end + 1])
    else:
        output_data = json.loads(raw_stdout)
    output_data["wall_time_ms"] = elapsed_ms
    return output_data


def process_model_job(model_id: int, db: Session, *, reuse_existing_frag: bool = False) -> ModelFile:
    """Executes the extraction and conversion pipeline for a single model."""
    model = db.get(ModelFile, model_id)
    if not model:
        raise ValueError(f"ModelFile with ID {model_id} not found")

    project = db.get(Project, model.project_id)
    if not project:
        raise ValueError(f"Project with ID {model.project_id} not found")

    ifc_path = Path(model.ifc_path)
    if not ifc_path.exists():
        # Platform F3: on a server without the upload on its disk, fetch it from the firm's storage
        from app.model_files import local_model_path

        fetched = local_model_path(db, model, "ifc")
        if fetched is None:
            raise FileNotFoundError(f"IFC file not found on disk: {ifc_path}")
        ifc_path = fetched

    # Step A: Extracting
    model.status = "extracting"
    db.commit()

    # Speed: the 3D conversion (a separate node process) runs at the same time as the data extraction below, unless the
    # file is very large (both together would need too much memory). MT_PARALLEL_CONVERT_MAX_MB=0 switches it off.
    frag_path = settings.frags_dir / f"{model_id}.frag"
    early: Dict[str, Any] = {}
    early_thread = None
    from app.account_link import hosted

    default_par_mb = "0" if hosted() else "600"
    try:
        par_max_mb = float(os.environ.get("MT_PARALLEL_CONVERT_MAX_MB", default_par_mb))
    except ValueError:
        par_max_mb = float(default_par_mb)
    if not (reuse_existing_frag and frag_path.exists()) and ifc_path.stat().st_size <= par_max_mb * 1024 * 1024:
        def _convert_early():
            try:
                early["result"] = convert_ifc_to_frag_subprocess(ifc_path, frag_path)
            except BaseException as e:  # noqa: BLE001 - re-raised in the job thread at Step B
                early["error"] = e

        early_thread = threading.Thread(target=_convert_early, daemon=True, name=f"Convert-{model_id}")
        early_thread.start()

    try:
        ifc = ifcopenshell.open(str(ifc_path))
    except BaseException:
        if early_thread is not None:
            early_thread.join()
        raise

    # Length unit scale factor (e.g. 0.001 for mm)
    length_scale = extract_length_unit_scale(ifc)

    # 1. Georeferencing
    geo = extract_ifc_georeferencing(ifc, length_scale)
    model.crs = geo["crs"]
    model.easting = geo["easting"]
    model.northing = geo["northing"]
    model.elevation = geo["elevation"]
    model.rotation_deg = geo["rotation_deg"]
    model.scale = (geo["scale"] or 1.0) * length_scale if length_scale != 1.0 else (geo["scale"] or 1.0)
    model.latitude = geo["latitude"]
    model.longitude = geo["longitude"]

    if geo["has_map_conversion"]:
        model.georef_source = "ifc"
        # Check project origin
        if project.origin_easting is None:
            project.origin_easting = model.easting
            project.origin_northing = model.northing
            project.origin_elevation = model.elevation
            project.origin_crs = model.crs
            db.commit()

        # Place offsets
        model.place_x = (model.easting or 0.0) - (project.origin_easting or 0.0)
        model.place_y = (model.northing or 0.0) - (project.origin_northing or 0.0)
        model.place_z = (model.elevation or 0.0) - (project.origin_elevation or 0.0)
        model.place_rot_deg = model.rotation_deg or 0.0
        model.warning_text = None
    elif geo.get("has_site_placement"):
        model.georef_source = "site_placement"
        model.scale = 1.0
        if project.origin_easting is None:
            project.origin_easting = model.easting
            project.origin_northing = model.northing
            project.origin_elevation = model.elevation
            project.origin_crs = model.crs or "Revit Shared Coordinates"
            db.commit()

        # Initial relative coordinates (compensated after frag conversion)
        model.place_x = (model.easting or 0.0) - (project.origin_easting or 0.0)
        model.place_y = (model.northing or 0.0) - (project.origin_northing or 0.0)
        model.place_z = (model.elevation or 0.0) - (project.origin_elevation or 0.0)
        model.place_rot_deg = 0.0
        model.warning_text = None
    else:
        placed_from_gps = False
        if (
            geo["latitude"] is not None
            and geo["longitude"] is not None
            and project.origin_easting is not None
            and project.origin_northing is not None
        ):
            from app.concepts import EARTH_R, project_epsg

            epsg = project_epsg(project.origin_crs)
            if epsg:
                try:
                    import pyproj

                    t = pyproj.Transformer.from_crs("EPSG:4326", epsg, always_xy=True)
                    lat, lon = float(geo["latitude"]), float(geo["longitude"])
                    e0, n0 = t.transform(lon, lat)
                    lat_n = lat + math.degrees(100.0 / EARTH_R)
                    e1, n1 = t.transform(lon, lat_n)
                    if all(math.isfinite(v) for v in (e0, n0, e1, n1)):
                        rot = math.degrees(math.atan2(-(e1 - e0), n1 - n0))
                        model.georef_source = "gps"
                        model.crs = epsg
                        model.easting = round(e0, 4)
                        model.northing = round(n0, 4)
                        model.rotation_deg = round(rot, 4)
                        model.place_x = round(e0 - float(project.origin_easting), 3)
                        model.place_y = round(n0 - float(project.origin_northing), 3)
                        model.place_z = (
                            (model.elevation or 0.0) - (project.origin_elevation or 0.0)
                            if model.elevation is not None
                            else 0.0
                        )
                        model.place_rot_deg = round(rot, 4)
                        model.warning_text = None
                        placed_from_gps = True
                except Exception:
                    pass
        if not placed_from_gps:
            model.georef_source = "none"
            model.place_x = 0.0
            model.place_y = 0.0
            model.place_z = 0.0
            model.place_rot_deg = 0.0
            if geo["latitude"] is not None and geo["longitude"] is not None:
                model.warning_text = (
                    f"No map conversion found; site has GPS coordinates "
                    f"(Lat: {geo['latitude']:.6f}, Long: {geo['longitude']:.6f}); placed at default origin"
                )
            else:
                model.warning_text = "No IfcMapConversion found; default placement at origin (0, 0, 0)"

    # Clean existing data for this model
    db.query(Element).filter(Element.model_id == model_id).delete()
    db.query(SpatialStructure).filter(SpatialStructure.model_id == model_id).delete()
    db.query(PropertyRecord).filter(PropertyRecord.model_id == model_id).delete()
    db.commit()  # keep write transactions short: other writers (imports, sign-ins, audit) must not wait for this job

    # 2. Extract Spatial Structure (Site > Buildings > Storeys > Spaces)
    spatial_records: List[Dict[str, Any]] = []

    sites = ifc.by_type("IfcSite")
    buildings = ifc.by_type("IfcBuilding")
    storeys = ifc.by_type("IfcBuildingStorey")
    spaces = ifc.by_type("IfcSpace")

    # Map each storey to its parent building
    storey_to_building: Dict[str, Any] = {}
    bldg_to_storeys: Dict[str, List[Any]] = {b.GlobalId: [] for b in buildings}
    for st in storeys:
        try:
            parent_bldg = ifcopenshell.util.element.get_aggregate(st)
            if parent_bldg and parent_bldg.is_a("IfcBuilding"):
                storey_to_building[st.GlobalId] = parent_bldg
                bldg_to_storeys.setdefault(parent_bldg.GlobalId, []).append(st)
        except Exception:
            pass

    if len(buildings) == 1 and buildings:
        bldg_to_storeys[buildings[0].GlobalId] = storeys
        for st in storeys:
            storey_to_building[st.GlobalId] = buildings[0]

    # Resolve building names (name unnamed: Building <n> (<storey count> levels, <elevation range>))
    building_name_by_gid: Dict[str, str] = {}
    for idx, bldg in enumerate(buildings, 1):
        raw_name = getattr(bldg, "Name", None)
        b_storeys = bldg_to_storeys.get(bldg.GlobalId, [])
        elevs = []
        for st in b_storeys:
            s_elev = getattr(st, "Elevation", None)
            if s_elev is not None:
                try:
                    elevs.append(float(s_elev) * length_scale)
                except (ValueError, TypeError):
                    pass

        if not raw_name or raw_name.strip() == "" or raw_name.strip().lower() in ("default", "unnamed"):
            sc = len(b_storeys)
            if elevs:
                min_e = min(elevs)
                max_e = max(elevs)
                if abs(min_e - max_e) < 1e-4:
                    elev_str = f"{min_e:.1f}m"
                else:
                    elev_str = f"{min_e:.1f}m - {max_e:.1f}m"
            else:
                elev_str = "0.0m"
            resolved_bldg_name = f"Building {idx} ({sc} levels, {elev_str})"
        else:
            resolved_bldg_name = raw_name

        building_name_by_gid[bldg.GlobalId] = resolved_bldg_name

    # Determine building parent (group multiple buildings under file node unless a single named site exists)
    is_multi_building = len(buildings) > 1
    has_single_named_site = (
        len(sites) == 1
        and bool(getattr(sites[0], "Name", None))
        and getattr(sites[0], "Name", "").strip().lower() not in ("default", "unnamed", "")
    )

    if is_multi_building and not has_single_named_site:
        file_gid = f"file_{model_id}"
        spatial_records.append({
            "model_id": model_id,
            "global_id": file_gid,
            "kind": "file",
            "name": Path(model.filename).name,
            "long_name": getattr(model, "name", None) or Path(model.filename).name,
            "elevation": None,
            "parent_global_id": None,
        })
        bldg_parent_gid = file_gid
    else:
        site_gid = sites[0].GlobalId if sites else None
        if sites:
            site_elev = getattr(sites[0], "RefElevation", None)
            if site_elev is not None:
                try:
                    site_elev = float(site_elev) * length_scale
                except (ValueError, TypeError):
                    site_elev = None

            spatial_records.append({
                "model_id": model_id,
                "global_id": sites[0].GlobalId,
                "kind": "site",
                "name": getattr(sites[0], "Name", None),
                "long_name": getattr(sites[0], "LongName", None),
                "elevation": site_elev,
                "parent_global_id": None,
            })
        bldg_parent_gid = site_gid

    for bldg in buildings:
        b_gid = bldg.GlobalId
        resolved_name = building_name_by_gid[b_gid]
        b_elev = getattr(bldg, "ElevationOfRefHeight", None)
        if b_elev is not None:
            try:
                b_elev = float(b_elev) * length_scale
            except (ValueError, TypeError):
                b_elev = None

        spatial_records.append({
            "model_id": model_id,
            "global_id": b_gid,
            "kind": "building",
            "name": resolved_name,
            "long_name": getattr(bldg, "LongName", None),
            "elevation": b_elev,
            "parent_global_id": bldg_parent_gid,
        })

    storey_name_map = {}
    storey_to_building_gid: Dict[str, Optional[str]] = {}
    storey_to_building_name: Dict[str, Optional[str]] = {}

    for storey in storeys:
        storey_name_map[storey.GlobalId] = storey.Name
        parent_bldg = storey_to_building.get(storey.GlobalId)
        parent_bldg_gid = parent_bldg.GlobalId if parent_bldg else (buildings[0].GlobalId if buildings else None)
        parent_bldg_name = building_name_by_gid.get(parent_bldg_gid) if parent_bldg_gid else None

        storey_to_building_gid[storey.GlobalId] = parent_bldg_gid
        storey_to_building_name[storey.GlobalId] = parent_bldg_name

        s_elev = getattr(storey, "Elevation", None)
        if s_elev is not None:
            try:
                s_elev = float(s_elev) * length_scale
            except (ValueError, TypeError):
                s_elev = None

        spatial_records.append({
            "model_id": model_id,
            "global_id": storey.GlobalId,
            "kind": "storey",
            "name": storey.Name,
            "long_name": getattr(storey, "LongName", None),
            "elevation": s_elev,
            "parent_global_id": parent_bldg_gid,
        })

    spaces = ifc.by_type("IfcSpace")
    for space in spaces:
        parent_gid = None
        try:
            container = ifcopenshell.util.element.get_container(space) or ifcopenshell.util.element.get_aggregate(space)
            if container:
                parent_gid = container.GlobalId
        except Exception:
            pass

        if not parent_gid and buildings:
            parent_gid = buildings[0].GlobalId

        spatial_records.append({
            "model_id": model_id,
            "global_id": space.GlobalId,
            "kind": "space",
            "name": getattr(space, "Name", None),
            "long_name": getattr(space, "LongName", None),
            "elevation": None,
            "parent_global_id": parent_gid,
        })

    # Batch insert spatial structures (5,000 chunk size)
    for i in range(0, len(spatial_records), 5000):
        db.bulk_insert_mappings(SpatialStructure, spatial_records[i:i + 5000])

    # 3. Extract Elements & Properties with bounded memory streaming (5,000 batches)
    elements_batch: List[Dict[str, Any]] = []
    total_elements_count = 0

    def flush_elements():
        nonlocal elements_batch
        if elements_batch:
            db.bulk_insert_mappings(Element, elements_batch)
            db.commit()  # short transactions (a retry clears the model's rows first, so partial rows are safe)
            elements_batch.clear()

    properties_batch: List[Dict[str, Any]] = []

    def flush_properties():
        nonlocal properties_batch
        if properties_batch:
            db.bulk_insert_mappings(PropertyRecord, properties_batch)
            db.commit()
            properties_batch.clear()

    roots = ifc.by_type("IfcRoot")

    for entity in roots:
        gid = entity.GlobalId
        exp_id = entity.id()
        itype = entity.is_a()
        ename = getattr(entity, "Name", None)

        storey_gid = None
        storey_name = None
        elem_building_name = None

        if entity.is_a("IfcBuildingStorey"):
            storey_gid = gid
            storey_name = ename
            elem_building_name = storey_to_building_name.get(gid)
        elif entity.is_a("IfcBuilding"):
            elem_building_name = building_name_by_gid.get(gid, ename)
        elif entity.is_a("IfcProduct"):
            try:
                container = ifcopenshell.util.element.get_container(entity) or ifcopenshell.util.element.get_aggregate(entity)
                if container:
                    if container.is_a("IfcBuildingStorey"):
                        storey_gid = container.GlobalId
                        storey_name = getattr(container, "Name", None)
                        elem_building_name = storey_to_building_name.get(storey_gid)
                    elif container.is_a("IfcBuilding"):
                        elem_building_name = building_name_by_gid.get(container.GlobalId, getattr(container, "Name", None))
            except Exception:
                pass

        if not elem_building_name and len(buildings) == 1:
            elem_building_name = building_name_by_gid.get(buildings[0].GlobalId, getattr(buildings[0], "Name", None))

        elements_batch.append({
            "model_id": model_id,
            "global_id": gid,
            "express_id": exp_id,
            "ifc_type": itype,
            "name": ename,
            "storey": storey_name,
            "storey_global_id": storey_gid,
            "building": elem_building_name,
        })
        total_elements_count += 1
        if len(elements_batch) >= 5000:
            flush_elements()

    flush_elements()

    def props_of(pset) -> List[tuple]:
        """[(name, text, number)] of a property set or a quantity set."""
        out = []
        if pset.is_a("IfcPropertySet") and getattr(pset, "HasProperties", None):
            for p in pset.HasProperties:
                p_name = getattr(p, "Name", None)
                if not p_name or p_name.lower() == "id":
                    continue
                if p.is_a("IfcPropertySingleValue"):
                    nom_val = getattr(p, "NominalValue", None)
                    val = getattr(nom_val, "wrappedValue", None) if nom_val is not None else None
                elif p.is_a("IfcPropertyEnumeratedValue"):  # e.g. a status or a list choice: "A, B"
                    vals = [getattr(v, "wrappedValue", None) for v in (getattr(p, "EnumerationValues", None) or [])]
                    vals = [str(v) for v in vals if v is not None]
                    val = ", ".join(vals) if vals else None
                else:
                    continue
                if val is None:
                    continue
                val_num = None
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    val_num = float(val)
                else:
                    try:
                        val_num = float(val)
                    except (ValueError, TypeError):
                        pass
                out.append((p_name, str(val), val_num))
        elif pset.is_a("IfcElementQuantity") and getattr(pset, "Quantities", None):
            for q in pset.Quantities:
                q_name = getattr(q, "Name", None)
                if not q_name:
                    continue
                for attr in ("LengthValue", "AreaValue", "VolumeValue", "CountValue", "WeightValue", "TimeValue"):
                    v = getattr(q, attr, None)
                    if v is not None:
                        out.append((q_name, str(v), float(v)))
                        break
        return out

    # Type properties (Revit type parameters: Type Mark, Fire Rating, Assembly Code, ...) live on the type object in
    # the IFC. Every occurrence inherits them; a value set on the element itself wins (removed below when seen).
    type_props: Dict[str, Dict[tuple, tuple]] = {}
    for rel in ifc.by_type("IfcRelDefinesByType"):
        rtype = getattr(rel, "RelatingType", None)
        psets = getattr(rtype, "HasPropertySets", None) if rtype is not None else None
        if not psets:
            continue
        inherited: Dict[tuple, tuple] = {}
        for ps in psets:
            ps_name = getattr(ps, "Name", None) or "PropertySet"
            for p_name, val_text, val_num in props_of(ps):
                inherited[(ps_name, p_name)] = (val_text, val_num)
        if not inherited:
            continue
        for obj in getattr(rel, "RelatedObjects", None) or []:
            gid = getattr(obj, "GlobalId", None)
            if gid:
                type_props.setdefault(gid, {}).update(inherited)

    # Fast property extraction via IfcRelDefinesByProperties (streaming, 5,000 batches)
    rel_defs = ifc.by_type("IfcRelDefinesByProperties")
    handled_entities_gids = set()

    for rel in rel_defs:
        pset = getattr(rel, "RelatingPropertyDefinition", None)
        if not pset:
            continue
        pset_name = getattr(pset, "Name", None) or "PropertySet"

        props_to_assign = props_of(pset)

        if not props_to_assign:
            continue

        related = getattr(rel, "RelatedObjects", None) or []
        for obj in related:
            gid = getattr(obj, "GlobalId", None)
            if not gid:
                continue
            handled_entities_gids.add(gid)
            own_type = type_props.get(gid)
            for p_name, val_text, val_num in props_to_assign:
                if own_type:
                    own_type.pop((pset_name, p_name), None)  # the element's own value wins over the type's
                properties_batch.append({
                    "model_id": model_id,
                    "global_id": gid,
                    "pset": pset_name,
                    "name": p_name,
                    "value_text": val_text,
                    "value_num": val_num,
                    "unit": None,
                })
                if len(properties_batch) >= 5000:
                    flush_properties()

    # inherited type properties that the elements did not set themselves
    for gid, inherited in type_props.items():
        for (ps_name, p_name), (val_text, val_num) in inherited.items():
            properties_batch.append({"model_id": model_id, "global_id": gid, "pset": ps_name, "name": p_name,
                                     "value_text": val_text, "value_num": val_num, "unit": None})
            if len(properties_batch) >= 5000:
                flush_properties()
    type_props.clear()

    # Classification references (Uniclass, OmniClass, NRM, ...): pset "Classification", "<system> code" / "<system> title".
    # A classification on a type applies to its occurrences.
    for rel in ifc.by_type("IfcRelAssociatesClassification"):
        ref = getattr(rel, "RelatingClassification", None)
        if ref is None:
            continue
        code = getattr(ref, "Identification", None) or getattr(ref, "ItemReference", None)
        title = getattr(ref, "Name", None)
        src, system = ref, None
        for _ in range(8):  # walk up to the classification system
            if src is None:
                break
            if src.is_a("IfcClassification"):
                system = getattr(src, "Name", None)
                break
            src = getattr(src, "ReferencedSource", None)
        system = (system or "Classification").strip()
        if not code and not title:
            continue
        targets = []
        for obj in getattr(rel, "RelatedObjects", None) or []:
            if obj.is_a("IfcTypeObject"):
                for tr in (getattr(obj, "Types", None) or getattr(obj, "ObjectTypeOf", None) or []):
                    targets += list(getattr(tr, "RelatedObjects", None) or [])
            else:
                targets.append(obj)
        for obj in targets:
            gid = getattr(obj, "GlobalId", None)
            if not gid:
                continue
            for name, value in ((f"{system} code", code), (f"{system} title", title)):
                if value:
                    properties_batch.append({"model_id": model_id, "global_id": gid, "pset": "Classification", "name": name,
                                             "value_text": str(value), "value_num": None, "unit": None})
            if len(properties_batch) >= 5000:
                flush_properties()

    # Fallback for spatial structures (sites, buildings) if not in IfcRelDefinesByProperties
    for sent in list(sites) + list(buildings):
        if sent.GlobalId in handled_entities_gids:
            continue
        try:
            psets = ifcopenshell.util.element.get_psets(sent)
            for pset_name, props in psets.items():
                if not isinstance(props, dict):
                    continue
                for prop_name, prop_val in props.items():
                    if prop_name.lower() == "id":
                        continue
                    val_num = None
                    val_text = None
                    if isinstance(prop_val, (int, float)) and not isinstance(prop_val, bool):
                        val_num = float(prop_val)
                        val_text = str(prop_val)
                    elif prop_val is not None:
                        val_text = str(prop_val)
                        try:
                            val_num = float(prop_val)
                        except (ValueError, TypeError):
                            pass
                    properties_batch.append({
                        "model_id": model_id,
                        "global_id": sent.GlobalId,
                        "pset": pset_name,
                        "name": prop_name,
                        "value_text": val_text,
                        "value_num": val_num,
                        "unit": None,
                    })
                    if len(properties_batch) >= 5000:
                        flush_properties()
        except Exception:
            pass

    flush_properties()

    model.element_count = total_elements_count
    db.commit()

    # Free memory before running fragment conversion subprocess
    try:
        del roots, rel_defs, handled_entities_gids, elements_batch, properties_batch, type_props
        del sites, buildings, storeys, spaces, ifc
    except Exception:
        pass
    gc.collect()

    # Step B: Converting to Fragments
    model.status = "converting"
    db.commit()

    if reuse_existing_frag and frag_path.exists():
        frag_result = {"reused": True}
    elif early_thread is not None:
        early_thread.join()
        if "error" in early:
            raise early["error"]
        frag_result = early["result"]
    else:
        frag_result = convert_ifc_to_frag_subprocess(ifc_path, frag_path)

    if model.georef_source == "site_placement":
        coord_offset = frag_result.get("coordOffset") if isinstance(frag_result, dict) else None
        if coord_offset and coord_offset.get("x") is not None:
            tx = float(coord_offset["x"])
            ty = float(coord_offset["y"])
            tz = float(coord_offset["z"])
            model.place_x = (-tx) - (project.origin_easting or 0.0)
            model.place_y = tz - (project.origin_northing or 0.0)
            model.place_z = (-ty) - (project.origin_elevation or 0.0)
            model.place_rot_deg = 0.0

    model.frag_path = str(frag_path)
    from app.account_link import charge_deferred_for_model

    charge_deferred_for_model(db, model.id)
    model.status = "ready"
    model.error_text = None
    db.commit()
    from app.model_files import store_model_file

    store_model_file(db, model, "frag", frag_path)  # Platform F3: also in the firm's cloud storage (no-op locally)
    try:  # data of this model changed (first import or a re-read): drop the in-memory answers built from it
        from app import cost, schedules

        schedules.clear_cache()
        cost._QCACHE.clear()
    except Exception:  # noqa: BLE001
        pass
    _refresh_statistics(db)
    db.refresh(model)
    return model


def _refresh_statistics(db: Session) -> None:
    """Platform F1: after a bulk import a server database (PostgreSQL) has no statistics on the new rows and can pick
    slow query plans until autovacuum catches up; refresh them for the big tables. SQLite needs nothing."""
    from app.config import settings

    if settings.is_sqlite:
        return
    try:
        from sqlalchemy import text

        for table in ("elements", "spatial", "property"):
            db.execute(text(f"ANALYZE {table}"))
        db.commit()
    except Exception as e:  # statistics are an optimisation, never a reason to fail an import
        db.rollback()
        logger.warning(f"ANALYZE after import skipped: {e}")


def run_post_upload_checks_job(model_id: int, db: Session) -> None:
    """
    Step D1: When a model finishes processing:
    - Run model checks and rebuild unit register for that project
    - Store 'what improved / what is still missing' note against the model version
    """
    from app.bim_checks import run_bim_quality_checks
    from app.unit_register import build_unit_register

    model = db.get(ModelFile, model_id)
    if not model:
        return

    # 1. Run BIM quality checks
    try:
        run_bim_quality_checks(model.project_id, db)
    except Exception as e:
        logger.warning(f"Post-upload BIM checks failed for model {model_id}: {e}")
        db.rollback()  # a failed step must not poison the session for the next steps

    db.commit()  # short transactions: imports and sign-ins must not wait for the whole job
    # 2. Rebuild unit register
    reg_res = {}
    try:
        reg_res = build_unit_register(db, model.project_id)
    except Exception as e:
        logger.warning(f"Post-upload unit register rebuild failed for model {model_id}: {e}")
        db.rollback()  # a failed step must not poison the session for the next steps

    db.commit()  # short transactions: imports and sign-ins must not wait for the whole job
    # 3. Note from the data-health numbers (unit keys per the project's unit rules; missing units from the rebuild)
    from app.data_health import calculate_data_health

    health = {h["model_id"]: h for h in calculate_data_health(db, model.project_id)}
    cur = health.get(model.id, {})
    building = cur.get("building") or model.name or model.filename.replace(".ifc", "")
    replaced_excel = reg_res.get("replaced_excel", []) if isinstance(reg_res, dict) else []
    keyed = cur.get("rooms_with_unit_number_count", 0)
    missing_text = cur.get("units_missing_text", "unknown")
    prev = health.get(model.parent_model_id) if model.parent_model_id else None

    if replaced_excel:
        note = f"{building}: {len(replaced_excel)} Excel units now have room geometry; units not identified: {missing_text}"
    elif not cur.get("rooms_count"):
        note = f"{building}: no rooms (IfcSpace) in this model; units cannot be identified"
    elif prev is not None:
        note = (f"{building}: {prev.get('rooms_with_unit_number_count', 0)} -> {keyed} rooms with a unit key; "
                f"units not identified: {missing_text}")
    else:
        note = f"{building}: {keyed} rooms with a unit key; units not identified: {missing_text}"

    model.health_note = note
    db.commit()

    db.commit()  # short transactions: imports and sign-ins must not wait for the whole job
    # 4. R1 fix pack: record the open data problems after this upload (before/after for the design team)
    try:
        from app.fix_pack import take_snapshot

        take_snapshot(db, model.project_id, f"upload {model.filename}")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Post-upload fix pack snapshot failed for model {model_id}: {e}")
        db.rollback()  # a failed step must not poison the session for the next steps

    db.commit()  # short transactions: imports and sign-ins must not wait for the whole job
    # 5. V2 revision change report: the project's state after this upload (compared with the baseline later)
    try:
        from app.revision_report import take_snapshot as take_state_snapshot

        take_state_snapshot(db, model.project_id, f"upload {model.filename} v{model.version}", kind="auto")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Post-upload revision snapshot failed for model {model_id}: {e}")
        db.rollback()  # a failed step must not poison the session for the next steps

    db.commit()  # nothing of this job may stay open while the data is prepared

    # 6. Prepare the model's data for instant use (materials, quantities incl. geometry fallback) and write the import
    #    report (every IFC product must be in the store). Runs beside the job queue with its own session, read-only on
    #    the database, so the next model's processing does not wait for it.
    from app.import_prep import queue_prepare

    queue_prepare(model.id)


WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"
HEARTBEAT_S = 30


def lease_seconds() -> int:
    return int(os.getenv("MT_JOB_LEASE_S", "600"))


def claim_next_job(db: Session, worker_id: str = WORKER_ID) -> Optional[Job]:
    """Claim the oldest queued job for this worker. Safe with several workers (SQLite or PostgreSQL): the claim is one
    conditional UPDATE (`… WHERE id = ? AND status = 'queued'`), and only the worker whose UPDATE changed the row runs it."""
    for _ in range(5):
        cand = db.query(Job.id).filter(Job.status == "queued").order_by(Job.created_at.asc(), Job.id.asc()).first()
        if cand is None:
            return None
        now = datetime.utcnow()
        won = (db.query(Job).filter(Job.id == cand[0], Job.status == "queued")
               .update({"status": "running", "locked_by": worker_id, "started_at": now, "heartbeat_at": now,
                        "attempts": Job.attempts + 1}, synchronize_session=False))
        db.commit()
        if won == 1:
            return db.get(Job, cand[0])
    return None


class _Heartbeat:
    """While a job runs, refresh its heartbeat every HEARTBEAT_S seconds from a separate session."""

    def __init__(self, job_id: int, worker_id: str):
        self.job_id, self.worker_id = job_id, worker_id
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True, name=f"JobHeartbeat-{job_id}")

    def _run(self):
        while not self._stop.wait(HEARTBEAT_S):
            db = get_session_factory()()
            try:
                db.query(Job).filter(Job.id == self.job_id, Job.locked_by == self.worker_id).update(
                    {"heartbeat_at": datetime.utcnow()}, synchronize_session=False)
                db.commit()
            except Exception as e:  # a missed beat is not fatal; the lease is much longer than one beat
                logger.warning(f"Heartbeat for job {self.job_id} failed: {e}")
                db.rollback()
            finally:
                db.close()

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join(timeout=2.0)


def requeue_stale_jobs(max_attempts: int = 3) -> int:
    """Running jobs whose worker stopped beating for longer than the lease go back to the queue (or fail after
    `max_attempts`). Sends no write when there is nothing to do."""
    db: Session = get_session_factory()()
    try:
        cutoff = datetime.utcnow() - timedelta(seconds=lease_seconds())
        stale = (db.query(Job).filter(Job.status == "running")
                 .filter(or_(Job.heartbeat_at < cutoff, and_(Job.heartbeat_at.is_(None), Job.started_at < cutoff))).all())
        if not stale:
            return 0
        for job in stale:
            if (job.attempts or 0) >= max_attempts:
                job.status, job.finished_at = "failed", datetime.utcnow()
                job.log = f"Gave up after {job.attempts} attempts (worker {job.locked_by} stopped responding)"
                model = db.get(ModelFile, job.model_id)
                if model and job.kind != "post_upload_checks":
                    model.status, model.error_text = "failed", job.log
                    from app.account_link import cancel_deferred_for_model

                    cancel_deferred_for_model(db, job.model_id, reason=job.log)
            else:
                job.status, job.locked_by = "queued", None
        db.commit()
        logger.info(f"Re-queued or failed {len(stale)} stale jobs")
        return len(stale)
    finally:
        db.close()


def process_next_queued_job(worker_id: str = WORKER_ID) -> bool:
    """Claims the next queued job, executes it, and updates job/model statuses."""
    SessionFactory = get_session_factory()
    db: Session = SessionFactory()
    try:
        job = claim_next_job(db, worker_id)
        if not job:
            return False

        job_id, job_model_id, job_kind = job.id, job.model_id, job.kind
        print(f"[WORKER] Starting job {job.id} for model_id {job.model_id} (kind={job.kind}) on {worker_id}...", flush=True)

        try:
            with _Heartbeat(job.id, worker_id):
                if job.kind == "post_upload_checks":
                    run_post_upload_checks_job(job.model_id, db)
                    job.status = "completed"
                    job.finished_at = datetime.utcnow()
                    job.log = "Post-upload checks and unit rebuild completed"
                    db.commit()
                    print(f"[WORKER] Job {job.id} post_upload_checks for model_id {job.model_id} finished", flush=True)
                else:
                    from app.account_link import heavy_job_slot

                    with heavy_job_slot(
                        "process_ifc",
                        blocking=True,
                        stop_event=_worker_stop_event,
                        include_children=True,
                    ):
                        process_model_job(job.model_id, db)
                    job.status = "completed"
                    job.finished_at = datetime.utcnow()
                    job.log = "Processed successfully"
                    db.commit()
                    print(f"[WORKER] Job {job.id} for model_id {job.model_id} finished: READY", flush=True)

                    # D1: Queue automatic checks and unit register rebuild as a background job
                    post_job = Job(
                        model_id=job.model_id,
                        kind="post_upload_checks",
                        status="queued",
                    )
                    db.add(post_job)
                    db.commit()
                    notify_new_job()
        except Exception as e:
            db.rollback()  # first: the session may be in a failed state, and even reading job.id would raise
            print(f"[WORKER] Job {job_id} for model_id {job_model_id} FAILED: {e}", flush=True)
            logger.error(f"Job {job_id} ({job_kind}) for model {job_model_id} failed: {e}", exc_info=True)
            job = db.get(Job, job_id)
            if job is None:          # the model was deleted while it was being worked on: nothing of it is left behind
                if db.get(ModelFile, job_model_id) is None:
                    from app.erase import drop_model_files

                    drop_model_files([job_model_id], set())
                return True
            job.status = "failed"
            job.finished_at = datetime.utcnow()
            job.log = str(e)[:2000]
            if job_kind != "post_upload_checks":
                # only a failed conversion makes the model unusable; failed after-import checks leave it READY
                model = db.get(ModelFile, job_model_id)
                if model:
                    model.status = "failed"
                    model.error_text = str(e)
                from app.account_link import cancel_deferred_for_model

                cancel_deferred_for_model(db, job_model_id, reason=str(e))
            db.commit()

        return True
    finally:
        db.close()


def requeue_interrupted_jobs() -> int:
    """On server start, reset any job left 'running' back to 'queued'."""
    SessionFactory = get_session_factory()
    db: Session = SessionFactory()
    try:
        # Check first so a read-only startup or clean database sends zero write statements
        if not db.query(Job.id).filter(Job.status == "running").first():
            return 0
        count = (
            db.query(Job)
            .filter(Job.status == "running")
            .update({"status": "queued"})
        )
        db.commit()
        if count > 0:
            logger.info(f"Re-queued {count} interrupted jobs to 'queued'")
        return count
    finally:
        db.close()


def repair_false_failures() -> int:
    """Models marked failed only because their after-import checks failed (the conversion itself completed and the
    3D file exists) go back to READY and their checks are queued again. Sends no write when there is nothing to do."""
    db: Session = get_session_factory()()
    try:
        failed = db.query(ModelFile).filter(ModelFile.status == "failed").all()
        fixed = 0
        for m in failed:
            done = db.query(Job.id).filter(Job.model_id == m.id, Job.kind == "process_ifc", Job.status == "completed").first()
            if not done or not m.frag_path or not Path(m.frag_path).exists():
                continue
            m.status, m.error_text = "ready", None
            db.add(Job(model_id=m.id, kind="post_upload_checks", status="queued"))
            fixed += 1
        if fixed:
            db.commit()
            logger.info(f"Repaired {fixed} model(s) wrongly marked failed; their checks are queued again")
        return fixed
    finally:
        db.close()


def _worker_loop():
    logger.info("Background job worker thread started")
    try:
        repair_false_failures()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Repair of wrongly failed models skipped: {e}")
    # in-process mode (one server, one worker): anything still "running" was interrupted by the last stop
    requeue_interrupted_jobs()
    last_lease_check = 0.0
    last_charge_retry = 0.0

    while not _worker_stop_event.is_set():
        try:
            now_mono = time.time()
            if now_mono - last_lease_check > 60:
                last_lease_check = now_mono
                requeue_stale_jobs()
            if now_mono - last_charge_retry > 5:
                last_charge_retry = now_mono
                from app.account_link import hosted, retry_pending_charges

                if hosted():
                    retry_pending_charges()
            processed = process_next_queued_job()
            if not processed:
                with _job_condition:
                    _job_condition.wait(timeout=0.25)
        except Exception as e:
            logger.error(f"Worker loop error: {e}", exc_info=True)
            time.sleep(0.5)

    logger.info("Background job worker thread stopped")


def start_background_worker():
    global _worker_thread
    if _worker_thread is not None and _worker_thread.is_alive():
        return
    _worker_stop_event.clear()
    _worker_thread = threading.Thread(target=_worker_loop, daemon=True, name="JobWorker")
    _worker_thread.start()


def stop_background_worker():
    _worker_stop_event.set()
    with _job_condition:
        _job_condition.notify_all()
    if _worker_thread is not None:
        _worker_thread.join(timeout=2.0)


def notify_new_job():
    with _job_condition:
        _job_condition.notify()

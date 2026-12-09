"""G1: export a project for ArcGIS Pro / QGIS (no ArcGIS needed to produce it).

The package (zip) contains:
  ifc/<file>.ifc + <file>.prj (+ <file>.wld3 when the model needs the app's transform)  -> ArcGIS opens IFC directly
  masterplan.gpkg  (GeoPackage, layers buildings / storeys / units / rooms, Z-aware, in the chosen CRS)
  README.txt, manifest.json (CRS, feature counts, warnings, sha256 of every file)

Coordinates. Geometry is read from the IFC with ifcopenshell in IFC world coordinates (all placements applied,
including the IfcSite placement that Revit writes for shared coordinates), then mapped to the CRS:
  site_placement  identity (the IFC world coordinates already are the shared coordinates)
  ifc             IfcMapConversion: E = s(x cosθ - y sinθ) + E0, N = s(x sinθ + y cosθ) + N0, Z = z + H0
  manual          the app's manual placement: project origin + place offset + rotation (as the 3D viewer)
  none            not georeferenced: left out of the GeoPackage, listed as a warning
Outlines: buildings and storeys = convex hull of the slabs (honest and cheap; named so in the README);
rooms = union of the downward-facing faces of the IfcSpace mesh; units = union of their rooms' outlines.
Placeholder room shapes (unbounded Revit rooms, see unit_rules) get no geometry and area_status "unknown".
"""
from __future__ import annotations

import hashlib
import json
import math
import multiprocessing
import os
import re
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.auth import is_field_allowed_for_role
from app.config import settings
from app.models import Element, ModelFile, Project, Unit, UnitCommercial
from app.unit_rules import resolve_ifc_path

GEOM_VERSION = "g1v1"


class GisExportError(Exception):
    pass


def _deps():
    try:
        import numpy  # noqa: F401
        import pyogrio  # noqa: F401
        import shapely  # noqa: F401
        from pyproj import CRS  # noqa: F401
    except ImportError as e:  # pragma: no cover - depends on the install
        raise GisExportError(
            f"GIS export needs extra packages ({e.name}). Run: backend\\.venv\\Scripts\\pip install -r backend\\requirements.txt"
        )


def _cache_dir() -> Path:
    d = Path(os.environ.get("MT_GIS_CACHE") or (settings.data_dir / "cache" / "gis"))
    d.mkdir(parents=True, exist_ok=True)
    return d


# ------------------------------------------------------------------------------------------- transforms


def crs_transform(m: ModelFile, project: Project) -> Optional[Callable[[float, float, float], Tuple[float, float, float]]]:
    src = (m.georef_source or "none").lower()
    if src == "site_placement":
        return lambda x, y, z: (x, y, z)
    if src == "ifc":
        th = math.radians(m.rotation_deg or 0.0)
        s = m.scale or 1.0
        e0, n0, h0 = m.easting or 0.0, m.northing or 0.0, m.elevation or 0.0
        c, sn = math.cos(th), math.sin(th)
        return lambda x, y, z: (s * (x * c - y * sn) + e0, s * (x * sn + y * c) + n0, z + h0)
    if src == "manual":
        th = math.radians(m.place_rot_deg or 0.0)
        c, sn = math.cos(th), math.sin(th)
        e0 = (project.origin_easting or 0.0) + (m.place_x or 0.0)
        n0 = (project.origin_northing or 0.0) + (m.place_y or 0.0)
        h0 = (project.origin_elevation or 0.0) + (m.place_z or 0.0)
        return lambda x, y, z: (x * c - y * sn + e0, x * sn + y * c + n0, z + h0)
    return None


def wld3_text(t: Callable[[float, float, float], Tuple[float, float, float]]) -> str:
    """Esri world file for 3D data: two lines 'fromX,fromY,fromZ toX,toY,toZ' (two points define the transform)."""
    lines = []
    for p in ((0.0, 0.0, 0.0), (1000.0, 0.0, 0.0)):
        q = t(*p)
        lines.append(f"{p[0]:.6f},{p[1]:.6f},{p[2]:.6f} {q[0]:.6f},{q[1]:.6f},{q[2]:.6f}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------------------- IFC geometry


def _footprint(verts, faces):
    """Union of the downward-facing triangles (plan footprint) as a shapely geometry, plus min z, area."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    tris, zmin = [], math.inf
    for k in range(0, len(faces), 3):
        a, b, c = faces[k] * 3, faces[k + 1] * 3, faces[k + 2] * 3
        ax, ay, az = verts[b] - verts[a], verts[b + 1] - verts[a + 1], verts[b + 2] - verts[a + 2]
        bx, by, bz = verts[c] - verts[a], verts[c + 1] - verts[a + 1], verts[c + 2] - verts[a + 2]
        nz = ax * by - ay * bx
        n = math.sqrt((ay * bz - az * by) ** 2 + (az * bx - ax * bz) ** 2 + nz * nz)
        if n > 1e-9 and nz < -0.85 * n:
            tris.append(Polygon([(verts[a], verts[a + 1]), (verts[b], verts[b + 1]), (verts[c], verts[c + 1])]))
            zmin = min(zmin, verts[a + 2], verts[b + 2], verts[c + 2])
    if not tris:
        return None, None
    g = unary_union([t.buffer(0) for t in tris if t.is_valid or t.buffer(0).is_valid])
    return g, zmin


def model_geometry(m: ModelFile) -> Dict[str, Any]:
    """Per model (cached by IFC sha256): slab hull points per storey-less guid, and space footprints.

    {"slabs": {guid: {"hull": [[x,y],...], "zmin": z, "zmax": z}}, "spaces": {guid: {"wkt": ..., "z": z, "area": a,
     "w": width, "d": depth, "n": vertex count}}}  - all in IFC world coordinates.
    """
    cache = _cache_dir() / f"{GEOM_VERSION}_{m.sha256}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    import ifcopenshell
    import ifcopenshell.geom
    from shapely.geometry import MultiPoint

    path = resolve_ifc_path(m)
    if path is None:
        raise GisExportError(f"IFC file of model {m.id} ({m.filename}) not found")
    f = ifcopenshell.open(str(path))
    st = ifcopenshell.geom.settings()
    st.set(st.USE_WORLD_COORDS, True)
    out: Dict[str, Any] = {"slabs": {}, "spaces": {}}
    for kind, items in (("slabs", f.by_type("IfcSlab")), ("spaces", f.by_type("IfcSpace"))):
        if not items:
            continue
        it = ifcopenshell.geom.iterator(st, f, max(1, multiprocessing.cpu_count() - 1), include=items)
        if not it.initialize():
            continue
        while True:
            sh = it.get()
            v, fa = sh.geometry.verts, sh.geometry.faces
            if v:
                xs, ys, zs = v[0::3], v[1::3], v[2::3]
                if kind == "slabs":
                    hull = MultiPoint(list(zip(xs, ys))).convex_hull
                    pts = list(hull.exterior.coords) if hull.geom_type == "Polygon" else list(zip(xs, ys))[:2]
                    out["slabs"][sh.guid] = {"hull": [[round(x, 3), round(y, 3)] for x, y in pts], "zmin": min(zs), "zmax": max(zs)}
                else:
                    g, zmin = _footprint(v, fa)
                    out["spaces"][sh.guid] = {
                        "wkt": g.wkt if g is not None and not g.is_empty else None,
                        "z": zmin if zmin is not None else min(zs),
                        "area": round(g.area, 4) if g is not None else 0.0,
                        "w": round(max(xs) - min(xs), 2), "d": round(max(ys) - min(ys), 2), "n": len(v) // 3,
                    }
            if not it.next():
                break
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


def _placeholders(spaces: Dict[str, Any], has_area: set) -> set:
    """Same rule as unit_rules: a room with no area property whose box (w x d, <= 8 vertices) repeats on >= 5 rooms
    is an unbounded Revit room. Rooms with an area property are real rooms even when they are identical boxes."""
    from collections import Counter

    shapes = Counter((s["w"], s["d"]) for s in spaces.values() if s["n"] <= 8)
    bad = {k for k, n in shapes.items() if n >= 5}
    return {g for g, s in spaces.items() if g not in has_area and s["n"] <= 8 and (s["w"], s["d"]) in bad}


# ------------------------------------------------------------------------------------------- package


def _transform_geom(g, t, z):
    from shapely.ops import transform as sh_transform

    return sh_transform(lambda x, y, zz=None: tuple(zip(*[t(a, b, z)[:3] for a, b in zip(x, y)])), g)


def build_package(db: Session, project_id: int, epsg: int, out_zip: Path, role: Optional[str] = None,
                  include_prices: bool = False, include_ifc: bool = True) -> Dict[str, Any]:
    """Write the package to `out_zip` (streamed: IFC files are not held in memory). Returns the manifest."""
    _deps()
    import numpy as np
    import pyogrio.raw as raw
    import shapely
    from pyproj import CRS
    from pyproj.enums import WktVersion
    from shapely.geometry import MultiPoint
    from shapely.ops import unary_union

    from app.data_health import calculate_data_health

    project = db.get(Project, project_id)
    if project is None:
        raise GisExportError("Project not found")
    try:
        crs = CRS.from_epsg(int(epsg))
    except Exception:
        raise GisExportError(f"Unknown EPSG code {epsg}")
    prj = crs.to_wkt(WktVersion.WKT1_ESRI)
    prices = include_prices and is_field_allowed_for_role(role, "commercial", "price")

    models = db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True)).order_by(ModelFile.id).all()
    health = {h["model_id"]: h for h in calculate_data_health(db, project_id)}
    warnings: List[str] = []
    for m in models:
        h = health.get(m.id, {})
        if h and not h.get("coordinates_ok", True):
            warnings.append(f"{m.filename}: {h.get('status_reason')}")
    from app.unit_rules import load_mapping, load_rooms

    mapping, _ = load_mapping(db, project_id)
    rooms_all, _m = load_rooms(db, project_id, mapping)
    has_area = {r.gid for r in rooms_all if r.area_source == "property"}
    storey_of = {g: s for g, s in db.query(Element.global_id, Element.storey).filter(
        Element.model_id.in_([m.id for m in models]), Element.ifc_type.in_(["IfcSlab", "IfcSpace"])).all()}

    layers: Dict[str, Dict[str, Any]] = {k: {"geom": [], "rows": []} for k in ("buildings", "storeys", "units", "rooms")}
    room_geo: Dict[str, Any] = {}  # guid -> (shapely geom in CRS or None, z, area, status)
    for m in models:
        t = crs_transform(m, project)
        if t is None:
            warnings.append(f"{m.filename}: not georeferenced (no site placement, map conversion or manual placement): left out of the GeoPackage")
            continue
        geo = model_geometry(m)
        # buildings / storeys from slabs
        slabs = geo["slabs"]
        if slabs:
            pts = [tuple(p) for s in slabs.values() for p in s["hull"]]
            zmin = min(s["zmin"] for s in slabs.values())
            zmax = max(s["zmax"] for s in slabs.values())
            by_storey: Dict[str, List] = defaultdict(list)
            for g, s in slabs.items():
                by_storey[storey_of.get(g) or "(no storey)"].append(s)
            hull = MultiPoint(pts).convex_hull
            if hull.geom_type == "Polygon":
                layers["buildings"]["geom"].append(_transform_geom(hull, t, zmin))
                layers["buildings"]["rows"].append({"model_file": m.filename, "name": health.get(m.id, {}).get("building") or m.name,
                                                    "floors": len(by_storey), "height_m": round(zmax - zmin, 2),
                                                    "base_z": round(t(0, 0, zmin)[2], 3), "georef": m.georef_source,
                                                    "warning": next((w for w in warnings if w.startswith(m.filename)), "")})
            for sname, ss in sorted(by_storey.items()):
                sh = MultiPoint([tuple(p) for s in ss for p in s["hull"]]).convex_hull
                if sh.geom_type != "Polygon":
                    continue
                z = min(s["zmin"] for s in ss)
                layers["storeys"]["geom"].append(_transform_geom(sh, t, z))
                layers["storeys"]["rows"].append({"model_file": m.filename, "storey": sname, "elevation_m": round(t(0, 0, z)[2], 3)})
        ph = _placeholders(geo["spaces"], has_area)
        for g, s in geo["spaces"].items():
            if g in ph or not s["wkt"]:
                room_geo[g] = (None, None, None, "unknown (unbounded room in Revit)" if g in ph else "no geometry")
            else:
                room_geo[g] = (_transform_geom(shapely.from_wkt(s["wkt"]), t, s["z"]), t(0, 0, s["z"])[2], s["area"], "geometry")

    # units + rooms
    units = db.query(Unit).filter(Unit.project_id == project_id).order_by(Unit.sort_key).all()
    comm = {c.unit_key: c for c in db.query(UnitCommercial).filter(UnitCommercial.project_id == project_id).all()}
    unit_of: Dict[str, str] = {}
    unknown_units: List[str] = []
    for u in units:
        guids = json.loads(u.member_element_guids or "[]")
        for g in guids:
            unit_of[g] = u.unit_key
        parts = [room_geo[g] for g in guids if g in room_geo]
        known = [p for p in parts if p[0] is not None]
        if not guids:
            geom, status = None, "no room geometry (Excel schedule)"
        elif len(known) < len(parts) or not known:
            geom, status = None, "unknown (unbounded room in Revit)"
            unknown_units.append(u.unit_key)
        else:
            geom = unary_union([p[0] for p in known])
            status = "geometry"
        c = comm.get(u.unit_key)
        row = {"unit_key": u.unit_key, "unit_type": u.unit_type, "building": u.building, "storey": u.storey,
               "internal_m2": u.internal_area, "balcony_m2": u.balcony_area, "total_m2": u.total_area,
               "key_source": u.key_source, "source_note": u.source_note or "", "status": c.status if c else "no_status",
               "area_status": status}
        if prices:
            row["price"] = c.price if c and c.price is not None else None
            row["currency"] = c.currency if c else None
        layers["units"]["geom"].append(geom)
        layers["units"]["rows"].append(row)
    for g, (geom, z, area, status) in room_geo.items():
        layers["rooms"]["geom"].append(geom)
        layers["rooms"]["rows"].append({"global_id": g, "storey": storey_of.get(g) or "", "unit_key": unit_of.get(g, ""),
                                        "area_m2": area, "area_status": status})

    # write
    tmp = _cache_dir() / f"export_{project_id}_{datetime.utcnow():%Y%m%d%H%M%S%f}.gpkg"
    counts = {}
    try:
        for name, lay in layers.items():
            rows = lay["rows"]
            counts[name] = len(rows)
            fields = list(rows[0].keys()) if rows else ["empty"]
            data = [np.array([r.get(f) for r in rows], dtype=object) if rows else np.array([], dtype=object) for f in fields]
            for k, f in enumerate(fields):
                vals = [r.get(f) for r in rows]
                if vals and all(isinstance(v, (int, float)) or v is None for v in vals) and any(v is not None for v in vals):
                    data[k] = np.array([np.nan if v is None else float(v) for v in vals], dtype="float64")
                else:
                    data[k] = np.array(["" if v is None else str(v) for v in vals], dtype=object)
            wkb = np.array([shapely.to_wkb(gm, output_dimension=3) if gm is not None else None for gm in lay["geom"]], dtype=object)
            raw.write(str(tmp), geometry=wkb, field_data=data, fields=fields, layer=name, driver="GPKG",
                      crs=f"EPSG:{int(epsg)}", geometry_type="MultiPolygon Z", promote_to_multi=True)
        gpkg_bytes = tmp.read_bytes()
    finally:
        tmp.unlink(missing_ok=True)

    small: Dict[str, bytes] = {"masterplan.gpkg": gpkg_bytes}
    ifc_files: Dict[str, Path] = {}
    for m in models:
        t = crs_transform(m, project)
        base = re.sub(r"\.ifc$", "", m.filename, flags=re.IGNORECASE)
        if include_ifc:
            p = resolve_ifc_path(m)
            if p is not None:
                ifc_files[f"ifc/{base}.ifc"] = p
        small[f"ifc/{base}.prj"] = prj.encode()
        if t is not None and (m.georef_source or "") in ("ifc", "manual"):
            small[f"ifc/{base}.wld3"] = wld3_text(t).encode()
    small["README.txt"] = _readme(project, epsg, crs.name, counts, warnings, unknown_units, prices).encode()
    digests = {k: hashlib.sha256(v).hexdigest() for k, v in small.items()}
    for k, p in ifc_files.items():
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        digests[k] = h.hexdigest()
    manifest = {"app": "Masterplan Twin", "export": "G1 GIS package", "project": project.name,
                "exported_at": datetime.utcnow().isoformat() + "Z", "crs": f"EPSG:{int(epsg)}", "crs_name": crs.name,
                "layers": counts, "prices_included": prices, "warnings": warnings,
                "units_with_unknown_area": unknown_units, "files": dict(sorted(digests.items()))}
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for k, v in small.items():
            z.writestr(k, v)
        for k, p in ifc_files.items():
            z.write(p, k)
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
    return manifest


def _readme(project: Project, epsg: int, crs_name: str, counts: Dict[str, int], warnings: List[str],
            unknown: List[str], prices: bool) -> str:
    w = "\n".join(f"  - {x}" for x in warnings) or "  (none)"
    return f"""Masterplan Twin - GIS package for "{project.name}"
Coordinate system: EPSG:{epsg} ({crs_name}). Heights in metres.

ArcGIS Pro
  1. Insert > New Map > New Local Scene.
  2. Add Data > ifc/<file>.ifc  (each IFC has a .prj next to it; a .wld3 where the app placed/rotated the model).
     Check: Catalog > right-click the file > Properties > Spatial Reference = {crs_name}.
  3. Add Data > masterplan.gpkg > buildings, storeys, units, rooms.
     For 3D: layer Properties > Elevation (features have Z) or extrude buildings by "height_m".
  4. Join your own tables on units.unit_key.
QGIS: Layer > Add Layer > Add Vector Layer > masterplan.gpkg (the IFC files need a plugin).

Layers ({', '.join(f'{k}: {v}' for k, v in counts.items())})
  buildings  outline = convex hull of the model's slabs; floors, height_m, base_z, georef, warning
  storeys    outline = convex hull of that storey's slabs; elevation_m
  units      outline = union of the unit's room footprints; unit_key, type, areas, key_source, status{', price' if prices else ''}
             area_status "unknown (unbounded room in Revit)": the rooms have no area/shape in the model -> no outline
             area_status "no room geometry (Excel schedule)": unit known only from the Excel schedule -> no outline
  rooms      IfcSpace footprints with their unit_key

Warnings
{w}
Units without an outline because their rooms have no shape in the model: {len(unknown)}
"""

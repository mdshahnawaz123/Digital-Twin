"""Concept outline of a processed IFC model: storeys, their plan footprints, spaces and units.

This is what an early-design tool (REA Spacio) needs from a real model: where the floors are, what each floor
covers in plan, and which rooms belong to which home. It is deliberately not the model itself - no walls, no
mesh, no properties. The heavy reading was already done when the model was imported; the plan geometry comes
from `gis_export.model_geometry`, which is cached per IFC checksum.

Coordinates: an IFC on a survey grid has coordinates in the hundreds of thousands, while a design tool works in
local metres around zero. Every outline here is therefore shifted by a stated origin and returned in metres
about [0, 0]. The origin, the model's rotation and its coordinate reference are returned beside it, so the
receiving tool can place the outline on its own site and still know where it really is.

Shapes use the same form the design tool uses: a region is a list of {"outer": [[x, y], ...], "holes": [...]}.
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.gis_export import GisExportError, model_geometry
from app.models import Element, ModelFile, Project, SpatialStructure, Unit

# The agreed shape of this answer. Raise it when a field changes meaning or disappears; the receiving tool
# checks it and refuses a contract it does not know rather than reading the wrong thing.
CONTRACT = 1

DEFAULT_SIMPLIFY = 0.25      # metres; outlines come from meshes and would otherwise carry thousands of points
MAX_SPACES = 2000            # a big tower has thousands of rooms; past this the list is cut and said to be cut


class OutlineError(Exception):
    """The outline cannot be produced, with a reason meant for the person reading it."""


def _shapely():
    try:
        from shapely import wkt as shapely_wkt
        from shapely.geometry import MultiPolygon, Polygon
        from shapely.ops import unary_union
    except ImportError as e:  # pragma: no cover - depends on the install
        raise OutlineError(
            f"The outline needs the geometry packages ({e.name}). "
            "Run: backend\\.venv\\Scripts\\pip install -r backend\\requirements.txt"
        ) from e
    return shapely_wkt, Polygon, MultiPolygon, unary_union


def _region(geom, origin: Tuple[float, float], tol: float) -> List[Dict[str, List[List[float]]]]:
    """A shapely geometry as [{outer, holes}], shifted to the origin, simplified, rounded to the millimetre."""
    if geom is None or geom.is_empty:
        return []
    if tol > 0:
        geom = geom.simplify(tol, preserve_topology=True)
        if geom.is_empty:
            return []
    ox, oy = origin
    ring = lambda c: [[round(x - ox, 3), round(y - oy, 3)] for x, y in c]          # noqa: E731
    out = []
    for poly in (geom.geoms if geom.geom_type in ("MultiPolygon", "GeometryCollection") else [geom]):
        if poly.geom_type != "Polygon" or poly.is_empty or len(poly.exterior.coords) < 4:
            continue
        out.append({"outer": ring(poly.exterior.coords[:-1]),
                    "holes": [ring(h.coords[:-1]) for h in poly.interiors if len(h.coords) >= 4]})
    return out


def _area(region: List[Dict[str, Any]]) -> float:
    """Area of a region, from its own returned coordinates (so the number matches the shape that was sent)."""
    def ring_area(r):
        a = 0.0
        for i, (x1, y1) in enumerate(r):
            x2, y2 = r[(i + 1) % len(r)]
            a += x1 * y2 - x2 * y1
        return abs(a) / 2
    return round(sum(ring_area(s["outer"]) - sum(ring_area(h) for h in s["holes"]) for s in region), 2)


def _origin_of(geom: Dict[str, Any]) -> Tuple[Tuple[float, float], str]:
    """The point of the model that becomes [0, 0] in the answer.

    This is a point in the model's own coordinates, taken from the middle of its plan extent. It is not the
    georeference: where the model sits on a survey grid is reported separately, so the receiver can work out
    the true position as georeference + (rotated) local point."""
    xs: List[float] = []
    ys: List[float] = []
    for s in geom.get("slabs", {}).values():
        for x, y in s.get("hull", []):
            xs.append(x)
            ys.append(y)
    if not xs:
        return (0.0, 0.0), "model origin (no plan geometry to centre on)"
    return (round((min(xs) + max(xs)) / 2, 3), round((min(ys) + max(ys)) / 2, 3)), "centre of the plan extent"


def concept_outline(db: Session, model: ModelFile, *, spaces: bool = True, units: bool = True,
                    simplify: float = DEFAULT_SIMPLIFY, max_spaces: int = MAX_SPACES) -> Dict[str, Any]:
    """Build the outline. Raises OutlineError with a readable reason when it cannot."""
    if model.status != "ready":
        raise OutlineError(f"This model is '{model.status}', not ready. Import must finish before its outline can be read.")
    shapely_wkt, Polygon, _MultiPolygon, unary_union = _shapely()
    try:
        geom = model_geometry(model)
    except GisExportError as e:
        raise OutlineError(str(e)) from e
    except FileNotFoundError as e:
        raise OutlineError(f"The IFC file of this model is no longer on disk ({e}).") from e

    slabs: Dict[str, Any] = geom.get("slabs", {})
    space_geom: Dict[str, Any] = geom.get("spaces", {})
    origin, origin_note = _origin_of(geom)
    skipped: List[str] = []

    nodes = db.query(SpatialStructure).filter(SpatialStructure.model_id == model.id).all()
    storey_nodes = sorted([n for n in nodes if n.kind == "storey"],
                          key=lambda n: (n.elevation if n.elevation is not None else 0.0))
    space_nodes = [n for n in nodes if n.kind == "space"]
    site_node = next((n for n in nodes if n.kind == "site"), None)
    building_node = next((n for n in nodes if n.kind == "building"), None)

    # which storey each element belongs to (the importer already recorded this per element)
    storey_of_element: Dict[str, str] = {
        e.global_id: e.storey_global_id
        for e in db.query(Element.global_id, Element.storey_global_id)
        .filter(Element.model_id == model.id, Element.storey_global_id.isnot(None)).all()
    }
    by_storey: Dict[str, List[Any]] = {n.global_id: [] for n in storey_nodes}
    unplaced = 0
    for guid, s in slabs.items():
        hull = s.get("hull") or []
        if len(hull) < 3:
            continue
        key = storey_of_element.get(guid)
        if key not in by_storey:
            # no recorded storey: fall back to the nearest storey level below the slab
            z = s.get("zmin")
            cands = [n for n in storey_nodes if n.elevation is not None and z is not None and n.elevation <= z + 0.5]
            key = (cands[-1].global_id if cands else (storey_nodes[0].global_id if storey_nodes else None))
            unplaced += 1
        if key is None:
            continue
        try:
            by_storey[key].append(Polygon(hull).buffer(0))
        except Exception:
            skipped.append(f"slab {guid}: its plan hull is not a usable polygon")
    if unplaced:
        skipped.append(f"{unplaced} slab(s) had no recorded storey and were placed at the nearest level below")

    # unit of each room, so a space can say which home it belongs to
    unit_of: Dict[str, Dict[str, str]] = {}
    unit_rows: Dict[str, Dict[str, Any]] = {}
    if units:
        for u in db.query(Unit).filter(Unit.project_id == model.project_id).all():
            unit_rows[u.unit_key] = {"unit_key": u.unit_key, "unit_type": u.unit_type, "building": u.building,
                                     "storey": u.storey, "internal_m2": round(u.internal_area, 2),
                                     "balcony_m2": round(u.balcony_area, 2), "total_m2": round(u.total_area, 2)}
            for g in json.loads(u.member_element_guids or "[]"):
                unit_of[g] = {"unit_key": u.unit_key, "unit_type": u.unit_type}

    storeys: List[Dict[str, Any]] = []
    space_count = 0
    space_cut = False
    all_outlines = []
    zmin_all, zmax_all = math.inf, -math.inf
    for i, n in enumerate(storey_nodes):
        parts = by_storey.get(n.global_id) or []
        region = _region(unary_union(parts), origin, simplify) if parts else []
        if parts:
            all_outlines.extend(parts)
        nxt = storey_nodes[i + 1].elevation if i + 1 < len(storey_nodes) else None
        height = (round(nxt - n.elevation, 3)
                  if nxt is not None and n.elevation is not None and nxt > n.elevation else None)
        row: Dict[str, Any] = {
            "global_id": n.global_id, "name": n.name or n.long_name or f"Level {i}",
            "elevation": round(n.elevation, 3) if n.elevation is not None else None,
            "height": height, "outline": region, "outline_source": "slabs" if region else "none",
            "area": _area(region), "spaces": [],
        }
        if not region:
            skipped.append(f"storey '{row['name']}': no slab geometry, so it has no footprint")
        storeys.append(row)
    by_id = {r["global_id"]: r for r in storeys}

    if spaces:
        for n in sorted(space_nodes, key=lambda n: (n.name or "")):
            g = space_geom.get(n.global_id)
            if not g or not g.get("wkt"):
                skipped.append(f"space '{n.name or n.global_id}': no plan geometry in the model")
                continue
            if space_count >= max_spaces:
                space_cut = True
                break
            target = by_id.get(n.parent_global_id)
            if target is None:
                z = g.get("z")
                cands = [r for r in storeys if r["elevation"] is not None and z is not None and r["elevation"] <= z + 0.5]
                target = cands[-1] if cands else (storeys[0] if storeys else None)
            if target is None:
                continue
            try:
                region = _region(shapely_wkt.loads(g["wkt"]), origin, simplify)
            except Exception:
                skipped.append(f"space '{n.name or n.global_id}': its plan shape could not be read")
                continue
            if not region:
                continue
            u = unit_of.get(n.global_id)
            target["spaces"].append({
                "global_id": n.global_id, "name": n.name or n.long_name or "", "outline": region,
                "area": _area(region), "model_area": round(g.get("area") or 0.0, 2),
                "unit_key": (u or {}).get("unit_key"), "unit_type": (u or {}).get("unit_type"),
            })
            space_count += 1

    for s in slabs.values():
        if s.get("zmin") is not None:
            zmin_all = min(zmin_all, s["zmin"])
        if s.get("zmax") is not None:
            zmax_all = max(zmax_all, s["zmax"])
    building_region = _region(unary_union(all_outlines), origin, simplify) if all_outlines else []
    project = db.query(Project).filter(Project.id == model.project_id).first()

    return {
        "contract": CONTRACT,
        "generated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "source": {"app": "Masterplan Twin", "kind": "ifc-model"},
        "model": {"id": model.id, "name": model.name, "filename": model.filename, "sha256": model.sha256,
                  "version": model.version, "is_latest": bool(model.is_latest), "status": model.status,
                  "element_count": model.element_count},
        "project": {"id": model.project_id, "name": project.name if project else ""},
        "units_of_length": "m",
        # what [0, 0] of these outlines is, in the model's own coordinates
        "origin": {"model_x": origin[0], "model_y": origin[1], "note": origin_note},
        # and where the model itself sits in the real world, untouched, so the true position can be rebuilt
        "georeference": {"easting": model.easting, "northing": model.northing,
                         "elevation": model.elevation, "crs": model.crs,
                         "latitude": model.latitude, "longitude": model.longitude,
                         "rotation_deg": float(model.rotation_deg or 0.0), "source": model.georef_source},
        "placement": {"x": float(model.place_x or 0.0), "y": float(model.place_y or 0.0),
                      "z": float(model.place_z or 0.0), "rot_deg": float(model.place_rot_deg or 0.0)},
        "site": {"name": (site_node.name if site_node else None), "outline": [], "outline_source": "none",
                 "note": "IfcSite boundaries are not read; use the building footprint or your own plot."},
        "building": {"name": (building_node.name if building_node else model.name), "outline": building_region,
                     "area": _area(building_region), "storeys": len(storeys),
                     "base": round(zmin_all, 3) if zmin_all != math.inf else None,
                     "top": round(zmax_all, 3) if zmax_all != -math.inf else None,
                     "height": round(zmax_all - zmin_all, 3) if zmin_all != math.inf and zmax_all != -math.inf else None},
        "storeys": storeys,
        "units": sorted(unit_rows.values(), key=lambda r: r["unit_key"]) if units else [],
        "report": {"storeys": len(storeys), "storeys_with_outline": sum(1 for r in storeys if r["outline"]),
                   "spaces": space_count, "spaces_cut_off": space_cut, "units": len(unit_rows),
                   "slabs_read": len(slabs), "simplify_m": simplify,
                   "skipped": skipped[:50], "skipped_total": len(skipped)},
    }

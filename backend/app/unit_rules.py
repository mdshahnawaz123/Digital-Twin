"""Unit register rules (S1): turn IFC rooms (IfcSpace) into sellable units, driven by a per-project mapping.

The mapping is data, not code. It is looked up in this order:
  1. <MT_DATA_DIR>/unit_mappings/<project_id>.json   (set through PUT /api/projects/{id}/units/mapping)
  2. config/unit_mappings/<project name>.json         (shipped with the repository, e.g. "Sample Project.json")
  3. DEFAULT_MAPPING (generic: rooms grouped by room Number, else by Name)

Rule kinds (applied in order; a room belongs to at most one unit):
  room_number        rooms whose Number matches `number_pattern` form one unit per Number      -> model-explicit
  building_container all rooms of one IfcBuilding (name matches `building_pattern`) = one unit   -> model-explicit
  infer_from_template rooms on a target storey are matched to the template storey's explicit units by
                     same Name + same type + plan centroid within `tolerance_m`; a unit is inferred only if EVERY
                     template room has exactly one match                                           -> model-inferred
  generic            fallback grouping used for small/fixture projects                             -> model-explicit
Balconies are attached ONLY by an explicit key: their Number equals the unit key (room_number rule) or a
`balcony_tags` pattern such as 5-205 / 5-1005 that names exactly one explicit unit on the same storey.
Nothing is assigned by geometric distance (S0: only 4 of 20 tagged balconies agreed with the nearest unit).
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import get_repo_root, settings
from app.models import Element, ModelFile, Project, PropertyRecord

DEFAULT_MAPPING: Dict[str, Any] = {
    "type_field": "Identity Data.Department",
    "name_field": "Identity Data.Name",
    "number_fields": ["Identity Data.Number", "Pset_SpaceCommon.Reference", "Siteform_Unit.UnitId", "Siteform_Balcony.UnitId"],
    "area_fields": [
        "Dimensions.Area",
        "Qto_SpaceBaseQuantities.NetFloorArea",
        "Pset_SpaceCommon.NetFloorArea",
        "Siteform_Unit.InternalArea",
        "Siteform_Unit.NetArea",
        "Siteform_Balcony.Area",
    ],
    "balcony_name_pattern": "BALCONY|TERRACE",
    "rules": [{"kind": "generic"}],
    "balcony_tags": [],
}

FIELDS_NEEDED = {
    "Identity Data.Department",
    "Identity Data.Name",
    "Identity Data.Number",
    "Pset_SpaceCommon.Reference",
    "Pset_SpaceCommon.Category",
    "Dimensions.Area",
    "Qto_SpaceBaseQuantities.NetFloorArea",
    "Pset_SpaceCommon.NetFloorArea",
    "Siteform_Unit.UnitId",
    "Siteform_Unit.UnitType",
    "Siteform_Unit.InternalArea",
    "Siteform_Unit.NetArea",
    "Siteform_Balcony.UnitId",
    "Siteform_Balcony.Area",
    "Other.Category",
    "REA_Parking.Level",
}


# --------------------------------------------------------------------------------------------------- mapping


def _safe_name(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip()


def mapping_paths(project: Project) -> Tuple[Path, Path]:
    return (settings.data_dir / "unit_mappings" / f"{project.id}.json",
            get_repo_root() / "config" / "unit_mappings" / f"{_safe_name(project.name)}.json")


def load_mapping(db: Session, project_id: int) -> Tuple[Dict[str, Any], str]:
    project = db.get(Project, project_id)
    if project is not None:
        for p in mapping_paths(project):
            if p.exists():
                m = dict(DEFAULT_MAPPING)
                m.update(json.loads(p.read_text(encoding="utf-8")))
                return m, str(p)
    return dict(DEFAULT_MAPPING), "default"


def save_mapping(db: Session, project_id: int, mapping: Dict[str, Any]) -> str:
    validate_mapping(mapping)
    project = db.get(Project, project_id)
    path = mapping_paths(project)[0]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(mapping, indent=2), encoding="utf-8")
    return str(path)


def validate_mapping(mapping: Dict[str, Any]) -> None:
    kinds = {"room_number", "building_container", "infer_from_template", "generic"}
    for r in mapping.get("rules", []):
        if r.get("kind") not in kinds:
            raise ValueError(f"Unknown rule kind {r.get('kind')!r}; allowed: {sorted(kinds)}")
        for key in ("number_pattern", "storey_pattern", "building_pattern", "target_storey_pattern", "type_pattern"):
            if key in r:
                re.compile(r[key])
        if r.get("kind") == "room_number" and r.get("key_format"):
            groups = set(re.compile(r["number_pattern"]).groupindex)
            try:
                r["key_format"].format(**{g: "x" for g in groups})
            except (KeyError, IndexError, ValueError) as exc:
                raise ValueError(f"key_format {r['key_format']!r} must use only the named groups of number_pattern "
                                 f"({sorted(groups)})") from exc


# --------------------------------------------------------------------------------------------------- rooms


class Room:
    __slots__ = ("gid", "model_id", "storey", "building", "name", "number", "type", "area", "area_source", "is_area",
                 "is_balcony")

    def __init__(self, el: Element, props: Dict[str, Tuple[Optional[str], Optional[float]]], mapping: Dict[str, Any]):
        def text(field: str) -> str:
            v = props.get(field)
            return (v[0] if v and v[0] is not None else "") or ""

        self.gid = el.global_id
        self.model_id = el.model_id
        self.storey = el.storey or ""
        self.building = el.building or ""
        self.name = (text(mapping["name_field"]) or el.name or "").strip()
        self.number = ""
        for f in mapping["number_fields"]:
            if text(f).strip():
                self.number = text(f).strip()
                break
        self.type = (text(mapping["type_field"]) or text("Siteform_Unit.UnitType") or text("Pset_SpaceCommon.Category")).strip()
        self.area = 0.0
        self.area_source = ""
        for f in mapping["area_fields"]:
            v = props.get(f)
            if v and v[1] is not None and v[1] > 0:
                self.area = float(v[1])
                self.area_source = "property"
                break
        is_circ = self.name.lower() in ("core", "corridor") or self.type.lower() in ("core", "corridor")
        is_bay = bool(text("REA_Parking.Level"))
        # Revit Area, circulation or a parking bay of ArchiTwin Concept: not a sellable room
        self.is_area = text("Other.Category").strip().lower() == "areas" or is_circ or is_bay
        self.is_balcony = bool(re.search(mapping["balcony_name_pattern"], self.name, re.IGNORECASE))


def parking_bays(db: Session, model_ids: Iterable[int]) -> set:
    """(model id, GlobalId) of the parking bays in IFC files of ArchiTwin Concept. They are IfcSpace too, but never a room or a home."""
    return set(db.query(PropertyRecord.model_id, PropertyRecord.global_id).filter(
        PropertyRecord.model_id.in_(list(model_ids)), PropertyRecord.pset == "REA_Parking", PropertyRecord.name == "Level").tuples().all())


def load_rooms(db: Session, project_id: int, mapping: Dict[str, Any]) -> Tuple[List[Room], Dict[int, ModelFile]]:
    # latest version of each model only: superseded revisions stay stored for Compare but are not part of the project
    models = {m.id: m for m in db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True)).all()}
    if not models:
        return [], models
    els = (
        db.query(Element)
        .filter(Element.model_id.in_(list(models)), Element.ifc_type == "IfcSpace")
        .order_by(Element.model_id, Element.id)
        .all()
    )
    props: Dict[str, Dict[str, Tuple[Optional[str], Optional[float]]]] = defaultdict(dict)
    # the fields a project's mapping names (e.g. a Revit 2011 export's "PSet_Revit_Identity Data.Number") are read too
    wanted = set(FIELDS_NEEDED) | {mapping.get("type_field") or "", mapping.get("name_field") or ""}
    wanted |= set(mapping.get("number_fields") or []) | set(mapping.get("area_fields") or [])
    wanted = {f for f in wanted if "." in f}
    if els:
        q = (
            db.query(PropertyRecord.global_id, PropertyRecord.pset, PropertyRecord.name, PropertyRecord.value_text,
                     PropertyRecord.value_num)
            .filter(PropertyRecord.model_id.in_(list(models)))
            .filter(PropertyRecord.pset.in_({f.split(".", 1)[0] for f in wanted}))
            .filter(PropertyRecord.name.in_({f.split(".", 1)[1] for f in wanted}))
        )
        gids = {e.global_id for e in els}
        for gid, pset, name, vt, vn in q:
            if gid in gids:
                props[gid][f"{pset}.{name}"] = (vt, vn)
    return [Room(e, props.get(e.global_id, {}), mapping) for e in els], models


# --------------------------------------------------------------------------------------------------- geometry


def space_geometry(model: ModelFile, gids: Iterable[str]) -> Dict[str, Tuple[float, float, float, float, float, int]]:
    """(centroid x, centroid y, floor area m², width, depth, vertex count) of each IfcSpace (world coords, from the IFC).

    Centroid = mean of the mesh vertices (same as tools/discover_units.py, S0). Floor area = sum of the areas of the
    downward-facing triangles (normal z < -0.85), i.e. the room's footprint, used when the IFC has no area property.
    Width/depth/vertex count let the caller detect placeholder shapes: Revit exports an unbounded ("Not Enclosed")
    room as a small default box, identical for every such room (a large project's tower: 2.54 m x 2.91 m, 8 vertices).
    Cached per IFC sha256 in <data>/cache/space_geometry_<sha>.json.
    """
    wanted = set(gids)
    cache_file = settings.data_dir / "cache" / f"space_geometry_v2_{model.sha256}.json"
    cache: Dict[str, List[float]] = {}
    if cache_file.exists():
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    missing = [g for g in wanted if g not in cache]
    if missing:
        ifc_path = resolve_ifc_path(model)
        if ifc_path is None:
            raise FileNotFoundError(f"IFC file for model {model.id} not found ({model.ifc_path})")
        import ifcopenshell
        import ifcopenshell.geom

        f = ifcopenshell.open(str(ifc_path))
        st = ifcopenshell.geom.settings()
        st.set(st.USE_WORLD_COORDS, True)
        for g in missing:
            try:
                shape = ifcopenshell.geom.create_shape(st, f.by_guid(g))
                v, fa = shape.geometry.verts, shape.geometry.faces
                if not v:
                    cache[g] = []
                    continue
                xs, ys = v[0::3], v[1::3]
                area = 0.0
                for k in range(0, len(fa), 3):
                    a, b, c = fa[k] * 3, fa[k + 1] * 3, fa[k + 2] * 3
                    ax, ay, az = v[b] - v[a], v[b + 1] - v[a + 1], v[b + 2] - v[a + 2]
                    bx, by, bz = v[c] - v[a], v[c + 1] - v[a + 1], v[c + 2] - v[a + 2]
                    nx, ny, nz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
                    n = math.sqrt(nx * nx + ny * ny + nz * nz)
                    if n > 1e-9 and nz < -0.85 * n:
                        area += 0.5 * n
                cache[g] = [sum(xs) / len(xs), sum(ys) / len(ys), round(area, 4),
                            round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3), len(v) // 3]
            except Exception:
                cache[g] = []
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(cache), encoding="utf-8")
    return {g: tuple(cache[g]) for g in wanted if len(cache.get(g) or []) == 6}


def space_centroids(model: ModelFile, gids: Iterable[str]) -> Dict[str, Tuple[float, float]]:
    """Plan centroids (see space_geometry)."""
    return {g: (t[0], t[1]) for g, t in space_geometry(model, gids).items()}


def resolve_ifc_path(model: ModelFile) -> Optional[Path]:
    candidates = []
    if model.ifc_path:
        candidates.append(Path(model.ifc_path))
        candidates.append(settings.uploads_dir / Path(str(model.ifc_path).replace("\\", "/")).name)
    candidates.append(settings.uploads_dir / f"{model.id}.ifc")
    for c in candidates:
        try:
            if c.exists():
                return c
        except OSError:
            continue
    # Platform F3: not on this disk -> the firm's cloud storage (None with local storage)
    from app.model_files import local_model_path

    return local_model_path(None, model, "ifc")


# --------------------------------------------------------------------------------------------------- rules


def _model_in_scope(rule: Dict[str, Any], models: Dict[int, ModelFile], model_id: int) -> bool:
    pat = rule.get("models")
    return not pat or bool(re.search(pat, models[model_id].filename or ""))


def _new_unit(key: str, building: str, storey: str, utype: str, rooms: List[Room], source: str, note: str,
              model_id: Optional[int]) -> Dict[str, Any]:
    internal = sum(r.area for r in rooms if not r.is_balcony)
    balcony = sum(r.area for r in rooms if r.is_balcony)
    return {
        "unit_key": key, "building": building, "storey": storey, "unit_type": utype or "Unassigned type",
        "internal_area": round(internal, 2), "balcony_area": round(balcony, 2),
        "total_area": round(internal + balcony, 2), "key_source": source, "source_note": note,
        "model_id": model_id, "member_element_guids": [r.gid for r in rooms],
    }


def _most_common(values: Iterable[str]) -> str:
    c = Counter(v for v in values if v)
    return c.most_common(1)[0][0] if c else ""


def compute_units(db: Session, project_id: int, mapping: Optional[Dict[str, Any]] = None,
                  rooms_out: Optional[List["Room"]] = None) -> Dict[str, Any]:
    """Read-only: returns {"units": [...], "missing": [...], "unassigned_balconies": [...], "counts": {...}}.
    `rooms_out` (optional) receives every room with its final area_source (R1 fix pack: unbounded rooms)."""
    if mapping is None:
        mapping, _ = load_mapping(db, project_id)
    rooms, models = load_rooms(db, project_id, mapping)
    if rooms_out is not None:
        rooms_out.extend(rooms)
    used: set = set()
    units: List[Dict[str, Any]] = []
    missing: List[Dict[str, Any]] = []
    explicit_by_storey: Dict[Tuple[int, str], List[Dict[str, Any]]] = defaultdict(list)
    room_by_gid = {r.gid: r for r in rooms}

    for rule in mapping.get("rules", []):
        kind = rule["kind"]
        scope = [r for r in rooms if r.gid not in used and not r.is_area and _model_in_scope(rule, models, r.model_id)]
        if rule.get("storey_pattern"):
            scope = [r for r in scope if re.search(rule["storey_pattern"], r.storey)]

        if kind == "room_number":
            # one unit per room Number; with `key_format` the rooms whose Numbers give the same key form one unit,
            # e.g. number_pattern "^(?P<home>[AB])[12]\d\d$" + key_format "Home {home}" (rooms A101..A205 = Home A)
            groups: Dict[str, List[Room]] = defaultdict(list)
            for r in scope:
                m = re.search(rule["number_pattern"], r.number) if r.number else None
                if m:
                    groups[rule["key_format"].format(**m.groupdict()) if rule.get("key_format") else r.number].append(r)
            for key, rs in sorted(groups.items()):
                storey = _most_common(r.storey for r in rs)
                u = _new_unit(key, rule.get("building") or _most_common(r.building for r in rs), storey,
                              rule.get("unit_type") or _most_common(r.type for r in rs if not r.is_balcony) or _most_common(r.type for r in rs),
                              rs, "model-explicit", "model-explicit (room Number)", rs[0].model_id)
                units.append(u)
                explicit_by_storey[(rs[0].model_id, storey)].append(u)
                used.update(r.gid for r in rs)

        elif kind == "building_container":
            groups = defaultdict(list)
            for r in scope:
                m = re.search(rule["building_pattern"], r.building)
                if not m:
                    continue
                n = int(m.group(1))
                if rule.get("min") is not None and n < rule["min"]:
                    continue
                if rule.get("max") is not None and n > rule["max"]:
                    continue
                groups[n].append(r)
            for n, rs in sorted(groups.items()):
                key = rule.get("key_format", "Building {n}").format(n=n)
                tpat = rule.get("type_pattern")
                types = {r.type for r in rs if r.type and (not tpat or re.search(tpat, r.type))}
                if len(types) != 1:
                    missing.append({"unit_key": key, "reason": f"building has {len(types)} unit types {sorted(types)}",
                                    "rooms": len(rs), "model_id": rs[0].model_id})
                    continue
                u = _new_unit(key, key, _most_common(r.storey for r in rs), types.pop(), rs, "model-explicit",
                              "model-explicit (building)", rs[0].model_id)
                units.append(u)
                used.update(r.gid for r in rs)

        elif kind == "infer_from_template":
            tmpl_storey = rule["template_storey"]
            tmpl_units = [u for (mid, st), us in explicit_by_storey.items() if st == tmpl_storey for u in us]
            tmpl_rooms = [r for r in rooms if r.storey == tmpl_storey and _model_in_scope(rule, models, r.model_id)]
            targets = [r for r in scope if re.search(rule["target_storey_pattern"], r.storey)]
            if not tmpl_units or not targets:
                continue
            model = models[tmpl_rooms[0].model_id] if tmpl_rooms else models[targets[0].model_id]
            cent = space_centroids(model, [r.gid for r in tmpl_rooms] + [r.gid for r in targets])
            tol = float(rule.get("tolerance_m", 0.30))
            by_storey: Dict[str, List[Room]] = defaultdict(list)
            for r in targets:
                by_storey[r.storey].append(r)
            for storey, srooms in sorted(by_storey.items()):
                level = int(re.search(rule["target_storey_pattern"], storey).group(1))
                matches: Dict[str, List[Room]] = defaultdict(list)  # template gid -> matched target rooms
                for r in srooms:
                    if r.gid not in cent:
                        continue
                    cands = [t for t in tmpl_rooms if t.gid in cent and t.name == r.name and t.type == r.type
                             and math.hypot(cent[r.gid][0] - cent[t.gid][0], cent[r.gid][1] - cent[t.gid][1]) <= tol]
                    if len(cands) == 1:
                        matches[cands[0].gid].append(r)
                for tu in sorted(tmpl_units, key=lambda u: u["unit_key"]):
                    suffix = tu["unit_key"].split("-")[-1]
                    key = rule["key_format"].format(level=level, suffix=suffix)
                    trs = [room_by_gid[g] for g in tu["member_element_guids"]]
                    bad = [t.name for t in trs if len(matches.get(t.gid, [])) != 1]
                    if bad:
                        missing.append({"unit_key": key, "storey": storey, "reason": "rooms without a unique match",
                                        "rooms_failed": bad, "model_id": srooms[0].model_id})
                        continue
                    rs = [matches[t.gid][0] for t in trs]
                    units.append(_new_unit(key, tu["building"], storey, tu["unit_type"], rs, "model-inferred",
                                           f"inferred from {tmpl_storey} layout", rs[0].model_id))
                    used.update(r.gid for r in rs)

        elif kind == "generic":
            units.extend(_generic_units(scope, used))

    # Balconies: explicit tags only
    unassigned_balconies: List[Dict[str, Any]] = []
    tag_rules = mapping.get("balcony_tags", [])
    if tag_rules:
        for r in rooms:
            if not r.is_balcony or r.gid in used or r.is_area:
                continue
            target = None
            for tr in tag_rules:
                m = re.search(tr["pattern"], r.number or "")
                if not m:
                    continue
                level, unit_no = int(m.group(1)), int(m.group(2))
                cands = [u for u in explicit_by_storey.get((r.model_id, r.storey), [])
                         if re.search(r"(\d+)$", u["unit_key"])
                         and int(re.search(r"(\d+)$", u["unit_key"]).group(1)) in (unit_no, level * 100 + unit_no)]
                if len(cands) == 1:
                    target = cands[0]
                break
            if target is not None:
                target["member_element_guids"].append(r.gid)
                target["balcony_area"] = round(target["balcony_area"] + r.area, 2)
                target["total_area"] = round(target["total_area"] + r.area, 2)
                used.add(r.gid)
            elif any(re.search(rs.get("storey_pattern", ""), r.storey) for rs in tag_rules):
                unassigned_balconies.append({"global_id": r.gid, "number": r.number, "storey": r.storey})

    # Rooms without an area property: floor area from the IFC geometry (S0: only 55% of a large project's rooms have one).
    # Runs after the balconies are attached, so their areas are filled too.
    _fill_areas_from_geometry(units, room_by_gid, models)

    counts = Counter(u["key_source"] for u in units)
    return {"units": units, "missing": missing, "unassigned_balconies": unassigned_balconies,
            "counts": {"model-explicit": counts.get("model-explicit", 0), "model-inferred": counts.get("model-inferred", 0),
                       "missing": len(missing), "unassigned_balconies": len(unassigned_balconies),
                       "rooms_total": len(rooms), "rooms_in_units": len(used)}}


def _fill_areas_from_geometry(units: List[Dict[str, Any]], room_by_gid: Dict[str, "Room"],
                              models: Dict[int, ModelFile]) -> None:
    need: Dict[int, List[str]] = defaultdict(list)
    for u in units:
        for g in u["member_element_guids"]:
            r = room_by_gid.get(g)
            if r is not None and r.area <= 0:
                need[r.model_id].append(g)
    for mid, gids in need.items():
        try:
            geo = space_geometry(models[mid], gids)
        except Exception:  # noqa: BLE001 - no IFC or unreadable geometry: keep the property areas, log it
            import logging

            logging.getLogger("masterplan").exception("room areas from geometry failed for model %s", mid)
            continue
        # Placeholder boxes: the same (width, depth) on >= 5 rooms with <= 8 vertices are not real room shapes
        shapes = Counter((round(t[3], 2), round(t[4], 2)) for t in geo.values() if t[5] <= 8)
        placeholder = {k for k, n in shapes.items() if n >= 5}
        for g in gids:
            if g not in geo:
                continue
            t = geo[g]
            if t[5] <= 8 and (round(t[3], 2), round(t[4], 2)) in placeholder:
                room_by_gid[g].area_source = "unknown"  # unbounded room in Revit: no area, no real shape
            elif t[2] > 0:
                room_by_gid[g].area = t[2]
                room_by_gid[g].area_source = "geometry"
    for u in units:
        rs = [room_by_gid[g] for g in u["member_element_guids"] if g in room_by_gid]
        if not rs:
            continue
        internal = sum(r.area for r in rs if not r.is_balcony)
        balcony = sum(r.area for r in rs if r.is_balcony)
        u["internal_area"], u["balcony_area"] = round(internal, 2), round(balcony, 2)
        u["total_area"] = round(internal + balcony, 2)
        unknown = [r for r in rs if r.area_source == "unknown" and not r.is_balcony]
        if unknown:
            # a partial sum would look like a real (too small) area: report the internal/total area as unknown (0)
            u["internal_area"], u["total_area"] = 0.0, 0.0
        if unknown and "area unknown" not in u["source_note"]:
            u["area_unknown"] = True
            u["source_note"] += f" · area unknown: {len(unknown)} of {len(rs)} rooms have no area in the model"
        elif any(r.area_source == "geometry" for r in rs) and "area from geometry" not in u["source_note"]:
            u["source_note"] += " · area from geometry"


def _generic_units(scope: List[Room], used: set) -> List[Dict[str, Any]]:
    """Fallback for projects without a mapping: one unit per (building, storey, Number-or-Name)."""
    groups: Dict[Tuple[str, str, str], List[Room]] = defaultdict(list)
    for r in scope:
        key = r.number or r.name or f"Space_{r.gid[:8]}"
        groups[(r.building or "Building", r.storey or "Level 1", key)].append(r)
    multiple_buildings = len({b for (b, _s, _k) in groups}) > 1
    out = []
    for (bldg, storey, raw_key), rs in sorted(groups.items()):
        key = raw_key
        if multiple_buildings and not re.match(r"^B\d+-L\d+-U\d+$", key, re.IGNORECASE):
            m = re.search(r"Building\s+([A-Za-z0-9]+)", bldg, re.IGNORECASE)
            if m and not key.upper().startswith(m.group(1).upper()) and not key.upper().startswith("T"):
                key = f"{m.group(1).upper()}-{raw_key}"
        note = "model-explicit (room Number)" if rs[0].number else "model-explicit (room Name)"
        utype = _most_common(r.type for r in rs if not r.is_balcony) or _most_common(r.type for r in rs) or "Residential"
        out.append(_new_unit(key, bldg, storey, utype, rs,
                             "model-explicit", note, rs[0].model_id))
        used.update(r.gid for r in rs)
    return out

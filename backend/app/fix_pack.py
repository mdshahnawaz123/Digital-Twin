"""R1: Revit fix pack - every data problem that holds the twin back, as a to-do list for the design team.

Problems found (read-only, from the database, the unit rules and the IFC room geometry):
  unbounded_room   high    unit rooms with no area AND the repeated placeholder box: "Not Enclosed" rooms in Revit
                           (one issue per unit, the rooms listed)
  missing_unit     medium  units expected from the template floor whose rooms cannot be matched (or no rooms)
  misplaced_model  high    a building file > 300 m from the other file of the same building (shared coordinates)
  no_slabs         low     a model without floor slabs: no building outline in GIS, no Structure row in 4D
  storey_case      low     storey names in one building that differ only in upper/lower case or spaces
  revit_areas      low     Revit Area (zoning) objects exported as IfcSpace next to the rooms
Each issue has a stable id (so a re-export shows what was fixed), the elements, the owner and the Revit fix steps.
Outputs: BCF 2.1 (Revit / Navisworks / BIMcollab, XSD-validated, stable topic GUIDs) and Excel. History snapshots give
the before/after after each upload.
"""
from __future__ import annotations

import io
import re
import uuid
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models import Element, ModelFile, Project, SpatialStructure

NS = uuid.UUID("5b0d8f3e-6c52-4f43-9a8e-2b1c0f7e9d11")
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

CATEGORIES: Dict[str, Dict[str, Any]] = {
    "unbounded_room": {
        "label": "Rooms not enclosed (no area)", "severity": "high", "owner": "Architect (Revit model)",
        "fix": [
            "Open the level plan in Revit and select the room: Revit shows 'Not Enclosed' or 'Redundant Room'.",
            "Close the boundary: add Room Separation Lines at openings, or fix walls that do not meet.",
            "Check that walls and columns have 'Room Bounding' on (also in linked models).",
            "Area in the room's properties must now be > 0 and the plan shows the room fill.",
            "Re-export IFC with rooms (IfcSpace) and upload it: the unit area becomes known.",
        ],
    },
    "missing_unit": {
        "label": "Units that cannot be identified", "severity": "medium", "owner": "Architect (Revit model)",
        "fix": [
            "Place rooms for the unit on this level with the same layout as the template floor.",
            "Number each room with the unit key (Number = e.g. T5-05-002), as on the template floor.",
            "Or, if the unit is not modelled yet, add it to the Excel unit schedule (Data Health > Excel template).",
        ],
    },
    "misplaced_model": {
        "label": "Model in the wrong place (shared coordinates)", "severity": "high", "owner": "BIM coordinator",
        "fix": [
            "Open the file in Revit and link the other file of this building (Origin to Origin) to check the offset.",
            "Manage > Coordinates > Acquire Coordinates from the site/coordination model (or Publish from it).",
            "IFC export settings: Coordinate Base = Shared Coordinates, same as the other files of the project.",
            "Re-export and upload: the warning disappears when both files of the building are within 300 m.",
        ],
    },
    "no_slabs": {
        "label": "Model without floor slabs", "severity": "low", "owner": "BIM coordinator",
        "fix": [
            "Check that floors are modelled as Floors (IfcSlab) and that the Floors category is exported.",
            "IFC export: include the Floors category and the 'current view only' option off.",
        ],
    },
    "storey_case": {
        "label": "Level names that differ only in case", "severity": "low", "owner": "BIM coordinator",
        "fix": [
            "Use one spelling for each level across the files of a building (e.g. 'A5 - Building Top').",
            "Rename the level in Revit (Views > Levels) and re-export.",
        ],
    },
    "revit_areas": {
        "label": "Revit Areas exported as rooms", "severity": "low", "owner": "BIM coordinator",
        "fix": [
            "Revit Area objects (area plans) are exported as IfcSpace next to the rooms.",
            "IFC export: turn off 'Export Areas' / map Areas to a different class, unless they are wanted.",
            "The twin ignores them for units, but they double the space count in other tools.",
        ],
    },
}


def _issue_id(category: str, key: str) -> str:
    return str(uuid.uuid5(NS, f"{category}:{key}"))


def _latest_models(db: Session, project_id: int) -> List[ModelFile]:
    return (db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
            .order_by(ModelFile.id).all())


def _storey_elev(db: Session, model_ids: List[int]) -> Dict[Tuple[int, str], float]:
    out = {}
    for mid, name, e in db.query(SpatialStructure.model_id, SpatialStructure.name, SpatialStructure.elevation).filter(
            SpatialStructure.model_id.in_(model_ids or [-1]), SpatialStructure.kind == "storey"):
        out[(mid, name or "")] = e or 0.0
    return out


def collect_issues(db: Session, project_id: int) -> List[Dict[str, Any]]:
    """All current problems, most severe first. Read-only (the IFC files are only read for room geometry)."""
    from app.data_health import calculate_data_health
    from app.unit_rules import compute_units, space_geometry

    models = _latest_models(db, project_id)
    by_id = {m.id: m for m in models}
    elev = _storey_elev(db, list(by_id))
    issues: List[Dict[str, Any]] = []

    def add(cat: str, key: str, model: Optional[ModelFile], title: str, detail: str, elements: List[Dict[str, Any]],
            storey: str = "", unit_key: str = "", where: Optional[Tuple[float, float, float]] = None):
        c = CATEGORIES[cat]
        issues.append({"id": _issue_id(cat, key), "category": cat, "category_label": c["label"], "severity": c["severity"],
                       "owner": c["owner"], "model_id": model.id if model else None,
                       "model_file": model.filename if model else "", "storey": storey, "unit_key": unit_key,
                       "title": title, "detail": detail, "elements": elements, "fix": c["fix"],
                       "where": list(where) if where else None})

    # unit rules: unbounded rooms + missing units
    rooms: List[Any] = []
    try:
        res = compute_units(db, project_id, rooms_out=rooms)
    except Exception:  # noqa: BLE001 - no mapping / no rooms: nothing to report from the unit rules
        res = {"units": [], "missing": []}
    room_by_gid = {r.gid: r for r in rooms}
    geo_cache: Dict[int, Dict[str, Any]] = {}

    def geo(mid: int, gids: List[str]) -> Dict[str, Any]:
        if mid not in geo_cache:
            want = [r.gid for r in rooms if r.model_id == mid and r.area_source == "unknown"]
            try:
                geo_cache[mid] = space_geometry(by_id[mid], want) if mid in by_id and want else {}
            except Exception:  # noqa: BLE001 - IFC not readable here: issue without a location
                geo_cache[mid] = {}
        return {g: geo_cache[mid][g] for g in gids if g in geo_cache[mid]}

    for u in res["units"]:
        bad = [room_by_gid[g] for g in u["member_element_guids"] if g in room_by_gid and room_by_gid[g].area_source == "unknown"]
        if not bad:
            continue
        m = by_id.get(bad[0].model_id)
        pts = geo(bad[0].model_id, [r.gid for r in bad])
        where = None
        if pts:
            xs = [p[0] for p in pts.values()]
            ys = [p[1] for p in pts.values()]
            where = (sum(xs) / len(xs), sum(ys) / len(ys), elev.get((bad[0].model_id, bad[0].storey), 0.0))
        names = ", ".join(sorted({r.name or r.number or r.gid for r in bad}))
        add("unbounded_room", f"{u['unit_key']}", m,
            f"{u['unit_key']}: {len(bad)} of {len(u['member_element_guids'])} rooms not enclosed",
            f"Unit {u['unit_key']} on {u['storey']} ({m.filename if m else ''}): rooms {names} have no area in the "
            f"model and the default room box, so the unit area is unknown in Sales, GIS and the unit register.",
            [{"global_id": r.gid, "name": r.name, "number": r.number} for r in bad], u["storey"], u["unit_key"], where)

    for mu in res.get("missing", []):
        m = by_id.get(mu.get("model_id"))
        failed = mu.get("rooms_failed") or []
        add("missing_unit", mu["unit_key"], m, f"{mu['unit_key']}: unit not found on {mu.get('storey') or 'its level'}",
            f"Unit {mu['unit_key']} is expected on {mu.get('storey') or 'this level'} but {mu.get('reason', 'its rooms are missing')}"
            + (f" (template rooms without a match: {', '.join(failed[:8])}{'…' if len(failed) > 8 else ''})" if failed else "") + ".",
            [], mu.get("storey", ""), mu["unit_key"])

    # data health: coordinates, Revit Areas
    for h in calculate_data_health(db, project_id):
        m = by_id.get(h["model_id"])
        if not m:
            continue
        if not h.get("coordinates_ok", True):
            add("misplaced_model", m.filename, m, f"{m.filename}: placed away from the other file of its building",
                f"{h.get('status_reason') or 'More than 300 m from the other file of this building.'} "
                f"It appears in the wrong place in 3D, in the GIS export and on the site plan.", [])
        if h.get("revit_areas_count"):
            add("revit_areas", m.filename, m, f"{m.filename}: {h['revit_areas_count']} Revit Areas exported as rooms",
                f"{h['revit_areas_count']} IfcSpace objects are Revit Areas (category 'Areas'), next to "
                f"{h.get('rooms_count', 0)} real rooms.", [])

    # slabs / storey names, straight from the element table
    slab_count = Counter(mid for (mid,) in db.query(Element.model_id).filter(
        Element.model_id.in_(list(by_id) or [-1]), Element.ifc_type == "IfcSlab"))
    for m in models:
        if not slab_count.get(m.id):
            add("no_slabs", m.filename, m, f"{m.filename}: no floor slabs",
                "The model has no IfcSlab: there is no building outline in the GIS export and no Structure row in the "
                "4D template for it.", [])
    series: Dict[str, Dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for mid, st in db.query(SpatialStructure.model_id, SpatialStructure.name).filter(
            SpatialStructure.model_id.in_(list(by_id) or [-1]), SpatialStructure.kind == "storey"):
        if st:
            ser = re.sub(r"-\d+$", "", re.sub(r"\.ifc$", "", by_id[mid].filename, flags=re.I))
            series[ser][re.sub(r"\s+", " ", st).strip().lower()].add(st)
    for ser, names in series.items():
        for _k, spellings in names.items():
            if len(spellings) > 1:
                sp = sorted(spellings)
                add("storey_case", f"{ser}:{sp[0].lower()}", None, f"{ser}: level written {len(sp)} ways",
                    f"Level names {', '.join(repr(x) for x in sp)} are the same level written differently in the files "
                    f"of {ser}.", [])

    issues.sort(key=lambda i: (SEVERITY_ORDER[i["severity"]], i["category"], i["model_file"], i["unit_key"], i["title"]))
    return issues


_CACHE: Dict[Tuple, List[Dict[str, Any]]] = {}


def current_issues(db: Session, project_id: int) -> List[Dict[str, Any]]:
    """collect_issues, cached until a model, the unit register or the unit mapping changes."""
    from sqlalchemy import func

    from app.models import Unit
    from app.unit_rules import load_mapping

    models = _latest_models(db, project_id)
    ucount, uupd = db.query(func.count(Unit.id), func.max(Unit.updated_at)).filter(Unit.project_id == project_id).one()
    try:
        _m, mpath = load_mapping(db, project_id)
        mtime = Path(mpath).stat().st_mtime if mpath and Path(mpath).exists() else 0
    except Exception:  # noqa: BLE001
        mtime = 0
    from app.config import settings

    key = (str(settings.data_dir), project_id,
           tuple((m.id, m.sha256, str(m.created_at), m.place_x, m.place_y) for m in models), ucount, str(uupd), mtime)
    if key not in _CACHE:
        for k in [k for k in _CACHE if k[0] == project_id]:
            del _CACHE[k]
        _CACHE[key] = collect_issues(db, project_id)
    return _CACHE[key]


def summarise(issues: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_cat = Counter(i["category"] for i in issues)
    return {"total": len(issues), "by_severity": dict(Counter(i["severity"] for i in issues)),
            "by_category": {k: by_cat.get(k, 0) for k in CATEGORIES},
            "by_owner": dict(Counter(i["owner"] for i in issues)),
            "elements": sum(len(i["elements"]) for i in issues)}


# ------------------------------------------------------------------ history (before / after)

def _history_key(project_id: int, db=None) -> str:
    """Platform F3: the history lives in the firm's storage; an old data/fix_pack/<id>_history.json is adopted once."""
    from app.config import settings
    from app.storage import adopt_legacy_file, get_storage, project_key

    key = project_key(db, project_id, "fix_pack", "history.json")
    adopt_legacy_file(get_storage(), settings.data_dir / "fix_pack" / f"{project_id}_history.json", key)
    return key


def load_history(project_id: int, db=None) -> List[Dict[str, Any]]:
    from app.storage import get_storage

    try:
        return get_storage().read_json(_history_key(project_id, db), []) or []
    except (OSError, ValueError):
        return []


def take_snapshot(db: Session, project_id: int, reason: str, issues: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    issues = collect_issues(db, project_id) if issues is None else issues
    snap = {"taken_at": datetime.utcnow().isoformat() + "Z", "reason": reason, "summary": summarise(issues),
            "ids": sorted(i["id"] for i in issues)}
    hist = (load_history(project_id, db) + [snap])[-50:]
    from app.storage import get_storage

    get_storage().write_json(_history_key(project_id, db), hist)
    return snap


def compare(issues: List[Dict[str, Any]], history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Now vs the last snapshot (before) and vs the first one (since the start)."""
    now = {i["id"] for i in issues}
    if not history:
        return {"baseline": None}
    last, first = history[-1], history[0]
    prev = set(last["ids"])
    return {"baseline": {"taken_at": last["taken_at"], "reason": last["reason"], "total": len(prev)},
            "fixed_since_last": len(prev - now), "new_since_last": len(now - prev),
            "fixed_since_first": len(set(first["ids"]) - now), "first": {"taken_at": first["taken_at"], "total": len(first["ids"])}}


# ------------------------------------------------------------------ exports

def bcf_zip(db: Session, project_id: int, issues: List[Dict[str, Any]]) -> bytes:
    """BCF 2.1, one topic per issue (stable topic GUIDs), components = the problem elements, camera above the place."""
    import xml.etree.ElementTree as ET

    from app.bcf.bcf_service import TINY_PNG_BYTES, get_markup_schema, get_version_schema, get_visinfo_schema

    now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        version_xml = '<?xml version="1.0" encoding="UTF-8"?>\n<Version VersionId="2.1">\n    <DetailedVersion>2.1</DetailedVersion>\n</Version>'
        get_version_schema().validate(version_xml)
        zf.writestr("bcf.version", version_xml)
        for n, i in enumerate(issues, 1):
            vp = str(uuid.uuid5(NS, "vp:" + i["id"]))
            mk = ET.Element("Markup")
            if i["model_file"]:  # BCF: a Header must contain a File, so issues without a model have no Header
                hd = ET.SubElement(mk, "Header")
                f = ET.SubElement(hd, "File", {"isExternal": "true"})
                ET.SubElement(f, "Filename").text = i["model_file"]
            t = ET.SubElement(mk, "Topic", {"Guid": i["id"], "TopicType": "Data quality",
                                             "TopicStatus": "Open"})
            ET.SubElement(t, "Title").text = i["title"][:250]
            ET.SubElement(t, "Priority").text = {"high": "High", "medium": "Medium", "low": "Low"}[i["severity"]]
            ET.SubElement(t, "Index").text = str(n)
            ET.SubElement(t, "Labels").text = i["category_label"]
            ET.SubElement(t, "CreationDate").text = now
            ET.SubElement(t, "CreationAuthor").text = "Masterplan Twin fix pack"
            ET.SubElement(t, "AssignedTo").text = i["owner"]
            fix = "\n".join(f"{k}. {s}" for k, s in enumerate(i["fix"], 1))
            ET.SubElement(t, "Description").text = f"{i['detail']}\n\nHow to fix:\n{fix}"
            vps = ET.SubElement(mk, "Viewpoints", {"Guid": vp})
            ET.SubElement(vps, "Viewpoint").text = "viewpoint.bcfv"
            ET.SubElement(vps, "Snapshot").text = "snapshot.png"
            raw = ET.tostring(mk, encoding="utf-8")
            get_markup_schema().validate(raw.decode("utf-8"))
            zf.writestr(f"{i['id']}/markup.bcf", raw)

            vi = ET.Element("VisualizationInfo", {"Guid": vp})
            if i["elements"]:
                comps = ET.SubElement(vi, "Components")
                sel = ET.SubElement(comps, "Selection")
                for e in i["elements"]:
                    c = ET.SubElement(sel, "Component", {"IfcGuid": e["global_id"]} if re.match(r"^[0-9A-Za-z_$]{22}$", e["global_id"]) else {})
                    ET.SubElement(c, "OriginatingSystem").text = "MasterplanTwin"
                    if not re.match(r"^[0-9A-Za-z_$]{22}$", e["global_id"]):
                        ET.SubElement(c, "AuthoringToolId").text = e["global_id"]
                ET.SubElement(comps, "Visibility", {"DefaultVisibility": "true"})
            if i["where"]:
                x, y, z = i["where"]
                eye, target = (x - 20.0, y - 20.0, z + 18.0), (x, y, z + 1.5)  # IFC axes (Z up), looking down at 40°
                d = [target[k] - eye[k] for k in range(3)]
                ln = sum(v * v for v in d) ** 0.5
                cam = ET.SubElement(vi, "PerspectiveCamera")
                for tag, vals in (("CameraViewPoint", eye), ("CameraDirection", [v / ln for v in d]), ("CameraUpVector", (0.0, 0.0, 1.0))):
                    el = ET.SubElement(cam, tag)
                    for ax, v in zip("XYZ", vals):
                        ET.SubElement(el, ax).text = f"{v:.4f}"
                ET.SubElement(cam, "FieldOfView").text = "60.0"
            raw = ET.tostring(vi, encoding="utf-8")
            get_visinfo_schema().validate(raw.decode("utf-8"))
            zf.writestr(f"{i['id']}/viewpoint.bcfv", raw)
            zf.writestr(f"{i['id']}/snapshot.png", TINY_PNG_BYTES)
    return buf.getvalue()


def excel(db: Session, project_id: int, issues: List[Dict[str, Any]], cmp: Dict[str, Any]) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    project = db.get(Project, project_id)
    wb = openpyxl.Workbook()
    head_fill = PatternFill("solid", fgColor="1E293B")
    sev_fill = {"high": "FECACA", "medium": "FDE68A", "low": "E2E8F0"}

    ws = wb.active
    ws.title = "Summary"
    s = summarise(issues)
    ws.append([f"Revit fix pack - {project.name if project else project_id}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"Generated {datetime.utcnow():%Y-%m-%d %H:%M} UTC · {s['total']} issues · {s['elements']} elements"])
    if cmp.get("baseline"):
        ws.append([f"Since the last check ({cmp['baseline']['taken_at'][:16]}, {cmp['baseline']['reason']}): "
                   f"{cmp['fixed_since_last']} fixed, {cmp['new_since_last']} new"])
    ws.append([])
    ws.append(["Problem", "Severity", "Owner", "Issues"])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
    for k, meta in CATEGORIES.items():
        ws.append([meta["label"], meta["severity"], meta["owner"], s["by_category"][k]])
    for col, w in zip("ABCD", (44, 10, 26, 8)):
        ws.column_dimensions[col].width = w

    wi = wb.create_sheet("Issues")
    wi.append(["#", "Severity", "Problem", "Owner", "Model file", "Level", "Unit", "Title", "Detail", "Element GlobalIds", "Issue id"])
    for c in wi[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
    for n, i in enumerate(issues, 1):
        wi.append([n, i["severity"], i["category_label"], i["owner"], i["model_file"], i["storey"], i["unit_key"], i["title"],
                   i["detail"], " ".join(e["global_id"] for e in i["elements"]), i["id"]])
        wi.cell(row=wi.max_row, column=2).fill = PatternFill("solid", fgColor=sev_fill[i["severity"]])
    for col, w in zip("ABCDEFGHIJK", (5, 9, 30, 22, 34, 22, 14, 48, 80, 40, 38)):
        wi.column_dimensions[col].width = w
    wi.freeze_panes = "A2"
    wi.auto_filter.ref = f"A1:K{max(wi.max_row, 1)}"

    wr = wb.create_sheet("Rooms")  # one row per room for the unbounded-room issues (the Revit to-do list)
    wr.append(["Unit", "Level", "Model file", "Room name", "Room number", "GlobalId"])
    for c in wr[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
    for i in issues:
        if i["category"] == "unbounded_room":
            for e in i["elements"]:
                wr.append([i["unit_key"], i["storey"], i["model_file"], e.get("name"), e.get("number"), e["global_id"]])
    for col, w in zip("ABCDEF", (14, 22, 34, 28, 16, 26)):
        wr.column_dimensions[col].width = w

    wh = wb.create_sheet("How to fix")
    for k, meta in CATEGORIES.items():
        wh.append([meta["label"]])
        wh.cell(row=wh.max_row, column=1).font = Font(bold=True)
        for n, step in enumerate(meta["fix"], 1):
            wh.append([f"  {n}. {step}"])
        wh.append([])
    wh.column_dimensions["A"].width = 130
    for row in wh.iter_rows():
        row[0].alignment = Alignment(wrap_text=True)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()

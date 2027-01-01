"""C2: 4D construction progress.

A construction programme (Primavera P6 / MS Project export, CSV or Excel) is imported as activities. Each activity is
linked to model elements by rule - Building (model file / file series, substring) + Level (storey name, ";" for several)
+ Category (Structure, Walls, Facade, Doors, Finishes, Roof, MEP, All, or IFC class names) - or by explicit GlobalIds.
Each element belongs to at most ONE activity: the most specific match wins (GlobalIds > level > category > building),
ties go to the earlier row; overlaps are reported. A row with GlobalIds links only those elements.

Status of an activity on a date (the same rules are in web/src/progress.ts, checked by tests):
  planned mode : complete if date >= planned finish, in_progress if date >= planned start, else not_started
  actual mode  : the date is capped at the programme's data date (actuals after it are unknown)
                 complete if actual finish <= date
                 in_progress if actual start <= date (delayed if date > planned finish)
                 not started: delayed if date > planned start, else not_started
Progress % is weighted by the number of linked elements (an activity with no elements weighs 1).
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models import Element, ModelFile, ProgrammeActivity, ProgrammeImport, SpatialStructure

CATEGORY_TYPES: Dict[str, List[str]] = {
    "substructure": ["IfcFooting", "IfcPile"],
    "structure": ["IfcColumn", "IfcBeam", "IfcSlab", "IfcFooting", "IfcPile", "IfcStair", "IfcStairFlight", "IfcRamp",
                  "IfcRampFlight"],
    "walls": ["IfcWall", "IfcWallStandardCase", "IfcWallElementedCase"],
    "facade": ["IfcCurtainWall", "IfcMember", "IfcPlate", "IfcWindow"],
    "doors": ["IfcDoor"],
    "roof": ["IfcRoof"],
    "finishes": ["IfcCovering", "IfcRailing", "IfcFurnishingElement", "IfcFurniture", "IfcBuildingElementProxy"],
    "mep": ["IfcFlowSegment", "IfcFlowFitting", "IfcFlowTerminal", "IfcFlowController", "IfcDistributionElement",
            "IfcDistributionFlowElement", "IfcEnergyConversionDevice", "IfcFlowMovingDevice", "IfcFlowStorageDevice",
            "IfcFlowTreatmentDevice", "IfcDuctSegment", "IfcDuctFitting", "IfcPipeSegment", "IfcPipeFitting",
            "IfcCableCarrierSegment", "IfcCableSegment", "IfcAirTerminal", "IfcLightFixture", "IfcSanitaryTerminal"],
}
TEMPLATE_CATEGORIES = ["Structure", "Walls", "Facade", "Doors", "Finishes", "Roof", "MEP"]
PHYSICAL_TYPES = sorted({t for ts in CATEGORY_TYPES.values() for t in ts})
STATUSES = ["complete", "in_progress", "delayed", "not_started"]
NO_LEVEL = "(no level)"

ALIASES = {
    "activity_id": ["activity_id", "id", "task_id", "activity_code", "unique_id", "wbs"],
    "name": ["activity_name", "name", "task_name", "description"],
    "planned_start": ["planned_start", "baseline_start", "bl_project_start", "bl_start", "start", "early_start"],
    "planned_finish": ["planned_finish", "baseline_finish", "bl_project_finish", "bl_finish", "finish", "early_finish"],
    "actual_start": ["actual_start"],
    "actual_finish": ["actual_finish"],
    "percent_complete": ["%_complete", "percent_complete", "activity_%_complete", "physical_%_complete",
                         "performance_%_complete", "progress"],
    "building": ["building", "model", "model_file", "zone", "block"],
    "level": ["level", "storey", "floor"],
    "category": ["category", "element_type", "trade", "ifc_type", "work_type"],
    "global_ids": ["global_ids", "globalids", "global_id", "globalid", "guids", "guid"],
}


class ProgrammeError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------ parsing

_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(v: Any) -> Tuple[Optional[date], bool]:
    """(date or None, is_actual_flag). Accepts Excel dates, ISO, dd/mm/yyyy (UAE), 15-Jan-26, P6 '15-Jan-26 08:00 A'."""
    if v is None or v == "":
        return None, False
    if isinstance(v, datetime):
        return v.date(), False
    if isinstance(v, date):
        return v, False
    s = str(v).strip()
    actual = bool(re.search(r"\s(A|\*)$", s))
    s = re.sub(r"\s(A|\*)$", "", s).strip()
    s = re.sub(r"[ T]\d{1,2}:\d{2}(:\d{2})?$", "", s).strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3])), actual
    m = re.match(r"^(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})$", s)
    if m:
        y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        return date(y, int(m[2]), int(m[1])), actual
    m = re.match(r"^(\d{1,2})[- ]([A-Za-z]{3})[A-Za-z]*[- ,]+(\d{2,4})$", s)
    if m and m[2].lower() in _MONTHS:
        y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        return date(y, _MONTHS[m[2].lower()], int(m[1])), actual
    raise ValueError(f"unreadable date {v!r}")


def _pick(row: Dict[str, Any], field: str) -> Any:
    for k in ALIASES[field]:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return None


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def categories_of(cat: str) -> Optional[set]:
    """None = all physical types. Raises for an unknown category."""
    c = _norm(cat)
    if c in ("", "all", "*"):
        return None
    out: set = set()
    for part in re.split(r"[;,]", str(cat)):
        p = part.strip()
        if not p:
            continue
        if p.lower() in CATEGORY_TYPES:
            out |= set(CATEGORY_TYPES[p.lower()])
        elif p.lower().startswith("ifc"):
            out.add("Ifc" + p[3:])
        else:
            raise ValueError(f"unknown category {p!r} (use {', '.join(TEMPLATE_CATEGORIES)}, All, or IFC class names)")
    return out


def parse_programme(rows: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Rows (normalised headers) -> (valid activities, errors [{row, activity_id, error}])."""
    out: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    seen: set = set()
    for i, r in enumerate(rows, start=2):  # row 1 = headers
        aid = str(_pick(r, "activity_id") or "").strip()
        try:
            if not aid:
                raise ValueError("no Activity ID")
            if aid in seen:
                raise ValueError("duplicate Activity ID")
            ps, ps_a = parse_date(_pick(r, "planned_start"))
            pf, pf_a = parse_date(_pick(r, "planned_finish"))
            if ps is None or pf is None:
                raise ValueError("planned start and finish are required")
            if pf < ps:
                raise ValueError("planned finish is before planned start")
            as_, _ = parse_date(_pick(r, "actual_start"))
            af, _ = parse_date(_pick(r, "actual_finish"))
            # P6 marks actual dates with " A" in Start/Finish when there are no separate actual columns
            if as_ is None and ps_a:
                as_ = ps
            if af is None and pf_a:
                af = pf
            if af is not None and as_ is None:
                raise ValueError("actual finish without actual start")
            if as_ is not None and af is not None and af < as_:
                raise ValueError("actual finish is before actual start")
            raw_pct = _pick(r, "percent_complete")
            pct = None
            if raw_pct is not None:
                pct = float(str(raw_pct).replace("%", "").strip())
                if isinstance(raw_pct, float) and 0 < pct < 1:
                    pct *= 100  # Excel percentage cell: 45 % is stored as 0.45
                if not 0 <= pct <= 100:
                    raise ValueError("% complete must be 0-100")
            cat = str(_pick(r, "category") or "").strip()
            categories_of(cat)
            gids_raw = str(_pick(r, "global_ids") or "").strip()
            gids = [g for g in re.split(r"[;,\s]+", gids_raw) if g]
            out.append({
                "seq": len(out), "activity_id": aid, "name": str(_pick(r, "name") or "").strip(),
                "building": str(_pick(r, "building") or "").strip(), "level": str(_pick(r, "level") or "").strip(),
                "category": cat, "global_ids": gids, "planned_start": ps, "planned_finish": pf,
                "actual_start": as_, "actual_finish": af, "percent_complete": pct,
            })
            seen.add(aid)
        except (ValueError, TypeError) as e:
            errors.append({"row": i, "activity_id": aid, "error": str(e)})
    return out, errors


# ------------------------------------------------------------------------------------------------ linking

def series_of(filename: str) -> str:
    """'P2001-MDL-XYZ0115-AR-0000001.ifc' -> 'P2001-MDL-XYZ0115-AR' (both files of a building share it)."""
    return re.sub(r"-\d+$", "", re.sub(r"\.ifc$", "", filename or "", flags=re.IGNORECASE))


def _latest_models(db: Session, project_id: int) -> List[ModelFile]:
    return (db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
            .order_by(ModelFile.id).all())


def _model_matches(building: str, m: ModelFile) -> bool:
    b = _norm(building)
    if not b or b in ("all", "*"):
        return True
    return b in _norm(m.filename) or b == _norm(m.name) or b == _norm(series_of(m.filename))


def _elements(db: Session, models: List[ModelFile]) -> Iterable[Tuple[int, str, str, str]]:
    if not models:
        return []
    return (db.query(Element.model_id, Element.global_id, Element.ifc_type, Element.storey)
            .filter(Element.model_id.in_([m.id for m in models]), Element.ifc_type.in_(PHYSICAL_TYPES))
            .order_by(Element.model_id, Element.id).all())


def link_elements(db: Session, project_id: int, acts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """{links: {activity_id: {model_id: [guids]}}, counts, overlaps, unknown_buildings, unlinked_activities}."""
    models = _latest_models(db, project_id)
    by_model = {m.id: m for m in models}
    rules = []
    unknown_buildings = []
    for a in acts:
        ms = {m.id for m in models if _model_matches(a["building"], m)}
        if a["building"] and not ms:
            unknown_buildings.append(a["activity_id"])
        levels = {_norm(x) for x in a["level"].split(";") if x.strip()}
        types = categories_of(a["category"])
        score = (10 if levels else 0) + (2 if types is not None and len(types) <= 2 else 1 if types is not None else 0) + \
                (1 if a["building"] else 0)
        rules.append((a, ms, levels, types, score, set(a["global_ids"])))
    explicit = {g: (a["activity_id"], 100) for a, *_r, gs in rules for g in gs}
    # index: model -> level ("" = any level) -> rules, so each element only looks at a few candidate rows
    index: Dict[int, Dict[str, List]] = defaultdict(lambda: defaultdict(list))
    for rule in rules:
        _a, ms, levels, *_x, gs = rule
        if gs:  # a row with GlobalIds links exactly those elements, never by rule
            continue
        for mid in ms:
            for lv in (levels or {""}):
                index[mid][lv].append(rule)
    best: Dict[Tuple[int, str], Tuple[str, int, int]] = {}  # (model, guid) -> (activity, score, seq)
    overlaps = 0
    for mid, gid, typ, storey in _elements(db, models):
        if gid in explicit:
            best[(mid, gid)] = (explicit[gid][0], 100, -1)
            continue
        st = _norm(storey) or NO_LEVEL  # elements without a storey only match Level "(no level)" or an empty Level
        cand = None
        n = 0
        im = index.get(mid)
        if not im:
            continue
        for a, ms, levels, types, score, _gs in im.get(st, []) + im.get("", []):
            if types is not None and typ not in types:
                continue
            n += 1
            if cand is None or score > cand[1] or (score == cand[1] and a["seq"] < cand[2]):
                cand = (a["activity_id"], score, a["seq"])
        if cand:
            best[(mid, gid)] = cand
            overlaps += n > 1
    links: Dict[str, Dict[int, List[str]]] = defaultdict(lambda: defaultdict(list))
    for (mid, gid), (aid, _s, _q) in best.items():
        links[aid][mid].append(gid)
    counts = {a["activity_id"]: sum(len(v) for v in links.get(a["activity_id"], {}).values()) for a in acts}
    return {"links": {k: dict(v) for k, v in links.items()}, "counts": counts, "overlaps": overlaps,
            "unknown_buildings": unknown_buildings, "unlinked_activities": [k for k, n in counts.items() if n == 0],
            "models": {m.id: m.filename for m in by_model.values()}}


# ------------------------------------------------------------------------------------------------ import

def import_programme(db: Session, project_id: int, file_bytes: bytes, filename: str, mode: str = "preview",
                     data_date: Optional[date] = None, user_name: str = "admin", with_links: bool = False) -> Dict[str, Any]:
    """preview: nothing is saved; with_links=True also returns every activity and its element links, so the 4D panel
    can show the programme in 3D without importing it. commit: replaces the project's programme (no row errors allowed)."""
    from app.unit_register import parse_tabular_file

    if mode not in ("preview", "commit"):
        raise ProgrammeError("mode must be preview or commit")
    try:
        rows = parse_tabular_file(file_bytes, filename)
    except Exception as e:  # noqa: BLE001 - unreadable file
        raise ProgrammeError(f"Could not read {filename}: {getattr(e, 'detail', e)}")
    if not rows:
        raise ProgrammeError("The file has no rows")
    acts, errors = parse_programme(rows)
    dd = data_date or date.today()
    link = link_elements(db, project_id, acts)
    report = {
        "filename": filename, "mode": mode, "data_date": dd.isoformat(), "rows_total": len(rows),
        "rows_valid": len(acts), "rows_error": len(errors), "errors": errors[:200],
        "linked_elements": sum(link["counts"].values()), "overlapping_elements": link["overlaps"],
        "unknown_buildings": link["unknown_buildings"], "unlinked_activities": link["unlinked_activities"],
        "preview_rows": [{**_json_act(a), "linked_count": link["counts"][a["activity_id"]]} for a in acts[:50]],
    }
    if mode == "preview":
        report["status"] = "preview"
        if with_links:
            report["activities"] = [{**_json_act({k: v for k, v in a.items() if k != "global_ids"}),
                                     "linked_count": link["counts"][a["activity_id"]]} for a in acts]
            report["links"] = link["links"]
        return report
    if errors:
        raise ProgrammeError(f"{len(errors)} row(s) have errors: fix them and import again (nothing was saved)")
    db.query(ProgrammeActivity).filter(ProgrammeActivity.project_id == project_id).delete()
    for a in acts:
        db.add(ProgrammeActivity(project_id=project_id, seq=a["seq"], activity_id=a["activity_id"], name=a["name"],
                                 building=a["building"], level=a["level"], category=a["category"],
                                 global_ids=json.dumps(a["global_ids"]), planned_start=a["planned_start"],
                                 planned_finish=a["planned_finish"], actual_start=a["actual_start"],
                                 actual_finish=a["actual_finish"], percent_complete=a["percent_complete"],
                                 linked_count=link["counts"][a["activity_id"]]))
    imp = ProgrammeImport(project_id=project_id, user_name=user_name, filename=filename,
                          file_sha256=hashlib.sha256(file_bytes).hexdigest(), data_date=dd, rows_total=len(rows),
                          rows_valid=len(acts), rows_error=0, status="committed",
                          report_json=json.dumps({k: v for k, v in report.items() if k != "preview_rows"}))
    db.add(imp)
    db.commit()
    _LINK_CACHE.clear()
    report["status"] = "committed"
    report["import_id"] = imp.id
    return report


def _json_act(a: Dict[str, Any]) -> Dict[str, Any]:
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in a.items() if k != "seq"}


def _act_dict(a: ProgrammeActivity) -> Dict[str, Any]:
    return {"activity_id": a.activity_id, "name": a.name, "building": a.building, "level": a.level,
            "category": a.category, "planned_start": a.planned_start, "planned_finish": a.planned_finish,
            "actual_start": a.actual_start, "actual_finish": a.actual_finish, "percent_complete": a.percent_complete,
            "global_ids": json.loads(a.global_ids or "[]"), "seq": a.seq, "linked_count": a.linked_count}


def load_programme(db: Session, project_id: int) -> Tuple[List[Dict[str, Any]], Optional[ProgrammeImport]]:
    acts = [_act_dict(a) for a in db.query(ProgrammeActivity).filter(ProgrammeActivity.project_id == project_id)
            .order_by(ProgrammeActivity.seq).all()]
    imp = (db.query(ProgrammeImport).filter(ProgrammeImport.project_id == project_id, ProgrammeImport.status == "committed")
           .order_by(ProgrammeImport.id.desc()).first())
    return acts, imp


_LINK_CACHE: Dict[Tuple, Dict[str, Any]] = {}


def programme_links(db: Session, project_id: int) -> Dict[str, Any]:
    acts, imp = load_programme(db, project_id)
    from app.config import settings

    key = (str(settings.data_dir), project_id, imp.id if imp else None, str(imp.imported_at) if imp else None,
           tuple((m.id, m.sha256, str(m.created_at)) for m in _latest_models(db, project_id)))
    if key not in _LINK_CACHE:
        _LINK_CACHE.clear()
        _LINK_CACHE[key] = link_elements(db, project_id, acts)
    return _LINK_CACHE[key]


# ------------------------------------------------------------------------------------------------ status

def activity_status(a: Dict[str, Any], d: date, mode: str, data_date: date) -> str:
    if mode == "planned":
        if d >= a["planned_finish"]:
            return "complete"
        if d >= a["planned_start"]:
            return "in_progress"
        return "not_started"
    d = min(d, data_date)
    if a["actual_finish"] is not None and a["actual_finish"] <= d:
        return "complete"
    if a["actual_start"] is not None and a["actual_start"] <= d:
        return "delayed" if d > a["planned_finish"] else "in_progress"
    return "delayed" if d > a["planned_start"] else "not_started"


def _linear(d: date, s: date, f: date) -> float:
    if d >= f:
        return 100.0
    if d < s:
        return 0.0
    return 100.0 * (d - s).days / max((f - s).days, 1)


def activity_progress(a: Dict[str, Any], d: date, mode: str, data_date: date) -> float:
    if mode == "planned":
        return _linear(d, a["planned_start"], a["planned_finish"])
    d = min(d, data_date)
    s, f = a["actual_start"], a["actual_finish"]
    if f is not None and f <= d:
        return 100.0
    if s is None or s > d:
        return 0.0
    if f is not None:  # finished later than d: linear between the actual dates
        return min(_linear(d, s, f), 99.9)
    now = a["percent_complete"] if a["percent_complete"] is not None else min(_linear(data_date, s, a["planned_finish"]), 99.0)
    if data_date <= s:
        return now
    return now * (d - s).days / (data_date - s).days


def status_at(db: Session, project_id: int, d: date, mode: str) -> Dict[str, Any]:
    if mode not in ("planned", "actual"):
        raise ProgrammeError("mode must be planned or actual")
    acts, imp = load_programme(db, project_id)
    if not imp:
        raise ProgrammeError("No programme imported for this project")
    dd = imp.data_date
    st = {a["activity_id"]: activity_status(a, d, mode, dd) for a in acts}
    elements = Counter()
    for a in acts:
        elements[st[a["activity_id"]]] += a["linked_count"]
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for a in acts:
        groups[a["building"] or "(all)"].append(a)

    def pct(xs: List[Dict[str, Any]], m: str) -> float:
        w = sum(max(a["linked_count"], 1) for a in xs)
        return round(sum(max(a["linked_count"], 1) * activity_progress(a, d, m, dd) for a in xs) / w, 1) if w else 0.0

    buildings = [{"building": b, "activities": len(xs), "elements": sum(a["linked_count"] for a in xs),
                  "planned_pct": pct(xs, "planned"), "actual_pct": pct(xs, "actual"),
                  "delayed": sum(1 for a in xs if activity_status(a, d, "actual", dd) == "delayed")}
                 for b, xs in sorted(groups.items())]
    return {"date": d.isoformat(), "mode": mode, "data_date": dd.isoformat(),
            "effective_date": (min(d, dd) if mode == "actual" else d).isoformat(),
            "activities": st, "activity_counts": dict(Counter(st.values())), "element_counts": dict(elements),
            "buildings": buildings, "overall": {"planned_pct": pct(acts, "planned"), "actual_pct": pct(acts, "actual")}}


def s_curve(db: Session, project_id: int, max_points: int = 200) -> Dict[str, Any]:
    acts, imp = load_programme(db, project_id)
    if not imp or not acts:
        raise ProgrammeError("No programme imported for this project")
    dd = imp.data_date
    start = min(a["planned_start"] for a in acts)
    end = max(max(a["planned_finish"] for a in acts), max((a["actual_finish"] or start) for a in acts))
    step = max(7, -(-(end - start).days // max_points))
    days = [start + timedelta(days=i) for i in range(0, (end - start).days + 1, step)]
    if days[-1] != end:
        days.append(end)
    w = sum(max(a["linked_count"], 1) for a in acts)
    pts = []
    for d in days:
        p = sum(max(a["linked_count"], 1) * activity_progress(a, d, "planned", dd) for a in acts) / w
        act = sum(max(a["linked_count"], 1) * activity_progress(a, d, "actual", dd) for a in acts) / w if d <= dd else None
        pts.append({"date": d.isoformat(), "planned_pct": round(p, 2), "actual_pct": None if act is None else round(act, 2)})
    return {"data_date": dd.isoformat(), "start": start.isoformat(), "finish": end.isoformat(), "points": pts}


# ------------------------------------------------------------------------------------------------ template

def template_rows(db: Session, project_id: int) -> List[Dict[str, Any]]:
    """One row per building (file series) x level x category that has elements, in storey elevation order."""
    models = _latest_models(db, project_id)
    elev: Dict[Tuple[int, str], float] = {}
    for mid, name, e in db.query(SpatialStructure.model_id, SpatialStructure.name, SpatialStructure.elevation).filter(
            SpatialStructure.model_id.in_([m.id for m in models] or [-1]), SpatialStructure.kind == "storey"):
        elev[(mid, name or "")] = e if e is not None else 0.0
    type_cat = {}
    for c in TEMPLATE_CATEGORIES:
        for t in CATEGORY_TYPES[c.lower()]:
            type_cat.setdefault(t, c)
    by_model = {m.id: m for m in models}
    cnt: Counter = Counter()
    lev_elev: Dict[Tuple[str, str], float] = {}
    display: Dict[Tuple[str, str], str] = {}  # storey names that differ only in case/spaces link the same: one row
    for mid, _g, typ, storey in _elements(db, models):
        ser = series_of(by_model[mid].filename)
        s = _norm(storey)
        display.setdefault((ser, s), (storey or "").strip())
        cnt[(ser, s, type_cat.get(typ, "Finishes"))] += 1
        lev_elev[(ser, s)] = min(lev_elev.get((ser, s), 1e9), elev.get((mid, storey or ""), 1e9 - 1))
    order = {c: i for i, c in enumerate(TEMPLATE_CATEGORIES)}
    rows = []
    for (ser, key, c), n in sorted(cnt.items(), key=lambda k: (k[0][0], lev_elev.get((k[0][0], k[0][1]), 0), order[k[0][2]])):
        s = display[(ser, key)]
        rows.append({"activity_id": f"A{len(rows) + 1:05d}", "name": f"{ser} {s or NO_LEVEL} {c}", "building": ser,
                     "level": s or NO_LEVEL, "category": c, "elements": n})
    return rows


def template_xlsx(db: Session, project_id: int) -> bytes:
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Programme"
    head = ["Activity ID", "Activity Name", "Building", "Level", "Category", "Planned Start", "Planned Finish",
            "Actual Start", "Actual Finish", "% Complete", "GlobalIds", "Elements (info)"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1E293B")
    for r in template_rows(db, project_id):
        ws.append([r["activity_id"], r["name"], r["building"], r["level"], r["category"], None, None, None, None, None,
                   None, r["elements"]])
    for col, wdt in zip("ABCDEFGHIJKL", (12, 48, 28, 24, 12, 14, 14, 14, 14, 11, 20, 14)):
        ws.column_dimensions[col].width = wdt
    ws.freeze_panes = "A2"
    info = wb.create_sheet("How to use")
    for line in [
        "Fill Planned Start / Planned Finish for every row (dates: 2027-03-15, 15/03/2027 or 15-Mar-27).",
        "Actual Start / Actual Finish / % Complete: fill what has happened up to the data date (import asks for it).",
        "Building matches the model file name (part of it is enough, e.g. XYZ0115). Empty = all buildings.",
        "Level = storey name exactly as in the model (several: separate with ;). Empty = all levels. (no level) = elements without a storey.",
        f"Category: {', '.join(TEMPLATE_CATEGORIES)}, All, or IFC class names (IfcWall;IfcSlab).",
        "GlobalIds (optional) links exact elements and wins over the rules.",
        "Each element belongs to one activity: the most specific row wins. Delete rows you do not need.",
        "Primavera P6 / MS Project exports work too: Activity ID, Start, Finish, Actual Start, Actual Finish, % Complete.",
    ]:
        info.append([line])
    info.column_dimensions["A"].width = 120
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

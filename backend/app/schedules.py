"""Revit-style schedules (Project ▾ → 📋 Schedules), 2026-11-10.

Like Revit's Schedule Properties: choose a category, pick and order fields from every parameter its elements carry,
filter, sort and group (itemize every instance, or one row per group with Count and totals), then view, highlight
in 3D, export to Excel, and save the definition for the project.

Category = the Revit "Category" parameter (property set "Other") when elements have it, else the IFC class.
Fields: built-in ones (Count, Family and Type, Family, Type, Level, Building, Model, IFC class, Name, GlobalId,
Area, Volume, Length) and every property (pset · name). Area/Volume/Length are the BOQ quantities (app.cost), so a
schedule and the BOQ always agree. Price and cost fields are hidden from viewers (same rules as the property panel).
"""
from __future__ import annotations

import io
import re
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.disciplines import discipline_of
from app.auth import is_field_allowed_for_role
from app.cost import element_quantities
from app.models import Element, ModelFile, Project, PropertyRecord

SEP = "\u001f"
MAX_ROWS = 1_000_000          # Excel limit, a little under
PREVIEW_ROWS = 2000           # rows sent to the screen; the Excel file has them all
FIELD_SAMPLE = 3000           # elements sampled to list a category's available parameters
_MONEY = re.compile(r"price|cost|value_aed|sale|revenue|profit", re.I)
_SKIP_CLASSES = ("IfcRel", "IfcProperty", "IfcElementQuantity", "IfcOpeningElement", "IfcBuildingStorey", "IfcBuilding",
                 "IfcSite", "IfcProject", "IfcAnnotation", "IfcGrid")

BUILTIN = [  # (id, label, numeric)
    ("b:count", "Count", True), ("b:family_type", "Family and Type", False), ("b:family", "Family", False),
    ("b:type", "Type", False), ("b:level", "Level", False), ("b:building", "Building", False), ("b:model", "Model", False),
    ("b:discipline", "Discipline", False),
    ("b:ifc_class", "IFC class", False), ("b:name", "Name", False), ("b:guid", "GlobalId", False),
    ("q:area", "Area (m²)", True), ("q:volume", "Volume (m³)", True), ("q:length", "Length (m)", True),
]
BUILTIN_IDS = {b[0] for b in BUILTIN}
OPS = ("equals", "not_equals", "contains", "not_contains", "begins_with", "gt", "gte", "lt", "lte", "has_value", "has_no_value")
_ID_TAIL = re.compile(r":\d+$")


class ScheduleError(ValueError):
    pass


def visible_field(role: Optional[str], pset: str, name: str) -> bool:
    if role is None or role in ("admin", "editor"):
        return True
    return is_field_allowed_for_role(role, pset, name) and not _MONEY.search(name or "") and not _MONEY.search(pset or "")


# Short-lived cache of the element lists and parameter values, keyed by the exact model versions (a new upload changes the
# key), so a board with several charts or a re-run schedule does not read the same rows again. Small and in-process.
_CACHE: Dict[Tuple, Any] = {}
_CACHE_MAX = 24


def _signature(db: Session, project_id: int) -> Tuple:
    return tuple((m.id, m.sha256, str(m.created_at)) for m in db.query(ModelFile).filter(
        ModelFile.project_id == project_id, ModelFile.is_latest.is_(True)).order_by(ModelFile.id))


def _cached(key: Tuple, build):
    from app.config import settings
    key = (str(settings.database_url),) + key
    if key in _CACHE:
        return _CACHE[key]
    val = build()
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = val
    return val


def clear_cache() -> None:
    _CACHE.clear()


def _latest(db: Session, project_id: int) -> Dict[int, str]:
    return {m.id: m.name for m in db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))}


def categories(db: Session, project_id: int) -> List[Dict[str, Any]]:
    mids = list(_latest(db, project_id))
    if not mids:
        return []
    rvt = Counter()
    with_cat = set()
    for mid, gid, v in (db.query(PropertyRecord.model_id, PropertyRecord.global_id, PropertyRecord.value_text)
                        .filter(PropertyRecord.model_id.in_(mids), PropertyRecord.pset == "Other", PropertyRecord.name == "Category")):
        if v:
            rvt[str(v)] += 1
            with_cat.add((mid, gid))
    ifc = Counter()
    for mid, gid, t in db.query(Element.model_id, Element.global_id, Element.ifc_type).filter(Element.model_id.in_(mids)).yield_per(20000):
        if (mid, gid) in with_cat or t.startswith(_SKIP_CLASSES) or t.endswith(("Type", "Properties", "Style")):
            continue
        ifc[t] += 1
    out = [{"key": f"rvt:{k}", "label": k, "source": "Revit category", "count": n} for k, n in sorted(rvt.items())]
    out += [{"key": f"ifc:{k}", "label": k, "source": "IFC class (no Revit category)", "count": n} for k, n in sorted(ifc.items())]
    return out


def _elements(db: Session, project_id: int, category: str) -> List[Tuple[int, str, str, str, str, str]]:
    """(model_id, global_id, ifc_type, name, storey, building) of the category's elements in the latest models."""
    return _cached(("els", project_id, _signature(db, project_id), category), lambda: _elements_uncached(db, project_id, category))


def _elements_uncached(db: Session, project_id: int, category: str) -> List[Tuple[int, str, str, str, str, str]]:
    mids = list(_latest(db, project_id))
    if not mids:
        return []
    kind, _, val = category.partition(":")
    base = db.query(Element.model_id, Element.global_id, Element.ifc_type, Element.name, Element.storey, Element.building).filter(
        Element.model_id.in_(mids))
    if kind == "rvt":
        keys = {(m, g) for m, g in db.query(PropertyRecord.model_id, PropertyRecord.global_id).filter(
            PropertyRecord.model_id.in_(mids), PropertyRecord.pset == "Other", PropertyRecord.name == "Category",
            PropertyRecord.value_text == val)}
        return [tuple(r) for r in base.yield_per(20000) if (r[0], r[1]) in keys]
    if kind == "ifc":
        return [tuple(r) for r in base.filter(Element.ifc_type == val).yield_per(20000)]
    raise ScheduleError("Unknown category")


def fields(db: Session, project_id: int, category: str, role: Optional[str]) -> List[Dict[str, Any]]:
    els = _elements(db, project_id, category)
    out = [{"id": i, "label": lbl, "group": "Built-in", "numeric": n, "count": len(els)} for i, lbl, n in BUILTIN]
    if not els:
        return out
    step = max(1, len(els) // FIELD_SAMPLE)
    sample = els[::step][:FIELD_SAMPLE]
    by_model: Dict[int, set] = defaultdict(set)
    for mid, gid, *_ in sample:
        by_model[mid].add(gid)
    seen: Dict[Tuple[str, str], List[int]] = defaultdict(lambda: [0, 0])  # (pset, name) -> [elements, numeric values]
    for mid, gids in by_model.items():
        gl = list(gids)
        for i in range(0, len(gl), 900):
            for ps, n, vn in (db.query(PropertyRecord.pset, PropertyRecord.name, PropertyRecord.value_num)
                              .filter(PropertyRecord.model_id == mid, PropertyRecord.global_id.in_(gl[i:i + 900]))):
                s = seen[(ps, n)]
                s[0] += 1
                if vn is not None:
                    s[1] += 1
    scale = len(els) / max(1, len(sample))
    for (ps, n), (cnt, nums) in sorted(seen.items(), key=lambda kv: (kv[0][0].lower(), kv[0][1].lower())):
        if not visible_field(role, ps, n):
            continue
        out.append({"id": f"p:{ps}{SEP}{n}", "label": n, "group": ps, "numeric": nums >= cnt * 0.9 and nums > 0,
                    "count": int(round(cnt * scale))})
    return out


def _family_type(ft: Optional[str], name: str) -> Tuple[str, str, str]:
    ft = (ft or "").strip()
    if not ft:
        stem = _ID_TAIL.sub("", name or "")
        if ":" in stem:
            fam, _, typ = stem.partition(":")
            return f"{fam.strip()}: {typ.strip()}", fam.strip(), typ.strip()
        return "", "", ""
    fam, _, typ = ft.partition(":")
    return ft, fam.strip(), typ.strip()


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _match(v: Any, op: str, target: str) -> bool:
    if op == "has_value":
        return v not in (None, "")
    if op == "has_no_value":
        return v in (None, "")
    if op in ("gt", "gte", "lt", "lte"):
        a, b = _num(v), _num(target)
        if a is None or b is None:
            return False
        return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
    s, t = ("" if v is None else str(v)).lower(), (target or "").lower()
    if isinstance(v, (int, float)) and not isinstance(v, bool) and _num(target) is not None and op in ("equals", "not_equals"):
        eq = abs(float(v) - float(_num(target))) < 1e-9
        return eq if op == "equals" else not eq
    return {"equals": s == t, "not_equals": s != t, "contains": t in s, "not_contains": t not in s, "begins_with": s.startswith(t)}[op]


def _load_props(db: Session, els, keys, want_props, names) -> Dict[Tuple[int, str], Dict[Tuple[str, str], Any]]:
    props: Dict[Tuple[int, str], Dict[Tuple[str, str], Any]] = defaultdict(dict)
    for mid in {e[0] for e in els}:
        for gid, ps, n, vt, vn in (db.query(PropertyRecord.global_id, PropertyRecord.pset, PropertyRecord.name,
                                            PropertyRecord.value_text, PropertyRecord.value_num)
                                   .filter(PropertyRecord.model_id == mid, PropertyRecord.name.in_(names)).yield_per(20000)):
            if (ps, n) in want_props and (mid, gid) in keys:
                props[(mid, gid)][(ps, n)] = vn if vn is not None else vt
    return props


def run(db: Session, project_id: int, spec: Dict[str, Any], role: Optional[str], keep_items: bool = False) -> Dict[str, Any]:
    """Build the schedule. spec = {category, fields:[id], filters:[{field, op, value}], sort:[{field, desc}],
    itemize: bool, headers: bool, totals: bool}."""
    category = str(spec.get("category") or "")
    fids = [str(f) for f in (spec.get("fields") or [])][:40]
    if not category or not fids:
        raise ScheduleError("Choose a category and at least one field")
    filters = [f for f in (spec.get("filters") or [])][:8]  # the screen offers 4; boards add their rule conditions
    sort = [s for s in (spec.get("sort") or []) if s.get("field")][:3]
    itemize = bool(spec.get("itemize", True))
    for f in filters:
        if f.get("op") not in OPS:
            raise ScheduleError(f"Unknown filter condition: {f.get('op')}")
    wanted = set(fids) | {f["field"] for f in filters} | {s["field"] for s in sort}
    for fid in wanted:
        if not (fid in BUILTIN_IDS or fid.startswith("p:")):
            raise ScheduleError(f"Unknown field: {fid}")
        if fid.startswith("p:"):
            ps, _, n = fid[2:].partition(SEP)
            if not visible_field(role, ps, n):
                raise ScheduleError("A field in this schedule is not available to your role")
    mnames = _latest(db, project_id)
    mdisc = {mid_: discipline_of(fn) for mid_, fn in db.query(ModelFile.id, ModelFile.filename).filter(
        ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))}
    els = _elements(db, project_id, category)
    keys = {(e[0], e[1]) for e in els}
    # properties needed: requested ones + Family and Type
    want_props = {tuple(fid[2:].split(SEP, 1)) for fid in wanted if fid.startswith("p:")} | {("Other", "Family and Type")}
    names = {n for _p, n in want_props}
    props = _cached(("props", project_id, _signature(db, project_id), category, frozenset(want_props)),
                    lambda: _load_props(db, els, keys, want_props, names))
    qty = {}
    if wanted & {"q:area", "q:volume", "q:length"}:
        qty = {(e["model_id"], e["global_id"]): e for e in element_quantities(db, project_id)}

    def value(e, fid):
        mid, gid, typ, name, storey, bld = e
        p = props.get((mid, gid), {})
        if fid.startswith("p:"):
            return p.get(tuple(fid[2:].split(SEP, 1)))
        if fid == "b:count":
            return 1
        if fid in ("b:family_type", "b:family", "b:type"):
            ft = _family_type(p.get(("Other", "Family and Type")), name or "")
            return {"b:family_type": ft[0], "b:family": ft[1], "b:type": ft[2]}[fid] or None
        if fid.startswith("q:"):
            q = qty.get((mid, gid))
            return round(q[fid[2:]], 4) if q and q.get(fid[2:]) is not None else None
        if fid == "b:discipline":
            return mdisc.get(mid, "Other")
        return {"b:level": storey, "b:building": bld, "b:model": mnames.get(mid, ""), "b:ifc_class": typ, "b:name": name,
                "b:guid": gid}[fid]

    rows = []
    for e in els:
        vals = {fid: value(e, fid) for fid in wanted}
        if all(_match(vals[f["field"]], f["op"], str(f.get("value") or "")) for f in filters):
            rows.append((e, vals))
    numeric = {}
    for fid in fids:
        if fid in ("b:count", "q:area", "q:volume", "q:length"):
            numeric[fid] = True
        elif fid.startswith("p:"):
            vs = [r[1][fid] for r in rows[:500] if r[1][fid] not in (None, "")]
            numeric[fid] = bool(vs) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vs)
        else:
            numeric[fid] = False

    def one_key(v):
        n = _num(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        return (v in (None, ""), n if n is not None else 0.0, "" if v is None else str(v).lower())

    for srt in reversed(sort):  # stable sorts, last key first: each key keeps its own direction
        rows.sort(key=lambda r, f=srt["field"]: one_key(r[1][f]), reverse=bool(srt.get("desc")))
    label = {b[0]: b[1] for b in BUILTIN}
    cols = []
    for fid in fids:
        if fid.startswith("p:"):
            ps, _, n = fid[2:].partition(SEP)
            cols.append({"id": fid, "label": n, "group": ps, "numeric": numeric[fid]})
        else:
            cols.append({"id": fid, "label": label[fid], "group": "", "numeric": numeric[fid]})

    out_rows: List[Dict[str, Any]] = []
    if itemize:
        for e, vals in rows:
            out_rows.append({"cells": [vals[f] for f in fids], "count": 1, "items": [[e[0], e[1]]] if keep_items else None,
                             "group": [vals[s["field"]] for s in sort][:1]})
    else:
        gkeys = [s["field"] for s in sort] or [f for f in fids if not numeric[f]]
        groups: Dict[Tuple, List] = {}
        for e, vals in rows:
            groups.setdefault(tuple(str(vals[k]) if vals[k] is not None else "" for k in gkeys), []).append((e, vals))
        for _k, members in groups.items():
            cells = []
            for f in fids:
                if f == "b:count":
                    cells.append(len(members))
                elif numeric[f]:
                    vs = [m[1][f] for m in members if isinstance(m[1][f], (int, float))]
                    cells.append(round(sum(vs), 4) if vs else None)
                else:
                    vs = {m[1][f] for m in members}
                    cells.append(next(iter(vs)) if len(vs) == 1 else "<varies>")
            out_rows.append({"cells": cells, "count": len(members), "items": [[m[0][0], m[0][1]] for m in members] if keep_items else None,
                             "group": [members[0][1][s["field"]] for s in sort][:1]})
    totals = []
    for i, f in enumerate(fids):
        if f == "b:count":
            totals.append(len(rows))
        elif numeric[f]:
            vs = [r["cells"][i] for r in out_rows if isinstance(r["cells"][i], (int, float))]
            totals.append(round(sum(vs), 4) if vs else None)
        else:
            totals.append(None)
    return {"columns": cols, "rows": out_rows, "elements": len(rows), "row_count": len(out_rows), "totals": totals,
            "itemize": itemize, "headers": bool(spec.get("headers")) and bool(sort), "sort": sort,
            "category": category}


def row_items(db: Session, project_id: int, spec: Dict[str, Any], role: Optional[str], row: int) -> Dict[str, List[str]]:
    res = run(db, project_id, spec, role, keep_items=True)
    if not 0 <= row < len(res["rows"]):
        raise ScheduleError("No such row")
    models: Dict[str, List[str]] = {}
    for mid, gid in res["rows"][row]["items"]:
        models.setdefault(str(mid), []).append(gid)
    return models


def xlsx(db: Session, project_id: int, spec: Dict[str, Any], role: Optional[str], name: str) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    res = run(db, project_id, spec, role)
    project = db.get(Project, project_id)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\[\]:*?/\\]", "_", name or "Schedule")[:31] or "Schedule"
    cols = res["columns"]
    ncol = len(cols)
    ws.cell(row=1, column=1, value=f"<{name or 'Schedule'}>").font = Font(bold=True, size=13, color="B91C1C")
    ws.cell(row=2, column=1, value=f"{project.name if project else ''} · {res['category'].split(':', 1)[1]} · "
                                   f"{res['elements']:,} elements · {datetime.utcnow():%Y-%m-%d %H:%M} UTC · Masterplan Twin").font = Font(size=9, color="64748B")
    head = PatternFill("solid", fgColor="E2E8F0")
    for j, c in enumerate(cols, 1):
        cell = ws.cell(row=4, column=j, value=c["label"])
        cell.font, cell.fill, cell.alignment = Font(bold=True), head, Alignment(horizontal="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(j)].width = max(10, min(48, len(c["label"]) + 6))
    r = 4
    prev = object()
    for row in res["rows"][:MAX_ROWS]:
        if res["headers"] and row["group"] and row["group"][0] != prev:
            prev = row["group"][0]
            r += 1
            ws.cell(row=r, column=1, value="" if prev is None else str(prev)).font = Font(bold=True)
        r += 1
        for j, v in enumerate(row["cells"], 1):
            cell = ws.cell(row=r, column=j, value=v)
            if cols[j - 1]["numeric"] and isinstance(v, (int, float)):
                cell.number_format = "#,##0" if cols[j - 1]["id"] == "b:count" else "#,##0.00"
    if spec.get("totals", True) and any(t is not None for t in res["totals"]):
        r += 1
        for j, t in enumerate(res["totals"], 1):
            cell = ws.cell(row=r, column=j, value=("Grand total" if j == 1 and t is None else t))
            cell.font = Font(bold=True)
            if isinstance(t, (int, float)):
                cell.number_format = "#,##0" if cols[j - 1]["id"] == "b:count" else "#,##0.00"
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:{get_column_letter(ncol)}{max(r, 4)}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

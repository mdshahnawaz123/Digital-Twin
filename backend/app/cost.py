"""C3: 5D cost and cash flow.

Quantities per element come from the model's own quantity properties (Revit "Dimensions.*", IFC Qto_*BaseQuantities);
an element with no quantity at all gets them from its IFC geometry (ifcopenshell: volume, footprint/side area, length),
cached per file. An element that misses only the quantity its rate line needs is counted as "missing quantity".
A rate sheet (Excel/CSV) prices elements: each element takes the MOST SPECIFIC matching line (type filter > level >
category > building, ties: the earlier row), cost = quantity(measure) × rate. With the C2 programme, each element's cost
is spread over its activity's planned dates (planned cost per month) and earned by the activity's progress (earned value).
Cost is confidential like prices: only roles that may see prices get it (never viewers).
"""
from __future__ import annotations

import io
import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models import CostRate, Element, ModelFile, PropertyRecord
from app.programme import CATEGORY_TYPES, PHYSICAL_TYPES, TEMPLATE_CATEGORIES, _norm, categories_of, series_of

MEASURES = ("count", "area", "volume", "length")
UNITS = {"count": "nr", "area": "m²", "volume": "m³", "length": "m"}
QTY_FIELDS = {
    "area": [("Dimensions", "Area"), ("Qto_WallBaseQuantities", "NetSideArea"), ("Qto_SlabBaseQuantities", "NetArea"),
             ("Qto_RoofBaseQuantities", "NetArea"), ("Qto_CoveringBaseQuantities", "NetArea"),
             ("Qto_PlateBaseQuantities", "NetArea"), ("Qto_CurtainWallQuantities", "NetSideArea"),
             ("Qto_CurtainWallQuantities", "GrossSideArea"), ("Qto_DoorBaseQuantities", "Area"), ("Qto_WindowBaseQuantities", "Area"),
             ("BaseQuantities", "NetArea"), ("Qto_SlabBaseQuantities", "GrossArea"), ("Qto_RoofBaseQuantities", "GrossArea"),
             ("Qto_CoveringBaseQuantities", "GrossArea"), ("Qto_PlateBaseQuantities", "GrossArea"),
             ("Qto_WallBaseQuantities", "GrossSideArea"), ("BaseQuantities", "GrossArea")],
    "volume": [("Dimensions", "Volume"), ("Qto_WallBaseQuantities", "NetVolume"), ("Qto_SlabBaseQuantities", "NetVolume"),
               ("Qto_ColumnBaseQuantities", "NetVolume"), ("Qto_BeamBaseQuantities", "NetVolume"),
               ("Qto_PlateBaseQuantities", "NetVolume"), ("Qto_MemberBaseQuantities", "NetVolume"),
               ("Qto_WindowBaseQuantities", "NetVolume"), ("BaseQuantities", "NetVolume"),
               ("Qto_SlabBaseQuantities", "GrossVolume"), ("Qto_WallBaseQuantities", "GrossVolume"),
               ("Qto_ColumnBaseQuantities", "GrossVolume"), ("Qto_BeamBaseQuantities", "GrossVolume"),
               ("Qto_PlateBaseQuantities", "GrossVolume"), ("Qto_MemberBaseQuantities", "GrossVolume"),
               ("BaseQuantities", "GrossVolume")],
    "length": [("Dimensions", "Length"), ("Qto_WallBaseQuantities", "Length"), ("Qto_BeamBaseQuantities", "Length"),
               ("Qto_ColumnBaseQuantities", "Length"), ("Qto_MemberBaseQuantities", "Length"), ("BaseQuantities", "Length")],
}
# The measure an element is usually priced by (BOQ main quantity). An element that has some quantities in the model but
# not this one is measured from its geometry for this measure only (up to MAIN_REMEASURE_MAX per model, so a huge model
# without base quantities does not take minutes); beyond the cap it stays "missing quantity".
MAIN_MEASURE = {**{t: "area" for t in ("IfcSlab", "IfcRoof", "IfcCovering", "IfcWall", "IfcWallStandardCase", "IfcWallElementedCase",
                                       "IfcCurtainWall", "IfcPlate")},
                **{t: "volume" for t in ("IfcColumn", "IfcBeam", "IfcFooting")},
                **{t: "length" for t in ("IfcMember", "IfcRailing", "IfcPipeSegment", "IfcDuctSegment", "IfcCableCarrierSegment",
                                         "IfcCableSegment", "IfcFlowSegment", "IfcPile")}}
MAIN_REMEASURE_MAX = 5000
DEFAULT_MEASURE = {"Structure": "volume", "Walls": "area", "Facade": "area", "Doors": "count", "Finishes": "area",
                   "Roof": "area", "MEP": "count"}
ALIASES = {
    "code": ["code", "item", "item_code", "rate_code", "boq_code"],
    "description": ["description", "item_description", "name"],
    "category": ["category", "element_type", "ifc_type", "trade"],
    "type_filter": ["type_filter", "type", "type_contains", "family_type"],
    "building": ["building", "model", "zone"],
    "level": ["level", "storey", "floor"],
    "measure": ["measure", "unit_of_measure", "uom", "unit"],
    "rate": ["rate", "unit_rate", "rate_aed", "price"],
    "currency": ["currency"],
}


class CostError(ValueError):
    pass


# ------------------------------------------------------------------ quantities

def _latest_models(db: Session, project_id: int) -> List[ModelFile]:
    return (db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
            .order_by(ModelFile.id).all())


def _cache_dir() -> Path:
    from app.config import settings

    d = settings.data_dir / "cache" / "cost"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _geometry_quantities(m: ModelFile, guids: set) -> Dict[str, Dict[str, float]]:
    """Fallback quantities from the IFC geometry for elements without quantity properties (cached per file)."""
    from app.unit_rules import resolve_ifc_path

    cache = _cache_dir() / f"q1_{m.sha256 or m.id}.json"
    data: Dict[str, Dict[str, float]] = {}
    if cache.exists():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    need = [g for g in guids if g not in data]
    if not need:
        return data
    path = resolve_ifc_path(m)
    if path is None:
        return data
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.shape as shp

    f = ifcopenshell.open(str(path))
    st = ifcopenshell.geom.settings()
    st.set(st.USE_WORLD_COORDS, True)
    for g in need:
        try:
            el = f.by_guid(g)
            sh = ifcopenshell.geom.create_shape(st, el)
            geo = sh.geometry
            vol = float(shp.get_volume(geo))
            if el.is_a() in ("IfcSlab", "IfcRoof", "IfcCovering", "IfcFooting"):
                area = float(shp.get_footprint_area(geo))
            else:
                area = float(shp.get_max_side_area(geo))
            v = shp.get_vertices(geo)
            xs, ys = v[:, 0], v[:, 1]
            length = float(max(xs.max() - xs.min(), ys.max() - ys.min()))
            data[g] = {"area": round(abs(area), 4), "volume": round(abs(vol), 5), "length": round(length, 4)}
        except Exception:  # noqa: BLE001 - no body geometry: no quantity (reported as missing)
            data[g] = {}
    cache.write_text(json.dumps(data), encoding="utf-8")
    return data


_QCACHE: Dict[Tuple, List[Dict[str, Any]]] = {}


def element_quantities(db: Session, project_id: int, models: Optional[List[ModelFile]] = None) -> List[Dict[str, Any]]:
    """[{model_id, global_id, ifc_type, name, storey, series, count, area, volume, length, source}] for physical elements
    of the latest models (or of the given models, e.g. an older version for "quantity changes")."""
    models = models if models is not None else _latest_models(db, project_id)
    from app.config import settings

    # the data folder and upload time make the key unique even when two files share a (fake / missing) hash
    key = (str(settings.data_dir), project_id, tuple((m.id, m.sha256, str(m.created_at)) for m in models))
    if key in _QCACHE:
        return _QCACHE[key]
    by_id = {m.id: m for m in models}
    els = (db.query(Element.model_id, Element.global_id, Element.ifc_type, Element.name, Element.storey)
           .filter(Element.model_id.in_(list(by_id) or [-1]), Element.ifc_type.in_(PHYSICAL_TYPES))
           .order_by(Element.model_id, Element.id).all())
    want = {(ps, n) for fields in QTY_FIELDS.values() for ps, n in fields}
    props: Dict[Tuple[int, str], Dict[Tuple[str, str], float]] = defaultdict(dict)
    if els:
        q = (db.query(PropertyRecord.model_id, PropertyRecord.global_id, PropertyRecord.pset, PropertyRecord.name,
                      PropertyRecord.value_num)
             .filter(PropertyRecord.model_id.in_(list(by_id)), PropertyRecord.name.in_({n for _p, n in want}),
                     PropertyRecord.value_num.isnot(None)))
        for mid, gid, ps, n, v in q:
            if (ps, n) in want:
                props[(mid, gid)][(ps, n)] = float(v)
    # Length unit per model and field: Revit writes "Dimensions.Length" in the project's length unit (a large project: mm) while
    # areas and volumes are m² / m³, and the unit is not stored with the value. A median length above 100 means mm.
    lens: Dict[Tuple[int, Tuple[str, str]], List[float]] = defaultdict(list)
    for (mid, _g), pv in props.items():
        for f in QTY_FIELDS["length"]:
            if f in pv:
                lens[(mid, f)].append(pv[f])
    scale = {k: (0.001 if sorted(v)[len(v) // 2] > 100 else 1.0) for k, v in lens.items() if v}
    for (mid, _g), pv in props.items():
        for f in QTY_FIELDS["length"]:
            if f in pv and scale.get((mid, f), 1.0) != 1.0:
                pv[f] = pv[f] * scale[(mid, f)]
    out: List[Dict[str, Any]] = []
    missing: Dict[int, set] = defaultdict(set)
    partial: Dict[int, set] = defaultdict(set)
    for mid, gid, typ, name, storey in els:
        p = props.get((mid, gid), {})
        row = {"model_id": mid, "global_id": gid, "ifc_type": typ, "name": name or "", "storey": storey or "",
               "series": series_of(by_id[mid].filename), "count": 1.0, "source": "model"}
        for meas, fields in QTY_FIELDS.items():
            row[meas] = next((p[f] for f in fields if f in p), None)
        # geometry fallback only for elements with NO quantity in the model (exports without quantities). Revit
        # elements that miss one quantity (a slab has no length) are not re-measured: reading the IFC for tens of
        # thousands of them would take minutes; the cost report counts them as "missing quantity" instead.
        if row["area"] is None and row["volume"] is None and row["length"] is None:
            missing[mid].add(gid)
        elif MAIN_MEASURE.get(typ) and row[MAIN_MEASURE[typ]] is None:
            partial[mid].add(gid)
        out.append(row)
    for mid, gids in partial.items():  # some quantities, but not the main one: measure only that (capped)
        if len(gids) <= MAIN_REMEASURE_MAX:
            missing[mid] |= gids
    for mid, gids in missing.items():
        geo = _geometry_quantities(by_id[mid], gids)
        for row in out:
            if row["model_id"] == mid and row["global_id"] in gids:
                g = geo.get(row["global_id"], {})
                used = False
                for meas in ("area", "volume", "length"):
                    if row[meas] is None and g.get(meas) is not None:
                        row[meas] = g[meas]
                        used = True
                if used:
                    row["source"] = "geometry" if not props.get((mid, row["global_id"])) else "model+geometry"
    _QCACHE.clear()
    _QCACHE[key] = out
    return out


# ------------------------------------------------------------------ rate sheet

def _pick(row: Dict[str, Any], field: str) -> Any:
    for k in ALIASES[field]:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return None


def parse_rates(rows: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    out, errors, seen = [], [], set()
    for i, r in enumerate(rows, start=2):
        code = str(_pick(r, "code") or "").strip()
        try:
            if not code:
                raise ValueError("no Code")
            if code in seen:
                raise ValueError("duplicate Code")
            meas = str(_pick(r, "measure") or "").strip().lower()
            meas = {"nr": "count", "no": "count", "each": "count", "m2": "area", "m²": "area", "sqm": "area",
                    "m3": "volume", "m³": "volume", "cum": "volume", "m": "length", "lm": "length"}.get(meas, meas)
            if meas not in MEASURES:
                raise ValueError("Measure must be count, area, volume or length (nr, m², m³, m)")
            raw = _pick(r, "rate")
            if raw is None:
                raise ValueError("no Rate")
            rate = float(str(raw).replace(",", "").replace("AED", "").strip())
            if rate < 0:
                raise ValueError("Rate must be ≥ 0")
            cat = str(_pick(r, "category") or "").strip()
            categories_of(cat)
            out.append({"seq": len(out), "code": code, "description": str(_pick(r, "description") or "").strip(),
                        "category": cat, "type_filter": str(_pick(r, "type_filter") or "").strip(),
                        "building": str(_pick(r, "building") or "").strip(), "level": str(_pick(r, "level") or "").strip(),
                        "measure": meas, "rate": rate, "currency": str(_pick(r, "currency") or "AED").strip() or "AED"})
            seen.add(code)
        except (ValueError, TypeError) as e:
            errors.append({"row": i, "code": code, "error": str(e)})
    return out, errors


def _score(r: Dict[str, Any], types: Optional[set]) -> int:
    return (20 if r["type_filter"] else 0) + (10 if r["level"] else 0) + \
        (2 if types is not None and len(types) <= 2 else 1 if types is not None else 0) + (1 if r["building"] else 0)


def price_elements(rates: List[Dict[str, Any]], qty: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Assign each element to its most specific rate line; cost = quantity × rate."""
    prepared = []
    for r in rates:
        types = categories_of(r["category"])
        prepared.append((r, types, _norm(r["building"]), {_norm(x) for x in r["level"].split(";") if x.strip()},
                         _norm(r["type_filter"]), _score(r, types)))
    lines: Dict[str, Dict[str, Any]] = {r["code"]: {"code": r["code"], "description": r["description"], "measure": r["measure"],
                                                     "unit": UNITS[r["measure"]], "rate": r["rate"], "currency": r["currency"],
                                                     "elements": 0, "quantity": 0.0, "cost": 0.0, "missing_quantity": 0}
                                         for r in rates}
    priced: List[Dict[str, Any]] = []
    unpriced = 0
    for e in qty:
        best = None
        st, nm = _norm(e["storey"]), _norm(e["name"])
        for r, types, b, levels, tf, score in prepared:
            if types is not None and e["ifc_type"] not in types:
                continue
            if b and b not in _norm(e["series"]):
                continue
            if levels and st not in levels:
                continue
            if tf and tf not in nm:
                continue
            if best is None or score > best[1] or (score == best[1] and r["seq"] < best[0]["seq"]):
                best = (r, score)
        if best is None:
            unpriced += 1
            continue
        r = best[0]
        q = e.get(r["measure"])
        ln = lines[r["code"]]
        ln["elements"] += 1
        if q is None:
            ln["missing_quantity"] += 1
            continue
        c = q * r["rate"]
        ln["quantity"] += q
        ln["cost"] += c
        priced.append({**e, "code": r["code"], "quantity": q, "cost": c})
    for ln in lines.values():
        ln["quantity"] = round(ln["quantity"], 3)
        ln["cost"] = round(ln["cost"], 2)
    return {"lines": list(lines.values()), "priced": priced, "unpriced_elements": unpriced,
            "missing_quantity": sum(ln["missing_quantity"] for ln in lines.values())}


def import_rates(db: Session, project_id: int, file_bytes: bytes, filename: str, mode: str = "preview",
                 user_name: str = "admin") -> Dict[str, Any]:
    from app.unit_register import parse_tabular_file

    if mode not in ("preview", "commit"):
        raise CostError("mode must be preview or commit")
    try:
        rows = parse_tabular_file(file_bytes, filename)
    except Exception as e:  # noqa: BLE001
        raise CostError(f"Could not read {filename}: {getattr(e, 'detail', e)}")
    if not rows:
        raise CostError("The file has no rows")
    rates, errors = parse_rates(rows)
    res = price_elements(rates, element_quantities(db, project_id))
    report = {"mode": mode, "filename": filename, "rows_total": len(rows), "rows_valid": len(rates), "rows_error": len(errors),
              "errors": errors[:200], "total_cost": round(sum(ln["cost"] for ln in res["lines"]), 2),
              "unpriced_elements": res["unpriced_elements"], "missing_quantity": res["missing_quantity"],
              "lines": res["lines"][:100]}
    if mode == "preview":
        report["status"] = "preview"
        return report
    if errors:
        raise CostError(f"{len(errors)} row(s) have errors: fix them and import again (nothing was saved)")
    db.query(CostRate).filter(CostRate.project_id == project_id).delete()
    for r in rates:
        db.add(CostRate(project_id=project_id, imported_by=user_name, filename=filename, **r))
    db.commit()
    report["status"] = "committed"
    return report


def load_rates(db: Session, project_id: int) -> List[Dict[str, Any]]:
    return [{"seq": r.seq, "code": r.code, "description": r.description, "category": r.category,
             "type_filter": r.type_filter, "building": r.building, "level": r.level, "measure": r.measure,
             "rate": r.rate, "currency": r.currency}
            for r in db.query(CostRate).filter(CostRate.project_id == project_id).order_by(CostRate.seq)]


# ------------------------------------------------------------------ results

def cost_summary(db: Session, project_id: int) -> Dict[str, Any]:
    rates = load_rates(db, project_id)
    if not rates:
        raise CostError("No rate sheet imported for this project")
    qty = element_quantities(db, project_id)
    res = price_elements(rates, qty)
    by_b: Dict[str, float] = defaultdict(float)
    by_bl: Dict[Tuple[str, str], float] = defaultdict(float)
    by_cat: Dict[str, float] = defaultdict(float)
    type_cat = {t: c for c in TEMPLATE_CATEGORIES for t in CATEGORY_TYPES[c.lower()]}
    for p in res["priced"]:
        by_b[p["series"]] += p["cost"]
        by_bl[(p["series"], p["storey"])] += p["cost"]
        by_cat[type_cat.get(p["ifc_type"], "Other")] += p["cost"]
    total = sum(by_b.values())
    src = Counter(e["source"] for e in qty)
    return {"currency": rates[0]["currency"], "total_cost": round(total, 2), "lines": res["lines"],
            "by_building": [{"building": b, "cost": round(c, 2)} for b, c in sorted(by_b.items(), key=lambda x: -x[1])],
            "by_level": [{"building": b, "level": l, "cost": round(c, 2)} for (b, l), c in sorted(by_bl.items())],
            "by_category": [{"category": k, "cost": round(v, 2)} for k, v in sorted(by_cat.items(), key=lambda x: -x[1])],
            "elements_total": len(qty), "elements_priced": len(res["priced"]), "unpriced_elements": res["unpriced_elements"],
            "missing_quantity": res["missing_quantity"], "quantity_source": dict(src)}


def _months(a: date, b: date) -> List[date]:
    out, d = [], date(a.year, a.month, 1)
    while d <= b:
        out.append(d)
        d = date(d.year + (d.month // 12), d.month % 12 + 1, 1)
    return out


def _month_end(d: date) -> date:
    return date(d.year + (d.month // 12), d.month % 12 + 1, 1) - timedelta(days=1)


def cash_flow(db: Session, project_id: int) -> Dict[str, Any]:
    """Planned cost per month (cost spread over the activity's planned days) and earned value (activity progress × cost)."""
    from app.programme import activity_progress, load_programme, programme_links

    rates = load_rates(db, project_id)
    if not rates:
        raise CostError("No rate sheet imported for this project")
    acts, imp = load_programme(db, project_id)
    if not imp or not acts:
        raise CostError("No construction programme (4D) imported: the cash flow needs it")
    res = price_elements(rates, element_quantities(db, project_id))
    links = programme_links(db, project_id)["links"]
    act_of: Dict[Tuple[int, str], str] = {}
    for aid, per_model in links.items():
        for mid, gids in per_model.items():
            for g in gids:
                act_of[(int(mid), g)] = aid
    cost_by_act: Dict[str, float] = defaultdict(float)
    unscheduled = 0.0
    for p in res["priced"]:
        aid = act_of.get((p["model_id"], p["global_id"]))
        if aid is None:
            unscheduled += p["cost"]
        else:
            cost_by_act[aid] += p["cost"]
    a_by_id = {a["activity_id"]: a for a in acts}
    start = min(a["planned_start"] for a in acts)
    end = max(max(a["planned_finish"] for a in acts), imp.data_date)
    months = _months(start, end)
    dd = imp.data_date
    pts = []
    cum_p = cum_e = 0.0
    for m in months:
        me = _month_end(m)
        p_cum = sum(c * activity_progress(a_by_id[aid], me, "planned", dd) / 100 for aid, c in cost_by_act.items())
        e_cum = sum(c * activity_progress(a_by_id[aid], min(me, dd), "actual", dd) / 100 for aid, c in cost_by_act.items()) \
            if m <= dd else None
        pts.append({"month": m.strftime("%Y-%m"), "planned": round(p_cum - cum_p, 2), "planned_cum": round(p_cum, 2),
                    "earned": None if e_cum is None else round(e_cum - cum_e, 2),
                    "earned_cum": None if e_cum is None else round(e_cum, 2)})
        cum_p = p_cum
        if e_cum is not None:
            cum_e = e_cum
    scheduled = sum(cost_by_act.values())
    return {"currency": rates[0]["currency"], "data_date": dd.isoformat(), "scheduled_cost": round(scheduled, 2),
            "unscheduled_cost": round(unscheduled, 2), "months": pts,
            "earned_to_date": round(cum_e, 2), "planned_to_data_date": round(
                sum(c * activity_progress(a_by_id[aid], dd, "planned", dd) / 100 for aid, c in cost_by_act.items()), 2)}


# ------------------------------------------------------------------ template / exports

def template_rows(db: Session, project_id: int) -> List[Dict[str, Any]]:
    qty = element_quantities(db, project_id)
    type_cat = {t: c for c in TEMPLATE_CATEGORIES for t in CATEGORY_TYPES[c.lower()]}
    agg: Dict[str, Dict[str, float]] = defaultdict(lambda: {"count": 0.0, "area": 0.0, "volume": 0.0, "length": 0.0})
    for e in qty:
        c = type_cat.get(e["ifc_type"], "Finishes")
        for k in MEASURES:
            agg[c][k] += e[k] or 0.0
    rows = []
    for i, c in enumerate([c for c in TEMPLATE_CATEGORIES if c in agg], 1):
        m = DEFAULT_MEASURE[c]
        rows.append({"code": f"R{i:03d}", "description": c, "category": c, "measure": m, "unit": UNITS[m],
                     "model_quantity": round(agg[c][m], 2)})
    return rows


def template_xlsx(db: Session, project_id: int) -> bytes:
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rates"
    ws.append(["Code", "Description", "Category", "Type filter", "Building", "Level", "Measure", "Rate", "Currency",
               "Model quantity (info)", "Unit (info)"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1E293B")
    for r in template_rows(db, project_id):
        ws.append([r["code"], r["description"], r["category"], "", "", "", r["measure"], None, "AED", r["model_quantity"], r["unit"]])
    for col, w in zip("ABCDEFGHIJK", (10, 30, 14, 22, 26, 22, 10, 12, 9, 20, 10)):
        ws.column_dimensions[col].width = w
    info = wb.create_sheet("How to use")
    for line in [
        "Fill Rate (per unit of Measure: count = nr, area = m², volume = m³, length = m). Delete rows you do not need.",
        "Add rows for detail: Type filter = part of the element / type name (e.g. 'Curtain Wall' or 'CW-01'), Building = part of the file name,",
        "Level = storey name (several: ;). Each element takes the MOST SPECIFIC matching row: type > level > category > building.",
        f"Category: {', '.join(TEMPLATE_CATEGORIES)}, All, or IFC class names (IfcWall;IfcSlab).",
        "Quantities come from the model (Revit Dimensions / IFC base quantities); missing ones from the IFC geometry.",
        "Rates are confidential: only roles that may see prices see cost; never viewers.",
    ]:
        info.append([line])
    info.column_dimensions["A"].width = 130
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_xlsx(db: Session, project_id: int) -> bytes:
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    s = cost_summary(db, project_id)
    try:
        cf = cash_flow(db, project_id)
    except CostError:
        cf = None
    wb = openpyxl.Workbook()
    head = PatternFill("solid", fgColor="1E293B")

    def sheet(ws, header, rows, widths):
        ws.append(header)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = head
        for r in rows:
            ws.append(r)
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = w
    ws = wb.active
    ws.title = "Summary"
    ws.append([f"5D cost — total {s['total_cost']:,.0f} {s['currency']}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"{s['elements_priced']} of {s['elements_total']} elements priced; {s['unpriced_elements']} without a rate line; "
               f"{s['missing_quantity']} without the quantity their line needs"])
    sheet(wb.create_sheet("Lines"), ["Code", "Description", "Measure", "Unit", "Rate", "Elements", "Quantity", "Cost", "Missing qty"],
          [[l["code"], l["description"], l["measure"], l["unit"], l["rate"], l["elements"], l["quantity"], l["cost"], l["missing_quantity"]]
           for l in s["lines"]], [10, 30, 10, 6, 10, 10, 12, 16, 12])
    sheet(wb.create_sheet("By building"), ["Building", "Cost"], [[b["building"], b["cost"]] for b in s["by_building"]], [36, 16])
    sheet(wb.create_sheet("By level"), ["Building", "Level", "Cost"], [[b["building"], b["level"], b["cost"]] for b in s["by_level"]], [36, 30, 16])
    if cf:
        sheet(wb.create_sheet("Cash flow"), ["Month", "Planned", "Planned cumulative", "Earned", "Earned cumulative"],
              [[p["month"], p["planned"], p["planned_cum"], p["earned"], p["earned_cum"]] for p in cf["months"]], [10, 14, 18, 14, 18])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()

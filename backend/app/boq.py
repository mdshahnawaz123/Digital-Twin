"""Detailed BOQ / quantity takeoff export: every physical element of the latest models, grouped by type, with count,
length, area and volume (2026-11-09).

Quantities are exactly those of the 5D cost module (app.cost.element_quantities): the model's own quantity properties
(Revit "Dimensions.*", IFC Qto_*BaseQuantities; Revit lengths in mm are converted to m), and for elements with no
quantity at all, measured from the IFC geometry. Nothing is estimated. Physical classes the cost module does not measure
(rare: e.g. IfcChimney) are listed by count only. There are no prices in this export.

Type = Revit "Family and Type" (property set "Other"), else the element name without its trailing ":id"
("Basic Wall:200mm Block:123456" -> "Basic Wall: 200mm Block"), else the IFC class.
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.cost import element_quantities
from app.models import Element, ModelFile, Project, PropertyRecord
from app.programme import PHYSICAL_TYPES

EXCEL_MAX_ROWS = 1_000_000

# (section no, section, main measure) per IFC class; sections follow the usual BOQ order (substructure first, MEP last)
SECTIONS: List[Tuple[str, str, str, Tuple[str, ...]]] = [
    ("01", "Substructure", "volume", ("IfcFooting", "IfcPile")),
    ("02", "Columns", "volume", ("IfcColumn",)),
    ("03", "Beams", "volume", ("IfcBeam",)),
    ("04", "Floors and slabs", "area", ("IfcSlab",)),
    ("05", "Stairs and ramps", "count", ("IfcStair", "IfcStairFlight", "IfcRamp", "IfcRampFlight")),
    ("06", "Roofs", "area", ("IfcRoof",)),
    ("07", "Walls", "area", ("IfcWall", "IfcWallStandardCase", "IfcWallElementedCase")),
    ("08", "Curtain walls and facade", "area", ("IfcCurtainWall", "IfcPlate")),
    ("09", "Facade members", "length", ("IfcMember",)),
    ("10", "Windows", "count", ("IfcWindow",)),
    ("11", "Doors", "count", ("IfcDoor",)),
    ("12", "Railings", "length", ("IfcRailing",)),
    ("13", "Finishes and coverings", "area", ("IfcCovering",)),
    ("14", "Furniture", "count", ("IfcFurnishingElement", "IfcFurniture")),
    ("15", "Pipes and ducts", "length", ("IfcPipeSegment", "IfcDuctSegment", "IfcFlowSegment", "IfcCableCarrierSegment", "IfcCableSegment")),
    ("16", "MEP fittings", "count", ("IfcPipeFitting", "IfcDuctFitting", "IfcFlowFitting")),
    ("17", "MEP equipment and terminals", "count", ("IfcFlowTerminal", "IfcFlowController", "IfcDistributionElement",
                                                    "IfcDistributionFlowElement", "IfcEnergyConversionDevice", "IfcFlowMovingDevice",
                                                    "IfcFlowStorageDevice", "IfcFlowTreatmentDevice", "IfcAirTerminal",
                                                    "IfcLightFixture", "IfcSanitaryTerminal")),
    ("18", "Generic model elements", "count", ("IfcBuildingElementProxy",)),
]
OTHER = ("19", "Other elements (count only)", "count")
SECTION_OF = {t: (no, name, meas) for no, name, meas, types in SECTIONS for t in types}
UNIT = {"count": "nr", "area": "m²", "volume": "m³", "length": "m"}
NOT_PHYSICAL = ("IfcOpeningElement", "IfcSpace", "IfcBuildingStorey", "IfcBuilding", "IfcSite", "IfcProject", "IfcAnnotation",
                "IfcGrid", "IfcGroup", "IfcZone", "IfcSystem", "IfcVirtualElement", "IfcDistributionPort", "IfcPort")
_ID_TAIL = re.compile(r":\d+$")


def is_other_physical(t: str) -> bool:
    return not (t in PHYSICAL_TYPES or t in NOT_PHYSICAL or t.startswith(("IfcRel", "IfcProperty", "IfcElementQuantity"))
                or t.endswith(("Type", "Properties", "Style")) or not t.startswith("Ifc"))


def type_label(family_and_type: Optional[str], name: Optional[str], ifc_type: str) -> str:
    ft = (family_and_type or "").strip()
    if ft:
        return ft
    n = _ID_TAIL.sub("", (name or "").strip())
    if ":" in n:
        fam, _, typ = n.partition(":")
        return f"{fam.strip()}: {typ.strip()}"
    return n or ifc_type


def _types(db: Session, model_ids: List[int]) -> Dict[Tuple[int, str], str]:
    out: Dict[Tuple[int, str], str] = {}
    if not model_ids:
        return out
    q = (db.query(PropertyRecord.model_id, PropertyRecord.global_id, PropertyRecord.value_text)
         .filter(PropertyRecord.model_id.in_(model_ids), PropertyRecord.pset == "Other", PropertyRecord.name == "Family and Type"))
    for mid, gid, v in q:
        if v:
            out[(mid, gid)] = str(v)
    return out


def collect(db: Session, project_id: int, building: Optional[str] = None) -> Dict[str, Any]:
    models = (db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
              .order_by(ModelFile.id).all())
    mids = [m.id for m in models]
    mname = {m.id: m.name for m in models}
    bld = {(mid, gid): (b or "") for mid, gid, b in
           db.query(Element.model_id, Element.global_id, Element.building).filter(Element.model_id.in_(mids or [-1]),
                                                                                 Element.ifc_type.in_(PHYSICAL_TYPES))}
    types = _types(db, mids)
    rows: List[Dict[str, Any]] = []
    for e in element_quantities(db, project_id):
        b = bld.get((e["model_id"], e["global_id"]), "") or e.get("series") or ""
        if building and b != building:
            continue
        no, sec, meas = SECTION_OF.get(e["ifc_type"], OTHER)
        rows.append({"section_no": no, "section": sec, "measure": meas, "building": b or "(no building)",
                     "level": e["storey"] or "(no level)", "ifc_type": e["ifc_type"],
                     "type": type_label(types.get((e["model_id"], e["global_id"])), e["name"], e["ifc_type"]),
                     "name": e["name"], "global_id": e["global_id"], "model": mname.get(e["model_id"], ""), "model_id": e["model_id"],
                     "count": 1, "area": e["area"], "volume": e["volume"], "length": e["length"], "source": e["source"]})
    # physical classes the cost module does not measure: count only
    q = (db.query(Element.model_id, Element.global_id, Element.ifc_type, Element.name, Element.storey, Element.building)
         .filter(Element.model_id.in_(mids or [-1]), ~Element.ifc_type.in_(PHYSICAL_TYPES)))
    for mid, gid, t, name, storey, b in q.yield_per(5000):
        if not is_other_physical(t) or (building and (b or "") != building):
            continue
        rows.append({"section_no": OTHER[0], "section": OTHER[1], "measure": "count", "building": b or "(no building)",
                     "level": storey or "(no level)", "ifc_type": t, "type": type_label(types.get((mid, gid)), name, t),
                     "name": name or "", "global_id": gid, "model": mname.get(mid, ""), "model_id": mid, "count": 1,
                     "area": None, "volume": None, "length": None, "source": "count only"})
    buildings = sorted({r["building"] for r in rows}) if not building else [building]
    return {"rows": rows, "models": models, "buildings": buildings}


def _group(rows: List[Dict[str, Any]], keys: Tuple[str, ...]) -> List[Dict[str, Any]]:
    g: Dict[Tuple, Dict[str, Any]] = {}
    for r in rows:
        k = tuple(r[x] for x in keys)
        a = g.get(k)
        if a is None:
            a = g[k] = {**{x: r[x] for x in keys}, "measure": r["measure"], "count": 0, "area": 0.0, "volume": 0.0, "length": 0.0,
                        "missing": 0, "from_geometry": 0, "ifc_types": set()}
        a["count"] += 1
        a["ifc_types"].add(r["ifc_type"])
        for m in ("area", "volume", "length"):
            if r[m] is not None:
                a[m] += r[m]
        if r["measure"] != "count" and r[r["measure"]] is None:
            a["missing"] += 1
        if "geometry" in r["source"]:
            a["from_geometry"] += 1
    out = sorted(g.values(), key=lambda a: tuple(str(a[x]) for x in keys))
    for a in out:
        a["ifc_types"] = ", ".join(sorted(a["ifc_types"]))
        a["main_qty"] = a["count"] if a["measure"] == "count" else round(a[a["measure"]], 3)
        a["unit"] = UNIT[a["measure"]]
    return out


def summary(db: Session, project_id: int, building: Optional[str] = None) -> Dict[str, Any]:
    data = collect(db, project_id, building)
    rows = data["rows"]
    by_section = _group(rows, ("section_no", "section"))
    by_type = _group(rows, ("section_no", "section", "type"))
    return {"elements": len(rows), "types": len(by_type), "buildings": data["buildings"],
            "models": len(data["models"]), "missing": sum(s["missing"] for s in by_section),
            "from_geometry": sum(s["from_geometry"] for s in by_section),
            "sections": [{k: s[k] for k in ("section_no", "section", "unit", "main_qty", "count", "area", "volume", "length", "missing")}
                         for s in by_section],
            "by_type": [{k: t[k] for k in ("section_no", "section", "type", "unit", "main_qty", "count", "missing")} for t in by_type]}


MAX_ELEMENTS = 300_000


def elements_for(db: Session, project_id: int, groups: List[Dict[str, Any]], building: Optional[str] = None) -> Dict[str, Any]:
    """For the 3D view: the GlobalIds of each requested group ({key, section_no, type?}), per model."""
    rows = collect(db, project_id, building)["rows"]
    out, total, truncated = [], 0, False
    for g in groups:
        sec, typ = str(g.get("section_no") or ""), g.get("type")
        models: Dict[str, List[str]] = {}
        n = 0
        for r in rows:
            if r["section_no"] == sec and (typ is None or r["type"] == typ):
                if total >= MAX_ELEMENTS:
                    truncated = True
                    break
                models.setdefault(str(r["model_id"]), []).append(r["global_id"])
                n += 1
                total += 1
        out.append({"key": g.get("key"), "count": n, "models": models})
    return {"groups": out, "total": total, "truncated": truncated}


def boq_xlsx(db: Session, project_id: int, building: Optional[str] = None, with_elements: bool = True) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    project = db.get(Project, project_id)
    data = collect(db, project_id, building)
    rows = data["rows"]
    wb = openpyxl.Workbook()
    HEAD = PatternFill("solid", fgColor="1E3A5F")
    SUB = PatternFill("solid", fgColor="E2E8F0")
    WARN = PatternFill("solid", fgColor="FDE68A")
    bold, white = Font(bold=True), Font(bold=True, color="FFFFFF")
    NUM, INT = "#,##0.00", "#,##0"

    def table(ws, start_row: int, header: List[str], body, widths: List[int], formats: Dict[int, str], subtotal_col: Optional[int] = None):
        for j, h in enumerate(header, 1):
            c = ws.cell(row=start_row, column=j, value=h)
            c.fill, c.font, c.alignment = HEAD, white, Alignment(wrap_text=True, vertical="center")
        r = start_row
        for vals in body:
            r += 1
            sub = isinstance(vals, tuple) and vals and vals[0] == "__sub__"
            vals = list(vals[1:]) if sub else list(vals)
            for j, v in enumerate(vals, 1):
                c = ws.cell(row=r, column=j, value=v)
                if j in formats and isinstance(v, (int, float)):
                    c.number_format = formats[j]
                if sub:
                    c.font, c.fill = bold, SUB
            if r - start_row >= EXCEL_MAX_ROWS:
                ws.cell(row=r + 1, column=1, value=f"Stopped at {EXCEL_MAX_ROWS:,} rows (Excel limit). Filter by building for the rest.").fill = WARN
                break
        for j, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(j)].width = w
        ws.freeze_panes = ws.cell(row=start_row + 1, column=1)
        ws.auto_filter.ref = f"A{start_row}:{get_column_letter(len(header))}{max(r, start_row)}"
        return r

    q = lambda v: round(v, 3) if v else 0.0  # noqa: E731
    # ---------------------------------------------------------------- Summary
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = f"Bill of quantities: {project.name if project else project_id}"
    ws["A1"].font = Font(bold=True, size=14)
    meta = [("Scope", f"Building: {building}" if building else "All buildings"),
            ("Generated", datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC") + " by Masterplan Twin"),
            ("Models (latest versions)", ", ".join(m.name for m in data["models"]) or "none"),
            ("Elements measured", len(rows)),
            ("Note", "Quantities from the models; no prices. Main quantity = the measure usually priced for the section "
                     "(walls m², columns m³, pipes m, doors nr). 'Missing' = elements without that measure in the model.")]
    for i, (k, v) in enumerate(meta, 3):
        ws.cell(row=i, column=1, value=k).font = bold
        ws.cell(row=i, column=2, value=v).alignment = Alignment(wrap_text=True, vertical="top")
    secs = _group(rows, ("section_no", "section"))
    body = [(s["section_no"], s["section"], s["unit"], s["main_qty"], s["count"], q(s["area"]), q(s["volume"]), q(s["length"]),
             s["missing"]) for s in secs]
    body.append(("__sub__", "", "Total", "", "", sum(s["count"] for s in secs), q(sum(s["area"] for s in secs)),
                 q(sum(s["volume"] for s in secs)), q(sum(s["length"] for s in secs)), sum(s["missing"] for s in secs)))
    table(ws, 10, ["No", "Section", "Unit", "Main quantity", "Elements", "Area m²", "Volume m³", "Length m", "Missing"], body,
          [8, 34, 7, 16, 11, 15, 15, 15, 10], {4: NUM, 5: INT, 6: NUM, 7: NUM, 8: NUM, 9: INT})
    ws.column_dimensions["B"].width = 60
    ws.freeze_panes = None

    # ---------------------------------------------------------------- BOQ by type (with section subtotals)
    ws = wb.create_sheet("BOQ by type")
    by_type = _group(rows, ("section_no", "section", "type"))
    body, n, cur, cur_name = [], 0, None, ""
    for t in by_type:
        if t["section_no"] != cur:
            if cur is not None:
                body.append(_subtotal(cur_name, [x for x in by_type if x["section_no"] == cur], q))
            cur, cur_name, n = t["section_no"], t["section"], 0
        n += 1
        body.append((f"{t['section_no']}.{n:03d}", t["section"], t["type"], t["ifc_types"], t["unit"], t["main_qty"], t["count"],
                     q(t["area"]), q(t["volume"]), q(t["length"]), t["missing"], t["from_geometry"]))
    if cur is not None:
        body.append(_subtotal(cur_name, [x for x in by_type if x["section_no"] == cur], q))
    table(ws, 1, ["Item", "Section", "Type (Family: Type)", "IFC class", "Unit", "Main quantity", "Count", "Area m²", "Volume m³",
                  "Length m", "Missing qty", "Measured from geometry"], body,
          [10, 26, 48, 22, 6, 15, 9, 13, 13, 13, 10, 12], {6: NUM, 7: INT, 8: NUM, 9: NUM, 10: NUM, 11: INT, 12: INT})

    # ---------------------------------------------------------------- by building and level
    ws = wb.create_sheet("By building & level")
    g = _group(rows, ("building", "level", "section_no", "section", "type"))
    table(ws, 1, ["Building", "Level", "No", "Section", "Type (Family: Type)", "Unit", "Main quantity", "Count", "Area m²",
                  "Volume m³", "Length m", "Missing qty"],
          [(a["building"], a["level"], a["section_no"], a["section"], a["type"], a["unit"], a["main_qty"], a["count"], q(a["area"]),
            q(a["volume"]), q(a["length"]), a["missing"]) for a in g],
          [24, 22, 6, 24, 46, 6, 15, 9, 13, 13, 13, 10], {7: NUM, 8: INT, 9: NUM, 10: NUM, 11: NUM, 12: INT})

    # ---------------------------------------------------------------- every element
    if with_elements:
        ws = wb.create_sheet("Elements")
        ordered = sorted(rows, key=lambda r: (r["section_no"], r["type"], r["building"], r["level"], r["global_id"]))
        table(ws, 1, ["Building", "Level", "Section", "IFC class", "Type (Family: Type)", "Name", "GlobalId", "Model", "Area m²",
                      "Volume m³", "Length m", "Quantity source"],
              ([r["building"], r["level"], r["section"], r["ifc_type"], r["type"], r["name"], r["global_id"], r["model"],
                r["area"], r["volume"], r["length"], r["source"]] for r in ordered),
              [22, 20, 24, 20, 44, 40, 24, 24, 12, 12, 12, 16], {9: NUM, 10: NUM, 11: NUM})

    # ---------------------------------------------------------------- notes
    ws = wb.create_sheet("How measured")
    notes = [
        "How the quantities were measured",
        "1. From the model first: Revit 'Dimensions' (Area, Volume, Length) and the IFC quantity sets (Qto_*BaseQuantities).",
        "   Revit lengths written in millimetres are converted to metres (detected per model).",
        "2. Elements with no quantity at all in the model are measured from their IFC geometry (column 'Measured from geometry').",
        "3. An element that has some quantities but not the section's main measure is counted under 'Missing qty' - not guessed.",
        "4. Physical classes outside the measured list are counted only (section 19).",
        "Areas are as the model reports them (e.g. wall net side area, slab net area); openings follow the authoring tool's rules.",
        "Type = Revit 'Family and Type'; otherwise the element name without its id; otherwise the IFC class.",
        "Tip: in Revit's IFC export, tick 'Export base quantities' so every element carries its quantities.",
        "This is a model quantity takeoff, not a measured BOQ to a standard method (e.g. NRM2/POMI); a QS should review it.",
    ]
    for i, t in enumerate(notes, 1):
        ws.cell(row=i, column=1, value=t).font = Font(bold=(i == 1), size=12 if i == 1 else 11)
    ws.column_dimensions["A"].width = 130

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _subtotal(section: str, items: List[Dict[str, Any]], q) -> tuple:
    units = {i["unit"] for i in items}
    main = round(sum(i["main_qty"] for i in items), 3) if len(units) == 1 else ""
    return ("__sub__", "", "", f"Subtotal {section}", "", items[0]["unit"] if len(units) == 1 else "", main,
            sum(i["count"] for i in items), q(sum(i["area"] for i in items)), q(sum(i["volume"] for i in items)),
            q(sum(i["length"] for i in items)), sum(i["missing"] for i in items), sum(i["from_geometry"] for i in items))


def same_type(db: Session, project_id: int, model_id: int, global_id: str, scope: str = "type") -> Optional[Dict[str, Any]]:
    """Every element of the latest models with the same type as this one (scope "type"), or the same IFC class (scope
    "class"). Type = Revit "Family and Type" when the element has it; otherwise the same IFC class with the same
    element name without its trailing ":id" (e.g. "Basic Wall:200mm Block:*"). For the 3D "select / hide same type"."""
    m = db.get(ModelFile, model_id)
    if m is None or m.project_id != project_id:
        return None
    e = db.query(Element).filter(Element.model_id == model_id, Element.global_id == global_id).first()
    if e is None:
        return None
    mids = {mid for (mid,) in db.query(ModelFile.id).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))}
    mids.add(model_id)
    base = db.query(Element.model_id, Element.global_id).filter(Element.model_id.in_(mids), Element.ifc_type == e.ifc_type)
    ft_row = (db.query(PropertyRecord.value_text).filter(PropertyRecord.model_id == model_id, PropertyRecord.global_id == global_id,
                                                         PropertyRecord.pset == "Other", PropertyRecord.name == "Family and Type").first())
    ft = (ft_row[0] or "").strip() if ft_row else ""
    if scope == "class":
        q, label, how = base, e.ifc_type, "same IFC class"
    elif ft:
        q = base.join(PropertyRecord, (PropertyRecord.model_id == Element.model_id) & (PropertyRecord.global_id == Element.global_id)).filter(
            PropertyRecord.pset == "Other", PropertyRecord.name == "Family and Type", PropertyRecord.value_text == ft)
        label, how = ft, "Revit Family and Type"
    else:
        name = (e.name or "").strip()
        stem = _ID_TAIL.sub("", name)
        if stem != name and ":" in stem:
            pat = stem.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + ":%"
            q = base.filter((Element.name == stem) | Element.name.like(pat, escape="\\"))
        else:
            q = base.filter(Element.name == name)
        label, how = type_label(None, name, e.ifc_type), "same IFC class and name"
    models: Dict[str, List[str]] = {}
    n = 0
    for mid, gid in q.distinct().yield_per(5000):
        if n >= MAX_ELEMENTS:
            break
        models.setdefault(str(mid), []).append(gid)
        n += 1
    return {"label": label, "ifc_class": e.ifc_type, "scope": scope, "how": how, "count": n, "models": models,
            "truncated": n >= MAX_ELEMENTS}


# ------------------------------------------------------------------ quantity changes between two model versions
def versions(db: Session, project_id: int) -> List[Dict[str, Any]]:
    """Models of the project that have more than one version, with their versions (newest first)."""
    rows = db.query(ModelFile).filter(ModelFile.project_id == project_id).order_by(ModelFile.name, ModelFile.version.desc(), ModelFile.id.desc()).all()
    by: Dict[str, List[ModelFile]] = {}
    for m in rows:
        by.setdefault(m.name, []).append(m)
    out = []
    for name, ms in by.items():
        out.append({"name": name, "versions": [{"id": m.id, "version": m.version, "is_latest": bool(m.is_latest),
                                                "created_at": m.created_at, "status": m.status} for m in ms]})
    return out


def changes(db: Session, project_id: int, base_id: int, target_id: int) -> Optional[Dict[str, Any]]:
    """Per section and type: count, area, volume and length in the base model and the target model, and the change."""
    from app.cost import element_quantities
    base, target = db.get(ModelFile, base_id), db.get(ModelFile, target_id)
    if base is None or target is None or base.project_id != project_id or target.project_id != project_id:
        return None

    def per_type(m: ModelFile) -> Dict[Tuple[str, str, str], Dict[str, Any]]:
        types = _types(db, [m.id])
        agg: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        for e in element_quantities(db, project_id, [m]):
            no, sec, meas = SECTION_OF.get(e["ifc_type"], OTHER)
            k = (no, sec, type_label(types.get((m.id, e["global_id"])), e["name"], e["ifc_type"]))
            a = agg.setdefault(k, {"measure": meas, "count": 0, "area": 0.0, "volume": 0.0, "length": 0.0, "guids": set()})
            a["count"] += 1
            a["guids"].add(e["global_id"])
            for q in ("area", "volume", "length"):
                a[q] += e[q] or 0.0
        return agg

    b, t = per_type(base), per_type(target)
    rows = []
    for k in sorted(set(b) | set(t)):
        x, y = b.get(k), t.get(k)
        meas = (y or x)["measure"]
        row = {"section_no": k[0], "section": k[1], "type": k[2], "unit": UNIT[meas],
               "status": "added" if x is None else "removed" if y is None else "same"}
        for q in ("count", "area", "volume", "length"):
            bv, tv = (x or {}).get(q, 0) or 0, (y or {}).get(q, 0) or 0
            row[f"{q}_before"], row[f"{q}_after"] = round(bv, 3), round(tv, 3)
            row[f"{q}_change"] = round(tv - bv, 3)
        if row["status"] == "same":
            gx, gy = x["guids"], y["guids"]
            row["elements_added"], row["elements_removed"] = len(gy - gx), len(gx - gy)
            mq = "count" if meas == "count" else meas
            if row["elements_added"] or row["elements_removed"] or abs(row[f"{mq}_change"]) > 1e-6:
                row["status"] = "changed"
        rows.append(row)
    summary = {s: sum(1 for r in rows if r["status"] == s) for s in ("added", "removed", "changed", "same")}
    return {"base": {"id": base.id, "name": base.name, "version": base.version}, "target": {"id": target.id, "name": target.name, "version": target.version},
            "summary": summary, "rows": rows}

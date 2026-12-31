"""
Masterplan Twin - Phase D1: Data Health, Completeness & Gap Closure Engine.

Provides:
- Model-by-model data health audits:
  - Rooms present (IfcSpace count) & percentage with unit numbers
  - Unit status breakdown: explicit / inferred / excel-only / missing
  - Coordinate & georeferencing verification (flags paired -0000002 models >300m)
  - Traffic light status (green / amber / red) with plain-language reasons
  - Links to relevant sections of REVIT_ROOM_EXPORT_CHECKLIST.md
  - Progress notes ("what improved / what is still missing")
- Dynamic in-memory Excel schedule template generation (GET /units/schedule-template.xlsx)
"""

import io
import re
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from sqlalchemy.orm import Session
import sqlalchemy as sa

from app.models import (
    Project,
    ModelFile,
    Element,
    PropertyRecord,
    SpatialStructure,
    Unit,
    UnitCommercial,
)
from app.unit_rules import parking_bays


def _misplaced_model_ids(models: List[ModelFile], threshold_m: float = 300.0) -> set:
    """Models of the same building file series (same name except the trailing "-0000001"/"-0000002") whose
    placements are more than `threshold_m` apart.

    Which one is wrong: the one WITHOUT a placement when its partner has one (the app placed the partner from its
    georeferencing; the other sits at the origin), otherwise the later file of the series. Note: model placement
    offsets are not world positions, so models of different series are never compared with each other.
    On P2001 this flags 0112-0116 "-0000002" (5 files, ~1.1 km from their "-0000001" partners).
    """
    series: Dict[str, List[ModelFile]] = {}
    for m in models:
        base = re.sub(r"-\d+(\.ifc)?$", "", m.filename or "", flags=re.IGNORECASE)
        series.setdefault(base.lower(), []).append(m)
    flagged = set()
    for ms in series.values():
        if len(ms) < 2:
            continue
        ms = sorted(ms, key=lambda m: m.filename)
        first = ms[0]
        for other in ms[1:]:
            dist = ((first.place_x - other.place_x) ** 2 + (first.place_y - other.place_y) ** 2) ** 0.5
            if dist <= threshold_m:
                continue
            placed = lambda m: abs(m.place_x or 0) > 1 or abs(m.place_y or 0) > 1  # noqa: E731
            if placed(first) and not placed(other):
                flagged.add(other.id)
            elif placed(other) and not placed(first):
                flagged.add(first.id)
            else:
                flagged.add(other.id)
    return flagged


def calculate_data_health(db: Session, project_id: int) -> List[Dict[str, Any]]:
    """Per model: rooms, rooms carrying a unit key, units by source, missing units, coordinates, traffic light.

    Every number comes from data: the unit register (units have model_id), the last register rebuild report
    (missing units), the model rows (placement). Nothing is estimated. States:
      red    misplaced, or no rooms in the model (units unknown), or units missing and none identified
      amber  some units identified, some inferred / from Excel / missing
      grey   rooms but no sellable units (e.g. podium plant rooms and Revit zoning Areas)
      green  every unit of the model comes from room numbers and nothing is missing
    """
    from app.unit_register import last_rebuild_report

    models = db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True)).order_by(ModelFile.filename.asc()).all()
    if not models:
        return []
    misplaced = _misplaced_model_ids(models)
    report = last_rebuild_report(project_id)
    missing_by_model: Dict[int, int] = {}
    for mrow in (report or {}).get("missing", []):
        if mrow.get("model_id") is not None:
            missing_by_model[mrow["model_id"]] = missing_by_model.get(mrow["model_id"], 0) + 1

    units = db.query(Unit).filter(Unit.project_id == project_id).all()
    by_model: Dict[int, Dict[str, int]] = {}
    keyed_guids: Dict[int, set] = {}
    unit_building: Dict[int, Dict[str, int]] = {}
    for u in units:
        if u.model_id is None:
            continue
        st = by_model.setdefault(u.model_id, {"model-explicit": 0, "model-inferred": 0, "excel": 0})
        st[u.key_source] = st.get(u.key_source, 0) + 1
        if u.key_source == "model-explicit":
            import json as _json

            keyed_guids.setdefault(u.model_id, set()).update(_json.loads(u.member_element_guids or "[]"))
        unit_building.setdefault(u.model_id, {})
        unit_building[u.model_id][u.building] = unit_building[u.model_id].get(u.building, 0) + 1

    health_list: List[Dict[str, Any]] = []
    for m in models:
        # Revit "Areas" (zoning) and Spacio circulation ("Core", "Corridor") are IfcSpace too, but not sellable rooms
        area_gids = {
            g for (g,) in db.query(PropertyRecord.global_id).filter(
                PropertyRecord.model_id == m.id, PropertyRecord.pset == "Other", PropertyRecord.name == "Category",
                PropertyRecord.value_text == "Areas")
        }
        bay_gids = {g for _, g in parking_bays(db, [m.id])}
        circ_gids = {
            g for (g, nm) in db.query(Element.global_id, Element.name).filter(
                Element.model_id == m.id, Element.ifc_type == "IfcSpace")
            if (nm or "").strip().lower() in ("core", "corridor")
        }
        space_gids = [g for (g,) in db.query(Element.global_id).filter(Element.model_id == m.id, Element.ifc_type == "IfcSpace")]
        rooms = [g for g in space_gids if g not in area_gids and g not in circ_gids and g not in bay_gids]
        keyed = len(keyed_guids.get(m.id, set()) & set(rooms))
        rooms_pct = round(keyed / len(rooms) * 100, 1) if rooms else 0.0
        st = by_model.get(m.id, {})
        explicit, inferred, excel = st.get("model-explicit", 0), st.get("model-inferred", 0), st.get("excel", 0)
        total = explicit + inferred + excel
        storey_count = db.query(sa.func.count(sa.distinct(Element.storey))).filter(
            Element.model_id == m.id, Element.storey != None, Element.storey != "").scalar() or 0  # noqa: E711

        if unit_building.get(m.id):
            building_name = max(unit_building[m.id].items(), key=lambda kv: kv[1])[0]
        else:
            b = db.query(SpatialStructure).filter(SpatialStructure.model_id == m.id, SpatialStructure.kind == "building").first()
            building_name = b.name if b and b.name and b.name.lower() not in ("default", "building") else (m.name or m.filename)

        if not rooms:
            units_missing: Optional[int] = None
            missing_text = "unknown: no rooms in model"
        elif report is None:
            units_missing = None
            missing_text = "unknown: rebuild the unit register"
        else:
            units_missing = missing_by_model.get(m.id, 0)
            missing_text = str(units_missing)

        if m.id in misplaced:
            status, reason = "red", "Misplaced: more than 300 m from the other file of this building (check the shared coordinates)"
            section = "## 4. Georeferencing & Shared Coordinates"
        elif not rooms:
            status, reason = "red", "No rooms (IfcSpace) in this model: units cannot be identified"
            section = "### Step 1: Place Revit Rooms for All Habitable Spaces and Balconies"
        elif total == 0 and not units_missing:
            status, reason = "grey", f"No sellable units (non-residential): {len(rooms)} rooms, none form a unit"
            section = ""
        elif explicit == 0 and units_missing:
            status, reason = "red", f"{units_missing} units could not be identified; none carry unit numbers"
            section = "### Step 2: The Golden Contract — Room Number = Unit Key"
        elif units_missing or inferred or excel:
            status = "amber"
            reason = (f"{explicit} units from room numbers, {inferred} inferred, {excel} from Excel, "
                      f"{units_missing or 0} could not be identified; {rooms_pct}% of rooms carry a unit key")
            section = "### Step 2: The Golden Contract — Room Number = Unit Key"
        else:
            status, reason = "green", f"All {explicit} units come from room numbers; nothing missing"
            section = ""

        health_list.append({
            "model_id": m.id,
            "filename": m.filename,
            "name": m.name,
            "version": m.version,
            "building": building_name,
            "storey_count": storey_count,
            "rooms_count": len(rooms),
            "revit_areas_count": len(space_gids) - len(rooms) - len(bay_gids.intersection(space_gids)),
            "rooms_with_unit_number_count": keyed,
            "rooms_with_unit_number_pct": rooms_pct,
            "units_explicit": explicit,
            "units_inferred": inferred,
            "units_excel": excel,
            "units_missing": units_missing,
            "units_missing_text": missing_text,
            "coordinates_ok": m.id not in misplaced,
            "excel_rows_count": excel,
            "last_uploaded_at": m.created_at.isoformat() if m.created_at else None,
            "status": status,
            "status_reason": reason,
            "checklist_section": section,
            "progress_note": m.health_note,
        })
    return health_list


def generate_unit_schedule_template(db: Session, project_id: int) -> bytes:
    """
    Generates an Excel schedule template in memory from current DB data:
    - Sheet 'Units': Pre-filled with known units, plus per-level placeholder rows for missing towers
    - Sheet 'Levels': Lists valid model storeys and elevations
    - Sheet 'Rules': Explains unit key conventions and allowed types
    """
    wb = openpyxl.Workbook()

    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=11, bold=True)
    regular_font = Font(name="Calibri", size=11)
    center_align = Alignment(horizontal="center", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center")
    right_align = Alignment(horizontal="right", vertical="center")
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    # 1. Sheet "Units"
    ws_units = wb.active
    ws_units.title = "Units"
    ws_units.views.sheetView[0].showGridLines = True

    unit_headers = [
        "unit_key",
        "building (tower)",
        "level",
        "unit_type",
        "internal_area_m2",
        "balcony_area_m2",
        "total_area_m2",
        "source_note",
    ]
    ws_units.append(unit_headers)
    for col_idx in range(1, len(unit_headers) + 1):
        cell = ws_units.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_align

    # Pre-fill known units
    known_units = (
        db.query(Unit)
        .filter(Unit.project_id == project_id)
        .order_by(Unit.sort_key.asc(), Unit.unit_key.asc())
        .all()
    )

    known_buildings = set()
    for u in known_units:
        known_buildings.add(u.building)
        row = [
            u.unit_key,
            u.building,
            u.storey,
            u.unit_type,
            u.internal_area,
            u.balcony_area,
            u.total_area,
            u.source_note or (f"model-{u.key_source}" if u.key_source else ""),
        ]
        ws_units.append(row)

    # Generate placeholder rows for towers/models that have no units in register
    models = (
        db.query(ModelFile)
        .filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
        .order_by(ModelFile.filename.asc())
        .all()
    )

    for m in models:
        # Check storeys for this model
        storeys = (
            db.query(Element.storey)
            .filter(Element.model_id == m.id, Element.storey != None, Element.storey != "")
            .distinct()
            .order_by(Element.storey.asc())
            .all()
        )
        bldg = m.name or m.filename.replace(".ifc", "")
        if bldg not in known_buildings:
            for (st_name,) in storeys:
                placeholder_row = [
                    f"<FILL: {bldg[:3].upper()}-xx-xxx>",
                    bldg,
                    st_name,
                    "",
                    None,
                    None,
                    None,
                    "Missing from 3D model - add one row per unit",
                ]
                ws_units.append(placeholder_row)

    # Auto-adjust column widths for Units
    for col in ws_units.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws_units.column_dimensions[col_letter].width = max(max_len + 3, 14)

    # 2. Sheet "Levels"
    ws_levels = wb.create_sheet(title="Levels")
    ws_levels.views.sheetView[0].showGridLines = True
    level_headers = ["Model", "Building", "Level / Storey", "Element Count"]
    ws_levels.append(level_headers)
    for col_idx in range(1, len(level_headers) + 1):
        cell = ws_levels.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_align

    storey_rows = (
        db.query(
            ModelFile.filename,
            ModelFile.name,
            Element.storey,
            sa.func.count(Element.id),
        )
        .join(Element, Element.model_id == ModelFile.id)
        .filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True), Element.storey != None, Element.storey != "")
        .group_by(ModelFile.filename, ModelFile.name, Element.storey)
        .order_by(ModelFile.filename.asc(), Element.storey.asc())
        .all()
    )

    for fn, m_name, st, el_count in storey_rows:
        ws_levels.append([fn, m_name, st, el_count])

    for col in ws_levels.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws_levels.column_dimensions[col_letter].width = max(max_len + 3, 14)

    # 3. Sheet "Rules"
    ws_rules = wb.create_sheet(title="Rules")
    ws_rules.views.sheetView[0].showGridLines = True
    rule_headers = ["Rule Category", "Specification", "Example / Notes"]
    ws_rules.append(rule_headers)
    for col_idx in range(1, len(rule_headers) + 1):
        cell = ws_rules.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_align

    rules_data = [
        ("Unit Key Syntax", "<Building>-<Level>-<UnitNumber>", "e.g. T2-02-005, T5-03-001"),
        ("Precedence", "model-explicit > excel > model-inferred", "Model rooms replace Excel schedule rows; commercial status kept"),
        ("Balconies", "Assigned via explicit unit key or schedule column", "Geometry distance matching is disabled for accuracy"),
        ("Placeholder Rows", "Rows starting with '<FILL' are skipped on import", "Replace placeholder with real unit rows"),
        ("Required Columns", "unit_key, building (tower), level, unit_type, total_area_m2", "Case-insensitive headers supported"),
    ]
    for r in rules_data:
        ws_rules.append(r)

    for col in ws_rules.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws_rules.column_dimensions[col_letter].width = max(max_len + 3, 16)

    # Write to memory buffer
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

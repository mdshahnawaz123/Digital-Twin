"""Masterplan Twin - Excel Workbook Export (.xlsx).

Exports filtered query results or all project units into a formatted Excel workbook with:
- Sheet 1: "Units" with auto-width columns, styled headers, and numeric formatting.
- Sheet 2: "Summary" with unit type breakdown and live status breakdown.
- Strict enforcement of field visibility rules (e.g. masking price fields for viewers).
"""

import io
from typing import Optional, Set, Tuple, Dict, Any
from sqlalchemy.orm import Session
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from app.models import Project, ModelFile, Element, SpatialStructure, PropertyRecord, LiveValue
from app.unit_rules import parking_bays
from app.auth import is_field_allowed_for_role


def generate_project_excel(
    project_id: int,
    db: Session,
    role: Optional[str] = None,
    matching_scoped_ids: Optional[Set[Tuple[int, str]]] = None,
) -> io.BytesIO:
    """Generates an .xlsx workbook containing Units and Summary sheets."""
    project = db.get(Project, project_id)
    if not project:
        raise ValueError("Project not found")

    models = {m.id: m for m in project.models}

    # 1. Fetch units (IfcSpace)
    q = (
        db.query(Element)
        .join(ModelFile, Element.model_id == ModelFile.id)
        .filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True), Element.ifc_type == "IfcSpace")
    )
    bays = parking_bays(db, models)
    all_units = [u for u in q.all() if (u.model_id, u.global_id) not in bays]

    # Filter by matching_scoped_ids if active query
    if matching_scoped_ids is not None:
        filtered_units = [u for u in all_units if (u.model_id, u.global_id) in matching_scoped_ids]
    else:
        filtered_units = all_units

    unit_global_ids = {u.global_id for u in filtered_units}
    model_ids = list(models.keys())

    # 2. Fetch spatial hierarchy (storey and building names)
    spatial_nodes = (
        db.query(SpatialStructure)
        .filter(SpatialStructure.model_id.in_(model_ids))
        .all()
    )
    # Map element global_id -> storey name
    element_to_storey: Dict[str, str] = {}
    node_by_guid: Dict[str, SpatialStructure] = {n.global_id: n for n in spatial_nodes}
    for n in spatial_nodes:
        if n.kind == "space":
            parent = node_by_guid.get(n.parent_global_id or "")
            if parent and parent.kind == "storey":
                element_to_storey[n.global_id] = parent.name or "Storey"
            elif parent:
                element_to_storey[n.global_id] = parent.name or ""

    # 3. Fetch properties for these units
    props = (
        db.query(PropertyRecord)
        .filter(
            PropertyRecord.model_id.in_(model_ids),
            PropertyRecord.global_id.in_(unit_global_ids),
        )
        .all()
    )
    # (model_id, global_id) -> { (pset, name): value }
    prop_map: Dict[Tuple[int, str], Dict[str, Any]] = {}
    for p in props:
        key = (p.model_id, p.global_id)
        if key not in prop_map:
            prop_map[key] = {}
        val = p.value_num if p.value_num is not None else p.value_text
        prop_map[key][f"{p.pset}.{p.name}"] = val

    # 4. Fetch Live values for these units
    live_vals = (
        db.query(LiveValue)
        .filter(
            LiveValue.project_id == project_id,
            LiveValue.global_id.in_(unit_global_ids),
        )
        .all()
    )
    # Collect all distinct live fields present
    all_live_fields: Set[str] = set()
    live_map: Dict[Tuple[int, str], Dict[str, Any]] = {}
    for lv in live_vals:
        key = (lv.model_id or 0, lv.global_id)
        all_live_fields.add(lv.field)
        if key not in live_map:
            live_map[key] = {}
        val = lv.value_num if lv.value_num is not None else lv.value_text
        live_map[key][lv.field] = val
        # Also map with model_id = 0 for fallback
        key_zero = (0, lv.global_id)
        if key_zero not in live_map:
            live_map[key_zero] = {}
        live_map[key_zero][lv.field] = val

    # Determine allowed live fields based on role
    allowed_live_fields = [
        f for f in sorted(all_live_fields)
        if is_field_allowed_for_role(role, "Live", f)
    ]

    # Create Workbook
    wb = openpyxl.Workbook()

    # Sheet 1: Units
    ws_units = wb.active
    ws_units.title = "Units"
    ws_units.views.sheetView[0].showGridLines = True

    # Styling definitions
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
    data_font = Font(name="Segoe UI", size=10)
    thin_border = Border(
        left=Side(style="thin", color="E2E8F0"),
        right=Side(style="thin", color="E2E8F0"),
        top=Side(style="thin", color="E2E8F0"),
        bottom=Side(style="thin", color="E2E8F0"),
    )

    headers = [
        "Model",
        "Building",
        "Storey",
        "Unit Name",
        "GlobalId",
        "Unit Type",
        "Area (sqm)",
        "Bedrooms",
    ]
    # Add allowed live fields
    for lf in allowed_live_fields:
        headers.append(f"Live: {lf}")

    ws_units.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws_units.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    ws_units.row_dimensions[1].height = 28

    # Populate unit rows
    summary_unit_types: Dict[str, Dict[str, Any]] = {}
    summary_statuses: Dict[str, int] = {}

    for row_idx, u in enumerate(filtered_units, start=2):
        m = models.get(u.model_id)
        model_name = m.name if m else f"Model {u.model_id}"
        building_name = model_name
        storey_name = element_to_storey.get(u.global_id, "Level 1")

        p_data = prop_map.get((u.model_id, u.global_id), {})
        unit_type = p_data.get("MP_Unit.UnitType") or ""
        area = (
            p_data.get("MP_Unit.SaleableArea")
            or p_data.get("Pset_SpaceCommon.GrossFloorArea")
            or p_data.get("Pset_SpaceCommon.NetFloorArea")
            or p_data.get("MP_Unit.GrossFloorArea")
            or p_data.get("MP_Unit.Area")
            or 0.0
        )
        try:
            area_val = round(float(area), 2) if area else 0.0
        except (ValueError, TypeError):
            area_val = 0.0

        bedrooms = p_data.get("MP_Unit.Bedrooms")
        try:
            bedrooms_val = int(float(bedrooms)) if bedrooms is not None and str(bedrooms).strip() != "" else ""
        except (ValueError, TypeError):
            bedrooms_val = ""

        # Aggregate for summary sheet
        ut_key = unit_type or "Unspecified"
        if ut_key not in summary_unit_types:
            summary_unit_types[ut_key] = {"count": 0, "total_area": 0.0}
        summary_unit_types[ut_key]["count"] += 1
        summary_unit_types[ut_key]["total_area"] += area_val

        # Row cells
        row_vals = [
            model_name,
            building_name,
            storey_name,
            u.name or "Unnamed",
            u.global_id,
            unit_type,
            area_val,
            bedrooms_val,
        ]

        # Live values
        l_data = live_map.get((u.model_id, u.global_id)) or live_map.get((0, u.global_id), {})
        for lf in allowed_live_fields:
            val = l_data.get(lf)
            if lf.lower() == "status" and val:
                st_str = str(val)
                summary_statuses[st_str] = summary_statuses.get(st_str, 0) + 1

            if val is not None:
                # Format numeric live fields as floats if numeric
                try:
                    num_val = float(val)
                    if num_val.is_integer() and "price" not in lf.lower():
                        row_vals.append(int(num_val))
                    else:
                        row_vals.append(num_val)
                except (ValueError, TypeError):
                    row_vals.append(str(val))
            else:
                row_vals.append("")

        ws_units.append(row_vals)
        for col_idx in range(1, len(row_vals) + 1):
            cell = ws_units.cell(row=row_idx, column=col_idx)
            cell.font = data_font
            cell.border = thin_border
            # Number formatting for Area (col 7)
            if col_idx == 7 and isinstance(cell.value, (int, float)):
                cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right")
            elif col_idx == 8 and isinstance(cell.value, int):
                cell.number_format = "0"
                cell.alignment = Alignment(horizontal="center")
            elif col_idx > 8 and isinstance(cell.value, (int, float)):
                if "price" in headers[col_idx - 1].lower():
                    cell.number_format = "#,##0"
                else:
                    cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right")

    # Auto-fit columns
    for col in ws_units.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val_str = str(cell.value or "")
            if len(val_str) > max_len:
                max_len = len(val_str)
        ws_units.column_dimensions[col_letter].width = max(max_len + 4, 12)

    ws_units.freeze_panes = "A2"

    # Sheet 2: Summary
    ws_summary = wb.create_sheet(title="Summary")
    ws_summary.views.sheetView[0].showGridLines = True

    # Title block
    ws_summary["A1"] = f"ArchiTwin Hub — {project.name}"
    ws_summary["A1"].font = Font(name="Segoe UI", size=14, bold=True, color="1E293B")
    ws_summary["A2"] = f"Total Units: {len(filtered_units)}"
    ws_summary["A2"].font = Font(name="Segoe UI", size=11, bold=True)

    # Unit Types Summary Table
    ws_summary["A4"] = "Unit Type Breakdown"
    ws_summary["A4"].font = Font(name="Segoe UI", size=12, bold=True, color="1E293B")

    s1_headers = ["Unit Type", "Count", "Total Area (sqm)", "Average Area (sqm)"]
    ws_summary.append([])  # row 5 is empty spacer
    ws_summary.append(s1_headers)  # row 6
    for c in range(1, 5):
        cell = ws_summary.cell(row=6, column=c)
        cell.fill = header_fill
        cell.font = header_font
        cell.border = thin_border
        cell.alignment = Alignment(horizontal="center")

    curr_row = 7
    for ut, s_data in sorted(summary_unit_types.items()):
        cnt = s_data["count"]
        tot_a = s_data["total_area"]
        avg_a = tot_a / cnt if cnt > 0 else 0.0
        ws_summary.append([ut, cnt, tot_a, avg_a])
        for c in range(1, 5):
            cell = ws_summary.cell(row=curr_row, column=c)
            cell.font = data_font
            cell.border = thin_border
            if c == 2:
                cell.number_format = "0"
                cell.alignment = Alignment(horizontal="right")
            elif c in (3, 4):
                cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right")
        curr_row += 1

    # Live Status Summary Table (if any status data present)
    if summary_statuses:
        curr_row += 2
        ws_summary.cell(row=curr_row, column=1, value="Live Sales Status Breakdown").font = Font(name="Segoe UI", size=12, bold=True, color="1E293B")
        curr_row += 1
        s2_headers = ["Status", "Count", "Percentage"]
        ws_summary.row_dimensions[curr_row].height = 22
        for idx, h_text in enumerate(s2_headers, start=1):
            cell = ws_summary.cell(row=curr_row, column=idx, value=h_text)
            cell.fill = header_fill
            cell.font = header_font
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="center")

        curr_row += 1
        total_st = sum(summary_statuses.values())
        for st, count in sorted(summary_statuses.items()):
            pct = (count / total_st) if total_st > 0 else 0.0
            ws_summary.append([st, count, pct])
            for c in range(1, 4):
                cell = ws_summary.cell(row=curr_row, column=c)
                cell.font = data_font
                cell.border = thin_border
                if c == 2:
                    cell.number_format = "0"
                    cell.alignment = Alignment(horizontal="right")
                elif c == 3:
                    cell.number_format = "0.0%"
                    cell.alignment = Alignment(horizontal="right")
            curr_row += 1

    # Auto-fit columns on summary sheet
    for col in ws_summary.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val_str = str(cell.value or "")
            if len(val_str) > max_len:
                max_len = len(val_str)
        ws_summary.column_dimensions[col_letter].width = max(max_len + 4, 16)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output

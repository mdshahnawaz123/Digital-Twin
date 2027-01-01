"""
Space and Area Dashboard module.
Groups space areas by Building, Level/Storey, Department, Name/Category.
Provides unit normalization, area source attribution, and Excel export.
"""

from typing import Dict, Any, List, Optional, Set
import io
import re
from sqlalchemy.orm import Session
from openpyxl import Workbook
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from app.models import Project, ModelFile, Element, SpatialStructure, PropertyRecord


def _normalize_area(raw_value: Optional[float], unit: Optional[str] = None) -> Optional[float]:
    """
    Normalizes area value to square meters (m²).
    Handles millimetres squared (mm²) conversion if values > 50,000 or explicit unit.
    """
    if raw_value is None:
        return None
    try:
        val = float(raw_value)
    except (ValueError, TypeError):
        return None

    if val <= 0:
        return 0.0

    # If unit is explicitly mm2 / square millimetre, or value is huge (> 50,000)
    unit_str = str(unit or "").strip().lower()
    if unit_str in ("mm2", "sqmm", "square_millimetre", "square_millimeter") or val > 50000.0:
        val = val / 1_000_000.0

    return round(val, 2)


def get_spaces_dashboard_data(
    db: Session,
    project_id: int,
    dataset: str = "rooms",
    scheme: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Fetches all spaces for a project, resolves parent buildings and storeys,
    extracts areas with source attribution, separates Rooms and Areas into
    distinct datasets (never summed together), and computes groupings.
    """
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise ValueError(f"Project {project_id} not found")

    target_dataset = (dataset or "rooms").strip().lower()
    if target_dataset not in ("rooms", "areas"):
        target_dataset = "rooms"

    models = db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True)).all()
    model_ids = [m.id for m in models]
    model_map = {m.id: m for m in models}

    if not model_ids:
        return {
            "project_id": project_id,
            "project_name": project.name,
            "dataset": target_dataset,
            "available_datasets": ["rooms", "areas"],
            "available_schemes": [],
            "rooms_total_count": 0,
            "rooms_total_area_m2": 0.0,
            "areas_total_count": 0,
            "areas_total_area_m2": 0.0,
            "summary": {
                "total_spaces": 0,
                "spaces_with_area": 0,
                "total_area_m2": 0.0,
                "average_area_m2": 0.0,
                "building_count": 0,
                "sources": {},
            },
            "by_building": [],
            "by_storey": [],
            "by_department": [],
            "by_category": [],
            "spaces": [],
        }

    # 1. Fetch spaces from SpatialStructure (or fallback to Element where ifc_type == 'IfcSpace')
    spatial_spaces = (
        db.query(SpatialStructure)
        .filter(
            SpatialStructure.model_id.in_(model_ids),
            SpatialStructure.kind == "space",
        )
        .all()
    )

    # Also map ExpressIds and Element details from Element table where available
    elem_spaces = (
        db.query(Element)
        .filter(
            Element.model_id.in_(model_ids),
            Element.ifc_type == "IfcSpace",
        )
        .all()
    )
    elem_map = {(e.model_id, e.global_id): e for e in elem_spaces}

    # Fetch spatial hierarchy (storey and building nodes)
    spatial_parents = (
        db.query(SpatialStructure)
        .filter(
            SpatialStructure.model_id.in_(model_ids),
            SpatialStructure.kind.in_(["building", "storey", "site", "file"]),
        )
        .all()
    )
    node_by_guid = {n.global_id: n for n in spatial_parents}

    # Deduplicate / merge space references
    # Key: (model_id, global_id)
    space_entries: Dict[tuple, Dict[str, Any]] = {}

    for sp in spatial_spaces:
        key = (sp.model_id, sp.global_id)
        elem = elem_map.get(key)
        space_entries[key] = {
            "model_id": sp.model_id,
            "global_id": sp.global_id,
            "express_id": elem.express_id if elem else None,
            "name": sp.name or (elem.name if elem else None) or "Space",
            "long_name": sp.long_name,
            "parent_global_id": sp.parent_global_id,
            "storey": elem.storey if elem and elem.storey else None,
            "building": elem.building if elem and elem.building else None,
        }

    # Include any spaces found in Element but not SpatialStructure
    for elem in elem_spaces:
        key = (elem.model_id, elem.global_id)
        if key not in space_entries:
            space_entries[key] = {
                "model_id": elem.model_id,
                "global_id": elem.global_id,
                "express_id": elem.express_id,
                "name": elem.name or "Space",
                "long_name": None,
                "parent_global_id": elem.storey_global_id,
                "storey": elem.storey,
                "building": elem.building,
            }

    models_with_spaces = list({k[0] for k in space_entries.keys()})
    all_space_gids = {k[1] for k in space_entries.keys()}

    # 2. Fast indexed property fetching for space models
    relevant_psets = [
        "Qto_SpaceBaseQuantities",
        "Dimensions",
        "PSet_Revit_Dimensions",     # older Revit exports
        "Pset_SpaceCommon",
        "Identity Data",
        "Other",
        "MP_Unit",
    ]
    props_rows = (
        db.query(
            PropertyRecord.model_id,
            PropertyRecord.global_id,
            PropertyRecord.pset,
            PropertyRecord.name,
            PropertyRecord.value_num,
            PropertyRecord.value_text,
            PropertyRecord.unit,
        )
        .filter(
            PropertyRecord.model_id.in_(models_with_spaces),
            PropertyRecord.pset.in_(relevant_psets),
        )
        .all()
    )

    # (model_id, global_id) -> { f"{pset}.{name}": (val_num, val_text, unit) }
    prop_dict: Dict[tuple, Dict[str, tuple]] = {}
    for m_id, gid, pset, pname, vnum, vtext, u in props_rows:
        if gid in all_space_gids:
            key = (m_id, gid)
            if key not in prop_dict:
                prop_dict[key] = {}
            if pset == "PSet_Revit_Dimensions":
                pset = "Dimensions"
            prop_dict[key][f"{pset}.{pname}"] = (vnum, vtext, u)

    # 3. Process each space: determine whether it is Room or Area, resolve properties and area
    all_processed_spaces: List[Dict[str, Any]] = []

    area_priority = [
        "Qto_SpaceBaseQuantities.NetFloorArea",
        "Qto_SpaceBaseQuantities.GrossFloorArea",
        "Pset_SpaceCommon.NetFloorArea",
        "Pset_SpaceCommon.GrossFloorArea",
        "Dimensions.Area",
        "MP_Unit.SaleableArea",
        "MP_Unit.GrossFloorArea",
        "MP_Unit.Area",
    ]

    rooms_total_count = 0
    rooms_total_area_m2 = 0.0
    areas_total_count = 0
    areas_total_area_m2 = 0.0
    schemes_dict: Dict[str, Dict[str, Any]] = {}

    for key, sp in space_entries.items():
        m_id, gid = key
        model_obj = model_map.get(m_id)
        model_name = model_obj.name if model_obj else f"Model {m_id}"

        # Resolve storey and building from hierarchy if not already populated
        storey_name = sp["storey"]
        building_name = sp["building"]

        parent_node = node_by_guid.get(sp["parent_global_id"] or "")
        if not storey_name and parent_node:
            if parent_node.kind == "storey":
                storey_name = parent_node.name or "Storey"
            elif parent_node.kind == "building":
                building_name = parent_node.name or model_name

        if parent_node and parent_node.kind == "storey":
            b_node = node_by_guid.get(parent_node.parent_global_id or "")
            if b_node and b_node.kind == "building":
                building_name = b_node.name

        if not storey_name:
            storey_name = "Level 1"
        if not building_name:
            building_name = model_name

        props = prop_dict.get(key, {})

        # Area resolution
        area_val = None
        source_used = "None"

        for cand in area_priority:
            if cand in props:
                vnum, vtext, u = props[cand]
                val = vnum
                if val is None and vtext:
                    try:
                        val = float(vtext)
                    except (ValueError, TypeError):
                        val = None
                if val is not None and val > 0:
                    area_val = _normalize_area(val, u)
                    source_used = cand
                    break

        if area_val is None:
            # Fallback search for any property containing 'area'
            for p_key, (vnum, vtext, u) in props.items():
                if "area" in p_key.lower():
                    val = vnum
                    if val is None and vtext:
                        try:
                            val = float(vtext)
                        except (ValueError, TypeError):
                            val = None
                    if val is not None and val > 0:
                        area_val = _normalize_area(val, u)
                        source_used = p_key
                        break

        if area_val is None:
            area_val = 0.0

        # Department resolution
        dept = (
            props.get("Identity Data.Department", (None, None, None))[1]
            or props.get("Pset_SpaceCommon.Department", (None, None, None))[1]
            or props.get("Other.Department", (None, None, None))[1]
            or "General"
        )
        dept = str(dept).strip() or "General"

        # Revit Category & Area Scheme resolution
        revit_category = (props.get("Other.Category", (None, None, None))[1] or "").strip()
        area_scheme_id = (props.get("Other.Area Scheme Id", (None, None, None))[1] or "").strip()
        area_type = (props.get("Other.Area Type", (None, None, None))[1] or "").strip()

        is_area = (revit_category.lower() == "areas")

        # Category resolution
        cat = (
            props.get("MP_Unit.UnitType", (None, None, None))[1]
            or (area_type if is_area else revit_category)
            or sp["long_name"]
            or props.get("Identity Data.Category", (None, None, None))[1]
            or ("Gross Area" if is_area else "Standard Space")
        )
        cat = str(cat).strip() or ("Gross Area" if is_area else "Standard Space")

        # Accumulate project-wide independent totals
        if is_area:
            areas_total_count += 1
            areas_total_area_m2 += area_val
            sch_key = area_scheme_id or area_type or "default_scheme"
            sch_name = f"{area_type or 'Area Scheme'} ({area_scheme_id})" if area_scheme_id else (area_type or "Gross Building Area")
            if sch_key not in schemes_dict:
                schemes_dict[sch_key] = {"name": sch_name, "count": 0, "total_area": 0.0}
            schemes_dict[sch_key]["count"] += 1
            schemes_dict[sch_key]["total_area"] += area_val
        else:
            rooms_total_count += 1
            rooms_total_area_m2 += area_val

        all_processed_spaces.append({
            "model_id": m_id,
            "model_name": model_name,
            "global_id": gid,
            "express_id": sp["express_id"],
            "name": sp["name"],
            "long_name": sp["long_name"] or "",
            "building": building_name,
            "storey": storey_name,
            "department": dept,
            "category": cat,
            "area_m2": area_val,
            "source_used": source_used,
            "is_area": is_area,
            "area_scheme_id": area_scheme_id,
            "area_type": area_type,
        })

    # 4. Filter spaces for the requested dataset
    if target_dataset == "areas":
        filtered_spaces = [sp for sp in all_processed_spaces if sp["is_area"]]
        if scheme:
            sch_clean = scheme.strip()
            filtered_spaces = [
                sp for sp in filtered_spaces
                if sp["area_scheme_id"] == sch_clean or sp["area_type"] == sch_clean or sch_clean in (sp["area_scheme_id"], sp["area_type"])
            ]
    else:  # default: rooms
        filtered_spaces = [sp for sp in all_processed_spaces if not sp["is_area"]]

    # 5. Compute summary metrics and groupings for the filtered dataset
    total_area_m2 = 0.0
    spaces_with_area_count = 0
    sources_counter: Dict[str, int] = {}

    for sp in filtered_spaces:
        if sp["area_m2"] > 0:
            total_area_m2 += sp["area_m2"]
            spaces_with_area_count += 1
            sources_counter[sp["source_used"]] = sources_counter.get(sp["source_used"], 0) + 1
        else:
            sources_counter["None"] = sources_counter.get("None", 0) + 1

    total_spaces = len(filtered_spaces)
    avg_area = round(total_area_m2 / spaces_with_area_count, 2) if spaces_with_area_count > 0 else 0.0
    total_area_m2 = round(total_area_m2, 2)

    def build_group(items: List[Dict[str, Any]], key_name: str) -> List[Dict[str, Any]]:
        groups: Dict[str, Dict[str, Any]] = {}
        for item in items:
            val = item.get(key_name) or "Unassigned"
            if val not in groups:
                groups[val] = {
                    "name": val,
                    "count": 0,
                    "total_area": 0.0,
                    "global_ids": [],
                }
            groups[val]["count"] += 1
            groups[val]["total_area"] += item["area_m2"]
            groups[val]["global_ids"].append(item["global_id"])

        result = []
        for g in groups.values():
            g["total_area"] = round(g["total_area"], 2)
            g["share_pct"] = round((g["total_area"] / total_area_m2 * 100.0), 1) if total_area_m2 > 0 else 0.0
            result.append(g)

        result.sort(key=lambda x: (x["total_area"], x["count"]), reverse=True)
        return result

    by_building = build_group(filtered_spaces, "building")
    by_storey = build_group(filtered_spaces, "storey")
    by_department = build_group(filtered_spaces, "department")
    by_category = build_group(filtered_spaces, "category")

    available_schemes = [
        {
            "id": s_id,
            "name": s_info["name"],
            "count": s_info["count"],
            "total_area_m2": round(s_info["total_area"], 2),
        }
        for s_id, s_info in sorted(schemes_dict.items(), key=lambda x: x[1]["total_area"], reverse=True)
    ]

    return {
        "project_id": project_id,
        "project_name": project.name,
        "dataset": target_dataset,
        "available_datasets": ["rooms", "areas"],
        "available_schemes": available_schemes,
        "rooms_total_count": rooms_total_count,
        "rooms_total_area_m2": round(rooms_total_area_m2, 2),
        "areas_total_count": areas_total_count,
        "areas_total_area_m2": round(areas_total_area_m2, 2),
        "summary": {
            "total_spaces": total_spaces,
            "spaces_with_area": spaces_with_area_count,
            "total_area_m2": total_area_m2,
            "average_area_m2": avg_area,
            "building_count": len(by_building),
            "sources": sources_counter,
        },
        "by_building": by_building,
        "by_storey": by_storey,
        "by_department": by_department,
        "by_category": by_category,
        "spaces": filtered_spaces,
    }


def export_spaces_excel(
    db: Session,
    project_id: int,
    dataset: str = "rooms",
    scheme: Optional[str] = None,
) -> io.BytesIO:
    """
    Generates a professional 2-sheet Excel report of the spaces or areas:
    - Sheet 1: Space / Area Inventory (all spaces with properties and source attribution)
    - Sheet 2: Area Summary (grouped breakdown by building, storey, department, category, and sources)
    """
    data = get_spaces_dashboard_data(db, project_id, dataset=dataset, scheme=scheme)
    summary = data["summary"]
    spaces = data["spaces"]

    wb = Workbook()

    # Styling constants
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
    section_fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
    section_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
    bold_font = Font(name="Segoe UI", size=10, bold=True)
    data_font = Font(name="Segoe UI", size=10)
    center_align = Alignment(horizontal="center", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center")
    right_align = Alignment(horizontal="right", vertical="center")
    thin_border = Border(
        left=Side(style="thin", color="E2E8F0"),
        right=Side(style="thin", color="E2E8F0"),
        top=Side(style="thin", color="E2E8F0"),
        bottom=Side(style="thin", color="E2E8F0"),
    )
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    sheet1_title = "Area Inventory" if data["dataset"] == "areas" else "Space Inventory"
    ws1 = wb.active
    ws1.title = sheet1_title[:31]
    ws1.views.sheetView[0].showGridLines = True

    inv_headers = [
        "Model",
        "Building",
        "Level / Storey",
        "Number",
        "Name / Description",
        "Department",
        "Category / Type",
        "Area (m²)",
        "Area Source",
        "GlobalId",
        "ExpressId",
    ]
    ws1.append(inv_headers)
    ws1.row_dimensions[1].height = 26

    for col_idx in range(1, len(inv_headers) + 1):
        cell = ws1.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_align
        cell.border = thin_border

    for row_idx, sp in enumerate(spaces, start=2):
        row_values = [
            sp["model_name"],
            sp["building"],
            sp["storey"],
            sp["name"],
            sp["long_name"],
            sp["department"],
            sp["category"],
            sp["area_m2"],
            sp["source_used"],
            sp["global_id"],
            sp["express_id"] or "",
        ]
        ws1.append(row_values)
        is_even = (row_idx % 2 == 0)

        for col_idx in range(1, len(row_values) + 1):
            cell = ws1.cell(row=row_idx, column=col_idx)
            cell.font = data_font
            cell.border = thin_border
            if is_even:
                cell.fill = zebra_fill

            # Formatting
            if col_idx == 8:  # Area (m²)
                cell.alignment = right_align
                cell.number_format = "#,##0.00"
            elif col_idx in (10, 11):  # IDs
                cell.alignment = center_align
            else:
                cell.alignment = left_align

    # Auto-fit column widths
    for col in ws1.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = max(len(str(cell.value or "")) for cell in col[:100])
        ws1.column_dimensions[col_letter].width = max(max_len + 3, 12)

    # ==========================================
    # Sheet 2: Area Summary
    # ==========================================
    ws2 = wb.create_sheet(title="Area Summary")
    ws2.views.sheetView[0].showGridLines = True

    # Title Block
    ws2.append(["Space & Area Schedule - Executive Summary"])
    ws2.cell(row=1, column=1).font = Font(name="Segoe UI", size=14, bold=True, color="0F172A")
    ws2.row_dimensions[1].height = 28

    ws2.append(["Project:", data["project_name"]])
    ws2.append(["Schedule Type:", "Gross/Rentable Areas" if data["dataset"] == "areas" else "Rooms"])
    ws2.append(["Total Count:", summary["total_spaces"]])
    ws2.append(["Items with Area:", summary["spaces_with_area"]])
    ws2.append(["Total Net Area (m²):", summary["total_area_m2"]])
    ws2.append(["Average Area (m²):", summary["average_area_m2"]])
    ws2.append(["Total Buildings:", summary["building_count"]])
    ws2.append([])

    for r in range(2, 9):
        ws2.cell(row=r, column=1).font = bold_font
        ws2.cell(row=r, column=2).font = data_font
        if r in (6, 7):
            ws2.cell(row=r, column=2).number_format = "#,##0.00"

    current_row = 10

    def append_summary_table(title: str, groups: List[Dict[str, Any]], col_name: str):
        nonlocal current_row
        ws2.cell(row=current_row, column=1, value=title).font = section_font
        ws2.cell(row=current_row, column=1).fill = section_fill
        for c in range(2, 5):
            ws2.cell(row=current_row, column=c).fill = section_fill
        ws2.row_dimensions[current_row].height = 24
        current_row += 1

        headers = [col_name, "Space Count", "Total Area (m²)", "Share (%)"]
        ws2.append(headers)
        for c in range(1, 5):
            cell = ws2.cell(row=current_row, column=c)
            cell.font = bold_font
            cell.alignment = center_align
            cell.border = thin_border
            cell.fill = zebra_fill
        ws2.row_dimensions[current_row].height = 20
        current_row += 1

        for g in groups:
            ws2.append([g["name"], g["count"], g["total_area"], f"{g['share_pct']}%"])
            ws2.cell(row=current_row, column=1).alignment = left_align
            ws2.cell(row=current_row, column=2).alignment = right_align
            ws2.cell(row=current_row, column=3).alignment = right_align
            ws2.cell(row=current_row, column=3).number_format = "#,##0.00"
            ws2.cell(row=current_row, column=4).alignment = right_align
            for c in range(1, 5):
                ws2.cell(row=current_row, column=c).border = thin_border
                ws2.cell(row=current_row, column=c).font = data_font
            current_row += 1

        current_row += 1

    append_summary_table("Breakdown by Building", data["by_building"], "Building")
    append_summary_table("Breakdown by Level / Storey", data["by_storey"], "Level / Storey")
    append_summary_table("Breakdown by Department", data["by_department"], "Department")
    append_summary_table("Breakdown by Category", data["by_category"], "Category")

    # Area Sources Table
    ws2.cell(row=current_row, column=1, value="Area Measurement Sources").font = section_font
    ws2.cell(row=current_row, column=1).fill = section_fill
    for c in range(2, 4):
        ws2.cell(row=current_row, column=c).fill = section_fill
    ws2.row_dimensions[current_row].height = 24
    current_row += 1

    ws2.append(["Measurement Source", "Space Count", "Share (%)"])
    for c in range(1, 4):
        cell = ws2.cell(row=current_row, column=c)
        cell.font = bold_font
        cell.alignment = center_align
        cell.border = thin_border
        cell.fill = zebra_fill
    current_row += 1

    for src, count in sorted(summary["sources"].items(), key=lambda x: x[1], reverse=True):
        share = round(count / summary["total_spaces"] * 100.0, 1) if summary["total_spaces"] > 0 else 0.0
        ws2.append([src, count, f"{share}%"])
        ws2.cell(row=current_row, column=1).alignment = left_align
        ws2.cell(row=current_row, column=2).alignment = right_align
        ws2.cell(row=current_row, column=3).alignment = right_align
        for c in range(1, 4):
            ws2.cell(row=current_row, column=c).border = thin_border
            ws2.cell(row=current_row, column=c).font = data_font
        current_row += 1

    for col in ws2.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = max(len(str(cell.value or "")) for cell in col[:100])
        ws2.column_dimensions[col_letter].width = max(max_len + 3, 16)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output
    ws1.views.sheetView[0].showGridLines = True

    inv_headers = [
        "Model",
        "Building",
        "Level / Storey",
        "Space Number",
        "Space Name",
        "Department",
        "Category",
        "Area (m²)",
        "Area Source",
        "GlobalId",
        "ExpressId",
    ]
    ws1.append(inv_headers)
    ws1.row_dimensions[1].height = 26

    for col_idx in range(1, len(inv_headers) + 1):
        cell = ws1.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_align
        cell.border = thin_border

    for row_idx, sp in enumerate(spaces, start=2):
        row_values = [
            sp["model_name"],
            sp["building"],
            sp["storey"],
            sp["name"],
            sp["long_name"],
            sp["department"],
            sp["category"],
            sp["area_m2"],
            sp["source_used"],
            sp["global_id"],
            sp["express_id"] or "",
        ]
        ws1.append(row_values)
        is_even = (row_idx % 2 == 0)

        for col_idx in range(1, len(row_values) + 1):
            cell = ws1.cell(row=row_idx, column=col_idx)
            cell.font = data_font
            cell.border = thin_border
            if is_even:
                cell.fill = zebra_fill

            # Formatting
            if col_idx == 8:  # Area (m²)
                cell.alignment = right_align
                cell.number_format = "#,##0.00"
            elif col_idx in (10, 11):  # IDs
                cell.alignment = center_align
            else:
                cell.alignment = left_align

    # Auto-fit column widths
    for col in ws1.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = max(len(str(cell.value or "")) for cell in col[:100])
        ws1.column_dimensions[col_letter].width = max(max_len + 3, 12)

    # ==========================================
    # Sheet 2: Area Summary
    # ==========================================
    ws2 = wb.create_sheet(title="Area Summary")
    ws2.views.sheetView[0].showGridLines = True

    # Title Block
    ws2.append(["Space & Area Schedule - Executive Summary"])
    ws2.cell(row=1, column=1).font = Font(name="Segoe UI", size=14, bold=True, color="0F172A")
    ws2.row_dimensions[1].height = 28

    ws2.append(["Project:", data["project_name"]])
    ws2.append(["Total Spaces:", summary["total_spaces"]])
    ws2.append(["Spaces with Area:", summary["spaces_with_area"]])
    ws2.append(["Total Net Area (m²):", summary["total_area_m2"]])
    ws2.append(["Average Space Area (m²):", summary["average_area_m2"]])
    ws2.append(["Total Buildings:", summary["building_count"]])
    ws2.append([])

    for r in range(2, 8):
        ws2.cell(row=r, column=1).font = bold_font
        ws2.cell(row=r, column=2).font = data_font
        if r in (5, 6):
            ws2.cell(row=r, column=2).number_format = "#,##0.00"

    current_row = 9

    def append_summary_table(title: str, groups: List[Dict[str, Any]], col_name: str):
        nonlocal current_row
        ws2.cell(row=current_row, column=1, value=title).font = section_font
        ws2.cell(row=current_row, column=1).fill = section_fill
        for c in range(2, 5):
            ws2.cell(row=current_row, column=c).fill = section_fill
        ws2.row_dimensions[current_row].height = 24
        current_row += 1

        headers = [col_name, "Space Count", "Total Area (m²)", "Share (%)"]
        ws2.append(headers)
        for c in range(1, 5):
            cell = ws2.cell(row=current_row, column=c)
            cell.font = bold_font
            cell.alignment = center_align
            cell.border = thin_border
            cell.fill = zebra_fill
        ws2.row_dimensions[current_row].height = 20
        current_row += 1

        for g in groups:
            ws2.append([g["name"], g["count"], g["total_area"], f"{g['share_pct']}%"])
            ws2.cell(row=current_row, column=1).alignment = left_align
            ws2.cell(row=current_row, column=2).alignment = right_align
            ws2.cell(row=current_row, column=3).alignment = right_align
            ws2.cell(row=current_row, column=3).number_format = "#,##0.00"
            ws2.cell(row=current_row, column=4).alignment = right_align
            for c in range(1, 5):
                ws2.cell(row=current_row, column=c).border = thin_border
                ws2.cell(row=current_row, column=c).font = data_font
            current_row += 1

        current_row += 1

    append_summary_table("Breakdown by Building", data["by_building"], "Building")
    append_summary_table("Breakdown by Level / Storey", data["by_storey"], "Level / Storey")
    append_summary_table("Breakdown by Department", data["by_department"], "Department")
    append_summary_table("Breakdown by Category", data["by_category"], "Category")

    # Area Sources Table
    ws2.cell(row=current_row, column=1, value="Area Measurement Sources").font = section_font
    ws2.cell(row=current_row, column=1).fill = section_fill
    for c in range(2, 4):
        ws2.cell(row=current_row, column=c).fill = section_fill
    ws2.row_dimensions[current_row].height = 24
    current_row += 1

    ws2.append(["Measurement Source", "Space Count", "Share (%)"])
    for c in range(1, 4):
        cell = ws2.cell(row=current_row, column=c)
        cell.font = bold_font
        cell.alignment = center_align
        cell.border = thin_border
        cell.fill = zebra_fill
    current_row += 1

    for src, count in sorted(summary["sources"].items(), key=lambda x: x[1], reverse=True):
        share = round(count / summary["total_spaces"] * 100.0, 1) if summary["total_spaces"] > 0 else 0.0
        ws2.append([src, count, f"{share}%"])
        ws2.cell(row=current_row, column=1).alignment = left_align
        ws2.cell(row=current_row, column=2).alignment = right_align
        ws2.cell(row=current_row, column=3).alignment = right_align
        for c in range(1, 4):
            ws2.cell(row=current_row, column=c).border = thin_border
            ws2.cell(row=current_row, column=c).font = data_font
        current_row += 1

    for col in ws2.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = max(len(str(cell.value or "")) for cell in col[:100])
        ws2.column_dimensions[col_letter].width = max(max_len + 3, 16)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output

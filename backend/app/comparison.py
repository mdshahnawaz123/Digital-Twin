import io
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple, Set
from sqlalchemy.orm import Session
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from app.models import ModelFile, Element, PropertyRecord
from app.schemas import (
    ModelComparisonResponse,
    ModelComparisonSummary,
    ElementDiffItem,
    PropertyDiffItem,
)


def compare_models(base_model_id: int, target_model_id: int, db: Session) -> ModelComparisonResponse:
    """
    Compares two model versions by GlobalId and property sets.
    Returns categorized element diffs (added, removed, changed, unchanged) with property-level diffs.
    """
    base_model = db.get(ModelFile, base_model_id)
    if not base_model:
        raise ValueError(f"Base model {base_model_id} not found")

    target_model = db.get(ModelFile, target_model_id)
    if not target_model:
        raise ValueError(f"Target model {target_model_id} not found")

    # Fetch elements for both models
    base_elements_raw = db.query(Element).filter(Element.model_id == base_model_id).all()
    target_elements_raw = db.query(Element).filter(Element.model_id == target_model_id).all()

    base_elements: Dict[str, Element] = {e.global_id: e for e in base_elements_raw}
    target_elements: Dict[str, Element] = {e.global_id: e for e in target_elements_raw}

    base_guids: Set[str] = set(base_elements.keys())
    target_guids: Set[str] = set(target_elements.keys())

    added_guids = sorted(target_guids - base_guids)
    removed_guids = sorted(base_guids - target_guids)
    common_guids = sorted(base_guids & target_guids)

    # Fetch property records for common elements in chunks if large
    base_props_map: Dict[Tuple[str, str, str], Any] = {}
    target_props_map: Dict[Tuple[str, str, str], Any] = {}

    if common_guids:
        chunk_size = 900
        for i in range(0, len(common_guids), chunk_size):
            chunk = common_guids[i : i + chunk_size]
            b_records = (
                db.query(PropertyRecord)
                .filter(
                    PropertyRecord.model_id == base_model_id,
                    PropertyRecord.global_id.in_(chunk),
                )
                .all()
            )
            for r in b_records:
                val = r.value_text if r.value_text is not None else (str(r.value_num) if r.value_num is not None else None)
                base_props_map[(r.global_id, r.pset, r.name)] = val

            t_records = (
                db.query(PropertyRecord)
                .filter(
                    PropertyRecord.model_id == target_model_id,
                    PropertyRecord.global_id.in_(chunk),
                )
                .all()
            )
            for r in t_records:
                val = r.value_text if r.value_text is not None else (str(r.value_num) if r.value_num is not None else None)
                target_props_map[(r.global_id, r.pset, r.name)] = val

    elements_diff: List[ElementDiffItem] = []

    # 1. Added Elements
    for guid in added_guids:
        te = target_elements[guid]
        elements_diff.append(
            ElementDiffItem(
                global_id=guid,
                ifc_type=te.ifc_type,
                name=te.name,
                change_type="added",
                property_diffs=[],
            )
        )

    # 2. Removed Elements
    for guid in removed_guids:
        be = base_elements[guid]
        elements_diff.append(
            ElementDiffItem(
                global_id=guid,
                ifc_type=be.ifc_type,
                name=be.name,
                change_type="removed",
                property_diffs=[],
            )
        )

    # 3. Common Elements (Evaluate Changed vs Unchanged)
    changed_count = 0
    unchanged_count = 0

    for guid in common_guids:
        be = base_elements[guid]
        te = target_elements[guid]

        prop_diffs: List[PropertyDiffItem] = []

        # Check name change
        if (be.name or "") != (te.name or ""):
            prop_diffs.append(
                PropertyDiffItem(
                    pset_name="Attributes",
                    property_name="Name",
                    old_value=be.name,
                    new_value=te.name,
                )
            )

        # Check IFC type change
        if be.ifc_type != te.ifc_type:
            prop_diffs.append(
                PropertyDiffItem(
                    pset_name="Attributes",
                    property_name="IfcType",
                    old_value=be.ifc_type,
                    new_value=te.ifc_type,
                )
            )

        # Check properties
        # Find all (pset, prop) keys for this element across base and target
        element_prop_keys = set()
        for k in base_props_map:
            if k[0] == guid:
                element_prop_keys.add((k[1], k[2]))
        for k in target_props_map:
            if k[0] == guid:
                element_prop_keys.add((k[1], k[2]))

        for pset_name, prop_name in sorted(element_prop_keys):
            old_val = base_props_map.get((guid, pset_name, prop_name))
            new_val = target_props_map.get((guid, pset_name, prop_name))

            # Normalize values for comparison
            old_s = "" if old_val is None else str(old_val).strip()
            new_s = "" if new_val is None else str(new_val).strip()

            if old_s != new_s:
                prop_diffs.append(
                    PropertyDiffItem(
                        pset_name=pset_name,
                        property_name=prop_name,
                        old_value=old_val,
                        new_value=new_val,
                    )
                )

        if prop_diffs:
            changed_count += 1
            elements_diff.append(
                ElementDiffItem(
                    global_id=guid,
                    ifc_type=te.ifc_type,
                    name=te.name,
                    change_type="changed",
                    property_diffs=prop_diffs,
                )
            )
        else:
            unchanged_count += 1
            elements_diff.append(
                ElementDiffItem(
                    global_id=guid,
                    ifc_type=te.ifc_type,
                    name=te.name,
                    change_type="unchanged",
                    property_diffs=[],
                )
            )

    summary = ModelComparisonSummary(
        total_base=len(base_elements),
        total_target=len(target_elements),
        added=len(added_guids),
        removed=len(removed_guids),
        changed=changed_count,
        unchanged=unchanged_count,
    )

    carbon_diff: Optional[Dict[str, Any]] = None
    try:
        from app.carbon import compare_carbon

        carbon_diff = compare_carbon(db, base_model_id, target_model_id)
    except Exception:  # noqa: BLE001
        carbon_diff = None

    return ModelComparisonResponse(
        base_model={
            "id": base_model.id,
            "name": base_model.name,
            "filename": base_model.filename,
            "version": base_model.version,
            "created_at": base_model.created_at.isoformat(),
        },
        target_model={
            "id": target_model.id,
            "name": target_model.name,
            "filename": target_model.filename,
            "version": target_model.version,
            "created_at": target_model.created_at.isoformat(),
        },
        summary=summary,
        elements=elements_diff,
        carbon=carbon_diff,
    )


def export_comparison_excel(base_model_id: int, target_model_id: int, db: Session) -> io.BytesIO:
    """
    Generates a professionally styled Excel workbook (.xlsx) comparing two model versions.
    Contains Sheet 1 'Summary' and Sheet 2 'Differences'.
    """
    diff_data = compare_models(base_model_id, target_model_id, db)
    wb = openpyxl.Workbook()

    # Sheet 1: Summary
    ws_sum = wb.active
    ws_sum.title = "Comparison Summary"
    ws_sum.views.sheetView[0].showGridLines = True

    # Styling Palette
    c_header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    c_white_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
    c_title_font = Font(name="Segoe UI", size=15, bold=True, color="0F172A")
    c_section_font = Font(name="Segoe UI", size=11, bold=True, color="1E293B")
    c_data_font = Font(name="Segoe UI", size=10, color="000000")
    c_bold_font = Font(name="Segoe UI", size=10, bold=True, color="000000")

    fill_added = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")
    fill_removed = PatternFill(start_color="FFEBEE", end_color="FFEBEE", fill_type="solid")
    fill_changed = PatternFill(start_color="FFF8E1", end_color="FFF8E1", fill_type="solid")
    fill_unchanged = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")

    font_added = Font(name="Segoe UI", size=10, bold=True, color="2E7D32")
    font_removed = Font(name="Segoe UI", size=10, bold=True, color="C62828")
    font_changed = Font(name="Segoe UI", size=10, bold=True, color="E65100")

    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    # Title
    ws_sum["A1"] = "Masterplan Twin - Model Version Comparison"
    ws_sum["A1"].font = c_title_font
    ws_sum["A2"] = f"Generated on {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}"
    ws_sum["A2"].font = Font(name="Segoe UI", size=9, italic=True, color="64748B")

    # Metadata Table
    ws_sum["A4"] = "Model Metadata"
    ws_sum["A4"].font = c_section_font

    meta_headers = ["Attribute", "Base Model (v" + str(diff_data.base_model["version"]) + ")", "Target Model (v" + str(diff_data.target_model["version"]) + ")"]
    ws_sum.append([])
    ws_sum.append(meta_headers)
    meta_row_idx = 5
    for col_idx in range(1, 4):
        cell = ws_sum.cell(row=meta_row_idx, column=col_idx)
        cell.fill = c_header_fill
        cell.font = c_white_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    meta_rows = [
        ("Model ID", diff_data.base_model["id"], diff_data.target_model["id"]),
        ("Model Name", diff_data.base_model["name"], diff_data.target_model["name"]),
        ("File Name", diff_data.base_model["filename"], diff_data.target_model["filename"]),
        ("Version Number", f"v{diff_data.base_model['version']}", f"v{diff_data.target_model['version']}"),
        ("Creation Date", diff_data.base_model["created_at"][:19].replace("T", " "), diff_data.target_model["created_at"][:19].replace("T", " ")),
        ("Total Elements", diff_data.summary.total_base, diff_data.summary.total_target),
    ]

    for attr, b_val, t_val in meta_rows:
        ws_sum.append([attr, b_val, t_val])
        row_id = ws_sum.max_row
        for col_id in range(1, 4):
            cell = ws_sum.cell(row=row_id, column=col_id)
            cell.font = c_bold_font if col_id == 1 else c_data_font
            cell.border = thin_border

    # Metrics Summary Table
    ws_sum.append([])
    ws_sum.append(["Change Classification", "Element Count", "Share of Target (%)"])
    sum_header_row = ws_sum.max_row
    for col_idx in range(1, 4):
        cell = ws_sum.cell(row=sum_header_row, column=col_idx)
        cell.fill = c_header_fill
        cell.font = c_white_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    t_total = diff_data.summary.total_target or 1
    sum_rows = [
        ("Added Elements", diff_data.summary.added, f"{(diff_data.summary.added / t_total) * 100:.1f}%", fill_added, font_added),
        ("Removed Elements", diff_data.summary.removed, "N/A (removed)", fill_removed, font_removed),
        ("Changed Elements", diff_data.summary.changed, f"{(diff_data.summary.changed / t_total) * 100:.1f}%", fill_changed, font_changed),
        ("Unchanged Elements", diff_data.summary.unchanged, f"{(diff_data.summary.unchanged / t_total) * 100:.1f}%", fill_unchanged, c_data_font),
    ]

    for label, count, pct, fill, font in sum_rows:
        ws_sum.append([label, count, pct])
        row_id = ws_sum.max_row
        ws_sum.cell(row=row_id, column=1).font = font
        ws_sum.cell(row=row_id, column=1).fill = fill
        ws_sum.cell(row=row_id, column=2).font = font
        ws_sum.cell(row=row_id, column=2).fill = fill
        ws_sum.cell(row=row_id, column=3).font = c_data_font
        for col_id in range(1, 4):
            ws_sum.cell(row=row_id, column=col_id).border = thin_border

    for col in ws_sum.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws_sum.column_dimensions[get_column_letter(col[0].column)].width = max(max_len + 3, 14)

    # Sheet 2: Differences Detail
    ws_diff = wb.create_sheet(title="Differences")
    ws_diff.views.sheetView[0].showGridLines = True

    diff_headers = [
        "Change Type",
        "GlobalId",
        "IFC Class",
        "Element Name",
        "Property Set",
        "Property Name",
        f"Old Value (v{diff_data.base_model['version']})",
        f"New Value (v{diff_data.target_model['version']})",
    ]
    ws_diff.append(diff_headers)
    for col_idx in range(1, len(diff_headers) + 1):
        cell = ws_diff.cell(row=1, column=col_idx)
        cell.fill = c_header_fill
        cell.font = c_white_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for item in diff_data.elements:
        if item.change_type == "unchanged":
            continue

        c_fill = fill_added if item.change_type == "added" else (fill_removed if item.change_type == "removed" else fill_changed)
        c_font = font_added if item.change_type == "added" else (font_removed if item.change_type == "removed" else font_changed)

        if item.property_diffs:
            for pd in item.property_diffs:
                ws_diff.append([
                    item.change_type.upper(),
                    item.global_id,
                    item.ifc_type,
                    item.name or "",
                    pd.pset_name,
                    pd.property_name,
                    str(pd.old_value) if pd.old_value is not None else "",
                    str(pd.new_value) if pd.new_value is not None else "",
                ])
                row_id = ws_diff.max_row
                ws_diff.cell(row=row_id, column=1).fill = c_fill
                ws_diff.cell(row=row_id, column=1).font = c_font
                for c in range(1, len(diff_headers) + 1):
                    ws_diff.cell(row=row_id, column=c).border = thin_border
        else:
            ws_diff.append([
                item.change_type.upper(),
                item.global_id,
                item.ifc_type,
                item.name or "",
                "",
                "",
                "" if item.change_type == "added" else "Present",
                "Present" if item.change_type == "added" else "",
            ])
            row_id = ws_diff.max_row
            ws_diff.cell(row=row_id, column=1).fill = c_fill
            ws_diff.cell(row=row_id, column=1).font = c_font
            for c in range(1, len(diff_headers) + 1):
                ws_diff.cell(row=row_id, column=c).border = thin_border

    for col in ws_diff.columns:
        max_len = max(len(str(cell.value or "")) for cell in col[:150])  # sample up to 150 rows
        ws_diff.column_dimensions[get_column_letter(col[0].column)].width = max(min(max_len + 3, 40), 12)

    # Sheet 3: Embodied Carbon (A1-A3) per design version
    if diff_data.carbon:
        c = diff_data.carbon
        ws_c = wb.create_sheet("Embodied Carbon (A1-A3)")
        ws_c.append(["Embodied Carbon Comparison (A1–A3, indicative, not certified)"])
        ws_c["A1"].font = c_title_font
        ws_c.append([c.get("honesty_notice") or ""])
        ws_c.append([f"Sources: {c.get('source') or ''}"])
        ws_c.append([])
        c_headers = [
            "Material Category", "Unit",
            "Base Qty", "Target Qty", "Delta Qty",
            "Base kgCO2e", "Target kgCO2e", "Delta kgCO2e",
            "Factor Source",
        ]
        ws_c.append(c_headers)
        for cell in ws_c[ws_c.max_row]:
            cell.fill = c_header_fill
            cell.font = c_white_font
        for row in c.get("by_category") or []:
            ws_c.append([
                row["category"], row["unit"],
                row["base_quantity"], row["target_quantity"], row["delta_quantity"],
                row["base_kg_co2e"], row["target_kg_co2e"], row["delta_kg_co2e"],
                row.get("factor_source", ""),
            ])
        ws_c.append([
            "TOTAL", "", "", "", "",
            c["base"]["total_kg_co2e"], c["target"]["total_kg_co2e"], c["delta_kg_co2e"],
            f"Delta tonnes CO2e: {c['delta_tonnes_co2e']:+.3f}",
        ])
        for cell in ws_c[ws_c.max_row]:
            cell.font = c_bold_font
        ws_c.column_dimensions["A"].width = 32
        ws_c.column_dimensions["I"].width = 68

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf

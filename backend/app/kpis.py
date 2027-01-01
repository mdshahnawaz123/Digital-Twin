"""
Masterplan Twin - Phase M1: Management KPIs & Executive Analytics.

Pure functions that calculate trusted project KPIs across:
- Areas (Revit Areas vs Rooms, strictly kept separate)
- Units (Unit register breakdown by type, tower, level, key source)
- Sales (Counts, areas, percentages, and role-governed commercial value)
- Model Health (Deterministic scoring, issue counts by status/priority)
- Freshness (Upload timestamps, versions, age in days)
- Snapshots & Historical trend tracking
- Multi-sheet Excel and single-page A4 PDF report generation
"""

import io
import json
from datetime import datetime
from typing import Dict, Any, List, Optional
from collections import defaultdict

from sqlalchemy.orm import Session
from openpyxl import Workbook
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

from app.models import (
    Project,
    ModelFile,
    Element,
    PropertyRecord,
    ModelCheckResult,
    Issue,
    Unit,
    UnitCommercial,
    KPISnapshot,
)
from app.unit_rules import parking_bays
from app.auth import is_field_allowed_for_role


# ─────────────────────────────────────────────────────────────────────────────
# 1. CORE KPI CALCULATION (PURE FUNCTIONS)
# ─────────────────────────────────────────────────────────────────────────────

def calculate_model_health_score(errors: int, warnings: int) -> float:
    """
    Computes a normalized health score out of 100.0.
    Deductions: 2.5 points per error, 0.5 points per warning.
    Minimum score: 0.0, Maximum score: 100.0.
    """
    deduction = (errors * 2.5) + (warnings * 0.5)
    return round(max(0.0, min(100.0, 100.0 - deduction)), 1)


def calculate_project_kpis(
    db: Session,
    project_id: int,
    building: Optional[str] = None,
    storey: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Pure function that reads the database and computes the full management KPI payload.
    Filters by building and/or storey if provided.
    Masks commercial value fields if requesting role is not authorized.
    """
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise ValueError(f"Project {project_id} not found")

    can_see_price = is_field_allowed_for_role(role, "commercial", "price")

    # ─────────────────────────────────────────────────────────────────────────
    # A. Models & Freshness
    # ─────────────────────────────────────────────────────────────────────────
    models = db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True)).all()
    model_ids = [m.id for m in models]
    now_utc = datetime.utcnow()

    models_freshness: List[Dict[str, Any]] = []
    for m in models:
        created_at = m.created_at or now_utc
        age_days = round(max(0.0, (now_utc - created_at).total_seconds() / 86400.0), 1)
        models_freshness.append({
            "model_id": m.id,
            "filename": m.filename,
            "version": getattr(m, "version", 1) or 1,
            "uploaded_at": created_at.isoformat(),
            "age_days": age_days,
            "size_bytes": getattr(m, "filesize_bytes", 0) or 0,
        })

    # ─────────────────────────────────────────────────────────────────────────
    # B. Areas (Revit Areas vs Rooms - Kept Separate)
    # ─────────────────────────────────────────────────────────────────────────
    # Fetch spaces in this project
    space_query = db.query(Element).filter(
        Element.model_id.in_(model_ids) if model_ids else False,
        Element.ifc_type == "IfcSpace",
    )
    if building:
        space_query = space_query.filter(Element.building == building)
    if storey:
        space_query = space_query.filter(Element.storey == storey)

    bays = parking_bays(db, model_ids or [])
    spaces = [s for s in space_query.all() if (s.model_id, s.global_id) not in bays]
    space_guids = [s.global_id for s in spaces]

    # Fetch Category and Area properties
    props = []
    if model_ids and space_guids:
        props = (
            db.query(PropertyRecord)
            .filter(
                PropertyRecord.model_id.in_(model_ids),
                PropertyRecord.global_id.in_(space_guids),
            )
            .all()
        )

    prop_map: Dict[str, Dict[str, Any]] = defaultdict(dict)
    for p in props:
        key = f"{'Dimensions' if p.pset == 'PSet_Revit_Dimensions' else p.pset}.{p.name}"      # older Revit exports
        prop_map[p.global_id][key] = (p.value_text, p.value_num)

    rooms_count = 0
    rooms_total_area = 0.0
    rooms_by_building: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"count": 0, "area": 0.0})
    rooms_by_storey: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"count": 0, "area": 0.0})

    areas_count = 0
    areas_total_area = 0.0
    areas_by_scheme: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"count": 0, "area": 0.0})

    for s in spaces:
        p = prop_map.get(s.global_id, {})
        cat = p.get("Other.Category", (None, None))[0] or ""
        scheme = p.get("Other.Area Scheme", (None, None))[0] or p.get("Identity Data.Area Scheme", (None, None))[0] or "Gross Building"

        # Determine area from Dimensions.Area or Qto / NetFloorArea
        a_val = p.get("Dimensions.Area", (None, None))[1]
        if a_val is None:
            a_val = p.get("Qto_SpaceBaseQuantities.NetFloorArea", (None, None))[1]
        if a_val is None:
            a_val = p.get("Pset_SpaceCommon.NetFloorArea", (None, None))[1]
        area = float(a_val or 0.0)

        # Normalize huge mm² values if any
        if area > 50000.0:
            area = area / 1_000_000.0
        area = round(area, 2)

        if cat.strip().lower() == "areas":
            # Revit Area
            areas_count += 1
            areas_total_area += area
            areas_by_scheme[scheme]["count"] += 1
            areas_by_scheme[scheme]["area"] += area
        else:
            # Room
            rooms_count += 1
            rooms_total_area += area
            b_name = s.building or "Unassigned"
            st_name = s.storey or "Unassigned"
            rooms_by_building[b_name]["count"] += 1
            rooms_by_building[b_name]["area"] += area
            rooms_by_storey[st_name]["count"] += 1
            rooms_by_storey[st_name]["area"] += area

    rooms_total_area = round(rooms_total_area, 2)
    areas_total_area = round(areas_total_area, 2)

    # ─────────────────────────────────────────────────────────────────────────
    # C. Units & Commercial Sales
    # ─────────────────────────────────────────────────────────────────────────
    unit_query = db.query(Unit).filter(Unit.project_id == project_id)
    if building:
        unit_query = unit_query.filter(Unit.building == building)
    if storey:
        unit_query = unit_query.filter(Unit.storey == storey)

    all_units = unit_query.all()
    unit_keys = [u.unit_key for u in all_units]

    comm_records = (
        db.query(UnitCommercial)
        .filter(UnitCommercial.project_id == project_id, UnitCommercial.unit_key.in_(unit_keys))
        .all()
    ) if unit_keys else []
    comm_map = {c.unit_key: c for c in comm_records}

    total_units = len(all_units)
    total_saleable_area = 0.0
    total_internal_area = 0.0
    total_balcony_area = 0.0

    status_counts: Dict[str, int] = {"available": 0, "reserved": 0, "sold": 0, "blocked": 0, "no_status": 0}
    status_areas: Dict[str, float] = {"available": 0.0, "reserved": 0.0, "sold": 0.0, "blocked": 0.0, "no_status": 0.0}
    status_values: Dict[str, float] = {"available": 0.0, "reserved": 0.0, "sold": 0.0, "blocked": 0.0, "no_status": 0.0}

    by_type: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
        "count": 0, "total_area": 0.0, "internal_area": 0.0, "balcony_area": 0.0,
        "available": 0, "reserved": 0, "sold": 0, "blocked": 0, "no_status": 0,
        "value": 0.0
    })

    by_tower: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
        "building": "", "count": 0, "total_area": 0.0, "internal_area": 0.0, "balcony_area": 0.0,
        "available": 0, "reserved": 0, "sold": 0, "blocked": 0, "no_status": 0,
        "value": 0.0
    })

    by_level: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
        "storey": "", "building": "", "count": 0, "total_area": 0.0,
        "available": 0, "reserved": 0, "sold": 0, "blocked": 0, "no_status": 0,
        "value": 0.0
    })

    key_source_counts = {"model-explicit": 0, "model-inferred": 0, "excel": 0}
    key_source_areas = {"model-explicit": 0.0, "model-inferred": 0.0, "excel": 0.0}
    missing_data_count = 0

    for u in all_units:
        tot_a = u.total_area or 0.0
        int_a = u.internal_area or 0.0
        bal_a = u.balcony_area or 0.0

        total_saleable_area += tot_a
        total_internal_area += int_a
        total_balcony_area += bal_a

        # Key source tracking
        ks = u.key_source or "model-explicit"
        if ks in key_source_counts:
            key_source_counts[ks] += 1
            key_source_areas[ks] += tot_a
        else:
            key_source_counts["excel"] += 1
            key_source_areas["excel"] += tot_a

        if "missing" in (u.source_note or "").lower() or ks == "excel":
            missing_data_count += 1

        comm = comm_map.get(u.unit_key)
        st = (comm.status.lower() if comm and comm.status else "available")
        if st not in status_counts:
            st = "no_status"

        price = (comm.price if comm and comm.price is not None else 0.0)

        status_counts[st] += 1
        status_areas[st] += tot_a
        status_values[st] += price

        # By Type
        t_info = by_type[u.unit_type]
        t_info["count"] += 1
        t_info["total_area"] += tot_a
        t_info["internal_area"] += int_a
        t_info["balcony_area"] += bal_a
        t_info[st] += 1
        t_info["value"] += price

        # By Tower
        b_key = u.building or "Unknown Building"
        b_info = by_tower[b_key]
        b_info["building"] = b_key
        b_info["count"] += 1
        b_info["total_area"] += tot_a
        b_info["internal_area"] += int_a
        b_info["balcony_area"] += bal_a
        b_info[st] += 1
        b_info["value"] += price

        # By Level
        lvl_key = f"{u.building} · {u.storey}"
        l_info = by_level[lvl_key]
        l_info["storey"] = u.storey
        l_info["building"] = u.building
        l_info["count"] += 1
        l_info["total_area"] += tot_a
        l_info[st] += 1
        l_info["value"] += price

    total_saleable_area = round(total_saleable_area, 2)
    total_internal_area = round(total_internal_area, 2)
    total_balcony_area = round(total_balcony_area, 2)

    # Format status summary with percentages
    sales_summary: Dict[str, Any] = {}
    for st in ["available", "reserved", "sold", "blocked", "no_status"]:
        c = status_counts[st]
        a = round(status_areas[st], 2)
        pct_c = round((c / total_units * 100.0) if total_units > 0 else 0.0, 1)
        pct_a = round((a / total_saleable_area * 100.0) if total_saleable_area > 0 else 0.0, 1)

        item_dict: Dict[str, Any] = {
            "count": c,
            "area_m2": a,
            "pct_units": pct_c,
            "pct_area": pct_a,
        }
        if can_see_price:
            item_dict["value"] = round(status_values[st], 2)

        sales_summary[st] = item_dict

    sold_count = status_counts["sold"]
    sold_pct = round((sold_count / total_units * 100.0) if total_units > 0 else 0.0, 1)

    # ─────────────────────────────────────────────────────────────────────────
    # D. Model Health & BIM Quality Checks
    # ─────────────────────────────────────────────────────────────────────────
    checks = db.query(ModelCheckResult).filter(ModelCheckResult.project_id == project_id).all()
    check_errors = sum(1 for c in checks if c.severity == "error")
    check_warnings = sum(1 for c in checks if c.severity == "warning")
    check_infos = sum(1 for c in checks if c.severity == "info")
    project_health_score = calculate_model_health_score(check_errors, check_warnings)

    # Per-model health scores
    model_checks: Dict[int, Dict[str, int]] = defaultdict(lambda: {"errors": 0, "warnings": 0, "info": 0})
    for c in checks:
        if c.model_id:
            if c.severity == "error":
                model_checks[c.model_id]["errors"] += 1
            elif c.severity == "warning":
                model_checks[c.model_id]["warnings"] += 1
            elif c.severity == "info":
                model_checks[c.model_id]["info"] += 1

    per_model_health: List[Dict[str, Any]] = []
    for m in models:
        mc = model_checks.get(m.id, {"errors": 0, "warnings": 0, "info": 0})
        m_score = calculate_model_health_score(mc["errors"], mc["warnings"])
        per_model_health.append({
            "model_id": m.id,
            "filename": m.filename,
            "health_score": m_score,
            "errors": mc["errors"],
            "warnings": mc["warnings"],
            "info": mc["info"],
        })

    # Issues summary
    issues = db.query(Issue).filter(Issue.project_id == project_id).all()
    issues_by_status = {"open": 0, "in_progress": 0, "closed": 0}
    issues_by_priority = {"critical": 0, "high": 0, "normal": 0, "low": 0}
    for iss in issues:
        st = iss.status.lower() if iss.status else "open"
        if st in issues_by_status:
            issues_by_status[st] += 1
        else:
            issues_by_status["open"] += 1

        pr = iss.priority.lower() if iss.priority else "normal"
        if pr in issues_by_priority:
            issues_by_priority[pr] += 1
        else:
            issues_by_priority["normal"] += 1

    open_issues_total = issues_by_status["open"] + issues_by_status["in_progress"]

    # ─────────────────────────────────────────────────────────────────────────
    # E. Assembled Payload
    # ─────────────────────────────────────────────────────────────────────────
    payload: Dict[str, Any] = {
        "project_id": project.id,
        "project_name": project.name,
        "filter": {
            "building": building,
            "storey": storey,
        },
        "summary": {
            "total_units": total_units,
            "sold_units": sold_count,
            "sold_pct": sold_pct,
            "available_units": status_counts["available"],
            "reserved_units": status_counts["reserved"],
            "blocked_units": status_counts["blocked"],
            "total_saleable_area_m2": total_saleable_area,
            "total_rooms_count": rooms_count,
            "total_rooms_area_m2": rooms_total_area,
            "total_areas_count": areas_count,
            "total_areas_gfa_m2": areas_total_area,
            "model_health_score": project_health_score,
            "open_issues_count": open_issues_total,
            "missing_data_count": missing_data_count,
        },
        "areas": {
            "rooms": {
                "total_count": rooms_count,
                "total_area_m2": rooms_total_area,
                "by_building": [
                    {"building": b, "count": d["count"], "area_m2": round(d["area"], 2)}
                    for b, d in sorted(rooms_by_building.items())
                ],
                "by_storey": [
                    {"storey": s, "count": d["count"], "area_m2": round(d["area"], 2)}
                    for s, d in sorted(rooms_by_storey.items())
                ],
            },
            "revit_areas": {
                "total_count": areas_count,
                "total_area_m2": areas_total_area,
                "by_scheme": [
                    {"scheme": sch, "count": d["count"], "area_m2": round(d["area"], 2)}
                    for sch, d in sorted(areas_by_scheme.items())
                ],
            },
        },
        "units": {
            "total_count": total_units,
            "total_saleable_area_m2": total_saleable_area,
            "total_internal_area_m2": total_internal_area,
            "total_balcony_area_m2": total_balcony_area,
            "key_source_breakdown": {
                k: {"count": key_source_counts[k], "area_m2": round(key_source_areas[k], 2)}
                for k in ["model-explicit", "model-inferred", "excel"]
            },
            "by_type": [
                {
                    "unit_type": ut,
                    "count": td["count"],
                    "total_area_m2": round(td["total_area"], 2),
                    "internal_area_m2": round(td["internal_area"], 2),
                    "balcony_area_m2": round(td["balcony_area"], 2),
                    "available": td["available"],
                    "reserved": td["reserved"],
                    "sold": td["sold"],
                    "blocked": td["blocked"],
                    **({"value": round(td["value"], 2)} if can_see_price else {}),
                }
                for ut, td in sorted(by_type.items())
            ],
            "by_tower": [
                {
                    "building": bd["building"],
                    "count": bd["count"],
                    "total_area_m2": round(bd["total_area"], 2),
                    "available": bd["available"],
                    "reserved": bd["reserved"],
                    "sold": bd["sold"],
                    "blocked": bd["blocked"],
                    "sold_pct": round((bd["sold"] / bd["count"] * 100.0) if bd["count"] > 0 else 0.0, 1),
                    **({"value": round(bd["value"], 2)} if can_see_price else {}),
                }
                for b, bd in sorted(by_tower.items())
            ],
            "by_level": [
                {
                    "location": l,
                    "building": ld["building"],
                    "storey": ld["storey"],
                    "count": ld["count"],
                    "total_area_m2": round(ld["total_area"], 2),
                    "sold": ld["sold"],
                    "available": ld["available"],
                    **({"value": round(ld["value"], 2)} if can_see_price else {}),
                }
                for l, ld in sorted(by_level.items())
            ],
        },
        "sales": {
            "by_status": sales_summary,
            "sold_pct": sold_pct,
        },
        "health": {
            "score": project_health_score,
            "score_formula": "100.0 - (errors * 2.5 + warnings * 0.5)",
            "check_errors": check_errors,
            "check_warnings": check_warnings,
            "check_infos": check_infos,
            "per_model": per_model_health,
            "issues": {
                "total_open": open_issues_total,
                "by_status": issues_by_status,
                "by_priority": issues_by_priority,
            },
        },
        "freshness": {
            "models": models_freshness,
            "latest_upload": max((m["uploaded_at"] for m in models_freshness), default=None),
        },
    }

    # If allowed, include top-level commercial value numbers
    if can_see_price:
        tot_val = round(sum(status_values.values()), 2)
        sold_val = round(status_values["sold"], 2)
        avail_val = round(status_values["available"], 2)
        res_val = round(status_values["reserved"], 2)

        payload["summary"]["total_value"] = tot_val
        payload["summary"]["sold_value"] = sold_val
        payload["summary"]["available_value"] = avail_val
        payload["summary"]["reserved_value"] = res_val
        payload["summary"]["currency"] = "AED"
        payload["sales"]["total_value"] = tot_val
        payload["sales"]["currency"] = "AED"

    return payload


# ─────────────────────────────────────────────────────────────────────────────
# 2. KPI SNAPSHOTS & TREND TRACKING
# ─────────────────────────────────────────────────────────────────────────────

def create_kpi_snapshot(
    db: Session,
    project_id: int,
    taken_by: str = "system",
    reason: str = "manual",
    kpi_data: Optional[Dict[str, Any]] = None,
) -> KPISnapshot:
    """
    Persists an append-only snapshot of current project KPIs.
    """
    if kpi_data is None:
        # Full admin view stored in snapshot payload
        kpi_data = calculate_project_kpis(db, project_id, role="admin")

    snapshot = KPISnapshot(
        project_id=project_id,
        taken_at=datetime.utcnow(),
        taken_by=taken_by or "system",
        reason=reason,
        kpi_json=json.dumps(kpi_data),
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    return snapshot


def get_kpi_history(
    db: Session,
    project_id: int,
    metric: str = "sold_pct",
    building: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Returns timestamped history of a specific metric across snapshots.
    """
    snapshots = (
        db.query(KPISnapshot)
        .filter(KPISnapshot.project_id == project_id)
        .order_by(KPISnapshot.taken_at.asc())
        .all()
    )

    history: List[Dict[str, Any]] = []
    for s in snapshots:
        try:
            data = json.loads(s.kpi_json)
        except Exception:
            continue

        val = 0.0
        tot_units = data.get("summary", {}).get("total_units", 0)
        sold_units = data.get("summary", {}).get("sold_units", 0)

        if building:
            # Look up building in by_tower breakdown
            b_list = data.get("units", {}).get("by_tower", [])
            b_match = next((item for item in b_list if item.get("building") == building), None)
            if b_match:
                tot_units = b_match.get("count", 0)
                sold_units = b_match.get("sold", 0)
                val = b_match.get("sold_pct", 0.0) if metric == "sold_pct" else b_match.get("sold", 0)
        else:
            if metric == "sold_pct":
                val = data.get("summary", {}).get("sold_pct", 0.0)
            elif metric == "sold_count":
                val = sold_units
            elif metric == "total_units":
                val = tot_units
            elif metric == "model_health_score":
                val = data.get("summary", {}).get("model_health_score", 100.0)
            elif metric == "total_value":
                val = data.get("summary", {}).get("total_value", 0.0)

        history.append({
            "id": s.id,
            "taken_at": s.taken_at.isoformat() if s.taken_at else None,
            "taken_by": s.taken_by,
            "reason": s.reason,
            "metric": metric,
            "value": round(float(val), 2),
            "total_units": tot_units,
            "sold_units": sold_units,
        })

    return history


# ─────────────────────────────────────────────────────────────────────────────
# 3. EXCEL EXPORT (MULTI-SHEET WORKBOOK)
# ─────────────────────────────────────────────────────────────────────────────

def generate_kpis_excel(kpis: Dict[str, Any], role: Optional[str] = None) -> bytes:
    """
    Generates a comprehensive multi-sheet Excel file (.xlsx) matching API metrics.
    Completely omits commercial prices if requesting role is not authorized.
    """
    can_see_price = is_field_allowed_for_role(role, "commercial", "price")
    wb = Workbook()

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
    bold_font = Font(name="Segoe UI", size=10, bold=True)
    regular_font = Font(name="Segoe UI", size=10)
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    def style_table(ws, start_row, max_cols):
        for col in range(1, max_cols + 1):
            cell = ws.cell(row=start_row, column=col)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")

    # 1. Summary Sheet
    ws1 = wb.active
    ws1.title = "Summary"
    ws1.views.sheetView[0].showGridLines = True

    ws1.cell(row=1, column=1, value=f"{kpis['project_name']} - Executive KPI Summary").font = Font(name="Segoe UI", size=14, bold=True, color="0F172A")
    ws1.cell(row=2, column=1, value=f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}").font = Font(name="Segoe UI", size=9, italic=True, color="64748B")

    s = kpis.get("summary", {})
    summary_rows = [
        ("Total Units", s.get("total_units", 0)),
        ("Sold Units", s.get("sold_units", 0)),
        ("Sold Percentage", f"{s.get('sold_pct', 0.0)} %"),
        ("Available Units", s.get("available_units", 0)),
        ("Reserved Units", s.get("reserved_units", 0)),
        ("Blocked Units", s.get("blocked_units", 0)),
        ("Total Saleable Area", f"{s.get('total_saleable_area_m2', 0.0):,.2f} m²"),
        ("Revit Areas (GFA)", f"{s.get('total_areas_gfa_m2', 0.0):,.2f} m²"),
        ("Rooms Net Floor Area", f"{s.get('total_rooms_area_m2', 0.0):,.2f} m²"),
        ("Model Health Score", f"{s.get('model_health_score', 100.0)} / 100"),
        ("Open Issues", s.get("open_issues_count", 0)),
    ]
    if can_see_price and "total_value" in s:
        summary_rows.append(("Total Inventory Value", f"{s.get('total_value', 0.0):,.2f} {s.get('currency', 'AED')}"))
        summary_rows.append(("Sold Value", f"{s.get('sold_value', 0.0):,.2f} {s.get('currency', 'AED')}"))
        summary_rows.append(("Available Value", f"{s.get('available_value', 0.0):,.2f} {s.get('currency', 'AED')}"))

    for idx, (label, val) in enumerate(summary_rows, start=4):
        c1 = ws1.cell(row=idx, column=1, value=label)
        c1.font = bold_font
        c2 = ws1.cell(row=idx, column=2, value=val)
        c2.font = regular_font

    # 2. Sales by Status Sheet
    ws2 = wb.create_sheet(title="Sales by Status")
    ws2.views.sheetView[0].showGridLines = True
    headers_s2 = ["Status", "Unit Count", "Share (%)", "Total Area (m²)", "Area Share (%)"]
    if can_see_price:
        headers_s2.append("Total Value (AED)")

    for c_idx, h in enumerate(headers_s2, start=1):
        ws2.cell(row=1, column=c_idx, value=h)
    style_table(ws2, 1, len(headers_s2))

    sales_dict = kpis.get("sales", {}).get("by_status", {})
    row_idx = 2
    for st, sdata in sales_dict.items():
        ws2.cell(row=row_idx, column=1, value=st.capitalize()).font = bold_font
        ws2.cell(row=row_idx, column=2, value=sdata.get("count", 0)).font = regular_font
        ws2.cell(row=row_idx, column=3, value=sdata.get("pct_units", 0.0)).font = regular_font
        ws2.cell(row=row_idx, column=4, value=sdata.get("area_m2", 0.0)).font = regular_font
        ws2.cell(row=row_idx, column=5, value=sdata.get("pct_area", 0.0)).font = regular_font
        if can_see_price:
            ws2.cell(row=row_idx, column=6, value=sdata.get("value", 0.0)).font = regular_font
        row_idx += 1

    # 3. Units by Typology
    ws3 = wb.create_sheet(title="Units by Typology")
    ws3.views.sheetView[0].showGridLines = True
    headers_s3 = ["Typology", "Units", "Total Area (m²)", "Internal (m²)", "Balcony (m²)", "Available", "Reserved", "Sold", "Blocked"]
    if can_see_price:
        headers_s3.append("Total Value (AED)")

    for c_idx, h in enumerate(headers_s3, start=1):
        ws3.cell(row=1, column=c_idx, value=h)
    style_table(ws3, 1, len(headers_s3))

    types_list = kpis.get("units", {}).get("by_type", [])
    row_idx = 2
    for item in types_list:
        ws3.cell(row=row_idx, column=1, value=item["unit_type"]).font = bold_font
        ws3.cell(row=row_idx, column=2, value=item["count"]).font = regular_font
        ws3.cell(row=row_idx, column=3, value=item["total_area_m2"]).font = regular_font
        ws3.cell(row=row_idx, column=4, value=item["internal_area_m2"]).font = regular_font
        ws3.cell(row=row_idx, column=5, value=item["balcony_area_m2"]).font = regular_font
        ws3.cell(row=row_idx, column=6, value=item["available"]).font = regular_font
        ws3.cell(row=row_idx, column=7, value=item["reserved"]).font = regular_font
        ws3.cell(row=row_idx, column=8, value=item["sold"]).font = regular_font
        ws3.cell(row=row_idx, column=9, value=item["blocked"]).font = regular_font
        if can_see_price:
            ws3.cell(row=row_idx, column=10, value=item.get("value", 0.0)).font = regular_font
        row_idx += 1

    # 4. Units by Tower & Level
    ws4 = wb.create_sheet(title="Units by Tower")
    ws4.views.sheetView[0].showGridLines = True
    headers_s4 = ["Tower / Building", "Total Units", "Saleable Area (m²)", "Available", "Reserved", "Sold", "Blocked", "Sold (%)"]
    if can_see_price:
        headers_s4.append("Total Value (AED)")

    for c_idx, h in enumerate(headers_s4, start=1):
        ws4.cell(row=1, column=c_idx, value=h)
    style_table(ws4, 1, len(headers_s4))

    tower_list = kpis.get("units", {}).get("by_tower", [])
    row_idx = 2
    for t in tower_list:
        ws4.cell(row=row_idx, column=1, value=t["building"]).font = bold_font
        ws4.cell(row=row_idx, column=2, value=t["count"]).font = regular_font
        ws4.cell(row=row_idx, column=3, value=t["total_area_m2"]).font = regular_font
        ws4.cell(row=row_idx, column=4, value=t["available"]).font = regular_font
        ws4.cell(row=row_idx, column=5, value=t["reserved"]).font = regular_font
        ws4.cell(row=row_idx, column=6, value=t["sold"]).font = regular_font
        ws4.cell(row=row_idx, column=7, value=t["blocked"]).font = regular_font
        ws4.cell(row=row_idx, column=8, value=t["sold_pct"]).font = regular_font
        if can_see_price:
            ws4.cell(row=row_idx, column=9, value=t.get("value", 0.0)).font = regular_font
        row_idx += 1

    # 5. Areas & Schemes
    ws5 = wb.create_sheet(title="Areas & Schemes")
    ws5.views.sheetView[0].showGridLines = True
    ws5.cell(row=1, column=1, value="Revit Area Schemes (GFA)").font = bold_font
    headers_s5a = ["Area Scheme", "Polygon Count", "Total Area (m²)"]
    for c_idx, h in enumerate(headers_s5a, start=1):
        ws5.cell(row=2, column=c_idx, value=h)
    style_table(ws5, 2, len(headers_s5a))

    schemes = kpis.get("areas", {}).get("revit_areas", {}).get("by_scheme", [])
    row_idx = 3
    for sch in schemes:
        ws5.cell(row=row_idx, column=1, value=sch["scheme"]).font = regular_font
        ws5.cell(row=row_idx, column=2, value=sch["count"]).font = regular_font
        ws5.cell(row=row_idx, column=3, value=sch["area_m2"]).font = regular_font
        row_idx += 1

    # 6. Model Health & Issues
    ws6 = wb.create_sheet(title="Model Health")
    ws6.views.sheetView[0].showGridLines = True
    headers_s6 = ["Model File", "Health Score", "Errors", "Warnings", "Info"]
    for c_idx, h in enumerate(headers_s6, start=1):
        ws6.cell(row=1, column=c_idx, value=h)
    style_table(ws6, 1, len(headers_s6))

    models_health = kpis.get("health", {}).get("per_model", [])
    row_idx = 2
    for mh in models_health:
        ws6.cell(row=row_idx, column=1, value=mh["filename"]).font = bold_font
        ws6.cell(row=row_idx, column=2, value=mh["health_score"]).font = regular_font
        ws6.cell(row=row_idx, column=3, value=mh["errors"]).font = regular_font
        ws6.cell(row=row_idx, column=4, value=mh["warnings"]).font = regular_font
        ws6.cell(row=row_idx, column=5, value=mh["info"]).font = regular_font
        row_idx += 1

    # Auto-fit column widths across sheets
    for ws in [ws1, ws2, ws3, ws4, ws5, ws6]:
        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ─────────────────────────────────────────────────────────────────────────────
# 4. SINGLE-PAGE A4 PDF REPORT (REPORTLAB)
# ─────────────────────────────────────────────────────────────────────────────

def generate_kpis_pdf(kpis: Dict[str, Any], role: Optional[str] = None) -> bytes:
    """
    Generates a high-quality, professional 1-page A4 PDF summary.
    Strictly omits commercial prices if the requesting role is not authorized.
    """
    can_see_price = is_field_allowed_for_role(role, "commercial", "price")
    buf = io.BytesIO()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=18,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "DocSubtitle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#64748b"),
        spaceAfter=10,
    )
    section_style = ParagraphStyle(
        "SectionHeading",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#1e293b"),
        spaceBefore=6,
        spaceAfter=4,
    )
    cell_style = ParagraphStyle(
        "TableCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7.5,
        leading=9.5,
        textColor=colors.HexColor("#1e293b"),
    )
    cell_bold = ParagraphStyle(
        "TableCellBold",
        parent=cell_style,
        fontName="Helvetica-Bold",
    )
    cell_header = ParagraphStyle(
        "TableHeader",
        parent=cell_style,
        fontName="Helvetica-Bold",
        textColor=colors.white,
    )

    elements = []

    # Title Banner
    proj_name = kpis.get("project_name", "Masterplan Project")
    elements.append(Paragraph(f"<b>MASTERPLAN TWIN</b> · {proj_name.upper()} EXECUTIVE DASHBOARD", title_style))
    elements.append(Paragraph(f"Generated {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')} · Deterministic BIM & Sales Analytics", subtitle_style))

    # KPI Top Grid (Cards Table)
    s = kpis.get("summary", {})
    tot_u = s.get("total_units", 0)
    sold_pct = s.get("sold_pct", 0.0)
    avail_u = s.get("available_units", 0)
    tot_area = s.get("total_saleable_area_m2", 0.0)
    gfa = s.get("total_areas_gfa_m2", 0.0)
    h_score = s.get("model_health_score", 100.0)
    open_iss = s.get("open_issues_count", 0)

    cards_data = [
        [
            Paragraph("<b>TOTAL UNITS</b>", cell_bold),
            Paragraph("<b>SOLD RATIO</b>", cell_bold),
            Paragraph("<b>AVAILABLE</b>", cell_bold),
            Paragraph("<b>SALEABLE GSA</b>", cell_bold),
            Paragraph("<b>HEALTH SCORE</b>", cell_bold),
        ],
        [
            Paragraph(f"<font size=12><b>{tot_u}</b></font>", cell_style),
            Paragraph(f"<font size=12 color='#2563eb'><b>{sold_pct}%</b></font>", cell_style),
            Paragraph(f"<font size=12 color='#16a34a'><b>{avail_u}</b></font>", cell_style),
            Paragraph(f"<font size=11><b>{tot_area:,.0f} m²</b></font>", cell_style),
            Paragraph(f"<font size=12 color='#0284c7'><b>{h_score}/100</b></font>", cell_style),
        ],
    ]

    t_cards = Table(cards_data, colWidths=[104, 104, 104, 104, 104])
    t_cards.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#cbd5e1")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(t_cards)
    elements.append(Spacer(1, 8))

    # Sales by Status Breakdown
    elements.append(Paragraph("<b>Sales Inventory Status</b>", section_style))
    sales_headers = [Paragraph("Status", cell_header), Paragraph("Units", cell_header), Paragraph("Units %", cell_header), Paragraph("Area (m²)", cell_header), Paragraph("Area %", cell_header)]
    if can_see_price:
        sales_headers.append(Paragraph("Inventory Value (AED)", cell_header))

    sales_rows = [sales_headers]
    for st, sdata in kpis.get("sales", {}).get("by_status", {}).items():
        row = [
            Paragraph(st.capitalize(), cell_bold),
            Paragraph(str(sdata.get("count", 0)), cell_style),
            Paragraph(f"{sdata.get('pct_units', 0.0)}%", cell_style),
            Paragraph(f"{sdata.get('area_m2', 0.0):,.1f}", cell_style),
            Paragraph(f"{sdata.get('pct_area', 0.0)}%", cell_style),
        ]
        if can_see_price:
            v = sdata.get("value", 0.0)
            row.append(Paragraph(f"{v:,.0f} AED", cell_style))
        sales_rows.append(row)

    col_w_sales = [80, 50, 55, 75, 60, 200] if can_see_price else [104, 104, 104, 104, 104]
    t_sales = Table(sales_rows, colWidths=col_w_sales[:len(sales_headers)])
    t_sales.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    elements.append(t_sales)
    elements.append(Spacer(1, 8))

    # Towers & Buildings Table (Sample top 8 to stay strictly 1 page)
    elements.append(Paragraph("<b>Building & Tower Breakdown</b>", section_style))
    tower_headers = [Paragraph("Building / Tower", cell_header), Paragraph("Units", cell_header), Paragraph("Saleable Area", cell_header), Paragraph("Avail", cell_header), Paragraph("Sold", cell_header), Paragraph("Sold %", cell_header)]
    if can_see_price:
        tower_headers.append(Paragraph("Value (AED)", cell_header))

    t_rows = [tower_headers]
    all_towers = kpis.get("units", {}).get("by_tower", [])
    display_towers = all_towers[:8]  # Limit to 8 rows for clean 1-page fit
    for tw in display_towers:
        row = [
            Paragraph(tw["building"], cell_bold),
            Paragraph(str(tw["count"]), cell_style),
            Paragraph(f"{tw['total_area_m2']:,.1f} m²", cell_style),
            Paragraph(str(tw["available"]), cell_style),
            Paragraph(str(tw["sold"]), cell_style),
            Paragraph(f"{tw['sold_pct']}%", cell_style),
        ]
        if can_see_price:
            row.append(Paragraph(f"{tw.get('value', 0.0):,.0f} AED", cell_style))
        t_rows.append(row)

    col_w_towers = [130, 45, 75, 45, 45, 50, 130] if can_see_price else [140, 60, 110, 70, 70, 70]
    t_towers = Table(t_rows, colWidths=col_w_towers[:len(tower_headers)])
    t_towers.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    elements.append(t_towers)
    elements.append(Spacer(1, 8))

    # Areas & Quality Footnote Table
    foot_headers = [Paragraph("Gross Spatial Areas (GFA vs Rooms)", cell_header), Paragraph("BIM Data Quality & Freshness", cell_header)]
    rev_areas = kpis.get("areas", {}).get("revit_areas", {}).get("total_area_m2", 0.0)
    room_areas = kpis.get("areas", {}).get("rooms", {}).get("total_area_m2", 0.0)
    chk_err = kpis.get("health", {}).get("check_errors", 0)
    chk_warn = kpis.get("health", {}).get("check_warnings", 0)
    latest_up = kpis.get("freshness", {}).get("latest_upload") or "N/A"

    foot_data = [
        foot_headers,
        [
            Paragraph(f"• Revit Areas GFA: <b>{rev_areas:,.1f} m²</b> ({kpis.get('areas', {}).get('revit_areas', {}).get('total_count', 0)} polygons)<br/>• Rooms Net Floor Area: <b>{room_areas:,.1f} m²</b> ({kpis.get('areas', {}).get('rooms', {}).get('total_count', 0)} spaces)<br/>• Separate datasets: zero double-counting applied.", cell_style),
            Paragraph(f"• BIM Quality Score: <b>{h_score}/100</b> ({chk_err} errors, {chk_warn} warnings)<br/>• Open Issues / BCF: <b>{open_iss}</b> active items<br/>• Latest Model Ingest: <b>{latest_up[:10]}</b>", cell_style),
        ]
    ]
    t_foot = Table(foot_data, colWidths=[260, 260])
    t_foot.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#475569")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#f8fafc")),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    elements.append(t_foot)

    doc.build(elements)
    return buf.getvalue()

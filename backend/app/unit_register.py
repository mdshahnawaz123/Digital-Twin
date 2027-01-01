"""Masterplan Twin - Unit Register & Commercial Data Service (Step S1).

Implements:
- Three unit sources: 'model-explicit' > 'excel' > 'model-inferred'
- Explicit unit extraction from model spaces (a large project's tower, Townhouses, and general IFC fixtures)
- Inferred geometry matching (Floors 4-9)
- Balcony explicit key matching (no geometric balcony assignment)
- Excel schedule merging with conflict detection (type mismatch, area > 1 m2)
- Rejection of placeholder '<FILL' rows and empty unit keys
- Commercial data import (preview mode memory-only vs commit mode DB upsert)
- Role-based field masking (viewer role hides price and notes)
- Availability matrix aggregation and Excel export
- Normalized sort key computation without altering original unit_key
"""
from __future__ import annotations

import csv
import logging
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Union

import openpyxl
from fastapi import HTTPException
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import is_field_allowed_for_role
from app.models import (
    Element,
    ModelFile,
    Project,
    PropertyRecord as Property,
    SpatialStructure,
    Unit,
    UnitCommercial,
    CommercialImport,
)


def _snapshot(db: Session, project_id: int, taken_by: str, reason: str) -> Optional[str]:
    """Write a KPI snapshot after a register rebuild / commercial commit. A failure never undoes the import, but it
    is logged and returned to the caller (never swallowed silently)."""
    try:
        from app.kpis import create_kpi_snapshot

        create_kpi_snapshot(db, project_id, taken_by=taken_by, reason=reason)
        return None
    except Exception as e:  # noqa: BLE001 - reported, not hidden
        db.rollback()
        logging.getLogger("masterplan").exception("KPI snapshot failed (project %s, %s)", project_id, reason)
        return f"{type(e).__name__}: {e}"


NO_STATUS = "no_status"  # a unit without commercial data is never shown as "available"


def compute_sort_key(building: str, storey: str, unit_key: str) -> str:
    """Computes a normalized sort key (tower, level, unit number) for stacking plans.

    Never modifies unit_key. Examples:
    - 'Building 1 (Tower 5)', 'TOWER 5 - 2nd-FFL', 'T5-02-005' -> 'T05_L02_U0005'
    - 'Building 1 (Tower 5)', 'TOWER 5 - 10th-FFL', 'T5-10-1001' -> 'T05_L10_U1001'
    - 'Building 11', 'GROUND FLOOR', 'Building 11' -> 'B0011_L00_U0001'
    - 'Building A', 'Level 1', 'Unit 101' -> 'BA_L01_U0101'
    """
    b_str = (building or "").strip()
    s_str = (storey or "").strip()
    u_str = (unit_key or "").strip()

    # 1. Tower / Building prefix
    m_tower = re.search(r"tower\s*(\d+)", b_str, re.IGNORECASE)
    m_bldg_num = re.search(r"building\s*(\d+)", b_str, re.IGNORECASE)
    m_villa = re.search(r"villa\s*(\d+)", b_str, re.IGNORECASE)

    if m_tower:
        t_num = int(m_tower.group(1))
        b_key = f"T{t_num:02d}"
    elif m_villa:
        v_num = int(m_villa.group(1))
        b_key = f"V{v_num:02d}"
    elif m_bldg_num:
        b_num = int(m_bldg_num.group(1))
        b_key = f"B{b_num:04d}"
    elif "Building A" in b_str:
        b_key = "BA"
    elif "Building B" in b_str:
        b_key = "BB"
    elif "Building C" in b_str:
        b_key = "BC"
    else:
        # alphanumeric slug
        clean = re.sub(r"[^A-Za-z0-9]", "", b_str).upper()
        b_key = clean[:6] if clean else "BLDG0"

    # 2. Level / Storey prefix
    m_lvl = re.search(r"(?:level|fl|floor|ffl)\s*[-_]?\s*(\d+)", s_str, re.IGNORECASE)
    m_ord = re.search(r"(\d+)(?:st|nd|rd|th)[-_ ]*ffl", s_str, re.IGNORECASE)
    if m_ord:
        l_num = int(m_ord.group(1))
        l_key = f"L{l_num:02d}"
    elif m_lvl:
        l_num = int(m_lvl.group(1))
        l_key = f"L{l_num:02d}"
    elif "ground" in s_str.lower() or "00." in s_str:
        l_key = "L00"
    elif "basement" in s_str.lower() or "b1" in s_str.lower():
        l_key = "B01"
    elif "roof" in s_str.lower() or "rf" in s_str.lower():
        l_key = "L99"
    else:
        m_any_num = re.search(r"\d+", s_str)
        l_key = f"L{int(m_any_num.group(0)):02d}" if m_any_num else "L00"

    # 3. Unit number suffix
    # e.g. T5-02-005 -> 005; T5-10-1001 -> 1001; Unit 101 -> 101; Building 11 -> 0011
    m_unit = re.search(r"(\d+)$", u_str)
    if m_unit:
        u_num = int(m_unit.group(1))
        u_key = f"U{u_num:04d}"
    else:
        clean_u = re.sub(r"[^A-Za-z0-9]", "", u_str).upper()
        u_key = f"U{clean_u[:6]}" if clean_u else "U0000"

    return f"{b_key}_{l_key}_{u_key}"


def _norm_header(h: str) -> str:
    """'Building (tower)' -> 'building', 'Internal Area m2' -> 'internal_area_m2' (the Excel template's headers)."""
    h = re.sub(r"\s*\(.*?\)", "", h or "").strip().lower()
    return re.sub(r"\s+", "_", h)


def open_workbook(data: bytes):
    """An Excel workbook, or a plain message when the file is something else (answered with 400, not as a server error)."""
    try:
        return openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception as e:
        raise HTTPException(status_code=400, detail="This is not a readable Excel file (.xlsx). Save it again from Excel, or as CSV.") from e


def parse_tabular_file(file_bytes: bytes, filename: str) -> List[Dict[str, Any]]:
    """Parses CSV or Excel file bytes into a list of row dicts with normalized keys."""
    fname_lower = filename.lower()
    rows: List[Dict[str, Any]] = []

    if fname_lower.endswith(".csv"):
        text = file_bytes.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames:
            normalized_keys = {k: _norm_header(k) for k in reader.fieldnames if k}
            for raw_row in reader:
                row_dict = {}
                for k, v in raw_row.items():
                    if k in normalized_keys:
                        row_dict[normalized_keys[k]] = (v.strip() if v is not None else "")
                if any(row_dict.values()):
                    rows.append(row_dict)
    else:
        wb = open_workbook(file_bytes)
        # Select Units or Commercial or first sheet
        ws = None
        for sname in ["Units", "Commercial", "Availability"]:
            if sname in wb.sheetnames:
                ws = wb[sname]
                break
        if ws is None:
            ws = wb.active

        headers: List[str] = []
        for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
            if row_idx == 1:
                headers = [_norm_header(str(cell)) if cell is not None else f"col_{c_idx}" for c_idx, cell in enumerate(row)]
                continue
            if not any(cell is not None for cell in row):
                continue
            row_dict = {}
            for col_idx, cell in enumerate(row):
                if col_idx < len(headers):
                    val = cell
                    if val is not None and isinstance(val, str):
                        val = val.strip()
                    row_dict[headers[col_idx]] = val
            if any(v is not None and v != "" for v in row_dict.values()):
                rows.append(row_dict)

    return rows


def build_unit_register(db: Session, project_id: int) -> Dict[str, Any]:
    """Rebuilds the model-derived part of the unit register, using the project's unit mapping (app/unit_rules.py).

    Precedence per unit key: model-explicit > excel > model-inferred.
    - model-explicit replaces an Excel row with the same key (the room geometry now exists); a differing type or
      area (> 1 m²) is reported as a conflict, the commercial data (keyed by unit_key) is kept.
    - an Excel row wins over a model-inferred unit; the inferred rooms are kept on it for 3D display.
    - Excel-only units are left untouched.
    """
    from app.unit_rules import compute_units, load_mapping

    mapping, mapping_source = load_mapping(db, project_id)
    result = compute_units(db, project_id, mapping)
    model_units = result["units"]
    # The same unit key can come from two models (e.g. the architecture and the interiors IFC of one building both
    # carry the rooms). One unit per key: explicit keys win over inferred ones, then the one with more rooms.
    best: Dict[str, Dict[str, Any]] = {}
    duplicate_keys: List[str] = []
    for mu in model_units:
        cur = best.get(mu["unit_key"])
        if cur is None:
            best[mu["unit_key"]] = mu
            continue
        duplicate_keys.append(mu["unit_key"])
        rank = lambda u: (u["key_source"] == "model-explicit", len(u.get("member_element_guids") or []))  # noqa: E731
        if rank(mu) > rank(cur):
            best[mu["unit_key"]] = mu
    model_units = list(best.values())

    excel_units = {u.unit_key: u for u in db.query(Unit).filter(Unit.project_id == project_id,
                                                                  Unit.key_source == "excel").all()}
    conflicts: List[Dict[str, Any]] = []
    replaced_excel: List[str] = []
    excel_over_inferred: List[str] = []

    # concept homes (from REA Spacio, api/concepts.py) survive a rebuild like Excel rows; a modelled unit with the
    # same key replaces the concept home below (the real geometry now exists)
    db.query(Unit).filter(Unit.project_id == project_id, Unit.key_source.notin_(("excel", "concept"))).delete(synchronize_session=False)
    model_keys = {mu["unit_key"] for mu in model_units}
    if model_keys:
        db.query(Unit).filter(Unit.project_id == project_id, Unit.key_source == "concept",
                              Unit.unit_key.in_(model_keys)).delete(synchronize_session=False)

    for mu in model_units:
        key = mu["unit_key"]
        ex = excel_units.get(key)
        if ex is not None and mu["key_source"] == "model-explicit":
            if (ex.unit_type or "").strip().lower() != (mu["unit_type"] or "").strip().lower() or \
                    abs((ex.total_area or 0) - mu["total_area"]) > 1.0:
                conflicts.append({"unit_key": key, "resolution": "model-explicit replaced the Excel row",
                                  "excel_values": {"unit_type": ex.unit_type, "total_area": ex.total_area},
                                  "model_values": {"unit_type": mu["unit_type"], "total_area": mu["total_area"]}})
            db.delete(ex)
            db.flush()
            replaced_excel.append(key)
        elif ex is not None and mu["key_source"] == "model-inferred":
            ex.member_element_guids = json.dumps(mu["member_element_guids"])
            ex.model_id = mu["model_id"]
            ex.source_note = f"Excel schedule (rooms {mu['source_note']})"
            ex.updated_at = datetime.utcnow()
            excel_over_inferred.append(key)
            continue
        db.add(Unit(
            project_id=project_id,
            unit_key=key,
            sort_key=compute_sort_key(mu["building"], mu["storey"], key),
            building=mu["building"],
            storey=mu["storey"],
            unit_type=mu["unit_type"],
            internal_area=mu["internal_area"],
            balcony_area=mu["balcony_area"],
            total_area=mu["total_area"],
            key_source=mu["key_source"],
            source_note=mu["source_note"],
            model_id=mu["model_id"],
            member_element_guids=json.dumps(mu["member_element_guids"]),
        ))
    db.commit()

    total = db.query(Unit).filter(Unit.project_id == project_id).count()
    excel_count = db.query(Unit).filter(Unit.project_id == project_id, Unit.key_source == "excel").count()

    # Keep the last rebuild's findings (missing units, unattached balconies) for the data-health page
    try:
        from app.config import settings

        out = settings.data_dir / "unit_register" / f"{project_id}_last_rebuild.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"rebuilt_at": datetime.utcnow().isoformat(), "missing": result["missing"],
                                   "unassigned_balconies": result["unassigned_balconies"],
                                   "counts": result["counts"]}), encoding="utf-8")
    except OSError:
        logging.getLogger("masterplan").exception("could not save the last register rebuild report")
    snapshot_error = _snapshot(db, project_id, "system", "register-rebuild")

    return {
        "status": "success",
        "mapping": mapping_source,
        "total_units": total,
        "explicit_count": result["counts"]["model-explicit"],
        "inferred_count": result["counts"]["model-inferred"] - len(excel_over_inferred),
        "excel_count": excel_count,
        "missing_count": len(result["missing"]),
        "missing": result["missing"],
        "unassigned_balconies": result["unassigned_balconies"],
        "conflicts": conflicts,
        "replaced_excel": replaced_excel,
        "excel_over_inferred": excel_over_inferred,
        "rooms_total": result["counts"]["rooms_total"],
        "rooms_in_units": result["counts"]["rooms_in_units"],
        "snapshot_error": snapshot_error,
        "duplicate_keys": sorted(set(duplicate_keys)),  # same unit key in two models: one unit kept
    }


def merge_excel_schedule(
    db: Session,
    project_id: int,
    file_bytes: bytes,
    filename: str,
) -> Dict[str, Any]:
    """Merges an Excel or CSV unit schedule with priority: model-explicit > excel > model-inferred.

    Rules:
    - Rejects rows where unit_key starts with '<FILL' or is empty.
    - model-explicit units take priority for geometry/areas; conflicts (different type or area > 1 m2) are logged.
    - model-inferred units are overridden by the Excel schedule.
    - New units are added as Excel-only units (key_source='excel', source_note='no room geometry – from Excel schedule').
    """
    rows = parse_tabular_file(file_bytes, filename)
    if not rows:
        return {"status": "error", "message": "File is empty or could not be parsed."}

    # Fetch all current units for project
    existing_units = db.query(Unit).filter(Unit.project_id == project_id).all()
    unit_map: Dict[str, Unit] = {u.unit_key: u for u in existing_units}

    rows_total = len(rows)
    rejected_rows: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    overridden_inferred: List[str] = []
    added_excel_only: List[str] = []
    explicit_preserved: List[str] = []

    for r_idx, row in enumerate(rows, start=2):
        raw_key = (
            row.get("unit_key")
            or row.get("unit_id")
            or row.get("unit")
            or row.get("key")
            or ""
        )
        unit_key = str(raw_key).strip()

        # Rule 3: Reject rows whose unit_key starts with '<FILL' or is empty
        if not unit_key or unit_key.startswith("<FILL") or "<fill" in unit_key.lower():
            rejected_rows.append({"row": r_idx, "unit_key": unit_key, "reason": "Placeholder or empty unit key"})
            continue

        building = str(row.get("building") or row.get("tower") or "Tower").strip()
        storey = str(row.get("level") or row.get("storey") or "Level 1").strip()
        unit_type = str(row.get("unit_type") or row.get("typology") or row.get("type") or "Residential").strip()

        try:
            int_area = float(row.get("internal_area_m2") or row.get("internal_area") or 0.0)
        except (ValueError, TypeError):
            int_area = 0.0

        try:
            balc_area = float(row.get("balcony_area_m2") or row.get("balcony_area") or 0.0)
        except (ValueError, TypeError):
            balc_area = 0.0

        try:
            tot_area = float(row.get("total_area_m2") or row.get("total_area") or (int_area + balc_area))
        except (ValueError, TypeError):
            tot_area = int_area + balc_area

        if unit_key in unit_map:
            current_unit = unit_map[unit_key]
            if current_unit.key_source == "model-explicit":
                # Priority: model-explicit > excel. Check conflicts:
                type_mismatch = current_unit.unit_type.strip().lower() != unit_type.strip().lower()
                area_mismatch = abs(current_unit.total_area - tot_area) > 1.0

                if type_mismatch or area_mismatch:
                    conflicts.append({
                        "unit_key": unit_key,
                        "conflict_types": (
                            ["typology"] if type_mismatch and not area_mismatch
                            else ["area"] if area_mismatch and not type_mismatch
                            else ["typology", "area"]
                        ),
                        "model_values": {
                            "unit_type": current_unit.unit_type,
                            "total_area": current_unit.total_area,
                        },
                        "excel_values": {
                            "unit_type": unit_type,
                            "total_area": tot_area,
                        },
                        "resolution": "Preserved model-explicit data as authoritative",
                    })
                explicit_preserved.append(unit_key)

            elif current_unit.key_source == "model-inferred":
                # Priority: excel > model-inferred. Excel overrides inferred units!
                current_unit.unit_type = unit_type
                current_unit.internal_area = round(int_area, 2)
                current_unit.balcony_area = round(balc_area, 2)
                current_unit.total_area = round(tot_area, 2)
                current_unit.key_source = "excel"
                current_unit.source_note = f"Excel schedule (rooms {current_unit.source_note or 'inferred'})"
                current_unit.updated_at = datetime.utcnow()
                overridden_inferred.append(unit_key)

            else:
                # Existing excel or concept unit update
                if current_unit.key_source == "concept":
                    current_unit.key_source = "excel"
                    current_unit.source_note = "no room geometry – from Excel schedule"
                current_unit.building = building
                current_unit.storey = storey
                current_unit.unit_type = unit_type
                current_unit.internal_area = round(int_area, 2)
                current_unit.balcony_area = round(balc_area, 2)
                current_unit.total_area = round(tot_area, 2)
                current_unit.sort_key = compute_sort_key(building, storey, unit_key)
                current_unit.updated_at = datetime.utcnow()
        else:
            # New Excel-only unit!
            new_u = Unit(
                project_id=project_id,
                unit_key=unit_key,
                sort_key=compute_sort_key(building, storey, unit_key),
                building=building,
                storey=storey,
                unit_type=unit_type,
                internal_area=round(int_area, 2),
                balcony_area=round(balc_area, 2),
                total_area=round(tot_area, 2),
                key_source="excel",
                source_note="no room geometry – from Excel schedule",
                model_id=None,
                member_element_guids="[]",
            )
            db.add(new_u)
            unit_map[unit_key] = new_u
            added_excel_only.append(unit_key)

    db.commit()

    return {
        "status": "success",
        "rows_total": rows_total,
        "rows_valid": rows_total - len(rejected_rows),
        "rejected_count": len(rejected_rows),
        "rejected_rows": rejected_rows,
        "conflicts_count": len(conflicts),
        "conflicts": conflicts,
        "overridden_inferred_count": len(overridden_inferred),
        "overridden_inferred": overridden_inferred,
        "added_excel_only_count": len(added_excel_only),
        "added_excel_only": added_excel_only,
        "explicit_preserved_count": len(explicit_preserved),
    }


def import_commercial_data(
    db: Session,
    project_id: int,
    file_bytes: bytes,
    filename: str,
    mode: str = "preview",
    user_name: str = "admin",
) -> Dict[str, Any]:
    """Imports commercial data (CSV or Excel) in PREVIEW or COMMIT mode.

    Validation rules:
    - Status must be one of: available | reserved | sold | blocked
    - Checks for unknown unit keys (not found in units table)
    - Checks for duplicate unit keys in file
    - Price must be valid numeric value (or None)
    In PREVIEW mode:
    - In-memory only! Never touches DB tables. Real-data evidence tests use preview mode.
    In COMMIT mode:
    - Upserts valid records into unit_commercial and records entry in commercial_imports.
    """
    file_sha256 = hashlib.sha256(file_bytes).hexdigest()
    rows = parse_tabular_file(file_bytes, filename)
    if not rows:
        return {"status": "error", "message": "File is empty or could not be parsed."}

    # Fetch registered unit keys for this project
    registered_units = db.query(Unit.unit_key).filter(Unit.project_id == project_id).all()
    known_keys = {u[0] for u in registered_units}

    allowed_statuses = {"available", "reserved", "sold", "blocked"}

    valid_rows: List[Dict[str, Any]] = []
    unknown_keys: List[str] = []
    duplicate_keys: List[str] = []
    invalid_statuses: List[Dict[str, Any]] = []
    invalid_prices: List[Dict[str, Any]] = []

    seen_keys: set = set()

    for idx, row in enumerate(rows, start=2):
        raw_key = (
            row.get("unit_key")
            or row.get("unit_id")
            or row.get("unit")
            or row.get("key")
            or ""
        )
        ukey = str(raw_key).strip()
        if not ukey or ukey.startswith("<FILL"):
            continue

        if ukey in seen_keys:
            duplicate_keys.append(ukey)
            continue
        seen_keys.add(ukey)

        if ukey not in known_keys:
            unknown_keys.append(ukey)
            continue  # never stored: the unit does not exist in the register

        raw_status = (
            row.get("status")
            or row.get("sales_status")
            or ""
        )
        status_val = str(raw_status).strip().lower()
        if status_val not in allowed_statuses:
            invalid_statuses.append({"row": idx, "unit_key": ukey, "status": raw_status})
            continue  # rejected, never guessed

        raw_price = row.get("price") or row.get("unit_price") or row.get("value")
        price_val: Optional[float] = None
        if raw_price is not None and str(raw_price).strip() != "":
            try:
                # Remove commas and currency symbols
                clean_p = re.sub(r"[^\d.]", "", str(raw_price))
                price_val = float(clean_p) if clean_p else None
            except ValueError:
                invalid_prices.append({"row": idx, "unit_key": ukey, "price": raw_price})
                continue

        currency = str(row.get("currency") or "AED").strip()
        view = str(row.get("view") or row.get("unit_view") or "").strip() or None
        notes = str(row.get("notes") or row.get("comments") or "").strip() or None

        valid_rows.append({
            "unit_key": ukey,
            "status": status_val,
            "price": price_val,
            "currency": currency,
            "view": view,
            "notes": notes,
        })

    status_counts = Counter(r["status"] for r in valid_rows)

    report = {
        "mode": mode,
        "file_sha256": file_sha256,
        "filename": filename,
        "rows_total": len(rows),
        "rows_valid": len(valid_rows),
        "rows_error": len(unknown_keys) + len(duplicate_keys) + len(invalid_statuses) + len(invalid_prices),
        "status_counts": dict(status_counts),
        "unknown_keys_count": len(unknown_keys),
        "unknown_keys": unknown_keys[:50],
        "duplicate_keys": duplicate_keys[:50],
        "invalid_statuses": invalid_statuses[:50],
        "invalid_prices": invalid_prices[:50],
    }

    if mode == "preview":
        report["status"] = "preview"
        # Status per unit for the in-memory preview colouring in the viewer (nothing is saved).
        report["preview_rows"] = [{"unit_key": r["unit_key"], "status": r["status"]} for r in valid_rows]
        return report
    if mode != "commit":
        raise ValueError("mode must be 'preview' or 'commit'")

    # COMMIT mode: persist to unit_commercial and commercial_imports
    for vr in valid_rows:
        uc = (
            db.query(UnitCommercial)
            .filter(UnitCommercial.project_id == project_id, UnitCommercial.unit_key == vr["unit_key"])
            .first()
        )
        if not uc:
            uc = UnitCommercial(
                project_id=project_id,
                unit_key=vr["unit_key"],
                status=vr["status"],
                price=vr["price"],
                currency=vr["currency"],
                view=vr["view"],
                notes=vr["notes"],
                source_file=filename,
                updated_at=datetime.utcnow(),
            )
            db.add(uc)
        else:
            uc.status = vr["status"]
            uc.price = vr["price"]
            uc.currency = vr["currency"]
            uc.view = vr["view"]
            uc.notes = vr["notes"]
            uc.source_file = filename
            uc.updated_at = datetime.utcnow()

    import_rec = CommercialImport(
        project_id=project_id,
        imported_at=datetime.utcnow(),
        user_name=user_name,
        filename=filename,
        file_sha256=file_sha256,
        rows_total=len(rows),
        rows_valid=len(valid_rows),
        rows_error=report["rows_error"],
        status="committed",
        report_json=json.dumps(report),
    )
    db.add(import_rec)
    db.commit()

    report["snapshot_error"] = _snapshot(db, project_id, user_name, "commercial-commit")
    report["status"] = "committed"
    return report


def query_units(
    db: Session,
    project_id: int,
    role: Optional[str] = None,
    building: Optional[str] = None,
    storey: Optional[str] = None,
    unit_type: Optional[str] = None,
    status: Optional[str] = None,
    min_area: Optional[float] = None,
    max_area: Optional[float] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
) -> Dict[str, Any]:
    """Queries units with joined commercial data, filters, and role-based field masking.

    Fast indexed execution (< 300 ms on a large project).
    """
    q = (
        db.query(Unit, UnitCommercial)
        .outerjoin(
            UnitCommercial,
            (UnitCommercial.project_id == Unit.project_id) & (UnitCommercial.unit_key == Unit.unit_key),
        )
        .filter(Unit.project_id == project_id)
    )

    if building:
        q = q.filter(Unit.building.ilike(f"%{building}%"))
    if storey:
        q = q.filter(Unit.storey.ilike(f"%{storey}%"))
    if unit_type:
        q = q.filter(Unit.unit_type.ilike(f"%{unit_type}%"))
    if status:
        q = q.filter(func.coalesce(UnitCommercial.status, NO_STATUS) == status.lower())
    if min_area is not None:
        q = q.filter(Unit.total_area >= min_area)
    if max_area is not None:
        q = q.filter(Unit.total_area <= max_area)
    if min_price is not None:
        q = q.filter(UnitCommercial.price >= min_price)
    if max_price is not None:
        q = q.filter(UnitCommercial.price <= max_price)

    q = q.order_by(Unit.sort_key.asc())
    results = q.all()

    can_see_price = is_field_allowed_for_role(role, "commercial", "price")
    can_see_notes = is_field_allowed_for_role(role, "commercial", "notes")

    units_out = []
    status_counts = Counter()

    for u, uc in results:
        curr_status = uc.status if uc else NO_STATUS
        status_counts[curr_status] += 1

        price_val = (uc.price if (uc and can_see_price) else None)
        notes_val = (uc.notes if (uc and can_see_notes) else None)
        view_val = (uc.view if uc else None)
        curr_val = (uc.currency if uc else "AED")

        units_out.append({
            "id": u.id,
            "project_id": u.project_id,
            "unit_key": u.unit_key,
            "sort_key": u.sort_key,
            "building": u.building,
            "storey": u.storey,
            "unit_type": u.unit_type,
            "internal_area": u.internal_area,
            "balcony_area": u.balcony_area,
            "total_area": u.total_area,
            "key_source": u.key_source,
            "source_note": u.source_note,
            "model_id": u.model_id,
            "member_element_guids": json.loads(u.member_element_guids or "[]"),
            "status": curr_status,
            "price": price_val,
            "currency": curr_val,
            "view": view_val,
            "notes": notes_val,
        })

    return {
        "project_id": project_id,
        "total_count": len(units_out),
        "status_counts": dict(status_counts),
        "units": units_out,
    }


def get_unit_by_key(
    db: Session,
    project_id: int,
    unit_key: str,
    role: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Fetches a single unit by key with joined commercial data and field permissions."""
    res = (
        db.query(Unit, UnitCommercial)
        .outerjoin(
            UnitCommercial,
            (UnitCommercial.project_id == Unit.project_id) & (UnitCommercial.unit_key == Unit.unit_key),
        )
        .filter(Unit.project_id == project_id, Unit.unit_key == unit_key)
        .first()
    )
    if not res:
        return None

    u, uc = res
    can_see_price = is_field_allowed_for_role(role, "commercial", "price")
    can_see_notes = is_field_allowed_for_role(role, "commercial", "notes")

    return {
        "id": u.id,
        "project_id": u.project_id,
        "unit_key": u.unit_key,
        "sort_key": u.sort_key,
        "building": u.building,
        "storey": u.storey,
        "unit_type": u.unit_type,
        "internal_area": u.internal_area,
        "balcony_area": u.balcony_area,
        "total_area": u.total_area,
        "key_source": u.key_source,
        "source_note": u.source_note,
        "model_id": u.model_id,
        "member_element_guids": json.loads(u.member_element_guids or "[]"),
        "status": uc.status if uc else NO_STATUS,
        "price": uc.price if (uc and can_see_price) else None,
        "currency": uc.currency if uc else "AED",
        "view": uc.view if uc else None,
        "notes": uc.notes if (uc and can_see_notes) else None,
        "source_file": uc.source_file if uc else None,
        "updated_at": uc.updated_at.isoformat() if uc else None,
    }


def get_availability_matrix(
    db: Session,
    project_id: int,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    """Builds availability summary matrix (tower x typology x status)."""
    units_data = query_units(db, project_id, role=role)["units"]

    matrix: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(lambda: defaultdict(lambda: {
        NO_STATUS: 0,
        "available": 0,
        "reserved": 0,
        "sold": 0,
        "blocked": 0,
        "total": 0,
        "internal_area": 0.0,
        "total_area": 0.0,
        "total_price": 0.0,
    }))

    for u in units_data:
        bldg = u["building"]
        utype = u["unit_type"]
        status = u["status"]
        entry = matrix[bldg][utype]

        entry[status] = entry.get(status, 0) + 1
        entry["total"] += 1
        entry["internal_area"] += u["internal_area"]
        entry["total_area"] += u["total_area"]
        if u["price"] is not None:
            entry["total_price"] += u["price"]

    # Flatten for structured response
    flat_rows = []
    for bldg, typologies in sorted(matrix.items()):
        for utype, counts in sorted(typologies.items()):
            flat_rows.append({
                "building": bldg,
                "unit_type": utype,
                "available": counts["available"],
                "reserved": counts["reserved"],
                "sold": counts["sold"],
                "blocked": counts["blocked"],
                NO_STATUS: counts[NO_STATUS],
                "total": counts["total"],
                "internal_area": round(counts["internal_area"], 2),
                "total_area": round(counts["total_area"], 2),
                "total_price": round(counts["total_price"], 2) if is_field_allowed_for_role(role, "commercial", "price") else None,
            })

    return {
        "project_id": project_id,
        "rows": flat_rows,
        "total_units": len(units_data),
    }


def generate_availability_excel(
    db: Session,
    project_id: int,
    role: Optional[str] = None,
) -> bytes:
    """Generates an Excel workbook with Availability Matrix and Unit Inventory."""
    matrix_data = get_availability_matrix(db, project_id, role=role)
    units_data = query_units(db, project_id, role=role)["units"]

    wb = openpyxl.Workbook()
    ws_mat = wb.active
    ws_mat.title = "Availability Matrix"
    ws_mat.views.sheetView[0].showGridLines = True

    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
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

    can_see_price = is_field_allowed_for_role(role, "commercial", "price")

    headers_mat = ["Building / Tower", "Unit Type", "Available", "Reserved", "Sold", "Blocked", "No status", "Total", "Internal Area (m²)", "Total Area (m²)"]
    if can_see_price:
        headers_mat.append("Total Value (AED)")

    ws_mat.append(headers_mat)
    for col_idx in range(1, len(headers_mat) + 1):
        cell = ws_mat.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center_align

    for r_idx, row in enumerate(matrix_data["rows"], start=2):
        row_vals = [
            row["building"],
            row["unit_type"],
            row["available"],
            row["reserved"],
            row["sold"],
            row["blocked"],
            row[NO_STATUS],
            row["total"],
            row["internal_area"],
            row["total_area"],
        ]
        if can_see_price:
            row_vals.append(row["total_price"])
        ws_mat.append(row_vals)
        for c_idx in range(1, len(row_vals) + 1):
            cell = ws_mat.cell(row=r_idx, column=c_idx)
            cell.font = regular_font
            cell.border = thin_border
            cell.alignment = left_align if c_idx <= 2 else right_align

    # Sheet 2: Unit Inventory
    ws_units = wb.create_sheet(title="Unit Inventory")
    ws_units.views.sheetView[0].showGridLines = True

    headers_u = ["Unit Key", "Building", "Storey", "Unit Type", "Internal Area (m²)", "Balcony Area (m²)", "Total Area (m²)", "Status", "Key Source", "Source Note"]
    if can_see_price:
        headers_u.extend(["Price", "Currency", "View", "Notes"])

    ws_units.append(headers_u)
    for col_idx in range(1, len(headers_u) + 1):
        cell = ws_units.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center_align

    for r_idx, u in enumerate(units_data, start=2):
        u_vals = [
            u["unit_key"],
            u["building"],
            u["storey"],
            u["unit_type"],
            u["internal_area"],
            u["balcony_area"],
            u["total_area"],
            u["status"],
            u["key_source"],
            u["source_note"] or "",
        ]
        if can_see_price:
            u_vals.extend([
                u["price"] if u["price"] is not None else "",
                u["currency"] or "AED",
                u["view"] or "",
                u["notes"] or "",
            ])
        ws_units.append(u_vals)
        for c_idx in range(1, len(u_vals) + 1):
            cell = ws_units.cell(row=r_idx, column=c_idx)
            cell.font = regular_font
            cell.border = thin_border
            cell.alignment = left_align if c_idx not in (5, 6, 7, 11) else right_align

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def last_rebuild_report(project_id: int) -> Optional[Dict[str, Any]]:
    """The findings of the last register rebuild (None if the register was never rebuilt with this version)."""
    from app.config import settings

    p = settings.data_dir / "unit_register" / f"{project_id}_last_rebuild.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

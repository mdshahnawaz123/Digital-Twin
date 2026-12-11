"""Facility management after handover: the asset register, warranties, planned maintenance and service history.

The register is the model's managed assets (the same COBie components as the handover pack: equipment, fixtures,
doors, windows, furniture) of the latest models. What the model already says is used first (serial number from
Pset_ManufacturerOccurrence, warranty dates from Pset_Warranty); what the facility team records here (asset tag,
installation date, warranty, service interval, condition) is kept per GlobalId, so it carries over to the next model
version. Nothing is estimated: an asset without a warranty end date is "unknown", not "active".

Reactive work is a Masterplan Twin issue of topic type "Maintenance" linked to the element, so it shows in the 3D
issue tracker and in BCF exports like any other issue.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

WARRANTY_SOON_DAYS = 90
SERVICE_SOON_DAYS = 30
CONDITIONS = ("good", "fair", "poor", "failed")
SERVICE_KINDS = ("planned", "reactive", "inspection")


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def parse_date(v: Any) -> Optional[date]:
    if v in (None, ""):
        return None
    if isinstance(v, date):
        return v
    s = str(v).strip()[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def warranty_state(end: Optional[date], today: date) -> str:
    if end is None:
        return "unknown"
    if end < today:
        return "expired"
    return "expiring" if (end - today).days <= WARRANTY_SOON_DAYS else "active"


def service_due(last: Optional[date], installed: Optional[date], months: Optional[int]) -> Optional[date]:
    if not months:
        return None
    base = last or installed
    return add_months(base, months) if base else None


def service_state(due: Optional[date], months: Optional[int], today: date) -> str:
    if not months:
        return "no_plan"
    if due is None:
        return "no_start_date"
    if due < today:
        return "overdue"
    return "due_soon" if (due - today).days <= SERVICE_SOON_DAYS else "ok"


def register(db, project_id: int, today: Optional[date] = None) -> Dict[str, Any]:
    from app.handover import is_asset, latest_models, type_name
    from app.models import Element, FmAsset, Issue, PropertyRecord

    today = today or date.today()
    models = latest_models(db, project_id)
    mids = [m.id for m in models]
    els: List[Tuple[int, str, str, Optional[str], Optional[str], Optional[str]]] = []
    if mids:
        for mid, gid, t, name, storey, bldg in (db.query(Element.model_id, Element.global_id, Element.ifc_type, Element.name,
                                                         Element.storey, Element.building).filter(Element.model_id.in_(mids))):
            if is_asset(t):
                els.append((mid, gid, t, name, storey, bldg))
    want = {("Pset_ManufacturerOccurrence", "SerialNumber"), ("Pset_ManufacturerOccurrence", "BarCode"),
            ("Pset_Warranty", "WarrantyStartDate"), ("Pset_Warranty", "WarrantyEndDate"),
            ("Pset_ManufacturerTypeInformation", "Manufacturer"), ("Pset_ManufacturerTypeInformation", "ModelReference")}
    props: Dict[Tuple[int, str], Dict[Tuple[str, str], str]] = {}
    if els:
        for mid, gid, ps, n, vt, vn in (db.query(PropertyRecord.model_id, PropertyRecord.global_id, PropertyRecord.pset,
                                                 PropertyRecord.name, PropertyRecord.value_text, PropertyRecord.value_num)
                                        .filter(PropertyRecord.model_id.in_(mids),
                                                PropertyRecord.name.in_({n for _p, n in want}))):
            if (ps, n) in want:
                v = vt if vt not in (None, "") else ("" if vn is None else str(vn))
                if v:
                    props.setdefault((mid, gid), {})[(ps, n)] = v
    recs = {a.global_id: a for a in db.query(FmAsset).filter(FmAsset.project_id == project_id)}
    open_tickets: Dict[str, int] = {}
    import json
    for (le,) in db.query(Issue.linked_elements).filter(Issue.project_id == project_id, Issue.topic_type == "Maintenance",
                                                        Issue.status != "closed"):
        try:
            for e in json.loads(le or "[]"):
                open_tickets[e.get("global_id")] = open_tickets.get(e.get("global_id"), 0) + 1
        except ValueError:
            pass
    rows = []
    counts = {"assets": 0, "warranty_expired": 0, "warranty_expiring": 0, "warranty_unknown": 0, "service_overdue": 0,
              "service_due_soon": 0, "no_service_plan": 0, "open_tickets": 0}
    for mid, gid, t, name, storey, bldg in els:
        p = props.get((mid, gid), {})
        a = recs.get(gid)
        w_start = (a.warranty_start if a and a.warranty_start else parse_date(p.get(("Pset_Warranty", "WarrantyStartDate"))))
        w_end = (a.warranty_end if a and a.warranty_end else parse_date(p.get(("Pset_Warranty", "WarrantyEndDate"))))
        months = a.service_interval_months if a else None
        due = service_due(a.last_service_date if a else None, a.installation_date if a else None, months)
        ws, ss = warranty_state(w_end, today), service_state(due, months, today)
        row = {
            "model_id": mid, "global_id": gid, "ifc_type": t, "name": name, "type_name": type_name(name, t),
            "storey": storey, "building": bldg,
            "manufacturer": p.get(("Pset_ManufacturerTypeInformation", "Manufacturer")) or None,
            "model_reference": p.get(("Pset_ManufacturerTypeInformation", "ModelReference")) or None,
            "serial_number": (a.serial_number if a and a.serial_number else p.get(("Pset_ManufacturerOccurrence", "SerialNumber"))) or None,
            "serial_source": "recorded" if a and a.serial_number else ("model" if p.get(("Pset_ManufacturerOccurrence", "SerialNumber")) else None),
            "asset_tag": (a.asset_tag if a else None) or p.get(("Pset_ManufacturerOccurrence", "BarCode")) or None,
            "installation_date": a.installation_date if a else None,
            "warranty_start": w_start, "warranty_end": w_end, "warranty_state": ws,
            "service_interval_months": months, "last_service_date": a.last_service_date if a else None,
            "next_service_due": due, "service_state": ss,
            "condition": a.condition if a else None, "notes": a.notes if a else "",
            "open_tickets": open_tickets.get(gid, 0),
        }
        rows.append(row)
        counts["assets"] += 1
        counts["warranty_" + ws] = counts.get("warranty_" + ws, 0) + (1 if ws != "active" else 0)
        if ss == "overdue":
            counts["service_overdue"] += 1
        elif ss == "due_soon":
            counts["service_due_soon"] += 1
        elif ss == "no_plan":
            counts["no_service_plan"] += 1
        counts["open_tickets"] += row["open_tickets"]
    counts.pop("warranty_active", None)
    rows.sort(key=lambda r: ({"overdue": 0, "due_soon": 1}.get(r["service_state"], 2),
                             {"expired": 0, "expiring": 1}.get(r["warranty_state"], 2), r["type_name"] or "", r["global_id"]))
    return {"today": today, "assets": rows, "counts": counts,
            "rules": {"warranty_soon_days": WARRANTY_SOON_DAYS, "service_soon_days": SERVICE_SOON_DAYS,
                      "conditions": list(CONDITIONS), "service_kinds": list(SERVICE_KINDS)}}


def register_xlsx(reg: Dict[str, Any]) -> bytes:
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Asset register"
    cols = ["global_id", "type_name", "ifc_type", "building", "storey", "manufacturer", "model_reference", "serial_number",
            "asset_tag", "installation_date", "warranty_start", "warranty_end", "warranty_state", "service_interval_months",
            "last_service_date", "next_service_due", "service_state", "condition", "open_tickets", "notes"]
    ws.append([c.replace("_", " ").capitalize() for c in cols])
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in reg["assets"]:
        ws.append([r[c].isoformat() if isinstance(r[c], (date, datetime)) else r[c] for c in cols])
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

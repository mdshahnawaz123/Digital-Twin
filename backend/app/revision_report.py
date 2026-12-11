"""V2: revision change report - what changed between two states of a project (for management and the design team).

A *state snapshot* is saved after every upload (worker) and when an editor clicks "📌 Set baseline". It holds, per
project: the latest models (file, version, revision chain, placement, element counts, levels, rooms, coordinate check),
the unit register (areas, type, level, key source, area known/unknown), the sales STATUS of each unit (never prices)
and the open fix-pack issue ids. Snapshots are JSON files in <data>/revisions/<project>/ (never the database).

The report compares a snapshot ("before", default: the latest baseline) with another snapshot or the live state
("after", default: now). It lists model revisions (elements added/removed from the database's GlobalIds when both
versions are still stored), moved models, level changes, unit changes with a ⚠ flag for sold/reserved units, and the
fix-pack issues closed and new. Exports: Excel and a one-page PDF.
"""
from __future__ import annotations

import io
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import Element, ModelFile, Project, SpatialStructure, Unit, UnitCommercial

AREA_TOL = 0.5  # m²: smaller area differences are rounding, not a change
MOVE_TOL = 0.5  # m: a model moved by more than this
PHYSICAL = ["IfcWall", "IfcWallStandardCase", "IfcSlab", "IfcColumn", "IfcBeam", "IfcDoor", "IfcWindow", "IfcCurtainWall",
            "IfcStair", "IfcRailing", "IfcRoof", "IfcCovering", "IfcMember", "IfcPlate", "IfcSpace"]


class RevisionError(ValueError):
    pass


def _prefix(project_id: int, db=None) -> str:
    """Platform F3: snapshots live in the firm's storage; an old data/revisions/<id>/ folder is adopted once."""
    from app.config import settings
    from app.storage import adopt_legacy_dir, get_storage, project_key

    prefix = project_key(db, project_id, "revisions") + "/"
    adopt_legacy_dir(get_storage(), settings.data_dir / "revisions" / str(project_id), prefix)
    return prefix


def _series(filename: str) -> str:
    return re.sub(r"-\d+$", "", re.sub(r"\.ifc$", "", filename or "", flags=re.I))


# ------------------------------------------------------------------ state

def current_state(db: Session, project_id: int, with_fix_pack: bool = True) -> Dict[str, Any]:
    """The project's state now (read-only)."""
    from app.data_health import calculate_data_health

    if db.get(Project, project_id) is None:
        raise RevisionError("Project not found")
    models = (db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
              .order_by(ModelFile.id).all())
    mids = [m.id for m in models]
    counts: Dict[int, Counter] = defaultdict(Counter)
    for mid, typ, n in (db.query(Element.model_id, Element.ifc_type, func.count(Element.id))
                        .filter(Element.model_id.in_(mids or [-1]), Element.ifc_type.in_(PHYSICAL))
                        .group_by(Element.model_id, Element.ifc_type)):
        counts[mid][typ] = n
    levels: Dict[int, List[Tuple[str, float]]] = defaultdict(list)
    for mid, name, e in (db.query(SpatialStructure.model_id, SpatialStructure.name, SpatialStructure.elevation)
                         .filter(SpatialStructure.model_id.in_(mids or [-1]), SpatialStructure.kind == "storey")):
        levels[mid].append((name or "", round(e or 0.0, 3)))
    try:
        health = {h["model_id"]: h for h in calculate_data_health(db, project_id)}
    except Exception:  # noqa: BLE001 - health is an extra, never block the report
        health = {}
    mstate = {}
    for m in models:
        mstate[str(m.id)] = {
            "id": m.id, "root": m.parent_model_id or m.id, "filename": m.filename, "series": _series(m.filename),
            "version": m.version, "sha256": m.sha256, "uploaded_at": m.created_at.isoformat() if m.created_at else None,
            "place": [m.place_x or 0.0, m.place_y or 0.0, m.place_z or 0.0, m.place_rot_deg or 0.0],
            "georef": m.georef_source, "counts": dict(counts[m.id]),
            "levels": sorted({n for n, _e in levels[m.id]}),
            "coordinates_ok": health.get(m.id, {}).get("coordinates_ok", True),
        }
    status = {k: s for k, s in db.query(UnitCommercial.unit_key, UnitCommercial.status)
              .filter(UnitCommercial.project_id == project_id)}
    ustate = {}
    for u in db.query(Unit).filter(Unit.project_id == project_id):
        ustate[u.unit_key] = {
            "building": u.building, "storey": u.storey, "type": u.unit_type, "internal": round(u.internal_area, 2),
            "balcony": round(u.balcony_area, 2), "total": round(u.total_area, 2), "source": u.key_source,
            "area_unknown": "area unknown" in (u.source_note or ""), "rooms": len(json.loads(u.member_element_guids or "[]")),
            "model": (db.get(ModelFile, u.model_id).filename if u.model_id and db.get(ModelFile, u.model_id) else ""),
            "status": status.get(u.unit_key, "no_status"),
        }
    fix = {"ids": [], "by_id": {}, "summary": None}
    if with_fix_pack:
        try:
            from app.fix_pack import current_issues, summarise

            issues = current_issues(db, project_id)
            fix = {"ids": sorted(i["id"] for i in issues), "summary": summarise(issues),
                   "by_id": {i["id"]: {"category": i["category"], "title": i["title"]} for i in issues}}
        except Exception:  # noqa: BLE001
            pass
    carbon_snap: Optional[Dict[str, Any]] = None
    try:
        from app.carbon import compute as compute_carbon

        c_res = compute_carbon(db, project_id, models=models)
        carbon_snap = {
            "scope": c_res["scope"],
            "concrete_mix": c_res["concrete_mix"],
            "total_kg_co2e": c_res["total_kg_co2e"],
            "total_tonnes_co2e": c_res["total_tonnes_co2e"],
            "by_category": c_res["by_category"],
            "honesty_notice": c_res["honesty_notice"],
            "source": c_res["source"],
        }
    except Exception:  # noqa: BLE001
        carbon_snap = None
    return {"taken_at": datetime.utcnow().isoformat(timespec="seconds") + "Z", "project_id": project_id,
            "models": mstate, "units": ustate, "fix_pack": fix, "carbon": carbon_snap}


def take_snapshot(db: Session, project_id: int, reason: str, kind: str = "auto") -> Dict[str, Any]:
    """kind: 'auto' (after an upload) or 'baseline' (set by an editor)."""
    st = current_state(db, project_id)
    st["reason"] = reason
    st["kind"] = kind
    sid = datetime.utcnow().strftime("%Y%m%dT%H%M%S%f")
    st["id"] = sid
    from app.storage import get_storage

    store, prefix = get_storage(), _prefix(project_id, db)
    store.write_json(f"{prefix}{sid}.json", st)
    keys = [k for k in store.list(prefix) if k.endswith(".json")]
    autos = [k for k in keys if (store.read_json(k, {}) or {}).get("kind") == "auto"]
    for k in autos[:-30]:  # keep the last 30 automatic snapshots (baselines are kept)
        store.delete(k)
    return st


def list_snapshots(project_id: int) -> List[Dict[str, Any]]:
    from app.storage import get_storage

    store, prefix = get_storage(), _prefix(project_id)
    out = []
    for k in store.list(prefix):
        if not k.endswith(".json"):
            continue
        try:
            s = store.read_json(k)
        except (OSError, ValueError):
            continue
        out.append({"id": s.get("id", k.rsplit("/", 1)[-1][:-5]), "taken_at": s["taken_at"], "reason": s.get("reason", ""),
                    "kind": s.get("kind", "auto"), "units": len(s.get("units", {})), "models": len(s.get("models", {})),
                    "fix_pack_open": len(s.get("fix_pack", {}).get("ids", []))})
    return out


def load_snapshot(project_id: int, sid: str) -> Dict[str, Any]:
    if not re.fullmatch(r"\d{8}T\d{6}\d{0,6}", sid or ""):
        raise RevisionError("Unknown snapshot")
    from app.storage import get_storage

    snap = get_storage().read_json(f"{_prefix(project_id)}{sid}.json")
    if snap is None:
        raise RevisionError("Unknown snapshot")
    return snap


def default_before(project_id: int) -> Optional[str]:
    snaps = list_snapshots(project_id)
    base = [s for s in snaps if s["kind"] == "baseline"]
    if base:
        return base[-1]["id"]
    return snaps[-1]["id"] if snaps else None


# ------------------------------------------------------------------ diff

def _guid_diff(db: Session, old_id: int, new_id: int) -> Optional[Dict[str, int]]:
    """Elements added/removed between two stored versions (None if the old version is no longer in the database)."""
    if not db.get(ModelFile, old_id) or not db.get(ModelFile, new_id):
        return None
    old = {g for (g,) in db.query(Element.global_id).filter(Element.model_id == old_id, Element.ifc_type.in_(PHYSICAL))}
    new = {g for (g,) in db.query(Element.global_id).filter(Element.model_id == new_id, Element.ifc_type.in_(PHYSICAL))}
    if not old and not new:
        return None
    return {"added": len(new - old), "removed": len(old - new), "kept": len(old & new)}


def diff(db: Session, before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    bm, am = before["models"], after["models"]
    b_by_root = {m["root"]: m for m in bm.values()}
    b_by_series = {m["series"]: m for m in bm.values()}
    models: List[Dict[str, Any]] = []
    matched_before = set()
    for m in am.values():
        old = b_by_root.get(m["root"]) or b_by_series.get(m["series"])
        if old is None:
            models.append({"change": "new model", "filename": m["filename"], "version": m["version"], "details": []})
            continue
        matched_before.add(old["id"])
        details = []
        new_rev = old["id"] != m["id"] or old["sha256"] != m["sha256"]
        if new_rev:
            details.append(f"new revision v{old['version']} → v{m['version']}")
        dx = ((m["place"][0] - old["place"][0]) ** 2 + (m["place"][1] - old["place"][1]) ** 2 + (m["place"][2] - old["place"][2]) ** 2) ** 0.5
        if dx > MOVE_TOL or abs(m["place"][3] - old["place"][3]) > 0.05:
            details.append(f"moved {dx:.1f} m" + (f", rotated {m['place'][3] - old['place'][3]:+.2f}°" if abs(m['place'][3] - old['place'][3]) > 0.05 else ""))
        if old.get("coordinates_ok", True) != m.get("coordinates_ok", True):
            details.append("coordinates now OK" if m.get("coordinates_ok", True) else "now flagged as misplaced")
        lv_add, lv_rem = sorted(set(m["levels"]) - set(old["levels"])), sorted(set(old["levels"]) - set(m["levels"]))
        if lv_add or lv_rem:
            details.append("levels " + ", ".join([f"+{x}" for x in lv_add[:6]] + [f"−{x}" for x in lv_rem[:6]]))
        cnt = {t: m["counts"].get(t, 0) - old["counts"].get(t, 0) for t in set(m["counts"]) | set(old["counts"])}
        cnt = {t: d for t, d in sorted(cnt.items()) if d}
        if cnt:
            details.append("element counts " + ", ".join(f"{t.replace('Ifc', '')} {d:+d}" for t, d in list(cnt.items())[:8]))
        g = _guid_diff(db, old["id"], m["id"]) if old["id"] != m["id"] else None
        if details or new_rev:
            models.append({"change": "revised" if new_rev else "changed", "filename": m["filename"], "version": m["version"],
                           "previous": old["filename"], "details": details, "elements": g, "count_changes": cnt})
    for m in bm.values():
        if m["id"] not in matched_before and m["root"] not in {x["root"] for x in am.values()} \
                and m["series"] not in {x["series"] for x in am.values()}:
            models.append({"change": "removed model", "filename": m["filename"], "version": m["version"], "details": []})

    bu, au = before["units"], after["units"]
    units: List[Dict[str, Any]] = []
    for k in sorted(set(bu) | set(au)):
        b, a = bu.get(k), au.get(k)
        if b and not a:
            units.append({"unit_key": k, "change": "removed", "what": [f"was {b['type'] or '-'} on {b['storey']}"],
                          "status": b["status"], "building": b["building"], "storey": b["storey"]})
            continue
        if a and not b:
            units.append({"unit_key": k, "change": "added", "what": [f"{a['type'] or '-'} on {a['storey']}, {a['total']} m²"],
                          "status": a["status"], "building": a["building"], "storey": a["storey"]})
            continue
        what = []
        if b["area_unknown"] and not a["area_unknown"]:
            what.append(f"area now known: {a['total']} m²")
        elif not b["area_unknown"] and a["area_unknown"]:
            what.append("area now unknown")
        elif abs(a["total"] - b["total"]) > AREA_TOL:
            what.append(f"total area {b['total']} → {a['total']} m² ({a['total'] - b['total']:+.1f})")
        if abs(a["balcony"] - b["balcony"]) > AREA_TOL and not (b["area_unknown"] or a["area_unknown"]):
            what.append(f"balcony {b['balcony']} → {a['balcony']} m²")
        if a["type"] != b["type"]:
            what.append(f"type {b['type'] or '-'} → {a['type'] or '-'}")
        if a["storey"] != b["storey"]:
            what.append(f"level {b['storey']} → {a['storey']}")
        if a["source"] != b["source"]:
            what.append(f"source {b['source']} → {a['source']}")
        if a["rooms"] != b["rooms"]:
            what.append(f"rooms {b['rooms']} → {a['rooms']}")
        if what:
            units.append({"unit_key": k, "change": "changed", "what": what, "status": a["status"],
                          "building": a["building"], "storey": a["storey"]})
    for u in units:
        u["sold_affected"] = u["status"] in ("sold", "reserved")

    bf, af = before.get("fix_pack", {}), after.get("fix_pack", {})
    fixed_ids = sorted(set(bf.get("ids", [])) - set(af.get("ids", [])))
    new_ids = sorted(set(af.get("ids", [])) - set(bf.get("ids", [])))
    by = {**bf.get("by_id", {}), **af.get("by_id", {})}
    fixed_cat = Counter(by.get(i, {}).get("category", "?") for i in fixed_ids)
    new_cat = Counter(by.get(i, {}).get("category", "?") for i in new_ids)

    def _carbon_for(st: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if st.get("carbon") is not None:
            return st["carbon"]
        # Older snapshot without stored carbon: compute strictly from the stored model ids if still in DB
        ids = [int(m["id"]) for m in (st.get("models") or {}).values() if m.get("id")]
        if not ids:
            return None
        m_objs = db.query(ModelFile).filter(ModelFile.id.in_(ids)).order_by(ModelFile.id).all()
        if len(m_objs) != len(ids):
            return None
        try:
            from app.carbon import compute as compute_carbon
            return compute_carbon(db, st["project_id"], models=m_objs)
        except Exception:  # noqa: BLE001
            return None

    carbon_diff: Optional[Dict[str, Any]] = None
    cb, ca = _carbon_for(before), _carbon_for(after)
    if cb is not None and ca is not None:
        from app.carbon import diff_carbon_results
        carbon_diff = diff_carbon_results(
            cb, ca,
            base_meta={"taken_at": before["taken_at"], "reason": before.get("reason", "")},
            target_meta={"taken_at": after["taken_at"], "reason": after.get("reason", "now")},
        )

    def kpis(st):
        us = st["units"].values()
        return {"units": len(st["units"]), "area_known_m2": round(sum(u["total"] for u in us if not u["area_unknown"]), 1),
                "units_area_unknown": sum(1 for u in us if u["area_unknown"]),
                "fix_pack_open": len(st.get("fix_pack", {}).get("ids", [])), "models": len(st["models"])}
    kb, ka = kpis(before), kpis(after)
    return {
        "before": {"id": before.get("id"), "taken_at": before["taken_at"], "reason": before.get("reason", "")},
        "after": {"id": after.get("id", "current"), "taken_at": after["taken_at"], "reason": after.get("reason", "now")},
        "kpis": {"before": kb, "after": ka, "delta": {k: round(ka[k] - kb[k], 1) for k in kb}},
        "models": models,
        "units": units,
        "units_summary": dict(Counter(u["change"] for u in units)),
        "sold_affected": [u for u in units if u["sold_affected"]],
        "fix_pack": {"fixed": len(fixed_ids), "new": len(new_ids), "fixed_by_category": dict(fixed_cat),
                     "new_by_category": dict(new_cat),
                     "fixed_titles": [by[i]["title"] for i in fixed_ids if i in by][:200],
                     "new_titles": [by[i]["title"] for i in new_ids if i in by][:200]},
        "carbon": carbon_diff,
    }


def report(db: Session, project_id: int, before_id: Optional[str] = None, after_id: Optional[str] = None) -> Dict[str, Any]:
    bid = before_id or default_before(project_id)
    if not bid:
        raise RevisionError("No baseline yet: click 📌 Set baseline (or upload a model) first")
    before = load_snapshot(project_id, bid)
    after = load_snapshot(project_id, after_id) if after_id and after_id != "current" else current_state(db, project_id)
    return diff(db, before, after)


# ------------------------------------------------------------------ exports

def headline(r: Dict[str, Any]) -> List[str]:
    k, d, fp = r["kpis"]["after"], r["kpis"]["delta"], r["fix_pack"]
    us = r["units_summary"]
    lines = [
        f"{len([m for m in r['models'] if m['change'] in ('revised', 'new model')])} model(s) revised or new, "
        f"{len([m for m in r['models'] if m['change'] == 'changed'])} changed without a new file",
        f"Units: {k['units']} ({d['units']:+.0f}); changed {us.get('changed', 0)}, added {us.get('added', 0)}, removed {us.get('removed', 0)}",
        f"Units with unknown area: {k['units_area_unknown']} ({d['units_area_unknown']:+.0f}); known area {k['area_known_m2']:,.0f} m² ({d['area_known_m2']:+,.0f})",
        f"Sold / reserved units affected: {len(r['sold_affected'])}",
        f"Fix pack: {fp['fixed']} issue(s) fixed, {fp['new']} new; {k['fix_pack_open']} open",
    ]
    c = r.get("carbon")
    if c:
        lines.append(
            f"Embodied carbon (A1–A3, indicative): {c['base']['total_tonnes_co2e']:.2f} → "
            f"{c['target']['total_tonnes_co2e']:.2f} tCO₂e ({c['delta_tonnes_co2e']:+.2f} tCO₂e)"
        )
    return lines


def excel(project_name: str, r: Dict[str, Any]) -> bytes:
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    head = PatternFill("solid", fgColor="1E293B")
    warn = PatternFill("solid", fgColor="FDE68A")
    ws = wb.active
    ws.title = "Summary"
    ws.append([f"Revision change report — {project_name}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"Before: {r['before']['taken_at']} ({r['before']['reason']})   After: {r['after']['taken_at']} ({r['after']['reason']})"])
    ws.append([])
    for line in headline(r):
        ws.append([line])
    c = r.get("carbon")
    if c:
        ws.append([])
        ws.append(["Embodied Carbon Comparison (A1–A3 only, not a whole-life assessment, not certified)"])
        ws[f"A{ws.max_row}"].font = Font(bold=True, size=11)
        ws.append([c.get("honesty_notice") or ""])
        ws.append([f"Sources: {c.get('source') or ''}"])
        ws.append(["Material", "Unit", "Before Qty", "After Qty", "Delta Qty", "Before kgCO2e", "After kgCO2e", "Delta kgCO2e", "Factor source"])
        for cell in ws[ws.max_row]:
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head
        for row in c.get("by_category") or []:
            ws.append([row["category"], row["unit"], row["base_quantity"], row["target_quantity"], row["delta_quantity"],
                       row["base_kg_co2e"], row["target_kg_co2e"], row["delta_kg_co2e"], row.get("factor_source", "")])
        ws.append(["TOTAL", "", "", "", "", c["base"]["total_kg_co2e"], c["target"]["total_kg_co2e"], c["delta_kg_co2e"], ""])
        for cell in ws[ws.max_row]:
            cell.font = Font(bold=True)
    ws.column_dimensions["A"].width = 110

    def sheet(title, header, rows, warn_col=None):
        s = wb.create_sheet(title)
        s.append(header)
        for c in s[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = head
        for row in rows:
            s.append(row)
            if warn_col is not None and row[warn_col]:
                for c in s[s.max_row]:
                    c.fill = warn
        for i, w in enumerate([18, 14, 26, 26, 70, 10][: len(header)]):
            s.column_dimensions["ABCDEF"[i]].width = w
        s.freeze_panes = "A2"
    sheet("Units", ["Unit", "Change", "Building", "Level", "What changed", "Status", "⚠ sold/reserved"],
          [[u["unit_key"], u["change"], u["building"], u["storey"], "; ".join(u["what"]), u["status"],
            "YES" if u["sold_affected"] else ""] for u in r["units"]], warn_col=6)
    sheet("Models", ["Model file", "Change", "Version", "Previous file", "Details", "Elements +/−"],
          [[m["filename"], m["change"], m["version"], m.get("previous", ""), "; ".join(m["details"]),
            (f"+{m['elements']['added']} / −{m['elements']['removed']}" if m.get("elements") else "")] for m in r["models"]])
    fp = r["fix_pack"]
    sheet("Fix pack", ["Result", "Category", "Count"],
          [["fixed", c, n] for c, n in fp["fixed_by_category"].items()] + [["new", c, n] for c, n in fp["new_by_category"].items()])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def pdf(project_name: str, r: Dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36,
                            title=f"Revision change report - {project_name}")
    st = getSampleStyleSheet()
    small = st["BodyText"].clone("small", fontSize=8, leading=10)
    els = [Paragraph(f"Revision change report - {escape(project_name)}", st["Title"]),
           Paragraph(f"Before: {escape(r['before']['taken_at'])} ({escape(r['before']['reason'])}) &nbsp;-&gt;&nbsp; "
                     f"After: {escape(r['after']['taken_at'])} ({escape(r['after']['reason'])})", small), Spacer(1, 8)]
    for line in headline(r):
        els.append(Paragraph("• " + escape(line), st["BodyText"]))
    els.append(Spacer(1, 8))
    style = TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP")])
    if r["sold_affected"]:
        els.append(Paragraph("Attention: sold / reserved units affected", st["Heading3"]))  # PDF fonts have no emoji
        rows = [["Unit", "Status", "What changed"]] + [[u["unit_key"], u["status"], Paragraph(escape("; ".join(u["what"])), small)]
                                                      for u in r["sold_affected"][:25]]
        t = Table(rows, colWidths=[70, 55, 395])
        t.setStyle(style)
        els += [t, Spacer(1, 8)]
    if r["models"]:
        els.append(Paragraph("Models", st["Heading3"]))
        rows = [["Model file", "Change", "Details"]] + [[Paragraph(escape(m["filename"]), small), m["change"],
                                                         Paragraph(escape("; ".join(m["details"])), small)] for m in r["models"][:20]]
        t = Table(rows, colWidths=[190, 60, 270])
        t.setStyle(style)
        els += [t, Spacer(1, 8)]
    other = [u for u in r["units"] if not u["sold_affected"]]
    if other:
        els.append(Paragraph(f"Other unit changes ({len(other)}; all in the Excel)", st["Heading3"]))
        rows = [["Unit", "Change", "What changed"]] + [[u["unit_key"], u["change"], Paragraph(escape("; ".join(u["what"])), small)]
                                                       for u in other[:25]]
        t = Table(rows, colWidths=[70, 55, 395])
        t.setStyle(style)
        els.append(t)
    doc.build(els)
    return buf.getvalue()

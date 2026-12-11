"""Boards (Project ▾ → 📊 Boards), 2026-11-10: Vyssuals-style chart boards on the model data.

A card = category + "group by" field + measure (Count, or the sum of a numeric field) → bar or donut chart, or a single
total, or a ratio (the measure with an extra condition ÷ the measure without it). Board-wide filters apply to every
card. Clicking a bar or slice gives its elements (for 3D select / colour); "colour the model" gives every group's
elements. Numbers come from the schedule engine (app.schedules.run), so a board, a schedule and the BOQ agree.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.schedules import ScheduleError, run

MAX_GROUPS = 40
NONE_LABEL = "(no value)"


def _spec(card: Dict[str, Any], filters: List[Dict[str, Any]], extra: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    group = card.get("group_by")
    measure = card.get("measure") or "b:count"
    fields = ([group] if group else []) + ["b:count"] + ([measure] if measure != "b:count" else [])
    active = [f for f in (filters or []) if f.get("field") and f.get("enabled", True)]
    return {"category": card.get("category"), "fields": fields, "filters": (active + (extra or []))[:8],
            "sort": [{"field": group}] if group else [], "itemize": False, "totals": True}


def _label(v: Any) -> str:
    return NONE_LABEL if v in (None, "") else str(v)


def chart(db: Session, project_id: int, card: Dict[str, Any], filters: List[Dict[str, Any]], role: Optional[str]) -> Dict[str, Any]:
    kind = card.get("kind") or "bar"
    measure = card.get("measure") or "b:count"
    if not card.get("category"):
        raise ScheduleError("Choose a category")
    if len([f for f in filters or [] if f.get("field") and f.get("enabled", True)]) > 4:
        raise ScheduleError("Up to 4 active board filters")
    if kind == "rule":
        return _rule(db, project_id, card, filters, role)
    if kind == "missing":
        return _missing(db, project_id, card, filters, role)
    if kind in ("total", "ratio"):
        res = run(db, project_id, _spec({**card, "group_by": None}, filters), role)
        mi = res["columns"].index(next(c for c in res["columns"] if c["id"] == measure))
        total = res["totals"][mi] or 0
        out = {"kind": kind, "total": total, "elements": res["elements"], "unit": _unit(measure, res)}
        if kind == "ratio":
            cond = card.get("condition") or {}
            if not cond.get("field"):
                raise ScheduleError("A ratio needs a condition (e.g. Department equals Residential)")
            part = run(db, project_id, _spec({**card, "group_by": None}, filters, [cond]), role)
            num = part["totals"][mi] or 0
            out.update({"part": num, "ratio": (num / total) if total else None, "part_elements": part["elements"]})
        return out
    if not card.get("group_by"):
        raise ScheduleError("Choose the parameter to group by")
    res = run(db, project_id, _spec(card, filters), role)
    gi = 0
    mi = next(i for i, c in enumerate(res["columns"]) if c["id"] == measure)
    groups = [{"value": _label(r["cells"][gi]), "count": r["count"], "measure": r["cells"][mi] or 0} for r in res["rows"]]
    groups.sort(key=lambda g: -(g["measure"] or 0))
    other = groups[MAX_GROUPS:]
    groups = groups[:MAX_GROUPS]
    if other:
        groups.append({"value": f"Other ({len(other)} values)", "count": sum(g["count"] for g in other),
                       "measure": sum(g["measure"] or 0 for g in other), "other": True})
    total = res["totals"][mi] or 0
    return {"kind": kind, "groups": groups, "total": total, "elements": res["elements"], "unit": _unit(measure, res)}


def _unit(measure: str, res: Dict[str, Any]) -> str:
    if measure == "b:count":
        return "elements"
    col = next((c for c in res["columns"] if c["id"] == measure), None)
    return col["label"] if col else measure


def elements(db: Session, project_id: int, card: Dict[str, Any], filters: List[Dict[str, Any]], role: Optional[str],
             values: Optional[List[str]] = None) -> Dict[str, Any]:
    """The elements of some (or all) groups of a card, per model: {value: {model_id: [guids]}}."""
    if not card.get("group_by"):
        res = run(db, project_id, _spec({**card, "group_by": None}, filters), role, keep_items=True)
        models: Dict[str, List[str]] = {}
        for r in res["rows"]:
            for mid, gid in r["items"]:
                models.setdefault(str(mid), []).append(gid)
        return {"groups": {"All": models}}
    res = run(db, project_id, _spec(card, filters), role, keep_items=True)
    want = set(values) if values else None
    out: Dict[str, Dict[str, List[str]]] = {}
    for r in res["rows"]:
        v = _label(r["cells"][0])
        if want is not None and v not in want:
            continue
        models = out.setdefault(v, {})
        for mid, gid in r["items"]:
            models.setdefault(str(mid), []).append(gid)
    return {"groups": out}


def values(db: Session, project_id: int, category: str, field: str, role: Optional[str], q: str = "") -> List[Dict[str, Any]]:
    """Value suggestions for a filter: the field's values in the category with counts (most common first)."""
    res = run(db, project_id, {"category": category, "fields": [field, "b:count"], "sort": [{"field": field}], "itemize": False}, role)
    out = [{"value": _label(r["cells"][0]), "count": r["count"]} for r in res["rows"]]
    ql = (q or "").lower()
    out = [o for o in out if ql in o["value"].lower()] if ql else out
    out.sort(key=lambda o: -o["count"])
    return out[:50]


# ------------------------------------------------------------------ rule checks and missing values (phase 2)
TYPE = "b:family_type"


def _rules(card: Dict[str, Any]) -> List[Dict[str, Any]]:
    rules = [r for r in (card.get("rules") or ([card["condition"]] if card.get("condition") else [])) if r.get("field")][:3]
    if not rules:
        raise ScheduleError("A rule needs at least one condition (e.g. Fire Rating has a value)")
    return rules


def _by_type(db, project_id, card, filters, extra, role) -> Dict[str, int]:
    res = run(db, project_id, _spec({**card, "group_by": TYPE, "measure": "b:count"}, filters, extra), role)
    return {_label(r["cells"][0]): r["count"] for r in res["rows"]}


def _rule(db: Session, project_id: int, card: Dict[str, Any], filters: List[Dict[str, Any]], role: Optional[str]) -> Dict[str, Any]:
    """Elements of the category (after the board filters) that meet every condition pass; the rest fail."""
    rules = _rules(card)
    all_t = _by_type(db, project_id, card, filters, None, role)
    pass_t = _by_type(db, project_id, card, filters, rules, role)
    total, passed = sum(all_t.values()), sum(pass_t.values())
    fail_t = sorted(((t, n - pass_t.get(t, 0)) for t, n in all_t.items() if n - pass_t.get(t, 0) > 0), key=lambda x: -x[1])
    return {"kind": "rule", "total": total, "pass": passed, "fail": total - passed, "pct": (passed / total) if total else None,
            "rules": rules, "fail_by_type": [{"value": t, "count": n, "of": all_t[t]} for t, n in fail_t[:MAX_GROUPS]],
            "elements": total, "unit": "elements"}


def _missing(db: Session, project_id: int, card: Dict[str, Any], filters: List[Dict[str, Any]], role: Optional[str]) -> Dict[str, Any]:
    field = card.get("field") or card.get("group_by")
    if not field:
        raise ScheduleError("Choose the parameter to check")
    cond = [{"field": field, "op": "has_no_value", "value": ""}]
    all_t = _by_type(db, project_id, card, filters, None, role)
    miss_t = _by_type(db, project_id, card, filters, cond, role)
    total, missing = sum(all_t.values()), sum(miss_t.values())
    groups = sorted(({"value": t, "count": n, "of": all_t.get(t, n)} for t, n in miss_t.items()), key=lambda g: -g["count"])
    return {"kind": "missing", "field": field, "total": total, "missing": missing, "pct": (missing / total) if total else None,
            "groups": groups[:MAX_GROUPS], "elements": total, "unit": "elements"}


def _items(res: Dict[str, Any]) -> Dict[str, set]:
    out: Dict[str, set] = {}
    for r in res["rows"]:
        out.setdefault(_label(r["cells"][0]) if r["cells"] else "All", set()).update((mid, gid) for mid, gid in r["items"])
    return out


def check_elements(db: Session, project_id: int, card: Dict[str, Any], filters: List[Dict[str, Any]], role: Optional[str],
                   which: str, type_value: Optional[str] = None) -> Dict[str, List[str]]:
    """Rule card: the failing (or passing) elements, optionally of one type. Missing card: elements without a value."""
    kind = card.get("kind")
    if kind == "missing":
        field = card.get("field") or card.get("group_by")
        res = run(db, project_id, _spec({**card, "group_by": TYPE, "measure": "b:count"}, filters,
                                        [{"field": field, "op": "has_no_value", "value": ""}]), role, keep_items=True)
        sel = set().union(*[v for t, v in _items(res).items() if type_value in (None, t)]) if res["rows"] else set()
    elif kind == "rule":
        rules = _rules(card)
        all_i = _items(run(db, project_id, _spec({**card, "group_by": TYPE, "measure": "b:count"}, filters), role, keep_items=True))
        pass_i = _items(run(db, project_id, _spec({**card, "group_by": TYPE, "measure": "b:count"}, filters, rules), role, keep_items=True))
        sel = set()
        for t, items in all_i.items():
            if type_value is not None and t != type_value:
                continue
            p = pass_i.get(t, set())
            sel |= (items & p) if which == "pass" else (items - p)
    else:
        raise ScheduleError("Not a rule or missing-values card")
    models: Dict[str, List[str]] = {}
    for mid, gid in sorted(sel):
        models.setdefault(str(mid), []).append(gid)
    return models


def board_xlsx(db: Session, project_id: int, name: str, cards: List[Dict[str, Any]], filters: List[Dict[str, Any]], role: Optional[str]) -> bytes:
    """Every card of a board on its own sheet; rule and missing-value cards also list the elements to fix."""
    import io
    import re as _re
    from datetime import datetime

    import openpyxl
    from openpyxl.styles import Font, PatternFill

    from app.models import Element, Project

    wb = openpyxl.Workbook()
    ws0 = wb.active
    ws0.title = "Board"
    p = db.get(Project, project_id)
    ws0["A1"] = f"{name} · {p.name if p else ''}"
    ws0["A1"].font = Font(bold=True, size=14)
    ws0["A2"] = f"{datetime.utcnow():%Y-%m-%d %H:%M} UTC · Masterplan Twin · filters: " + (
        "; ".join(f"{f['field'].split(chr(31))[-1].replace('b:', '')} {f.get('op')} {f.get('value', '')}" for f in filters if f.get("enabled", True)) or "none")
    head = PatternFill("solid", fgColor="E2E8F0")
    ws0.append([])
    ws0.append(["Chart", "Type", "Result"])
    for c in ws0[4]:
        c.font, c.fill = Font(bold=True), head
    used = set()
    for i, card in enumerate(cards, 1):
        try:
            d = chart(db, project_id, card, filters, role)
        except Exception as e:  # noqa: BLE001 - a broken card is reported, the rest still exported
            ws0.append([card.get("title") or f"Chart {i}", card.get("kind"), f"Not built: {e}"])
            continue
        title = card.get("title") or f"{i}. {card.get('category', '').split(':', 1)[-1]} {card.get('kind')}"
        sheet = _re.sub(r"[\[\]:*?/\\]", "_", title)[:28] or f"Chart {i}"
        while sheet in used:
            sheet = sheet[:25] + f"_{i}"
        used.add(sheet)
        ws = wb.create_sheet(sheet)
        ws["A1"] = title
        ws["A1"].font = Font(bold=True, size=12)
        kind = d["kind"]
        if kind in ("bar", "donut"):
            ws.append([])
            ws.append(["Value", "Elements", d["unit"]])
            for g in d["groups"]:
                ws.append([g["value"], g["count"], g["measure"]])
            ws.append(["Total", d["elements"], d["total"]])
            summary = f"{len(d['groups'])} values, total {d['total']:,.2f} {d['unit']}"
        elif kind in ("total", "ratio"):
            ws.append([])
            ws.append(["Total", d["total"], d["unit"]])
            if kind == "ratio":
                ws.append(["Part", d["part"], d["unit"]])
                ws.append(["Ratio", d["ratio"]])
            summary = f"{d['total']:,.2f} {d['unit']}" + (f", ratio {d['ratio']:.1%}" if kind == "ratio" and d.get("ratio") is not None else "")
        else:
            bad = d["fail"] if kind == "rule" else d["missing"]
            summary = (f"{d['pass']:,} of {d['total']:,} pass ({(d['pct'] or 0):.1%})" if kind == "rule"
                       else f"{d['missing']:,} of {d['total']:,} missing ({(d['pct'] or 0):.1%})")
            ws.append([summary])
            ws.append([])
            ws.append(["Family and Type", "Failing" if kind == "rule" else "Missing", "Of"])
            for g in (d["fail_by_type"] if kind == "rule" else d["groups"]):
                ws.append([g["value"], g["count"], g["of"]])
            if bad:
                models = check_elements(db, project_id, card, filters, role, "fail")
                ws.append([])
                ws.append(["Elements to fix", "", "", ""])
                ws.append(["GlobalId", "IFC class", "Name", "Level"])
                n = 0
                for mid, gids in models.items():
                    for k in range(0, len(gids), 900):
                        for gid, t, nm, st in db.query(Element.global_id, Element.ifc_type, Element.name, Element.storey).filter(
                                Element.model_id == int(mid), Element.global_id.in_(gids[k:k + 900])):
                            ws.append([gid, t, nm, st])
                            n += 1
                            if n >= 50_000:
                                break
        for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
            for c in row:
                if c.value in ("Value", "Family and Type", "GlobalId", "Total", "Elements to fix"):
                    c.font = Font(bold=True)
        ws.column_dimensions["A"].width = 46
        ws0.append([title, kind, summary])
    ws0.column_dimensions["A"].width = 50
    ws0.column_dimensions["C"].width = 60
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

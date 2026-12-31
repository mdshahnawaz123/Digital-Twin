"""Change drift: the live models against the approved concept (Decision Room).

For each building of the approved concept version, compare what the live data says now:
  homes, NIA and home mix   from the unit register (units from models or Excel; concept units are left out)
  storeys above ground      from the model levels (IfcBuildingStorey with elevation > -0.5 m)
  top floor level           highest storey level minus the lowest above-ground level (m)
The unit register and the model levels use their own building names, so each concept building is paired with one of
each: automatically when the names match after tidying ("Tower-A" = "tower a"), or by an editor. Nothing is
recalculated in the concept; the approved figures are the package's own.
"""
import json
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models import ModelFile, SpatialStructure, Unit

ABOVE_GROUND = -0.5
TOL = {"homes": 0, "nia": 0.02, "storeys": 0, "top_level": 0.5}  # absolute, or a share for NIA (2 %)


def norm(name: Optional[str]) -> str:
    s = re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).strip()
    return re.sub(r"\b(the|building|bldg|block)\b", " ", s).replace(" ", "")


def live_unit_buildings(db: Session, project_id: int) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"homes": 0, "nia": 0.0, "mix": defaultdict(int)})
    for u in db.query(Unit).filter(Unit.project_id == project_id, Unit.key_source != "concept").all():
        b = out[u.building]
        b["homes"] += 1
        b["nia"] += float(u.internal_area or 0.0)
        b["mix"][u.unit_type or "?"] += 1
    return {k: {"homes": v["homes"], "nia": round(v["nia"], 1), "mix": dict(v["mix"])} for k, v in out.items()}


def live_level_buildings(db: Session, project_id: int) -> Dict[str, Dict[str, Any]]:
    """Per building name: the model with the most storeys under that name (architecture usually), its levels."""
    ms = [m.id for m in db.query(ModelFile.id).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))]
    if not ms:
        return {}
    rows = db.query(SpatialStructure.model_id, SpatialStructure.kind, SpatialStructure.name, SpatialStructure.global_id,
                    SpatialStructure.parent_global_id, SpatialStructure.elevation).filter(
        SpatialStructure.model_id.in_(ms), SpatialStructure.kind.in_(("building", "storey"))).all()
    bname = {(r.model_id, r.global_id): (r.name or "") for r in rows if r.kind == "building"}
    levels: Dict[Tuple[str, int], List[float]] = defaultdict(list)
    roofs: Dict[Tuple[str, int], List[float]] = defaultdict(list)
    for r in rows:
        if r.kind == "storey" and r.elevation is not None and (r.model_id, r.parent_global_id) in bname:
            roof = re.match(r"\s*(top of )?roof\b", r.name or "", re.IGNORECASE)
            (roofs if roof else levels)[(bname[(r.model_id, r.parent_global_id)], r.model_id)].append(float(r.elevation))
    for key, els in roofs.items():      # a roof level on top is no storey (ArchiTwin Concept and Revit write one); lower down it is a floor
        top = max(levels[key], default=None)
        levels[key] += [e for e in els if top is None or e < top]
    best: Dict[str, List[float]] = {}
    for (name, _mid), els in levels.items():
        if not name:
            continue
        if name not in best or len(els) > len(best[name]):
            best[name] = els
    out = {}
    for name, els in best.items():
        above = sorted({round(e, 2) for e in els if e > ABOVE_GROUND})
        out[name] = {"storeys": len(above), "top_level": round(above[-1] - above[0], 2) if len(above) >= 2 else 0.0}
    return out


def concept_buildings(pkg: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for b in (pkg.get("outputs") or {}).get("buildings") or []:
        st = b.get("storeys") or []
        mix: Dict[str, int] = defaultdict(int)
        for u in b.get("unit_list") or []:
            mix[str(u.get("type") or u.get("kind") or "?")] += 1
        out.append({"id": str(b.get("id") or b.get("name")), "name": b.get("name") or b.get("id"), "tag": b.get("tag") or "",
                    "homes": int(b.get("units") or 0), "nia": float(b.get("nia") or 0.0), "storeys": len(st),
                    "top_level": round(float(st[-1]["base"]) - float(st[0]["base"]), 2) if len(st) >= 2 else 0.0,
                    "mix": dict(mix)})
    return out


def auto_pair(cb: Dict[str, Any], names: List[str]) -> Optional[str]:
    keys = {norm(cb["name"]), norm(cb["tag"])} - {""}
    hits = [n for n in names if norm(n) in keys]
    return hits[0] if len(hits) == 1 else None


def _metric(key: str, label: str, approved, live, unit: str) -> Dict[str, Any]:
    if live is None:
        return {"key": key, "label": label, "approved": approved, "live": None, "delta": None, "status": "unknown", "unit": unit}
    delta = round(live - approved, 2)
    tol = TOL[key] * abs(approved) if key == "nia" else TOL[key]
    return {"key": key, "label": label, "approved": approved, "live": live, "delta": delta,
            "status": "same" if abs(delta) <= tol else "drift", "unit": unit}


def compare(pkg: Dict[str, Any], pairing: Dict[str, Dict[str, Optional[str]]], units: Dict[str, Any],
            levels: Dict[str, Any]) -> Dict[str, Any]:
    unames, lnames = sorted(units), sorted(levels)
    used_u, used_l, out = set(), set(), []
    for cb in concept_buildings(pkg):
        p = pairing.get(cb["id"]) or {}
        u = p.get("units") if "units" in p else auto_pair(cb, unames)
        lv = p.get("levels") if "levels" in p else auto_pair(cb, lnames)
        u = u if u in units else None
        lv = lv if lv in levels else None
        used_u.add(u)
        used_l.add(lv)
        U, L = units.get(u) if u else None, levels.get(lv) if lv else None
        metrics = [_metric("homes", "Homes", cb["homes"], U["homes"] if U else None, ""),
                   _metric("nia", "NIA", round(cb["nia"], 1), U["nia"] if U else None, "m²"),
                   _metric("storeys", "Storeys above ground", cb["storeys"], L["storeys"] if L else None, ""),
                   _metric("top_level", "Top floor level", cb["top_level"], L["top_level"] if L else None, "m")]
        out.append({"concept": {k: cb[k] for k in ("id", "name", "tag")},
                    "units_building": u, "units_how": ("editor" if "units" in p else "name") if u else None,
                    "levels_building": lv, "levels_how": ("editor" if "levels" in p else "name") if lv else None,
                    "metrics": metrics, "mix": {"approved": cb["mix"], "live": U["mix"] if U else None}})
    drift = sum(m["status"] == "drift" for b in out for m in b["metrics"])
    unknown = sum(m["status"] == "unknown" for b in out for m in b["metrics"])
    status = "drift" if drift else ("incomplete" if unknown else "same")
    return {"buildings": out, "drift_count": drift, "unknown_count": unknown, "status": status,
            "live_unit_buildings": unames, "live_level_buildings": lnames}


def load_pairing(raw: Optional[dict], package_id: str) -> Dict[str, Dict[str, Optional[str]]]:
    return dict(((raw or {}).get(package_id) or {}))


def dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False)

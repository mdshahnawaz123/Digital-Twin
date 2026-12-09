"""Change drift (Project ▾ → Concepts → Drift): the live models against the approved concept. See app/drift.py.

Everyone on the project sees it (no money in it). Editors pair concept buildings with live buildings; pairings are kept
in project storage (drift/pairing.json), per concept package."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.concepts import _can_see_money, _load, _project
from app.auth import require_authenticated, require_editor_or_admin
from app.database import get_db
from app.drift import compare, concept_buildings, live_level_buildings, live_unit_buildings, load_pairing
from app.models import ConceptDecision, ConceptVersion
from app.storage import get_storage, project_key

router = APIRouter(prefix="/api/projects", tags=["drift"])


def _approved(db: Session, project_id: int):
    d = (db.query(ConceptDecision).filter(ConceptDecision.project_id == project_id, ConceptDecision.status == "decided")
         .order_by(ConceptDecision.decided_at.desc(), ConceptDecision.id.desc()).first())
    if d is None or d.chosen_concept_id is None:
        return None, None
    v = db.get(ConceptVersion, d.chosen_concept_id)
    return d, (v if v is not None and v.project_id == project_id else None)


def _pairing_key(db: Session, project_id: int) -> str:
    return project_key(db, project_id, "drift", "pairing.json")


@router.get("/{project_id}/drift")
def drift(project_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    d, v = _approved(db, project_id)
    if v is None:
        return {"approved": None, "status": "no_approved",
                "note": "No approved concept yet: approve one in the Decision Room, then drift is checked against it."}
    pkg = _load(v)
    pairing = load_pairing(get_storage().read_json(_pairing_key(db, project_id), {}), v.package_id)
    res = compare(pkg, pairing, live_unit_buildings(db, project_id), live_level_buildings(db, project_id))
    res["approved"] = {"concept_id": v.id, "label": d.chosen_label, "decision": d.title, "decided_by": d.decided_by,
                       "decided_at": d.decided_at, "package_id": v.package_id}

    # Executive Gatekeeper summary (homes & sellable NIA deltas across paired buildings)
    app_homes = sum(int(m["approved"] or 0) for b in res.get("buildings", []) for m in b.get("metrics", []) if m["key"] == "homes" and m["live"] is not None)
    live_homes = sum(int(m["live"] or 0) for b in res.get("buildings", []) for m in b.get("metrics", []) if m["key"] == "homes" and m["live"] is not None)
    app_nia = round(sum(float(m["approved"] or 0.0) for b in res.get("buildings", []) for m in b.get("metrics", []) if m["key"] == "nia" and m["live"] is not None), 1)
    live_nia = round(sum(float(m["live"] or 0.0) for b in res.get("buildings", []) for m in b.get("metrics", []) if m["key"] == "nia" and m["live"] is not None), 1)
    delta_nia = round(live_nia - app_nia, 1)
    verdict = "PASS" if res["status"] == "same" else ("REVIEW_REQUIRED" if res["status"] == "drift" else "PENDING_MODELS")
    res["gatekeeper"] = {
        "verdict": verdict,
        "approved_homes": app_homes,
        "live_homes": live_homes,
        "delta_homes": live_homes - app_homes,
        "approved_nia": app_nia,
        "live_nia": live_nia,
        "delta_nia": delta_nia,
    }
    if _can_see_money(request, db):
        fin = pkg.get("finance") or {}
        tot_nia = float((pkg.get("outputs") or {}).get("totals", {}).get("nia") or app_nia or 0.0)
        rev = float(fin.get("revenue") or 0.0)
        if tot_nia > 0 and rev > 0:  # only from the approved package's own revenue; no assumed sale rate
            rate = round(rev / tot_nia, 2)
            res["financial_impact"] = {
                "basis": "Approved concept revenue divided by its NIA, times the change in NIA",
                "implied_rate_aed_per_m2": rate,
                "estimated_revenue_delta_aed": round(delta_nia * rate),
                "approved_revenue_aed": round(rev),
                "approved_profit_aed": round(float(fin.get("profit"))) if fin.get("profit") is not None else None,
            }
    return res


class PairRequest(BaseModel):
    concept_building: str
    units_building: Optional[str] = None   # "" = not paired; absent = leave as is
    levels_building: Optional[str] = None


@router.post("/{project_id}/drift/pair")
def pair(project_id: int, req: PairRequest, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    _d, v = _approved(db, project_id)
    if v is None:
        raise HTTPException(status_code=400, detail="No approved concept yet")
    ids = {b["id"] for b in concept_buildings(_load(v))}
    if req.concept_building not in ids:
        raise HTTPException(status_code=404, detail="That building is not in the approved concept")
    units, levels = live_unit_buildings(db, project_id), live_level_buildings(db, project_id)
    if req.units_building and req.units_building not in units:
        raise HTTPException(status_code=400, detail="That building is not in the unit register")
    if req.levels_building and req.levels_building not in levels:
        raise HTTPException(status_code=400, detail="That building is not in the models")
    key = _pairing_key(db, project_id)
    store = get_storage()
    raw = store.read_json(key, {}) or {}
    p = dict(raw.get(v.package_id) or {})
    cur = dict(p.get(req.concept_building) or {})
    if req.units_building is not None:
        cur["units"] = req.units_building or None
    if req.levels_building is not None:
        cur["levels"] = req.levels_building or None
    p[req.concept_building] = cur
    raw[v.package_id] = p
    store.write_json(key, raw)
    return {"concept_building": req.concept_building, "pairing": cur}

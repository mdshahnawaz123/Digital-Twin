"""Decision Room (Project ▾ → Concepts → Decision Room): two or three concept versions side by side, then a record of
which one was approved, by whom, when and why.

Editors open a decision and withdraw it while it is open; admins decide. A decided record never changes: it keeps the
figures and package fingerprints of every option as they were at the decision (snapshot), so later imports cannot
rewrite history. Everyone on the project sees decisions; finance rows are for editors and admins only (as in Concepts).
Nothing here is sent to any AI.
"""
import json
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.concepts import _can_see_money, _load, _project
from app.auth import require_admin, require_authenticated, require_editor_or_admin
from app.database import get_db
from app.models import ConceptDecision, ConceptVersion, Issue

router = APIRouter(prefix="/api/projects", tags=["decisions"])

# (key, label, where, direction): direction marks the highest (+1) or lowest (-1) value in a row; 0 = no marker.
# Only rows where more (or less) is plainly what a developer looks for are marked; nothing is called "better".
ROWS = [
    ("units", "Homes", "totals", +1), ("nia", "NIA (m²)", "totals", +1), ("gfa", "GFA (m²)", "totals", 0),
    ("far", "FAR", "totals", 0), ("storeys", "Storeys", "totals", 0), ("height", "Height (m)", "totals", 0),
    ("coverage", "Coverage (%)", "totals", 0), ("efficiency_pct", "Efficiency (%)", "totals", +1),
    ("parking_margin", "Parking provided − required", "parking", +1), ("basements", "Basement levels", "parking", -1),
    ("green_pct", "Green area (%)", "landscape", +1), ("canopy_pct", "Tree canopy (%)", "landscape", +1), ("trees", "Trees", "landscape", +1),
]
MONEY_ROWS = [
    ("total_cost", "Total cost (AED)", -1), ("revenue", "Sales value (AED)", +1), ("profit", "Profit (AED)", +1), ("margin_pct", "Margin (%)", +1),
]


class DecisionCreate(BaseModel):
    title: str
    concept_ids: List[int]
    cited_markup_ids: Optional[List[int]] = None


class DecisionDecide(BaseModel):
    concept_id: int
    reason: str
    show_on_site: bool = True
    cited_markup_ids: Optional[List[int]] = None


def _decision(db: Session, project_id: int, decision_id: int) -> ConceptDecision:
    d = db.get(ConceptDecision, decision_id)
    if d is None or d.project_id != project_id:  # decision_id is not checked by the firm guard
        raise HTTPException(status_code=404, detail="Not found")
    return d


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _flat(x) -> dict:
    return {k: val for k, val in (x or {}).items() if not isinstance(val, (list, dict))}


def _option(v: ConceptVersion) -> dict:
    """The figures of one version: totals, parking and landscape from its package, finance from the stored summary."""
    t = dict(json.loads(v.totals_json or "{}"))
    try:
        out = _load(v).get("outputs") or {}
    except HTTPException:
        out = {}
    t["parking"], t["landscape"] = _flat(out.get("parking")), _flat(out.get("landscape"))
    f = json.loads(v.finance_json or "{}")
    return {"id": v.id, "label": f"v{v.version_no} · {v.option_name}".strip(" ·"), "version_no": v.version_no,
            "option_name": v.option_name, "verified": v.verified, "verify_note": v.verify_note, "on_site": bool(v.on_site),
            "placement_source": v.placement_source or "none", "inputs_hash": v.inputs_hash, "outputs_hash": v.outputs_hash,
            "totals": t, "finance": f}


def _rows(options: List[dict], money: bool) -> List[dict]:
    rows = []
    for key, label, where, direction in ROWS:
        vals = []
        for o in options:
            t = o["totals"]
            if key == "parking_margin":
                pk = t.get("parking") or {}
                req, prov = _num(pk.get("required")), _num(pk.get("provided"))
                vals.append(prov - req if req is not None and prov is not None else None)
            elif where in ("landscape", "parking"):
                vals.append(_num((t.get(where) or {}).get(key)))
            else:
                vals.append(_num(t.get(key)))
        if any(v is not None for v in vals):
            rows.append(_mark({"key": key, "label": label, "values": vals}, direction))
    if money:
        for key, label, direction in MONEY_ROWS:
            vals = [_num(o["finance"].get(key)) for o in options]
            if any(v is not None for v in vals):
                rows.append(_mark({"key": key, "label": label, "values": vals, "money": True}, direction))
    return rows


def _mark(row: dict, direction: int) -> dict:
    vals = [v for v in row["values"] if v is not None]
    row["mark"] = None
    if direction and len(vals) >= 2 and len(set(vals)) > 1:
        target = max(vals) if direction > 0 else min(vals)
        row["mark"] = {"index": [i for i, v in enumerate(row["values"]) if v == target], "kind": "highest" if direction > 0 else "lowest"}
    return row


def _view(db: Session, d: ConceptDecision, money: bool, with_rows: bool) -> dict:
    ids = json.loads(d.option_ids_json or "[]")
    if d.status == "decided":  # history: the figures as they were when decided
        snap = json.loads(d.snapshot_json or "{}")
        options = snap.get("options", [])
    else:
        found = {v.id: v for v in db.query(ConceptVersion).filter(ConceptVersion.project_id == d.project_id, ConceptVersion.id.in_(ids)).all()}
        options = [_option(found[i]) for i in ids if i in found]
    cited_ids = json.loads(getattr(d, "cited_markup_ids_json", None) or "[]")
    cited_markups = []
    if cited_ids:
        found_m = {
            m.id: m
            for m in db.query(Issue).filter(Issue.project_id == d.project_id, Issue.id.in_(cited_ids)).all()
        }
        cited_markups = [
            {
                "id": found_m[mid].id,
                "title": found_m[mid].title,
                "status": found_m[mid].status,
                "concept_version_id": found_m[mid].concept_version_id,
                "creation_author": found_m[mid].creation_author,
            }
            for mid in cited_ids
            if mid in found_m
        ]
    out = {"id": d.id, "title": d.title, "status": d.status, "created_by": d.created_by, "created_at": d.created_at,
           "chosen_concept_id": d.chosen_concept_id, "chosen_label": d.chosen_label, "decided_by": d.decided_by,
           "decided_at": d.decided_at, "reason": d.reason,
           "cited_markup_ids": cited_ids, "cited_markups": cited_markups,
           "options": [{k: v for k, v in o.items() if k not in ("totals", "finance")} for o in options]}
    if with_rows:
        out["rows"] = _rows(options, money)
    return out


def _who(user) -> str:
    return (getattr(user, "username", "") or "") if user else ""


@router.get("/{project_id}/decisions")
def list_decisions(project_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    money = _can_see_money(request, db)
    rows = db.query(ConceptDecision).filter(ConceptDecision.project_id == project_id).order_by(ConceptDecision.id.desc()).all()
    return [_view(db, d, money, False) for d in rows]


@router.post("/{project_id}/decisions", status_code=status.HTTP_201_CREATED)
def create_decision(project_id: int, req: DecisionCreate, request: Request, db: Session = Depends(get_db),
                    user=Depends(require_editor_or_admin)):
    _project(db, project_id)
    title = (req.title or "").strip()
    if not 3 <= len(title) <= 200:
        raise HTTPException(status_code=400, detail="Give the decision a title (3 to 200 characters)")
    ids = list(dict.fromkeys(req.concept_ids))
    if not 2 <= len(ids) <= 3:
        raise HTTPException(status_code=400, detail="Pick two or three different concept versions")
    found = db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id, ConceptVersion.id.in_(ids)).count()
    if found != len(ids):
        raise HTTPException(status_code=404, detail="A concept version was not found in this project")
    cited_ids = list(dict.fromkeys(req.cited_markup_ids or []))
    if cited_ids:
        found_m = db.query(Issue).filter(Issue.project_id == project_id, Issue.id.in_(cited_ids)).count()
        if found_m != len(cited_ids):
            raise HTTPException(status_code=404, detail="A cited markup issue was not found in this project")
    d = ConceptDecision(project_id=project_id, title=title, option_ids_json=json.dumps(ids), status="open",
                        created_by=_who(user), created_at=datetime.utcnow(),
                        cited_markup_ids_json=json.dumps(cited_ids))
    db.add(d)
    db.commit()
    db.refresh(d)
    return _view(db, d, _can_see_money(request, db), True)


@router.get("/{project_id}/decisions/{decision_id}")
def get_decision(project_id: int, decision_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    d = _decision(db, project_id, decision_id)
    return _view(db, d, _can_see_money(request, db), True)


@router.post("/{project_id}/decisions/{decision_id}/decide")
def decide(project_id: int, decision_id: int, req: DecisionDecide, request: Request, db: Session = Depends(get_db),
           user=Depends(require_admin)):
    """Approve one option. The reason is required; the record is then fixed, with every option's figures and fingerprints."""
    d = _decision(db, project_id, decision_id)
    if d.status != "open":
        raise HTTPException(status_code=409, detail=f"This decision is already {d.status}")
    ids = json.loads(d.option_ids_json or "[]")
    if req.concept_id not in ids:
        raise HTTPException(status_code=400, detail="Choose one of the options in this decision")
    reason = (req.reason or "").strip()
    if len(reason) < 10:
        raise HTTPException(status_code=400, detail="Say why (at least 10 characters): the reason is part of the record")
    found = {v.id: v for v in db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id, ConceptVersion.id.in_(ids)).all()}
    if set(found) != set(ids):
        raise HTTPException(status_code=409, detail="An option is no longer in the project; open a new decision")
    chosen = found[req.concept_id]
    if chosen.verified is False:
        raise HTTPException(status_code=400, detail="This version does not verify; it cannot be approved")
    options = [_option(found[i]) for i in ids]
    d.snapshot_json = json.dumps({"options": options, "taken_at": datetime.utcnow().isoformat() + "Z"}, default=str)
    d.status, d.chosen_concept_id = "decided", chosen.id
    d.chosen_label = f"v{chosen.version_no} · {chosen.option_name}".strip(" ·")
    if req.cited_markup_ids is not None:
        cited_ids = list(dict.fromkeys(req.cited_markup_ids))
        if cited_ids:
            found_m = db.query(Issue).filter(Issue.project_id == project_id, Issue.id.in_(cited_ids)).count()
            if found_m != len(cited_ids):
                raise HTTPException(status_code=404, detail="A cited markup issue was not found in this project")
        d.cited_markup_ids_json = json.dumps(cited_ids)
    d.decided_by, d.decided_at, d.reason = _who(user), datetime.utcnow(), reason[:4000]
    if req.show_on_site:
        db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id).update({ConceptVersion.on_site: False})
        chosen.on_site = True
    db.commit()
    db.refresh(d)
    return _view(db, d, _can_see_money(request, db), True)


@router.post("/{project_id}/decisions/{decision_id}/withdraw")
def withdraw(project_id: int, decision_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    d = _decision(db, project_id, decision_id)
    if d.status != "open":
        raise HTTPException(status_code=409, detail=f"This decision is already {d.status}")
    d.status = "withdrawn"
    db.commit()
    return {"id": d.id, "status": d.status}


def decided_records(db: Session, project_id: int, money: bool) -> List[dict]:
    """Every approved decision of the project, oldest first, with the figures as they were (for the handover pack)."""
    rows = (db.query(ConceptDecision).filter(ConceptDecision.project_id == project_id, ConceptDecision.status == "decided")
            .order_by(ConceptDecision.decided_at, ConceptDecision.id).all())
    return [_view(db, d, money, True) for d in rows]

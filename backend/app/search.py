"""Project search: spaces (by Number/Name or long name), storeys and models.

A compact in-memory index is built per project from the `spatial` and `model_files` tables and cached until the
project's set of ready models changes, so each query only scans a few thousand short strings (a large project: ~5,000 spaces,
~2,750 storeys, 25 models) instead of the 2.2 million element rows.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models import ModelFile, SpatialStructure


@dataclass
class _Entry:
    kind: str  # space | storey | model
    model_id: int
    global_id: Optional[str]
    name: str
    long_name: str
    storey_name: str = ""
    storey_global_id: Optional[str] = None
    building_name: str = ""
    model_name: str = ""
    key_name: str = field(default="", repr=False)
    key_long: str = field(default="", repr=False)


_cache: Dict[int, Tuple[tuple, List[_Entry]]] = {}
_lock = threading.Lock()


def _signature(db: Session, project_id: int) -> tuple:
    rows = (
        db.query(ModelFile.id, ModelFile.status, ModelFile.is_latest, ModelFile.filename)
        .filter(ModelFile.project_id == project_id)
        .order_by(ModelFile.id)
        .all()
    )
    return tuple((r[0], r[1], bool(r[2]), r[3]) for r in rows)


def _build(db: Session, project_id: int) -> List[_Entry]:
    models = (
        db.query(ModelFile)
        .filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
        .order_by(ModelFile.id)
        .all()
    )
    entries: List[_Entry] = []
    for m in models:
        label = m.filename or m.name or f"Model {m.id}"
        entries.append(_Entry("model", m.id, None, label, m.name or "", model_name=label))
    ready_ids = [m.id for m in models if m.status == "ready"]
    labels = {m.id: (m.filename or m.name or f"Model {m.id}") for m in models}
    if not ready_ids:
        return entries

    rows = (
        db.query(
            SpatialStructure.model_id,
            SpatialStructure.global_id,
            SpatialStructure.kind,
            SpatialStructure.name,
            SpatialStructure.long_name,
            SpatialStructure.parent_global_id,
        )
        .filter(SpatialStructure.model_id.in_(ready_ids))
        .all()
    )
    nodes: Dict[Tuple[int, str], tuple] = {(r[0], r[1]): r for r in rows}

    def ancestor(model_id: int, gid: Optional[str], kind: str) -> Optional[tuple]:
        seen = 0
        while gid and seen < 20:
            node = nodes.get((model_id, gid))
            if node is None:
                return None
            if node[2] == kind:
                return node
            gid = node[5]
            seen += 1
        return None

    for r in rows:
        model_id, gid, kind, name, long_name, parent = r
        if kind not in ("space", "storey"):
            continue
        storey = ancestor(model_id, parent, "storey") if kind == "space" else r
        building = ancestor(model_id, parent, "building")
        entries.append(
            _Entry(
                kind=kind,
                model_id=model_id,
                global_id=gid,
                name=name or "",
                long_name=long_name or "",
                storey_name=(storey[3] or "") if storey else "",
                storey_global_id=storey[1] if storey else None,
                building_name=(building[3] or "") if building else "",
                model_name=labels.get(model_id, ""),
            )
        )
    for e in entries:
        e.key_name = e.name.casefold()
        e.key_long = e.long_name.casefold()
    return entries


def _index(db: Session, project_id: int) -> List[_Entry]:
    sig = _signature(db, project_id)
    with _lock:
        cached = _cache.get(project_id)
        if cached and cached[0] == sig:
            return cached[1]
    entries = _build(db, project_id)
    with _lock:
        _cache[project_id] = (sig, entries)
    return entries


def _rank(e: _Entry, q: str) -> Optional[int]:
    if e.key_name == q:
        return 0
    if e.key_name.startswith(q):
        return 1
    if q in e.key_name:
        return 2
    if e.key_long == q:
        return 3
    if e.key_long.startswith(q):
        return 4
    if q in e.key_long:
        return 5
    return None


LIMITS = {"space": 15, "storey": 8, "model": 5}


def search_project(db: Session, project_id: int, query: str) -> dict:
    q = (query or "").strip().casefold()
    out: Dict[str, list] = {"space": [], "storey": [], "model": []}
    totals = {"space": 0, "storey": 0, "model": 0}
    if len(q) < 1:
        return {"query": query, "results": [], "totals": totals}
    scored: Dict[str, List[Tuple[int, str, _Entry]]] = {"space": [], "storey": [], "model": []}
    for e in _index(db, project_id):
        r = _rank(e, q)
        if r is not None:
            scored[e.kind].append((r, e.key_name, e))
    results = []
    for kind in ("space", "storey", "model"):
        lst = sorted(scored[kind], key=lambda t: (t[0], len(t[1]), t[1]))
        totals[kind] = len(lst)
        for _r, _k, e in lst[: LIMITS[kind]]:
            if kind == "space":
                context = " · ".join(x for x in [e.building_name, e.storey_name, e.model_name] if x)
            elif kind == "storey":
                context = " · ".join(x for x in [e.building_name, e.model_name] if x)
            else:
                context = "model file"
            results.append(
                {
                    "kind": kind,
                    "model_id": e.model_id,
                    "global_id": e.global_id,
                    "name": e.name,
                    "long_name": e.long_name,
                    "storey_name": e.storey_name,
                    "storey_global_id": e.storey_global_id,
                    "building_name": e.building_name,
                    "model_name": e.model_name,
                    "context": context,
                }
            )
    return {"query": query, "results": results, "totals": totals}


def clear_search_cache(project_id: Optional[int] = None) -> None:
    with _lock:
        if project_id is None:
            _cache.clear()
        else:
            _cache.pop(project_id, None)

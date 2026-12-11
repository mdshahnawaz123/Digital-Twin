"""W2: guided walk tours. A tour is a route recorded in Walk mode (eye position, yaw and pitch sampled a few times a
second) that the viewer replays as a smooth cinematic walk-through. Tours are small JSON files in the
firm's storage (app.storage: firms/<firm>/projects/<project>/tours/<id>.json), never the database. Writing is editor/admin only.
"""
import math
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

MAX_POINTS = 5000
MAX_NAME = 80
MAX_TOURS = 200
_ID_RE = re.compile(r"^[0-9a-f]{32}$")


class TourError(ValueError):
    pass


def _prefix(project_id: int) -> str:
    """Platform F3: tours live in the firm's storage; an old data/tours/<id>/ folder is adopted once."""
    from app.config import settings
    from app.storage import adopt_legacy_dir, get_storage, project_key

    prefix = project_key(None, project_id, "tours") + "/"
    adopt_legacy_dir(get_storage(), settings.data_dir / "tours" / str(int(project_id)), prefix)
    return prefix


def _key(project_id: int, tour_id: str) -> str:
    if not isinstance(tour_id, str) or not _ID_RE.match(tour_id):
        raise TourError("Invalid tour id")
    return f"{_prefix(project_id)}{tour_id}.json"


def _num(v: Any, lo: float, hi: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not (lo <= v <= hi):
        raise TourError("Tour points must be finite numbers in range")
    return round(float(v), 4)


def validate(body: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(body, dict):
        raise TourError("Tour must be an object")
    name = str(body.get("name") or "").strip()
    name = re.sub(r"[\x00-\x1f<>]", "", name)
    if not name:
        raise TourError("Give the tour a name")
    if len(name) > MAX_NAME:
        raise TourError(f"Tour name is longer than {MAX_NAME} characters")
    pts = body.get("points")
    if not isinstance(pts, list) or len(pts) < 2:
        raise TourError("A tour needs at least 2 points (walk a little while recording)")
    if len(pts) > MAX_POINTS:
        raise TourError(f"A tour can have at most {MAX_POINTS} points")
    out: List[Dict[str, float]] = []
    t_prev = -1.0
    for p in pts:
        if not isinstance(p, dict):
            raise TourError("Each tour point must be an object")
        q = {k: _num(p.get(k), -1e6, 1e6) for k in ("x", "y", "z")}
        q["yaw"] = _num(p.get("yaw"), -1e4, 1e4)
        q["pitch"] = _num(p.get("pitch"), -1.6, 1.6)
        q["t"] = _num(p.get("t"), 0, 7200)
        if q["t"] < t_prev:
            raise TourError("Tour point times must not go backwards")
        t_prev = q["t"]
        out.append(q)
    return {"name": name, "points": out}


def save(project_id: int, body: Dict[str, Any], user: str = "") -> Dict[str, Any]:
    tour = validate(body)
    from app.storage import get_storage

    store = get_storage()
    if len(store.list(_prefix(project_id))) >= MAX_TOURS:
        raise TourError(f"This project already has {MAX_TOURS} tours; delete some first")
    tid = uuid.uuid4().hex
    tour.update(id=tid, project_id=int(project_id), created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                created_by=user or "", duration_s=tour["points"][-1]["t"])
    store.write_json(_key(project_id, tid), tour)
    return _summary(tour)


def _summary(t: Dict[str, Any]) -> Dict[str, Any]:
    pts = t.get("points") or []
    length = sum(math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"])) for a, b in zip(pts, pts[1:]))
    return {"id": t["id"], "name": t["name"], "created_at": t.get("created_at"), "created_by": t.get("created_by", ""),
            "duration_s": round(float(t.get("duration_s") or 0), 1), "points": len(pts), "length_m": round(length, 1)}


def list_tours(project_id: int) -> List[Dict[str, Any]]:
    from app.storage import get_storage

    store = get_storage()
    out = []
    for k in store.list(_prefix(project_id)):
        try:
            out.append(_summary(store.read_json(k)))
        except (ValueError, KeyError, OSError, TypeError):
            continue
    return sorted(out, key=lambda t: t.get("created_at") or "", reverse=True)


def get(project_id: int, tour_id: str) -> Dict[str, Any]:
    from app.storage import get_storage

    t = get_storage().read_json(_key(project_id, tour_id))
    if t is None:
        raise FileNotFoundError(tour_id)
    return t


def delete(project_id: int, tour_id: str) -> None:
    from app.storage import get_storage

    if not get_storage().delete(_key(project_id, tour_id)):
        raise FileNotFoundError(tour_id)

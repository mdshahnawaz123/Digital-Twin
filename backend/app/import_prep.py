"""Prepare a model's data right after import, so the first BOQ / schedule / board / material view is fast, and check
that what was stored matches the IFC file (2026-11-11).

Runs in the background job that follows processing (the model is already READY and visible in 3D):
  1. material layers of the model  -> data/cache/materials   (app.materials)
  2. quantities, incl. the geometry fallback for elements without quantity properties -> data/cache/cost (app.cost)
  3. import report: every product (IfcElement, IfcSpace) of the IFC must be in the store; how many elements carry
     properties, quantities (from the model / measured from geometry / none) and materials
     -> data/cache/import_report/<model id>.json
"""
import json
import logging
import queue
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Element, ModelFile, PropertyRecord

log = logging.getLogger("masterplan.prep")


def report_file(model_id: int) -> Path:
    d = settings.data_dir / "cache" / "import_report"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{int(model_id)}.json"


def load_report(model_id: int) -> Optional[Dict[str, Any]]:
    try:
        return json.loads(report_file(model_id).read_text("utf-8"))
    except (OSError, ValueError):
        return None


def prepare_model(db: Session, model: ModelFile) -> Dict[str, Any]:
    """Read-only on the database (caches and the report are files)."""
    from app import cost, materials
    from app.unit_rules import resolve_ifc_path

    t0 = time.time()
    rep: Dict[str, Any] = {"model_id": model.id, "file": model.filename, "version": model.version}
    stored = {g for (g,) in db.query(Element.global_id).filter(Element.model_id == model.id)}
    rep["stored_elements"] = len(stored)
    rep["property_values"] = db.query(func.count(PropertyRecord.id)).filter(PropertyRecord.model_id == model.id).scalar() or 0
    rep["elements_with_properties"] = (db.query(func.count(func.distinct(PropertyRecord.global_id)))
                                       .filter(PropertyRecord.model_id == model.id).scalar() or 0)

    # 3. the IFC file against the store
    path = resolve_ifc_path(model)
    if path is not None:
        try:
            import ifcopenshell

            f = ifcopenshell.open(str(path))
            in_ifc = {e.GlobalId for e in f.by_type("IfcElement")} | {e.GlobalId for e in f.by_type("IfcSpace")}
            rep["ifc_products"] = len(in_ifc)
            rep["missing_in_store"] = len(in_ifc - stored)
            del f
        except Exception as e:  # noqa: BLE001
            rep["ifc_error"] = type(e).__name__
    else:
        rep["ifc_error"] = "IFC file not found"

    # 1. materials (all latest models of the project that have no cache yet; normally just this one)
    try:
        materials.prepare(db, model.project_id, background=False)
        mf = materials._cache_file(model)
        if mf.exists():
            data = json.loads(mf.read_text("utf-8"))
            rep["elements_with_material"] = sum(1 for v in data.values() if (v or {}).get("kind") not in (None, "none"))
    except Exception as e:  # noqa: BLE001
        log.warning("Import prep: materials failed for model %s: %s", model.id, type(e).__name__)

    # 2. quantities (fills the geometry-fallback cache on disk)
    try:
        rows = cost.element_quantities(db, model.project_id, models=[model])
        src: Dict[str, int] = {}
        none = 0
        for r in rows:
            if r["area"] is None and r["volume"] is None and r["length"] is None:
                none += 1
            else:
                src[r["source"]] = src.get(r["source"], 0) + 1
        rep["physical_elements"] = len(rows)
        rep["quantities"] = {"from_model": src.get("model", 0), "from_geometry": src.get("geometry", 0) + src.get("model+geometry", 0),
                             "none": none}
    except Exception as e:  # noqa: BLE001
        log.warning("Import prep: quantities failed for model %s: %s", model.id, type(e).__name__)

    rep["ok"] = rep.get("missing_in_store") == 0
    rep["seconds"] = round(time.time() - t0, 1)
    rep["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    report_file(model.id).write_text(json.dumps(rep), "utf-8")
    return rep


# ------------------------------------------------------------------ background queue (one model at a time)
_queue: "queue.Queue[int]" = queue.Queue()
_thread: Optional[threading.Thread] = None
_qlock = threading.Lock()
_current: Dict[str, Any] = {}


def _run_queue() -> None:
    from app.database import get_session_factory

    while True:
        mid = _queue.get()
        _current["model_id"] = mid
        db = get_session_factory()()
        try:
            m = db.get(ModelFile, mid)
            if m is not None and m.status == "ready":
                prepare_model(db, m)
        except Exception as e:  # noqa: BLE001
            log.warning("Data preparation failed for model %s: %s", mid, type(e).__name__)
        finally:
            db.rollback()
            db.close()
            _current.pop("model_id", None)
            _queue.task_done()


def queue_prepare(model_id: int) -> None:
    """Prepare this model's data in the background (one model at a time, beside the processing queue)."""
    global _thread
    with _qlock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_run_queue, daemon=True, name="DataPrep")
            _thread.start()
    _queue.put(int(model_id))


def wait_idle(timeout: float = 120.0) -> bool:
    """Tests: wait until the queue is empty."""
    end = time.time() + timeout
    while time.time() < end:
        if _queue.unfinished_tasks == 0:
            return True
        time.sleep(0.05)
    return False

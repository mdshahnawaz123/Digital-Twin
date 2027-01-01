"""ACC connector routes (Project ▾ → ☁ ACC). See app/acc.py.

/api/acc/...                    the APS app (admin), Autodesk sign-in per user, browsing ACC hubs/projects/folders
/api/projects/{id}/acc/...      link sets: IFC geometry + NWD/NWC parameters linked by GlobalId

Editors and admins connect, browse and build link sets; everyone on the project sees the linked NWD parameters of an
element (price/cost parameters hidden from viewers, as everywhere). Separate from the normal upload: imported IFCs
become model versions of the project, everything else lives in data/acc."""
import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import acc
from app.account_link import hosted
from app.auth import get_current_user, get_effective_role, require_admin, require_authenticated, require_editor_or_admin
from app.config import settings
from app.database import get_db, get_session_factory
from app.model_files import local_model_path, store_model_file
from app.models import Element, Job, LiveValue, ModelCheckResult, ModelFile, Project, Unit
from app.schedules import visible_field

log = logging.getLogger("masterplan.acc")
DESKTOP_ONLY = "Autodesk Construction Cloud works in the desktop version. The web version cannot keep an Autodesk key for each firm yet."


def _desktop_only(request: Request) -> None:
    """The Autodesk app key is one setting for the whole installation, so on the shared web version nobody may save or use one:
    it would open one firm's Autodesk projects to all others. What was imported into a project can still be read."""
    if hosted() and request.url.path != "/api/acc/status" and not (request.method == "GET" and request.url.path.startswith("/api/projects/")):
        raise HTTPException(status_code=403, detail=DESKTOP_ONLY)


router = APIRouter(dependencies=[Depends(_desktop_only)], tags=["acc"])
_running: Dict[str, threading.Thread] = {}
_run_lock = threading.Lock()


def _ukey(user) -> str:
    return f"user_{user.id}" if user is not None else "local"


def _err(e: acc.AccError):
    raise HTTPException(status_code=e.status, detail=str(e))


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


# ------------------------------------------------------------------------------------------------ app + sign-in
class AppSettings(BaseModel):
    client_id: str
    client_secret: Optional[str] = None
    callback_url: Optional[str] = None
    access: Optional[str] = None


@router.get("/api/acc/status")
def acc_status(user=Depends(get_current_user), _u=Depends(require_authenticated)):
    if hosted():
        return {"configured": False, "connected": False, "hosted": True, "message": DESKTOP_ONLY}
    return {"configured": acc.is_configured(), "connected": acc.is_connected(_ukey(user)), "access": acc.app_settings()["access"],
            "app": acc.public_app_settings()}


@router.put("/api/acc/app")
def acc_save_app(body: AppSettings, _u=Depends(require_admin)):
    try:
        return acc.save_app_settings(body.client_id, body.client_secret, body.callback_url, body.access)
    except acc.AccError as e:
        _err(e)


@router.post("/api/acc/login")
def acc_login(user=Depends(get_current_user), _u=Depends(require_editor_or_admin)):
    try:
        return {"url": acc.login_url(_ukey(user))}
    except acc.AccError as e:
        _err(e)


@router.get("/api/acc/callback")
def acc_callback(code: str = Query(..., max_length=2000), state: str = Query(..., max_length=200),
                 user=Depends(get_current_user), _u=Depends(require_editor_or_admin)):
    try:
        acc.finish_login(code, state, _ukey(user))
    except acc.AccError as e:
        return HTMLResponse(f"<p style='font-family:sans-serif'>{str(e)}</p><p><a href='/'>Back to ArchiTwin Hub</a></p>",
                            status_code=e.status)
    return RedirectResponse("/?acc=connected", status_code=303)


@router.post("/api/acc/logout")
def acc_logout(user=Depends(get_current_user), _u=Depends(require_editor_or_admin)):
    acc.logout(_ukey(user))
    return {"connected": False}


# ------------------------------------------------------------------------------------------------ browsing
@router.get("/api/acc/hubs")
def acc_hubs(user=Depends(get_current_user), _u=Depends(require_editor_or_admin)):
    try:
        return acc.hubs(_ukey(user))
    except acc.AccError as e:
        _err(e)


@router.get("/api/acc/hubs/{hub_id}/projects")
def acc_projects(hub_id: str, user=Depends(get_current_user), _u=Depends(require_editor_or_admin)):
    try:
        return acc.projects(_ukey(user), hub_id)
    except acc.AccError as e:
        _err(e)


@router.get("/api/acc/hubs/{hub_id}/projects/{acc_project}/folders")
def acc_top_folders(hub_id: str, acc_project: str, user=Depends(get_current_user), _u=Depends(require_editor_or_admin)):
    try:
        return acc.top_folders(_ukey(user), hub_id, acc_project)
    except acc.AccError as e:
        _err(e)


@router.get("/api/acc/projects/{acc_project}/folders/{folder_id}")
def acc_folder(acc_project: str, folder_id: str, user=Depends(get_current_user), _u=Depends(require_editor_or_admin)):
    try:
        return acc.folder_contents(_ukey(user), acc_project, folder_id)
    except acc.AccError as e:
        _err(e)


# ------------------------------------------------------------------------------------------------ link sets
class FileRef(BaseModel):
    id: str
    name: str


class LinkSetIn(BaseModel):
    name: str
    hub: Dict[str, Any]
    acc_project: Dict[str, Any]
    geometry: List[FileRef] = []
    params: Optional[FileRef] = None   # NWD / NWC; leave out for IFC-only (geometry and data both from the IFC)
    folder: Optional[FileRef] = None   # follow this ACC folder: IFC files added later are imported too


@router.get("/api/projects/{project_id}/acc/sets")
def list_sets(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    from app.import_prep import load_report

    out = []
    for s in acc.list_links(project_id):
        m = acc.load_match(project_id, s["id"])
        geo = []
        for g in s["geometry"]:
            mf = db.get(ModelFile, g["model_id"]) if g.get("model_id") else None
            geo.append({**g, "status": mf.status if mf is not None else None, "elements": mf.element_count if mf is not None else None,
                        "report": load_report(mf.id) if mf is not None and mf.status == "ready" else None})
        out.append({**s, "geometry": geo, "stats": (m or {}).get("stats"), "running": s["id"] in _running})
    return out


@router.post("/api/projects/{project_id}/acc/sets")
def create_set(project_id: int, body: LinkSetIn, db: Session = Depends(get_db), user=Depends(get_current_user),
               _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    try:
        return acc.new_link(project_id, body.name, body.hub, body.acc_project, [g.model_dump() for g in body.geometry],
                            body.params.model_dump() if body.params else None, user.username if user is not None else "local",
                            body.folder.model_dump() if body.folder else None)
    except acc.AccError as e:
        _err(e)


@router.delete("/api/projects/{project_id}/acc/sets/{set_id}")
def delete_set(project_id: int, set_id: str, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    if set_id in _running:
        raise HTTPException(status_code=409, detail="This link set is busy; try again when it has finished")
    acc.delete_link(project_id, set_id)
    return {"deleted": set_id}


def _start(project_id: int, set_id: str, target, *args):
    with _run_lock:
        if set_id in _running:
            raise HTTPException(status_code=409, detail="This link set is already working")
        t = threading.Thread(target=_guarded, args=(project_id, set_id, target) + args, daemon=True, name=f"acc-{set_id}")
        _running[set_id] = t
    t.start()


def _guarded(project_id: int, set_id: str, target, *args):
    try:
        target(project_id, set_id, *args)
    except acc.AccError as e:
        _state(project_id, set_id, message=str(e), error=True)
    except Exception:  # noqa: BLE001
        log.exception("ACC job failed")
        _state(project_id, set_id, message="Something went wrong; see the server log", error=True)
    finally:
        _running.pop(set_id, None)


def _state(project_id: int, set_id: str, error: bool = False, **changes):
    s = acc.get_link(project_id, set_id)
    st = dict(s.get("state") or {})
    st.update(changes)
    st["error"] = error
    st["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    acc.update_link(project_id, set_id, state=st)


@router.post("/api/projects/{project_id}/acc/sets/{set_id}/import-geometry")
def import_geometry(project_id: int, set_id: str, db: Session = Depends(get_db), user=Depends(get_current_user),
                    _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    try:
        acc.get_link(project_id, set_id)
        acc.access_token(_ukey(user))
    except acc.AccError as e:
        _err(e)
    _start(project_id, set_id, _do_import, _ukey(user))
    return {"started": True}


def register_ifc(db: Session, project_id: int, path: Path, filename: str, previous_model_id: Optional[int]) -> ModelFile:
    """Make a model (version) from a downloaded IFC, like an upload; the same file again gives the existing model."""
    from app.worker import notify_new_job

    with open(path, "rb") as f:
        if b"ISO-10303-21" not in f.read(512):
            raise acc.AccError(f"{filename} is not an IFC file")
    sha = acc.sha256_file(path)
    dup = db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.sha256 == sha).first()
    if dup:
        if not dup.ifc_path or not Path(dup.ifc_path).exists():  # an earlier import was interrupted: finish it
            dest = settings.uploads_dir / f"{dup.id}.ifc"
            path.replace(dest)
            dup.ifc_path, dup.frag_path = str(dest), str(settings.frags_dir / f"{dup.id}.frag")
            store_model_file(db, dup, "ifc", dest)
            if not db.query(Job.id).filter(Job.model_id == dup.id, Job.kind == "process_ifc").first():
                db.add(Job(model_id=dup.id, kind="process_ifc", status="queued"))
            db.commit()
            notify_new_job()
        else:
            path.unlink(missing_ok=True)
        return dup
    stem = Path(filename).stem
    parent = db.get(ModelFile, previous_model_id) if previous_model_id else None
    if parent is not None and parent.project_id != project_id:
        parent = None
    if parent is not None and not parent.is_latest:
        root = parent.parent_model_id or parent.id
        parent = db.query(ModelFile).filter(((ModelFile.id == root) | (ModelFile.parent_model_id == root)),
                                            ModelFile.is_latest == True).first() or parent  # noqa: E712
    version, root_id = 1, None
    if parent is not None:
        version, root_id = parent.version + 1, parent.parent_model_id or parent.id
        parent.is_latest = False
    m = ModelFile(project_id=project_id, name=parent.name if parent is not None else stem, filename=Path(filename).name,
                  ifc_path="", frag_path=None, sha256=sha, status="uploaded", version=version, parent_model_id=root_id, is_latest=True)
    db.add(m)
    db.commit()
    db.refresh(m)
    dest = settings.uploads_dir / f"{m.id}.ifc"
    path.replace(dest)
    m.ifc_path, m.frag_path = str(dest), str(settings.frags_dir / f"{m.id}.frag")
    store_model_file(db, m, "ifc", dest)
    db.add(Job(model_id=m.id, kind="process_ifc", status="queued"))
    db.commit()
    db.refresh(m)
    notify_new_job()
    return m


DOWNLOADS_AT_ONCE = 3


def _do_import(project_id: int, set_id: str, ukey: str):
    """Download what changed in ACC (3 files at a time) and hand each IFC to the processing queue as soon as it is
    here. A file whose ACC version is already imported is not downloaded again."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    s = acc.get_link(project_id, set_id)
    geo = [dict(g) for g in s["geometry"]]
    acc_pid = s["acc_project"]["id"]
    if s.get("folder"):  # IFC files added to the followed folder since last time
        known = {g["item_id"] for g in geo}
        for e in acc.folder_contents(ukey, acc_pid, s["folder"]["id"]):
            if e["kind"] == "geometry" and e["id"] not in known and len(geo) < 60:
                geo.append({"item_id": e["id"], "name": e["name"], "version": None, "model_id": None})
        acc.update_link(project_id, set_id, geometry=geo)
    settings.ensure_directories()
    _state(project_id, set_id, geometry="checking", message=f"Checking {len(geo)} IFC files in ACC…")
    lock = threading.Lock()
    done = {"n": 0, "new": 0, "same": 0}
    errors: List[str] = []

    def one(i: int):
        g = geo[i]
        v = acc.tip_version(ukey, acc_pid, g["item_id"])
        vnum = (v.get("attributes") or {}).get("versionNumber")
        db = get_session_factory()()
        try:
            have = db.get(ModelFile, g["model_id"]) if g.get("model_id") else None
            if have is not None and have.project_id == project_id and vnum is not None and g.get("version") == vnum:
                with lock:
                    done["same"] += 1
                return
        finally:
            db.close()
        tmp = settings.uploads_dir / f"acc_staging_{set_id}_{i}.tmp"
        try:
            acc.download_version(ukey, v, tmp, settings.max_upload_size_bytes)
            with lock:  # one writer at a time
                for attempt in range(4):
                    db = get_session_factory()()
                    try:
                        m = register_ifc(db, project_id, tmp, g["name"], g.get("model_id"))
                        g.update(model_id=m.id, version=vnum)
                        break
                    except OperationalError:  # the database was busy for longer than its wait: try again
                        db.rollback()
                        if attempt == 3:
                            raise acc.AccError("The database was busy; press Sync again to import this file", 503)
                        time.sleep(5)
                    finally:
                        db.close()
                done["new"] += 1
                acc.update_link(project_id, set_id, geometry=geo)
        finally:
            tmp.unlink(missing_ok=True)

    with ThreadPoolExecutor(max_workers=DOWNLOADS_AT_ONCE, thread_name_prefix=f"acc-dl-{set_id}") as pool:
        futs = {pool.submit(one, i): i for i in range(len(geo))}
        for fut in as_completed(futs):
            g = geo[futs[fut]]
            try:
                fut.result()
            except acc.AccError as e:
                errors.append(f"{g['name']}: {e}")
            except Exception as e:  # noqa: BLE001
                log.exception("ACC import of one file failed")
                errors.append(f"{g['name']}: {type(e).__name__}")
            with lock:
                done["n"] += 1
                _state(project_id, set_id, geometry="downloading", message=f"Checked {done['n']} of {len(geo)} files "
                       f"({done['new']} downloaded, {done['same']} unchanged)…")
    acc.update_link(project_id, set_id, geometry=geo)
    msg = f"{done['new']} IFC file(s) imported, {done['same']} unchanged."
    if done["new"]:
        msg += " The 3D models and their data are being prepared."
    if errors:
        _state(project_id, set_id, error=True, geometry="imported with errors", message=(msg + " Failed: " + "; ".join(errors))[:600])
    else:
        _state(project_id, set_id, geometry="imported", message=msg)


@router.post("/api/projects/{project_id}/acc/sets/{set_id}/read-parameters")
def read_parameters(project_id: int, set_id: str, db: Session = Depends(get_db), user=Depends(get_current_user),
                    _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    try:
        acc.get_link(project_id, set_id)
        acc.access_token(_ukey(user))
    except acc.AccError as e:
        _err(e)
    _start(project_id, set_id, _do_params, _ukey(user))
    return {"started": True}


def _do_params(project_id: int, set_id: str, ukey: str):
    s = acc.get_link(project_id, set_id)
    if not s.get("params"):
        raise acc.AccError("This set is IFC only: its parameters come from the IFC files", 409)
    p = dict(s["params"])
    region = s["hub"].get("region", "US")
    say = lambda msg: _state(project_id, set_id, params="reading", message=msg)  # noqa: E731
    say(f"Reading parameters of {p['name']}…")
    v = acc.tip_version(ukey, s["acc_project"]["id"], p["item_id"])
    vnum = (v.get("attributes") or {}).get("versionNumber")
    full = acc.full_db_path(project_id, set_id)
    if full.exists() and p.get("version") == vnum and p.get("version") is not None:
        say(f"Version {vnum} is already here; linking again")
    else:
        info = acc.property_db_info(ukey, v, region)
        if info and info["size"] > acc.BIG_DB_BYTES:
            say(f"Big model: downloading its parameter database once ({info['size'] / 1024 ** 3:.1f} GB)…")
            acc.download_property_db(info, full, say)
        else:
            try:
                objs = acc.read_properties(ukey, v, region, progress=say, tries=36)
                acc.objects_to_db(objs, full)
            except acc.AccError as e:
                if e.status != 504 or not info:
                    raise
                say("Autodesk is slow to prepare the parameters; downloading the parameter database instead…")
                acc.download_property_db(info, full, say)
        p["version"] = vnum
        acc.update_link(project_id, set_id, params=p)
    _state(project_id, set_id, params="read", message="Parameters read")
    _do_match(project_id, set_id)


@router.post("/api/projects/{project_id}/acc/sets/{set_id}/link")
def relink(project_id: int, set_id: str, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    try:
        acc.get_link(project_id, set_id)
    except acc.AccError as e:
        _err(e)
    _start(project_id, set_id, _do_match)
    return {"started": True}


def ifc_models_for(db: Session, project_id: int, link: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for g in link["geometry"]:
        m = db.get(ModelFile, g.get("model_id")) if g.get("model_id") else None
        if m is None or m.project_id != project_id:
            continue
        if m.status != "ready":
            raise acc.AccError(f"{g['name']} is still being prepared ({m.status}); link again when it is ready", 409)
        gids = {r[0] for r in db.query(Element.global_id).filter(Element.model_id == m.id)}
        p = local_model_path(db, m, "ifc")
        tags: Dict[str, str] = {}
        if p is not None:
            try:
                tags = {t: gid for t, gid in acc.ifc_tags(p).items() if gid in gids}
            except Exception:  # noqa: BLE001 - tags are only the last resort
                log.warning("Could not read IFC tags of model %s", m.id)
        out.append({"model_id": m.id, "name": g["name"], "global_ids": gids, "tags": tags})
    return out


def _do_match(project_id: int, set_id: str):
    s = acc.get_link(project_id, set_id)
    full = acc.full_db_path(project_id, set_id)
    if not full.exists():
        raise acc.AccError("Read the parameters first", 409)
    db = get_session_factory()()
    try:
        models = ifc_models_for(db, project_id, s)
    finally:
        db.close()
    if not models:
        raise acc.AccError("Import the IFC geometry first", 409)
    say = lambda msg: _state(project_id, set_id, linking="linking", message=msg)  # noqa: E731
    say("Linking parameters to the IFC by GlobalId…")
    res = acc.match(acc.iter_db_objects(full, say), models)
    say("Copying the parameters of the linked elements…")
    acc.build_params_db(full, acc.params_db_path(project_id, set_id),
                        {d for links in res["links"].values() for d in links.values()})
    acc.save_match(project_id, set_id, res)
    st = res["stats"]
    _state(project_id, set_id, linking="linked",
           message=f"Linked {st['linked_ifc_elements']:,} of {st['ifc_elements']:,} IFC elements ({st['linked_pct']}%)")


@router.get("/api/projects/{project_id}/acc/sets/{set_id}/report")
def link_report(project_id: int, set_id: str, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    try:
        s = acc.get_link(project_id, set_id)
    except acc.AccError as e:
        _err(e)
    m = acc.load_match(project_id, set_id) or {}
    return {"set": s, "stats": m.get("stats"), "unmatched": m.get("unmatched", []),
            "linked": {k: list(v.keys()) for k, v in (m.get("links") or {}).items()}}


@router.get("/api/projects/{project_id}/acc/element")
def element_params(project_id: int, request: Request, model_id: int = Query(...), global_id: str = Query(..., max_length=64),
                   db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    role = get_effective_role(request, db)
    out = []
    for e in acc.element_parameters(project_id, model_id, global_id):
        groups = {}
        for cat, props in e["groups"].items():
            if not isinstance(props, dict) or cat.startswith("__"):
                continue
            keep = {k: v for k, v in props.items() if visible_field(role, cat, k) and not k.startswith("__")}
            if keep:
                groups[cat] = keep
        out.append({**e, "groups": groups})
    return out


# ------------------------------------------------------------------------------------------------ own project
class MoveIn(BaseModel):
    name: Optional[str] = None


def move_set_to_project(db: Session, project_id: int, set_id: str, name: str, org_id) -> Project:
    """Give a link set its own Masterplan Twin project: every version of its models moves there, the new project's
    origin is the first model's position (so the models sit around 0,0 and the camera frames them), and the link set
    moves with them. Checks, units and live values of those models in the old project are dropped (rebuilt there)."""
    s = acc.get_link(project_id, set_id)
    roots = [g["model_id"] for g in s["geometry"] if g.get("model_id")]
    if not roots:
        raise acc.AccError("Sync the IFC files first", 409)
    old = db.get(Project, project_id)
    models: List[ModelFile] = []
    for mid in roots:
        m = db.get(ModelFile, mid)
        if m is None or m.project_id != project_id:
            continue
        root = m.parent_model_id or m.id
        models += db.query(ModelFile).filter(ModelFile.project_id == project_id,
                                             (ModelFile.id == root) | (ModelFile.parent_model_id == root)).all()
    models = list({m.id: m for m in models}.values())
    if not models:
        raise acc.AccError("The models of this set are no longer in this project", 409)
    first = min(models, key=lambda m: m.id)
    oe, on, oz = (old.origin_easting or 0.0), (old.origin_northing or 0.0), (old.origin_elevation or 0.0)
    new = Project(name=name, description=f"From ACC: {s['acc_project'].get('name', '')}", is_confidential=bool(old.is_confidential),
                  org_id=org_id if org_id is not None else old.org_id,
                  origin_easting=oe + (first.place_x or 0.0), origin_northing=on + (first.place_y or 0.0),
                  origin_elevation=oz + (first.place_z or 0.0), origin_crs=old.origin_crs if first.crs is None else first.crs)
    db.add(new)
    db.flush()
    ids = [m.id for m in models]
    for m in models:  # same absolute position, new origin
        m.place_x = (m.place_x or 0.0) + oe - new.origin_easting
        m.place_y = (m.place_y or 0.0) + on - new.origin_northing
        m.place_z = (m.place_z or 0.0) + oz - new.origin_elevation
        m.project_id = new.id
    for model in (ModelCheckResult, Unit, LiveValue):
        if hasattr(model, "model_id"):
            db.query(model).filter(model.project_id == project_id, model.model_id.in_(ids)).delete(synchronize_session=False)
    db.commit()
    # the link set, its caches and the import reports follow
    with acc._lock:
        links = acc.list_links(project_id)
        mine = [x for x in links if x["id"] == set_id]
        acc.save_links(project_id, [x for x in links if x["id"] != set_id])
        acc.save_links(new.id, acc.list_links(new.id) + mine)
    src, dst = acc._props_dir(project_id), acc._props_dir(new.id)
    for f in src.glob(f"{set_id}.*"):
        f.replace(dst / f.name)
    from app import schedules

    schedules.clear_cache()
    return new


@router.post("/api/projects/{project_id}/acc/sets/{set_id}/own-project")
def own_project(project_id: int, set_id: str, body: MoveIn, request: Request, db: Session = Depends(get_db),
                _u=Depends(require_editor_or_admin)):
    from app.tenancy import caller_firm_id

    _project(db, project_id)
    if set_id in _running:
        raise HTTPException(status_code=409, detail="This link set is busy; try again when it has finished")
    try:
        s = acc.get_link(project_id, set_id)
        name = (body.name or s["acc_project"].get("name") or s["name"]).strip()[:120] or "ACC project"
        p = move_set_to_project(db, project_id, set_id, name, caller_firm_id(request, db))
    except acc.AccError as e:
        _err(e)
    return {"project_id": p.id, "name": p.name}


@router.post("/api/projects/{project_id}/acc/sets/{set_id}/reread")
def reread_set(project_id: int, set_id: str, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    """Read the IFC files of this set again from this computer (no download): picks up data that a newer version of
    Masterplan Twin reads from the IFC (type parameters, classification codes)."""
    from app.api.models import queue_reprocess

    _project(db, project_id)
    try:
        s = acc.get_link(project_id, set_id)
    except acc.AccError as e:
        _err(e)
    n = 0
    for g in s["geometry"]:
        m = db.get(ModelFile, g["model_id"]) if g.get("model_id") else None
        if m is not None and m.project_id == project_id and queue_reprocess(db, m):
            n += 1
    return {"queued": n}

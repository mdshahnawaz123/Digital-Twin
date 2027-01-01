import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import List, Optional, Dict, Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    UploadFile,
    File,
    Form,
    Query,
    Request,
    status,
    Response,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.account_link import charged, enqueue_deferred_upload_charge, hosted
from app.config import settings
from app.database import get_db
from app.models import Project, ModelFile, Element, SpatialStructure, PropertyRecord, Job, LiveValue
from app.units import model_units
from app.auth import (
    require_admin,
    require_editor_or_admin,
    require_authenticated,
    verify_csrf,
    get_effective_role,
    sanitize_pset_dict_for_role,
)
from app.schemas import (
    ModelFileSummary,
    ModelPlacementUpdate,
    ElementDetailResponse,
    TreeNode,
)
from app.worker import notify_new_job
from app.tenancy import assert_in_caller_firm
from app.model_files import delete_model_files, local_model_path, store_model_file

router = APIRouter(prefix="/api/models", tags=["models"])


@router.post(
    "/upload",
    response_model=ModelFileSummary,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_csrf)],
)
async def upload_model_to_project(
    request: Request,
    project_id: int = Form(...),
    file: UploadFile = File(...),
    name: Optional[str] = Form(None),
    parent_model_id: Optional[int] = Form(None),
    db: Session = Depends(get_db),
    _user=Depends(require_editor_or_admin),
    _credit=Depends(charged("ifc upload", defer_charge=True), scope="function"),
):
    """Upload an IFC model file to a project (streaming SHA-256 and size checks). Returns 202 immediately."""
    # F2: ids sent in the form must belong to the caller's firm (the router guard only sees the path)
    assert_in_caller_firm(request, db, "project", project_id)
    assert_in_caller_firm(request, db, "model", parent_model_id)
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    original_filename = file.filename or "model.ifc"
    if not original_filename.lower().endswith(".ifc"):
        raise HTTPException(status_code=400, detail="Only .ifc files are accepted")

    settings.ensure_directories()

    # Stream file into temporary storage while calculating sha256 and verifying size and header
    sha256_hash = hashlib.sha256()
    total_bytes = 0
    max_bytes = settings.max_upload_size_bytes

    # Temporary staging path
    temp_staging_path = settings.uploads_dir / f"upload_staging_{os.getpid()}_{id(file)}.tmp"

    header_checked = False
    try:
        with open(temp_staging_path, "wb") as out_f:
            while chunk := await file.read(65536):  # 64 KB chunks
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    detail = (
                        settings.hosted_upload_limit_message
                        if hosted()
                        else f"Uploaded file exceeds maximum limit of {max_bytes} bytes"
                    )
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=detail,
                    )

                if not header_checked:
                    first_slice = chunk[:512]
                    if b"ISO-10303-21" not in first_slice:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Invalid IFC file: Header must contain 'ISO-10303-21'",
                        )
                    header_checked = True

                sha256_hash.update(chunk)
                out_f.write(chunk)

        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="This file is empty. Export the IFC again and upload it.")
        computed_sha256 = sha256_hash.hexdigest()

        # Reject duplicate within the same project (HTTP 409)
        duplicate = (
            db.query(ModelFile)
            .filter(
                ModelFile.project_id == project_id,
                ModelFile.sha256 == computed_sha256,
            )
            .first()
        )
        if duplicate:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Duplicate file already exists in this project (model ID: {duplicate.id})",
            )

        display_name = name.strip() if name and name.strip() else Path(original_filename).stem

        # Detect parent model / version chain
        parent = None
        if parent_model_id:
            parent = (
                db.query(ModelFile)
                .filter(
                    ModelFile.id == parent_model_id,
                    ModelFile.project_id == project_id,
                )
                .first()
            )
        if not parent:
            stem = Path(original_filename).stem
            parent = (
                db.query(ModelFile)
                .filter(
                    ModelFile.project_id == project_id,
                    (ModelFile.name == display_name) | (ModelFile.name == stem),
                    ModelFile.is_latest == True,
                )
                .first()
            )

        version_num = 1
        root_parent_id = None
        if parent:
            version_num = parent.version + 1
            root_parent_id = parent.parent_model_id or parent.id
            parent.is_latest = False

        # Create model row to obtain permanent model ID
        model_record = ModelFile(
            project_id=project_id,
            name=display_name,
            filename=Path(original_filename).name,
            ifc_path="",  # Populated after ID assignment
            frag_path=None,
            sha256=computed_sha256,
            status="uploaded",
            version=version_num,
            parent_model_id=root_parent_id,
            is_latest=True,
        )
        db.add(model_record)
        db.commit()
        db.refresh(model_record)

        # Move staged file to permanent name data/uploads/<model_id>.ifc
        permanent_ifc_path = settings.uploads_dir / f"{model_record.id}.ifc"
        permanent_frag_path = settings.frags_dir / f"{model_record.id}.frag"

        if temp_staging_path.exists():
            temp_staging_path.replace(permanent_ifc_path)

        model_record.ifc_path = str(permanent_ifc_path)
        model_record.frag_path = str(permanent_frag_path)
        store_model_file(db, model_record, "ifc", permanent_ifc_path)  # Platform F3: cloud storage (no-op locally)

        # Create background job
        job = Job(
            model_id=model_record.id,
            kind="process_ifc",
            status="queued",
        )
        db.add(job)
        if hosted():
            uname = getattr(_user, "username", "") or ""
            enqueue_deferred_upload_charge(db, request, uname, model_record.id, action="ifc upload")
        db.commit()
        db.refresh(model_record)

        # Signal worker thread
        notify_new_job()

        return model_record

    finally:
        if temp_staging_path.exists():
            try:
                temp_staging_path.unlink()
            except Exception:
                pass


@router.get("/{model_id}", response_model=ModelFileSummary)
def get_model(model_id: int, db: Session = Depends(get_db), _user=Depends(require_authenticated)):
    """Retrieve model status, georeferencing, and metadata."""
    model_record = db.get(ModelFile, model_id)
    if not model_record:
        raise HTTPException(status_code=404, detail="Model not found")
    return model_record


@router.get("/{model_id}/versions", response_model=List[ModelFileSummary])
def get_model_versions(
    model_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Retrieve all versions in the family for this model."""
    model = db.get(ModelFile, model_id)
    if not model:
        raise HTTPException(status_code=404, detail="Model not found")

    root_id = model.parent_model_id or model.id
    versions = (
        db.query(ModelFile)
        .filter(
            (ModelFile.id == root_id)
            | (ModelFile.parent_model_id == root_id)
            | (ModelFile.parent_model_id == model.id)
        )
        .order_by(ModelFile.version.asc())
        .all()
    )
    return versions


def check_model_placement_access(
    model_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    model_record = db.get(ModelFile, model_id)
    if not model_record:
        raise HTTPException(status_code=404, detail="Model not found")
    from app.api.ai_changes import get_edit_caller
    caller = get_edit_caller(request, db, model_record.project_id)
    if caller.via == "session":
        assert_in_caller_firm(request, db, "model", model_id)
    return caller


@router.patch("/{model_id}/placement", response_model=ModelFileSummary)
def update_model_placement(
    model_id: int,
    data: ModelPlacementUpdate,
    request: Request,
    db: Session = Depends(get_db),
    caller = Depends(check_model_placement_access),
):
    """Manually update model coordinate placement relative to project origin."""
    model_record = db.get(ModelFile, model_id)
    if not model_record:
        raise HTTPException(status_code=404, detail="Model not found")

    from app.models import AIChangeLog

    before_data = {
        "place_x": model_record.place_x or 0.0,
        "place_y": model_record.place_y or 0.0,
        "place_z": model_record.place_z or 0.0,
        "place_rot_deg": model_record.place_rot_deg or 0.0,
        "georef_source": model_record.georef_source or "manual",
    }

    new_x = model_record.place_x if data.place_x is None else data.place_x
    new_y = model_record.place_y if data.place_y is None else data.place_y
    new_z = model_record.place_z if data.place_z is None else data.place_z
    new_rot = model_record.place_rot_deg if data.place_rot_deg is None else data.place_rot_deg

    if data.dx is not None:
        new_x = (model_record.place_x or 0.0) + data.dx
    if data.dy is not None:
        new_y = (model_record.place_y or 0.0) + data.dy
    if data.dz is not None:
        new_z = (model_record.place_z or 0.0) + data.dz
    if data.drotation_deg is not None:
        new_rot = ((model_record.place_rot_deg or 0.0) + data.drotation_deg) % 360.0

    model_record.place_x = new_x
    model_record.place_y = new_y
    model_record.place_z = new_z
    model_record.place_rot_deg = new_rot
    model_record.georef_source = "manual"

    after_data = {
        "place_x": new_x,
        "place_y": new_y,
        "place_z": new_z,
        "place_rot_deg": new_rot,
        "georef_source": "manual",
    }

    change_id = None
    if caller.token_id is not None or caller.via == "token":
        log_entry = AIChangeLog(
            project_id=model_record.project_id,
            token_id=caller.token_id,
            kind="model_placement",
            object_id=str(model_id),
            before_json=json.dumps(before_data),
            after_json=json.dumps(after_data),
        )
        db.add(log_entry)
        db.flush()
        change_id = log_entry.id

    db.commit()
    db.refresh(model_record)
    setattr(model_record, "change_id", change_id)
    setattr(model_record, "before", before_data)
    return model_record


@router.get("/{model_id}/elements", response_model=List[ElementDetailResponse])
def list_model_elements(
    request: Request,
    model_id: int,
    ifc_type: Optional[str] = Query(None),
    storey: Optional[str] = Query(None),
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """List elements for a model with property sets."""
    model_record = db.get(ModelFile, model_id)
    if not model_record:
        raise HTTPException(status_code=404, detail="Model not found")

    role = get_effective_role(request, db)

    query = db.query(Element).filter(Element.model_id == model_id)
    if ifc_type:
        query = query.filter(Element.ifc_type == ifc_type)
    if storey:
        query = query.filter(Element.storey == storey)

    elements = query.offset(offset).limit(limit).all()

    # Pre-fetch properties for these elements
    gids = [e.global_id for e in elements]
    properties_by_gid: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(lambda: defaultdict(dict))

    if gids:
        prop_rows = (
            db.query(PropertyRecord)
            .filter(
                PropertyRecord.model_id == model_id,
                PropertyRecord.global_id.in_(gids),
            )
            .all()
        )
        for p in prop_rows:
            val = p.value_num if p.value_num is not None else p.value_text
            properties_by_gid[p.global_id][p.pset][p.name] = val

    # Pre-fetch live data for these elements
    live_data_by_gid: Dict[str, Dict[str, Any]] = defaultdict(dict)
    if gids:
        live_rows = (
            db.query(LiveValue)
            .filter(LiveValue.global_id.in_(gids))
            .all()
        )
        for lv in live_rows:
            val = lv.value_num if lv.value_num is not None else lv.value_text
            live_data_by_gid[lv.global_id][lv.field] = val
            live_data_by_gid[lv.global_id]["_source"] = lv.source
            live_data_by_gid[lv.global_id]["_updated_at"] = lv.updated_at.isoformat()

    results = []
    for el in elements:
        p_dict = dict(properties_by_gid.get(el.global_id, {}))
        l_dict = dict(live_data_by_gid.get(el.global_id, {}))
        if role == "viewer":
            p_dict = sanitize_pset_dict_for_role(role, p_dict)
            l_dict = {k: v for k, v in l_dict.items() if "price" not in k.lower()}

        results.append(
            ElementDetailResponse(
                id=el.id,
                model_id=el.model_id,
                global_id=el.global_id,
                express_id=el.express_id,
                ifc_type=el.ifc_type,
                ifc_class=el.ifc_type,
                name=el.name,
                storey=el.storey,
                storey_global_id=el.storey_global_id,
                building=el.building,
                psets=p_dict,
                live_data=l_dict,
                created_at=el.created_at,
            )
        )
    return results


@router.get("/{model_id}/elements/{global_id}", response_model=ElementDetailResponse)
def get_model_element_by_guid(
    request: Request,
    model_id: int,
    global_id: str,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Retrieve an element scoped by model_id, returning property sets grouped by pset name."""
    element = (
        db.query(Element)
        .filter(Element.model_id == model_id, Element.global_id == global_id)
        .first()
    )
    if not element:
        raise HTTPException(
            status_code=404,
            detail=f"Element with GlobalId '{global_id}' not found in model {model_id}",
        )

    role = get_effective_role(request, db)

    # Fetch properties grouped by pset name
    prop_rows = (
        db.query(PropertyRecord)
        .filter(
            PropertyRecord.model_id == model_id,
            PropertyRecord.global_id == global_id,
        )
        .all()
    )

    psets_grouped: Dict[str, Dict[str, Any]] = defaultdict(dict)
    for p in prop_rows:
        val = p.value_num if p.value_num is not None else p.value_text
        psets_grouped[p.pset][p.name] = val

    # Fetch live values for this element
    live_rows = (
        db.query(LiveValue)
        .filter(LiveValue.global_id == global_id)
        .all()
    )
    live_data: Dict[str, Any] = {}
    for lv in live_rows:
        val = lv.value_num if lv.value_num is not None else lv.value_text
        live_data[lv.field] = val
        live_data["_source"] = lv.source
        live_data["_updated_at"] = lv.updated_at.isoformat()

    psets_final = sanitize_pset_dict_for_role(role, dict(psets_grouped))
    model_record = db.get(ModelFile, model_id)
    length_to_m, area_to_m2 = model_units(model_record.ifc_path if model_record else None)
    if role == "viewer":
        live_data = {k: v for k, v in live_data.items() if "price" not in k.lower()}

    return ElementDetailResponse(
        id=element.id,
        model_id=element.model_id,
        global_id=element.global_id,
        express_id=element.express_id,
        ifc_type=element.ifc_type,
        ifc_class=element.ifc_type,
        name=element.name,
        storey=element.storey,
        storey_global_id=element.storey_global_id,
        building=element.building,
        psets=psets_final,
        live_data=live_data,
        created_at=element.created_at,
        length_unit_to_m=length_to_m,
        area_unit_to_m2=area_to_m2,
    )


@router.get("/{model_id}/spaces", response_model=List[str])
def get_model_spaces(model_id: int, db: Session = Depends(get_db), _user=Depends(require_authenticated)):
    """Fast endpoint returning only space GlobalIds for 3D styling without loading the full 2.2M element tree."""
    rows = (
        db.query(SpatialStructure.global_id)
        .filter(SpatialStructure.model_id == model_id, SpatialStructure.kind == "space")
        .all()
    )
    return [r[0] for r in rows]


@router.get("/{model_id}/tree", response_model=List[TreeNode])
def get_model_tree(model_id: int, db: Session = Depends(get_db), _user=Depends(require_authenticated)):
    """Return hierarchical spatial tree (Site > Building > Storey > Space) with element counts."""
    model_record = db.get(ModelFile, model_id)
    if not model_record:
        raise HTTPException(status_code=404, detail="Model not found")

    spatials = db.query(SpatialStructure).filter(SpatialStructure.model_id == model_id).all()

    # Count elements and collect express_ids per storey
    storey_counts: Dict[str, int] = {}
    storey_express_ids: Dict[str, List[int]] = {}
    element_rows = (
        db.query(Element.storey_global_id, Element.express_id)
        .filter(Element.model_id == model_id, Element.storey_global_id.isnot(None))
        .all()
    )
    for row_storey_gid, row_express_id in element_rows:
        storey_counts[row_storey_gid] = storey_counts.get(row_storey_gid, 0) + 1
        if row_express_id is not None:
            storey_express_ids.setdefault(row_storey_gid, []).append(row_express_id)

    nodes_by_gid: Dict[str, TreeNode] = {}
    parent_map: Dict[str, Optional[str]] = {}

    for s in spatials:
        elem_cnt = storey_counts.get(s.global_id, 0) if s.kind == "storey" else 0
        exp_ids = storey_express_ids.get(s.global_id, []) if s.kind == "storey" else []
        node = TreeNode(
            global_id=s.global_id,
            kind=s.kind,
            name=s.name or s.kind.capitalize(),
            elevation=s.elevation,
            element_count=elem_cnt,
            express_ids=exp_ids,
            children=[],
        )
        nodes_by_gid[s.global_id] = node
        parent_map[s.global_id] = s.parent_global_id

    # Assemble hierarchy
    roots: List[TreeNode] = []
    for gid, node in nodes_by_gid.items():
        parent_gid = parent_map.get(gid)
        if parent_gid and parent_gid in nodes_by_gid:
            nodes_by_gid[parent_gid].children.append(node)
        else:
            roots.append(node)

    # Check for unassigned elements (elements not in any storey)
    unassigned_rows = (
        db.query(Element.express_id)
        .filter(
            Element.model_id == model_id,
            Element.storey_global_id.is_(None),
            ~Element.ifc_type.in_(["IfcProject", "IfcSite", "IfcBuilding"]),
            ~Element.ifc_type.like("IfcRel%"),
        )
        .all()
    )
    if unassigned_rows:
        unassigned_express_ids = [r[0] for r in unassigned_rows if r[0] is not None]
        unassigned_node = TreeNode(
            global_id=f"unassigned_{model_id}",
            kind="unassigned",
            name="Unassigned",
            elevation=None,
            element_count=len(unassigned_rows),
            express_ids=unassigned_express_ids,
            children=[],
        )
        building_nodes = [n for n in nodes_by_gid.values() if n.kind == "building"]
        if building_nodes:
            building_nodes[0].children.append(unassigned_node)
        elif roots:
            roots[0].children.append(unassigned_node)
        else:
            roots.append(unassigned_node)

    return roots


@router.get("/{model_id}/frag")
def get_model_frag(model_id: int, db: Session = Depends(get_db), _user=Depends(require_authenticated)):
    """Download or stream the generated .frag binary file."""
    model_record = db.get(ModelFile, model_id)
    if not model_record:
        raise HTTPException(status_code=404, detail="Model not found")

    frag = local_model_path(db, model_record, "frag")  # Platform F3: this disk, else the firm's storage
    if frag is None:
        raise HTTPException(status_code=404, detail="Fragment file not available for this model")

    return FileResponse(
        path=str(frag),
        media_type="application/octet-stream",
        filename=frag.name,
    )


def queue_reprocess(db: Session, model: ModelFile) -> bool:
    """Read the model's IFC again (elements, parameters, 3D). False when it is already queued or being processed."""
    if model.status in ("uploaded", "extracting", "converting"):
        return False
    if db.query(Job.id).filter(Job.model_id == model.id, Job.kind == "process_ifc", Job.status.in_(("queued", "running"))).first():
        return False
    if local_model_path(db, model, "ifc") is None:
        raise HTTPException(status_code=409, detail=f"The IFC file of {model.filename} is no longer on this computer")
    model.status, model.error_text = "uploaded", None
    db.add(Job(model_id=model.id, kind="process_ifc", status="queued"))
    db.commit()
    notify_new_job()
    return True


@router.post("/{model_id}/reprocess", dependencies=[Depends(verify_csrf)])
def reprocess_model(model_id: int, db: Session = Depends(get_db), _user=Depends(require_editor_or_admin)):
    """Read this model's IFC file again, e.g. after an update of Masterplan Twin that reads more data from the IFC."""
    model = db.get(ModelFile, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model not found")
    return {"queued": queue_reprocess(db, model)}


class MoveModelOwnProjectRequest(BaseModel):
    name: Optional[str] = None


@router.post("/{model_id}/own-project", dependencies=[Depends(verify_csrf)])
def move_model_to_own_project(
    model_id: int,
    request: Request,
    body: Optional[MoveModelOwnProjectRequest] = None,
    db: Session = Depends(get_db),
    _user=Depends(require_editor_or_admin),
):
    """Move a far-from-origin model (and sibling models at the same site within 5 km) into a dedicated project
    anchored at their shared coordinates so they sit near (0, 0, 0)."""
    import math
    from app.models import ModelCheckResult, Unit
    from app.tenancy import caller_firm_id
    from app import acc, schedules
    from app.api import acc as acc_api

    model = db.get(ModelFile, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model not found")
    project_id = model.project_id
    old = db.get(Project, project_id)
    if old is None:
        raise HTTPException(status_code=404, detail="Project not found")

    root_id = model.parent_model_id or model.id
    req_name = (body.name if body and body.name else "").strip()

    # If this model belongs to an ACC link set in this project, move the whole ACC link set together
    for s in acc.list_links(project_id):
        set_roots = {g.get("model_id") for g in s.get("geometry", []) if g.get("model_id")}
        if model.id in set_roots or root_id in set_roots:
            if s["id"] in acc_api._running:
                raise HTTPException(status_code=409, detail="This link set is busy; try again when it has finished")
            default_name = s.get("acc_project", {}).get("name") or s.get("name") or model.name or "Moved site"
            name = (req_name or default_name).strip()[:120] or "Moved site"
            try:
                p = acc_api.move_set_to_project(db, project_id, s["id"], name, caller_firm_id(request, db))
            except acc.AccError as e:
                raise HTTPException(status_code=e.status, detail=str(e))
            return {"project_id": p.id, "name": p.name}

    # Otherwise, collect all model families in this project within 5 km of the target model's (place_x, place_y)
    all_proj_models = db.query(ModelFile).filter(ModelFile.project_id == project_id).all()
    tx, ty = float(model.place_x or 0.0), float(model.place_y or 0.0)
    cluster_roots = set()
    for m in all_proj_models:
        if math.hypot(float(m.place_x or 0.0) - tx, float(m.place_y or 0.0) - ty) <= 5000.0:
            cluster_roots.add(m.parent_model_id or m.id)

    models = [m for m in all_proj_models if (m.parent_model_id or m.id) in cluster_roots]
    remaining = [m for m in all_proj_models if (m.parent_model_id or m.id) not in cluster_roots]
    if not remaining and math.hypot(tx, ty) < 100.0:
        raise HTTPException(
            status_code=409,
            detail="Model is already at this project's origin with no other distant site in the project",
        )

    first = min(models, key=lambda m: m.id)
    oe, on, oz = (old.origin_easting or 0.0), (old.origin_northing or 0.0), (old.origin_elevation or 0.0)
    default_name = (first.filename.rsplit(".", 1)[0] if first.filename else first.name) or "Moved site"
    name = (req_name or default_name).strip()[:120] or "Moved site"
    org_id = caller_firm_id(request, db)
    new = Project(
        name=name,
        description=f"Moved from {old.name}",
        is_confidential=bool(old.is_confidential),
        org_id=org_id if org_id is not None else old.org_id,
        origin_easting=oe + (first.place_x or 0.0),
        origin_northing=on + (first.place_y or 0.0),
        origin_elevation=oz + (first.place_z or 0.0),
        origin_crs=old.origin_crs if first.crs is None else first.crs,
    )
    db.add(new)
    db.flush()
    ids = [m.id for m in models]
    for m in models:
        m.place_x = (m.place_x or 0.0) + oe - new.origin_easting
        m.place_y = (m.place_y or 0.0) + on - new.origin_northing
        m.place_z = (m.place_z or 0.0) + oz - new.origin_elevation
        m.project_id = new.id
    for tbl in (ModelCheckResult, Unit, LiveValue):
        if hasattr(tbl, "model_id"):
            db.query(tbl).filter(tbl.project_id == project_id, tbl.model_id.in_(ids)).delete(synchronize_session=False)
    db.commit()
    schedules.clear_cache()
    return {"project_id": new.id, "name": new.name, "moved_model_ids": ids}


@router.delete("/{model_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(verify_csrf)])
def delete_model(model_id: int, db: Session = Depends(get_db), _user=Depends(require_admin)):
    """Delete model, all database records, and both physical files from disk (admin only)."""
    model_record = db.get(ModelFile, model_id)
    if not model_record:
        raise HTTPException(status_code=404, detail="Model not found")

    ifc_path = Path(model_record.ifc_path) if model_record.ifc_path else None
    frag_path = Path(model_record.frag_path) if model_record.frag_path else None

    # Delete physical files
    if ifc_path and ifc_path.exists():
        try:
            ifc_path.unlink()
        except Exception:
            pass

    if frag_path and frag_path.exists():
        try:
            frag_path.unlink()
        except Exception:
            pass

    delete_model_files(db, model_record)  # Platform F3: the copies in the firm's storage (no-op locally)

    # The version before it becomes the current one again; when the first version goes, the next one heads the family
    root = model_record.parent_model_id or model_record.id
    family = (db.query(ModelFile).filter(ModelFile.id != model_id, (ModelFile.id == root) | (ModelFile.parent_model_id == root))
              .order_by(ModelFile.version).all())
    if family:
        if model_record.is_latest:
            family[-1].is_latest = True
        if model_record.id == root:
            for m in family[1:]:
                m.parent_model_id = family[0].id
            family[0].parent_model_id = None

    # Delete database record (cascades to elements, spatial, properties, jobs)
    project_id = model_record.project_id
    db.delete(model_record)
    db.commit()
    from app.unit_register import build_unit_register
    build_unit_register(db, project_id)      # homes read from this model go; the version before brings its own back
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

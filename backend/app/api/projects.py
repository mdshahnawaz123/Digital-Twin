import csv
import io
import json
import httpx
from collections import defaultdict
from typing import List, Optional, Dict, Any, Set
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import func, and_, or_, select, tuple_, case
import openpyxl

from app.database import get_db
from app.config import settings
from app.models import Project, ModelFile, Element, PropertyRecord, LiveValue, SpatialStructure
from app.excel_export import generate_project_excel
from app.search import search_project
from app.ai_gateway import ai_refusal
from app.unit_register import open_workbook
from app.tenancy import assert_in_caller_firm, caller_firm_id, caller_guest_project_ids, default_firm_id
from app.uploads import read_limited
import threading

# Property-name summary per project (pset, name, counts). Grouping ~3 M property rows takes ~5 s on a large project and the
# viewer asked for it before loading any model, so it is cached and rebuilt only when the project's models change.
_props_cache: Dict[int, tuple] = {}
_props_lock = threading.Lock()


def _props_signature(db: Session, project_id: int) -> tuple:
    """Changes whenever the project's models or any property rows change (re-upload, reprocess, delete)."""
    models = tuple(
        tuple(r)
        for r in db.query(ModelFile.id, ModelFile.status, ModelFile.is_latest, ModelFile.sha256, ModelFile.element_count)
        .filter(ModelFile.project_id == project_id)
        .order_by(ModelFile.id)
        .all()
    )
    max_prop_id = db.query(func.max(PropertyRecord.id)).scalar()
    return models, max_prop_id


def _ifc_property_rows(db: Session, project_id: int) -> list:
    sig = _props_signature(db, project_id)
    with _props_lock:
        hit = _props_cache.get(project_id)
        if hit and hit[0] == sig:
            return hit[1]
    rows = [
        (r.pset, r.name, r.element_count, r.numeric_count, r.text_count)
        for r in db.query(
            PropertyRecord.pset,
            PropertyRecord.name,
            func.count(func.distinct(PropertyRecord.global_id)).label("element_count"),
            func.count(PropertyRecord.value_num).label("numeric_count"),
            func.count(PropertyRecord.value_text).label("text_count"),
        )
        .join(ModelFile, PropertyRecord.model_id == ModelFile.id)
        .filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
        .group_by(PropertyRecord.pset, PropertyRecord.name)
        .all()
    ]
    with _props_lock:
        _props_cache[project_id] = (sig, rows)
    return rows


def clear_properties_cache(project_id: Optional[int] = None) -> None:
    with _props_lock:
        if project_id is None:
            _props_cache.clear()
        else:
            _props_cache.pop(project_id, None)
from app.auth import (
    require_admin,
    require_editor_or_admin,
    require_authenticated,
    verify_csrf,
    get_effective_role,
    is_field_allowed_for_role,
)
from app.llm.google_provider import get_error_status_code
from app.schemas import (
    ProjectCreate,
    ProjectRename,
    ProjectResponse,
    ProjectLocationResponse,
    ModelFileSummary,
    BuildingOverviewItem,
    BuildingLevelItem,
    PropertySummaryResponse,
    PropertyValueItem,
    ProjectQueryRequest,
    ProjectQueryResponse,
    QueryItem,
    LiveImportResponse,
    AskRequest,
    AskResponse,
)
from app.llm.catalogue import build_project_catalogue
from app.llm.service import (
    get_llm_provider,
    get_today_request_count,
    log_llm_usage,
    validate_query_against_catalogue,
    format_human_readable_filter,
    format_template_answer,
    is_provider_configured,
)

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("", response_model=List[ProjectResponse])
def list_projects(request: Request, db: Session = Depends(get_db), _user=Depends(require_authenticated)):
    """List the projects of the caller's active firm plus the projects they are a guest of (all projects when sign-in is
    off)."""
    q = db.query(Project).options(selectinload(Project.models))
    firm = caller_firm_id(request, db)
    if firm is not None:
        guest_ids = caller_guest_project_ids(request, db)
        q = q.filter(or_(Project.org_id == firm, Project.id.in_(guest_ids)) if guest_ids else Project.org_id == firm)
    return q.all()


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
def create_project(data: ProjectCreate, request: Request, db: Session = Depends(get_db), _user=Depends(require_editor_or_admin)):
    """Create a new project in the caller's firm (the default firm when sign-in is off)."""
    firm = caller_firm_id(request, db)
    project = Project(
        name=data.name,
        description=data.description,
        is_confidential=data.is_confidential,
        org_id=firm if firm is not None else default_firm_id(db),
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(project_id: int, db: Session = Depends(get_db), _user=Depends(require_authenticated)):
    """Get project details and its associated models."""
    project = (
        db.query(Project)
        .options(selectinload(Project.models))
        .filter(Project.id == project_id)
        .first()
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.patch("/{project_id}", response_model=ProjectResponse, dependencies=[Depends(verify_csrf)])
def rename_project(project_id: int, body: ProjectRename, db: Session = Depends(get_db), _user=Depends(require_editor_or_admin)):
    """Give a project another name."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Type a name for the project.")
    project.name = name[:200]
    db.commit()
    db.refresh(project)
    return project


@router.delete("/{project_id}", dependencies=[Depends(verify_csrf)])
def delete_project(project_id: int, db: Session = Depends(get_db), _user=Depends(require_admin)):
    """Delete a project with all its records (admin only). On the web version its files go too; on a local install they stay on the disk."""
    from app.account_link import hosted
    from app.erase import erase_project

    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    erase_project(db, project, files=hosted())
    db.commit()
    return {"status": "ok", "message": f"Project {project_id} deleted"}


@router.get("/{project_id}/models", response_model=List[ModelFileSummary])
def get_project_models(project_id: int, db: Session = Depends(get_db), _user=Depends(require_authenticated)):
    """Get all models belonging to a project."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project.models


@router.get("/{project_id}/location", response_model=ProjectLocationResponse)
def get_project_location(project_id: int, db: Session = Depends(get_db), _user=Depends(require_authenticated)):
    """Get georeferenced location (lat, lon, true_north_deg) for sun calculations."""
    project = (
        db.query(Project)
        .options(selectinload(Project.models))
        .filter(Project.id == project_id)
        .first()
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    DEFAULT_LAT = 24.963
    DEFAULT_LON = 55.150

    lat = None
    lon = None
    source = "default"
    true_north_deg = 0.0

    # 1. Search models for lat/long or easting/northing
    for m in project.models:
        if m.latitude is not None and m.longitude is not None:
            lat = float(m.latitude)
            lon = float(m.longitude)
            source = "ifc_site"
            true_north_deg = float(m.rotation_deg or m.place_rot_deg or 0.0)
            break
        elif m.easting is not None and m.northing is not None:
            crs_name = m.crs or project.origin_crs or "EPSG:3997"
            try:
                import pyproj

                if crs_name and ("3997" in str(crs_name) or "DLTM" in str(crs_name).upper()):
                    crs_in = "EPSG:3997"
                elif str(crs_name).isdigit():
                    crs_in = f"EPSG:{crs_name}"
                else:
                    crs_in = crs_name
                transformer = pyproj.Transformer.from_crs(crs_in, "EPSG:4326", always_xy=True)
                t_lon, t_lat = transformer.transform(float(m.easting), float(m.northing))
                if -90.0 <= t_lat <= 90.0 and -180.0 <= t_lon <= 180.0:
                    lat = float(t_lat)
                    lon = float(t_lon)
                    source = "model_map_conversion"
                    true_north_deg = float(m.rotation_deg or m.place_rot_deg or 0.0)
                    break
            except Exception:
                pass

    # 2. Check project origin if model didn't have coordinates
    if lat is None and project.origin_easting is not None and project.origin_northing is not None:
        crs_name = project.origin_crs or "EPSG:3997"
        try:
            import pyproj

            if crs_name and ("3997" in str(crs_name) or "DLTM" in str(crs_name).upper()):
                crs_in = "EPSG:3997"
            elif str(crs_name).isdigit():
                crs_in = f"EPSG:{crs_name}"
            else:
                crs_in = crs_name
            transformer = pyproj.Transformer.from_crs(crs_in, "EPSG:4326", always_xy=True)
            t_lon, t_lat = transformer.transform(float(project.origin_easting), float(project.origin_northing))
            if -90.0 <= t_lat <= 90.0 and -180.0 <= t_lon <= 180.0:
                lat = float(t_lat)
                lon = float(t_lon)
                source = "project_origin"
        except Exception:
            pass

    # 3. Fallback to Expo City Dubai default
    if lat is None or lon is None:
        lat = DEFAULT_LAT
        lon = DEFAULT_LON
        source = "default"
        true_north_deg = 0.0

    return ProjectLocationResponse(
        lat=round(lat, 6),
        lon=round(lon, 6),
        source=source,
        true_north_deg=round(true_north_deg, 4),
    )


@router.get("/{project_id}/search")
def search_project_endpoint(
    project_id: int,
    q: str = Query("", max_length=200, description="Space number/name, storey name or model file name"),
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Search spaces (Number/Name and long name), storeys and models of a project, with building/storey context."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return search_project(db, project_id, q)


@router.get("/{project_id}/buildings-overview", response_model=List[BuildingOverviewItem])
def get_project_buildings_overview(
    project_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Return overview metrics per building/model in the project: levels, height, element counts, spaces, area."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    models = [m for m in project.models if m.status == "ready"]
    if not models:
        return []

    model_ids = [m.id for m in models]

    # 1. Fetch spatial structures (buildings, storeys, spaces)
    spatial_rows = (
        db.query(SpatialStructure)
        .filter(SpatialStructure.model_id.in_(model_ids))
        .all()
    )
    spatial_by_model: Dict[int, List[SpatialStructure]] = defaultdict(list)
    for s in spatial_rows:
        spatial_by_model[s.model_id].append(s)

    # 2. Fetch element counts by ifc_type per model (physical/relevant classes)
    element_counts_query = (
        db.query(
            Element.model_id,
            Element.ifc_type,
            func.count(Element.id).label("cnt")
        )
        .filter(
            Element.model_id.in_(model_ids),
            ~Element.ifc_type.like("IfcRel%"),
            ~Element.ifc_type.like("IfcProperty%")
        )
        .group_by(Element.model_id, Element.ifc_type)
        .all()
    )
    elem_counts_by_model: Dict[int, Dict[str, int]] = defaultdict(dict)
    for mid, itype, cnt in element_counts_query:
        elem_counts_by_model[mid][itype] = cnt

    # 3. Fetch space areas per model with unit handling
    space_area_query = (
        db.query(
            SpatialStructure.model_id,
            SpatialStructure.global_id,
            func.max(
                case(
                    (and_(PropertyRecord.pset == "Qto_SpaceBaseQuantities", PropertyRecord.name == "NetFloorArea"), PropertyRecord.value_num),
                    (and_(PropertyRecord.pset.in_(("Dimensions", "PSet_Revit_Dimensions")), PropertyRecord.name == "Area"), PropertyRecord.value_num),
                    (and_(PropertyRecord.pset == "Pset_SpaceCommon", PropertyRecord.name == "NetFloorArea"), PropertyRecord.value_num),
                    (and_(PropertyRecord.pset == "Qto_SpaceBaseQuantities", PropertyRecord.name == "GrossFloorArea"), PropertyRecord.value_num),
                    else_=None
                )
            ).label("area"),
            func.max(PropertyRecord.unit).label("unit")
        )
        .join(PropertyRecord, PropertyRecord.global_id == SpatialStructure.global_id)
        .filter(
            SpatialStructure.model_id.in_(model_ids),
            SpatialStructure.kind == "space",
            or_(
                and_(PropertyRecord.pset == "Qto_SpaceBaseQuantities", PropertyRecord.name.in_(["NetFloorArea", "GrossFloorArea"])),
                and_(PropertyRecord.pset.in_(("Dimensions", "PSet_Revit_Dimensions")), PropertyRecord.name == "Area"),
                and_(PropertyRecord.pset == "Pset_SpaceCommon", PropertyRecord.name == "NetFloorArea")
            )
        )
        .group_by(SpatialStructure.model_id, SpatialStructure.global_id)
        .all()
    )

    space_area_by_model: Dict[int, float] = defaultdict(float)
    for mid, gid, area, unit in space_area_query:
        if area and area > 0:
            val = float(area)
            if (unit and "mm" in unit.lower()) or val > 100000.0:
                val /= 1_000_000.0
            space_area_by_model[mid] += val

    # Build response for each model
    overview_items: List[BuildingOverviewItem] = []
    for m in models:
        spatials = spatial_by_model.get(m.id, [])
        buildings = [s for s in spatials if s.kind == "building"]
        storeys = [s for s in spatials if s.kind == "storey"]
        spaces = [s for s in spatials if s.kind == "space"]

        stem = m.filename.rsplit(".", 1)[0]
        if buildings and buildings[0].name and buildings[0].name != "Default Building":
            bname = buildings[0].name
        else:
            bname = stem

        levels_sorted = sorted(storeys, key=lambda st: st.elevation if st.elevation is not None else 0.0)
        level_items = []
        elevations = [st.elevation for st in levels_sorted if st.elevation is not None]
        for st in levels_sorted:
            st_spaces = [sp for sp in spaces if sp.parent_global_id == st.global_id]
            level_items.append(
                BuildingLevelItem(
                    global_id=st.global_id,
                    name=st.name or "Unnamed Level",
                    elevation=st.elevation,
                    space_count=len(st_spaces),
                    element_count=0
                )
            )

        min_elev = min(elevations) if elevations else None
        max_elev = max(elevations) if elevations else None
        height_range = round(max_elev - min_elev, 2) if (min_elev is not None and max_elev is not None) else 0.0

        overview_items.append(
            BuildingOverviewItem(
                model_id=m.id,
                filename=m.filename,
                building_name=bname,
                levels=level_items,
                min_elevation_m=min_elev,
                max_elevation_m=max_elev,
                height_range_m=height_range,
                element_counts_by_class=elem_counts_by_model.get(m.id, {}),
                space_count=len(spaces),
                total_space_area_sqm=round(space_area_by_model.get(m.id, 0.0), 2),
                place_x=m.place_x,
                place_y=m.place_y,
                place_z=m.place_z,
                place_rot_deg=m.place_rot_deg,
            )
        )

    return overview_items


@router.get("/{project_id}/properties", response_model=List[PropertySummaryResponse])
def get_project_properties(
    project_id: int,
    db: Session = Depends(get_db),
    request: Request = None,
    _user=Depends(require_authenticated),
):
    """Return distinct (pset, name, type numeric|text, element count) across the project."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db) if request else None

    # 1. Properties from IFC PropertyRecord (cached per project; refreshed when its models change)
    ifc_props_query = [
        type("Row", (), {"pset": a, "name": b, "element_count": c, "numeric_count": d, "text_count": e})
        for (a, b, c, d, e) in _ifc_property_rows(db, project_id)
    ]

    results: List[PropertySummaryResponse] = []
    for row in ifc_props_query:
        if not is_field_allowed_for_role(role, row.pset, row.name):
            continue
        prop_type = "numeric" if (row.numeric_count > 0 and row.text_count == 0) or (row.numeric_count >= row.text_count and row.numeric_count > 0) else "text"
        results.append(
            PropertySummaryResponse(
                pset=row.pset,
                name=row.name,
                type=prop_type,
                element_count=row.element_count,
            )
        )

    # 2. Properties from LiveValue (pset = 'Live')
    live_props_query = (
        db.query(
            LiveValue.field,
            func.count(func.distinct(LiveValue.global_id)).label("element_count"),
            func.count(LiveValue.value_num).label("numeric_count"),
            func.count(LiveValue.value_text).label("text_count"),
        )
        .filter(LiveValue.project_id == project_id)
        .group_by(LiveValue.field)
        .all()
    )

    for row in live_props_query:
        if not is_field_allowed_for_role(role, "Live", row.field):
            continue
        prop_type = "numeric" if (row.numeric_count > 0 and row.text_count == 0) or (row.numeric_count >= row.text_count and row.numeric_count > 0) else "text"
        results.append(
            PropertySummaryResponse(
                pset="Live",
                name=row.field,
                type=prop_type,
                element_count=row.element_count,
            )
        )

    results.sort(key=lambda p: (p.pset, p.name))
    return results


@router.get("/{project_id}/property-values", response_model=List[PropertyValueItem])
def get_project_property_values(
    project_id: int,
    pset: str = Query(..., description="Property set name (e.g. 'MP_Unit' or 'Live')"),
    name: str = Query(..., description="Property name"),
    db: Session = Depends(get_db),
    request: Request = None,
    _user=Depends(require_authenticated),
):
    """Return [{model_id, global_id, value}] for a specific property across the project."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db) if request else None
    if not is_field_allowed_for_role(role, pset, name):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Forbidden: field '{pset}.{name}' is hidden for your role",
        )

    items: List[PropertyValueItem] = []

    if pset == "Live":
        rows = (
            db.query(
                LiveValue.model_id,
                LiveValue.global_id,
                LiveValue.value_num,
                LiveValue.value_text,
            )
            .filter(LiveValue.project_id == project_id, LiveValue.field == name)
            .all()
        )
        for r in rows:
            val = r.value_num if r.value_num is not None else r.value_text
            items.append(
                PropertyValueItem(
                    model_id=r.model_id or 0,
                    global_id=r.global_id,
                    value=val,
                )
            )
    else:
        rows = (
            db.query(
                PropertyRecord.model_id,
                PropertyRecord.global_id,
                PropertyRecord.value_num,
                PropertyRecord.value_text,
            )
            .join(ModelFile, PropertyRecord.model_id == ModelFile.id)
            .filter(
                ModelFile.project_id == project_id,
                ModelFile.is_latest.is_(True),
                PropertyRecord.pset == pset,
                PropertyRecord.name == name,
            )
            .all()
        )
        for r in rows:
            val = r.value_num if r.value_num is not None else r.value_text
            items.append(
                PropertyValueItem(
                    model_id=r.model_id,
                    global_id=r.global_id,
                    value=val,
                )
            )

    return items


@router.post("/{project_id}/query", response_model=ProjectQueryResponse, dependencies=[Depends(verify_csrf)])
def query_project_elements(
    project_id: int,
    req: ProjectQueryRequest,
    db: Session = Depends(get_db),
    request: Request = None,
    _user=Depends(require_authenticated),
):
    """Strictly filtered element query building SQL with SQLAlchemy expressions and bound parameters only."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db) if request else None
    if role:
        if req.conditions:
            for cond in req.conditions:
                if not is_field_allowed_for_role(role, cond.pset, cond.name):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"Forbidden: condition on field '{cond.pset}.{cond.name}' is not allowed for your role",
                    )
        if req.aggregate and req.aggregate.pset and req.aggregate.name:
            if not is_field_allowed_for_role(role, req.aggregate.pset, req.aggregate.name):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Forbidden: aggregate on field '{req.aggregate.pset}.{req.aggregate.name}' is not allowed for your role",
                )

    base_query = (
        db.query(Element)
        .join(ModelFile, Element.model_id == ModelFile.id)
        .filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
    )

    if req.ifc_class:
        base_query = base_query.filter(Element.ifc_type == req.ifc_class)

    if req.conditions:
        subqueries = []
        for cond in req.conditions:
            is_live = cond.pset == "Live"

            # Decide whether to compare as numeric or text
            is_numeric = False
            num_val = None
            if isinstance(cond.value, (int, float)) and not isinstance(cond.value, bool):
                is_numeric = True
                num_val = float(cond.value)
            elif isinstance(cond.value, str):
                try:
                    num_val = float(cond.value)
                    # Keep as numeric only if cond.op is numeric comparison
                    if cond.op in (">", ">=", "<", "<="):
                        is_numeric = True
                except ValueError:
                    is_numeric = False

            if is_live:
                name_match = (LiveValue.field == cond.name)
                project_match = (LiveValue.project_id == project_id)
                num_col = LiveValue.value_num
                text_col = LiveValue.value_text
            else:
                name_match = and_(PropertyRecord.pset == cond.pset, PropertyRecord.name == cond.name)
                project_match = and_(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
                num_col = PropertyRecord.value_num
                text_col = PropertyRecord.value_text

            # Build operator condition expression using bound parameters only
            if is_numeric and num_val is not None:
                if cond.op == "=":
                    op_expr = or_(num_col == num_val, text_col == str(cond.value))
                elif cond.op == "!=":
                    op_expr = and_(num_col != num_val, text_col != str(cond.value))
                elif cond.op == ">":
                    op_expr = (num_col > num_val)
                elif cond.op == ">=":
                    op_expr = (num_col >= num_val)
                elif cond.op == "<":
                    op_expr = (num_col < num_val)
                elif cond.op == "<=":
                    op_expr = (num_col <= num_val)
                elif cond.op == "contains":
                    op_expr = text_col.contains(str(cond.value))
                elif cond.op == "in":
                    if isinstance(cond.value, (list, tuple)):
                        vals = [float(x) for x in cond.value]
                    else:
                        vals = [float(x.strip()) for x in str(cond.value).split(",") if x.strip()]
                    op_expr = num_col.in_(vals)
                else:
                    raise HTTPException(status_code=422, detail=f"Unsupported operator: {cond.op}")
            else:
                str_val = str(cond.value)
                if cond.op == "=":
                    op_expr = (text_col == str_val)
                elif cond.op == "!=":
                    op_expr = (text_col != str_val)
                elif cond.op == ">":
                    op_expr = (text_col > str_val)
                elif cond.op == ">=":
                    op_expr = (text_col >= str_val)
                elif cond.op == "<":
                    op_expr = (text_col < str_val)
                elif cond.op == "<=":
                    op_expr = (text_col <= str_val)
                elif cond.op == "contains":
                    op_expr = text_col.contains(str_val)
                elif cond.op == "in":
                    if isinstance(cond.value, (list, tuple)):
                        vals = [str(x) for x in cond.value]
                    else:
                        vals = [x.strip() for x in str_val.split(",") if x.strip()]
                    op_expr = text_col.in_(vals)
                else:
                    raise HTTPException(status_code=422, detail=f"Unsupported operator: {cond.op}")

            if is_live:
                sq = (
                    select(LiveValue.model_id, LiveValue.global_id)
                    .where(project_match, name_match, op_expr)
                )
            else:
                sq = (
                    select(PropertyRecord.model_id, PropertyRecord.global_id)
                    .join(ModelFile, PropertyRecord.model_id == ModelFile.id)
                    .where(project_match, name_match, op_expr)
                )
            subqueries.append(sq)

        if req.match == "all":
            for sq in subqueries:
                base_query = base_query.filter(tuple_(Element.model_id, Element.global_id).in_(sq))
        else:  # match == "any"
            base_query = base_query.filter(or_(*(tuple_(Element.model_id, Element.global_id).in_(sq) for sq in subqueries)))

    elements = base_query.all()
    model_rows = db.query(ModelFile.id, ModelFile.name).filter(ModelFile.project_id == project_id).all()
    model_map = {m[0]: m[1] for m in model_rows}

    items = [
        QueryItem(
            model_id=el.model_id,
            model_name=model_map.get(el.model_id),
            global_id=el.global_id,
            name=el.name,
            ifc_class=el.ifc_type,
        )
        for el in elements
    ]

    aggregate_value: Optional[float] = None
    if req.aggregate:
        fn_name = req.aggregate.fn
        pset = req.aggregate.pset
        name = req.aggregate.name

        fn_map = {
            "count": func.count,
            "sum": func.sum,
            "avg": func.avg,
            "min": func.min,
            "max": func.max,
        }
        if fn_name not in fn_map:
            raise HTTPException(status_code=422, detail=f"Unsupported aggregate function: {fn_name}")

        sql_fn = fn_map[fn_name]

        if fn_name == "count" and not (pset and name):
            aggregate_value = float(len(items))
        elif len(items) == 0:
            aggregate_value = None
        else:
            matched_tuples = [(it.model_id, it.global_id) for it in items]
            if pset == "Live":
                agg_query = (
                    db.query(sql_fn(LiveValue.value_num))
                    .filter(
                        LiveValue.project_id == project_id,
                        LiveValue.field == name,
                        tuple_(LiveValue.model_id, LiveValue.global_id).in_(matched_tuples),
                    )
                )
            else:
                agg_query = (
                    db.query(sql_fn(PropertyRecord.value_num))
                    .filter(
                        PropertyRecord.pset == pset,
                        PropertyRecord.name == name,
                        tuple_(PropertyRecord.model_id, PropertyRecord.global_id).in_(matched_tuples),
                    )
                )
            raw_res = agg_query.scalar()
            if raw_res is not None:
                aggregate_value = round(float(raw_res), 2)

    return ProjectQueryResponse(count=len(items), items=items, aggregate_value=aggregate_value)


@router.get("/{project_id}/export-excel")
@router.post("/{project_id}/export-excel")
def export_project_excel(
    project_id: int,
    query_json: Optional[str] = Query(None, description="Optional JSON-encoded ProjectQueryRequest"),
    body_req: Optional[ProjectQueryRequest] = None,
    db: Session = Depends(get_db),
    request: Request = None,
    _user=Depends(require_authenticated),
):
    """Exports project units or current query results into a styled Excel workbook."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    role = get_effective_role(request, db) if request else None

    matching_scoped_ids = None
    req = body_req
    if not req and query_json:
        try:
            q_data = json.loads(query_json)
            req = ProjectQueryRequest(**q_data)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid query_json: {e}")

    if req:
        query_res = query_project_elements(project_id, req, db, request=request)
        matching_scoped_ids = {(it.model_id, it.global_id) for it in query_res.items}

    excel_io = generate_project_excel(project_id, db, role=role, matching_scoped_ids=matching_scoped_ids)
    filename = f"masterplan_units_project_{project_id}.xlsx"
    return StreamingResponse(
        excel_io,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{project_id}/ask", response_model=AskResponse, dependencies=[Depends(verify_csrf)])
def ask_ai_assistant(
    project_id: int,
    req: AskRequest,
    db: Session = Depends(get_db),
    request: Request = None,
    _user=Depends(require_authenticated),
):
    """Translates a user question via LLM into a validated masterplan query and executes it."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    provider_name = settings.llm_provider
    model_name = settings.current_llm_model

    # Platform F4: one gateway decides (confidential, firm/project switch, monthly budget, daily limit, key)
    refusal = ai_refusal(db, project)
    if refusal is not None:
        legacy_error = {
            "confidential": "Project is flagged confidential: Ask AI disabled.",
            "daily_limit": f"Daily request limit reached ({settings.llm_daily_request_limit} requests).",
        }.get(refusal["code"], refusal["message"])
        return AskResponse(
            answer=refusal["message"],
            count=0,
            items=[],
            provider=provider_name,
            model=model_name,
            error=legacy_error,
        )

    # Build grounded catalogue
    catalogue = build_project_catalogue(db, project_id)
    role = get_effective_role(request, db) if request else None
    if role == "viewer":
        catalogue["properties"] = [
            p for p in catalogue.get("properties", [])
            if is_field_allowed_for_role(role, p.get("pset", ""), p.get("name", ""))
        ]
    provider = get_llm_provider()

    # Step a: Call LLM
    raw_output_1: Optional[str] = None
    raw_output_2: Optional[str] = None
    validation_error: Optional[str] = None
    repair_used = False
    status_code: Optional[int] = None

    try:
        res = provider.translate(req.question, catalogue)
        log_llm_usage(db, project_id, req.question, res, success=True)
        raw_output_1 = getattr(res, "raw_text", None) or (json.dumps(res.parsed) if res.parsed else None)
    except Exception as e:
        status_code = get_error_status_code(e)
        if status_code is None and isinstance(e, (TimeoutError, httpx.TimeoutException)):
            status_code = 408
        err_msg = str(e)
        if status_code is None:
            if err_msg.startswith("Model '") and err_msg.endswith("' not found"):
                status_code = 404
            elif err_msg == "Google API key invalid":
                status_code = 401
            elif err_msg == "Timed out":
                status_code = 408

        # Redact API keys if any
        for key in [settings.anthropic_api_key, settings.openai_api_key, settings.google_api_key]:
            if key:
                err_msg = err_msg.replace(key, "[REDACTED_API_KEY]")

        if status_code == 429:
            return AskResponse(
                answer="AI service rate limit or quota exceeded (HTTP 429). Please try again shortly.",
                count=0,
                items=[],
                provider=provider_name,
                model=model_name,
                error="AI service rate limit or quota exceeded (HTTP 429)",
                status_code=429,
                raw_output_1=None,
                raw_output_2=None,
                validation_error=None,
            )

        if status_code == 404:
            return AskResponse(
                answer=f"AI assistant offline: Model '{model_name}' not found (HTTP 404)",
                count=0,
                items=[],
                provider=provider_name,
                model=model_name,
                error=f"Model '{model_name}' not found",
                status_code=404,
                raw_output_1=None,
                raw_output_2=None,
                validation_error=None,
            )

        if status_code in (401, 403):
            return AskResponse(
                answer="AI assistant offline: Google API key invalid" if "Google API key invalid" in err_msg else f"AI assistant offline: API key invalid (HTTP {status_code})",
                count=0,
                items=[],
                provider=provider_name,
                model=model_name,
                error=err_msg,
                status_code=status_code,
                raw_output_1=None,
                raw_output_2=None,
                validation_error=None,
            )

        return AskResponse(
            answer=f"AI assistant offline: {err_msg}",
            count=0,
            items=[],
            provider=provider_name,
            model=model_name,
            error=err_msg,
            status_code=status_code,
            raw_output_1=None,
            raw_output_2=None,
            validation_error=None,
        )

    repair_used = False
    total_in_toks = getattr(res, "input_tokens", 0)
    total_out_toks = getattr(res, "output_tokens", 0)
    raw_output = getattr(res, "raw_text", None) or json.dumps(res.parsed)

    parsed = res.parsed or {}
    resp_type = parsed.get("type")

    if resp_type == "unsupported":
        reason = parsed.get("reason") or "This question cannot be mapped to the current masterplan data."
        return AskResponse(
            answer=reason,
            interpreted_query=None,
            human_readable_filter=None,
            count=0,
            items=[],
            aggregate_value=None,
            latency_ms=round(res.latency_ms, 2),
            provider=provider_name,
            model=model_name,
            mode=res.mode,
            raw_model_output=raw_output[:2000] if raw_output else None,
            raw_output_1=raw_output_1[:2000] if raw_output_1 else None,
            raw_output_2=None,
            validation_error=None,
            status_code=200,
            repair_used=False,
            tokens={"input": total_in_toks, "output": total_out_toks, "total": total_in_toks + total_out_toks},
            error=None,
        )

    # Step b: Validate with same Pydantic model + catalogue grounding
    if parsed.get("_parse_error"):
        validated_query, val_err = None, parsed["_parse_error"]
    elif resp_type != "query":
        validated_query, val_err = None, "Invalid response: expected type 'query'"
    else:
        validated_query, val_err = validate_query_against_catalogue(parsed, catalogue)

    validation_error = val_err

    # Step c: One repair call if validation failed
    if val_err:
        repair_used = True
        try:
            repair_res = provider.translate(req.question, catalogue, error_hint=val_err)
            log_llm_usage(db, project_id, req.question, repair_res, success=True)
            res.latency_ms += repair_res.latency_ms
            total_in_toks += getattr(repair_res, "input_tokens", 0)
            total_out_toks += getattr(repair_res, "output_tokens", 0)
            raw_output_2 = getattr(repair_res, "raw_text", None) or (json.dumps(repair_res.parsed) if repair_res.parsed else None)
            if raw_output_2:
                raw_output = raw_output_2
            if repair_res.mode:
                res.mode = repair_res.mode
            parsed = repair_res.parsed or {}
            if parsed.get("type") == "query" and not parsed.get("_parse_error"):
                validated_query, val_err = validate_query_against_catalogue(parsed, catalogue)
        except Exception as e:
            err_msg = str(e)
            repair_status_code = get_error_status_code(e)
            if repair_status_code is None and isinstance(e, (TimeoutError, httpx.TimeoutException)):
                repair_status_code = 408
            if repair_status_code is None:
                if err_msg.startswith("Model '") and err_msg.endswith("' not found"):
                    repair_status_code = 404
                elif err_msg == "Google API key invalid":
                    repair_status_code = 401
                elif err_msg == "Timed out":
                    repair_status_code = 408

            for key in [settings.anthropic_api_key, settings.openai_api_key, settings.google_api_key]:
                if key:
                    err_msg = err_msg.replace(key, "[REDACTED_API_KEY]")

            if repair_status_code == 429:
                return AskResponse(
                    answer="AI service rate limit or quota exceeded (HTTP 429). Please try again shortly.",
                    count=0,
                    items=[],
                    provider=provider_name,
                    model=model_name,
                    mode=res.mode,
                    error="AI service rate limit or quota exceeded (HTTP 429)",
                    status_code=429,
                    repair_used=True,
                    raw_output_1=raw_output_1[:2000] if raw_output_1 else None,
                    raw_output_2=None,
                    validation_error=validation_error,
                    tokens={"input": total_in_toks, "output": total_out_toks, "total": total_in_toks + total_out_toks},
                )
            return AskResponse(
                answer=f"AI assistant offline: {err_msg}",
                count=0,
                items=[],
                provider=provider_name,
                model=model_name,
                mode=res.mode,
                error=err_msg,
                status_code=repair_status_code,
                repair_used=True,
                raw_output_1=raw_output_1[:2000] if raw_output_1 else None,
                raw_output_2=None,
                validation_error=validation_error,
                tokens={"input": total_in_toks, "output": total_out_toks, "total": total_in_toks + total_out_toks},
            )

    tokens_dict = {"input": total_in_toks, "output": total_out_toks, "total": total_in_toks + total_out_toks}

    if val_err or not validated_query:
        return AskResponse(
            answer="I couldn't map that question to the model data.",
            interpreted_query=None,
            human_readable_filter=None,
            count=0,
            items=[],
            aggregate_value=None,
            latency_ms=round(res.latency_ms, 2),
            provider=provider_name,
            model=model_name,
            mode=res.mode,
            raw_model_output=raw_output[:2000] if raw_output else None,
            raw_output_1=raw_output_1[:2000] if raw_output_1 else None,
            raw_output_2=raw_output_2[:2000] if raw_output_2 else None,
            validation_error=validation_error,
            status_code=200,
            repair_used=repair_used,
            tokens=tokens_dict,
            error=None,
        )

    # Step d: Execute the validated query
    query_resp = query_project_elements(project_id, validated_query, db)
    human_filter = format_human_readable_filter(validated_query)
    template_answer = format_template_answer(validated_query, query_resp.count, query_resp.aggregate_value)

    return AskResponse(
        answer=template_answer,
        interpreted_query=validated_query.model_dump(),
        human_readable_filter=human_filter,
        count=query_resp.count,
        items=query_resp.items,
        aggregate_value=query_resp.aggregate_value,
        latency_ms=round(res.latency_ms, 2),
        provider=provider_name,
        model=model_name,
        mode=res.mode,
        raw_model_output=raw_output[:2000] if raw_output else None,
        raw_output_1=raw_output_1[:2000] if raw_output_1 else None,
        raw_output_2=raw_output_2[:2000] if raw_output_2 else None,
        validation_error=validation_error,
        status_code=200,
        repair_used=repair_used,
        tokens=tokens_dict,
        error=None,
    )


@router.post("/{project_id}/live-import", response_model=LiveImportResponse, dependencies=[Depends(verify_csrf)])
async def live_import(
    project_id: int,
    request: Request,
    file: UploadFile = File(...),
    key_col: str = Form(...),
    key_type: str = Form("Space name"),  # "GlobalId" or "Space name"
    model_id: Optional[int] = Form(None),
    source: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    _user=Depends(require_editor_or_admin),
):
    """Import external live tabular data (sales status, prices, etc.) from .csv or .xlsx."""
    assert_in_caller_firm(request, db, "model", model_id)  # F2: a model id sent in the form
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    source_name = source or file.filename or "import"
    contents = await read_limited(file)

    # Parse rows into list of dicts
    rows: List[Dict[str, Any]] = []
    fname = (file.filename or "").lower()

    if fname.endswith(".xlsx") or fname.endswith(".xls"):
        wb = open_workbook(contents)
        sheet = wb.active
        iter_rows = sheet.iter_rows(values_only=True)
        try:
            headers = [str(h).strip() if h is not None else f"col_{idx}" for idx, h in enumerate(next(iter_rows))]
        except StopIteration:
            headers = []
        for r_vals in iter_rows:
            if not any(v is not None for v in r_vals):
                continue
            row_dict = {}
            for col_idx, h in enumerate(headers):
                val = r_vals[col_idx] if col_idx < len(r_vals) else None
                row_dict[h] = val
            rows.append(row_dict)
    else:
        # Default to CSV
        text_content = contents.decode("utf-8-sig", errors="replace")
        csv_reader = csv.DictReader(io.StringIO(text_content))
        for r in csv_reader:
            clean_row = {str(k).strip(): v.strip() if isinstance(v, str) else v for k, v in r.items() if k is not None}
            rows.append(clean_row)

    # Clean key_col name
    key_col_clean = key_col.strip()
    if not rows:
        raise HTTPException(status_code=400, detail="The file has no rows. Nothing was changed.")
    if key_col_clean not in rows[0]:
        found = ", ".join(list(rows[0])[:12]) or "none"
        raise HTTPException(status_code=400, detail=f"The file has no column '{key_col_clean}'. Columns found: {found[:300]}. Nothing was changed.")

    # Check duplicates and prepare rows
    seen_keys: Set[str] = set()
    duplicate_keys: List[str] = []

    for r in rows:
        key_val = str(r.get(key_col_clean) or "").strip()
        if not key_val:
            continue
        if key_val in seen_keys:
            if key_val not in duplicate_keys:
                duplicate_keys.append(key_val)
        else:
            seen_keys.add(key_val)

    # Fetch model files map for reporting candidate models
    model_files = db.query(ModelFile).filter(ModelFile.project_id == project_id).all()
    model_names_map = {m.id: (m.filename or f"Model {m.id}") for m in model_files}

    # Fetch elements to build candidate key lookup
    elem_query = (
        db.query(Element)
        .join(ModelFile, Element.model_id == ModelFile.id)
        .filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
    )
    if model_id is not None:
        elem_query = elem_query.filter(Element.model_id == model_id)
    if key_type == "Space name":
        elem_query = elem_query.filter(Element.ifc_type == "IfcSpace")

    elements = elem_query.all()

    candidates_by_key: Dict[str, List[Element]] = defaultdict(list)
    if key_type == "GlobalId":
        for el in elements:
            if el.global_id:
                candidates_by_key[el.global_id].append(el)
    else:  # "Space name"
        for el in elements:
            if el.name:
                candidates_by_key[el.name].append(el)

    # Re-importing replaces previous values for the same source in the project
    del_query = db.query(LiveValue).filter(
        LiveValue.project_id == project_id,
        LiveValue.source == source_name,
    )
    if model_id is not None:
        del_query = del_query.filter(LiveValue.model_id == model_id)
    del_query.delete()

    matched_by_gid: Dict[str, Dict[str, Any]] = {}
    unmatched_rows: List[Dict[str, Any]] = []
    ambiguous_rows: List[Dict[str, Any]] = []
    records_to_insert: Dict[tuple, LiveValue] = {}

    for r in rows:
        raw_key = r.get(key_col_clean)
        key_val = str(raw_key).strip() if raw_key is not None else ""
        if not key_val:
            continue

        cands = candidates_by_key.get(key_val, [])
        if len(cands) == 0:
            if not any(u["key"] == key_val for u in unmatched_rows):
                unmatched_rows.append({"key": key_val, "reason": "No matching element found in project"})
            continue

        if len(cands) > 1:
            candidate_models = list(dict.fromkeys([model_names_map.get(c.model_id, f"Model {c.model_id}") for c in cands]))
            if not any(a["key"] == key_val for a in ambiguous_rows):
                ambiguous_rows.append({
                    "key": key_val,
                    "candidate_models": candidate_models,
                    "reason": f"Matches {len(cands)} elements across models: {', '.join(candidate_models)}",
                })
            # Ambiguous: do NOT write to database
            continue

        el = cands[0]
        matched_by_gid[el.global_id] = {
            "key": key_val,
            "global_id": el.global_id,
            "name": el.name,
            "model_id": el.model_id,
            "model_name": model_names_map.get(el.model_id, f"Model {el.model_id}"),
        }

        for col, val in r.items():
            if col == key_col_clean or val is None or val == "":
                continue

            num_val = None
            try:
                num_val = float(val)
            except (ValueError, TypeError):
                num_val = None

            # If duplicate key in file, update existing entry with latest row
            rec_key = (el.model_id, el.global_id, col)
            records_to_insert[rec_key] = LiveValue(
                project_id=project_id,
                model_id=el.model_id,
                global_id=el.global_id,
                field=col,
                value_text=str(val),
                value_num=num_val,
                source=source_name,
            )

    for lv in records_to_insert.values():
        db.add(lv)

    db.commit()

    matched_rows = list(matched_by_gid.values())

    return LiveImportResponse(
        matched_count=len(matched_rows),
        unmatched_count=len(unmatched_rows),
        duplicate_count=len(duplicate_keys),
        ambiguous_count=len(ambiguous_rows),
        matched_rows=matched_rows,
        unmatched_rows=unmatched_rows,
        ambiguous_rows=ambiguous_rows,
        duplicate_keys=duplicate_keys,
    )

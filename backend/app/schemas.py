from datetime import datetime
from typing import Optional, List, Dict, Any, Literal
import json
import re

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator


class ProjectCreate(BaseModel):
    name: str
    description: Optional[str] = None
    is_confidential: bool = False


class ProjectRename(BaseModel):
    name: str


class ModelFileSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    name: str
    filename: str
    sha256: Optional[str] = None
    status: str
    error_text: Optional[str] = None
    warning_text: Optional[str] = None
    element_count: int
    crs: Optional[str] = None
    easting: Optional[float] = None
    northing: Optional[float] = None
    elevation: Optional[float] = None
    rotation_deg: Optional[float] = None
    scale: float = 1.0
    place_x: float = 0.0
    place_y: float = 0.0
    place_z: float = 0.0
    place_rot_deg: float = 0.0
    georef_source: str = "none"
    version: int = 1
    parent_model_id: Optional[int] = None
    is_latest: bool = True
    created_at: datetime
    change_id: Optional[int] = None
    before: Optional[Dict[str, Any]] = None
    info_status: Optional[str] = None  # ISO 19650 code (app/info_status.py)
    info_revision: Optional[str] = None

    @computed_field
    @property
    def cde_state(self) -> Optional[str]:
        from app.info_status import state_of

        return state_of(self.info_status)

    @computed_field  # derived from the file name (app/disciplines.py), e.g. "-AR-" -> Architecture
    @property
    def discipline(self) -> str:
        from app.disciplines import discipline_of

        return discipline_of(self.filename)


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str] = None
    is_confidential: bool = False
    origin_easting: Optional[float] = None
    origin_northing: Optional[float] = None
    origin_elevation: Optional[float] = None
    origin_crs: Optional[str] = None
    created_at: datetime
    models: List[ModelFileSummary] = []


class ProjectLocationResponse(BaseModel):
    lat: float
    lon: float
    source: str
    true_north_deg: float = 0.0


class ModelPlacementUpdate(BaseModel):
    place_x: Optional[float] = None
    place_y: Optional[float] = None
    place_z: Optional[float] = None
    place_rot_deg: Optional[float] = None
    dx: Optional[float] = None
    dy: Optional[float] = None
    dz: Optional[float] = None
    drotation_deg: Optional[float] = None


class ElementDetailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    model_id: int
    global_id: str
    express_id: int
    ifc_type: str
    ifc_class: Optional[str] = None
    name: Optional[str] = None
    storey: Optional[str] = None
    storey_global_id: Optional[str] = None
    building: Optional[str] = None
    psets: Dict[str, Dict[str, Any]] = {}
    live_data: Dict[str, Any] = {}
    created_at: datetime
    # Units of the IFC file the values come from (e.g. 0.001 for millimetres), so the viewer can show metres / m²
    length_unit_to_m: float = 1.0
    area_unit_to_m2: float = 1.0


class PropertySummaryResponse(BaseModel):
    pset: str
    name: str
    type: str  # "numeric" | "text"
    element_count: int


class PropertyValueItem(BaseModel):
    model_id: int
    global_id: str
    value: Any


class QueryCondition(BaseModel):
    pset: str
    name: str
    op: Literal["=", "!=", ">", ">=", "<", "<=", "contains", "in"]
    value: Any


class QueryAggregate(BaseModel):
    fn: Literal["count", "sum", "avg", "min", "max"]
    pset: Optional[str] = None
    name: Optional[str] = None


class ProjectQueryRequest(BaseModel):
    match: Literal["all", "any"]
    conditions: List[QueryCondition] = []
    ifc_class: Optional[str] = None
    aggregate: Optional[QueryAggregate] = None


class QueryItem(BaseModel):
    model_id: int
    model_name: Optional[str] = None
    global_id: str
    name: Optional[str] = None
    ifc_class: str


class ProjectQueryResponse(BaseModel):
    count: int
    items: List[QueryItem]
    aggregate_value: Optional[float] = None


class AskRequest(BaseModel):
    question: str = Field(..., max_length=500)


class AskResponse(BaseModel):
    answer: str
    interpreted_query: Optional[Dict[str, Any]] = None
    human_readable_filter: Optional[str] = None
    count: int = 0
    items: List[QueryItem] = []
    aggregate_value: Optional[float] = None
    latency_ms: float = 0.0
    provider: str
    model: str
    mode: Optional[str] = None
    raw_model_output: Optional[str] = None
    raw_output_1: Optional[str] = None
    raw_output_2: Optional[str] = None
    validation_error: Optional[str] = None
    repair_used: bool = False
    tokens: Optional[Dict[str, int]] = None
    error: Optional[str] = None
    status_code: Optional[int] = None


class LLMStatusResponse(BaseModel):
    provider: str
    model: str
    configured: bool
    today_requests: int
    daily_limit: int


class LiveImportResponse(BaseModel):
    matched_count: int
    unmatched_count: int
    duplicate_count: int
    ambiguous_count: int = 0
    matched_rows: List[Dict[str, Any]] = []
    unmatched_rows: List[Dict[str, Any]] = []
    ambiguous_rows: List[Dict[str, Any]] = []
    duplicate_keys: List[str] = []


class TreeNode(BaseModel):
    global_id: str
    kind: str
    name: Optional[str] = None
    elevation: Optional[float] = None
    element_count: int = 0
    express_ids: List[int] = []
    children: List["TreeNode"] = []


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    model_id: int
    kind: str
    status: str
    attempts: int
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    log: Optional[str] = None
    created_at: datetime


class BuildingLevelItem(BaseModel):
    global_id: str
    name: str
    elevation: Optional[float] = None
    space_count: int = 0
    element_count: int = 0


class BuildingOverviewItem(BaseModel):
    model_id: int
    filename: str
    building_name: str
    levels: List[BuildingLevelItem] = []
    min_elevation_m: Optional[float] = None
    max_elevation_m: Optional[float] = None
    height_range_m: float = 0.0
    element_counts_by_class: Dict[str, int] = {}
    space_count: int = 0
    total_space_area_sqm: float = 0.0
    place_x: float = 0.0
    place_y: float = 0.0
    place_z: float = 0.0
    place_rot_deg: float = 0.0


class ViewpointCreate(BaseModel):
    name: str
    camera_position: Dict[str, float]
    camera_target: Dict[str, float]
    section_plane: Optional[Dict[str, Any]] = None
    color_by: Optional[str] = None
    isolated_model_id: Optional[int] = None
    hidden_element_guids: Optional[List[str]] = None


class ViewpointResponse(BaseModel):
    id: int
    project_id: int
    name: str
    camera_position: Dict[str, float]
    camera_target: Dict[str, float]
    section_plane: Optional[Dict[str, Any]] = None
    color_by: Optional[str] = None
    isolated_model_id: Optional[int] = None
    hidden_element_guids: Optional[List[str]] = None
    created_at: datetime


class ModelCheckResultRead(BaseModel):
    id: int
    project_id: int
    model_id: Optional[int] = None
    rule_id: str
    rule_name: str
    severity: str
    element_global_id: Optional[str] = None
    element_class: Optional[str] = None
    element_name: Optional[str] = None
    message: str
    details: Optional[str] = None
    created_at: datetime


class CheckSummaryResponse(BaseModel):
    total_issues: int
    errors: int
    warnings: int
    info: int
    by_rule: Dict[str, int] = {}


# A snapshot is an image as base64, optionally as a data: URL. Anything else is refused: the value is shown back in
# an <img src>, and a guest reviewer can post comments (review of T-034, 2026-12-11). About 4.5 MB of PNG at most.
SNAPSHOT_MAX_CHARS = 6_000_000
_SNAPSHOT_RE = re.compile(r"^(data:image/(png|jpeg);base64,)?[A-Za-z0-9+/\r\n]+={0,2}$")


def check_snapshot(v: Optional[str]) -> Optional[str]:
    if v is None or v == "":
        return v or None
    if len(v) > SNAPSHOT_MAX_CHARS:
        raise ValueError("The snapshot is too large (about 4.5 MB of image at most).")
    if not _SNAPSHOT_RE.match(v):
        raise ValueError("The snapshot must be a PNG or JPEG image as base64.")
    return v


MARKUP_MAX_CHARS = 2_000_000


def check_markup(v: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if v is not None and len(json.dumps(v)) > MARKUP_MAX_CHARS:
        raise ValueError("The markup is too large.")
    return v


class IssueCommentCreate(BaseModel):
    comment: str
    markup_json: Optional[Dict[str, Any]] = None
    viewpoint_data: Optional[Dict[str, Any]] = None
    snapshot_png_base64: Optional[str] = None
    snapshot_url: Optional[str] = None


    @field_validator("snapshot_png_base64")
    @classmethod
    def _snapshot_is_an_image(cls, v):
        return check_snapshot(v)

    @field_validator("markup_json")
    @classmethod
    def _markup_size(cls, v):
        return check_markup(v)


class IssueCommentRead(BaseModel):
    id: int
    guid: str
    issue_id: int
    author: str
    comment: str
    date: datetime
    modified_date: Optional[datetime] = None
    markup_json: Optional[Dict[str, Any]] = None
    viewpoint_data: Optional[Dict[str, Any]] = None
    snapshot_png_base64: Optional[str] = None
    snapshot_url: Optional[str] = None


class LinkedElementItem(BaseModel):
    model_id: Optional[int] = None
    global_id: str
    ifc_type: Optional[str] = None
    name: Optional[str] = None


class IssueCreate(BaseModel):
    title: str
    description: Optional[str] = None
    status: str = "open"
    priority: str = "normal"
    topic_type: str = "Issue"
    stage: Optional[str] = None
    assigned_to: Optional[str] = None
    due_date: Optional[datetime] = None
    viewpoint_data: Optional[Dict[str, Any]] = None
    linked_elements: Optional[List[LinkedElementItem]] = None
    snapshot_png_base64: Optional[str] = None
    snapshot_url: Optional[str] = None
    markup_json: Optional[Dict[str, Any]] = None
    concept_version_id: Optional[int] = None


    @field_validator("snapshot_png_base64")
    @classmethod
    def _snapshot_is_an_image(cls, v):
        return check_snapshot(v)

    @field_validator("markup_json")
    @classmethod
    def _markup_size(cls, v):
        return check_markup(v)


class IssueUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    priority: Optional[str] = None
    topic_type: Optional[str] = None
    stage: Optional[str] = None
    assigned_to: Optional[str] = None
    due_date: Optional[datetime] = None
    viewpoint_data: Optional[Dict[str, Any]] = None
    linked_elements: Optional[List[LinkedElementItem]] = None
    snapshot_png_base64: Optional[str] = None
    snapshot_url: Optional[str] = None
    markup_json: Optional[Dict[str, Any]] = None
    concept_version_id: Optional[int] = None


    @field_validator("snapshot_png_base64")
    @classmethod
    def _snapshot_is_an_image(cls, v):
        return check_snapshot(v)

    @field_validator("markup_json")
    @classmethod
    def _markup_size(cls, v):
        return check_markup(v)


class IssueRead(BaseModel):
    id: int
    guid: str
    project_id: int
    title: str
    description: Optional[str] = None
    status: str
    priority: str
    topic_type: str
    stage: Optional[str] = None
    creation_author: str
    creation_date: datetime
    modified_author: Optional[str] = None
    modified_date: Optional[datetime] = None
    assigned_to: Optional[str] = None
    due_date: Optional[datetime] = None
    viewpoint_data: Optional[Dict[str, Any]] = None
    linked_elements: Optional[List[LinkedElementItem]] = None
    snapshot_png_base64: Optional[str] = None
    snapshot_url: Optional[str] = None
    markup_json: Optional[Dict[str, Any]] = None
    concept_version_id: Optional[int] = None
    comments: List[IssueCommentRead] = []
    change_id: Optional[int] = None


class PropertyDiffItem(BaseModel):
    pset_name: str
    property_name: str
    old_value: Optional[Any] = None
    new_value: Optional[Any] = None


class ElementDiffItem(BaseModel):
    global_id: str
    ifc_type: str
    name: Optional[str] = None
    change_type: str  # "added" | "removed" | "changed" | "unchanged"
    property_diffs: List[PropertyDiffItem] = []


class ModelComparisonSummary(BaseModel):
    total_base: int
    total_target: int
    added: int
    removed: int
    changed: int
    unchanged: int


class ModelComparisonResponse(BaseModel):
    base_model: Dict[str, Any]
    target_model: Dict[str, Any]
    summary: ModelComparisonSummary
    elements: List[ElementDiffItem]
    carbon: Optional[Dict[str, Any]] = None


class SpaceItemSummary(BaseModel):
    model_id: int
    model_name: str
    global_id: str
    express_id: Optional[int] = None
    name: str
    long_name: Optional[str] = None
    building: str
    storey: str
    department: str
    category: str
    area_m2: float
    source_used: str


class GroupMetric(BaseModel):
    name: str
    count: int
    total_area: float
    share_pct: float
    global_ids: List[str] = []


class SpacesDashboardSummary(BaseModel):
    total_spaces: int
    spaces_with_area: int
    total_area_m2: float
    average_area_m2: float
    building_count: int
    sources: Dict[str, int] = {}


class AreaSchemeInfo(BaseModel):
    id: str
    name: str
    count: int
    total_area_m2: float


class SpacesDashboardResponse(BaseModel):
    project_id: int
    project_name: str
    dataset: str = "rooms"
    available_datasets: List[str] = ["rooms", "areas"]
    available_schemes: List[AreaSchemeInfo] = []
    rooms_total_count: int = 0
    rooms_total_area_m2: float = 0.0
    areas_total_count: int = 0
    areas_total_area_m2: float = 0.0
    summary: SpacesDashboardSummary
    by_building: List[GroupMetric] = []
    by_storey: List[GroupMetric] = []
    by_department: List[GroupMetric] = []
    by_category: List[GroupMetric] = []
    spaces: List[SpaceItemSummary] = []






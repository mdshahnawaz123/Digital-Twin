import type * as FRAGS from "@thatopen/fragments";

export interface Project {
  id: number;
  name: string;
  description?: string | null;
  is_confidential?: boolean;
  origin_easting?: number | null;
  origin_northing?: number | null;
  origin_elevation?: number | null;
  origin_crs?: string | null;
  created_at: string;
}

export interface ModelRecord {
  id: number;
  project_id: number;
  name?: string;
  filename: string;
  filesize: number;
  sha256?: string | null;
  ifc_schema?: string | null;
  status: "uploaded" | "extracting" | "converting" | "ready" | "failed";
  error_text?: string | null;
  warning_text?: string | null;
  place_x: number;
  place_y: number;
  place_z: number;
  place_rot_deg: number;
  georef_source: "ifc" | "site_placement" | "manual" | "none";
  scale: number;
  created_at: string;
  updated_at: string;
  version?: number;
  parent_model_id?: number | null;
  is_latest?: boolean;
  info_status?: string | null; // ISO 19650 code (S0–S7, A1…, B1…, CR)
  info_revision?: string | null;
  cde_state?: string | null;
  load_time_ms?: number;
}

export interface TreeNode {
  global_id: string;
  kind: "site" | "building" | "storey" | "space" | string;
  name?: string | null;
  elevation?: number | null;
  element_count: number;
  express_ids?: number[];
  children: TreeNode[];
}

export interface ElementDetail {
  id: number;
  model_id: number;
  global_id: string;
  express_id?: number | null;
  ifc_class?: string;
  ifc_type?: string;
  name?: string | null;
  storey_global_id?: string | null;
  storey?: string | null;
  psets: Record<string, Record<string, string | number>>;
  live_data?: Record<string, any>;
  /** Units of the source IFC file (e.g. 0.001 = millimetres); used to show metres / m². */
  length_unit_to_m?: number;
  area_unit_to_m2?: number;
}

export interface PropertySummary {
  pset: string;
  name: string;
  type: "numeric" | "text";
  element_count: number;
}

export interface PropertyValueItem {
  model_id: number;
  global_id: string;
  value: any;
}

export interface QueryCondition {
  pset: string;
  name: string;
  op: "=" | "!=" | ">" | ">=" | "<" | "<=" | "contains" | "in";
  value: any;
}

export interface QueryAggregate {
  fn: "count" | "sum" | "avg" | "min" | "max";
  pset?: string | null;
  name?: string | null;
}

export interface ProjectQueryRequest {
  match: "all" | "any";
  conditions: QueryCondition[];
  ifc_class?: string;
  aggregate?: QueryAggregate | null;
}

export interface QueryItem {
  model_id: number;
  global_id: string;
  name?: string | null;
  ifc_class: string;
}

export interface ProjectQueryResponse {
  count: number;
  items: QueryItem[];
  aggregate_value?: number | null;
}

export interface AskResponse {
  answer: string;
  interpreted_query?: {
    match: "all" | "any";
    conditions: QueryCondition[];
    ifc_class?: string;
    aggregate?: QueryAggregate | null;
  } | null;
  human_readable_filter?: string | null;
  count: number;
  items: QueryItem[];
  aggregate_value?: number | null;
  latency_ms?: number | null;
  provider?: string | null;
  model?: string | null;
}

export interface LLMStatusResponse {
  provider: string;
  model: string;
  configured: boolean;
  today_requests: number;
  daily_limit: number;
}

export interface LiveImportResponse {
  matched_count: number;
  unmatched_count: number;
  duplicate_count: number;
  ambiguous_count?: number;
  matched_rows: any[];
  unmatched_rows: any[];
  ambiguous_rows?: Array<{ key: string; candidate_models: string[]; reason?: string }>;
  duplicate_keys: string[];
}

export interface ModelPlacement {
  place_x: number;
  place_y: number;
  place_z: number;
  place_rot_deg: number;
  georef_source?: "ifc" | "site_placement" | "manual" | "none" | string | null;
  scale?: number;
}

export interface LoadedModelInfo {
  id: number;
  name: string;
  model: FRAGS.FragmentsModel;
  record: ModelRecord;
  loadTimeMs: number;
  placementTimeMs?: number;
  boundingBox: {
    min: { x: number; y: number; z: number };
    max: { x: number; y: number; z: number };
    center: { x: number; y: number; z: number };
  };
  spaceLocalIds?: number[];
  spaceGuidToLocalId?: Map<string, number>;
  spacePromise?: Promise<void>;
}

export interface MasterplanTwinHook {
  lastCameraRebind?: () => { models: number; camera: string } | null;
  toggleProjection?: () => Promise<"Perspective" | "Orthographic">;
  selectElement?: (modelId: number, globalId: string) => Promise<void>;
  models: Array<{
    id: number;
    name: string;
    boundingBox: {
      min: { x: number; y: number; z: number };
      max: { x: number; y: number; z: number };
      center: { x: number; y: number; z: number };
    };
  }>;
  getSelection: () => { modelId: number; localId: number; globalId: string } | null;
  getSalesBands: () => Array<{ building: string; storey: string; units: number; status: string; color: string }>;
  getSalesColorMs: () => number;
  getSalesActivationMs: () => number;
  isSalesModeActive: () => boolean;
  getProgressColorMs: () => number;
  getElementBox: (globalId: string) => Promise<{ min: { x: number; y: number; z: number }; max: { x: number; y: number; z: number } } | null>;
  walk?: any;
  isProgressActive: () => boolean;
  getScreenPosition: (globalId: string) => Promise<{
    x: number;
    y: number;
    inView: boolean;
    worldCenter?: { x: number; y: number; z: number };
  } | null>;
  getElementVisibility: (modelId: number, globalIds: string[]) => Promise<Record<string, boolean>>;
  getLocalIdVisibility: (modelId: number, localIds: number[]) => Promise<Record<number, boolean>>;
  getLongestWallAngle: (modelId: number) => Promise<{ angleFromEastDeg: number; dx: number; dz: number }>;
  getCameraInfo: () => {
    position: { x: number; y: number; z: number };
    target: { x: number; y: number; z: number };
    elevationDeg: number;
  };
  projectPoint: (point: { x: number; y: number; z: number }) => {
    ndc: { x: number; y: number; z: number };
    inView: boolean;
  };
  fitAll: () => Promise<void>;
  setTopView: () => Promise<void>;
  showAll: () => Promise<void>;
  isolateStorey: (modelId: number, storeyGlobalId: string) => Promise<void>;
  isolateModel?: (modelId: number) => Promise<void>;
  getFps: () => number;
  loadTimings: Record<number, number>;
  getModelBoundingBox: (modelId: number) => {
    min: { x: number; y: number; z: number };
    max: { x: number; y: number; z: number };
    center: { x: number; y: number; z: number };
  } | null;
  getCanvasPixelColor: (x: number, y: number) => { r: number; g: number; b: number; a: number };
  captureScreenshot?: () => string;
  getLegend: () => Array<{ label: string; count: number; color: string }>;
  getActiveFilterCount: () => number;
  placeholderCount?: number;
  averageInputLatencyMs?: number;
  loadedModelCount?: number;
  setSectionPlane?: (type: "horizontal" | "vertical" | "off", offset?: number) => void;
  planViewAtLevel?: (modelId: number, storeyElevation: number) => Promise<void>;
  getSectionPlane?: () => any;
  measureDistance?: (p1: { x: number; y: number; z: number }, p2: { x: number; y: number; z: number }) => { distanceM: number; heightDiffM: number };
  measureArea?: (points: Array<{ x: number; y: number; z: number }>) => number;
  getViewpointData?: () => any;
  restoreViewpointData?: (data: any) => Promise<void>;
  applyComparisonColors?: (diff: any) => Promise<void>;
  highlightSpaceGuids?: (globalIds: string[], colorHex?: string) => Promise<number>;
  clearSpaceHighlights?: () => Promise<void>;
  flyToModel?: (modelId: number, highlight?: boolean) => Promise<void>;
  getCameraPosition?: () => { x: number; y: number; z: number };
  setCameraControlsEnabled?: (enabled: boolean) => void;
  getCameraProjection?: () => "Perspective" | "Orthographic";
  setCameraProjection?: (mode: "Perspective" | "Orthographic") => Promise<"Perspective" | "Orthographic">;
  toggleCameraProjection?: () => Promise<"Perspective" | "Orthographic">;
  exportSectionDxf?: () => Promise<string>;
  setVertexSnapEnabled?: (enabled: boolean) => void;
  isVertexSnapEnabled?: () => boolean;
  standOnUnitBalcony?: (unit: UnitItem) => Promise<{ eye: { x: number; y: number; z: number }; target: { x: number; y: number; z: number }; solarArcPoints: number }>;
  clearSolarArc?: () => void;
  setStudioLookEnabled?: (enabled: boolean) => boolean;
  toggleStudioLook?: () => boolean;
  isStudioLookEnabled?: () => boolean;
  getActivePersona?: () => string;
  setActivePersona?: (persona: string) => string;
  detectSceneClashes?: () => any;
  setCurtainSlider?: (enabled: boolean, splitRatio?: number) => any;
  getCurtainSlider?: () => { enabled: boolean; splitRatio: number };
  setBoardSlide?: (slideIdx: number | null) => number | null;
  getBoardSlide?: () => number | null;
  clearFireEgressPaths?: () => void;
  analyzeUnitPrivacyAndViews?: (unit: UnitItem) => Promise<any>;
  clearPrivacyCone?: () => void;
  applyOperationsHeatmap?: (enabled: boolean) => Promise<any>;
  applyLandscapeMicroclimate?: (enabled: boolean) => void;
  lastLoadProfile?: MasterplanLoadProfile | null;
  getLoadProfile?: () => MasterplanLoadProfile | null;
}

export interface ModelLoadProfileEntry {
  modelId: number;
  filename: string;
  fetchMs: number;
  fragLoadMs: number;
  treeApiMs: number;
  spaceMappingMs: number;
  placementMs: number;
  firstRenderMs: number;
  totalModelMs: number;
}

export interface MasterplanLoadProfile {
  timestamp: string;
  isWarm: boolean;
  totalModels: number;
  wallClockTotalMs: number;
  totalFetchMs: number;
  totalFragLoadMs: number;
  totalTreeApiMs: number;
  totalSpaceMappingMs: number;
  totalPlacementMs: number;
  totalFirstRenderMs: number;
  models: ModelLoadProfileEntry[];
}

export interface BuildingLevelItem {
  global_id: string;
  name: string;
  elevation?: number | null;
  space_count: number;
  element_count: number;
}

export interface BuildingOverviewItem {
  model_id: number;
  filename: string;
  building_name: string;
  levels: BuildingLevelItem[];
  min_elevation_m?: number | null;
  max_elevation_m?: number | null;
  height_range_m: number;
  element_counts_by_class: Record<string, number>;
  space_count: number;
  total_space_area_sqm: number;
  place_x: number;
  place_y: number;
  place_z: number;
  place_rot_deg: number;
}

export interface ViewpointCreate {
  name: string;
  camera_position: { x: number; y: number; z: number };
  camera_target: { x: number; y: number; z: number };
  section_plane?: {
    normal: { x: number; y: number; z: number };
    point: { x: number; y: number; z: number };
    enabled: boolean;
  } | null;
  color_by?: string | null;
  isolated_model_id?: number | null;
  hidden_element_guids?: string[] | null;
}

export interface ViewpointResponse {
  id: number;
  project_id: number;
  name: string;
  camera_position: { x: number; y: number; z: number };
  camera_target: { x: number; y: number; z: number };
  section_plane?: {
    normal: { x: number; y: number; z: number };
    point: { x: number; y: number; z: number };
    enabled: boolean;
  } | null;
  color_by?: string | null;
  isolated_model_id?: number | null;
  hidden_element_guids?: string[] | null;
  created_at: string;
}

export interface ModelCheckResultRead {
  id: number;
  project_id: number;
  model_id?: number | null;
  rule_id: string;
  rule_name: string;
  severity: "error" | "warning" | "info";
  element_global_id?: string | null;
  element_class?: string | null;
  element_name?: string | null;
  message: string;
  details?: string | null;
  created_at: string;
}

export interface CheckSummaryResponse {
  total_issues: number;
  errors: number;
  warnings: number;
  info: number;
  by_rule: Record<string, number>;
}

export interface IssueCommentRead {
  id: number;
  guid: string;
  issue_id: number;
  author: string;
  comment: string;
  date: string;
  modified_date?: string | null;
  markup_json?: any;
  viewpoint_data?: any;
  snapshot_png_base64?: string | null;
  snapshot_url?: string | null;
}

export interface LinkedElementItem {
  model_id?: number | null;
  global_id: string;
  ifc_type?: string | null;
  name?: string | null;
}

export interface IssueCreate {
  title: string;
  description?: string | null;
  status?: string;
  priority?: string;
  topic_type?: string;
  stage?: string | null;
  assigned_to?: string | null;
  due_date?: string | null;
  viewpoint_data?: any;
  linked_elements?: LinkedElementItem[];
  snapshot_png_base64?: string | null;
  markup_json?: any;
  concept_version_id?: number | null;
}

export interface IssueResponse {
  id: number;
  guid: string;
  project_id: number;
  title: string;
  description?: string | null;
  status: string;
  priority: string;
  topic_type: string;
  stage?: string | null;
  creation_author: string;
  creation_date: string;
  modified_author?: string | null;
  modified_date?: string | null;
  assigned_to?: string | null;
  due_date?: string | null;
  viewpoint_data?: any;
  linked_elements?: LinkedElementItem[];
  snapshot_png_base64?: string | null;
  snapshot_url?: string | null;
  markup_json?: any;
  concept_version_id?: number | null;
  comments: IssueCommentRead[];
}

export interface PropertyDiffItem {
  pset_name: string;
  property_name: string;
  old_value?: any;
  new_value?: any;
}

export interface ElementDiffItem {
  global_id: string;
  ifc_type: string;
  name?: string | null;
  change_type: "added" | "removed" | "changed" | "unchanged";
  property_diffs: PropertyDiffItem[];
}

export interface ModelComparisonSummary {
  total_base: number;
  total_target: number;
  added: number;
  removed: number;
  changed: number;
  unchanged: number;
}

export interface ModelComparisonResponse {
  base_model: {
    id: number;
    name: string;
    filename: string;
    version: number;
    created_at: string;
  };
  target_model: {
    id: number;
    name: string;
    filename: string;
    version: number;
    created_at: string;
  };
  summary: ModelComparisonSummary;
  elements: ElementDiffItem[];
}

export interface SpaceItemSummary {
  model_id: number;
  model_name: string;
  global_id: string;
  express_id?: number | null;
  name: string;
  long_name?: string | null;
  building: string;
  storey: string;
  department: string;
  category: string;
  area_m2: number;
  source_used: string;
}

export interface GroupMetric {
  name: string;
  count: number;
  total_area: number;
  share_pct: number;
  global_ids: string[];
}

export interface SpacesDashboardSummary {
  total_spaces: number;
  spaces_with_area: number;
  total_area_m2: number;
  average_area_m2: number;
  building_count: number;
  sources: Record<string, number>;
}

export interface AreaSchemeInfo {
  id: string;
  name: string;
  count: number;
  total_area_m2: number;
}

export interface SpacesDashboardResponse {
  project_id: number;
  project_name: string;
  dataset: string;
  available_datasets: string[];
  available_schemes: AreaSchemeInfo[];
  rooms_total_count: number;
  rooms_total_area_m2: number;
  areas_total_count: number;
  areas_total_area_m2: number;
  summary: SpacesDashboardSummary;
  by_building: GroupMetric[];
  by_storey: GroupMetric[];
  by_department: GroupMetric[];
  by_category: GroupMetric[];
  spaces: SpaceItemSummary[];
}

export interface UnitItem {
  id: number;
  project_id: number;
  unit_key: string;
  sort_key: string;
  building: string;
  storey: string;
  unit_type: string;
  internal_area: number;
  balcony_area: number;
  total_area: number;
  key_source: string;
  source_note?: string | null;
  model_id?: number | null;
  member_element_guids: string[];
  status: "available" | "reserved" | "sold" | "blocked" | "no_status";
  price?: number | null;
  currency?: string | null;
  view?: string | null;
  notes?: string | null;
}

export interface UnitQueryResponse {
  project_id: number;
  total_count: number;
  status_counts: Record<string, number>;
  units: UnitItem[];
}

export interface CommercialImportReport {
  status: string;
  mode: string;
  filename: string;
  file_sha256: string;
  rows_total: number;
  rows_valid: number;
  rows_error: number;
  status_counts: Record<string, number>;
  unknown_keys_count: number;
  unknown_keys: string[];
  preview_rows?: Array<{ unit_key: string; status: UnitItem["status"] }>;
  invalid_statuses?: Array<{ row: number; unit_key: string; status: unknown }>;
  duplicate_keys?: string[];
}

export interface AvailabilityRow {
  building: string;
  unit_type: string;
  available: number;
  reserved: number;
  sold: number;
  blocked: number;
  no_status: number;
  total: number;
  internal_area: number;
  total_area: number;
  total_price?: number | null;
}

export interface AvailabilityResponse {
  project_id: number;
  total_units: number;
  rows: AvailabilityRow[];
}

export interface KPISummary {
  total_units: number;
  sold_units: number;
  sold_pct: number;
  available_units: number;
  reserved_units: number;
  blocked_units: number;
  total_saleable_area_m2: number;
  total_rooms_count: number;
  total_rooms_area_m2: number;
  total_areas_count: number;
  total_areas_gfa_m2: number;
  model_health_score: number;
  open_issues_count: number;
  missing_data_count: number;
  total_value?: number;
  sold_value?: number;
  available_value?: number;
  reserved_value?: number;
  currency?: string;
}

export interface KPITowerItem {
  building: string;
  count: number;
  total_area_m2: number;
  available: number;
  reserved: number;
  sold: number;
  blocked: number;
  sold_pct: number;
  value?: number;
}

export interface KPIHistoryItem {
  id: number;
  taken_at: string;
  taken_by: string;
  reason: string;
  metric: string;
  value: number;
  total_units: number;
  sold_units: number;
}

export interface ProjectKPIResponse {
  project_id: number;
  project_name: string;
  filter: {
    building?: string | null;
    storey?: string | null;
  };
  summary: KPISummary;
  areas: {
    rooms: {
      total_count: number;
      total_area_m2: number;
      by_building: Array<{ building: string; count: number; area_m2: number }>;
      by_storey: Array<{ storey: string; count: number; area_m2: number }>;
    };
    revit_areas: {
      total_count: number;
      total_area_m2: number;
      by_scheme: Array<{ scheme: string; count: number; area_m2: number }>;
    };
  };
  units: {
    total_count: number;
    total_saleable_area_m2: number;
    total_internal_area_m2: number;
    total_balcony_area_m2: number;
    key_source_breakdown: Record<string, { count: number; area_m2: number }>;
    by_type: Array<{
      unit_type: string;
      count: number;
      total_area_m2: number;
      internal_area_m2: number;
      balcony_area_m2: number;
      available: number;
      reserved: number;
      sold: number;
      blocked: number;
      value?: number;
    }>;
    by_tower: KPITowerItem[];
    by_level: Array<{
      location: string;
      building: string;
      storey: string;
      count: number;
      total_area_m2: number;
      sold: number;
      available: number;
      value?: number;
    }>;
  };
  sales: {
    by_status: Record<string, {
      count: number;
      area_m2: number;
      pct_units: number;
      pct_area: number;
      value?: number;
    }>;
    sold_pct: number;
    total_value?: number;
    currency?: string;
  };
  health: {
    score: number;
    score_formula: string;
    check_errors: number;
    check_warnings: number;
    check_infos: number;
    per_model: Array<{
      model_id: number;
      filename: string;
      health_score: number;
      errors: number;
      warnings: number;
      info: number;
    }>;
    issues: {
      total_open: number;
      by_status: Record<string, number>;
      by_priority: Record<string, number>;
    };
  };
  freshness: {
    models: Array<{
      model_id: number;
      filename: string;
      version: number;
      uploaded_at: string;
      age_days: number;
      size_bytes: number;
    }>;
    latest_upload: string | null;
  };
}

export interface ModelDataHealth {
  model_id: number;
  filename: string;
  name: string;
  version: number;
  building: string;
  storey_count: number;
  rooms_count: number;
  rooms_with_unit_number_count: number;
  rooms_with_unit_number_pct: number;
  units_explicit: number;
  units_inferred: number;
  units_excel: number;
  units_missing: number | null;
  units_missing_text: string;
  revit_areas_count: number;
  coordinates_ok: boolean;
  excel_rows_count: number;
  last_uploaded_at: string | null;
  status: "green" | "amber" | "grey" | "red";
  status_reason: string;
  checklist_section: string;
  progress_note?: string | null;
}

declare global {
  interface Window {
    __mt?: MasterplanTwinHook;
  }
}

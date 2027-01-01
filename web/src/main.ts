import * as THREE from "three";
import { MasterplanViewer } from "./viewer";
import {
  getProjects,
  createProject,
  renameProject,
  deleteProject,
  deleteModel,
  getModels,
  getModelTree,
  getModelSpaces,
  getModelElement,
  uploadModel,
  pollModelUntilReady,
  fetchModelFrag,
  patchModelPlacement,
  moveModelToOwnProject,
  getProjectProperties,
  getPropertyValues,
  queryProjectElements,
  importLiveData,
  getLLMStatus,
  askAIAssistant,
  getAuthStatus,
  loginUser,
  logoutUser,
  listUsers,
  createUser,
  deleteUser,
  fetchHealthDetails,
  getAuthHeaders,
  getBuildingsOverview,
  getViewpoints,
  getViewpoint,
  createViewpoint,
  deleteViewpoint,
  runProjectChecks,
  getProjectChecks,
  getProjectChecksSummary,
  getProjectIssues,
  getIssue,
  createIssue,
  updateIssue,
  deleteIssue,
  addIssueComment,
  getExportBcfUrl,
  importProjectBcf,
  compareModelVersions,
  getComparisonExcelUrl,
  getSpacesDashboard,
  getSpacesExcelUrl,
  searchProject,
  apiErrorMessage,
} from "./api";
import type { SearchResultItem } from "./api";
import { renderElementPanel } from "./panel";
import { setupMenus, setupHelp, setupShortcuts, setupSearch } from "./ui";
import { setupProjectMenuGroups } from "./menu_groups";
import { setupSalesHandlers, handleUrlShareableUnit } from "./sales";
import { setupDashboardHandlers } from "./dashboard";
import { setupHealthHandlers } from "./health";
import { setupGisExport } from "./gis";
import { setupProgressHandlers } from "./progress";
import { WalkMode } from "./walk";
import { setupFixPack } from "./fixpack";
import { setupDesignOptions } from "./design_options";
import { FlightMode } from "./flight";
import { setupTours } from "./tours";
import { setupRevisionReport } from "./revision";
import { setupWeeklyReport } from "./weekly_report";
import { setupCostPanel } from "./cost";
import { setupFirmAdmin } from "./firm_admin";
import { onAuthChecked } from "./firm_access";
import { infoStatusChip, openInfoStatusDialog } from "./info_status";
import { setupIds, setupInfoStatusRegister } from "./ids";
import { setupFacilityManagement } from "./fm";
import { setupHandover } from "./handover";
import { setupShare } from "./share";
import { setupConcepts } from "./concepts";
import { setupDecisions } from "./decisions";
import { setupDrift } from "./drift";
import { setupBoq } from "./boq";
import { mountTypeTools } from "./type_tools";
import { setupSchedules } from "./schedules";
import { setupBoards } from "./boards";
import { mountAccParams, setupAcc } from "./acc";
import { setupSunHandlers } from "./sun_controller";
import { setupRenderPanel } from "./render_panel";
import { setupConstructionFilm } from "./film";
import { setupSnagging } from "./snagging";
import { applyAIConnectMode, setupAIConnect } from "./ai_connect";
import { setupAiChanges, setupApiKeys } from "./ai_changes";
import { setupLocalAiDrawer } from "./local_ai_drawer";
import { setupOnboarding, type OnboardingController } from "./onboarding";
import { ReviewMarkupController } from "./markup_mode";
import { isValidMarkupDocument } from "./markup_model";
import { openSheetMarkupModal } from "./sheet_markup";
import { loadPeople, personName } from "./people";
import { accountLink, showBilling } from "./billing_note";
import type { Billing } from "./api";
import { getLang, initI18n, setArabicIndicDigits, setLang, t } from "./i18n";
import type {
  ModelRecord,
  TreeNode,
  PropertySummary,
  QueryItem,
  QueryCondition,
  ProjectQueryRequest,
  AskResponse,
  ModelLoadProfileEntry,
  MasterplanLoadProfile,
  BuildingOverviewItem,
  ModelCheckResultRead,
  ModelComparisonResponse,
  SpacesDashboardResponse,
  GroupMetric,
} from "./types";

export let isAuthEnabled = false;
export let currentUserRole: string | null = null;
export let currentUsername: string | null = null;

let currentProjectId: number | null = null;
let currentProjects: any[] = [];
let isCurrentProjectConfidential: boolean = false;
let currentModels: ModelRecord[] = [];
let viewer: MasterplanViewer | null = null;
const modelTrees = new Map<number, TreeNode[]>();
const activePollingModelIds = new Set<number>();
const activeLoadingModelIds = new Set<number>();
let isRefreshing = false;
let refreshQueued = false;
let projectProperties: PropertySummary[] = [];
let currentQueryResults: QueryItem[] = [];
let lastActiveQueryReq: ProjectQueryRequest | null = null;
let conditionCounter = 0;

// DOM elements
const projectSelect = document.getElementById("project-select") as HTMLSelectElement;
const newProjectBtn = document.getElementById("new-project-btn") as HTMLButtonElement;
const uploadBtn = document.getElementById("upload-ifc-btn") as HTMLButtonElement;
const fileInput = document.getElementById("ifc-file-input") as HTMLInputElement;
const fitAllBtn = document.getElementById("fit-all-btn") as HTMLButtonElement;
const topViewBtn = document.getElementById("top-view-btn") as HTMLButtonElement;
const showUnitsCheckbox = document.getElementById("show-units-checkbox") as HTMLInputElement;
const showAllBtn = document.getElementById("show-all-btn") as HTMLButtonElement;
const fpsBadge = document.getElementById("fps-badge") as HTMLElement;
const modelsList = document.getElementById("models-list") as HTMLElement;
const modelCountBadge = document.getElementById("model-count-badge") as HTMLElement;
const elementPanel = document.getElementById("element-panel-container") as HTMLElement;
const uploadStatusArea = document.getElementById("upload-status-area") as HTMLElement;
const uploadStatusText = document.getElementById("upload-status-text") as HTMLElement;
const uploadProgressFill = document.getElementById("upload-progress-fill") as HTMLElement;
const statusPill = document.getElementById("status-pill") as HTMLElement;

// Colour by & Legend
const colorBySelect = document.getElementById("color-by-select") as HTMLSelectElement;
const clearColorBtn = document.getElementById("clear-color-btn") as HTMLButtonElement;
const legendOverlay = document.getElementById("legend-overlay") as HTMLElement;
const legendTitle = document.getElementById("legend-title") as HTMLElement;
const legendItems = document.getElementById("legend-items") as HTMLElement;
const closeLegendBtn = document.getElementById("close-legend-btn") as HTMLButtonElement;

// Smart Filter Modal
const toggleFilterBtn = document.getElementById("toggle-filter-btn") as HTMLButtonElement;
const filterModal = document.getElementById("filter-modal") as HTMLElement;
const closeFilterBtn = document.getElementById("close-filter-btn") as HTMLButtonElement;
const filterConditionsContainer = document.getElementById("filter-conditions-container") as HTMLElement;
const addConditionBtn = document.getElementById("add-condition-btn") as HTMLButtonElement;
const filterClassSelect = document.getElementById("filter-class-select") as HTMLSelectElement;
const filterResultCount = document.getElementById("filter-result-count") as HTMLElement;
const applyFilterBtn = document.getElementById("apply-filter-btn") as HTMLButtonElement;
const highlightFilterBtn = document.getElementById("highlight-filter-btn") as HTMLButtonElement;
const isolateFilterBtn = document.getElementById("isolate-filter-btn") as HTMLButtonElement;
const filterExportExcelBtn = document.getElementById("filter-export-excel-btn") as HTMLButtonElement;
const resetFilterBtn = document.getElementById("reset-filter-btn") as HTMLButtonElement;
const filterResultsList = document.getElementById("filter-results-list") as HTMLElement;

// Export and Screenshot Toolbar Buttons
const exportExcelBtn = document.getElementById("export-excel-btn") as HTMLButtonElement;
const screenshotBtn = document.getElementById("screenshot-btn") as HTMLButtonElement;

// Live Data Import Modal
const importLiveBtn = document.getElementById("import-live-btn") as HTMLButtonElement;
const importLiveModal = document.getElementById("import-live-modal") as HTMLElement;
const closeImportBtn = document.getElementById("close-import-btn") as HTMLButtonElement;
const cancelImportBtn = document.getElementById("cancel-import-btn") as HTMLButtonElement;
const submitImportBtn = document.getElementById("submit-import-btn") as HTMLButtonElement;
const liveFileInput = document.getElementById("live-file-input") as HTMLInputElement;
const liveKeyColInput = document.getElementById("live-key-col-input") as HTMLInputElement;
const liveKeyTypeSelect = document.getElementById("live-key-type-select") as HTMLSelectElement;
const liveModelSelect = document.getElementById("live-model-select") as HTMLSelectElement;
const importResultMsg = document.getElementById("import-result-msg") as HTMLElement;
const importPreviewArea = document.getElementById("import-preview-area") as HTMLElement;
const detectedColumnsText = document.getElementById("detected-columns-text") as HTMLElement;

// Ask AI Modal elements
const toggleAskBtn = document.getElementById("toggle-ask-btn") as HTMLButtonElement;
const aiStatusBadge = document.getElementById("ai-status-badge") as HTMLElement;
const askModal = document.getElementById("ask-modal") as HTMLElement;
const closeAskBtn = document.getElementById("close-ask-btn") as HTMLButtonElement;
const askModalStatusPill = document.getElementById("ask-modal-status-pill") as HTMLElement;
const askInput = document.getElementById("ask-input") as HTMLInputElement;
const askSendBtn = document.getElementById("ask-send-btn") as HTMLButtonElement;
const askMessageList = document.getElementById("ask-message-list") as HTMLElement;
const askSuggestions = document.getElementById("ask-suggestions") as HTMLElement;

// Auth DOM elements
const userRoleBadge = document.getElementById("user-role-badge") as HTMLElement;
const usersAdminBtn = document.getElementById("users-admin-btn") as HTMLButtonElement;
const systemAdminBtn = document.getElementById("system-admin-btn") as HTMLButtonElement;
const loginHeaderBtn = document.getElementById("login-header-btn") as HTMLButtonElement;
const logoutHeaderBtn = document.getElementById("logout-header-btn") as HTMLButtonElement;

// Login Modal
const loginModal = document.getElementById("login-modal") as HTMLElement;
const closeLoginBtn = document.getElementById("close-login-btn") as HTMLButtonElement;
const cancelLoginBtn = document.getElementById("cancel-login-btn") as HTMLButtonElement;
const submitLoginBtn = document.getElementById("submit-login-btn") as HTMLButtonElement;
const loginUsernameInput = document.getElementById("login-username") as HTMLInputElement;
const loginPasswordInput = document.getElementById("login-password") as HTMLInputElement;
const loginErrorMsg = document.getElementById("login-error-msg") as HTMLElement;

// Users Modal (Admin)
const usersModal = document.getElementById("users-modal") as HTMLElement;
const closeUsersBtn = document.getElementById("close-users-btn") as HTMLButtonElement;
const newUsernameInput = document.getElementById("new-user-username") as HTMLInputElement;
const newPasswordInput = document.getElementById("new-user-password") as HTMLInputElement;
const newUserRoleSelect = document.getElementById("new-user-role") as HTMLSelectElement;
const submitCreateUserBtn = document.getElementById("submit-create-user-btn") as HTMLButtonElement;
const createUserMsg = document.getElementById("create-user-msg") as HTMLElement;
const usersTableBody = document.getElementById("users-table-body") as HTMLElement;

// System Diagnostics Modal
const systemModal = document.getElementById("system-modal") as HTMLElement;
const closeSystemBtn = document.getElementById("close-system-btn") as HTMLButtonElement;

// Phase 2: Buildings Overview Modal
const buildingsModal = document.getElementById("buildings-modal") as HTMLElement;
const toggleBuildingsBtn = document.getElementById("toggle-buildings-btn") as HTMLButtonElement;
const closeBuildingsBtn = document.getElementById("close-buildings-btn") as HTMLButtonElement;
const buildingsTableBody = document.getElementById("buildings-table-body") as HTMLElement;

// Phase 2: Section / Clipping Tool Modal
const sectionModal = document.getElementById("section-modal") as HTMLElement;
const toggleSectionBtn = document.getElementById("toggle-section-btn") as HTMLButtonElement;
const closeSectionBtn = document.getElementById("close-section-btn") as HTMLButtonElement;
const sectionOffsetSlider = document.getElementById("section-offset-slider") as HTMLInputElement;
const sectionOffsetDisplay = document.getElementById("section-offset-display") as HTMLElement;
const planModelSelect = document.getElementById("plan-model-select") as HTMLSelectElement;
const planStoreySelect = document.getElementById("plan-storey-select") as HTMLSelectElement;
const applyPlanViewBtn = document.getElementById("apply-plan-view-btn") as HTMLButtonElement;

// Phase 2: 3D Measure Tool Modal
const measureModal = document.getElementById("measure-modal") as HTMLElement;
const toggleMeasureBtn = document.getElementById("toggle-measure-btn") as HTMLButtonElement;
const closeMeasureBtn = document.getElementById("close-measure-btn") as HTMLButtonElement;
const measureModeDistBtn = document.getElementById("measure-mode-dist") as HTMLButtonElement;
const measureModeAreaBtn = document.getElementById("measure-mode-area") as HTMLButtonElement;
const measureModeOffBtn = document.getElementById("measure-mode-off") as HTMLButtonElement;
const measureClearBtn = document.getElementById("measure-clear-btn") as HTMLButtonElement;
const measureDistDisplay = document.getElementById("measure-dist-display") as HTMLElement;
const measureHDiffDisplay = document.getElementById("measure-hdiff-display") as HTMLElement;
const measureAreaDisplay = document.getElementById("measure-area-display") as HTMLElement;
const measurePointCount = document.getElementById("measure-point-count") as HTMLElement;

// Phase 2: Saved Viewpoints Modal
const viewpointsModal = document.getElementById("viewpoints-modal") as HTMLElement;
const toggleViewpointsBtn = document.getElementById("toggle-viewpoints-btn") as HTMLButtonElement;
const closeViewpointsBtn = document.getElementById("close-viewpoints-btn") as HTMLButtonElement;
const newViewpointNameInput = document.getElementById("new-viewpoint-name") as HTMLInputElement;
const saveCurrentViewBtn = document.getElementById("save-current-view-btn") as HTMLButtonElement;
const viewpointsTableBody = document.getElementById("viewpoints-table-body") as HTMLElement;
const viewpointToastMsg = document.getElementById("viewpoint-toast-msg") as HTMLElement;

// Phase 3: Model Checks Modal
const checksModal = document.getElementById("checks-modal") as HTMLElement;
const toggleChecksBtn = document.getElementById("toggle-checks-btn") as HTMLButtonElement;
const closeChecksBtn = document.getElementById("close-checks-btn") as HTMLButtonElement;
const runChecksBtn = document.getElementById("run-checks-btn") as HTMLButtonElement;
const exportChecksExcelBtn = document.getElementById("export-checks-excel-btn") as HTMLAnchorElement;
const checksTotalBadge = document.getElementById("checks-total-badge") as HTMLElement;
const checksCountAll = document.getElementById("checks-count-all") as HTMLElement;
const checksCountError = document.getElementById("checks-count-error") as HTMLElement;
const checksCountWarning = document.getElementById("checks-count-warning") as HTMLElement;
const checksCountInfo = document.getElementById("checks-count-info") as HTMLElement;
const checksFilterAll = document.getElementById("checks-filter-all") as HTMLButtonElement;
const checksFilterError = document.getElementById("checks-filter-error") as HTMLButtonElement;
const checksFilterWarning = document.getElementById("checks-filter-warning") as HTMLButtonElement;
const checksFilterInfo = document.getElementById("checks-filter-info") as HTMLButtonElement;
const checksTableBody = document.getElementById("checks-table-body") as HTMLElement;
let activeChecksSeverityFilter: string | null = null;

// Phase 4: Issues & BCF Modal
const issuesModal = document.getElementById("issues-modal") as HTMLElement;
const toggleIssuesBtn = document.getElementById("toggle-issues-btn") as HTMLButtonElement;
const closeIssuesBtn = document.getElementById("close-issues-btn") as HTMLButtonElement;
const createIssueBtn = document.getElementById("create-issue-btn") as HTMLButtonElement;
const exportBcfBtn = document.getElementById("export-bcf-btn") as HTMLAnchorElement;
const importBcfInput = document.getElementById("import-bcf-input") as HTMLInputElement;
const importClashesInput = document.getElementById("import-clashes-input") as HTMLInputElement | null;
const issuesTotalBadge = document.getElementById("issues-total-badge") as HTMLElement;
const issuesFilterAll = document.getElementById("issues-filter-all") as HTMLButtonElement;
const issuesFilterOpen = document.getElementById("issues-filter-open") as HTMLButtonElement;
const issuesFilterInProgress = document.getElementById("issues-filter-in-progress") as HTMLButtonElement;
const issuesFilterClosed = document.getElementById("issues-filter-closed") as HTMLButtonElement;
const issuesFilterPriority = document.getElementById("issues-filter-priority") as HTMLSelectElement;
const issuesListContainer = document.getElementById("issues-list-container") as HTMLElement;
const issueDetailPanel = document.getElementById("issue-detail-panel") as HTMLElement;

let activeIssueStatusFilter: string | null = null;
let activeIssuePriorityFilter: string | null = null;
let currentSelectedIssueId: number | null = null;

// Phase 5: Model Versions & Comparison Modal
const compareModal = document.getElementById("compare-modal") as HTMLElement;
const toggleCompareBtn = document.getElementById("toggle-compare-btn") as HTMLButtonElement;
const closeCompareBtn = document.getElementById("close-compare-btn") as HTMLButtonElement;
const compareBaseSelect = document.getElementById("compare-base-select") as HTMLSelectElement;
const compareTargetSelect = document.getElementById("compare-target-select") as HTMLSelectElement;
const runCompareBtn = document.getElementById("run-compare-btn") as HTMLButtonElement;
const applyCompareColorsBtn = document.getElementById("apply-compare-colors-btn") as HTMLButtonElement;
const exportCompareExcelBtn = document.getElementById("export-compare-excel-btn") as HTMLAnchorElement;
const compareFilterAll = document.getElementById("compare-filter-all") as HTMLButtonElement;
const compareFilterAdded = document.getElementById("compare-filter-added") as HTMLButtonElement;
const compareFilterRemoved = document.getElementById("compare-filter-removed") as HTMLButtonElement;
const compareFilterChanged = document.getElementById("compare-filter-changed") as HTMLButtonElement;
const compareFilterUnchanged = document.getElementById("compare-filter-unchanged") as HTMLButtonElement;
const compareCountTotal = document.getElementById("compare-count-total") as HTMLElement;
const compareCountAdded = document.getElementById("compare-count-added") as HTMLElement;
const compareCountRemoved = document.getElementById("compare-count-removed") as HTMLElement;
const compareCountChanged = document.getElementById("compare-count-changed") as HTMLElement;
const compareCountUnchanged = document.getElementById("compare-count-unchanged") as HTMLElement;
const compareTableBody = document.getElementById("compare-table-body") as HTMLElement;

let activeComparisonResult: ModelComparisonResponse | null = null;
let activeCompareFilter: "all" | "added" | "removed" | "changed" | "unchanged" = "all";

// Phase 6: Space & Area Dashboard Modal
const spacesModal = document.getElementById("spaces-modal") as HTMLElement;
const toggleSpacesBtn = document.getElementById("toggle-spaces-btn") as HTMLButtonElement;
const closeSpacesBtn = document.getElementById("close-spaces-btn") as HTMLButtonElement;
const spacesResetHighlightBtn = document.getElementById("spaces-reset-highlight-btn") as HTMLButtonElement;
const spacesExportExcelBtn = document.getElementById("spaces-export-excel-btn") as HTMLAnchorElement;
const spacesProjectBadge = document.getElementById("spaces-project-badge") as HTMLElement;

const spacesDatasetRoomsBtn = document.getElementById("spaces-dataset-rooms-btn") as HTMLButtonElement;
const spacesDatasetAreasBtn = document.getElementById("spaces-dataset-areas-btn") as HTMLButtonElement;
const spacesRoomsCountPill = document.getElementById("spaces-rooms-count-pill") as HTMLElement;
const spacesAreasCountPill = document.getElementById("spaces-areas-count-pill") as HTMLElement;
const spacesSchemeSelect = document.getElementById("spaces-scheme-select") as HTMLSelectElement;
const spacesDatasetIndicator = document.getElementById("spaces-dataset-indicator") as HTMLElement;

const spacesTotalCount = document.getElementById("spaces-total-count") as HTMLElement;
const spacesTotalArea = document.getElementById("spaces-total-area") as HTMLElement;
const spacesAvgArea = document.getElementById("spaces-avg-area") as HTMLElement;
const spacesBuildingCount = document.getElementById("spaces-building-count") as HTMLElement;

const spacesBarChart = document.getElementById("spaces-bar-chart") as HTMLElement;
const spacesShareChart = document.getElementById("spaces-share-chart") as HTMLElement;

const spacesTabBuilding = document.getElementById("spaces-tab-building") as HTMLButtonElement;
const spacesTabStorey = document.getElementById("spaces-tab-storey") as HTMLButtonElement;
const spacesTabDepartment = document.getElementById("spaces-tab-department") as HTMLButtonElement;
const spacesTabCategory = document.getElementById("spaces-tab-category") as HTMLButtonElement;
const spacesTabAll = document.getElementById("spaces-tab-all") as HTMLButtonElement;
const spacesSearchInput = document.getElementById("spaces-search-input") as HTMLInputElement;

const spacesTableHeader = document.getElementById("spaces-table-header") as HTMLElement;
const spacesTableBody = document.getElementById("spaces-table-body") as HTMLElement;

let activeSpacesData: SpacesDashboardResponse | null = null;
let activeSpacesTab: "building" | "storey" | "department" | "category" | "all" = "building";
let activeSpacesSearch: string = "";
let activeSpacesDataset: "rooms" | "areas" = "rooms";
let activeSpacesScheme: string = "";

function showStatusPill(text: string, durationMs = 3000) {
  if (!statusPill) return;
  statusPill.textContent = text;
  statusPill.style.display = "block";
  if (durationMs > 0) {
    setTimeout(() => {
      statusPill.style.display = "none";
    }, durationMs);
  }
}

async function init() {
  const viewerContainer = document.getElementById("viewer-container");
  if (!viewerContainer) {
    console.error("Missing #viewer-container");
    return;
  }

  // 1. Initialize 3D Masterplan Viewer
  viewer = new MasterplanViewer(viewerContainer);
  await viewer.init();
  viewer.onElementSelected = async (modelId: number, globalId: string) => {
    await handleElementSelected(modelId, globalId);
  };
  viewer.onSelectionCleared = () => {
    if (elementPanel) {
      renderElementPanel(elementPanel, null);
    }
  };
  viewer.onFpsUpdated = (fps: number) => {
    if (fpsBadge) fpsBadge.textContent = `${fps} FPS`;
  };
  viewer.onMeasureResult = (res) => {
    if (measurePointCount) measurePointCount.textContent = String(res.points.length);
    if (res.type === "distance") {
      if (measureDistDisplay) measureDistDisplay.textContent = res.distanceM !== undefined ? `${res.distanceM.toFixed(3)} m` : "-- m";
      if (measureHDiffDisplay) measureHDiffDisplay.textContent = res.heightDiffM !== undefined ? `${res.heightDiffM.toFixed(3)} m` : "-- m";
    } else if (res.type === "area") {
      if (measureAreaDisplay) measureAreaDisplay.textContent = res.areaSqm !== undefined ? `${res.areaSqm.toFixed(3)} m²` : "-- m²";
    }
  };

  // 2. Setup header: grouped menus, search, help, shortcuts, loading progress
  setupMenus();
  setupProjectMenuGroups();
  setupDesignOptions();
  setupProjectTools();
  setupPhonePanels();
  setupHelp();
  setupLoadProgressControls();
  const searchUi = setupSearch({
    getProjectId: () => currentProjectId,
    search: (pid, q, signal) => searchProject(pid, q, signal),
    onSelect: (item) => focusSearchResult(item),
  });
  setupShortcuts({
    fitAll: () => viewer?.fitAll(),
    topView: () => viewer?.setTopView(),
    clearSelection: () => {
      viewer?.clearSelection();
      if (elementPanel) renderElementPanel(elementPanel, null);
    },
    focusSearch: () => searchUi.focus(),
    showAll: () => { void viewer?.unhideAll(); },
  });

  fitAllBtn?.addEventListener("click", () => {
    viewer?.fitAll();
  });

  topViewBtn?.addEventListener("click", () => {
    viewer?.setTopView();
  });

  // That Open 3.6: 2D Orthographic / 3D Perspective toggle + 2D CAD DXF export in View menu
  const viewMenuPanel = document.getElementById("menu-view-panel");
  const syncOrthoLabels = (mode: "Perspective" | "Orthographic") => {
    const orthoBtn = document.getElementById("toggle-ortho-btn");
    if (orthoBtn) {
      orthoBtn.innerHTML = mode === "Orthographic" ? `📐 2D Ortho: ON <kbd>O</kbd>` : `📐 2D Ortho <kbd>O</kbd>`;
    }
    const secOrthoBtn = document.getElementById("section-ortho-btn");
    if (secOrthoBtn) {
      secOrthoBtn.textContent = mode === "Orthographic" ? "📐 2D Ortho: ON" : "📐 2D Ortho: OFF";
    }
  };
  const triggerDxfDownload = async () => {
    if (!viewer) return;
    try {
      showStatusPill("Generating 2D CAD projection (.dxf)…", 3000);
      const dxf = await viewer.exportSectionDxf();
      const blob = new Blob([dxf], { type: "application/dxf" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `masterplan_${viewer.activeSectionPlane?.enabled ? "section" : "plan"}.dxf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
      showStatusPill("Exported 2D CAD drawing (.dxf)", 3000);
    } catch (err: any) {
      alert("Failed to export DXF: " + (err?.message || String(err)));
    }
  };
  if (viewMenuPanel && !document.getElementById("toggle-ortho-btn")) {
    const orthoBtn = document.createElement("button");
    orthoBtn.id = "toggle-ortho-btn";
    orthoBtn.className = "app-btn menu-item";
    orthoBtn.setAttribute("role", "menuitem");
    orthoBtn.title = "Toggle between 3D Perspective and true 2D Orthographic projection (O)";
    orthoBtn.innerHTML = `📐 2D Ortho <kbd>O</kbd>`;
    fitAllBtn?.insertAdjacentElement("afterend", orthoBtn);
    orthoBtn.addEventListener("click", async () => {
      if (!viewer) return;
      const mode = await viewer.toggleCameraProjection();
      syncOrthoLabels(mode);
      showStatusPill(`Camera projection: ${mode}`, 2500);
    });

    const dxfMenuBtn = document.createElement("button");
    dxfMenuBtn.id = "export-dxf-menu-btn";
    dxfMenuBtn.className = "app-btn menu-item";
    dxfMenuBtn.setAttribute("role", "menuitem");
    dxfMenuBtn.title = "Export current 2D Plan / Section view as AutoCAD DXF (.dxf)";
    dxfMenuBtn.textContent = "📐 Export 2D CAD (.dxf)";
    viewMenuPanel.appendChild(dxfMenuBtn);
    dxfMenuBtn.addEventListener("click", () => {
      void triggerDxfDownload();
    });

    const studioLookBtn = document.createElement("button");
    studioLookBtn.id = "toggle-studio-look-btn";
    studioLookBtn.className = "app-btn menu-item";
    studioLookBtn.setAttribute("role", "menuitem");
    studioLookBtn.title = "Toggle Architectural Studio Render Mode (warm studio sky, ACES Filmic tone mapping, ground plinth & outlines)";
    studioLookBtn.textContent = "✨ Studio Look: OFF";
    viewMenuPanel.appendChild(studioLookBtn);
    studioLookBtn.addEventListener("click", () => {
      if (!viewer) return;
      const on = viewer.toggleStudioLook();
      studioLookBtn.textContent = on ? "✨ Studio Look: ON" : "✨ Studio Look: OFF";
      showStatusPill(`Studio Look: ${on ? "ON" : "OFF"}`, 2500);
    });

    const curtainBtn = document.createElement("button");
    curtainBtn.id = "toggle-curtain-btn";
    curtainBtn.className = "app-btn menu-item";
    curtainBtn.setAttribute("role", "menuitem");
    curtainBtn.title = "Toggle interactive 3D Split-Screen Curtain Wipe slider across the masterplan";
    curtainBtn.textContent = "🌓 3D Curtain Wipe: OFF";
    viewMenuPanel.appendChild(curtainBtn);
    curtainBtn.addEventListener("click", () => {
      if (!viewer) return;
      const next = !viewer.getCurtainSlider().enabled;
      viewer.setCurtainSlider(next, 0.5);
      curtainBtn.textContent = next ? "🌓 3D Curtain Wipe: ON" : "🌓 3D Curtain Wipe: OFF";
    });
  }

  // WoW #5: Floating Role-Based Persona Switcher + Curtain Wipe + Board Presentation Deck in 3D Viewport
  const viewerMain = document.querySelector("main") || document.getElementById("viewer-container")?.parentElement;
  if (viewerMain && !document.getElementById("persona-switcher-bar")) {
    const personaWrap = document.createElement("div");
    personaWrap.id = "persona-switcher-bar";
    personaWrap.style.cssText = "position:absolute;top:10px;left:50%;transform:translateX(-50%);z-index:24;display:flex;flex-direction:column;align-items:center;gap:6px;pointer-events:none;";
    personaWrap.innerHTML = `
      <div style="display:flex;gap:4px;background:rgba(15,23,42,0.86);backdrop-filter:blur(8px);border:1px solid #334155;border-radius:999px;padding:3px 5px;pointer-events:auto;box-shadow:0 4px 14px rgba(0,0,0,0.35);">
        <button class="app-btn app-btn-sm persona-pill app-btn-primary" data-persona="all" id="persona-btn-all" style="border-radius:999px;padding:3px 10px;font-size:11px;" data-i18n="viewer.roleAll">All</button>
        <button class="app-btn app-btn-sm persona-pill" data-persona="board" id="persona-btn-board" style="border-radius:999px;padding:3px 10px;font-size:11px;">🏛️ <span data-i18n="viewer.roleBoard">Board</span></button>
        <button class="app-btn app-btn-sm persona-pill" data-persona="architect" id="persona-btn-architect" style="border-radius:999px;padding:3px 10px;font-size:11px;">📐 <span data-i18n="viewer.roleArchitect">Architect</span></button>
        <button class="app-btn app-btn-sm persona-pill" data-persona="sales" id="persona-btn-sales" style="border-radius:999px;padding:3px 10px;font-size:11px;">💎 <span data-i18n="viewer.roleSales">Sales</span></button>
        <button class="app-btn app-btn-sm persona-pill" data-persona="site" id="persona-btn-site" style="border-radius:999px;padding:3px 10px;font-size:11px;">🏗️ <span data-i18n="viewer.roleSite">Site</span></button>
      </div>
      <div id="persona-quick-actions" style="display:none;gap:6px;background:rgba(15,23,42,0.92);border:1px solid #334155;border-radius:8px;padding:4px 8px;pointer-events:auto;"></div>
    `;
    viewerMain.appendChild(personaWrap);

    // Interactive 3D Curtain Wipe Overlay
    const curtainOverlay = document.createElement("div");
    curtainOverlay.id = "curtain-slider-overlay";
    curtainOverlay.style.cssText = "position:absolute;inset:0;z-index:22;display:none;pointer-events:none;";
    curtainOverlay.innerHTML = `
      <div id="curtain-divider-line" style="position:absolute;top:0;bottom:0;left:50%;width:2px;background:#38bdf8;box-shadow:0 0 10px #38bdf8;"></div>
      <div style="position:absolute;bottom:24px;left:50%;transform:translateX(-50%);background:rgba(15,23,42,0.9);border:1px solid #38bdf8;border-radius:999px;padding:6px 14px;display:flex;align-items:center;gap:10px;pointer-events:auto;color:#e2e8f0;font-size:11px;">
        <span>◀ Uncut 3D</span>
        <input id="curtain-range-input" type="range" min="0.05" max="0.95" step="0.01" value="0.50" style="width:160px;cursor:ew-resize;" />
        <span>Section Cut ▶</span>
        <button id="close-curtain-btn" class="app-btn app-btn-sm" style="padding:2px 6px;font-size:10px;">×</button>
      </div>
    `;
    viewerMain.appendChild(curtainOverlay);
    const curtainRange = document.getElementById("curtain-range-input") as HTMLInputElement | null;
    const curtainLine = document.getElementById("curtain-divider-line") as HTMLElement | null;
    curtainRange?.addEventListener("input", () => {
      const r = Number(curtainRange.value);
      if (curtainLine) curtainLine.style.left = `${Math.round(r * 100)}%`;
      viewer?.setCurtainSlider(true, r);
    });
    document.getElementById("close-curtain-btn")?.addEventListener("click", () => {
      viewer?.setCurtainSlider(false, 0.5);
    });
    window.addEventListener("mt-curtain-change", (ev: any) => {
      const en = !!ev?.detail?.enabled;
      const ratio = Number(ev?.detail?.splitRatio ?? 0.5);
      curtainOverlay.style.display = en ? "block" : "none";
      if (curtainLine) curtainLine.style.left = `${Math.round(ratio * 100)}%`;
      if (curtainRange) curtainRange.value = String(ratio);
      const cb = document.getElementById("toggle-curtain-btn");
      if (cb) cb.textContent = en ? "🌓 3D Curtain Wipe: ON" : "🌓 3D Curtain Wipe: OFF";
    });

    // Interactive 4-Slide Executive Board Presentation Deck Overlay
    const boardOverlay = document.createElement("div");
    boardOverlay.id = "board-deck-overlay";
    boardOverlay.style.cssText = "position:absolute;left:24px;bottom:24px;width:440px;max-width:92vw;z-index:30;display:none;background:rgba(15,23,42,0.94);backdrop-filter:blur(12px);border:1px solid #38bdf8;border-radius:12px;padding:14px 16px;color:#e2e8f0;box-shadow:0 12px 32px rgba(0,0,0,0.5);";
    boardOverlay.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
        <span id="board-deck-title" style="font-weight:700;font-size:14px;color:#fff;">📽️ Executive Board Briefing</span>
        <div style="display:flex;gap:4px;align-items:center;">
          <button class="app-btn app-btn-sm board-slide-btn" data-slide="0" id="board-slide-0" style="padding:2px 6px;font-size:10px;">1. KPIs</button>
          <button class="app-btn app-btn-sm board-slide-btn" data-slide="1" id="board-slide-1" style="padding:2px 6px;font-size:10px;">2. Gate</button>
          <button class="app-btn app-btn-sm board-slide-btn" data-slide="2" id="board-slide-2" style="padding:2px 6px;font-size:10px;">3. Carbon</button>
          <button class="app-btn app-btn-sm board-slide-btn" data-slide="3" id="board-slide-3" style="padding:2px 6px;font-size:10px;">4. Clashes</button>
          <button class="app-btn app-btn-sm board-slide-btn" data-slide="4" id="board-slide-4" style="padding:2px 6px;font-size:10px;">5. 5D VE</button>
          <button class="app-btn app-btn-sm board-slide-btn" data-slide="5" id="board-slide-5" style="padding:2px 6px;font-size:10px;">6. Ops & Fire</button>
          <button class="app-btn app-btn-sm" id="close-board-deck-btn" style="padding:2px 6px;font-size:10px;">×</button>
        </div>
      </div>
      <div id="board-deck-body" style="font-size:12px;line-height:1.5;min-height:84px;">Loading live project metrics…</div>
    `;
    viewerMain.appendChild(boardOverlay);

    const renderBoardSlide = async (idx: number | null) => {
      if (idx === null || idx < 0) {
        boardOverlay.style.display = "none";
        return;
      }
      boardOverlay.style.display = "block";
      boardOverlay.querySelectorAll<HTMLButtonElement>(".board-slide-btn").forEach((b) => {
        b.classList.toggle("app-btn-primary", Number(b.dataset.slide) === idx);
      });
      const bodyEl = document.getElementById("board-deck-body");
      if (!bodyEl || !currentProjectId) return;
      bodyEl.textContent = "Loading live slide data…";
      try {
        if (idx === 0) {
          const r = await fetch(`/api/projects/${currentProjectId}/kpis`, { headers: getAuthHeaders() });
          const d = r.ok ? await r.json() : {};
          bodyEl.innerHTML = `<div><b>Slide 1 · Masterplan KPIs & Sales Velocity</b></div>
            <div style="margin-top:6px;display:grid;grid-template-columns:1fr 1fr;gap:6px;">
              <div style="background:#0f172a;padding:6px 8px;border-radius:6px;border:1px solid #1e293b;">Units: <b>${d.units?.total ?? 0}</b></div>
              <div style="background:#0f172a;padding:6px 8px;border-radius:6px;border:1px solid #1e293b;">Sold: <b>${d.sales?.sold_pct ?? 0}%</b></div>
              <div style="background:#0f172a;padding:6px 8px;border-radius:6px;border:1px solid #1e293b;">GFA: <b>${Math.round(d.areas?.gfa_m2 ?? 0).toLocaleString()} m²</b></div>
              <div style="background:#0f172a;padding:6px 8px;border-radius:6px;border:1px solid #1e293b;">Health: <b>${d.model_health?.score_pct != null ? d.model_health.score_pct + "%" : "—"}</b></div>
            </div>`;
        } else if (idx === 1) {
          const r = await fetch(`/api/projects/${currentProjectId}/drift`, { headers: getAuthHeaders() });
          const d = r.ok ? await r.json() : {};
          const gk = d.gatekeeper || {};
          bodyEl.innerHTML = `<div><b>Slide 2 · Stage-Gate Concept vs Live BIM Drift</b></div>
            <div style="margin-top:6px;">Verdict: <b>${gk.verdict || d.status || "No approved concept"}</b></div>
            <div>Δ Homes: <b>${gk.delta_homes ?? 0}</b> · Δ NIA: <b>${gk.delta_nia ?? 0} m²</b></div>
            ${d.financial_impact ? `<div style="color:#4ade80;">Est. Revenue Impact: <b>${Number(d.financial_impact.estimated_revenue_delta_aed || 0).toLocaleString()} AED</b></div>` : ""}`;
        } else if (idx === 2) {
          const r = await fetch(`/api/projects/${currentProjectId}/carbon`, { headers: getAuthHeaders() });
          const d = r.ok ? await r.json() : {};
          const esc = (x: any) => String(x ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" } as any)[ch]);
          bodyEl.innerHTML = r.ok ? `<div><b>Slide 3 · Embodied Carbon (indicative)</b></div>
            <div style="margin-top:6px;">Total: <b>${d.total_tonnes_co2e ?? "—"} tCO₂e</b> · Intensity: <b>${d.intensity_kg_co2e_per_m2 != null ? d.intensity_kg_co2e_per_m2 + " kgCO₂e/m²" : "— (no measured slab area)"}</b></div>
            <div style="font-size:11px;color:#94a3b8;margin-top:4px;">${esc(d.factors_basis)} Unmeasured elements: ${d.elements_unmeasured ?? 0}.</div>`
            : `<div><b>Slide 3 · Embodied Carbon</b></div><div>Could not load carbon figures.</div>`;
        } else if (idx === 3) {
          const r = await fetch(`/api/projects/${currentProjectId}/clashes`, { headers: getAuthHeaders() });
          const d = r.ok ? await r.json() : {};
          const sc = viewer?.detectSceneClashes?.() || { count: 0 };
          bodyEl.innerHTML = `<div><b>Slide 4 · 3D Spatial Clash & Headroom Matrix</b></div>
            <div style="margin-top:6px;">Models Checked: <b>${d.models_checked ?? 0}</b> · Total Alerts: <b>${d.total_clashes ?? 0}</b></div>
            <div>Hard Clashes: <b>${d.hard_clashes_count ?? 0}</b> · Headroom Warnings: <b>${d.headroom_warnings_count ?? 0}</b> · Scene AABB Pairs: <b>${sc.count ?? 0}</b></div>`;
        } else if (idx === 4) {
          const r = await fetch(`/api/projects/${currentProjectId}/ve-simulator`, {
            method: "POST",
            headers: getAuthHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({ facade_spec: "precast_punched", structure_spec: "ggbs_low_carbon", mep_spec: "smart_vrf_heat_recovery" }),
          });
          const d = r.ok ? await r.json() : {};
          bodyEl.innerHTML = `<div><b>Slide 5 · Value-Engineering What-if (indicative)</b></div>
            <div style="margin-top:4px;font-size:11px;color:#94a3b8;">Swap: GGBS Concrete + Precast/Punched Facade + Smart VRF</div>
            <div style="margin-top:4px;">Carbon: <b>${d.baseline_tonnes_co2e ?? "—"} → ${d.scenario_tonnes_co2e ?? "—"} tCO₂e</b> (${d.delta_tonnes_co2e ?? "—"} tCO₂e)</div>
            <div style="font-size:11px;color:#94a3b8;">Indicative: assumed multipliers on placeholder carbon factors, not supplier or study data.</div>
            ${d.financial_delta ? `<div style="color:#4ade80;">Est. CapEx Delta: <b>${Number(d.financial_delta.delta_cost_aed || 0).toLocaleString()} AED</b></div>` : ""}`;
        } else if (idx === 5) {
          const [opsRes, fireRes] = await Promise.all([
            fetch(`/api/projects/${currentProjectId}/operations/telemetry`, { headers: getAuthHeaders() }),
            fetch(`/api/projects/${currentProjectId}/fire-egress`, { headers: getAuthHeaders() }),
          ]);
          const ops = opsRes.ok ? await opsRes.json() : {};
          const fire = fireRes.ok ? await fireRes.json() : {};
          const esc6 = (x: any) => String(x ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" } as any)[ch]);
          const lim = fire.limits || {};
          const fireHtml = fire.available
            ? `<div style="margin-top:4px;">Fire escape (concept, ArchiTwin Concept's figures): <b>${esc6(fire.status)}</b></div>
               ${(fire.buildings || []).slice(0, 6).map((b: any) => `<div style="font-size:11px;">${esc6(b.tag)} ${esc6(b.name)}: walk <b>${b.travel_m ?? "—"} m</b> (≤ ${lim.max_travel_m ?? "—"}) · dead end ${b.dead_end_m ?? "—"} m · ${b.stairs_apart_m != null ? `stairs ${b.stairs_apart_m} / ${b.stairs_apart_needed_m} m apart` : "one stair"}${b.homes_off_corridor ? ` · <span style="color:#f87171">${b.homes_off_corridor} homes without a corridor door</span>` : ""}</div>`).join("")}
               <div style="font-size:10px;color:#94a3b8;">${esc6(fire.source)}</div>`
            : `<div style="margin-top:4px;">Fire escape: <b>not available</b>. ${esc6(fire.reason)}</div>`;
          bodyEl.innerHTML = `<div><b>Slide 6 · Operations & Fire Escape</b></div>
            <div style="margin-top:4px;">Operations data: <b>not connected</b>. ${esc6(ops.reason || "")}</div>
            ${fireHtml}`;
        }
      } catch (e: any) {
        bodyEl.textContent = "Could not load slide: " + (e?.message || String(e));
      }
    };
    boardOverlay.querySelectorAll<HTMLButtonElement>(".board-slide-btn").forEach((b) => {
      b.addEventListener("click", () => {
        viewer?.setBoardSlide(Number(b.dataset.slide));
      });
    });
    document.getElementById("close-board-deck-btn")?.addEventListener("click", () => {
      viewer?.setBoardSlide(null);
    });
    window.addEventListener("mt-board-slide", (ev: any) => {
      void renderBoardSlide(ev?.detail?.slide ?? null);
    });

    const PERSONA_ACTIONS: Record<string, Array<{ label: string; targetId?: string; onClick?: () => void }>> = {
      board: [
        { label: "📽️ Present to Board", onClick: () => viewer?.setBoardSlide(0) },
        { label: "📊 Executive KPIs", targetId: "toggle-dashboard-menu-btn" },
        { label: "💡 Concepts & Decision", targetId: "toggle-concepts-btn" },
        { label: "🌱 Carbon (indicative)", onClick: () => viewer?.setBoardSlide(2) },
        { label: "✨ Studio Look", targetId: "toggle-studio-look-btn" },
      ],
      architect: [
        { label: "↗ ArchiTwin Concept", targetId: "toggle-design-options-btn" },
        { label: "💡 Concepts Sync", targetId: "toggle-concepts-btn" },
        { label: "🌓 3D Curtain Wipe", targetId: "toggle-curtain-btn" },
        { label: "⚡ Clash & Headroom", onClick: () => viewer?.setBoardSlide(3) },
        { label: "✂️ Section & DXF", targetId: "toggle-section-btn" },
      ],
      sales: [
        { label: "🏢 Stacking Plan & Units", targetId: "toggle-sales-menu-btn" },
        { label: "☀️ Sun & Sky", targetId: "toggle-sun-btn" },
        { label: "🔗 Buyer Share Links", targetId: "toggle-share-btn" },
        { label: "✨ Studio Look", targetId: "toggle-studio-look-btn" },
      ],
      site: [
        { label: "📅 4D Progress", targetId: "toggle-progress-menu-btn" },
        { label: "💰 5D Cost & BOQ", targetId: "toggle-cost-menu-btn" },
        { label: "📍 Site Snagging", targetId: "toggle-snags-menu-btn" },
        { label: "📦 Handover Pack", targetId: "toggle-handover-btn" },
      ],
    };

    const quickStrip = document.getElementById("persona-quick-actions");
    const syncPersonaUi = (p: string) => {
      personaWrap.querySelectorAll<HTMLButtonElement>(".persona-pill").forEach((btn) => {
        btn.classList.toggle("app-btn-primary", btn.dataset.persona === p);
      });
      if (!quickStrip) return;
      const acts = PERSONA_ACTIONS[p] || [];
      if (!acts.length) {
        quickStrip.style.display = "none";
        quickStrip.innerHTML = "";
        return;
      }
      quickStrip.style.display = "flex";
      quickStrip.innerHTML = acts
        .map((a, idx) => `<button class="app-btn app-btn-sm persona-quick-btn" data-idx="${idx}" id="persona-quick-${p}-${idx}" style="font-size:11px;padding:3px 8px;">${a.label}</button>`)
        .join("");
      quickStrip.querySelectorAll<HTMLButtonElement>(".persona-quick-btn").forEach((b) => {
        b.addEventListener("click", () => {
          const act = acts[Number(b.dataset.idx)];
          if (act?.onClick) act.onClick();
          else if (act?.targetId) (document.getElementById(act.targetId) as HTMLElement | null)?.click();
        });
      });
    };

    personaWrap.querySelectorAll<HTMLButtonElement>(".persona-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = btn.dataset.persona || "all";
        if (viewer) viewer.setActivePersona(p);
        else syncPersonaUi(p);
      });
    });
    window.addEventListener("mt-persona-change", (ev: any) => {
      syncPersonaUi(ev?.detail?.persona || "all");
    });
  }
  window.addEventListener("keydown", async (ev) => {
    const tag = (ev.target as HTMLElement | null)?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (ev.target as HTMLElement | null)?.isContentEditable) return;
    if ((ev.key === "o" || ev.key === "O") && !ev.ctrlKey && !ev.metaKey && !ev.altKey && viewer) {
      const mode = await viewer.toggleCameraProjection();
      syncOrthoLabels(mode);
      showStatusPill(`Camera projection: ${mode}`, 2500);
    }
  });

  showUnitsCheckbox?.addEventListener("change", () => {
    viewer?.setUnitsVisibility(showUnitsCheckbox.checked);
  });

  showAllBtn?.addEventListener("click", async () => {
    showStatusPill("Restoring all storeys and models", 2000);
    await viewer?.showAll();
    for (const m of currentModels) {
      modelCardState.set(m.id, { ...(modelCardState.get(m.id) || {}), hidden: false });
      const cb = document.getElementById(`vis-model-${m.id}`) as HTMLInputElement | null;
      if (cb) cb.checked = true;
      viewer?.setModelVisibility(m.id, true);
    }
  });

  uploadBtn?.addEventListener("click", () => {
    fileInput?.click();
  });

  fileInput?.addEventListener("change", async () => {
    if (fileInput.files && fileInput.files.length > 0) {
      await handleFileUpload(fileInput.files);
      fileInput.value = "";
    }
  });

  newProjectBtn?.addEventListener("click", async () => {
    const name = window.prompt("Enter new project name:");
    if (name && name.trim()) {
      const isConf = window.confirm("Is this project confidential? (Confidential projects disable all external AI features to protect private BIM data)");
      try {
        const proj = await createProject(name.trim(), undefined, isConf);
        const here = new URL(window.location.href);      // a link to another project must not win over the new one
        here.searchParams.delete("project");
        window.history.replaceState(null, "", here);
        await loadProjects(proj.id);
      } catch (err: any) {
        alert("Failed to create project: " + err.message);
      }
    }
  });

  projectSelect?.addEventListener("change", async () => {
    const pId = Number(projectSelect.value);
    if (pId) {
      await selectProject(pId);
      onboardingController?.onProjectChanged();
    }
  });

  // 3. Setup Colour by listeners
  setupColorByHandlers();

  // 4. Setup Filter Modal listeners
  setupFilterHandlers();

  // 5. Setup Live Data Import Modal listeners
  setupLiveImportHandlers();

  // 6. Setup Ask AI Modal listeners
  setupAskAIHandlers();
  await refreshLLMStatus();

  // 6b. Setup Phase 2 Tools (Buildings, Section, Measure, Viewpoints)
  setupPhase2Handlers();

  // 6c. Setup Phase 3 BIM Data Quality Checks
  setupPhase3Handlers();

  // 6d. Setup Phase 4 Issues & BCF
  setupPhase4Handlers();

  // 6e. Setup Phase 5 Model Versions & Comparison
  setupPhase5Handlers();

  // 6f. Setup Phase 6 Space and Area Dashboard
  setupPhase6Handlers();

  // 6g. Setup Step S1 Sales View & Stacking Plan
  if (viewer) {
    setupSalesHandlers(viewer, () => currentProjectId, () => currentUserRole);
    setupSunHandlers(viewer, () => currentProjectId, showStatusPill);
    setupRenderPanel(viewer, () => currentProjectId);
  }
  setupGisExport(() => currentProjectId, () => currentUserRole, () => isAuthEnabled);
  if (viewer) setupProgressHandlers(viewer, () => currentProjectId, () => currentUserRole, () => isAuthEnabled);
  setupFixPack(() => currentProjectId, () => viewer, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupRevisionReport(() => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupWeeklyReport(() => currentProjectId);
  setupCostPanel(() => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupFirmAdmin(() => currentProjectId, () => !isAuthEnabled || currentUserRole === "admin");
  setupHandover(() => viewer, () => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"),
    () => !isAuthEnabled || currentUserRole === "admin");
  setupIds(() => viewer, () => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupFacilityManagement(() => viewer, () => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupInfoStatusRegister(() => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"),
    () => !isAuthEnabled || currentUserRole === "admin");
  setupShare(() => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupConcepts(() => viewer, () => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupDecisions(() => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"), () => !isAuthEnabled || currentUserRole === "admin");
  setupDrift(() => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupBoq(() => viewer, () => currentProjectId);
  setupSchedules(() => viewer, () => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupBoards(() => viewer, () => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupAcc(() => viewer, () => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"),
    () => !isAuthEnabled || currentUserRole === "admin", () => refreshModels());
  setupAIConnect(() => isHostedWeb);
  setupLocalAiDrawer(() => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupAiChanges(() => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"));
  setupApiKeys(() => currentProjectId, () => !isAuthEnabled || currentUserRole === "admin");
  if (viewer) {
    markupController = new ReviewMarkupController({
      getProjectId: () => currentProjectId,
      canEdit: () => !(isAuthEnabled && currentUserRole === "viewer"),
      canSeePrices: () => !(isAuthEnabled && currentUserRole === "viewer"),
      getViewerContainer: () => document.getElementById("viewer-container"),
      setCameraFrozen: (frozen: boolean) => viewer?.setCameraControlsEnabled(!frozen),
      getCurrentViewpoint: () => viewer?.getCurrentViewpointData() ?? null,
      applyViewpoint: async (vp: any) => {
        if (vp && viewer) await viewer.applyViewpointData(vp);
      },
      captureWebGLPng: () => viewer?.captureScreenshot() ?? null,
      getSelectedElements: () => {
        const sel = viewer?.selectedItem;
        if (!sel) return [];
        return [{ model_id: sel.modelId, global_id: sel.globalId }];
      },
      onSaved: (issueId: number) => {
        currentSelectedIssueId = issueId;
        if (issuesModal && issuesModal.style.display === "flex") {
          void loadAndRenderIssues();
        }
      },
      toast: (msg: string) => showStatusPill(msg, 3500),
    });
    document.getElementById("toggle-markup-btn")?.addEventListener("click", () => {
      void markupController?.enterDrawMode();
    });
    (window as any).__mtOpenIssueMarkup = async (issueId: number) => {
      try {
        const iss = await getIssue(issueId);
        if (issuesModal) issuesModal.style.display = "none";
        const cm = document.getElementById("concepts-modal");
        if (cm) cm.style.display = "none";
        const dm = document.getElementById("decisions-modal");
        if (dm) dm.style.display = "none";
        if (isValidMarkupDocument(iss.markup_json) && iss.markup_json.sheet) {
          await openSheetMarkupModal({
            mode: "view",
            sheet: iss.markup_json.sheet,
            initialDoc: iss.markup_json,
            issueTitle: iss.title,
            toast: (msg: string) => showStatusPill(msg, 3000),
          });
        } else {
          await markupController?.openSavedMarkup(iss);
        }
        showStatusPill(`Opened markup: ${iss.title}`, 3000);
      } catch (err: any) {
        showStatusPill(`Could not open markup: ${err?.message || err}`, 4000);
      }
    };

    const walk = new WalkMode(viewer);
    document.getElementById("walk-btn")?.addEventListener("click", () => {
      if (walk.active || walk.picking) walk.exit();
      else walk.startPicking();
    });
    // a feature (e.g. Concepts → Walk the gardens) can start walking at a spot, facing a direction
    window.addEventListener("mt-walk-at", (e: Event) => {
      const d = (e as CustomEvent).detail || {};
      if ([d.x, d.y, d.z].every((v) => typeof v === "number" && isFinite(v))) walk.enter(new THREE.Vector3(d.x, d.y, d.z), typeof d.yaw === "number" ? d.yaw : undefined);
    });
    window.addEventListener("mt-walk-element", (e: Event) => {
      const g = (e as CustomEvent).detail?.globalId;
      if (g) walk.enterAtElement(g);
    });
    if ((window as any).__mt) (window as any).__mt.walk = walk;
    else window.addEventListener("load", () => { if ((window as any).__mt) (window as any).__mt.walk = walk; });

    // F1: cinematic flight to a unit (Sales card buttons, or a link with ?fly=<unit key>)
    const projectName = () => (document.getElementById("project-select") as HTMLSelectElement | null)?.selectedOptions?.[0]?.text || "project";
    const flight = new FlightMode(viewer, walk, projectName);
    (window as any).__mtFlight = flight;
    // W2: guided walk tours (record in Walk mode, replay from View ▾ → 🎞️ Tours)
    setupTours(viewer, walk, () => currentProjectId, () => !(isAuthEnabled && currentUserRole === "viewer"), projectName);
    // T-012: 4D + 5D construction film (time-lapse MP4 with progress and cost)
    setupConstructionFilm(viewer, () => currentProjectId, () => currentUserRole, projectName, () => isAuthEnabled, showStatusPill);
    // T-013: Site snagging on phone/tablet (photo pinned to the 3D model)
    setupSnagging(() => viewer, () => currentProjectId, () => currentUserRole, () => isAuthEnabled, showStatusPill);
    window.addEventListener("mt-fly-unit", async (e: Event) => {
      const d = (e as CustomEvent).detail || {};
      let unit = d.unit;
      if (!unit && d.unitKey && currentProjectId) {
        const r = await fetch(`/api/projects/${currentProjectId}/units`, { headers: getAuthHeaders() });
        unit = r.ok ? ((await r.json()).units || []).find((u: any) => u.unit_key === d.unitKey) : null;
      }
      if (!unit) { showStatusPill(`Unit ${d.unitKey || ""} not found`, 4000); return; }
      if (!(await flight.play(unit, { record: !!d.record }))) showStatusPill("This unit has no room geometry to fly to", 4000);
    });
  }

  // 6h. Setup Step M1 Management KPI Dashboard
  setupDashboardHandlers({
    getProjectId: () => currentProjectId,
    getViewer: () => viewer,
    getUserRole: () => currentUserRole,
    showStatusPill: (msg, timeout) => showStatusPill(msg, timeout),
  });

  // 6i. Setup Step D1 Data Completion & Model Health
  setupHealthHandlers({
    getProjectId: () => currentProjectId,
    getViewer: () => viewer,
    showStatusPill: (msg, timeout) => showStatusPill(msg, timeout),
  });

  // 7. Setup Auth listeners & check authentication
  setupAuthHandlers();
  const authOk = await checkAuth();

  // 7b. T-023: Initialize i18n / RTL from server preference (falling back to browser language)
  await initI18n();
  wordsReady = true;
  showBilling(ownBilling);
  const toggleLanguage = async () => {
    const next = getLang() === "ar" ? "en" : "ar";
    await setLang(next, { persist: true });
  };
  document.getElementById("lang-switch-btn")?.addEventListener("click", () => { void toggleLanguage(); });
  document.getElementById("menu-lang-switch-btn")?.addEventListener("click", () => {
    void toggleLanguage();
  });
  document.getElementById("arabic-indic-digits-cb")?.addEventListener("change", (ev) => {
    const checked = (ev.target as HTMLInputElement).checked;
    void setArabicIndicDigits(checked, true);
  });

  // 8. Load initial projects if authenticated or auth disabled
  if (authOk) {
    onboardingController = setupOnboarding({
      isHosted: () => !!reaAccountUrl,
      canEdit: () => !(isAuthEnabled && currentUserRole === "viewer"),
      getProjectId: () => currentProjectId,
      getProjectName: () => currentProjects.find((p) => p.id === currentProjectId)?.name || "",
      reloadProjects: async (preferredId?: number) => {
        await loadProjects(preferredId);
      },
      openUpload: () => fileInput?.click(),
    });
    const demoId = await onboardingController.bootstrap();
    await loadProjects(demoId ?? undefined);
    onboardingController.onProjectChanged();
    onboardingController.maybeStartGuide();
  }
}

let onboardingController: OnboardingController | null = null;
let markupController: ReviewMarkupController | null = null;
let reaAccountUrl: string | null = null;   // web version: the REA account page (sign out, credits, subscription)
let ownBilling: Billing | null = null;     // web version: the state of the person's own subscription
let wordsReady = false;                    // the language of the screen is known
let isHostedWeb = false;                   // web version (shared server): desktop-only options are hidden

async function checkAuth(): Promise<boolean> {
  try {
    const auth = await getAuthStatus();
    reaAccountUrl = auth.hosted ? auth.account_url || null : null;
    isHostedWeb = !!auth.hosted;
    ownBilling = auth.billing || null;
    if (wordsReady) showBilling(ownBilling);
    applyAIConnectMode(isHostedWeb);
    isAuthEnabled = auth.auth_enabled;
    currentUserRole = auth.role || null;
    currentUsername = auth.username || null;
    onAuthChecked(auth);
    document.body.classList.toggle("hosted-web", isHostedWeb);
    showProjectTools();
    if (isHostedWeb && auth.authenticated) void loadPeople();

    const anonLabel = document.getElementById("user-anon-label");
    if (anonLabel) anonLabel.style.display = auth.auth_enabled && auth.authenticated ? "none" : "inline";
    if (anonLabel && auth.auth_enabled && !auth.authenticated) anonLabel.textContent = "not signed in";
    if (!auth.auth_enabled) {
      if (userRoleBadge) userRoleBadge.style.display = "none";
      if (usersAdminBtn) usersAdminBtn.style.display = "none";
      if (systemAdminBtn) systemAdminBtn.style.display = "inline-block";
      if (loginHeaderBtn) loginHeaderBtn.style.display = "none";
      if (logoutHeaderBtn) logoutHeaderBtn.style.display = "none";
      if (loginModal) loginModal.style.display = "none";
      return true;
    }

    if (auth.authenticated && auth.username) {
      if (userRoleBadge) {
        userRoleBadge.textContent = `${auth.username} (${auth.role})`;
        userRoleBadge.style.display = "inline-block";
      }
      if (usersAdminBtn) {
        usersAdminBtn.style.display = auth.role === "admin" && !auth.hosted ? "inline-block" : "none";
      }
      if (systemAdminBtn) {
        systemAdminBtn.style.display = auth.role === "admin" && !auth.hosted ? "inline-block" : "none";
      }
      if (loginHeaderBtn) loginHeaderBtn.style.display = "none";
      if (logoutHeaderBtn) logoutHeaderBtn.style.display = "inline-block";
      if (loginModal) loginModal.style.display = "none";

      const toggleMarkupBtn = document.getElementById("toggle-markup-btn");
      if (auth.role === "viewer") {
        if (uploadBtn) uploadBtn.style.display = "none";
        if (importLiveBtn) importLiveBtn.style.display = "none";
        if (toggleMarkupBtn) toggleMarkupBtn.style.display = "none";
      } else {
        if (uploadBtn) uploadBtn.style.display = "inline-block";
        if (importLiveBtn) importLiveBtn.style.display = "inline-block";
        if (toggleMarkupBtn) toggleMarkupBtn.style.display = "";
      }
      return true;
    } else {
      if (userRoleBadge) userRoleBadge.style.display = "none";
      if (usersAdminBtn) usersAdminBtn.style.display = "none";
      if (systemAdminBtn) systemAdminBtn.style.display = "none";
      if (auth.hosted && auth.sign_in_url) {
        // web version: no password form; sign in with the REA account and come back here
        window.location.href = `${auth.sign_in_url}?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;
        return false;
      }
      if (loginHeaderBtn) loginHeaderBtn.style.display = "inline-block";
      if (logoutHeaderBtn) logoutHeaderBtn.style.display = "none";
      if (loginModal) loginModal.style.display = "flex";
      return false;
    }
  } catch (err) {
    console.error("Auth status error:", err);
    return true;
  }
}

function setupAuthHandlers() {
  loginHeaderBtn?.addEventListener("click", () => {
    if (loginModal) loginModal.style.display = "flex";
  });
  closeLoginBtn?.addEventListener("click", () => {
    if (loginModal) loginModal.style.display = "none";
  });
  cancelLoginBtn?.addEventListener("click", () => {
    if (loginModal) loginModal.style.display = "none";
  });

  submitLoginBtn?.addEventListener("click", async () => {
    const username = loginUsernameInput.value.trim();
    const password = loginPasswordInput.value;
    if (!username || !password) {
      if (loginErrorMsg) {
        loginErrorMsg.textContent = "Please enter username and password";
        loginErrorMsg.style.display = "block";
      }
      return;
    }
    try {
      if (loginErrorMsg) loginErrorMsg.style.display = "none";
      await loginUser(username, password);
      if (loginModal) loginModal.style.display = "none";
      loginUsernameInput.value = "";
      loginPasswordInput.value = "";
      await checkAuth();
      await loadProjects();
    } catch (err: any) {
      if (loginErrorMsg) {
        loginErrorMsg.textContent = err.message || "Login failed";
        loginErrorMsg.style.display = "block";
      }
    }
  });

  logoutHeaderBtn?.addEventListener("click", async () => {
    try {
      await logoutUser();
    } catch (err: any) {
      showStatusPill(err.message, 6000);
      return;
    }
    // web version: the REA account page signs out of both apps (else the account would sign straight back in)
    if (reaAccountUrl) { window.location.href = accountLink(reaAccountUrl); return; }
    await checkAuth();
  });

  usersAdminBtn?.addEventListener("click", async () => {
    if (usersModal) usersModal.style.display = "flex";
    await refreshUsersList();
  });
  closeUsersBtn?.addEventListener("click", () => {
    if (usersModal) usersModal.style.display = "none";
  });

  systemAdminBtn?.addEventListener("click", () => {
    openSystemModal();
  });
  closeSystemBtn?.addEventListener("click", () => {
    if (systemModal) systemModal.style.display = "none";
  });

  submitCreateUserBtn?.addEventListener("click", async () => {
    const u = newUsernameInput.value.trim();
    const p = newPasswordInput.value;
    const r = newUserRoleSelect.value;
    if (!u || !p) {
      if (createUserMsg) {
        createUserMsg.textContent = "Username and password required";
        createUserMsg.style.color = "#f87171";
        createUserMsg.style.display = "block";
      }
      return;
    }
    try {
      await createUser(u, p, r);
      newUsernameInput.value = "";
      newPasswordInput.value = "";
      if (createUserMsg) {
        createUserMsg.textContent = `User '${u}' created!`;
        createUserMsg.style.color = "#4ade80";
        createUserMsg.style.display = "block";
      }
      await refreshUsersList();
    } catch (err: any) {
      if (createUserMsg) {
        createUserMsg.textContent = err.message;
        createUserMsg.style.color = "#f87171";
        createUserMsg.style.display = "block";
      }
    }
  });
}

async function refreshUsersList() {
  if (!usersTableBody) return;
  try {
    const users = await listUsers();
    usersTableBody.innerHTML = "";
    for (const u of users) {
      const tr = document.createElement("tr");
      tr.style.borderBottom = "1px solid #1e293b";
      tr.innerHTML = `
        <td style="padding: 6px; font-weight: 500;">${u.username}</td>
        <td style="padding: 6px;"><span class="badge ${u.role === 'admin' ? 'badge-manual' : u.role === 'editor' ? 'badge-ready' : 'badge-ifc'}">${u.role}</span></td>
        <td style="padding: 6px; color: ${u.locked ? '#f87171' : '#4ade80'};">${u.locked ? 'Locked' : 'Active'}</td>
        <td style="padding: 6px; text-align: right;">
          <button class="app-btn delete-user-btn" data-id="${u.id}" style="padding: 2px 6px; font-size: 11px; background: rgba(239, 68, 68, 0.2); border-color: rgba(239, 68, 68, 0.4); color: #f87171;">Delete</button>
        </td>
      `;
      usersTableBody.appendChild(tr);
    }
    usersTableBody.querySelectorAll(".delete-user-btn").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        const id = Number((e.currentTarget as HTMLElement).getAttribute("data-id"));
        if (id && confirm("Delete user account?")) {
          try {
            await deleteUser(id);
            await refreshUsersList();
          } catch (err: any) {
            alert(err.message);
          }
        }
      });
    });
  } catch (err) {
    console.error("Failed to list users:", err);
  }
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes === 0) return "0 B";
  const k = 1024;
  const sizes = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + " " + sizes[i];
}

async function openSystemModal() {
  if (!systemModal) return;
  systemModal.style.display = "flex";

  try {
    const data = await fetchHealthDetails();

    // Versions
    const appVerEl = document.getElementById("sys-app-ver");
    if (appVerEl) appVerEl.textContent = data.version_info.app_version;
    const gitShaEl = document.getElementById("sys-git-sha");
    if (gitShaEl) gitShaEl.textContent = data.version_info.git_sha;
    const pyVerEl = document.getElementById("sys-py-ver");
    if (pyVerEl) pyVerEl.textContent = data.version_info.python_version;
    const nodeVerEl = document.getElementById("sys-node-ver");
    if (nodeVerEl) nodeVerEl.textContent = data.version_info.node_version;

    // Disk
    const diskSummary = document.getElementById("sys-disk-summary");
    if (diskSummary) {
      diskSummary.textContent = `Used: ${formatBytes(data.disk_usage.used_bytes)} / Total: ${formatBytes(data.disk_usage.total_bytes)} (Free: ${formatBytes(data.disk_usage.free_bytes)})`;
    }

    const totalUsed = data.disk_usage.used_bytes || 1;
    const dbPct = Math.min(100, Math.max(1, (data.disk_usage.db_size_bytes / totalUsed) * 100));
    const uploadsPct = Math.min(100, Math.max(1, (data.disk_usage.uploads_size_bytes / totalUsed) * 100));
    const fragsPct = Math.min(100, Math.max(1, (data.disk_usage.frags_size_bytes / totalUsed) * 100));
    const backupsPct = Math.min(100, Math.max(1, (data.disk_usage.backups_size_bytes / totalUsed) * 100));

    const barDb = document.getElementById("sys-bar-db");
    if (barDb) barDb.style.width = `${dbPct}%`;
    const barUploads = document.getElementById("sys-bar-uploads");
    if (barUploads) barUploads.style.width = `${uploadsPct}%`;
    const barFrags = document.getElementById("sys-bar-frags");
    if (barFrags) barFrags.style.width = `${fragsPct}%`;
    const barBackups = document.getElementById("sys-bar-backups");
    if (barBackups) barBackups.style.width = `${backupsPct}%`;

    const sizeDb = document.getElementById("sys-size-db");
    if (sizeDb) sizeDb.textContent = formatBytes(data.disk_usage.db_size_bytes);
    const sizeUploads = document.getElementById("sys-size-uploads");
    if (sizeUploads) sizeUploads.textContent = formatBytes(data.disk_usage.uploads_size_bytes);
    const sizeFrags = document.getElementById("sys-size-frags");
    if (sizeFrags) sizeFrags.textContent = formatBytes(data.disk_usage.frags_size_bytes);
    const sizeBackups = document.getElementById("sys-size-backups");
    if (sizeBackups) sizeBackups.textContent = formatBytes(data.disk_usage.backups_size_bytes);

    // Queue
    const qPending = document.getElementById("sys-queue-pending");
    if (qPending) qPending.textContent = String(data.worker_queue.pending);
    const qProcessing = document.getElementById("sys-queue-processing");
    if (qProcessing) qProcessing.textContent = String(data.worker_queue.processing);
    const qCompleted = document.getElementById("sys-queue-completed");
    if (qCompleted) qCompleted.textContent = String(data.worker_queue.completed);
    const qFailed = document.getElementById("sys-queue-failed");
    if (qFailed) qFailed.textContent = String(data.worker_queue.failed);

    // LLM Usage
    const llmReqs = document.getElementById("sys-llm-reqs");
    if (llmReqs) llmReqs.textContent = String(data.llm_usage_today.requests);
    const llmTokens = document.getElementById("sys-llm-tokens");
    if (llmTokens) llmTokens.textContent = String(data.llm_usage_today.input_tokens + data.llm_usage_today.output_tokens);
    const llmTokensSplit = document.getElementById("sys-llm-tokens-split");
    if (llmTokensSplit) llmTokensSplit.textContent = `${data.llm_usage_today.input_tokens} in / ${data.llm_usage_today.output_tokens} out`;
    const llmCost = document.getElementById("sys-llm-cost");
    if (llmCost) llmCost.textContent = `$${data.llm_usage_today.estimated_cost_usd.toFixed(2)}`;

    // Integrity
    const integrityStatus = document.getElementById("sys-integrity-status");
    if (integrityStatus) {
      if (data.integrity.valid) {
        integrityStatus.innerHTML = `<span style="color: #10b981; font-weight: 600;">✓ Healthy</span> — All DB models match disk files.`;
      } else {
        const miss = data.integrity.missing_files.length;
        const unreg = data.integrity.unregistered_files.length;
        integrityStatus.innerHTML = `<span style="color: #f59e0b; font-weight: 600;">⚠ Issues Detected</span> — ${miss} missing file(s), ${unreg} unregistered orphan file(s).`;
      }
    }

    // Recent errors
    const recentErrorsEl = document.getElementById("sys-recent-errors");
    if (recentErrorsEl) {
      if (data.recent_errors && data.recent_errors.length > 0) {
        recentErrorsEl.textContent = data.recent_errors.map(e => `[${e.timestamp}] [${e.level}] ${e.message}`).join("\n");
      } else {
        recentErrorsEl.textContent = "No warning or error events logged.";
      }
    }
  } catch (err) {
    console.error("Failed to load system diagnostics:", err);
  }
}

async function loadProjects(preferredId?: number) {
  try {
    let projects = await getProjects();
    if (projects.length === 0) {
      if (isAuthEnabled && currentUserRole === "viewer") {
        // A viewer (or a guest whose access ended) cannot create one: say so instead of waiting forever
        projectSelect.innerHTML = `<option value="">No projects yet. Ask your firm admin to share one.</option>`;
        currentProjects = [];
        if (viewer && currentProjectId !== null) {
          loadGeneration++;
          await viewer.disposeAllModels();
          modelTrees.clear();
        }
        currentProjectId = null;
        return;
      }
      if (reaAccountUrl) {
        projectSelect.innerHTML = `<option value="">No projects yet</option>`;
        currentProjects = [];
        if (viewer && currentProjectId !== null) {
          loadGeneration++;
          await viewer.disposeAllModels();
          modelTrees.clear();
        }
        currentProjectId = null;
        if (modelsList) {
          modelsList.innerHTML = `
            <div class="empty-state-card" id="projects-empty-state">
              <div class="empty-title" data-i18n="projects.noProjectsTitle">${t("projects.noProjectsTitle")}</div>
              <div data-i18n="projects.noProjectsBody">${t("projects.noProjectsBody")}</div>
              <div class="empty-state-actions">
                <button type="button" class="app-btn app-btn-primary" id="empty-new-project-btn" data-i18n="projects.createProject">${t("projects.createProject")}</button>
                <button type="button" class="app-btn" id="empty-open-demo-btn" data-i18n="projects.openDemo">${t("projects.openDemo")}</button>
              </div>
            </div>
          `;
          document.getElementById("empty-new-project-btn")?.addEventListener("click", () => newProjectBtn?.click());
          document.getElementById("empty-open-demo-btn")?.addEventListener("click", async () => {
            await onboardingController?.openDemoProject(true);
          });
        }
        onboardingController?.onProjectChanged();
        return;
      }
      // Auto-create default project if none exist
      const defaultProj = await createProject("Masterplan Twin Default");
      projects = [defaultProj];
    }
    currentProjects = projects;

    projectSelect.innerHTML = "";
    for (const p of projects) {
      const opt = document.createElement("option");
      opt.value = String(p.id);
      opt.textContent = p.is_confidential ? `🔒 ${p.name} (Confidential)` : p.name;
      projectSelect.appendChild(opt);
    }

    const urlParams = new URLSearchParams(window.location.search);
    const urlProjectId = urlParams.get("project") ? Number(urlParams.get("project")) : null;
    const last = lastProjectId();
    const targetId = urlProjectId && projects.some((p) => p.id === urlProjectId)
      ? urlProjectId
      : preferredId && projects.some((p) => p.id === preferredId)
        ? preferredId
        : last && projects.some((p) => p.id === last)
          ? last
          : projects[0].id;
    projectSelect.value = String(targetId);
    await selectProject(targetId);
    onboardingController?.onProjectChanged();
  } catch (err) {
    console.error("Failed to load projects:", err);
    projectSelect.innerHTML = `<option value="">Could not load projects</option>`;
  }
}

async function selectProject(projectId: number) {
  if (currentProjectId !== projectId && viewer) {
    loadGeneration++;
    loadCancelRequested = false;
    await viewer.disposeAllModels();
    modelTrees.clear();
    activeLoadingModelIds.clear();
    activePollingModelIds.clear();
  }
  currentProjectId = projectId;
  shownOldVersions.clear();
  rememberProject(projectId);
  const proj = currentProjects.find((p) => p.id === projectId);
  isCurrentProjectConfidential = !!proj?.is_confidential;
  if (isCurrentProjectConfidential) {
    if (aiStatusBadge) {
      aiStatusBadge.textContent = "AI: Confidential (Disabled)";
      aiStatusBadge.style.color = "#f59e0b";
    }
  } else {
    refreshLLMStatus();
  }
  // The colour-by property list is not needed to show the models: fetch it alongside, never before, the model load.
  const propertiesLoaded = loadProjectProperties(projectId);
  await refreshModels();
  await propertiesLoaded;

  // Handle shareable unit link (?project=...&unit=...)
  const urlParams = new URLSearchParams(window.location.search);
  const targetUnit = urlParams.get("unit");
  if (targetUnit) {
    await handleUrlShareableUnit(targetUnit);
  }
  // ?fly=<unit key>: play the cinematic flight once every model is on screen
  const flyKey = urlParams.get("fly");
  if (flyKey) {
    const label = document.getElementById("load-progress-label");
    for (let i = 0; i < 600 && !(label?.textContent || "").includes("models loaded") ; i++) await new Promise((r) => setTimeout(r, 500));
    window.dispatchEvent(new CustomEvent("mt-fly-unit", { detail: { unitKey: flyKey } }));
  }
}

async function loadProjectProperties(projectId: number) {
  if (!colorBySelect) return;
  try {
    const props = await getProjectProperties(projectId);
    if (projectId !== currentProjectId) return; // another project was selected meanwhile
    projectProperties = props;
    colorBySelect.innerHTML = `<option value="">(None - Default)</option>`;

    for (const prop of projectProperties) {
      const opt = document.createElement("option");
      opt.value = `${prop.pset}|${prop.name}|${prop.type}`;
      opt.textContent = `${prop.pset} > ${prop.name} (${prop.type}, ${prop.element_count})`;
      colorBySelect.appendChild(opt);
    }
  } catch (err) {
    console.error("Failed to load project properties:", err);
  }
}

function setupColorByHandlers() {
  colorBySelect?.addEventListener("change", async () => {
    const val = colorBySelect.value;
    if (!val) {
      await viewer?.clearColors();
      if (clearColorBtn) clearColorBtn.style.display = "none";
      if (legendOverlay) legendOverlay.style.display = "none";
      return;
    }

    const [pset, name, type] = val.split("|");
    if (!currentProjectId || !viewer) return;

    try {
      showStatusPill(`Coloring by ${pset} > ${name}...`, 1000);
      const values = await getPropertyValues(currentProjectId, pset, name);
      const isNumeric = type === "numeric";
      const legend = await viewer.colorByProperty(pset, name, values, isNumeric);

      renderLegend(pset, name, legend);
      if (clearColorBtn) clearColorBtn.style.display = "inline-block";
    } catch (err: any) {
      alert("Failed to color by property: " + err.message);
    }
  });

  clearColorBtn?.addEventListener("click", async () => {
    await viewer?.clearColors();
    if (colorBySelect) colorBySelect.value = "";
    if (clearColorBtn) clearColorBtn.style.display = "none";
    if (legendOverlay) legendOverlay.style.display = "none";
    showStatusPill("Colours cleared", 1500);
  });

  closeLegendBtn?.addEventListener("click", () => {
    if (legendOverlay) legendOverlay.style.display = "none";
  });
}

function renderLegend(
  pset: string,
  name: string,
  legend: Array<{ label: string; count: number; color: string; value?: any }>
) {
  if (!legendOverlay || !legendTitle || !legendItems) return;

  legendTitle.textContent = `${pset}: ${name}`;
  legendItems.innerHTML = "";

  for (const item of legend) {
    const row = document.createElement("div");
    row.className = "legend-item";
    row.innerHTML = `
      <span class="legend-swatch" style="display:inline-block; width:12px; height:12px; border-radius:2px; background:${item.color};"></span>
      <span class="legend-label" style="flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escapeHtml(item.label)}</span>
      <span class="legend-count" style="font-size:11px; color:#94a3b8; font-weight:600;">${item.count}</span>
    `;
    row.addEventListener("click", async () => {
      if (viewer) {
        showStatusPill(`Isolating ${item.label}...`, 1000);
        await viewer.isolateByLegendValue(item.value ?? item.label);
      }
    });
    legendItems.appendChild(row);
  }

  legendOverlay.style.display = "block";
}

function setupFilterHandlers() {
  toggleFilterBtn?.addEventListener("click", () => {
    if (!filterModal) return;
    const isVisible = filterModal.style.display === "flex";
    filterModal.style.display = isVisible ? "none" : "flex";
    if (!isVisible && filterConditionsContainer.children.length === 0) {
      addConditionRow();
    }
  });

  closeFilterBtn?.addEventListener("click", () => {
    if (filterModal) filterModal.style.display = "none";
  });

  addConditionBtn?.addEventListener("click", () => {
    addConditionRow();
  });

  applyFilterBtn?.addEventListener("click", async () => {
    await executeFilterQuery();
  });

  highlightFilterBtn?.addEventListener("click", async () => {
    if (!viewer || currentQueryResults.length === 0) return;
    showStatusPill(`Highlighting ${currentQueryResults.length} matching elements`, 1500);
    await viewer.highlightQueryResults(currentQueryResults);
  });

  isolateFilterBtn?.addEventListener("click", async () => {
    if (!viewer || currentQueryResults.length === 0) return;
    showStatusPill(`Isolating ${currentQueryResults.length} matching elements`, 1500);
    await viewer.isolateQueryResults(currentQueryResults);
  });

  resetFilterBtn?.addEventListener("click", async () => {
    if (!viewer) return;
    showStatusPill("Filter reset: restoring all elements", 1500);
    await viewer.showAll();
    if (filterResultCount) filterResultCount.textContent = "--";
    if (filterResultsList) {
      filterResultsList.innerHTML = "";
      filterResultsList.style.display = "none";
    }
    highlightFilterBtn.style.display = "none";
    isolateFilterBtn.style.display = "none";
    if (filterExportExcelBtn) filterExportExcelBtn.style.display = "none";
    resetFilterBtn.style.display = "none";
    lastActiveQueryReq = null;
  });

  exportExcelBtn?.addEventListener("click", () => {
    exportExcel();
  });

  filterExportExcelBtn?.addEventListener("click", () => {
    if (lastActiveQueryReq) {
      exportExcel(lastActiveQueryReq);
    } else {
      exportExcel();
    }
  });

  screenshotBtn?.addEventListener("click", () => {
    if (!viewer) return;
    const dataUrl = viewer.captureScreenshot();
    // Convert data URL to Blob so Chromium fires native download events
    const parts = dataUrl.split(",");
    const byteString = atob(parts[1]);
    const ab = new ArrayBuffer(byteString.length);
    const ia = new Uint8Array(ab);
    for (let i = 0; i < byteString.length; i++) {
      ia[i] = byteString.charCodeAt(i);
    }
    const blob = new Blob([ab], { type: "image/png" });
    const url = URL.createObjectURL(blob);

    const a = document.createElement("a");
    const ts = new Date().toISOString().replace(/[:.]/g, "-");
    a.href = url;
    a.download = `masterplan_${ts}.png`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    showStatusPill("Screenshot saved!", 2000);
  });
}

async function exportExcel(queryReq?: ProjectQueryRequest) {
  if (!currentProjectId) return;
  showStatusPill("Generating Excel export...", 2000);
  try {
    const url = `/api/projects/${currentProjectId}/export-excel`;
    let options: RequestInit = {
      headers: getAuthHeaders(),
    };
    if (queryReq) {
      options = {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(queryReq),
      };
    }
    const res = await fetch(url, options);
    if (!res.ok) {
      throw new Error(`Export failed with HTTP ${res.status}`);
    }
    const blob = await res.blob();
    const downloadUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = downloadUrl;
    a.download = `masterplan_project_${currentProjectId}.xlsx`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(downloadUrl);
    showStatusPill("Excel export downloaded!", 2500);
  } catch (err: any) {
    alert("Export failed: " + err.message);
  }
}

function addConditionRow(initial?: { pset: string; name: string; op: string; value: any }) {
  if (!filterConditionsContainer) return;
  const rowId = ++conditionCounter;
  const row = document.createElement("div");
  row.className = "filter-condition-row";
  row.id = `condition-row-${rowId}`;
  row.style.display = "flex";
  row.style.gap = "6px";
  row.style.alignItems = "center";
  row.style.marginBottom = "8px";

  // Build property options
  let propOptions = "";
  for (const p of projectProperties) {
    const isSelected = initial && initial.pset === p.pset && initial.name === p.name ? "selected" : "";
    propOptions += `<option value="${escapeHtml(p.pset)}|${escapeHtml(p.name)}|${p.type}" ${isSelected}>${escapeHtml(p.pset)} > ${escapeHtml(p.name)}</option>`;
  }

  // If initial property wasn't in existing list, add it as custom option
  if (initial && !propOptions.includes(`value="${escapeHtml(initial.pset)}|${escapeHtml(initial.name)}|`)) {
    propOptions += `<option value="${escapeHtml(initial.pset)}|${escapeHtml(initial.name)}|text" selected>${escapeHtml(initial.pset)} > ${escapeHtml(initial.name)}</option>`;
  }

  const op = initial ? initial.op : "=";
  const val = initial && initial.value !== undefined ? String(initial.value) : "";

  row.innerHTML = `
    <select class="app-select cond-prop" style="flex:2; font-size:12px;">
      ${propOptions || `<option value="MP_Unit|Bedrooms|numeric">MP_Unit > Bedrooms</option>`}
    </select>
    <select class="app-select cond-op" style="flex:1; font-size:12px;">
      <option value="=" ${op === "=" ? "selected" : ""}>=</option>
      <option value="!=" ${op === "!=" ? "selected" : ""}>!=</option>
      <option value=">" ${op === ">" ? "selected" : ""}>&gt;</option>
      <option value=">=" ${op === ">=" ? "selected" : ""}>&gt;=</option>
      <option value="<" ${op === "<" ? "selected" : ""}>&lt;</option>
      <option value="<=" ${op === "<=" ? "selected" : ""}>&lt;=</option>
      <option value="contains" ${op === "contains" ? "selected" : ""}>contains</option>
      <option value="in" ${op === "in" ? "selected" : ""}>in</option>
    </select>
    <input type="text" class="app-text-input cond-val" value="${escapeHtml(val)}" placeholder="Value" style="flex:2; background:#1e293b; color:#f8fafc; border:1px solid #334155; padding:4px 8px; border-radius:4px; font-size:12px;" />
    <button class="app-btn remove-cond-btn" style="padding:2px 8px; font-size:12px; color:#ef4444;" title="Remove condition">×</button>
  `;

  row.querySelector(".remove-cond-btn")?.addEventListener("click", () => {
    row.remove();
  });

  filterConditionsContainer.appendChild(row);
}

function openFilterBuilderWithConditions(
  conditions: QueryCondition[],
  matchMode: "all" | "any" = "all",
  ifcClass?: string
) {
  if (!filterModal || !filterConditionsContainer) return;

  filterConditionsContainer.innerHTML = "";
  if (filterClassSelect) {
    filterClassSelect.value = ifcClass || "";
  }
  const matchRadio = document.querySelector(`input[name="filter-match"][value="${matchMode}"]`) as HTMLInputElement;
  if (matchRadio) matchRadio.checked = true;

  if (conditions.length > 0) {
    for (const c of conditions) {
      addConditionRow({ pset: c.pset, name: c.name, op: c.op, value: c.value });
    }
  } else {
    addConditionRow();
  }

  filterModal.style.display = "flex";
  executeFilterQuery();
}

async function executeFilterQuery() {
  if (!currentProjectId) return;

  const matchRadio = document.querySelector('input[name="filter-match"]:checked') as HTMLInputElement;
  const matchMode = (matchRadio?.value === "any" ? "any" : "all") as "all" | "any";
  const ifcClass = filterClassSelect?.value || undefined;

  const conditions: QueryCondition[] = [];
  const rows = filterConditionsContainer.querySelectorAll(".filter-condition-row");

  for (const r of rows) {
    const propSel = r.querySelector(".cond-prop") as HTMLSelectElement;
    const opSel = r.querySelector(".cond-op") as HTMLSelectElement;
    const valInput = r.querySelector(".cond-val") as HTMLInputElement;

    if (!propSel || !opSel || !valInput) continue;
    const [pset, name, type] = propSel.value.split("|");
    const op = opSel.value as QueryCondition["op"];
    const rawVal = valInput.value.trim();

    let val: any = rawVal;
    if (op === "in") {
      val = rawVal.split(",").map((s) => s.trim()).filter(Boolean);
    } else if (type === "numeric" && !isNaN(Number(rawVal)) && rawVal !== "") {
      val = Number(rawVal);
    }

    if (rawVal === "") continue;      // a condition without a value is not finished: it filters nothing
    conditions.push({ pset, name, op, value: val });
  }

  const queryReq: ProjectQueryRequest = {
    match: matchMode,
    conditions,
    ifc_class: ifcClass,
  };

  try {
    if (filterResultCount) filterResultCount.textContent = "Querying...";
    const res = await queryProjectElements(currentProjectId, queryReq);
    currentQueryResults = res.items;

    if (filterResultCount) {
      filterResultCount.textContent = `${res.count} element(s) found`;
    }

    lastActiveQueryReq = queryReq;

    if (highlightFilterBtn) highlightFilterBtn.style.display = "inline-block";
    if (isolateFilterBtn) isolateFilterBtn.style.display = "inline-block";
    if (resetFilterBtn) resetFilterBtn.style.display = "inline-block";
    if (filterExportExcelBtn) filterExportExcelBtn.style.display = "inline-block";

    renderFilterResults(res.items);
  } catch (err: any) {
    if (filterResultCount) filterResultCount.textContent = "Error: " + err.message;
  }
}

function renderFilterResults(items: QueryItem[]) {
  if (!filterResultsList) return;
  filterResultsList.innerHTML = "";

  if (items.length === 0) {
    filterResultsList.innerHTML = `<div style="color:#64748b; font-size:12px; padding:8px;">No matching elements</div>`;
    filterResultsList.style.display = "block";
    return;
  }

  for (const it of items) {
    const row = document.createElement("div");
    row.className = "filter-result-item";
    row.style.padding = "6px 8px";
    row.style.background = "#0f172a";
    row.style.border = "1px solid #334155";
    row.style.borderRadius = "4px";
    row.style.marginBottom = "4px";
    row.style.fontSize = "12px";
    row.style.cursor = "pointer";
    row.style.display = "flex";
    row.style.justifyContent = "space-between";
    row.style.alignItems = "center";

    row.innerHTML = `
      <span style="color:#f8fafc; font-weight:500;">${escapeHtml(it.name || it.ifc_class)}</span>
      <span style="color:#94a3b8; font-size:11px;">${it.ifc_class} (${it.global_id.slice(0, 8)}…)</span>
    `;

    row.addEventListener("click", async () => {
      if (viewer) {
        showStatusPill(`Flying to ${it.name || it.global_id}`, 1500);
        await viewer.flyToElement(it.model_id, it.global_id);
        await viewer.selectElement(it.model_id, it.global_id);
      }
    });

    filterResultsList.appendChild(row);
  }
  filterResultsList.style.display = "block";
}

function setupLiveImportHandlers() {
  importLiveBtn?.addEventListener("click", () => {
    if (!importLiveModal) return;
    importLiveModal.style.display = "flex";
    if (importResultMsg) importResultMsg.style.display = "none";

    // Populate model select
    if (liveModelSelect) {
      liveModelSelect.innerHTML = `<option value="">All models in project</option>`;
      for (const m of currentModels) {
        const opt = document.createElement("option");
        opt.value = String(m.id);
        opt.textContent = m.filename;
        liveModelSelect.appendChild(opt);
      }
    }
  });

  closeImportBtn?.addEventListener("click", () => {
    if (importLiveModal) importLiveModal.style.display = "none";
  });

  cancelImportBtn?.addEventListener("click", () => {
    if (importLiveModal) importLiveModal.style.display = "none";
  });

  liveFileInput?.addEventListener("change", () => {
    if (liveFileInput.files && liveFileInput.files.length > 0) {
      const file = liveFileInput.files[0];
      if (importPreviewArea && detectedColumnsText) {
        importPreviewArea.style.display = "block";
        detectedColumnsText.textContent = `Selected: ${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
      }
    }
  });

  submitImportBtn?.addEventListener("click", async () => {
    if (!currentProjectId) {
      alert("No active project");
      return;
    }
    if (!liveFileInput.files || liveFileInput.files.length === 0) {
      alert("Please select a .csv or .xlsx file");
      return;
    }

    const file = liveFileInput.files[0];
    const keyCol = liveKeyColInput?.value?.trim() || "Unit";
    const keyType = liveKeyTypeSelect?.value || "Space name";
    const modelId = liveModelSelect?.value ? Number(liveModelSelect.value) : undefined;

    try {
      submitImportBtn.disabled = true;
      submitImportBtn.textContent = "Importing...";

      const res = await importLiveData(currentProjectId, file, keyCol, keyType, modelId);

      if (importResultMsg) {
        importResultMsg.style.display = "block";
        const hasAmbiguous = (res.ambiguous_count ?? 0) > 0;
        if (hasAmbiguous) {
          importResultMsg.style.background = "rgba(245, 158, 11, 0.2)";
          importResultMsg.style.color = "#fbbf24";
          importResultMsg.style.border = "1px solid rgba(245, 158, 11, 0.4)";
        } else {
          importResultMsg.style.background = "rgba(34, 197, 94, 0.2)";
          importResultMsg.style.color = "#4ade80";
          importResultMsg.style.border = "1px solid rgba(34, 197, 94, 0.4)";
        }

        let html = `
          <strong>${hasAmbiguous ? "Import Completed with Ambiguities" : "Import Successful!"}</strong><br />
          Matched: <strong>${res.matched_count}</strong> |
          Unmatched: <strong>${res.unmatched_count}</strong> |
          Duplicates: <strong>${res.duplicate_count}</strong> |
          Ambiguous: <strong>${res.ambiguous_count ?? 0}</strong>
        `;

        if (hasAmbiguous && res.ambiguous_rows && res.ambiguous_rows.length > 0) {
          html += `<div style="margin-top:8px; font-size:11px; color:#fde68a;">
            <strong>⚠️ Ambiguous Rows (Not Written):</strong><br />
            ${res.ambiguous_rows
              .map(
                (a) =>
                  `• <code>${escapeHtml(a.key)}</code> matches: ${escapeHtml(
                    a.candidate_models.join(", ")
                  )}`
              )
              .join("<br />")}
            <div style="margin-top:4px; font-style:italic; color:#cbd5e1;">Select a specific model above to restrict import to that building.</div>
          </div>`;
        }

        importResultMsg.innerHTML = html;
      }

      showStatusPill(
        `Live data: ${res.matched_count} matched, ${res.ambiguous_count ?? 0} ambiguous, ${res.unmatched_count} unmatched`,
        4000
      );

      // Refresh project properties to display Live pset in Colour by and Filter
      await loadProjectProperties(currentProjectId);
    } catch (err: any) {
      if (importResultMsg) {
        importResultMsg.style.display = "block";
        importResultMsg.style.background = "rgba(239, 68, 68, 0.2)";
        importResultMsg.style.color = "#f87171";
        importResultMsg.style.border = "1px solid rgba(239, 68, 68, 0.4)";
        importResultMsg.textContent = "Import failed: " + err.message;
      }
    } finally {
      submitImportBtn.disabled = false;
      submitImportBtn.textContent = "Import Values";
    }
  });
}

async function refreshLLMStatus() {
  try {
    const st = await getLLMStatus();
    if (st.configured) {
      document.body.classList.remove("ai-elsewhere");
      const label = st.model || st.provider;
      if (aiStatusBadge) {
        aiStatusBadge.textContent = `🤖 ${label}`;
        aiStatusBadge.className = "badge badge-ai-status badge-ai-online";
        aiStatusBadge.title = `AI Assistant (${st.provider}: ${st.model}) - ${st.today_requests}/${st.daily_limit} reqs today`;
      }
      if (askModalStatusPill) {
        askModalStatusPill.textContent = label;
        askModalStatusPill.className = "badge badge-ai-status badge-ai-online";
      }
    } else {
      if (aiStatusBadge) {
        aiStatusBadge.textContent = "AI offline";
        aiStatusBadge.className = "badge badge-ai-status badge-ai-offline";
        aiStatusBadge.title = "No API key configured for AI provider";
      }
      if (askModalStatusPill) {
        askModalStatusPill.textContent = "Offline";
        askModalStatusPill.className = "badge badge-ai-status badge-ai-offline";
      }
    }
  } catch (_e) {
    if (aiStatusBadge) {
      aiStatusBadge.textContent = "AI offline";
      aiStatusBadge.className = "badge badge-ai-status badge-ai-offline";
    }
  }
}

function setupAskAIHandlers() {
  toggleAskBtn?.addEventListener("click", () => {
    if (!askModal) return;
    const isVisible = askModal.style.display === "flex";
    askModal.style.display = isVisible ? "none" : "flex";
    if (!isVisible) {
      askInput?.focus();
    }
  });

  closeAskBtn?.addEventListener("click", () => {
    if (askModal) askModal.style.display = "none";
  });

  askSuggestions?.addEventListener("click", (e) => {
    const target = (e.target as HTMLElement).closest(".ask-suggestion-chip") as HTMLElement;
    if (target && target.dataset.question) {
      if (askInput) askInput.value = target.dataset.question;
      handleAskSubmit();
    }
  });

  askSendBtn?.addEventListener("click", () => {
    handleAskSubmit();
  });

  askInput?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleAskSubmit();
    }
  });
}

async function handleAskSubmit() {
  if (!currentProjectId || !askInput) return;
  if (isCurrentProjectConfidential) {
    alert("Ask AI is disabled for confidential projects (project data cannot be sent to external AI providers).");
    return;
  }
  const question = askInput.value.trim();
  if (!question) return;

  // Render user bubble
  const userBubble = document.createElement("div");
  userBubble.className = "ask-bubble-user";
  userBubble.textContent = question;
  askMessageList.appendChild(userBubble);

  askInput.value = "";
  askSendBtn.disabled = true;
  askSendBtn.textContent = "...";

  // Create temporary loading assistant bubble
  const assistantBubble = document.createElement("div");
  assistantBubble.className = "ask-bubble-assistant";
  assistantBubble.innerHTML = `
    <div style="color: #94a3b8; display: flex; align-items: center; gap: 6px;">
      <span>Thinking...</span>
    </div>
  `;
  askMessageList.appendChild(assistantBubble);
  assistantBubble.scrollIntoView({ behavior: "smooth" });

  try {
    const res = await askAIAssistant(currentProjectId, question);
    renderAssistantResponse(assistantBubble, res);
  } catch (err: any) {
    assistantBubble.innerHTML = `
      <div style="color: #ef4444;">Error: ${escapeHtml(err.message || "Failed to get response")}</div>
    `;
  } finally {
    askSendBtn.disabled = false;
    askSendBtn.textContent = "Ask";
    assistantBubble.scrollIntoView({ behavior: "smooth" });
  }
}

function renderAssistantResponse(container: HTMLElement, res: AskResponse) {
  container.innerHTML = "";

  const answerText = document.createElement("div");
  answerText.style.fontWeight = "500";
  answerText.textContent = res.answer;
  container.appendChild(answerText);

  // Interpretation chips
  const interp = res.interpreted_query;
  if (interp) {
    const chipsDiv = document.createElement("div");
    chipsDiv.className = "ask-chips-container";

    if (interp.ifc_class) {
      const chip = document.createElement("span");
      chip.className = "ask-chip";
      chip.textContent = `Type: ${interp.ifc_class}`;
      chipsDiv.appendChild(chip);
    }

    if (interp.conditions && interp.conditions.length > 0) {
      for (const c of interp.conditions) {
        const chip = document.createElement("span");
        chip.className = "ask-chip";
        chip.textContent = `${c.pset}.${c.name} ${c.op} ${c.value}`;
        chipsDiv.appendChild(chip);
      }
    }

    if (interp.aggregate) {
      const chip = document.createElement("span");
      chip.className = "ask-chip";
      chip.style.borderColor = "#f59e0b";
      chip.style.color = "#f59e0b";
      const prop = interp.aggregate.pset && interp.aggregate.name ? `${interp.aggregate.pset}.${interp.aggregate.name}` : "";
      chip.textContent = `Aggregate: ${interp.aggregate.fn.toUpperCase()}(${prop})`;
      chipsDiv.appendChild(chip);
    }

    container.appendChild(chipsDiv);
  }

  // Action buttons bar (Highlight, Isolate, Edit in filter builder)
  if (interp || (res.items && res.items.length > 0)) {
    const actionsBar = document.createElement("div");
    actionsBar.className = "ask-actions-bar";

    const items = res.items || [];

    if (items.length > 0) {
      const highlightBtn = document.createElement("button");
      highlightBtn.className = "ask-action-btn ask-action-highlight";
      highlightBtn.innerHTML = `<span>✨</span><span>Highlight (${items.length})</span>`;
      highlightBtn.addEventListener("click", async () => {
        if (!viewer) return;
        showStatusPill(`Highlighting ${items.length} matching elements`, 1500);
        await viewer.highlightQueryResults(items);
      });
      actionsBar.appendChild(highlightBtn);

      const isolateBtn = document.createElement("button");
      isolateBtn.className = "ask-action-btn ask-action-isolate";
      isolateBtn.innerHTML = `<span>👁️</span><span>Isolate (${items.length})</span>`;
      isolateBtn.addEventListener("click", async () => {
        if (!viewer) return;
        showStatusPill(`Isolating ${items.length} matching elements`, 1500);
        await viewer.isolateQueryResults(items);
      });
      actionsBar.appendChild(isolateBtn);
    }

    if (interp) {
      const editFilterBtn = document.createElement("button");
      editFilterBtn.className = "ask-action-btn ask-action-edit-filter";
      editFilterBtn.innerHTML = `<span>✏️</span><span>Edit in filter builder</span>`;
      editFilterBtn.addEventListener("click", () => {
        if (askModal) askModal.style.display = "none";
        openFilterBuilderWithConditions(
          interp.conditions || [],
          interp.match || "all",
          interp.ifc_class
        );
      });
      actionsBar.appendChild(editFilterBtn);
    }

    container.appendChild(actionsBar);
  }

  // Items preview list
  if (res.items && res.items.length > 0) {
    const previewContainer = document.createElement("div");
    previewContainer.className = "ask-items-preview";

    for (const it of res.items) {
      const row = document.createElement("div");
      row.className = "ask-item-row";
      row.innerHTML = `
        <span style="font-weight: 500;">${escapeHtml(it.name || it.global_id)}</span>
        <span style="color: #64748b; font-family: monospace;">${escapeHtml(it.global_id.slice(0, 10))}...</span>
      `;
      row.addEventListener("click", async () => {
        if (!viewer) return;
        await viewer.selectElement(it.model_id, it.global_id);
      });
      previewContainer.appendChild(row);
    }

    container.appendChild(previewContainer);
  }
}

/* ---------- Q2: overall loading progress + cancel ---------- */
let loadGeneration = 0;
let loadCancelRequested = false;
const loadProgress = { total: 0, done: 0, failed: [] as string[], bytes: 0 };

function progressEls() {
  return {
    bar: document.getElementById("load-progress"),
    label: document.getElementById("load-progress-label"),
    fill: document.getElementById("load-progress-fill") as HTMLElement | null,
    cancel: document.getElementById("cancel-loading-btn") as HTMLButtonElement | null,
  };
}

function renderLoadProgress(finalText?: string) {
  const { bar, label, fill, cancel } = progressEls();
  if (!bar || !label || !fill) return;
  bar.style.display = "flex";
  const mb = (loadProgress.bytes / (1024 * 1024)).toFixed(1);
  const failed = loadProgress.failed.length ? ` · ${loadProgress.failed.length} failed` : "";
  label.textContent = finalText ?? `Loading models ${loadProgress.done}/${loadProgress.total} · ${mb} MB${failed}`;
  label.title = loadProgress.failed.join("\n");
  fill.style.width = `${loadProgress.total ? Math.round((loadProgress.done / loadProgress.total) * 100) : 0}%`;
  bar.classList.toggle("has-error", loadProgress.failed.length > 0);
  if (cancel) cancel.style.display = finalText ? "none" : "inline-block";
}

function startLoadProgress(total: number) {
  loadProgress.total = total;
  loadProgress.done = 0;
  loadProgress.failed = [];
  loadProgress.bytes = 0;
  loadCancelRequested = false;
  const { cancel } = progressEls();
  if (cancel) {
    cancel.dataset.mode = "";
    cancel.textContent = "Cancel loading";
  }
  renderLoadProgress();
}

function finishLoadProgress(cancelled: boolean) {
  const { bar } = progressEls();
  const failed = loadProgress.failed.length;
  const text = cancelled
    ? `Loading cancelled · ${loadProgress.done} of ${loadProgress.total} models loaded`
    : failed
      ? `${loadProgress.done - failed} of ${loadProgress.total} models loaded · ${failed} failed (hover for details)`
      : `All ${loadProgress.total} models loaded · ${(loadProgress.bytes / (1024 * 1024)).toFixed(1)} MB`;
  renderLoadProgress(text);
  const { cancel } = progressEls();
  if (cancel) {
    cancel.dataset.mode = cancelled ? "resume" : "";
    cancel.textContent = cancelled ? "Load remaining" : "Cancel loading";
    cancel.style.display = cancelled ? "inline-block" : "none";
  }
  if (!failed && !cancelled && bar) window.setTimeout(() => { if (!loadCancelRequested) bar.style.display = "none"; }, 2500);
}

function setupLoadProgressControls() {
  const btn = document.getElementById("cancel-loading-btn") as HTMLButtonElement | null;
  btn?.addEventListener("click", () => {
    if (btn.dataset.mode === "resume") {
      btn.dataset.mode = "";
      btn.textContent = "Cancel loading";
      loadCancelRequested = false;
      refreshModels();
    } else {
      loadCancelRequested = true;
      btn.textContent = "Cancelling…";
    }
  });
}

async function refreshModels() {
  if (!currentProjectId || !viewer) return;
  if (isRefreshing) {
    refreshQueued = true;
    return;
  }
  isRefreshing = true;

  try {
    do {
      refreshQueued = false;
      const allVersions = await getModels(currentProjectId);
      const models = onlyCurrentVersions(allVersions);
      currentModels = models;
      allModelVersions = allVersions;
      for (const id of Array.from(viewer.loadedModels.keys())) {
        if (!models.some((m) => m.id === id)) await viewer.disposeModel(id);
      }
      if (modelCountBadge) modelCountBadge.textContent = String(models.length);

      renderModelsList(models);

      // Load ready models with pipelined prefetching and Performance API marks
      const v = viewer;
      if (!v) return;
      const readyModels = models.filter((m) => m.status === "ready");
      if (readyModels.length > 0) {
        v.showModelPlaceholders(readyModels);
        // Q3: when the massing is remembered from the last visit, frame the whole site at once (before any model loads)
        if (v.loadedModels.size === 0 && v.massingPreviewCount() > 0) {
          await v.fitAll();
          (window as any).__mtMassingPreview = { count: v.massingPreviewCount(), ms: Math.round(performance.now()) };
        }
      }

      const camPos = v.world.camera.three.position;
      const sortedReady = [...readyModels].sort((a, b) => {
        const distA = Math.hypot(a.place_x - camPos.x, a.place_z - camPos.z);
        const distB = Math.hypot(b.place_x - camPos.x, b.place_z - camPos.z);
        return distA - distB;
      });

      const unloadedModels = sortedReady.filter((m) => !v.loadedModels.has(m.id) && !activeLoadingModelIds.has(m.id));

      if (unloadedModels.length > 0 && !loadCancelRequested) {
        // Pipeline: Start concurrent prefetching of .frag files
        const bufferPromises = new Map<number, Promise<{ buffer: ArrayBuffer; fetchDurationMs: number }>>();
        for (const m of unloadedModels) {
          const fetchPromise = (async () => {
            const startMark = `fetch_start_${m.id}`;
            const endMark = `fetch_end_${m.id}`;
            const measureName = `fetch_${m.id}`;
            try { performance.mark(startMark); } catch (_) {}
            const t0 = performance.now();
            const buf = await fetchModelFrag(m.id, m.sha256 || undefined);
            const fetchDurationMs = +(performance.now() - t0).toFixed(2);
            try {
              performance.mark(endMark);
              performance.measure(measureName, startMark, endMark);
            } catch (_) {}
            return { buffer: buf, fetchDurationMs };
          })();
          bufferPromises.set(m.id, fetchPromise);
        }

        const wallClockStart = performance.now();
        const profileEntries: ModelLoadProfileEntry[] = [];
        const gen = loadGeneration;
        const stopLoading = () => loadCancelRequested || gen !== loadGeneration;
        startLoadProgress(unloadedModels.length);
        const loadFailed = (m: ModelRecord, err: unknown) => {
          const msg = err instanceof Error ? err.message : String(err);
          loadProgress.failed.push(`${m.filename}: ${msg}`);
          loadProgress.done++;
          renderLoadProgress();
          showStatusPill(`Could not load ${m.filename}: ${msg}`, 5000);
          activeLoadingModelIds.delete(m.id);
        };

        // 1. Load the nearest model first for immediate visual feedback
        const m0 = unloadedModels[0];
        activeLoadingModelIds.add(m0.id);
        showStatusPill(`Loading model 1/${unloadedModels.length}: ${m0.filename}...`, 0);
        const modelT0 = performance.now();

        let m0Loaded = false;
        try {
        const { buffer: buf0, fetchDurationMs: fetch0 } = await bufferPromises.get(m0.id)!;
        loadProgress.bytes += buf0.byteLength;
        try {
          performance.mark(`tree_start_${m0.id}`);
          performance.mark(`tree_end_${m0.id}`);
          performance.measure(`tree_${m0.id}`, `tree_start_${m0.id}`, `tree_end_${m0.id}`);
        } catch (_) {}

        try { performance.mark(`frag_load_start_${m0.id}`); } catch (_) {}
        const tFrag0 = performance.now();
        const info0 = await v.loadModel(m0, buf0, { skipSceneUpdate: false });
        try {
          performance.mark(`frag_load_end_${m0.id}`);
          performance.measure(`frag_load_${m0.id}`, `frag_load_start_${m0.id}`, `frag_load_end_${m0.id}`);
        } catch (_) {}
        const fragLoad0 = +(performance.now() - tFrag0).toFixed(2);

        try {
          performance.mark(`placement_start_${m0.id}`);
          performance.mark(`placement_end_${m0.id}`);
          performance.measure(`placement_${m0.id}`, `placement_start_${m0.id}`, `placement_end_${m0.id}`);
        } catch (_) {}

        try {
          performance.mark(`space_map_start_${m0.id}`);
          performance.mark(`space_map_end_${m0.id}`);
          performance.measure(`space_map_${m0.id}`, `space_map_start_${m0.id}`, `space_map_end_${m0.id}`);
        } catch (_) {}

        try { performance.mark(`first_render_start_${m0.id}`); } catch (_) {}
        const tRender0 = performance.now();
        await v.updateFragmentsScene();
        try {
          performance.mark(`first_render_end_${m0.id}`);
          performance.measure(`first_render_${m0.id}`, `first_render_start_${m0.id}`, `first_render_end_${m0.id}`);
        } catch (_) {}
        const firstRender0 = +(performance.now() - tRender0).toFixed(2);

        updateModelLoadTimeBadge(m0.id, info0.loadTimeMs);
        profileEntries.push({
          modelId: m0.id,
          filename: m0.filename,
          fetchMs: fetch0,
          fragLoadMs: fragLoad0,
          treeApiMs: 0,
          spaceMappingMs: 0,
          placementMs: info0.placementTimeMs ?? 1,
          firstRenderMs: firstRender0,
          totalModelMs: +(performance.now() - modelT0).toFixed(2),
        });
        activeLoadingModelIds.delete(m0.id);
        m0Loaded = true;
        } catch (err) {
          loadFailed(m0, err);
        }
        if (m0Loaded) {
          loadProgress.done++;
          renderLoadProgress();
        }

        // 2. Load remaining models in concurrent worker pool (concurrency = 4)
        if (unloadedModels.length > 1 && !stopLoading()) {
          const remainingModels = unloadedModels.slice(1);
          const CONCURRENCY = 4;
          let completedCount = 1;

          const loadSingleModel = async (m: ModelRecord) => {
            if (stopLoading()) return;
            activeLoadingModelIds.add(m.id);
            const tStart = performance.now();
            try {
            const { buffer, fetchDurationMs } = await bufferPromises.get(m.id)!;
            if (stopLoading()) {
              activeLoadingModelIds.delete(m.id);
              return;
            }
            loadProgress.bytes += buffer.byteLength;

            try {
              performance.mark(`tree_start_${m.id}`);
              performance.mark(`tree_end_${m.id}`);
              performance.measure(`tree_${m.id}`, `tree_start_${m.id}`, `tree_end_${m.id}`);
            } catch (_) {}

            try { performance.mark(`frag_load_start_${m.id}`); } catch (_) {}
            const tFrag = performance.now();
            const info = await v.loadModel(m, buffer, { skipSceneUpdate: true });
            try {
              performance.mark(`frag_load_end_${m.id}`);
              performance.measure(`frag_load_${m.id}`, `frag_load_start_${m.id}`, `frag_load_end_${m.id}`);
            } catch (_) {}
            const fragLoadMs = +(performance.now() - tFrag).toFixed(2);

            try {
              performance.mark(`placement_start_${m.id}`);
              performance.mark(`placement_end_${m.id}`);
              performance.measure(`placement_${m.id}`, `placement_start_${m.id}`, `placement_end_${m.id}`);
            } catch (_) {}

            try {
              performance.mark(`space_map_start_${m.id}`);
              performance.mark(`space_map_end_${m.id}`);
              performance.measure(`space_map_${m.id}`, `space_map_start_${m.id}`, `space_map_end_${m.id}`);
            } catch (_) {}

            try {
              performance.mark(`first_render_start_${m.id}`);
              performance.mark(`first_render_end_${m.id}`);
              performance.measure(`first_render_${m.id}`, `first_render_start_${m.id}`, `first_render_end_${m.id}`);
            } catch (_) {}

            completedCount++;
            showStatusPill(`Loading model ${completedCount}/${unloadedModels.length}: ${m.filename}...`, 0);
            updateModelLoadTimeBadge(m.id, info.loadTimeMs);

            // Populate space local IDs and style spaces concurrently as each model loads
            getModelSpaces(m.id).then((spaceGuids) => {
              if (spaceGuids && spaceGuids.length > 0) {
                v.styleSpaces(m.id, spaceGuids).catch(() => {});
              }
            }).catch(() => {});

            profileEntries.push({
              modelId: m.id,
              filename: m.filename,
              fetchMs: fetchDurationMs,
              fragLoadMs,
              treeApiMs: 0,
              spaceMappingMs: 0,
              placementMs: info.placementTimeMs ?? 1,
              firstRenderMs: 0,
              totalModelMs: +(performance.now() - tStart).toFixed(2),
            });
            activeLoadingModelIds.delete(m.id);
            loadProgress.done++;
            renderLoadProgress();
            } catch (err) {
              loadFailed(m, err);
            }
          };

          const queue = [...remainingModels];
          const workers = Array.from({ length: CONCURRENCY }, async () => {
            while (queue.length > 0 && !stopLoading()) {
              const next = queue.shift();
              if (next) {
                await loadSingleModel(next);
              }
            }
          });
          await Promise.all(workers);
        }

        // Final scene sync and framing
        const cancelled = loadCancelRequested && gen === loadGeneration;
        if (gen !== loadGeneration) return; // a different project was selected meanwhile
        await viewer.updateFragmentsScene();
        await viewer.fitAll();
        finishLoadProgress(cancelled);
        if (cancelled) {
          showStatusPill(`Loading cancelled: ${loadProgress.done} of ${loadProgress.total} models loaded`, 4000);
        } else if (loadProgress.failed.length) {
          showStatusPill(`${loadProgress.failed.length} model(s) could not be loaded – see the progress bar`, 5000);
        } else {
          showStatusPill("All masterplan models ready", 2000);
        }

        const wallClockTotalMs = +(performance.now() - wallClockStart).toFixed(2);
        const isWarm = profileEntries.length > 0 && profileEntries.every((e) => e.fetchMs < 50);
        const currentLoadProfile: MasterplanLoadProfile = {
          timestamp: new Date().toISOString(),
          isWarm,
          totalModels: profileEntries.length,
          wallClockTotalMs,
          totalFetchMs: +profileEntries.reduce((acc, e) => acc + e.fetchMs, 0).toFixed(2),
          totalFragLoadMs: +profileEntries.reduce((acc, e) => acc + e.fragLoadMs, 0).toFixed(2),
          totalTreeApiMs: 0,
          totalSpaceMappingMs: 0,
          totalPlacementMs: +profileEntries.reduce((acc, e) => acc + e.placementMs, 0).toFixed(2),
          totalFirstRenderMs: +profileEntries.reduce((acc, e) => acc + e.firstRenderMs, 0).toFixed(2),
          models: profileEntries,
        };
        viewer.lastLoadProfile = currentLoadProfile;
      }

      if (readyModels.length > 0) {
        await loadProjectProperties(currentProjectId);
      }

      // Check for viewpoint parameter in URL
      const urlParams = new URLSearchParams(window.location.search);
      const urlVp = urlParams.get("viewpoint");
      if (urlVp) {
        try {
          const vp = await getViewpoint(Number(urlVp));
          await viewer.applyViewpointData(vp);
          showStatusPill(`Restored viewpoint: ${vp.name}`, 3000);
        } catch (err) {
          console.warn("[Viewpoint] Failed to restore URL viewpoint:", err);
        }
      }

      // Poll pending models in background (strictly once per model ID)
      const pendingModels = models.filter((m) => m.status !== "ready" && m.status !== "failed");
      for (const pending of pendingModels) {
        if (activePollingModelIds.has(pending.id)) continue;
        activePollingModelIds.add(pending.id);

        pollModelUntilReady(pending.id, (updated) => {
          console.log(`[POLL] Model ${updated.id} (${updated.filename}): ${updated.status}`);
          const badge = document.querySelector(`#model-card-${updated.id} .badge-loading`);
          if (badge) badge.textContent = updated.status.toUpperCase();
        })
          .then(async (readyModel) => {
            showStatusPill(`Model ready: ${readyModel.filename}. Loading 3D...`, 2000);
            activePollingModelIds.delete(pending.id);
            await refreshModels();
          })
          .catch((err) => {
            console.error(`Model ${pending.id} failed:`, err);
            activePollingModelIds.delete(pending.id);
            refreshModels();
          });
      }
    } while (refreshQueued);
  } finally {
    isRefreshing = false;
  }
}

function updateModelLoadTimeBadge(modelId: number, ms: number) {
  const badge = document.getElementById(`load-time-badge-${modelId}`);
  if (badge) {
    badge.textContent = `${ms} ms`;
    badge.style.display = "inline-block";
  }
}

/**
 * Search result chosen: models fly into view; storeys are isolated; spaces isolate their storey, fly to the space
 * and select it (which loads the information panel).
 */
async function focusSearchResult(item: SearchResultItem): Promise<void> {
  if (!viewer) return;
  const v = viewer;
  if (!v.loadedModels.has(item.model_id)) {
    showStatusPill(`${item.model_name || "This model"} is not loaded yet – wait for loading to finish`, 4000);
    return;
  }
  const card = currentModels.find((m) => m.id === item.model_id);
  if (card && modelCardState.get(card.id)?.hidden) {
    modelCardState.set(card.id, { ...(modelCardState.get(card.id) || {}), hidden: false });
    const cb = document.getElementById(`vis-model-${card.id}`) as HTMLInputElement | null;
    if (cb) cb.checked = true;
    v.setModelVisibility(card.id, true);
  }
  try {
    if (item.kind === "model") {
      await v.flyToModel(item.model_id);
      if (card) {
        setModelCardExpanded(card, true);
        document.getElementById(`model-card-${card.id}`)?.scrollIntoView({ block: "nearest" });
      }
      showStatusPill(`Model: ${item.model_name}`, 2500);
      return;
    }
    if (item.kind === "storey" && item.global_id) {
      await v.isolateStorey(item.model_id, item.global_id);
      await v.setTopView();
      showStatusPill(`Storey ${item.name} isolated (${item.context})`, 3000);
      return;
    }
    if (item.kind === "space" && item.global_id) {
      // Select first so the information panel loads immediately; isolating a storey of a large model takes longer
      const selecting = v.selectElement(item.model_id, item.global_id);
      if (item.storey_global_id) await v.isolateStorey(item.model_id, item.storey_global_id);
      await v.flyToElement(item.model_id, item.global_id);
      await selecting;
      showStatusPill(`Space ${item.name}${item.long_name ? " (" + item.long_name + ")" : ""} · ${item.context}`, 3500);
    }
  } catch (err: any) {
    showStatusPill(`Could not show the search result: ${err?.message || err}`, 5000);
  }
}

/** Models above this count are shown as a compact, collapsed list. */
const COMPACT_MODEL_LIST_THRESHOLD = 5;
/** Every version of every model; currentModels holds the ones on screen. */
let allModelVersions: ModelRecord[] = [];
const shownOldVersions = new Set<number>();

const familyOf = (m: ModelRecord): number => m.parent_model_id || m.id;

/** One version per model: the newest that is ready. A newer one that is still being prepared, or that failed, is listed beside it. */
function onlyCurrentVersions(all: ModelRecord[]): ModelRecord[] {
  const newestReady = new Map<number, number>();
  for (const m of all) {
    if (m.status === "ready") newestReady.set(familyOf(m), Math.max(newestReady.get(familyOf(m)) ?? 0, m.version || 1));
  }
  return all.filter((m) => shownOldVersions.has(m.id) || (m.version || 1) >= (newestReady.get(familyOf(m)) ?? 0));
}

const LAST_PROJECT = "mt-last-project";
function rememberProject(id: number): void {
  try { localStorage.setItem(LAST_PROJECT, String(id)); } catch { /* private window */ }
}
function lastProjectId(): number | null {
  try { return Number(localStorage.getItem(LAST_PROJECT)) || null; } catch { return null; }
}

/** Per-model UI state that must survive re-renders (expanded card, hidden model). */
const modelCardState = new Map<number, { expanded?: boolean; hidden?: boolean }>();
let lastModelsSignature = "";

function modelsSignature(models: ModelRecord[]): string {
  return (
    models
      .map((m) =>
        [m.id, m.status, m.georef_source, m.place_x, m.place_y, m.place_z, m.place_rot_deg, m.filename, m.warning_text ?? "", (m as any).error_text ?? "", m.version, shownOldVersions.has(m.id)].join("|"),
      )
      .join(";") + `#${allModelVersions.length}#${currentUserRole}#${currentProjectId}`
  );
}

function isModelCardExpanded(m: ModelRecord, total: number): boolean {
  const st = modelCardState.get(m.id);
  return st?.expanded ?? total <= COMPACT_MODEL_LIST_THRESHOLD;
}

function setModelCardExpanded(m: ModelRecord, expanded: boolean): void {
  modelCardState.set(m.id, { ...(modelCardState.get(m.id) || {}), expanded });
  const body = document.getElementById(`model-body-${m.id}`);
  const btn = document.getElementById(`expand-model-${m.id}`);
  if (body) body.style.display = expanded ? "block" : "none";
  if (btn) {
    btn.textContent = expanded ? "▾" : "▸";
    btn.setAttribute("aria-expanded", String(expanded));
  }
  if (expanded) loadAndRenderTree(m);
}

/** "Show only this model": hide every other model of the project and frame it (Show All restores). */
function showOnlyModel(modelId: number): void {
  for (const m of currentModels) {
    const visible = m.id === modelId;
    modelCardState.set(m.id, { ...(modelCardState.get(m.id) || {}), hidden: !visible });
    const cb = document.getElementById(`vis-model-${m.id}`) as HTMLInputElement | null;
    if (cb) cb.checked = visible;
    viewer?.setModelVisibility(m.id, visible);
  }
  const m = currentModels.find((x) => x.id === modelId);
  showStatusPill(`Showing only ${m?.filename ?? "model " + modelId}`, 2000);
  void viewer?.fitAll();
}

async function askDeleteModel(m: ModelRecord): Promise<void> {
  if (!window.confirm(t("projects.deleteModelAsk", { name: m.filename }))) return;
  try {
    await deleteModel(m.id);
    shownOldVersions.delete(m.id);
    await refreshModels();
    showStatusPill(t("projects.modelDeleted", { name: m.filename }), 4000);
  } catch (err: any) {
    showStatusPill(err.message, 6000);
  }
}

/** Project menu: another name, or away for good. Deleting asks for the project's name, as it cannot be undone. */
function setupProjectTools(): void {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("rename-project-btn")) return;
  const add = (id: string, key: string, run: () => Promise<void>) => {
    const b = document.createElement("button");
    b.id = id;
    b.type = "button";
    b.className = "app-btn menu-item";
    b.setAttribute("role", "menuitem");
    b.dataset.i18n = key;
    b.textContent = t(key);
    b.addEventListener("click", () => void run().catch((err: any) => showStatusPill(err.message, 6000)));
    menu.appendChild(b);
  };
  const current = () => currentProjects.find((p) => p.id === currentProjectId);
  add("rename-project-btn", "projects.rename", async () => {
    const p = current();
    const name = p && window.prompt(t("projects.renameAsk"), p.name)?.trim();
    if (!p || !name || name === p.name) return;
    await renameProject(p.id, name);
    await loadProjects(p.id);
    showStatusPill(t("projects.renamed", { name }), 3000);
  });
  add("delete-project-btn", "projects.delete", async () => {
    const p = current();
    if (!p) return;
    const typed = window.prompt(t("projects.deleteAsk", { name: p.name }));
    if (typed === null) return;
    if (typed.trim() !== p.name.trim()) { showStatusPill(t("projects.deleteNameWrong"), 5000); return; }
    await deleteProject(p.id);
    await viewer?.disposeAllModels();
    currentProjectId = null;
    currentModels = [];
    await loadProjects();
    showStatusPill(t("projects.deleted", { name: p.name }), 4000);
  });
  showProjectTools();
}

/** Phone: the model list and the information panel open from the bottom, one at a time. */
function setupPhonePanels(): void {
  const all: Array<[string, string]> = [["phone-models-btn", "show-models"], ["phone-info-btn", "show-info"]];
  for (const [id, cls] of all) {
    document.getElementById(id)?.addEventListener("click", () => {
      const open = !document.body.classList.contains(cls);
      for (const [otherId, otherCls] of all) {
        const on = open && otherCls === cls;
        document.body.classList.toggle(otherCls, on);
        document.getElementById(otherId)?.setAttribute("aria-expanded", String(on));
      }
    });
  }
}

function showProjectTools(): void {
  const r = isAuthEnabled ? currentUserRole : "admin";
  const show = (id: string, yes: boolean) => { const b = document.getElementById(id); if (b) b.style.display = yes ? "" : "none"; };
  show("rename-project-btn", r === "admin" || r === "editor");
  show("delete-project-btn", r === "admin");
}

async function promptMoveModelToOwnProject(m: ModelRecord): Promise<void> {
  const defaultName = m.filename ? m.filename.replace(/\.ifc$/i, "") : m.name || "Moved site";
  const name = window.prompt("Name of the new project for this site's models:", defaultName);
  if (!name || !name.trim()) return;
  try {
    showStatusPill("Moving site models into their own project…", 3000);
    const res = await moveModelToOwnProject(m.id, name.trim());
    await loadProjects(res.project_id);
    showStatusPill(`Moved site to project "${res.name}"`, 3000);
  } catch (err: any) {
    alert("Failed to move model to own project: " + (err?.message || String(err)));
  }
}

function renderModelsList(models: ModelRecord[]) {
  if (!modelsList) return;

  if (models.length === 0) {
    lastModelsSignature = "";
    const demoBtn = reaAccountUrl
      ? `<button type="button" class="app-btn" id="empty-models-demo-btn" data-i18n="projects.openDemo">${t("projects.openDemo")}</button>`
      : "";
    modelsList.innerHTML = `
      <div class="empty-state empty-state-card" id="models-empty-state">
        <div class="empty-title" data-i18n="projects.noModelsTitle">${t("projects.noModelsTitle")}</div>
        <div data-i18n="projects.noModelsBody">${t("projects.noModelsBody")}</div>
        <div class="empty-state-actions">
          <button type="button" class="app-btn app-btn-primary" id="empty-models-upload-btn" data-i18n="projects.uploadIfc">${t("projects.uploadIfc")}</button>
          ${demoBtn}
        </div>
      </div>
    `;
    document.getElementById("empty-models-upload-btn")?.addEventListener("click", () => fileInput?.click());
    document.getElementById("empty-models-demo-btn")?.addEventListener("click", async () => {
      await onboardingController?.openDemoProject(true);
    });
    const vc = document.getElementById("viewer-container");
    if (vc) {
      let vo = document.getElementById("viewer-empty-state");
      if (!vo) {
        vo = document.createElement("div");
        vo.id = "viewer-empty-state";
        vc.appendChild(vo);
      }
      const mDemoBtn = reaAccountUrl
        ? `<button type="button" class="app-btn" id="viewer-empty-demo-btn" data-i18n="projects.openDemo">${t("projects.openDemo")}</button>`
        : "";
      vo.innerHTML = `
        <div class="empty-state-card">
          <div class="empty-title" data-i18n="projects.noModelsTitle">${t("projects.noModelsTitle")}</div>
          <div data-i18n="projects.noModelsBody">${t("projects.noModelsBody")}</div>
          <div class="empty-state-actions">
            <button type="button" class="app-btn app-btn-primary" id="viewer-empty-upload-btn" data-i18n="projects.uploadIfc">${t("projects.uploadIfc")}</button>
            ${mDemoBtn}
          </div>
        </div>
      `;
      document.getElementById("viewer-empty-upload-btn")?.addEventListener("click", () => fileInput?.click());
      document.getElementById("viewer-empty-demo-btn")?.addEventListener("click", async () => {
        await onboardingController?.openDemoProject(true);
      });
    }
    return;
  }
  document.getElementById("viewer-empty-state")?.remove();

  // Periodic refreshes must not rebuild unchanged cards: rebuilding wiped values the user was typing
  // (e.g. a placement being entered) and reset visibility checkboxes.
  const signature = modelsSignature(models);
  if (signature === lastModelsSignature && modelsList.querySelector(".model-card")) {
    for (const m of models) {
      const badge = document.getElementById(`load-time-badge-${m.id}`);
      const t = viewer?.loadTimings[m.id];
      if (badge && t) {
        badge.textContent = `${t} ms`;
        badge.style.display = "inline-block";
      }
    }
    return;
  }
  lastModelsSignature = signature;

  // Keep anything the user is editing when the list does have to be rebuilt
  const preservedInputs = new Map<string, string>();
  modelsList.querySelectorAll<HTMLInputElement>('input[id^="place-"]').forEach((inp) => {
    if (inp.value !== inp.defaultValue || document.activeElement === inp) preservedInputs.set(inp.id, inp.value);
  });
  const focusedId = (document.activeElement as HTMLElement | null)?.id || "";

  modelsList.innerHTML = "";
  const compact = models.length > COMPACT_MODEL_LIST_THRESHOLD;
  modelsList.classList.toggle("models-list-compact", compact);
  if (compact) {
    const ready = models.filter((m) => m.status === "ready").length;
    const failed = models.filter((m) => m.status === "failed").length;
    const summary = document.createElement("div");
    summary.className = "models-summary";
    summary.id = "models-summary";
    summary.innerHTML = `${models.length} models · ${ready} ready${failed ? ` · <span class="text-error">${failed} failed</span>` : ""}
      <button id="expand-all-models-btn" class="link-btn" title="Expand every model card">Expand all</button>
      <button id="collapse-all-models-btn" class="link-btn" title="Collapse every model card">Collapse all</button>`;
    modelsList.appendChild(summary);
    summary.querySelector("#expand-all-models-btn")?.addEventListener("click", () => models.forEach((x) => setModelCardExpanded(x, true)));
    summary.querySelector("#collapse-all-models-btn")?.addEventListener("click", () => models.forEach((x) => setModelCardExpanded(x, false)));
  }

  const distOf = (m: ModelRecord) => (m.georef_source !== "none" ? Math.hypot(m.place_x || 0, m.place_y || 0) : 0);
  const farModels = models.filter((m) => distOf(m) > 5000);
  const nearModels = models.filter((m) => distOf(m) <= 5000);
  if (farModels.length > 0 && nearModels.length > 0) {
    const maxKm = (Math.max(...farModels.map(distOf)) / 1000).toFixed(1);
    const banner = document.createElement("div");
    banner.id = "far-origin-banner";
    banner.style.cssText = "margin:4px 0 8px;padding:8px 10px;border-radius:6px;background:rgba(245,158,11,0.12);border:1px solid rgba(245,158,11,0.45);font-size:11px;color:#fde68a;display:flex;flex-direction:column;gap:6px;";
    const canMove = currentUserRole !== "viewer";
    banner.innerHTML = `
      <div><strong>⚠️ Distant shared coordinates (${maxKm} km from project origin):</strong> ${farModels.length} model${farModels.length === 1 ? " is" : "s are"} far from the other models in this project.</div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">
        <button type="button" id="frame-far-models-btn" class="app-btn" style="padding:2px 8px;font-size:11px;">🎯 Frame distant site (${farModels.length})</button>
        ${canMove ? `<button type="button" id="move-far-models-btn" class="app-btn app-btn-primary" style="padding:2px 8px;font-size:11px;" title="Move the distant site models into a dedicated project anchored at their shared coordinates">⇢ Own project</button>` : ""}
      </div>`;
    modelsList.appendChild(banner);
    banner.querySelector("#frame-far-models-btn")?.addEventListener("click", () => {
      const farIds = new Set(farModels.map((x) => x.id));
      for (const x of currentModels) {
        const vis = farIds.has(x.id);
        modelCardState.set(x.id, { ...(modelCardState.get(x.id) || {}), hidden: !vis });
        const cb = document.getElementById(`vis-model-${x.id}`) as HTMLInputElement | null;
        if (cb) cb.checked = vis;
        viewer?.setModelVisibility(x.id, vis);
      }
      void viewer?.fitAll();
      showStatusPill(`Framing ${farModels.length} model(s) at distant site`, 2500);
    });
    banner.querySelector("#move-far-models-btn")?.addEventListener("click", () => {
      void promptMoveModelToOwnProject(farModels[0]);
    });
  }

  // Group by discipline (from the file name, e.g. "-AR-" = Architecture) when the project has more than one
  const DISC_ORDER = ["Architecture", "Interiors", "Facade", "Structure", "MEP (combined)", "Mechanical", "Electrical", "Plumbing & drainage",
    "Fire protection", "ICT & security", "Lighting", "Vertical transport", "Landscape", "Civil & infrastructure", "Specialist", "Federated", "Other"];
  const discOf = (m: ModelRecord) => (m as any).discipline || "Other";
  const groupByDiscipline = new Set(models.map(discOf)).size > 1;
  const ordered = groupByDiscipline
    ? models.map((m, i) => ({ m, i })).sort((a, b) => (DISC_ORDER.indexOf(discOf(a.m)) - DISC_ORDER.indexOf(discOf(b.m))) || a.i - b.i).map((x) => x.m)
    : models;
  let lastDisc = "";

  for (const m of ordered) {
    if (groupByDiscipline && discOf(m) !== lastDisc) {
      lastDisc = discOf(m);
      const mine = ordered.filter((x) => discOf(x) === lastDisc);
      const head = document.createElement("div");
      head.className = "model-disc-header";
      head.dataset.discipline = lastDisc;
      head.style.cssText = "display:flex;align-items:center;gap:8px;padding:8px 4px 4px;font-size:11px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:#93c5fd";
      const allHidden = mine.every((x) => !!modelCardState.get(x.id)?.hidden);
      head.innerHTML = `<input type="checkbox" ${allHidden ? "" : "checked"} class="model-disc-vis" title="Show / hide every ${escapeHtml(lastDisc)} model" aria-label="Show ${escapeHtml(lastDisc)} models" style="cursor:pointer">
        <span>${escapeHtml(lastDisc)}</span><span style="color:#64748b;font-weight:400">${mine.length}</span>`;
      head.querySelector<HTMLInputElement>(".model-disc-vis")!.addEventListener("change", (ev) => {
        const want = (ev.target as HTMLInputElement).checked;
        for (const x of mine) {
          const box = document.getElementById(`vis-model-${x.id}`) as HTMLInputElement | null;
          if (box && box.checked !== want) box.click();
        }
      });
      modelsList.appendChild(head);
    }
    const card = document.createElement("div");
    card.className = "model-card";
    card.id = `model-card-${m.id}`;
    const expanded = isModelCardExpanded(m, models.length);
    const hidden = !!modelCardState.get(m.id)?.hidden;

    let statusBadge = "";
    if (m.status === "ready") {
      statusBadge = `<span class="badge badge-ready">READY</span>`;
    } else if (m.status === "failed") {
      statusBadge = `<span class="badge badge-failed" title="${escapeHtml(m.error_text || "Failed")}">FAILED</span>`;
    } else {
      statusBadge = `<span class="badge badge-loading">${m.status.toUpperCase()}</span>`;
    }

    let georefBadge = "";
    if (m.georef_source === "none") {
      georefBadge = `<span class="badge badge-unplaced">UNPLACED</span>`;
    } else if (m.georef_source === "manual") {
      georefBadge = `<span class="badge badge-manual">MANUAL</span>`;
    } else if (m.georef_source === "ifc") {
      georefBadge = `<span class="badge badge-ifc">IFC</span>`;
    } else if (m.georef_source === "site_placement") {
      georefBadge = `<span class="badge badge-site">SHARED</span>`;
    }

    let warningBadge = "";
    if (m.warning_text || m.georef_source === "none") {
      const tooltip = m.warning_text || "No IfcMapConversion found; model placed 30 m east of masterplan.";
      warningBadge = `
        <span class="badge badge-warning warning-badge no-georef-badge" title="${escapeHtml(tooltip)}" style="cursor: help;">
          ⚠️ No georeferencing
        </span>
      `;
    }

    const loadTime = viewer?.loadTimings[m.id];
    const loadTimeBadge = `<span id="load-time-badge-${m.id}" class="badge" style="background:#0f172a;color:#94a3b8;display:${loadTime ? "inline-block" : "none"};">${loadTime ? loadTime + " ms" : ""}</span>`;

    const isViewer = currentUserRole === "viewer";
    const placementFormStyle = isViewer ? "display: none;" : "display: flex;";

    const distFromOriginM = distOf(m);
    const isFarFromOrigin = distFromOriginM > 5000;
    const farOriginBadge = isFarFromOrigin
      ? `<span class="badge badge-warning far-origin-badge" title="${escapeHtml(`Model is ${(distFromOriginM / 1000).toFixed(1)} km from this project's origin (${Math.round(m.place_x)} m E, ${Math.round(m.place_y)} m N).`)}" style="cursor: help;">⚠️ ${(distFromOriginM / 1000).toFixed(1)} km</span>`
      : "";
    const ownProjectBtn = isFarFromOrigin && !isViewer
      ? `<button type="button" class="only-model-btn own-project-model-btn" id="own-project-model-${m.id}" title="Move this site's models into their own project anchored at their shared coordinates">⇢ Own</button>`
      : "";

    const older = allModelVersions.filter((x) => familyOf(x) === familyOf(m) && (x.version || 1) < (m.version || 1) && x.status === "ready");
    const versionTools = `
      <div class="model-version-row" style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;padding:6px 12px;font-size:11px;color:#94a3b8;">
        ${(m.version || 1) > 1 || older.length ? `<span>${t("projects.version", { n: m.version || 1 })}</span>` : ""}
        ${older.map((x) => `<button type="button" class="only-model-btn old-version-btn" data-old="${x.id}" aria-pressed="${shownOldVersions.has(x.id)}">${t(shownOldVersions.has(x.id) ? "projects.hideVersion" : "projects.showVersion", { n: x.version || 1 })}</button>`).join("")}
        ${!isAuthEnabled || currentUserRole === "admin" ? `<button type="button" class="only-model-btn delete-model-btn" id="delete-model-${m.id}" style="margin-inline-start:auto;color:#fca5a5;">${t("projects.deleteModel")}</button>` : ""}
      </div>`;
    const failedNote = m.status === "failed" ? `<div class="model-failed-note" role="alert" style="padding:6px 12px;font-size:11.5px;color:#fecaca;">${escapeHtml(m.error_text || "This file could not be read.")}</div>` : "";

    card.innerHTML = `
      <div class="model-card-header">
        <button type="button" class="expand-model-btn" id="expand-model-${m.id}" aria-expanded="${expanded}" title="Show / hide placement and storeys">${expanded ? "▾" : "▸"}</button>
        <input type="checkbox" ${hidden ? "" : "checked"} id="vis-model-${m.id}" class="model-vis-checkbox" style="cursor: pointer;" title="Show / hide this model" />
        <span class="model-name" title="${escapeHtml(m.filename)}">${escapeHtml(m.filename)}</span>
        <div class="model-badges">
          ${infoStatusChip((m as any).info_status, (m as any).info_revision, { id: `info-status-${m.id}`, clickable: !isViewer })}
          <span class="georef-badge-container-${m.id}">${georefBadge}</span>
          ${warningBadge}
          ${farOriginBadge}
          ${statusBadge}
          ${loadTimeBadge}
          <button type="button" class="only-model-btn" id="only-model-${m.id}" title="Show only this model (Show All restores)">Only</button>
          ${ownProjectBtn}
        </div>
      </div>
      ${failedNote}
      <div class="model-card-body" id="model-body-${m.id}" style="display: ${expanded ? "block" : "none"};">
      <div class="model-placement-form" id="placement-form-${m.id}" style="padding: 6px 12px; background: #0f172a; border-bottom: 1px solid #1e293b; font-size: 11px; ${placementFormStyle} flex-direction: column; gap: 4px;">
        <div style="display: flex; justify-content: space-between; align-items: center; color: #94a3b8;">
          <span>Placement (E, N, Rot°):</span>
        </div>
        <div style="display: flex; gap: 4px; align-items: center;">
          <input type="number" id="place-x-${m.id}" value="${m.place_x}" style="width: 55px; background: #1e293b; color: #f8fafc; border: 1px solid #334155; padding: 2px 4px; border-radius: 4px; font-size: 11px;" title="Easting offset (m)" placeholder="E (m)" />
          <input type="number" id="place-y-${m.id}" value="${m.place_y}" style="width: 55px; background: #1e293b; color: #f8fafc; border: 1px solid #334155; padding: 2px 4px; border-radius: 4px; font-size: 11px;" title="Northing offset (m)" placeholder="N (m)" />
          <input type="number" id="place-rot-${m.id}" value="${m.place_rot_deg}" style="width: 45px; background: #1e293b; color: #f8fafc; border: 1px solid #334155; padding: 2px 4px; border-radius: 4px; font-size: 11px;" title="Rotation (degrees)" placeholder="Rot°" />
          <button class="app-btn placement-set-btn" id="set-placement-btn-${m.id}" style="padding: 2px 8px; font-size: 10px;">Set</button>
        </div>
      </div>
      ${versionTools}
      <div class="tree-container" id="tree-container-${m.id}">
        <div style="color: #64748b; font-size: 11px; padding: 4px;">${m.status === "failed" ? "" : "Loading hierarchy..."}</div>
      </div>
      </div>
    `;

    card.querySelectorAll<HTMLButtonElement>(".old-version-btn").forEach((b) => b.addEventListener("click", () => {
      const id = Number(b.dataset.old);
      if (!shownOldVersions.delete(id)) shownOldVersions.add(id);
      void refreshModels();
    }));
    card.querySelector(`#delete-model-${m.id}`)?.addEventListener("click", () => void askDeleteModel(m));

    // Hook model visibility checkbox
    const visCheckbox = card.querySelector(`#vis-model-${m.id}`) as HTMLInputElement;
    visCheckbox?.addEventListener("change", () => {
      modelCardState.set(m.id, { ...(modelCardState.get(m.id) || {}), hidden: !visCheckbox.checked });
      viewer?.setModelVisibility(m.id, visCheckbox.checked);
    });
    card.querySelector(`#expand-model-${m.id}`)?.addEventListener("click", () => {
      setModelCardExpanded(m, !isModelCardExpanded(m, models.length));
    });
    card.querySelector(`#only-model-${m.id}`)?.addEventListener("click", () => showOnlyModel(m.id));
    const bindInfoStatus = () => card.querySelector(`#info-status-${m.id}`)?.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      if (isViewer || !currentProjectId) return;
      const res = await openInfoStatusDialog(currentProjectId, "model", m.id, m.filename, m as any, !isAuthEnabled || currentUserRole === "admin");
      if (!res) return;
      Object.assign(m as any, { info_status: res.info_status, info_revision: res.info_revision });
      const chip = card.querySelector(`#info-status-${m.id}`);
      if (chip) chip.outerHTML = infoStatusChip(res.info_status, res.info_revision, { id: `info-status-${m.id}`, clickable: true });
      bindInfoStatus();
      showStatusPill(`Status ${res.info_status || "cleared"}${res.info_revision ? " · " + res.info_revision : ""}`, 2500);
    });
    bindInfoStatus();
    card.querySelector(`#own-project-model-${m.id}`)?.addEventListener("click", () => {
      void promptMoveModelToOwnProject(m);
    });

    // Double-click card header to fly to model
    card.querySelector(".model-card-header")?.addEventListener("dblclick", () => {
      viewer?.flyToNode(m.id, {
        global_id: String(m.id),
        kind: "building",
        element_count: 0,
        children: [],
      });
    });

    // Hook placement Set button
    const setBtn = card.querySelector(`#set-placement-btn-${m.id}`) as HTMLButtonElement;
    setBtn?.addEventListener("click", async () => {
      const xInput = card.querySelector(`#place-x-${m.id}`) as HTMLInputElement;
      const yInput = card.querySelector(`#place-y-${m.id}`) as HTMLInputElement;
      const rotInput = card.querySelector(`#place-rot-${m.id}`) as HTMLInputElement;

      const placeX = parseFloat(xInput.value) || 0;
      const placeY = parseFloat(yInput.value) || 0;
      const placeRot = parseFloat(rotInput.value) || 0;

      try {
        const updated = await patchModelPlacement(m.id, {
          place_x: placeX,
          place_y: placeY,
          place_rot_deg: placeRot,
        });
        m.place_x = updated.place_x;
        m.place_y = updated.place_y;
        m.place_rot_deg = updated.place_rot_deg;
        m.georef_source = updated.georef_source as any;

        const badgeContainer = card.querySelector(`.georef-badge-container-${m.id}`);
        if (badgeContainer) {
          badgeContainer.innerHTML = `<span class="badge badge-manual">MANUAL</span>`;
        }

        viewer?.moveModel(m.id, updated);
        showStatusPill(`Model ${m.filename} moved to (${placeX}, ${placeY}, ${placeRot}°)`, 2000);
      } catch (err: any) {
        alert("Failed to update placement: " + err.message);
      }
    });

    modelsList.appendChild(card);

    // Load and render the tree only for expanded cards (25 large trees at once slowed the first load)
    if (expanded) loadAndRenderTree(m);
  }

  for (const [id, value] of preservedInputs) {
    const inp = document.getElementById(id) as HTMLInputElement | null;
    if (inp) inp.value = value;
  }
  if (focusedId) (document.getElementById(focusedId) as HTMLElement | null)?.focus();
}

async function loadAndRenderTree(model: ModelRecord) {
  const container = document.getElementById(`tree-container-${model.id}`);
  if (!container) return;

  if (model.status !== "ready") {
    container.innerHTML = `<div style="color: #64748b; font-size: 11px; padding: 4px;">Processing geometry (${model.status})...</div>`;
    return;
  }

  try {
    let tree = modelTrees.get(model.id);
    if (!tree) {
      tree = await getModelTree(model.id);
      modelTrees.set(model.id, tree);
    }

    if (tree.length === 0) {
      container.innerHTML = `<div style="color: #64748b; font-size: 11px; padding: 4px;">No spatial structure found</div>`;
      return;
    }

    container.innerHTML = "";
    const fragment = document.createDocumentFragment();
    for (const root of tree) {
      renderTreeNode(fragment, model.id, root, 0);
    }
    container.appendChild(fragment);
  } catch (_err) {
    container.innerHTML = `<div style="color: #ef4444; font-size: 11px; padding: 4px;">Failed to load tree</div>`;
  }
}

function renderTreeNode(parent: DocumentFragment | HTMLElement, modelId: number, node: TreeNode, depth: number) {
  const row = document.createElement("div");
  row.className = `tree-node tree-node-${node.kind}`;
  row.style.paddingLeft = `${depth * 12 + 6}px`;

  const icon =
    node.kind === "site"
      ? "🏞️"
      : node.kind === "building"
      ? "🏢"
      : node.kind === "storey"
      ? "📐"
      : node.kind === "unassigned"
      ? "📦"
      : "🚪";

  let checkboxHtml = "";
  let actionHtml = "";

  if (node.kind === "storey") {
    checkboxHtml = `<input type="checkbox" checked class="storey-vis-checkbox" style="cursor: pointer;" />`;
    actionHtml = `
      <div class="storey-actions">
        <button class="isolate-btn" title="Hide storeys above this in the building">Isolate</button>
      </div>
    `;
  } else if (node.kind === "building") {
    actionHtml = `
      <div class="building-actions">
        <button class="isolate-building-btn" title="Isolate this building" style="font-size: 10px; padding: 2px 5px; cursor: pointer;">Isolate</button>
      </div>
    `;
  } else if (node.kind === "unassigned") {
    checkboxHtml = `<input type="checkbox" checked class="unassigned-vis-checkbox" style="cursor: pointer;" />`;
  }

  const nameText = node.name || node.kind.toUpperCase();
  const countText = node.element_count > 0 ? `<span style="color:#64748b;font-size:10px;">(${node.element_count})</span>` : "";

  row.innerHTML = `
    ${checkboxHtml}
    <span style="font-size: 12px;">${icon}</span>
    <span style="flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(nameText)}</span>
    ${countText}
    ${actionHtml}
  `;

  // Storey checkbox toggles storey visibility
  if (node.kind === "storey") {
    const cb = row.querySelector(".storey-vis-checkbox") as HTMLInputElement;
    cb?.addEventListener("change", (e) => {
      e.stopPropagation();
      if (node.express_ids) {
        viewer?.setStoreyVisibility(modelId, node.express_ids, cb.checked);
      }
    });

    const isoBtn = row.querySelector(".isolate-btn") as HTMLButtonElement;
    isoBtn?.addEventListener("click", async (e) => {
      e.stopPropagation();
      showStatusPill(`Isolating storey: ${nameText}`, 2000);
      await viewer?.isolateStorey(modelId, node.global_id);
    });
  }

  // Building isolate button
  if (node.kind === "building") {
    const isoBldgBtn = row.querySelector(".isolate-building-btn") as HTMLButtonElement;
    isoBldgBtn?.addEventListener("click", async (e) => {
      e.stopPropagation();
      showStatusPill(`Isolating building: ${nameText}`, 2000);
      await viewer?.isolateBuilding(modelId, node.global_id);
    });
  }

  // Unassigned checkbox toggles unassigned elements visibility
  if (node.kind === "unassigned") {
    const cb = row.querySelector(".unassigned-vis-checkbox") as HTMLInputElement;
    cb?.addEventListener("change", (e) => {
      e.stopPropagation();
      if (node.express_ids) {
        viewer?.setStoreyVisibility(modelId, node.express_ids, cb.checked);
      }
    });
  }

  // Double click tree node to fly camera to it
  row.addEventListener("dblclick", (e) => {
    e.stopPropagation();
    viewer?.flyToNode(modelId, node);
  });

  // Space node click inspects its element
  if (node.kind === "space") {
    row.addEventListener("click", () => {
      handleElementSelected(modelId, node.global_id);
    });
  }

  parent.appendChild(row);

  // Recurse children
  if (node.children && node.children.length > 0) {
    for (const child of node.children) {
      renderTreeNode(parent, modelId, child, depth + 1);
    }
  }
}

async function handleElementSelected(modelId: number, globalId: string) {
  if (!elementPanel) return;

  renderElementPanel(elementPanel, null, { isLoading: true });

  try {
    const element = await getModelElement(modelId, globalId);
    renderElementPanel(elementPanel, element);
    mountTypeTools(elementPanel, () => viewer, () => currentProjectId, modelId, globalId); // select / hide same type
    void mountAccParams(elementPanel, currentProjectId, modelId, globalId); // ☁ NWD parameters linked by GlobalId
  } catch (err: any) {
    console.error("handleElementSelected error:", err);
    const status = err.status;
    renderElementPanel(elementPanel, null, {
      errorMessage: status === 404 ? "Element not found in database (404)" : err.message,
    });
  }
}

async function handleFileUpload(files: FileList) {
  if (!currentProjectId) {
    await loadProjects();
  }
  if (!currentProjectId) {
    alert("Please select or create a project first.");
    return;
  }

  if (uploadStatusArea) uploadStatusArea.style.display = "flex";

  const total = files.length;
  for (let i = 0; i < total; i++) {
    const file = files[i];
    if (uploadStatusText) {
      uploadStatusText.textContent = `Uploading (${i + 1}/${total}): ${file.name}`;
    }
    if (uploadProgressFill) uploadProgressFill.style.width = "0%";

    try {
      await uploadModel(currentProjectId, file, (percent) => {
        if (uploadProgressFill) uploadProgressFill.style.width = `${percent}%`;
        if (uploadStatusText) {
          uploadStatusText.textContent = `Uploading (${percent}%): ${file.name}`;
        }
      });

      showStatusPill(`File uploaded: ${file.name}. Processing in background...`, 2000);
    } catch (err: any) {
      const msg = err?.message || "Upload failed";
      showStatusPill(msg, 6000);
      alert(`Upload failed for ${file.name}: ${msg}`);
    }
  }

  if (uploadStatusArea) uploadStatusArea.style.display = "none";
  await refreshModels();
}

function setupPhase2Handlers() {
  // 1. Buildings Overview
  toggleBuildingsBtn?.addEventListener("click", async () => {
    await openBuildingsModal();
  });
  closeBuildingsBtn?.addEventListener("click", () => {
    if (buildingsModal) buildingsModal.style.display = "none";
  });

  // 2. Section / Clipping Tool
  toggleSectionBtn?.addEventListener("click", async () => {
    if (!sectionModal) return;
    const isVisible = sectionModal.style.display === "flex";
    sectionModal.style.display = isVisible ? "none" : "flex";
    if (!isVisible) {
      await populatePlanViewControls();
    }
  });
  closeSectionBtn?.addEventListener("click", () => {
    if (sectionModal) sectionModal.style.display = "none";
  });

  const sectionRadios = document.querySelectorAll<HTMLInputElement>('input[name="section-plane-mode"]');
  sectionRadios.forEach((r) => {
    r.addEventListener("change", () => {
      const mode = r.value as "horizontal" | "vertical" | "off";
      const offset = Number(sectionOffsetSlider?.value || 0);
      if (sectionOffsetDisplay) sectionOffsetDisplay.textContent = `${offset.toFixed(1)} m`;
      viewer?.setSectionPlane(mode, offset);
    });
  });

  sectionOffsetSlider?.addEventListener("input", () => {
    const checked = document.querySelector('input[name="section-plane-mode"]:checked') as HTMLInputElement;
    const mode = (checked?.value || "off") as "horizontal" | "vertical" | "off";
    const offset = Number(sectionOffsetSlider.value);
    if (sectionOffsetDisplay) sectionOffsetDisplay.textContent = `${offset.toFixed(1)} m`;
    if (mode !== "off") {
      viewer?.setSectionPlane(mode, offset);
    }
  });

  planModelSelect?.addEventListener("change", async () => {
    await updatePlanStoreySelect();
  });

  applyPlanViewBtn?.addEventListener("click", async () => {
    const modelId = Number(planModelSelect?.value);
    const elevation = Number(planStoreySelect?.value);
    if (isNaN(modelId) || isNaN(elevation)) return;
    await viewer?.planViewAtLevel(modelId, elevation);
    if (sectionModal) sectionModal.style.display = "none";
    showStatusPill(`Plan view cut at elevation ${elevation.toFixed(1)} m`, 3000);
  });

  if (applyPlanViewBtn && !document.getElementById("export-section-dxf-btn")) {
    const cadBar = document.createElement("div");
    cadBar.style.cssText = "display:flex;gap:8px;margin-top:10px;padding-top:10px;border-top:1px solid #1e293b;flex-wrap:wrap;";
    cadBar.innerHTML = `
      <button type="button" id="section-ortho-btn" class="app-btn" style="flex:1;" title="Switch camera between 2D Orthographic and 3D Perspective">📐 2D Ortho: OFF</button>
      <button type="button" id="export-section-dxf-btn" class="app-btn app-btn-primary" style="flex:1;" title="Export 2D section cut and visible edges to AutoCAD DXF (.dxf)">📐 Export 2D CAD (.dxf)</button>
    `;
    applyPlanViewBtn.parentElement?.insertAdjacentElement("afterend", cadBar);
    cadBar.querySelector("#section-ortho-btn")?.addEventListener("click", async () => {
      if (!viewer) return;
      const mode = await viewer.toggleCameraProjection();
      const orthoBtn = document.getElementById("toggle-ortho-btn");
      if (orthoBtn) orthoBtn.innerHTML = mode === "Orthographic" ? `📐 2D Ortho: ON <kbd>O</kbd>` : `📐 2D Ortho <kbd>O</kbd>`;
      const secOrthoBtn = document.getElementById("section-ortho-btn");
      if (secOrthoBtn) secOrthoBtn.textContent = mode === "Orthographic" ? "📐 2D Ortho: ON" : "📐 2D Ortho: OFF";
      showStatusPill(`Camera projection: ${mode}`, 2500);
    });
    cadBar.querySelector("#export-section-dxf-btn")?.addEventListener("click", async () => {
      if (!viewer) return;
      try {
        showStatusPill("Generating 2D CAD projection (.dxf)…", 3000);
        const dxf = await viewer.exportSectionDxf();
        const blob = new Blob([dxf], { type: "application/dxf" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `masterplan_${viewer.activeSectionPlane?.enabled ? "section" : "plan"}.dxf`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 2000);
        showStatusPill("Exported 2D CAD drawing (.dxf)", 3000);
      } catch (err: any) {
        alert("Failed to export DXF: " + (err?.message || String(err)));
      }
    });
  }

  if (measureClearBtn && !document.getElementById("measure-snap-btn")) {
    const snapBtn = document.createElement("button");
    snapBtn.type = "button";
    snapBtn.id = "measure-snap-btn";
    snapBtn.className = "app-btn app-btn-primary";
    snapBtn.title = "Snap 3D measurements to exact building vertices and edges (@thatopen/components VertexPicker)";
    snapBtn.textContent = "🧲 Vertex Snap: ON";
    measureClearBtn.insertAdjacentElement("beforebegin", snapBtn);
    snapBtn.addEventListener("click", () => {
      if (!viewer) return;
      const next = !viewer.isVertexSnapEnabled();
      viewer.setVertexSnapEnabled(next);
      snapBtn.textContent = next ? "🧲 Vertex Snap: ON" : "🧲 Vertex Snap: OFF";
      snapBtn.className = next ? "app-btn app-btn-primary" : "app-btn";
      showStatusPill(`3D Vertex Snap: ${next ? "ON" : "OFF"}`, 2000);
    });
  }

  // 3. 3D Measure Tool
  toggleMeasureBtn?.addEventListener("click", () => {
    if (!measureModal) return;
    const isVisible = measureModal.style.display === "flex";
    measureModal.style.display = isVisible ? "none" : "flex";
  });
  closeMeasureBtn?.addEventListener("click", () => {
    if (measureModal) measureModal.style.display = "none";
  });

  measureModeDistBtn?.addEventListener("click", () => {
    viewer?.setMeasureMode("distance");
    if (measureModeDistBtn) measureModeDistBtn.className = "app-btn app-btn-primary";
    if (measureModeAreaBtn) measureModeAreaBtn.className = "app-btn";
    if (measureModeOffBtn) measureModeOffBtn.className = "app-btn";
    showStatusPill("Measure Mode: Pick 2 points for distance & height diff", 3000);
  });

  measureModeAreaBtn?.addEventListener("click", () => {
    viewer?.setMeasureMode("area");
    if (measureModeAreaBtn) measureModeAreaBtn.className = "app-btn app-btn-primary";
    if (measureModeDistBtn) measureModeDistBtn.className = "app-btn";
    if (measureModeOffBtn) measureModeOffBtn.className = "app-btn";
    showStatusPill("Measure Mode: Pick 3+ points for polygon surface area", 3000);
  });

  measureModeOffBtn?.addEventListener("click", () => {
    viewer?.setMeasureMode("off");
    if (measureModeDistBtn) measureModeDistBtn.className = "app-btn";
    if (measureModeAreaBtn) measureModeAreaBtn.className = "app-btn";
    if (measureModeOffBtn) measureModeOffBtn.className = "app-btn app-btn-primary";
    if (measureDistDisplay) measureDistDisplay.textContent = "-- m";
    if (measureHDiffDisplay) measureHDiffDisplay.textContent = "-- m";
    if (measureAreaDisplay) measureAreaDisplay.textContent = "-- m²";
    if (measurePointCount) measurePointCount.textContent = "0";
  });

  measureClearBtn?.addEventListener("click", () => {
    viewer?.clearMeasurement();
    if (measureDistDisplay) measureDistDisplay.textContent = "-- m";
    if (measureHDiffDisplay) measureHDiffDisplay.textContent = "-- m";
    if (measureAreaDisplay) measureAreaDisplay.textContent = "-- m²";
    if (measurePointCount) measurePointCount.textContent = "0";
  });

  // 4. Saved Viewpoints
  toggleViewpointsBtn?.addEventListener("click", async () => {
    await openViewpointsModal();
  });
  closeViewpointsBtn?.addEventListener("click", () => {
    if (viewpointsModal) viewpointsModal.style.display = "none";
  });

  saveCurrentViewBtn?.addEventListener("click", async () => {
    if (!currentProjectId || !viewer) return;
    const name = newViewpointNameInput?.value.trim() || `Viewpoint ${new Date().toLocaleTimeString()}`;
    const vpData = viewer.getCurrentViewpointData();
    vpData.name = name;
    try {
      await createViewpoint(currentProjectId, vpData);
      if (newViewpointNameInput) newViewpointNameInput.value = "";
      await openViewpointsModal();
      showStatusPill(`Saved viewpoint "${name}"`, 2500);
    } catch (err: any) {
      alert("Failed to save viewpoint: " + err.message);
    }
  });
}

async function openBuildingsModal() {
  if (!buildingsModal || !currentProjectId) return;
  buildingsModal.style.display = "flex";
  if (!buildingsTableBody) return;
  buildingsTableBody.innerHTML = `<tr><td colspan="6" style="padding: 16px; text-align: center; color: #94a3b8;">Loading buildings overview...</td></tr>`;
  try {
    const items = await getBuildingsOverview(currentProjectId);
    if (items.length === 0) {
      buildingsTableBody.innerHTML = `<tr><td colspan="6" style="padding: 16px; text-align: center; color: #64748b;">No buildings in this project.</td></tr>`;
      return;
    }
    buildingsTableBody.innerHTML = "";
    for (const item of items) {
      const tr = document.createElement("tr");
      tr.style.borderBottom = "1px solid var(--border-color)";
      const levelNames = item.levels.map((l) => l.name).join(", ");
      tr.innerHTML = `
        <td style="padding: 8px;">
          <div style="font-weight: 600; color: #f8fafc;">${item.building_name || "Building"}</div>
          <div style="font-size: 11px; color: #94a3b8;">${item.filename}</div>
        </td>
        <td style="padding: 8px;">
          <div>${item.levels.length} levels</div>
          <div style="font-size: 11px; color: #64748b; max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="${levelNames}">${levelNames || "None"}</div>
        </td>
        <td style="padding: 8px; color: #cbd5e1;">${item.height_range_m.toFixed(1)} m</td>
        <td style="padding: 8px; color: #cbd5e1;">${item.space_count}</td>
        <td style="padding: 8px; font-weight: 600; color: #38bdf8;">${item.total_space_area_sqm.toFixed(1)} m²</td>
        <td style="padding: 8px; text-align: right;">
          <button class="app-btn app-btn-primary" style="padding: 3px 8px; font-size: 11px;" data-fly-model="${item.model_id}">Fly To</button>
        </td>
      `;
      tr.querySelector(`[data-fly-model="${item.model_id}"]`)?.addEventListener("click", async () => {
        buildingsModal.style.display = "none";
        await viewer?.flyToModel(item.model_id, true);
        showStatusPill(`Focused on ${item.building_name || item.filename}`, 2500);
      });
      buildingsTableBody.appendChild(tr);
    }
  } catch (err: any) {
    buildingsTableBody.innerHTML = `<tr><td colspan="6" style="padding: 16px; text-align: center; color: #f87171;">Failed to load overview: ${err.message}</td></tr>`;
  }
}

async function populatePlanViewControls() {
  if (!planModelSelect || !currentProjectId) return;
  try {
    const items = await getBuildingsOverview(currentProjectId);
    planModelSelect.innerHTML = items
      .map((b) => `<option value="${b.model_id}">${b.building_name || b.filename}</option>`)
      .join("");
    await updatePlanStoreySelect(items);
  } catch (_) {}
}

async function updatePlanStoreySelect(cachedItems?: BuildingOverviewItem[]) {
  if (!planModelSelect || !planStoreySelect || !currentProjectId) return;
  const modelId = Number(planModelSelect.value);
  if (!modelId) return;
  const items = cachedItems || (await getBuildingsOverview(currentProjectId));
  const building = items.find((b) => b.model_id === modelId);
  if (building && building.levels.length > 0) {
    planStoreySelect.innerHTML = building.levels
      .map((lvl) => {
        const elev = lvl.elevation ?? 0;
        return `<option value="${elev}">${lvl.name} (${elev >= 0 ? "+" : ""}${elev.toFixed(1)} m)</option>`;
      })
      .join("");
  } else {
    planStoreySelect.innerHTML = `<option value="0">Default Level (+0.0 m)</option>`;
  }
}

async function openViewpointsModal() {
  if (!viewpointsModal || !currentProjectId) return;
  viewpointsModal.style.display = "flex";
  if (!viewpointsTableBody) return;
  viewpointsTableBody.innerHTML = `<tr><td colspan="3" style="padding: 16px; text-align: center; color: #94a3b8;">Loading viewpoints...</td></tr>`;
  try {
    const list = await getViewpoints(currentProjectId);
    if (list.length === 0) {
      viewpointsTableBody.innerHTML = `<tr><td colspan="3" style="padding: 16px; text-align: center; color: #64748b;">No saved viewpoints yet. Use "Save View" above to save one.</td></tr>`;
      return;
    }
    viewpointsTableBody.innerHTML = "";
    for (const vp of list) {
      const tr = document.createElement("tr");
      tr.style.borderBottom = "1px solid var(--border-color)";
      const secDesc = vp.section_plane?.enabled
        ? Math.abs(vp.section_plane.normal.y) > 0.5
          ? `Horiz (${vp.section_plane.point.y.toFixed(1)}m)`
          : `Vert (${vp.section_plane.point.x.toFixed(1)}m)`
        : "None";
      tr.innerHTML = `
        <td style="padding: 6px;">
          <strong style="color: #f8fafc;">${vp.name}</strong>
          <div style="font-size: 10px; color: #64748b;">${new Date(vp.created_at).toLocaleString()}</div>
        </td>
        <td style="padding: 6px; color: #94a3b8; font-size: 11px;">${secDesc}</td>
        <td style="padding: 6px; text-align: right; display: flex; gap: 4px; justify-content: flex-end;">
          <button class="app-btn app-btn-primary" style="padding: 3px 8px; font-size: 11px;" data-vp-apply="${vp.id}">Apply</button>
          <button class="app-btn" style="padding: 3px 8px; font-size: 11px;" data-vp-share="${vp.id}" title="Copy Shareable URL">🔗 Link</button>
          <button class="app-btn" style="padding: 3px 8px; font-size: 11px; color: #f87171;" data-vp-del="${vp.id}">🗑️</button>
        </td>
      `;
      tr.querySelector(`[data-vp-apply="${vp.id}"]`)?.addEventListener("click", async () => {
        await viewer?.applyViewpointData(vp);
        viewpointsModal.style.display = "none";
        showStatusPill(`Restored viewpoint: ${vp.name}`, 2500);
      });
      tr.querySelector(`[data-vp-share="${vp.id}"]`)?.addEventListener("click", async () => {
        const shareUrl = `${window.location.origin}${window.location.pathname}?project=${currentProjectId}&viewpoint=${vp.id}`;
        try {
          await navigator.clipboard.writeText(shareUrl);
          if (viewpointToastMsg) {
            viewpointToastMsg.textContent = `Copied shareable link to clipboard: ${shareUrl}`;
            viewpointToastMsg.style.display = "block";
            setTimeout(() => {
              viewpointToastMsg.style.display = "none";
            }, 4000);
          }
        } catch (_) {
          window.prompt("Shareable Viewpoint Link:", shareUrl);
        }
      });
      tr.querySelector(`[data-vp-del="${vp.id}"]`)?.addEventListener("click", async () => {
        if (!confirm(`Delete viewpoint "${vp.name}"?`)) return;
        try {
          await deleteViewpoint(vp.id);
          await openViewpointsModal();
        } catch (err: any) {
          alert("Failed to delete viewpoint: " + err.message);
        }
      });
      viewpointsTableBody.appendChild(tr);
    }
  } catch (err: any) {
    viewpointsTableBody.innerHTML = `<tr><td colspan="3" style="padding: 16px; text-align: center; color: #f87171;">Failed to load viewpoints: ${err.message}</td></tr>`;
  }
}

function setupPhase3Handlers() {
  toggleChecksBtn?.addEventListener("click", async () => {
    await openChecksModal();
  });
  closeChecksBtn?.addEventListener("click", () => {
    if (checksModal) checksModal.style.display = "none";
  });

  runChecksBtn?.addEventListener("click", async () => {
    if (!currentProjectId) return;
    if (runChecksBtn) runChecksBtn.textContent = "⏳ Running...";
    try {
      await runProjectChecks(currentProjectId);
      showStatusPill("BIM Quality Checks completed!", 2500);
      await loadAndRenderChecks();
    } catch (err: any) {
      alert("Failed to run BIM checks: " + err.message);
    } finally {
      if (runChecksBtn) runChecksBtn.textContent = "▶ Run Checks";
    }
  });

  checksFilterAll?.addEventListener("click", () => setChecksSeverityFilter(null));
  checksFilterError?.addEventListener("click", () => setChecksSeverityFilter("error"));
  checksFilterWarning?.addEventListener("click", () => setChecksSeverityFilter("warning"));
  checksFilterInfo?.addEventListener("click", () => setChecksSeverityFilter("info"));
}

function setChecksSeverityFilter(sev: string | null) {
  activeChecksSeverityFilter = sev;
  const btns = [
    { el: checksFilterAll, active: sev === null },
    { el: checksFilterError, active: sev === "error" },
    { el: checksFilterWarning, active: sev === "warning" },
    { el: checksFilterInfo, active: sev === "info" },
  ];
  btns.forEach(({ el, active }) => {
    if (el) {
      if (active) {
        el.classList.add("app-btn-primary");
      } else {
        el.classList.remove("app-btn-primary");
      }
    }
  });
  loadAndRenderChecks();
}

async function openChecksModal() {
  if (!checksModal || !currentProjectId) return;
  checksModal.style.display = "flex";
  if (exportChecksExcelBtn) {
    exportChecksExcelBtn.href = `/api/projects/${currentProjectId}/checks/export-excel`;
  }
  await loadAndRenderChecks();
}

async function loadAndRenderChecks() {
  if (!currentProjectId || !checksTableBody) return;
  try {
    const summary = await getProjectChecksSummary(currentProjectId);
    if (checksTotalBadge) checksTotalBadge.textContent = String(summary.total_issues);
    if (checksCountAll) checksCountAll.textContent = String(summary.total_issues);
    if (checksCountError) checksCountError.textContent = String(summary.errors);
    if (checksCountWarning) checksCountWarning.textContent = String(summary.warnings);
    if (checksCountInfo) checksCountInfo.textContent = String(summary.info);

    const issues = await getProjectChecks(currentProjectId, activeChecksSeverityFilter || undefined);
    renderChecksTable(issues);
  } catch (err: any) {
    checksTableBody.innerHTML = `<tr><td colspan="6" style="padding: 16px; text-align: center; color: #f87171;">Failed to load checks: ${err.message}</td></tr>`;
  }
}

function renderChecksTable(items: ModelCheckResultRead[]) {
  if (!checksTableBody) return;
  if (items.length === 0) {
    checksTableBody.innerHTML = `<tr><td colspan="6" style="padding: 24px; text-align: center; color: #64748b;">No issues found matching the selected filter.</td></tr>`;
    return;
  }

  checksTableBody.innerHTML = "";
  for (const item of items) {
    const tr = document.createElement("tr");
    tr.style.borderBottom = "1px solid var(--border-color)";

    let sevBadgeClass = "badge-loading";
    if (item.severity === "error") sevBadgeClass = "badge-failed";
    else if (item.severity === "warning") sevBadgeClass = "badge-warning";

    const hasTarget = !!item.element_global_id || !!item.model_id;
    tr.innerHTML = `
      <td style="padding: 6px;">
        <span class="badge ${sevBadgeClass}">${item.severity.toUpperCase()}</span>
      </td>
      <td style="padding: 6px; font-weight: 600; color: #f8fafc;">${escapeHtml(item.rule_name)}</td>
      <td style="padding: 6px; color: #94a3b8; font-size: 11px;">${item.model_id ? `Model #${item.model_id}` : "Project-wide"}</td>
      <td style="padding: 6px; font-size: 11px; font-family: monospace; color: #38bdf8;">
        <div>${item.element_class || "--"}</div>
        <div style="color: #64748b; font-size: 10px;">${item.element_global_id || ""}</div>
      </td>
      <td style="padding: 6px; color: #cbd5e1;">${escapeHtml(item.message)}</td>
      <td style="padding: 6px; text-align: right;">
        ${hasTarget ? `<button class="app-btn app-btn-primary" style="padding: 2px 8px; font-size: 11px;" data-check-zoom="${item.id}">Zoom</button>` : ""}
      </td>
    `;

    if (hasTarget) {
      tr.querySelector(`[data-check-zoom="${item.id}"]`)?.addEventListener("click", async () => {
        checksModal.style.display = "none";
        if (item.element_global_id) {
          const mId = item.model_id || (viewer?.loadedModels.keys().next().value ?? 1);
          await viewer?.flyToElement(mId, item.element_global_id);
          await viewer?.selectElement(mId, item.element_global_id);
          showStatusPill(`Focused on ${item.element_class || "element"}: ${item.element_global_id}`, 3000);
        } else if (item.model_id) {
          await viewer?.flyToModel(item.model_id, true);
          showStatusPill(`Focused on model #${item.model_id}`, 3000);
        }
      });
    }

    checksTableBody.appendChild(tr);
  }
}

function setupPhase4Handlers() {
  toggleIssuesBtn?.addEventListener("click", async () => {
    await openIssuesModal();
  });
  closeIssuesBtn?.addEventListener("click", () => {
    if (issuesModal) issuesModal.style.display = "none";
  });

  issuesFilterAll?.addEventListener("click", () => {
    activeIssueStatusFilter = null;
    updateIssueFilterButtons();
    loadAndRenderIssues();
  });
  issuesFilterOpen?.addEventListener("click", () => {
    activeIssueStatusFilter = "open";
    updateIssueFilterButtons();
    loadAndRenderIssues();
  });
  issuesFilterInProgress?.addEventListener("click", () => {
    activeIssueStatusFilter = "in_progress";
    updateIssueFilterButtons();
    loadAndRenderIssues();
  });
  issuesFilterClosed?.addEventListener("click", () => {
    activeIssueStatusFilter = "closed";
    updateIssueFilterButtons();
    loadAndRenderIssues();
  });
  issuesFilterPriority?.addEventListener("change", () => {
    activeIssuePriorityFilter = issuesFilterPriority.value || null;
    loadAndRenderIssues();
  });

  createIssueBtn?.addEventListener("click", () => {
    showNewIssueForm();
  });

  importBcfInput?.addEventListener("change", async () => {
    await handleBcfImport();
  });
  importClashesInput?.addEventListener("change", async () => {
    await handleClashImport();
  });
}

function updateIssueFilterButtons() {
  const btns = [
    { el: issuesFilterAll, key: null },
    { el: issuesFilterOpen, key: "open" },
    { el: issuesFilterInProgress, key: "in_progress" },
    { el: issuesFilterClosed, key: "closed" },
  ];
  for (const b of btns) {
    if (!b.el) continue;
    if (activeIssueStatusFilter === b.key) {
      b.el.classList.add("app-btn-primary");
    } else {
      b.el.classList.remove("app-btn-primary");
    }
  }
}

async function openIssuesModal() {
  if (!issuesModal || !currentProjectId) return;
  issuesModal.style.display = "flex";

  if (exportBcfBtn) {
    exportBcfBtn.href = getExportBcfUrl(currentProjectId);
  }

  const isViewer = isAuthEnabled && currentUserRole === "viewer";
  if (createIssueBtn) {
    createIssueBtn.style.display = isViewer ? "none" : "inline-block";
  }
  const importLabel = importBcfInput?.parentElement;
  if (importLabel) {
    importLabel.style.display = isViewer ? "none" : "inline-block";
  }
  const clashLabel = document.getElementById("import-clashes-label");
  if (clashLabel) clashLabel.style.display = isViewer ? "none" : "inline-block";

  await loadAndRenderIssues();
}

async function loadAndRenderIssues() {
  if (!currentProjectId || !issuesListContainer) return;
  issuesListContainer.innerHTML = `<div style="padding: 24px; text-align: center; color: #64748b;">Loading issues...</div>`;

  try {
    const issues = await getProjectIssues(currentProjectId, {
      status: activeIssueStatusFilter || undefined,
      priority: activeIssuePriorityFilter || undefined,
    });

    if (issuesTotalBadge) issuesTotalBadge.textContent = String(issues.length);

    if (issues.length === 0) {
      const demoBtn = reaAccountUrl
        ? `<button type="button" class="app-btn" id="empty-issues-demo-btn" data-i18n="projects.openDemo">${t("projects.openDemo")}</button>`
        : "";
      issuesListContainer.innerHTML = `
        <div class="empty-state-card" id="issues-empty-state">
          <div class="empty-title" data-i18n="issues.emptyTitle">${t("issues.emptyTitle")}</div>
          <div data-i18n="issues.emptyBody">${t("issues.emptyBody")}</div>
          <div class="empty-state-actions">
            <button type="button" class="app-btn app-btn-primary" id="empty-issues-new-btn" data-i18n="issues.newIssue">${t("issues.newIssue")}</button>
            ${demoBtn}
          </div>
        </div>
      `;
      document.getElementById("empty-issues-new-btn")?.addEventListener("click", () => {
        document.getElementById("create-issue-btn")?.click();
      });
      document.getElementById("empty-issues-demo-btn")?.addEventListener("click", async () => {
        if (issuesModal) issuesModal.style.display = "none";
        await onboardingController?.openDemoProject(true);
      });
      if (!currentSelectedIssueId && issueDetailPanel) {
        issueDetailPanel.innerHTML = `<div style="color: #64748b; text-align: center; margin-top: 80px;" data-i18n="issues.selectPrompt">${t("issues.selectPrompt")}</div>`;
      }
      return;
    }

    issuesListContainer.innerHTML = "";
    for (const issue of issues) {
      const card = document.createElement("div");
      card.className = "issue-list-item";
      card.dataset.issueId = String(issue.id);
      card.style.cssText = `
        padding: 10px 12px;
        border-bottom: 1px solid var(--border-color);
        cursor: pointer;
        transition: background 0.15s;
        ${currentSelectedIssueId === issue.id ? "background: rgba(56, 189, 248, 0.15); border-left: 3px solid #38bdf8;" : ""}
      `;

      const statusColors: Record<string, string> = {
        open: "#38bdf8",
        in_progress: "#fbbf24",
        closed: "#4ade80",
      };
      const prioColors: Record<string, string> = {
        critical: "#ef4444",
        high: "#f97316",
        normal: "#94a3b8",
        low: "#64748b",
      };

      const sColor = statusColors[issue.status.toLowerCase()] || "#94a3b8";
      const pColor = prioColors[issue.priority.toLowerCase()] || "#94a3b8";
      const commentCount = issue.comments?.length || 0;
      const hasCardMarkup = isValidMarkupDocument(issue.markup_json);

      card.innerHTML = `
        <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px;">
          <div style="font-weight: 600; font-size: 13px; color: #f8fafc; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
            ${hasCardMarkup ? '<span title="Contains 3D vector markup" style="margin-right:4px;">✏️</span>' : ""}${escapeHtml(issue.title)}
          </div>
          <span style="font-size: 10px; font-weight: 600; padding: 2px 6px; border-radius: 3px; background: rgba(255,255,255,0.06); color: ${pColor}; border: 1px solid ${pColor}44;">
            ${escapeHtml(issue.priority)}
          </span>
        </div>
        <div style="display: flex; align-items: center; justify-content: space-between; margin-top: 6px; font-size: 11px; color: #94a3b8;">
          <div style="display: flex; align-items: center; gap: 8px;">
            <span style="color: ${sColor}; font-weight: 500;">● ${escapeHtml(issue.status.replace('_', ' '))}</span>
            <span>By ${escapeHtml(personName(issue.creation_author))}</span>
          </div>
          <div style="display: flex; align-items: center; gap: 6px;">
            ${commentCount > 0 ? `<span>💬 ${commentCount}</span>` : ""}
            <span>${new Date(issue.creation_date).toLocaleDateString()}</span>
          </div>
        </div>
      `;

      card.addEventListener("click", async () => {
        currentSelectedIssueId = issue.id;
        await loadAndRenderIssues();
        await loadAndRenderIssueDetail(issue.id);
      });

      issuesListContainer.appendChild(card);
    }

    // Auto-select first or keep current
    if (!currentSelectedIssueId && issues.length > 0) {
      currentSelectedIssueId = issues[0].id;
      await loadAndRenderIssueDetail(issues[0].id);
    } else if (currentSelectedIssueId) {
      await loadAndRenderIssueDetail(currentSelectedIssueId);
    }
  } catch (err) {
    issuesListContainer.innerHTML = `<div style="padding: 24px; text-align: center; color: #f87171;">Failed to load issues: ${escapeHtml(String(err))}</div>`;
  }
}

async function loadAndRenderIssueDetail(issueId: number) {
  if (!issueDetailPanel) return;
  try {
    const issue = await getIssue(issueId);
    const isViewer = isAuthEnabled && currentUserRole === "viewer";

    const hasVp = !!issue.viewpoint_data;
    const hasElements = !!(issue.linked_elements && issue.linked_elements.length > 0);
    const hasMarkup = isValidMarkupDocument(issue.markup_json);
    const hasSheetMarkup = hasMarkup && !!(issue.markup_json as any)?.sheet;

    const html = `
      <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; border-bottom: 1px solid var(--border-color); padding-bottom: 8px;">
        <div>
          <span style="font-size: 10px; text-transform: uppercase; letter-spacing: 0.5px; color: #38bdf8; font-weight: 600;">${escapeHtml(issue.topic_type)}</span>
          ${hasMarkup ? `<span style="font-size: 10px; margin-left: 6px; padding: 1px 5px; border-radius: 3px; background: rgba(56,189,248,0.18); color: #7dd3fc; font-weight: 600;">✏️ Markup (${issue.markup_json.shapes.length})</span>` : ""}
          ${issue.concept_version_id ? `<span style="font-size: 10px; margin-left: 6px; padding: 1px 5px; border-radius: 3px; background: rgba(168,85,247,0.18); color: #d8b4fe; font-weight: 600;">📐 Option #${issue.concept_version_id}</span>` : ""}
          <h4 style="margin: 2px 0 0 0; font-size: 14px; font-weight: 600; color: #fff;">${escapeHtml(issue.title)}</h4>
        </div>
        ${!isViewer ? `<button id="delete-issue-btn" class="app-btn" style="padding: 2px 6px; font-size: 11px; color: #f87171;" title="Delete Issue">🗑️</button>` : ""}
      </div>

      <!-- Status and Priority controls -->
      <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; font-size: 11px;">
        <div>
          <label style="color: #94a3b8; display: block; margin-bottom: 2px;">Status:</label>
          ${isViewer ? `<span style="font-weight: 600;">${escapeHtml(issue.status)}</span>` : `
            <select id="issue-status-select" style="width: 100%; background: var(--bg-input); color: #fff; border: 1px solid var(--border-color); border-radius: 4px; padding: 4px; font-size: 11px;">
              <option value="open" ${issue.status === "open" ? "selected" : ""}>Open</option>
              <option value="in_progress" ${issue.status === "in_progress" ? "selected" : ""}>In Progress</option>
              <option value="closed" ${issue.status === "closed" ? "selected" : ""}>Closed</option>
            </select>
          `}
        </div>
        <div>
          <label style="color: #94a3b8; display: block; margin-bottom: 2px;">Priority:</label>
          ${isViewer ? `<span style="font-weight: 600;">${escapeHtml(issue.priority)}</span>` : `
            <select id="issue-priority-select" style="width: 100%; background: var(--bg-input); color: #fff; border: 1px solid var(--border-color); border-radius: 4px; padding: 4px; font-size: 11px;">
              <option value="low" ${issue.priority === "low" ? "selected" : ""}>Low</option>
              <option value="normal" ${issue.priority === "normal" ? "selected" : ""}>Normal</option>
              <option value="high" ${issue.priority === "high" ? "selected" : ""}>High</option>
              <option value="critical" ${issue.priority === "critical" ? "selected" : ""}>Critical</option>
            </select>
          `}
        </div>
      </div>

      <!-- Description -->
      <div style="font-size: 12px; color: #cbd5e1; background: rgba(0,0,0,0.2); padding: 8px; border-radius: 4px; border: 1px solid var(--border-color);">
        ${issue.description ? escapeHtml(issue.description) : "<span style='color: #64748b; font-style: italic;'>No description provided</span>"}
      </div>

      <!-- Snapshot & Restore Viewpoint -->
      ${snapshotSrc(issue.snapshot_url || issue.snapshot_png_base64) ? `
        <div style="position: relative; border-radius: 4px; overflow: hidden; border: 1px solid var(--border-color); background: #000; text-align: center;">
          <img src="${snapshotSrc(issue.snapshot_url || issue.snapshot_png_base64)}" alt="Issue snapshot" style="max-height: 160px; max-width: 100%; object-fit: contain; display: block; margin: 0 auto;" />
        </div>
      ` : ""}

      ${hasMarkup || hasVp || hasElements ? `
        <button id="restore-issue-vp-btn" class="app-btn app-btn-primary" style="width: 100%; padding: 6px; font-size: 12px; font-weight: 600;">
          ${hasSheetMarkup ? "📄 Open Sheet Markup" : hasMarkup ? "✏️ Open Markup & Restore Viewpoint" : "👁️ Restore Viewpoint & Focus"}
        </button>
      ` : ""}

      <!-- Linked Elements -->
      ${hasElements ? `
        <div style="font-size: 11px;">
          <label style="color: #94a3b8; font-weight: 600; display: block; margin-bottom: 4px;">Linked Elements (${issue.linked_elements!.length}):</label>
          <div style="display: flex; flex-direction: column; gap: 4px; max-height: 90px; overflow-y: auto;">
            ${issue.linked_elements!.map(elem => `
              <div style="display: flex; align-items: center; justify-content: space-between; padding: 4px 6px; background: rgba(255,255,255,0.03); border-radius: 3px; border: 1px solid var(--border-color);">
                <span style="font-family: monospace; color: #38bdf8;">${escapeHtml(elem.global_id)}</span>
                <button class="app-btn focus-elem-btn" data-elem-guid="${escapeHtml(elem.global_id)}" data-model-id="${elem.model_id ?? ''}" style="padding: 2px 6px; font-size: 10px;">Focus</button>
              </div>
            `).join("")}
          </div>
        </div>
      ` : ""}

      <!-- Comments Thread -->
      <div style="margin-top: 4px; border-top: 1px solid var(--border-color); padding-top: 8px;">
        <label style="color: #94a3b8; font-size: 11px; font-weight: 600; display: block; margin-bottom: 6px;">Comments (${issue.comments?.length || 0}):</label>
        <div id="comments-list-container" style="display: flex; flex-direction: column; gap: 6px; max-height: 120px; overflow-y: auto; margin-bottom: 8px;">
          ${(issue.comments || []).map((c, idx) => `
            <div style="padding: 6px 8px; background: rgba(0,0,0,0.25); border-radius: 4px; border: 1px solid var(--border-color); font-size: 11px;">
              <div style="display: flex; justify-content: space-between; color: #94a3b8; font-size: 10px; margin-bottom: 2px;">
                <span style="font-weight: 600; color: #cbd5e1;">${escapeHtml(personName(c.author))}</span>
                <span>${new Date(c.date).toLocaleString()}</span>
              </div>
              <div style="color: #e2e8f0; white-space: pre-wrap;">${escapeHtml(c.comment)}</div>
              ${snapshotSrc(c.snapshot_url || c.snapshot_png_base64) ? `<img src="${snapshotSrc(c.snapshot_url || c.snapshot_png_base64)}" alt="Markup snapshot" style="margin-top:4px;max-height:90px;max-width:100%;border-radius:3px;border:1px solid var(--border-color);" />` : ""}
              ${isValidMarkupDocument(c.markup_json) ? `<div style="margin-top:4px;"><button type="button" class="app-btn open-comment-markup-btn" data-comment-idx="${idx}" style="padding:2px 8px;font-size:10px;">✏️ Open Comment Markup</button></div>` : ""}
            </div>
          `).join("")}
          ${(!issue.comments || issue.comments.length === 0) ? `<span style="font-size: 11px; color: #64748b; font-style: italic;">No comments yet.</span>` : ""}
        </div>

        ${!isViewer ? `
          <div style="display: flex; gap: 6px;">
            <input type="text" id="new-comment-input" placeholder="Write a comment..." style="flex: 1; background: var(--bg-input); color: #fff; border: 1px solid var(--border-color); border-radius: 4px; padding: 4px 8px; font-size: 11px;" />
            <button id="add-comment-btn" class="app-btn app-btn-primary" style="padding: 4px 10px; font-size: 11px;">Send</button>
          </div>
        ` : ""}
      </div>
    `;

    issueDetailPanel.innerHTML = html;

    // Attach listeners
    const restoreBtn = document.getElementById("restore-issue-vp-btn");
    restoreBtn?.addEventListener("click", async () => {
      if (issuesModal) issuesModal.style.display = "none";
      if (hasSheetMarkup) {
        await openSheetMarkupModal({
          mode: "view",
          sheet: (issue.markup_json as any).sheet,
          initialDoc: issue.markup_json,
          issueTitle: issue.title,
          toast: (msg: string) => showStatusPill(msg, 3000),
        });
        showStatusPill("Opened 2D sheet markup", 3000);
        return;
      }
      if (hasMarkup && markupController) {
        await markupController.openSavedMarkup(issue);
      } else if (issue.viewpoint_data && viewer) {
        await viewer.applyViewpointData(issue.viewpoint_data);
      }
      if (issue.linked_elements && issue.linked_elements.length > 0 && viewer) {
        for (const elem of issue.linked_elements) {
          const mId = elem.model_id || (viewer.loadedModels.keys().next().value ?? 1);
          if (!hasMarkup) {
            await viewer.flyToElement(mId, elem.global_id);
          }
          await viewer.selectElement(mId, elem.global_id);
        }
      }
      showStatusPill(hasMarkup ? "Restored viewpoint & vector markup" : "Restored viewpoint and focused element", 3000);
    });

    issueDetailPanel.querySelectorAll<HTMLButtonElement>(".open-comment-markup-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const idx = Number(btn.dataset.commentIdx);
        const c = (issue.comments || [])[idx];
        if (!c || !isValidMarkupDocument(c.markup_json)) return;
        if (issuesModal) issuesModal.style.display = "none";
        if ((c.markup_json as any).sheet) {
          await openSheetMarkupModal({
            mode: "view",
            sheet: (c.markup_json as any).sheet,
            initialDoc: c.markup_json,
            issueTitle: `${issue.title} · ${personName(c.author)}`,
          });
        } else if (markupController) {
          await markupController.openVectorMarkup(`${issue.title} · ${personName(c.author)}`, c.markup_json, c.viewpoint_data);
        }
        showStatusPill("Restored comment markup", 3000);
      });
    });

    const statusSel = document.getElementById("issue-status-select") as HTMLSelectElement;
    statusSel?.addEventListener("change", async () => {
      await updateIssue(issue.id, { status: statusSel.value });
      await loadAndRenderIssues();
    });

    const prioSel = document.getElementById("issue-priority-select") as HTMLSelectElement;
    prioSel?.addEventListener("change", async () => {
      await updateIssue(issue.id, { priority: prioSel.value });
      await loadAndRenderIssues();
    });

    const delBtn = document.getElementById("delete-issue-btn");
    delBtn?.addEventListener("click", async () => {
      if (!confirm(`Delete issue "${issue.title}"?`)) return;
      await deleteIssue(issue.id);
      currentSelectedIssueId = null;
      await loadAndRenderIssues();
      showStatusPill("Issue deleted", 2000);
    });

    const addCommentBtn = document.getElementById("add-comment-btn");
    const commentInput = document.getElementById("new-comment-input") as HTMLInputElement;
    const submitComment = async () => {
      const text = commentInput?.value.trim();
      if (!text) return;
      await addIssueComment(issue.id, text);
      await loadAndRenderIssueDetail(issue.id);
    };
    addCommentBtn?.addEventListener("click", submitComment);
    commentInput?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") submitComment();
    });

    issueDetailPanel.querySelectorAll(".focus-elem-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const guid = btn.getAttribute("data-elem-guid");
        const mStr = btn.getAttribute("data-model-id");
        if (guid && viewer) {
          if (issuesModal) issuesModal.style.display = "none";
          const mId = mStr ? parseInt(mStr, 10) : (viewer.loadedModels.keys().next().value ?? 1);
          await viewer.flyToElement(mId, guid);
          await viewer.selectElement(mId, guid);
          showStatusPill(`Focused on element ${guid}`, 3000);
        }
      });
    });
  } catch (err) {
    issueDetailPanel.innerHTML = `<div style="color: #f87171; text-align: center; margin-top: 40px;">Failed to load issue details: ${escapeHtml(String(err))}</div>`;
  }
}

function showNewIssueForm() {
  if (!issueDetailPanel) return;

  const vpData = viewer?.getCurrentViewpointData();
  const screenshotB64 = viewer?.captureScreenshot();
  const sel = (viewer as any)?.selectedItem || (window as any).__mt?.getSelection?.();

  issueDetailPanel.innerHTML = `
    <div style="border-bottom: 1px solid var(--border-color); padding-bottom: 6px;">
      <h4 style="margin: 0; font-size: 14px; font-weight: 600; color: #fff;">+ New Issue from 3D View</h4>
      <div style="font-size: 11px; color: #94a3b8; margin-top: 2px;">Capturing current camera, section plane & selected element.</div>
    </div>

    <div style="display: flex; flex-direction: column; gap: 8px; font-size: 11px;">
      <div>
        <label style="color: #cbd5e1; display: block; margin-bottom: 2px; font-weight: 500;">Title *</label>
        <input type="text" id="new-issue-title" placeholder="e.g. Beam clashes with HVAC duct" style="width: 100%; background: var(--bg-input); color: #fff; border: 1px solid var(--border-color); border-radius: 4px; padding: 4px 8px; font-size: 12px;" />
      </div>

      <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px;">
        <div>
          <label style="color: #cbd5e1; display: block; margin-bottom: 2px;">Topic Type</label>
          <select id="new-issue-type" style="width: 100%; background: var(--bg-input); color: #fff; border: 1px solid var(--border-color); border-radius: 4px; padding: 4px; font-size: 11px;">
            <option value="Issue">Issue</option>
            <option value="Clash">Clash</option>
            <option value="Inquiry">Inquiry</option>
            <option value="Remark">Remark</option>
          </select>
        </div>
        <div>
          <label style="color: #cbd5e1; display: block; margin-bottom: 2px;">Priority</label>
          <select id="new-issue-priority" style="width: 100%; background: var(--bg-input); color: #fff; border: 1px solid var(--border-color); border-radius: 4px; padding: 4px; font-size: 11px;">
            <option value="normal" selected>Normal</option>
            <option value="low">Low</option>
            <option value="high">High</option>
            <option value="critical">Critical</option>
          </select>
        </div>
      </div>

      <div>
        <label style="color: #cbd5e1; display: block; margin-bottom: 2px;">Description</label>
        <textarea id="new-issue-desc" rows="3" placeholder="Describe the issue or coordination note..." style="width: 100%; background: var(--bg-input); color: #fff; border: 1px solid var(--border-color); border-radius: 4px; padding: 4px 8px; font-size: 11px;"></textarea>
      </div>

      <div>
        <label style="color: #cbd5e1; display: block; margin-bottom: 2px;">Assignee</label>
        <input type="text" id="new-issue-assignee" placeholder="user@company.com" style="width: 100%; background: var(--bg-input); color: #fff; border: 1px solid var(--border-color); border-radius: 4px; padding: 4px 8px; font-size: 11px;" />
      </div>

      ${screenshotB64 ? `
        <div>
          <label style="color: #cbd5e1; display: block; margin-bottom: 2px;">3D Viewport Snapshot</label>
          <img src="${snapshotSrc(screenshotB64)}" alt="View snapshot" style="max-height: 100px; border-radius: 4px; border: 1px solid var(--border-color); display: block;" />
        </div>
      ` : ""}

      <div style="font-size: 11px; color: #94a3b8; background: rgba(0,0,0,0.2); padding: 6px; border-radius: 4px;">
        ${sel && sel.globalId ? `<span>Linked Element: <strong style="color: #38bdf8;">${escapeHtml(sel.globalId)}</strong></span>` : `<span>No element currently selected in 3D.</span>`}
      </div>

      <div style="display: flex; gap: 8px; margin-top: 4px;">
        <button id="submit-new-issue-btn" class="app-btn app-btn-primary" style="flex: 1; padding: 6px; font-weight: 600;">Create Issue</button>
        <button id="cancel-new-issue-btn" class="app-btn" style="padding: 6px 12px;">Cancel</button>
      </div>
    </div>
  `;

  const submitBtn = document.getElementById("submit-new-issue-btn");
  const cancelBtn = document.getElementById("cancel-new-issue-btn");

  cancelBtn?.addEventListener("click", () => {
    if (currentSelectedIssueId) {
      loadAndRenderIssueDetail(currentSelectedIssueId);
    } else {
      issueDetailPanel.innerHTML = `<div style="color: #64748b; text-align: center; margin-top: 80px;">Select an issue or click "+ New Issue from 3D" to create one.</div>`;
    }
  });

  submitBtn?.addEventListener("click", async () => {
    const title = (document.getElementById("new-issue-title") as HTMLInputElement)?.value.trim();
    if (!title) {
      alert("Please provide an issue title.");
      return;
    }
    const topicType = (document.getElementById("new-issue-type") as HTMLSelectElement)?.value;
    const priority = (document.getElementById("new-issue-priority") as HTMLSelectElement)?.value;
    const description = (document.getElementById("new-issue-desc") as HTMLTextAreaElement)?.value.trim() || null;
    const assignee = (document.getElementById("new-issue-assignee") as HTMLInputElement)?.value.trim() || null;

    const linkedElements = sel && sel.globalId ? [{ model_id: sel.modelId, global_id: sel.globalId }] : undefined;

    try {
      submitBtn.textContent = "Creating...";
      submitBtn.setAttribute("disabled", "true");
      const created = await createIssue(currentProjectId!, {
        title,
        description,
        topic_type: topicType,
        priority,
        assigned_to: assignee,
        viewpoint_data: vpData,
        linked_elements: linkedElements,
        snapshot_png_base64: screenshotB64,
      });

      currentSelectedIssueId = created.id;
      showStatusPill("Issue created from 3D view", 3000);
      await loadAndRenderIssues();
    } catch (err) {
      alert(`Failed to create issue: ${err}`);
      submitBtn.textContent = "Create Issue";
      submitBtn.removeAttribute("disabled");
    }
  });
}

async function handleClashImport() {
  if (!importClashesInput || !currentProjectId) return;
  const file = importClashesInput.files?.[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  showStatusPill("Importing clash report…", 0);
  try {
    const r = await fetch(`/api/projects/${currentProjectId}/issues/import-clashes`, { method: "POST", headers: getAuthHeaders(), body: fd });
    importClashesInput.value = "";
    if (!r.ok) { showStatusPill(await apiErrorMessage(r, "Clash import failed"), 6000); return; }
    const s = await r.json();
    showStatusPill(`Clashes: ${s.created} new, ${s.updated} updated, ${s.unchanged} unchanged · ${s.elements_linked} elements linked`
      + (s.objects_not_found ? ` · ${s.objects_not_found} not found in the models` : ""), 6000);
    await loadAndRenderIssues();
  } catch (err) {
    importClashesInput.value = "";
    showStatusPill(`Clash import failed: ${err}`, 5000);
  }
}

async function handleBcfImport() {
  if (!importBcfInput || !currentProjectId) return;
  const file = importBcfInput.files?.[0];
  if (!file) return;

  try {
    showStatusPill("Importing BCF 2.1 archive...", 0);
    const imported = await importProjectBcf(currentProjectId, file);
    importBcfInput.value = "";
    showStatusPill(`Imported ${imported.length} issue(s) from BCF 2.1 archive`, 3500);
    if (imported.length > 0) {
      currentSelectedIssueId = imported[0].id;
    }
    await loadAndRenderIssues();
  } catch (err) {
    importBcfInput.value = "";
    alert(`BCF Import error: ${err}`);
    showStatusPill("BCF import failed", 3000);
  }
}

function setupPhase5Handlers() {
  toggleCompareBtn?.addEventListener("click", () => {
    openCompareModal();
  });
  closeCompareBtn?.addEventListener("click", () => {
    if (compareModal) compareModal.style.display = "none";
  });

  runCompareBtn?.addEventListener("click", async () => {
    await runComparison();
  });

  applyCompareColorsBtn?.addEventListener("click", async () => {
    if (!activeComparisonResult || !viewer) return;
    await viewer.applyComparisonColors(activeComparisonResult);
    if (compareModal) compareModal.style.display = "none";
    showStatusPill("3D scene colored by version changes (green: added, amber: changed, red: removed)", 3500);
  });

  // Filter Buttons
  const filterBtns = [
    { el: compareFilterAll, mode: "all" as const },
    { el: compareFilterAdded, mode: "added" as const },
    { el: compareFilterRemoved, mode: "removed" as const },
    { el: compareFilterChanged, mode: "changed" as const },
    { el: compareFilterUnchanged, mode: "unchanged" as const },
  ];

  for (const item of filterBtns) {
    item.el?.addEventListener("click", () => {
      activeCompareFilter = item.mode;
      for (const b of filterBtns) {
        if (b.el) {
          if (b.mode === item.mode) b.el.classList.add("app-btn-primary");
          else b.el.classList.remove("app-btn-primary");
        }
      }
      renderComparisonTable();
    });
  }
}

function openCompareModal() {
  if (!compareModal || !currentProjectId) return;
  compareModal.style.display = "flex";

  // Populate base and target selects from allModelVersions
  if (compareBaseSelect && compareTargetSelect) {
    const prevBase = compareBaseSelect.value;
    const prevTarget = compareTargetSelect.value;

    compareBaseSelect.innerHTML = `<option value="">Select Base Model</option>`;
    compareTargetSelect.innerHTML = `<option value="">Select Target Model</option>`;

    for (const m of allModelVersions) {
      const vLabel = m.version ? `v${m.version}` : `ID ${m.id}`;
      const optText = `${m.name || m.filename} (${vLabel})`;

      const optBase = document.createElement("option");
      optBase.value = String(m.id);
      optBase.textContent = optText;
      compareBaseSelect.appendChild(optBase);

      const optTarget = document.createElement("option");
      optTarget.value = String(m.id);
      optTarget.textContent = optText;
      compareTargetSelect.appendChild(optTarget);
    }

    if (prevBase) compareBaseSelect.value = prevBase;
    else if (allModelVersions.length >= 2) compareBaseSelect.value = String(allModelVersions[0].id);

    if (prevTarget) compareTargetSelect.value = prevTarget;
    else if (allModelVersions.length >= 2) compareTargetSelect.value = String(allModelVersions[1].id);
  }
}

async function runComparison() {
  const baseIdStr = compareBaseSelect?.value;
  const targetIdStr = compareTargetSelect?.value;

  if (!baseIdStr || !targetIdStr) {
    alert("Please select both a baseline model and a target model to compare.");
    return;
  }

  const baseId = parseInt(baseIdStr, 10);
  const targetId = parseInt(targetIdStr, 10);

  if (baseId === targetId) {
    alert("Please select two different model versions to compare.");
    return;
  }

  if (runCompareBtn) {
    runCompareBtn.textContent = "Comparing...";
    runCompareBtn.setAttribute("disabled", "true");
  }

  try {
    const diff = await compareModelVersions(baseId, targetId);
    // removed parts are in the older version: it has to be on screen to show them
    const asked = [baseId, targetId].filter((id) => !currentModels.some((m) => m.id === id));
    if (asked.length) { asked.forEach((id) => shownOldVersions.add(id)); await refreshModels(); }
    activeComparisonResult = diff;

    // Update Summary counters
    if (compareCountTotal) compareCountTotal.textContent = String(diff.summary.total_target);
    if (compareCountAdded) compareCountAdded.textContent = String(diff.summary.added);
    if (compareCountRemoved) compareCountRemoved.textContent = String(diff.summary.removed);
    if (compareCountChanged) compareCountChanged.textContent = String(diff.summary.changed);
    if (compareCountUnchanged) compareCountUnchanged.textContent = String(diff.summary.unchanged);

    // T-024: Embodied carbon (A1-A3) comparison per model version
    const summaryBar = document.getElementById("compare-summary-bar");
    if (summaryBar) {
      let cBox = document.getElementById("compare-carbon-summary");
      if (!cBox) {
        cBox = document.createElement("div");
        cBox.id = "compare-carbon-summary";
        cBox.style.cssText = "width:100%;font-size:11.5px;color:#cbd5e1;background:rgba(15,23,42,0.55);border:1px solid #334155;border-radius:6px;padding:8px 10px;";
        summaryBar.appendChild(cBox);
      }
      const c = (diff as any).carbon;
      if (c) {
        const cats = (c.by_category || [])
          .map((row: any) => `${row.category}: ${Number(row.base_tonnes_co2e).toFixed(2)} → ${Number(row.target_tonnes_co2e).toFixed(2)} tCO₂e (${row.delta_tonnes_co2e >= 0 ? "+" : ""}${Number(row.delta_tonnes_co2e).toFixed(2)})`)
          .join(" · ");
        cBox.style.display = "block";
        cBox.innerHTML = `
          <div><b>🌱 Embodied Carbon (A1–A3, indicative):</b>
            <b>${Number(c.base.total_tonnes_co2e).toFixed(2)} → ${Number(c.target.total_tonnes_co2e).toFixed(2)} tCO₂e</b>
            (${c.delta_tonnes_co2e >= 0 ? "+" : ""}${Number(c.delta_tonnes_co2e).toFixed(2)} tCO₂e)
          </div>
          ${cats ? `<div style="color:#94a3b8;font-size:11px;margin-top:3px;">${cats}</div>` : ""}
          <div style="color:#64748b;font-size:10px;margin-top:3px;">${c.honesty_notice || "A1–A3 only; not a whole-life assessment; not certified."}</div>
        `;
      } else {
        cBox.style.display = "none";
      }
    }

    // Enable Actions
    if (applyCompareColorsBtn) applyCompareColorsBtn.removeAttribute("disabled");
    if (exportCompareExcelBtn) {
      exportCompareExcelBtn.href = getComparisonExcelUrl(baseId, targetId);
      exportCompareExcelBtn.style.pointerEvents = "auto";
      exportCompareExcelBtn.style.opacity = "1";
    }

    renderComparisonTable();
    showStatusPill(`Comparison ready: +${diff.summary.added} -${diff.summary.removed} Δ${diff.summary.changed}`, 3000);
  } catch (err) {
    alert(`Comparison failed: ${err}`);
  } finally {
    if (runCompareBtn) {
      runCompareBtn.textContent = "Compare";
      runCompareBtn.removeAttribute("disabled");
    }
  }
}

function renderComparisonTable() {
  if (!compareTableBody) return;
  if (!activeComparisonResult) {
    compareTableBody.innerHTML = `<tr><td colspan="8" style="padding: 32px; text-align: center; color: #64748b;">Select baseline and target models and click "Compare" to view differences.</td></tr>`;
    return;
  }

  const items = activeComparisonResult.elements.filter((e) => {
    if (activeCompareFilter === "all") return true;
    return e.change_type === activeCompareFilter;
  });

  if (items.length === 0) {
    compareTableBody.innerHTML = `<tr><td colspan="8" style="padding: 24px; text-align: center; color: #64748b;">No elements match filter "${activeCompareFilter}".</td></tr>`;
    return;
  }

  compareTableBody.innerHTML = "";

  const typeConfig: Record<string, { label: string; color: string; bg: string }> = {
    added: { label: "+ ADDED", color: "#4ade80", bg: "rgba(74, 222, 128, 0.1)" },
    removed: { label: "- REMOVED", color: "#f87171", bg: "rgba(248, 113, 113, 0.1)" },
    changed: { label: "Δ CHANGED", color: "#fbbf24", bg: "rgba(251, 191, 36, 0.1)" },
    unchanged: { label: "= SAME", color: "#94a3b8", bg: "transparent" },
  };

  const targetModelId = activeComparisonResult.target_model.id;
  const baseModelId = activeComparisonResult.base_model.id;

  for (const item of items) {
    const conf = typeConfig[item.change_type] || typeConfig.unchanged;

    if (item.property_diffs && item.property_diffs.length > 0) {
      for (const pd of item.property_diffs) {
        const tr = document.createElement("tr");
        tr.style.borderBottom = "1px solid var(--border-color)";

        tr.innerHTML = `
          <td style="padding: 6px;">
            <span style="font-weight: 600; font-size: 10px; padding: 2px 6px; border-radius: 3px; color: ${conf.color}; background: ${conf.bg}; border: 1px solid ${conf.color}44;">
              ${conf.label}
            </span>
          </td>
          <td style="padding: 6px; font-family: monospace; color: #38bdf8;">${escapeHtml(item.global_id)}</td>
          <td style="padding: 6px; color: #cbd5e1;">${escapeHtml(item.ifc_type)}</td>
          <td style="padding: 6px; color: #94a3b8;">${escapeHtml(item.name || "")}</td>
          <td style="padding: 6px; color: #e2e8f0;"><strong style="color: #94a3b8;">${escapeHtml(pd.pset_name)}.</strong>${escapeHtml(pd.property_name)}</td>
          <td style="padding: 6px; color: #f87171; text-decoration: line-through;">${escapeHtml(String(pd.old_value ?? ""))}</td>
          <td style="padding: 6px; color: #4ade80; font-weight: 500;">${escapeHtml(String(pd.new_value ?? ""))}</td>
          <td style="padding: 6px; text-align: right;">
            <button class="app-btn diff-zoom-btn" data-guid="${escapeHtml(item.global_id)}" style="padding: 2px 6px; font-size: 11px;">Zoom</button>
          </td>
        `;

        tr.querySelector(".diff-zoom-btn")?.addEventListener("click", async () => {
          if (compareModal) compareModal.style.display = "none";
          if (viewer) {
            const mId = item.change_type === "removed" ? baseModelId : targetModelId;
            await viewer.flyToElement(mId, item.global_id);
            await viewer.selectElement(mId, item.global_id);
            showStatusPill(`Focused on ${item.ifc_type} ${item.global_id}`, 3000);
          }
        });

        compareTableBody.appendChild(tr);
      }
    } else {
      const tr = document.createElement("tr");
      tr.style.borderBottom = "1px solid var(--border-color)";

      tr.innerHTML = `
        <td style="padding: 6px;">
          <span style="font-weight: 600; font-size: 10px; padding: 2px 6px; border-radius: 3px; color: ${conf.color}; background: ${conf.bg}; border: 1px solid ${conf.color}44;">
            ${conf.label}
          </span>
        </td>
        <td style="padding: 6px; font-family: monospace; color: #38bdf8;">${escapeHtml(item.global_id)}</td>
        <td style="padding: 6px; color: #cbd5e1;">${escapeHtml(item.ifc_type)}</td>
        <td style="padding: 6px; color: #94a3b8;">${escapeHtml(item.name || "")}</td>
        <td style="padding: 6px; color: #64748b;">—</td>
        <td style="padding: 6px; color: #64748b;">${item.change_type === "removed" ? "Present" : "—"}</td>
        <td style="padding: 6px; color: ${item.change_type === "added" ? "#4ade80" : "#64748b"};">${item.change_type === "added" ? "Present" : "—"}</td>
        <td style="padding: 6px; text-align: right;">
          <button class="app-btn diff-zoom-btn" data-guid="${escapeHtml(item.global_id)}" style="padding: 2px 6px; font-size: 11px;">Zoom</button>
        </td>
      `;

      tr.querySelector(".diff-zoom-btn")?.addEventListener("click", async () => {
        if (compareModal) compareModal.style.display = "none";
        if (viewer) {
          const mId = item.change_type === "removed" ? baseModelId : targetModelId;
          await viewer.flyToElement(mId, item.global_id);
          await viewer.selectElement(mId, item.global_id);
          showStatusPill(`Focused on ${item.ifc_type} ${item.global_id}`, 3000);
        }
      });

      compareTableBody.appendChild(tr);
    }
  }
}

// ============================================================================
// Phase 6: Space and Area Dashboard Implementation
// ============================================================================

function setupPhase6Handlers() {
  toggleSpacesBtn?.addEventListener("click", () => {
    openSpacesModal();
  });

  closeSpacesBtn?.addEventListener("click", () => {
    if (spacesModal) spacesModal.style.display = "none";
  });

  spacesDatasetRoomsBtn?.addEventListener("click", async () => {
    activeSpacesDataset = "rooms";
    activeSpacesScheme = "";
    spacesDatasetRoomsBtn.classList.add("app-btn-primary");
    spacesDatasetAreasBtn?.classList.remove("app-btn-primary");
    if (spacesSchemeSelect) spacesSchemeSelect.style.display = "none";
    if (spacesExportExcelBtn && currentProjectId) {
      spacesExportExcelBtn.href = getSpacesExcelUrl(currentProjectId, activeSpacesDataset);
    }
    await openSpacesModal();
  });

  spacesDatasetAreasBtn?.addEventListener("click", async () => {
    activeSpacesDataset = "areas";
    spacesDatasetAreasBtn.classList.add("app-btn-primary");
    spacesDatasetRoomsBtn?.classList.remove("app-btn-primary");
    if (spacesExportExcelBtn && currentProjectId) {
      spacesExportExcelBtn.href = getSpacesExcelUrl(currentProjectId, activeSpacesDataset, activeSpacesScheme || undefined);
    }
    await openSpacesModal();
  });

  spacesSchemeSelect?.addEventListener("change", async () => {
    activeSpacesScheme = spacesSchemeSelect.value;
    if (spacesExportExcelBtn && currentProjectId) {
      spacesExportExcelBtn.href = getSpacesExcelUrl(currentProjectId, activeSpacesDataset, activeSpacesScheme || undefined);
    }
    await openSpacesModal();
  });

  spacesResetHighlightBtn?.addEventListener("click", async () => {
    if (viewer) {
      await viewer.clearSpaceHighlights();
      showStatusPill("3D space highlights reset to default", 2500);
    }
  });

  const tabBtns = [
    { el: spacesTabBuilding, tab: "building" as const },
    { el: spacesTabStorey, tab: "storey" as const },
    { el: spacesTabDepartment, tab: "department" as const },
    { el: spacesTabCategory, tab: "category" as const },
    { el: spacesTabAll, tab: "all" as const },
  ];

  for (const item of tabBtns) {
    item.el?.addEventListener("click", () => {
      activeSpacesTab = item.tab;
      for (const b of tabBtns) {
        if (b.el) {
          if (b.tab === item.tab) b.el.classList.add("app-btn-primary");
          else b.el.classList.remove("app-btn-primary");
        }
      }
      renderSpacesCharts();
      renderSpacesTable();
    });
  }

  spacesSearchInput?.addEventListener("input", () => {
    activeSpacesSearch = spacesSearchInput.value.trim().toLowerCase();
    renderSpacesTable();
  });
}

async function openSpacesModal() {
  if (!spacesModal) return;
  if (!currentProjectId) {
    const val = projectSelect?.value || new URLSearchParams(window.location.search).get("project");
    if (val) currentProjectId = Number(val);
  }
  if (!currentProjectId) return;
  spacesModal.style.display = "flex";

  if (spacesProjectBadge) {
    const curProj = currentProjects.find((p) => p.id === currentProjectId);
    spacesProjectBadge.textContent = curProj?.name || `Project ${currentProjectId}`;
  }

  if (spacesExportExcelBtn) {
    spacesExportExcelBtn.href = getSpacesExcelUrl(currentProjectId, activeSpacesDataset, activeSpacesScheme || undefined);
  }

  if (spacesTableBody) {
    spacesTableBody.innerHTML = `
      <tr>
        <td colspan="6" style="padding: 32px; text-align: center; color: #64748b;">
          Loading space and area data...
        </td>
      </tr>
    `;
  }

  try {
    activeSpacesData = await getSpacesDashboard(currentProjectId, activeSpacesDataset, activeSpacesScheme || undefined);

    if (spacesRoomsCountPill) spacesRoomsCountPill.textContent = (activeSpacesData.rooms_total_count ?? 0).toLocaleString();
    if (spacesAreasCountPill) spacesAreasCountPill.textContent = (activeSpacesData.areas_total_count ?? 0).toLocaleString();

    // Scheme dropdown for areas
    if (spacesSchemeSelect) {
      if (activeSpacesDataset === "areas" && activeSpacesData.available_schemes && activeSpacesData.available_schemes.length > 0) {
        spacesSchemeSelect.style.display = "inline-block";
        const currentVal = activeSpacesScheme;
        spacesSchemeSelect.innerHTML = `<option value="">All Area Schemes (${activeSpacesData.available_schemes.length})</option>` +
          activeSpacesData.available_schemes.map((s) => `<option value="${escapeHtml(s.name || s.id)}"${(s.name === currentVal || s.id === currentVal) ? " selected" : ""}>${escapeHtml(s.name || s.id)} (${s.count} areas - ${s.total_area_m2.toFixed(1)} m²)</option>`).join("");
      } else {
        spacesSchemeSelect.style.display = "none";
      }
    }

    if (spacesDatasetIndicator) {
      if (activeSpacesDataset === "rooms") {
        spacesDatasetIndicator.textContent = "Default: Rooms only (independent from gross areas)";
      } else {
        spacesDatasetIndicator.textContent = activeSpacesScheme ? `Areas only: ${activeSpacesScheme}` : "Areas only: All area schemes (independent from rooms)";
      }
    }

    if (spacesTotalCount) spacesTotalCount.textContent = activeSpacesData.summary.total_spaces.toLocaleString();
    if (spacesTotalArea) spacesTotalArea.textContent = `${activeSpacesData.summary.total_area_m2.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} m²`;
    if (spacesAvgArea) spacesAvgArea.textContent = `${activeSpacesData.summary.average_area_m2.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} m²`;
    if (spacesBuildingCount) spacesBuildingCount.textContent = activeSpacesData.summary.building_count.toString();

    renderSpacesCharts();
    renderSpacesTable();

    const noSpacesAtAll = (activeSpacesData.rooms_total_count ?? 0) + (activeSpacesData.areas_total_count ?? 0) === 0;
    if (noSpacesAtAll && spacesTableBody) {
      spacesTableBody.innerHTML = `
        <tr>
          <td colspan="6" class="empty-state" id="spaces-empty-state">
            This project's models have no rooms (IfcSpace).<br />
            Export the IFC from Revit with rooms included to use the space and area dashboard.
          </td>
        </tr>
      `;
    }
  } catch (err: any) {
    console.error("[Spaces Dashboard] Failed to load data:", err);
    if (spacesTableBody) {
      spacesTableBody.innerHTML = `
        <tr>
          <td colspan="6" style="padding: 24px; text-align: center; color: #f87171;">
            Failed to load spaces: ${escapeHtml(err.message || String(err))}
          </td>
        </tr>
      `;
    }
  }
}

function renderSpacesCharts() {
  if (!activeSpacesData) return;

  // 1. Bar Chart: Area by Top Groups
  if (spacesBarChart) {
    const groupItems = (activeSpacesTab === "storey" ? activeSpacesData.by_storey : activeSpacesData.by_building).slice(0, 5);
    if (groupItems.length === 0) {
      spacesBarChart.innerHTML = `<div style="text-align: center; color: #64748b; font-size: 11px;">No group area data.</div>`;
    } else {
      const maxArea = Math.max(...groupItems.map((g) => g.total_area), 1);
      spacesBarChart.innerHTML = "";

      for (const g of groupItems) {
        const pct = Math.min(100, Math.max(4, Math.round((g.total_area / maxArea) * 100)));
        const row = document.createElement("div");
        row.style.cursor = "pointer";
        row.style.padding = "4px 6px";
        row.style.borderRadius = "4px";
        row.style.transition = "background 0.15s ease";
        row.className = "space-chart-bar-row";

        row.innerHTML = `
          <div style="display: flex; justify-content: space-between; font-size: 11px; margin-bottom: 2px;">
            <span style="color: #cbd5e1; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 220px;" title="${escapeHtml(g.name)}">${escapeHtml(g.name)}</span>
            <span style="color: #38bdf8; font-family: monospace;">${g.total_area.toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} m² <span style="color: #64748b;">(${g.count})</span></span>
          </div>
          <div style="width: 100%; background: rgba(30, 41, 59, 0.8); height: 8px; border-radius: 4px; overflow: hidden;">
            <div style="width: ${pct}%; height: 100%; background: linear-gradient(90deg, #38bdf8, #0284c7); border-radius: 4px;"></div>
          </div>
        `;

        row.addEventListener("mouseenter", () => {
          row.style.background = "rgba(56, 189, 248, 0.12)";
        });
        row.addEventListener("mouseleave", () => {
          row.style.background = "transparent";
        });

        row.addEventListener("click", async () => {
          console.log("[ROW_CLICK] clicked row", g.name, "guids count:", g.global_ids.length);
          if (viewer && g.global_ids.length > 0) {
            showStatusPill(`Highlighted spaces in ${g.name}...`, 0);
            try {
              const count = await viewer.highlightSpaceGuids(g.global_ids, "#38bdf8");
              console.log("[ROW_CLICK] highlightSpaceGuids completed, count:", count);
              showStatusPill(`Highlighted ${count} spaces in ${g.name}`, 3500);
            } catch (err) {
              console.error("[ROW_CLICK] error in highlightSpaceGuids:", err);
            }
          }
        });

        spacesBarChart.appendChild(row);
      }
    }
  }

  // 2. Share Chart: Top Categories / Departments
  if (spacesShareChart) {
    const shareItems = (activeSpacesTab === "department" ? activeSpacesData.by_department : activeSpacesData.by_category).slice(0, 5);
    const palette = ["#38bdf8", "#4ade80", "#fbbf24", "#f43f5e", "#c084fc", "#94a3b8"];

    if (shareItems.length === 0) {
      spacesShareChart.innerHTML = `<div style="text-align: center; color: #64748b; font-size: 11px;">No share data.</div>`;
    } else {
      spacesShareChart.innerHTML = "";

      for (let i = 0; i < shareItems.length; i++) {
        const item = shareItems[i];
        const color = palette[i % palette.length];
        const row = document.createElement("div");
        row.style.cursor = "pointer";
        row.style.padding = "4px 6px";
        row.style.borderRadius = "4px";
        row.style.transition = "background 0.15s ease";
        row.className = "space-chart-share-row";

        row.innerHTML = `
          <div style="display: flex; justify-content: space-between; font-size: 11px; margin-bottom: 2px;">
            <div style="display: flex; align-items: center; gap: 6px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 220px;">
              <span style="display: inline-block; width: 8px; height: 8px; border-radius: 2px; background: ${color};"></span>
              <span style="color: #cbd5e1; font-weight: 500;" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</span>
            </div>
            <span style="color: ${color}; font-family: monospace;">${item.share_pct}% <span style="color: #64748b;">(${item.total_area.toFixed(1)} m²)</span></span>
          </div>
          <div style="width: 100%; background: rgba(30, 41, 59, 0.8); height: 8px; border-radius: 4px; overflow: hidden;">
            <div style="width: ${Math.max(4, Math.round(item.share_pct))}%; height: 100%; background: ${color}; border-radius: 4px;"></div>
          </div>
        `;

        row.addEventListener("mouseenter", () => {
          row.style.background = "rgba(255, 255, 255, 0.06)";
        });
        row.addEventListener("mouseleave", () => {
          row.style.background = "transparent";
        });

        row.addEventListener("click", async () => {
          if (viewer && item.global_ids.length > 0) {
            showStatusPill(`Highlighted spaces in ${item.name}...`, 0);
            try {
              const count = await viewer.highlightSpaceGuids(item.global_ids, color);
              showStatusPill(`Highlighted ${count} spaces in ${item.name}`, 3500);
            } catch (err) {
              console.error("[SHARE_ROW_CLICK] error in highlightSpaceGuids:", err);
            }
          }
        });

        spacesShareChart.appendChild(row);
      }
    }
  }
}

function renderSpacesTable() {
  if (!activeSpacesData || !spacesTableBody || !spacesTableHeader) return;

  spacesTableBody.innerHTML = "";

  if (activeSpacesTab === "all") {
    // All Spaces Inventory View
    spacesTableHeader.innerHTML = `
      <th style="padding: 6px;">Building</th>
      <th style="padding: 6px;">Storey</th>
      <th style="padding: 6px;">Number / Name</th>
      <th style="padding: 6px;">Department</th>
      <th style="padding: 6px;">Category</th>
      <th style="padding: 6px; text-align: right;">Area (m²)</th>
      <th style="padding: 6px;">Source Used</th>
      <th style="padding: 6px; text-align: right;">Action</th>
    `;

    let filtered = activeSpacesData.spaces;
    if (activeSpacesSearch) {
      filtered = filtered.filter((sp) =>
        sp.name.toLowerCase().includes(activeSpacesSearch) ||
        (sp.long_name && sp.long_name.toLowerCase().includes(activeSpacesSearch)) ||
        sp.building.toLowerCase().includes(activeSpacesSearch) ||
        sp.storey.toLowerCase().includes(activeSpacesSearch) ||
        sp.department.toLowerCase().includes(activeSpacesSearch) ||
        sp.category.toLowerCase().includes(activeSpacesSearch)
      );
    }

    if (filtered.length === 0) {
      spacesTableBody.innerHTML = `
        <tr>
          <td colspan="8" style="padding: 24px; text-align: center; color: #64748b;">
            No spaces match the search filter.
          </td>
        </tr>
      `;
      return;
    }

    // Limit rendering to first 150 items for optimal performance
    const renderItems = filtered.slice(0, 150);

    for (const sp of renderItems) {
      const tr = document.createElement("tr");
      tr.style.borderBottom = "1px solid var(--border-color)";

      tr.innerHTML = `
        <td style="padding: 6px; color: #cbd5e1;">${escapeHtml(sp.building)}</td>
        <td style="padding: 6px; color: #94a3b8;">${escapeHtml(sp.storey)}</td>
        <td style="padding: 6px; font-weight: 500; color: #fff;">${escapeHtml(sp.name)} <span style="font-size: 10px; color: #64748b;">${escapeHtml(sp.long_name || "")}</span></td>
        <td style="padding: 6px; color: #94a3b8;">${escapeHtml(sp.department)}</td>
        <td style="padding: 6px; color: #c084fc;">${escapeHtml(sp.category)}</td>
        <td style="padding: 6px; text-align: right; font-family: monospace; color: #4ade80;">${sp.area_m2 > 0 ? sp.area_m2.toFixed(2) : "—"}</td>
        <td style="padding: 6px; font-size: 11px; color: #64748b;">${escapeHtml(sp.source_used)}</td>
        <td style="padding: 6px; text-align: right;">
          <button class="app-btn space-focus-btn" data-model="${sp.model_id}" data-guid="${escapeHtml(sp.global_id)}" style="padding: 2px 6px; font-size: 11px;">🔍 Focus</button>
        </td>
      `;

      tr.querySelector(".space-focus-btn")?.addEventListener("click", async () => {
        if (viewer) {
          await viewer.highlightSpaceGuids([sp.global_id], "#10b981");
          await viewer.flyToElement(sp.model_id, sp.global_id);
          showStatusPill(`Focused on space ${sp.name}`, 3000);
        }
      });

      spacesTableBody.appendChild(tr);
    }
  } else {
    // Group Breakdown Table
    spacesTableHeader.innerHTML = `
      <th style="padding: 6px;">Group Name</th>
      <th style="padding: 6px; text-align: right;">Spaces Count</th>
      <th style="padding: 6px; text-align: right;">Total Area (m²)</th>
      <th style="padding: 6px; text-align: right;">Area Share</th>
      <th style="padding: 6px; text-align: right;">Action</th>
    `;

    let groups: GroupMetric[] = [];
    if (activeSpacesTab === "building") groups = activeSpacesData.by_building;
    else if (activeSpacesTab === "storey") groups = activeSpacesData.by_storey;
    else if (activeSpacesTab === "department") groups = activeSpacesData.by_department;
    else if (activeSpacesTab === "category") groups = activeSpacesData.by_category;

    if (activeSpacesSearch) {
      groups = groups.filter((g) => g.name.toLowerCase().includes(activeSpacesSearch));
    }

    if (groups.length === 0) {
      spacesTableBody.innerHTML = `
        <tr>
          <td colspan="5" style="padding: 24px; text-align: center; color: #64748b;">
            No groups match the search filter.
          </td>
        </tr>
      `;
      return;
    }

    for (const g of groups) {
      const tr = document.createElement("tr");
      tr.style.borderBottom = "1px solid var(--border-color)";

      tr.innerHTML = `
        <td style="padding: 6px; font-weight: 500; color: #fff;">${escapeHtml(g.name)}</td>
        <td style="padding: 6px; text-align: right; color: #94a3b8;">${g.count.toLocaleString()}</td>
        <td style="padding: 6px; text-align: right; font-family: monospace; color: #4ade80;">${g.total_area.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</td>
        <td style="padding: 6px; text-align: right; font-family: monospace; color: #38bdf8;">${g.share_pct}%</td>
        <td style="padding: 6px; text-align: right;">
          <button class="app-btn space-group-hl-btn" style="padding: 2px 6px; font-size: 11px;">🔍 Highlight</button>
        </td>
      `;

      tr.querySelector(".space-group-hl-btn")?.addEventListener("click", async () => {
        if (viewer && g.global_ids.length > 0) {
          const count = await viewer.highlightSpaceGuids(g.global_ids, "#10b981");
          showStatusPill(`Highlighted ${count} spaces in ${g.name}`, 3500);
        }
      });

      spacesTableBody.appendChild(tr);
    }
  }
}

/** A stored snapshot as a safe <img src>: only base64 PNG/JPEG data (a bare base64 string from a BCF import gets the
 * data: prefix); anything else gives "" so nothing from an issue or comment can break out of the attribute. */
function snapshotSrc(v: string | null | undefined): string {
  if (!v) return "";
  if (/^\/api\/issues\/\d+(?:\/comments\/\d+)?\/snapshot$/.test(v)) return v;
  const m = /^(data:image\/(png|jpeg);base64,)?([A-Za-z0-9+/\r\n]+={0,2})$/.exec(v);
  if (!m) return "";
  return m[1] ? v : `data:image/png;base64,${m[3]}`;
}

function escapeHtml(str: string): string {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

window.addEventListener("DOMContentLoaded", () => {
  init();
});

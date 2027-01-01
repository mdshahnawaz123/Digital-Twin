/**
 * Masterplan Twin - Sales View & Stacking Plan UI Controller (Step S1).
 *
 * Implements:
 * - Sales 3D mode: colours units by status (available, reserved, sold, blocked), dims non-unit elements
 * - Stacking plan: interactive 2D grid per tower (storeys x units), clickable
 * - Filters: tower, level, type, status, area, price (under 300 ms response)
 * - Unit Card: unit key, type, tower/level, areas, status, price/view (if allowed), source note
 * - Fly-to keeps context: frames unit with minimum framing distance so small rooms don't fill screen
 * - Shareable link ?project=...&unit=... opens, selects, and frames unit
 * - Availability table with Excel export (.xlsx)
 * - Commercial data import (preview mode memory-only vs commit mode DB upsert)
 */
import type { MasterplanViewer } from "./viewer";
import { SALES_STATUS_COLORS, SALES_STATUS_LABELS } from "./viewer";
import { calculateSunHoursForCard } from "./sun_hours";
import type { UnitItem, AvailabilityResponse, CommercialImportReport } from "./types";
import {
  getProjectUnits,
  getSingleUnit,
  importCommercialData,
  uploadUnitSchedule,
  getAvailabilityMatrix,
  getAvailabilityExportUrl,
  rebuildUnitRegister,
} from "./api";
import { openDock, requireProject } from "./ui";

let activeViewer: MasterplanViewer | null = null;
let currentProjectIdGetter: () => number | null = () => null;
let currentUserRoleGetter: () => string | null = () => null;

let allUnits: UnitItem[] = [];
let filteredUnits: UnitItem[] = [];
let activeTower: string = "";
let selectedUnit: UnitItem | null = null;
let isSales3DActive = false;
/** In-memory statuses from a PREVIEW import (never saved); cleared on reload or with "Clear preview". */
let previewStatus: Map<string, UnitItem["status"]> | null = null;
let lastFilterMs = 0;
let sharedUnitHandled = false;
let selectDone = { count: 0, key: "" }; // a unit selection finished (rooms selected AND camera moved)
let salesNoneCountPill: HTMLElement | null = null;

const statusLabel = (s: string) => SALES_STATUS_LABELS[s] || s;
const statusColor = (s: string) => SALES_STATUS_COLORS[s] || SALES_STATUS_COLORS.no_status;

if (new URLSearchParams(window.location.search).get("test") === "1") {
  (window as any).__mtSales = {
    lastFilterMs: () => lastFilterMs,
    previewActive: () => previewStatus !== null,
    units: () => filteredUnits.map((u) => ({ unit_key: u.unit_key, status: u.status, guids: u.member_element_guids })),
    sales3D: () => isSales3DActive,
    selectDone: () => ({ ...selectDone }),
  };
}

// DOM Elements cache
let salesModal: HTMLElement | null = null;
let availabilityModal: HTMLElement | null = null;
let commercialModal: HTMLElement | null = null;

let toggleSalesBtn: HTMLButtonElement | null = null;
let toggleSalesMenuBtn: HTMLButtonElement | null = null;
let closeSalesBtn: HTMLButtonElement | null = null;
let salesToggle3DBtn: HTMLButtonElement | null = null;

let salesTowerSelect: HTMLSelectElement | null = null;
let salesStoreySelect: HTMLSelectElement | null = null;
let salesTypeSelect: HTMLSelectElement | null = null;
let salesStatusSelect: HTMLSelectElement | null = null;
let salesMinAreaInput: HTMLInputElement | null = null;
let salesMaxAreaInput: HTMLInputElement | null = null;
let salesMinPriceInput: HTMLInputElement | null = null;
let salesMaxPriceInput: HTMLInputElement | null = null;
let salesPriceFilterGroup: HTMLElement | null = null;
let salesResetFilterBtn: HTMLButtonElement | null = null;

let salesUnitsCountPill: HTMLElement | null = null;
let salesAvailCountPill: HTMLElement | null = null;
let salesResCountPill: HTMLElement | null = null;
let salesSoldCountPill: HTMLElement | null = null;
let salesBlockCountPill: HTMLElement | null = null;

let salesStackingPlanContainer: HTMLElement | null = null;
let salesUnitCard: HTMLElement | null = null;
let salesUnitCardKey: HTMLElement | null = null;
let salesUnitCardStatus: HTMLElement | null = null;
let salesUnitCardType: HTMLElement | null = null;
let salesUnitCardLocation: HTMLElement | null = null;
let salesUnitCardAreas: HTMLElement | null = null;
let salesUnitCardPriceRow: HTMLElement | null = null;
let salesUnitCardPrice: HTMLElement | null = null;
let salesUnitCardViewRow: HTMLElement | null = null;
let salesUnitCardView: HTMLElement | null = null;
let salesUnitCardNotesRow: HTMLElement | null = null;
let salesUnitCardNotes: HTMLElement | null = null;
let salesUnitCardSourceNote: HTMLElement | null = null;
let salesUnitCardFlyBtn: HTMLButtonElement | null = null;
let salesUnitCardShareBtn: HTMLButtonElement | null = null;
let salesUnitCardCloseBtn: HTMLButtonElement | null = null;
let salesCardSunHours: HTMLElement | null = null;
let salesCardSunDate: HTMLInputElement | null = null;
let salesCardSunRefreshBtn: HTMLButtonElement | null = null;

const formatDayMon = (d: Date) => {
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${d.getUTCDate()} ${months[d.getUTCMonth()]}`;
};

export async function updateSunHoursForSelectedUnit(): Promise<void> {
  if (!selectedUnit || !activeViewer || !salesCardSunHours) return;
  salesCardSunHours.textContent = "☀️ calculating…";

  let dateVal = salesCardSunDate?.value;
  if (!dateVal) {
    const today = new Date();
    const y = today.getUTCFullYear();
    const m = String(today.getUTCMonth() + 1).padStart(2, "0");
    const d = String(today.getUTCDate()).padStart(2, "0");
    dateVal = `${y}-${m}-${d}`;
    if (salesCardSunDate) salesCardSunDate.value = dateVal;
  }

  const [y, m, d] = dateVal.split("-").map(Number);
  const targetDate = new Date(Date.UTC(y, m - 1, d, 12, 0, 0));
  const loc = (window as any).__mtSun?.location;

  try {
    const res = await calculateSunHoursForCard(selectedUnit, targetDate, activeViewer, loc);
    // If null, this request was superseded by a newer request; do NOT touch UI or __mtLastSunHours
    if (!res) return;

    (window as any).__mtLastSunHours = res;
    if (res.samples === 0) {
      salesCardSunHours.textContent = "☀️ No room geometry (estimate not available)";
    } else {
      salesCardSunHours.textContent = `☀️ ≈ ${res.hours.toFixed(1)} h direct sun on ${formatDayMon(targetDate)} (estimate)`;
    }
  } catch (_) {
    salesCardSunHours.textContent = "☀️ Estimate unavailable";
  }
}

let salesOpenAvailBtn: HTMLButtonElement | null = null;
let salesImportScheduleBtn: HTMLButtonElement | null = null;
let salesImportCommercialBtn: HTMLButtonElement | null = null;

let scheduleFileInput: HTMLInputElement | null = null;
let commercialFileInput: HTMLInputElement | null = null;

export function setupSalesHandlers(
  viewer: MasterplanViewer,
  getProjectId: () => number | null,
  getRole: () => string | null
): void {
  activeViewer = viewer;
  currentProjectIdGetter = getProjectId;
  currentUserRoleGetter = getRole;

  // Cache elements
  salesModal = document.getElementById("sales-modal");
  availabilityModal = document.getElementById("availability-modal");
  commercialModal = document.getElementById("commercial-import-modal");

  toggleSalesBtn = document.getElementById("toggle-sales-btn") as HTMLButtonElement | null;
  toggleSalesMenuBtn = document.getElementById("toggle-sales-menu-btn") as HTMLButtonElement | null;
  closeSalesBtn = document.getElementById("close-sales-btn") as HTMLButtonElement | null;
  salesToggle3DBtn = document.getElementById("sales-toggle-3d-btn") as HTMLButtonElement | null;

  salesTowerSelect = document.getElementById("sales-tower-select") as HTMLSelectElement | null;
  salesStoreySelect = document.getElementById("sales-storey-select") as HTMLSelectElement | null;
  salesTypeSelect = document.getElementById("sales-type-select") as HTMLSelectElement | null;
  salesStatusSelect = document.getElementById("sales-status-select") as HTMLSelectElement | null;
  salesMinAreaInput = document.getElementById("sales-min-area") as HTMLInputElement | null;
  salesMaxAreaInput = document.getElementById("sales-max-area") as HTMLInputElement | null;
  salesMinPriceInput = document.getElementById("sales-min-price") as HTMLInputElement | null;
  salesMaxPriceInput = document.getElementById("sales-max-price") as HTMLInputElement | null;
  salesPriceFilterGroup = document.getElementById("sales-price-filter-group");
  salesResetFilterBtn = document.getElementById("sales-reset-filter-btn") as HTMLButtonElement | null;

  salesUnitsCountPill = document.getElementById("sales-units-count-pill");
  salesAvailCountPill = document.getElementById("sales-avail-count-pill");
  salesResCountPill = document.getElementById("sales-res-count-pill");
  salesSoldCountPill = document.getElementById("sales-sold-count-pill");
  salesBlockCountPill = document.getElementById("sales-block-count-pill");
  salesNoneCountPill = document.getElementById("sales-none-count-pill");
  document.getElementById("sales-preview-clear-btn")?.addEventListener("click", () => {
    previewStatus = null;
    loadUnits();
  });

  salesStackingPlanContainer = document.getElementById("sales-stacking-plan-container");
  salesUnitCard = document.getElementById("sales-unit-card");
  salesUnitCardKey = document.getElementById("sales-card-key");
  salesUnitCardStatus = document.getElementById("sales-card-status");
  salesUnitCardType = document.getElementById("sales-card-type");
  salesUnitCardLocation = document.getElementById("sales-card-location");
  salesUnitCardAreas = document.getElementById("sales-card-areas");
  salesUnitCardPriceRow = document.getElementById("sales-card-price-row");
  salesUnitCardPrice = document.getElementById("sales-card-price");
  salesUnitCardViewRow = document.getElementById("sales-card-view-row");
  salesUnitCardView = document.getElementById("sales-card-view");
  salesUnitCardNotesRow = document.getElementById("sales-card-notes-row");
  salesUnitCardNotes = document.getElementById("sales-card-notes");
  salesUnitCardSourceNote = document.getElementById("sales-card-source-note");
  salesUnitCardFlyBtn = document.getElementById("sales-card-fly-btn") as HTMLButtonElement | null;
  salesUnitCardShareBtn = document.getElementById("sales-card-share-btn") as HTMLButtonElement | null;
  salesUnitCardCloseBtn = document.getElementById("sales-card-close-btn") as HTMLButtonElement | null;
  salesCardSunHours = document.getElementById("sales-card-sun-hours");
  salesCardSunDate = document.getElementById("sales-card-sun-date") as HTMLInputElement | null;
  salesCardSunRefreshBtn = document.getElementById("sales-card-sun-refresh-btn") as HTMLButtonElement | null;

  salesCardSunRefreshBtn?.addEventListener("click", () => updateSunHoursForSelectedUnit());
  salesCardSunDate?.addEventListener("change", () => updateSunHoursForSelectedUnit());

  salesOpenAvailBtn = document.getElementById("sales-open-avail-btn") as HTMLButtonElement | null;
  salesImportScheduleBtn = document.getElementById("sales-import-schedule-btn") as HTMLButtonElement | null;
  salesImportCommercialBtn = document.getElementById("sales-import-commercial-btn") as HTMLButtonElement | null;

  scheduleFileInput = document.getElementById("schedule-file-input") as HTMLInputElement | null;
  commercialFileInput = document.getElementById("commercial-file-input") as HTMLInputElement | null;

  // Header and modal triggers
  toggleSalesBtn?.addEventListener("click", () => openSalesModal());
  toggleSalesMenuBtn?.addEventListener("click", () => openSalesModal());
  closeSalesBtn?.addEventListener("click", () => closeSalesModal());

  salesToggle3DBtn?.addEventListener("click", () => {
    toggleSales3DMode(!isSales3DActive);
  });

  // Filter events
  salesTowerSelect?.addEventListener("change", () => {
    activeTower = salesTowerSelect?.value || "";
    applyFilters();
  });
  salesStoreySelect?.addEventListener("change", () => applyFilters());
  salesTypeSelect?.addEventListener("change", () => applyFilters());
  salesStatusSelect?.addEventListener("change", () => applyFilters());
  salesMinAreaInput?.addEventListener("input", () => applyFilters());
  salesMaxAreaInput?.addEventListener("input", () => applyFilters());
  salesMinPriceInput?.addEventListener("input", () => applyFilters());
  salesMaxPriceInput?.addEventListener("input", () => applyFilters());

  salesResetFilterBtn?.addEventListener("click", () => {
    if (salesStoreySelect) salesStoreySelect.value = "";
    if (salesTypeSelect) salesTypeSelect.value = "";
    if (salesStatusSelect) salesStatusSelect.value = "";
    if (salesMinAreaInput) salesMinAreaInput.value = "";
    if (salesMaxAreaInput) salesMaxAreaInput.value = "";
    if (salesMinPriceInput) salesMinPriceInput.value = "";
    if (salesMaxPriceInput) salesMaxPriceInput.value = "";
    applyFilters();
  });

  // Unit card action buttons
  salesUnitCardFlyBtn?.addEventListener("click", () => {
    if (selectedUnit && activeViewer) {
      activeViewer.flyToUnit(selectedUnit);
    }
  });
  if (salesUnitCardFlyBtn && salesUnitCardFlyBtn.parentElement && !document.getElementById("sales-card-balcony-btn")) {
    const balconyBtn = document.createElement("button");
    balconyBtn.id = "sales-card-balcony-btn";
    balconyBtn.className = "app-btn app-btn-sm";
    balconyBtn.style.cssText = "padding: 4px 8px; font-size: 11px; background: rgba(245, 158, 11, 0.18); border-color: #d97706; color: #fde68a;";
    balconyBtn.title = "Stand on this unit's balcony at eye height (+1.65m) looking outward with 3D solar path arc";
    balconyBtn.textContent = "🌅 Balcony View";
    balconyBtn.addEventListener("click", () => {
      if (selectedUnit && activeViewer) {
        void activeViewer.standOnUnitBalcony(selectedUnit);
      }
    });
    salesUnitCardFlyBtn.insertAdjacentElement("afterend", balconyBtn);

    const privacyBtn = document.createElement("button");
    privacyBtn.id = "sales-card-privacy-btn";
    privacyBtn.className = "app-btn app-btn-sm";
    privacyBtn.style.cssText = "padding: 4px 8px; font-size: 11px; background: rgba(16, 185, 129, 0.18); border-color: #059669; color: #a7f3d0;";
    privacyBtn.title = "Cast 3D sightline fan to measure tower-to-tower privacy separation (m) and open sky view (%)";
    privacyBtn.textContent = "👁️ Privacy Cone";
    privacyBtn.addEventListener("click", async () => {
      if (selectedUnit && activeViewer) {
        const res = await activeViewer.analyzeUnitPrivacyAndViews(selectedUnit);
        if (salesCardSunHours) {
          salesCardSunHours.textContent = `👁️ Privacy: ${res.minSeparationM} m (${res.privacyStatus === "private" ? "✓ Private ≥ 18 m" : "⚠ Overlooking < 18 m"}) · Open sky: ${res.openSkyPct}%`;
        }
      }
    });
    balconyBtn.insertAdjacentElement("afterend", privacyBtn);

    const pdfBtn = document.createElement("button");
    pdfBtn.id = "sales-card-pdf-btn";
    pdfBtn.className = "app-btn app-btn-sm";
    pdfBtn.style.cssText = "padding: 4px 8px; font-size: 11px;";
    pdfBtn.title = "Download 1-page A4 Buyer Reservation & RERA Area Schedule PDF for this unit";
    pdfBtn.textContent = "📜 Unit Sheet (PDF)";
    pdfBtn.addEventListener("click", () => {
      const pid = currentProjectIdGetter();
      if (pid && selectedUnit) {
        window.open(`/api/projects/${pid}/units/${encodeURIComponent(selectedUnit.unit_key)}/sheet.pdf`, "_blank");
      }
    });
    privacyBtn.insertAdjacentElement("afterend", pdfBtn);
  }

  document.getElementById("sales-card-fly-unit-btn")?.addEventListener("click", () => {
    if (selectedUnit) window.dispatchEvent(new CustomEvent("mt-fly-unit", { detail: { unit: selectedUnit } }));
  });
  document.getElementById("sales-card-record-btn")?.addEventListener("click", () => {
    if (selectedUnit) window.dispatchEvent(new CustomEvent("mt-fly-unit", { detail: { unit: selectedUnit, record: true } }));
  });

  document.getElementById("sales-card-walk-btn")?.addEventListener("click", () => {
    const g = selectedUnit?.member_element_guids?.[0];
    if (g) window.dispatchEvent(new CustomEvent("mt-walk-element", { detail: { globalId: g } }));
  });

  salesUnitCardShareBtn?.addEventListener("click", () => {
    if (selectedUnit) {
      const pid = currentProjectIdGetter();
      const url = new URL(window.location.href);
      if (pid) url.searchParams.set("project", String(pid));
      url.searchParams.set("unit", selectedUnit.unit_key);
      navigator.clipboard.writeText(url.toString()).then(() => {
        alert(`Link copied to clipboard:\n${url.toString()}`);
      }).catch(() => {
        window.prompt("Shareable Unit Link:", url.toString());
      });
    }
  });

  salesUnitCardCloseBtn?.addEventListener("click", () => {
    if (salesUnitCard) salesUnitCard.style.display = "none";
    selectedUnit = null;
  });

  const rebuildBtn = document.getElementById("sales-rebuild-btn") as HTMLButtonElement | null;
  rebuildBtn?.addEventListener("click", async () => {
    const pid = currentProjectIdGetter();
    if (!pid || !rebuildBtn) return;
    rebuildBtn.disabled = true;
    rebuildBtn.textContent = "🔄 Rebuilding…";
    try {
      const r = await rebuildUnitRegister(pid);
      rebuildBtn.title = `${r.total_units} units: ${r.explicit_count} from room numbers, ${r.inferred_count} inferred, ${r.missing_count} not identified`;
      await loadUnits();
    } catch (err: any) {
      alert(err.message);
    } finally {
      rebuildBtn.disabled = false;
      rebuildBtn.textContent = "🔄 Rebuild units";
    }
  });

  // Availability modal trigger
  salesOpenAvailBtn?.addEventListener("click", () => openAvailabilityModal());
  document.getElementById("close-avail-btn")?.addEventListener("click", () => {
    if (availabilityModal) availabilityModal.style.display = "none";
  });

  // Import triggers
  salesImportScheduleBtn?.addEventListener("click", () => {
    scheduleFileInput?.click();
  });
  scheduleFileInput?.addEventListener("change", async () => {
    const file = scheduleFileInput?.files?.[0];
    if (file) {
      await handleScheduleUpload(file);
      if (scheduleFileInput) scheduleFileInput.value = "";
    }
  });

  salesImportCommercialBtn?.addEventListener("click", () => {
    openCommercialModal();
  });
  document.getElementById("close-commercial-btn")?.addEventListener("click", () => {
    if (commercialModal) commercialModal.style.display = "none";
  });

  setupCommercialImportModalHandlers();
}

export async function openSalesModal(): Promise<void> {
  const projectId = currentProjectIdGetter();
  if (!salesModal || !requireProject(projectId)) return;

  openDock("sales-modal");
  salesModal.style.display = "flex";

  // Check viewer role for price filters
  const role = currentUserRoleGetter();
  const isViewer = role === "viewer";
  const rb = document.getElementById("sales-rebuild-btn");
  if (rb) rb.style.display = isViewer ? "none" : "inline-block";
  if (salesPriceFilterGroup) {
    salesPriceFilterGroup.style.display = isViewer ? "none" : "flex";
  }

  await loadUnits();
}

export function closeSalesModal(): void {
  if (salesModal) salesModal.style.display = "none";
}

async function loadUnits(): Promise<void> {
  const projectId = currentProjectIdGetter();
  if (!projectId) return;

  try {
    const res = await getProjectUnits(projectId);
    allUnits = (res.units || []).map((u) =>
      previewStatus && previewStatus.has(u.unit_key) ? { ...u, status: previewStatus.get(u.unit_key)! } : u,
    );
    const banner = document.getElementById("sales-preview-banner");
    if (banner) banner.style.display = previewStatus ? "block" : "none";

    populateFilterDropdowns();
    if (allUnits.length === 0) {
      renderEmptyRegister();
      updateCounts({}, 0);
      return;
    }
    await applyFilters();
  } catch (err: any) {
    console.error("Failed to load units:", err);
  }
}

function renderEmptyRegister(): void {
  if (!salesStackingPlanContainer) return;
  const canEdit = currentUserRoleGetter() !== "viewer";
  salesStackingPlanContainer.innerHTML = `
    <div class="empty-state">
      No units yet. The unit register is built from the models' rooms (and an Excel unit schedule, if imported).
      ${canEdit ? '<div style="margin-top:10px"><button id="sales-build-register-btn" class="app-btn app-btn-primary">Build unit register</button></div>' : ""}
      <div id="sales-build-register-result" style="margin-top:8px; font-size:11px; color:#94a3b8;"></div>
    </div>`;
  document.getElementById("sales-build-register-btn")?.addEventListener("click", async () => {
    const pid = currentProjectIdGetter();
    const out = document.getElementById("sales-build-register-result");
    if (!pid) return;
    if (out) out.textContent = "Building… (reading room geometry can take a minute the first time)";
    try {
      const r = await rebuildUnitRegister(pid);
      if (out) out.textContent = `${r.total_units} units (${r.explicit_count} from room numbers, ${r.inferred_count} inferred, ${r.missing_count} could not be identified).`;
      await loadUnits();
    } catch (err: any) {
      if (out) out.textContent = err.message;
    }
  });
}

function populateFilterDropdowns(): void {
  const towers = Array.from(new Set(allUnits.map((u) => u.building))).filter(Boolean).sort();
  const storeys = Array.from(new Set(allUnits.map((u) => u.storey))).filter(Boolean).sort();
  const types = Array.from(new Set(allUnits.map((u) => u.unit_type))).filter(Boolean).sort();

  if (salesTowerSelect) {
    const prev = salesTowerSelect.value;
    salesTowerSelect.innerHTML = `<option value="">All Towers / Buildings (${towers.length})</option>` +
      towers.map((t) => `<option value="${escapeHtml(t)}"${t === prev ? " selected" : ""}>${escapeHtml(t)}</option>`).join("");
    if (activeTower && towers.includes(activeTower)) {
      salesTowerSelect.value = activeTower;
    } else {
      salesTowerSelect.value = prev || "";
      activeTower = salesTowerSelect.value;
    }
  }

  if (salesStoreySelect) {
    const prev = salesStoreySelect.value;
    salesStoreySelect.innerHTML = `<option value="">All Levels</option>` +
      storeys.map((s) => `<option value="${escapeHtml(s)}"${s === prev ? " selected" : ""}>${escapeHtml(s)}</option>`).join("");
  }

  if (salesTypeSelect) {
    const prev = salesTypeSelect.value;
    salesTypeSelect.innerHTML = `<option value="">All Typologies</option>` +
      types.map((t) => `<option value="${escapeHtml(t)}"${t === prev ? " selected" : ""}>${escapeHtml(t)}</option>`).join("");
  }
}

async function applyFilters(): Promise<void> {
  const t0 = performance.now();
  const tower = salesTowerSelect?.value || "";
  const storey = salesStoreySelect?.value || "";
  const unitType = salesTypeSelect?.value || "";
  const status = salesStatusSelect?.value || "";
  const minArea = salesMinAreaInput?.value ? parseFloat(salesMinAreaInput.value) : null;
  const maxArea = salesMaxAreaInput?.value ? parseFloat(salesMaxAreaInput.value) : null;
  const minPrice = salesMinPriceInput?.value ? parseFloat(salesMinPriceInput.value) : null;
  const maxPrice = salesMaxPriceInput?.value ? parseFloat(salesMaxPriceInput.value) : null;

  filteredUnits = allUnits.filter((u) => {
    if (tower && u.building !== tower) return false;
    if (storey && u.storey !== storey) return false;
    if (unitType && u.unit_type !== unitType) return false;
    if (status && u.status !== status) return false;
    if (minArea !== null && u.total_area < minArea) return false;
    if (maxArea !== null && u.total_area > maxArea) return false;
    if (minPrice !== null && (u.price == null || u.price < minPrice)) return false;
    if (maxPrice !== null && (u.price == null || u.price > maxPrice)) return false;
    return true;
  });

  const counts: Record<string, number> = {};
  for (const u of filteredUnits) {
    counts[u.status] = (counts[u.status] || 0) + 1;
  }

  updateCounts(counts, filteredUnits.length);
  renderStackingPlan();
  lastFilterMs = +(performance.now() - t0).toFixed(1); // list + counts + stacking plan (3D colouring is timed separately)

  if (isSales3DActive && activeViewer) {
    await activeViewer.applySalesColors(filteredUnits);
  }
}

function updateCounts(counts: Record<string, number>, total: number): void {
  if (salesUnitsCountPill) salesUnitsCountPill.textContent = String(total);
  if (salesAvailCountPill) salesAvailCountPill.textContent = String(counts.available || 0);
  if (salesResCountPill) salesResCountPill.textContent = String(counts.reserved || 0);
  if (salesSoldCountPill) salesSoldCountPill.textContent = String(counts.sold || 0);
  if (salesBlockCountPill) salesBlockCountPill.textContent = String(counts.blocked || 0);
  if (salesNoneCountPill) salesNoneCountPill.textContent = String(counts.no_status || 0);
}

export async function toggleSales3DMode(forceState?: boolean): Promise<void> {
  isSales3DActive = forceState !== undefined ? forceState : !isSales3DActive;
  if (salesToggle3DBtn) {
    if (isSales3DActive) {
      salesToggle3DBtn.classList.add("app-btn-primary");
      salesToggle3DBtn.textContent = "🏷️ Sales 3D: ON";
      if (activeViewer) {
        await activeViewer.applySalesColors(filteredUnits);
      }
    } else {
      salesToggle3DBtn.classList.remove("app-btn-primary");
      salesToggle3DBtn.textContent = "🏷️ Sales 3D: OFF";
      if (activeViewer) {
        await activeViewer.clearSalesColors();
      }
    }
  }
}

function renderStackingPlan(): void {
  if (!salesStackingPlanContainer) return;
  salesStackingPlanContainer.innerHTML = "";

  const tower = salesTowerSelect ? salesTowerSelect.value : (activeTower || "");
  const unitsInTower = filteredUnits.filter((u) => !tower || u.building === tower);

  if (unitsInTower.length === 0) {
    salesStackingPlanContainer.innerHTML = `
      <div style="padding: 32px; text-align: center; color: #64748b;">
        No units match the selected tower and filters.
      </div>
    `;
    return;
  }

  // Group by level / storey
  const unitsByStorey: Map<string, UnitItem[]> = new Map();
  for (const u of unitsInTower) {
    if (!unitsByStorey.has(u.storey)) {
      unitsByStorey.set(u.storey, []);
    }
    unitsByStorey.get(u.storey)!.push(u);
  }

  // Sort storeys descending (top floor at top)
  const sortedStoreys = Array.from(unitsByStorey.keys()).sort((a, b) => {
    const numA = parseInt(a.replace(/\D/g, "") || "0", 10);
    const numB = parseInt(b.replace(/\D/g, "") || "0", 10);
    return numB - numA;
  });

  const planWrapper = document.createElement("div");
  planWrapper.style.display = "flex";
  planWrapper.style.flexDirection = "column";
  planWrapper.style.gap = "6px";
  planWrapper.style.padding = "4px";

  for (const storey of sortedStoreys) {
    const rowUnits = unitsByStorey.get(storey)!;
    // Sort units by sort_key
    rowUnits.sort((a, b) => (a.sort_key || a.unit_key).localeCompare(b.sort_key || b.unit_key));

    const row = document.createElement("div");
    row.style.display = "flex";
    row.style.alignItems = "center";
    row.style.gap = "6px";

    const label = document.createElement("div");
    label.style.width = "140px";
    label.style.fontSize = "11px";
    label.style.fontWeight = "600";
    label.style.color = "#94a3b8";
    label.style.overflow = "hidden";
    label.style.textOverflow = "ellipsis";
    label.style.whiteSpace = "nowrap";
    label.textContent = storey;
    label.title = storey;
    row.appendChild(label);

    const cellsContainer = document.createElement("div");
    cellsContainer.style.display = "flex";
    cellsContainer.style.flexWrap = "wrap";
    cellsContainer.style.gap = "6px";
    cellsContainer.style.flex = "1";

    for (const u of rowUnits) {
      const cell = document.createElement("button");
      cell.className = "app-btn stacking-unit-cell";
      cell.setAttribute("data-unit-key", u.unit_key);
      cell.style.padding = "4px 8px";
      cell.style.fontSize = "11px";
      cell.style.fontWeight = "600";
      cell.style.borderRadius = "4px";
      cell.style.cursor = "pointer";
      cell.style.display = "flex";
      cell.style.flexDirection = "column";
      cell.style.alignItems = "center";
      cell.style.minWidth = "64px";
      cell.style.transition = "transform 0.1s, box-shadow 0.1s";

      cell.style.backgroundColor = statusColor(u.status);
      cell.style.color = u.status === "no_status" ? "#0f172a" : "#ffffff";
      cell.setAttribute("data-status", u.status);
      cell.style.border = selectedUnit?.unit_key === u.unit_key ? "2px solid #ffffff" : "1px solid rgba(0,0,0,0.2)";

      cell.innerHTML = `
        <span style="font-size: 11px;">${escapeHtml(u.unit_key)}</span>
        <span style="font-size: 9px; opacity: 0.9;">${escapeHtml(u.unit_type)}</span>
      `;
      cell.title = `${u.unit_key} (${u.unit_type}) - ${statusLabel(u.status).toUpperCase()} - ${u.total_area.toFixed(1)} m²` +
        (u.member_element_guids.length ? "" : " - no room geometry");

      cell.addEventListener("click", () => {
        selectUnit(u, true);
      });

      cellsContainer.appendChild(cell);
    }

    row.appendChild(cellsContainer);
    planWrapper.appendChild(row);
  }

  salesStackingPlanContainer.appendChild(planWrapper);
}

export async function selectUnit(unit: UnitItem | string, flyTo: boolean = true): Promise<void> {
  const projectId = currentProjectIdGetter();
  if (!projectId) return;

  let uObj: UnitItem | null = null;
  if (typeof unit === "string") {
    try {
      uObj = await getSingleUnit(projectId, unit);
    } catch (_) {
      uObj = allUnits.find((u) => u.unit_key === unit) || null;
    }
  } else {
    uObj = unit;
  }

  if (!uObj) return;
  if (previewStatus && previewStatus.has(uObj.unit_key)) uObj = { ...uObj, status: previewStatus.get(uObj.unit_key)! };
  selectedUnit = uObj;

  // Open & populate Unit Card
  if (salesUnitCard) {
    salesUnitCard.style.display = "block";
    updateSunHoursForSelectedUnit();
  }

  if (salesUnitCardKey) salesUnitCardKey.textContent = uObj.unit_key;
  if (salesUnitCardStatus) {
    salesUnitCardStatus.textContent = statusLabel(uObj.status).toUpperCase();
    salesUnitCardStatus.style.backgroundColor = statusColor(uObj.status);
    salesUnitCardStatus.style.color = uObj.status === "no_status" ? "#0f172a" : "#fff";
  }

  if (salesUnitCardType) salesUnitCardType.textContent = uObj.unit_type;
  if (salesUnitCardLocation) salesUnitCardLocation.textContent = `${uObj.building} · ${uObj.storey}`;
  if (salesUnitCardAreas) {
    const internalMissing = uObj.internal_area === 0 || (uObj.source_note || "").includes("area unknown");
    salesUnitCardAreas.textContent = internalMissing
      ? `Internal: not in the model (rooms without area in Revit) · Balcony: ${uObj.balcony_area.toFixed(1)} m²`
      : `Internal: ${uObj.internal_area.toFixed(1)} m² · Balcony: ${uObj.balcony_area.toFixed(1)} m² · Total: ${uObj.total_area.toFixed(1)} m²`;
  }

  // Price visibility
  const role = currentUserRoleGetter();
  const isViewer = role === "viewer";
  if (salesUnitCardPriceRow) {
    if (isViewer || uObj.price === null || uObj.price === undefined) {
      salesUnitCardPriceRow.style.display = "none";
    } else {
      salesUnitCardPriceRow.style.display = "flex";
      if (salesUnitCardPrice) {
        salesUnitCardPrice.textContent = `${uObj.price.toLocaleString()} ${uObj.currency || "AED"}`;
      }
    }
  }

  const walkBtn = document.getElementById("sales-card-walk-btn") as HTMLButtonElement | null;
  if (walkBtn) {
    const has = !!(uObj.member_element_guids && uObj.member_element_guids.length);
    walkBtn.disabled = !has;
    walkBtn.title = has ? "Stand inside this unit at eye level and walk around" : "No room geometry for this unit (Excel schedule only)";
    for (const id of ["sales-card-fly-unit-btn", "sales-card-record-btn"]) {
      const b = document.getElementById(id) as HTMLButtonElement | null;
      if (b) b.disabled = !has;
    }
  }

  // View
  if (salesUnitCardViewRow) {
    if (uObj.view) {
      salesUnitCardViewRow.style.display = "flex";
      if (salesUnitCardView) salesUnitCardView.textContent = uObj.view;
    } else {
      salesUnitCardViewRow.style.display = "none";
    }
  }

  // Notes visibility
  if (salesUnitCardNotesRow) {
    if (isViewer || !uObj.notes) {
      salesUnitCardNotesRow.style.display = "none";
    } else {
      salesUnitCardNotesRow.style.display = "flex";
      if (salesUnitCardNotes) salesUnitCardNotes.textContent = uObj.notes;
    }
  }

  // Source Note (e.g. inferred from floor 3 layout, no room geometry)
  if (salesUnitCardSourceNote) {
    salesUnitCardSourceNote.textContent = uObj.source_note || uObj.key_source;
  }

  // Highlight selected cell in stacking plan
  const cells = document.querySelectorAll(".stacking-unit-cell");
  cells.forEach((c) => {
    const k = c.getAttribute("data-unit-key");
    if (k === uObj?.unit_key) {
      (c as HTMLElement).style.outline = "3px solid #ffffff";
    } else {
      (c as HTMLElement).style.outline = "none";
    }
  });

  // Select its rooms in 3D (selection = first room, all rooms highlighted), then fly there keeping context
  if (activeViewer) {
    await activeViewer.selectUnitInScene(uObj);
    if (flyTo) await activeViewer.flyToUnit(uObj);
  }
  selectDone = { count: selectDone.count + 1, key: uObj.unit_key };
}

export async function handleUrlShareableUnit(unitKey: string): Promise<void> {
  const projectId = currentProjectIdGetter();
  if (!projectId || !unitKey || sharedUnitHandled) return;
  sharedUnitHandled = true;

  await openSalesModal();
  await selectUnit(unitKey, true);
}

async function openAvailabilityModal(): Promise<void> {
  const projectId = currentProjectIdGetter();
  if (!projectId || !availabilityModal) return;

  availabilityModal.style.display = "flex";

  const exportBtn = document.getElementById("availability-export-btn") as HTMLAnchorElement | null;
  if (exportBtn) {
    exportBtn.href = getAvailabilityExportUrl(projectId);
  }

  const tbody = document.getElementById("availability-table-body");
  if (tbody) {
    tbody.innerHTML = `<tr><td colspan="11" style="padding: 24px; text-align: center; color: #64748b;">Loading matrix...</td></tr>`;
  }

  try {
    const matrix: AvailabilityResponse = await getAvailabilityMatrix(projectId);
    if (!tbody) return;
    tbody.innerHTML = "";

    const role = currentUserRoleGetter();
    const canSeePrice = role !== "viewer";

    for (const r of matrix.rows) {
      const tr = document.createElement("tr");
      tr.style.borderBottom = "1px solid var(--border-color)";
      tr.innerHTML = `
        <td style="padding: 6px; font-weight: 500; color: #fff;">${escapeHtml(r.building)}</td>
        <td style="padding: 6px; color: #94a3b8;">${escapeHtml(r.unit_type)}</td>
        <td style="padding: 6px; text-align: right; color: #22c55e;">${r.available}</td>
        <td style="padding: 6px; text-align: right; color: #f59e0b;">${r.reserved}</td>
        <td style="padding: 6px; text-align: right; color: #3b82f6;">${r.sold}</td>
        <td style="padding: 6px; text-align: right; color: #6b7280;">${r.blocked}</td>
        <td style="padding: 6px; text-align: right; color: #e2e8f0;">${r.no_status ?? 0}</td>
        <td style="padding: 6px; text-align: right; font-weight: 600; color: #fff;">${r.total}</td>
        <td style="padding: 6px; text-align: right; font-family: monospace;">${r.internal_area.toFixed(1)}</td>
        <td style="padding: 6px; text-align: right; font-family: monospace;">${r.total_area.toFixed(1)}</td>
        ${canSeePrice ? `<td style="padding: 6px; text-align: right; font-family: monospace; color: #4ade80;">${r.total_price != null ? r.total_price.toLocaleString() : "--"}</td>` : ""}
      `;
      tbody.appendChild(tr);
    }
  } catch (err: any) {
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="11" style="padding: 24px; text-align: center; color: #ef4444;">Failed to load matrix: ${escapeHtml(err.message)}</td></tr>`;
    }
  }
}

async function handleScheduleUpload(file: File): Promise<void> {
  const projectId = currentProjectIdGetter();
  if (!projectId) return;

  try {
    const res = await uploadUnitSchedule(projectId, file);
    alert(`Schedule Merged Successfully!\nTotal Rows: ${res.rows_total}\nAdded Excel-only: ${res.added_excel_only_count}\nOverridden Inferred: ${res.overridden_inferred_count}\nConflicts Preserved: ${res.conflicts_count}\nRejected <FILL rows: ${res.rejected_count}`);
    await loadUnits();
  } catch (err: any) {
    alert(`Failed to merge schedule: ${err.message}`);
  }
}

function openCommercialModal(): void {
  if (commercialModal) {
    commercialModal.style.display = "flex";
    const rep = document.getElementById("commercial-import-report");
    if (rep) rep.innerHTML = "";
  }
}

function setupCommercialImportModalHandlers(): void {
  const previewBtn = document.getElementById("commercial-preview-btn") as HTMLButtonElement | null;
  const commitBtn = document.getElementById("commercial-commit-btn") as HTMLButtonElement | null;
  const reportContainer = document.getElementById("commercial-import-report");

  previewBtn?.addEventListener("click", async () => {
    const file = commercialFileInput?.files?.[0];
    const pid = currentProjectIdGetter();
    if (!file || !pid) {
      if (reportContainer) reportContainer.innerHTML = "<div role='alert' style='color: #fca5a5;'>Choose a CSV or Excel file first.</div>";
      commercialFileInput?.focus();
      return;
    }
    if (reportContainer) reportContainer.innerHTML = "<div style='color: #94a3b8;'>Running in-memory preview validation...</div>";

    try {
      const rep: CommercialImportReport = await importCommercialData(pid, file, "preview");
      renderCommercialReport(rep, "preview");
      previewStatus = new Map((rep.preview_rows || []).map((r) => [r.unit_key, r.status]));
      await loadUnits(); // colours and counts show the preview; nothing is saved
    } catch (err: any) {
      if (reportContainer) reportContainer.innerHTML = `<div style='color: #ef4444;'>Preview failed: ${escapeHtml(err.message)}</div>`;
    }
  });

  commitBtn?.addEventListener("click", async () => {
    const file = commercialFileInput?.files?.[0];
    const pid = currentProjectIdGetter();
    if (!file || !pid) {
      if (reportContainer) reportContainer.innerHTML = "<div role='alert' style='color: #fca5a5;'>Choose a CSV or Excel file first.</div>";
      commercialFileInput?.focus();
      return;
    }
    if (reportContainer) reportContainer.innerHTML = "<div style='color: #94a3b8;'>Committing commercial data to database...</div>";

    try {
      const rep: CommercialImportReport = await importCommercialData(pid, file, "commit");
      renderCommercialReport(rep, "commit");
      previewStatus = null;
      await loadUnits();
    } catch (err: any) {
      if (reportContainer) reportContainer.innerHTML = `<div style='color: #ef4444;'>Commit failed: ${escapeHtml(err.message)}</div>`;
    }
  });
}

function renderCommercialReport(rep: CommercialImportReport, mode: string): void {
  const container = document.getElementById("commercial-import-report");
  if (!container) return;

  const isPreview = mode === "preview";
  container.innerHTML = `
    <div style="background: rgba(15, 23, 42, 0.6); border: 1px solid var(--border-color); border-radius: 6px; padding: 12px; margin-top: 10px;">
      <div style="font-weight: 600; color: ${isPreview ? "#38bdf8" : "#4ade80"}; font-size: 13px; margin-bottom: 8px;">
        ${isPreview ? "🔍 In-Memory Preview Report (Zero Database Writes)" : "✅ Commercial Data Committed Successfully"}
      </div>
      <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; font-size: 11px;">
        <div style="background: #1e293b; padding: 6px; border-radius: 4px;">Total Rows: <strong>${rep.rows_total}</strong></div>
        <div style="background: #1e293b; padding: 6px; border-radius: 4px;">Valid Rows: <strong>${rep.rows_valid}</strong></div>
        <div style="background: #1e293b; padding: 6px; border-radius: 4px;">Errors/Unknown: <strong>${rep.rows_error}</strong></div>
        <div style="background: #1e293b; padding: 6px; border-radius: 4px;">SHA256: <code>${rep.file_sha256?.slice(0, 8)}...</code></div>
      </div>
      <div style="font-size: 11px; color: #94a3b8;">
        Status Breakdown:
        Available: <strong>${rep.status_counts?.available || 0}</strong> ·
        Reserved: <strong>${rep.status_counts?.reserved || 0}</strong> ·
        Sold: <strong>${rep.status_counts?.sold || 0}</strong> ·
        Blocked: <strong>${rep.status_counts?.blocked || 0}</strong>
      </div>
      ${rep.invalid_statuses && rep.invalid_statuses.length > 0 ? `
        <div style="margin-top: 8px; font-size: 11px; color: #f87171;">
          ✖ Rows with an invalid or empty status (not imported): ${rep.invalid_statuses.length}
        </div>` : ""}
      ${rep.duplicate_keys && rep.duplicate_keys.length > 0 ? `
        <div style="margin-top: 8px; font-size: 11px; color: #f87171;">
          ✖ Duplicate unit keys (later rows ignored): ${escapeHtml(rep.duplicate_keys.slice(0, 10).join(", "))}
        </div>` : ""}
      ${rep.unknown_keys && rep.unknown_keys.length > 0 ? `
        <div style="margin-top: 8px; font-size: 11px; color: #f59e0b;">
          ⚠️ Unknown unit keys (not imported) (${rep.unknown_keys.length}): ${escapeHtml(rep.unknown_keys.slice(0, 10).join(", "))}
        </div>
      ` : ""}
    </div>
  `;
}

function escapeHtml(str: string): string {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

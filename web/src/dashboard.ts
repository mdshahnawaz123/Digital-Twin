/**
 * Masterplan Twin - Phase M1: Executive Management Dashboard.
 *
 * Interactive docked dashboard displaying trusted KPIs across:
 * - Units & typologies
 * - Sales progress & commercial values (role-governed)
 * - Gross Areas (Revit Areas vs Rooms, strictly kept separate)
 * - Model health scores and open BCF issues
 * - Freshness and data completeness gaps
 * - Tower drill-down linked to 3D model isolation & camera framing
 * - Append-only snapshot history & trend visualization
 * - Multi-sheet Excel and single-page A4 PDF downloads
 */

import {
  getProjectKPIs,
  getProjectKPIHistory,
  triggerKPISnapshot,
  getKPIExcelExportUrl,
  getKPIPDFExportUrl,
} from "./api";
import type {
  ProjectKPIResponse,
  KPIHistoryItem,
  KPITowerItem,
} from "./types";
import type { MasterplanViewer } from "./viewer";
import { openDock, requireProject } from "./ui";

export interface DashboardDeps {
  getProjectId: () => number | null;
  getViewer: () => MasterplanViewer | null;
  getUserRole: () => string | null;
  showStatusPill: (msg: string, timeoutMs?: number) => void;
}

let deps: DashboardDeps;
let dashboardModal: HTMLElement | null = null;
let activeTower: string = "";
let activeStorey: string = "";

function escapeHtml(str: string): string {
  return str.replace(/[&<>"']/g, (m) => {
    switch (m) {
      case "&": return "&amp;";
      case "<": return "&lt;";
      case ">": return "&gt;";
      case '"': return "&quot;";
      case "'": return "&#039;";
      default: return m;
    }
  });
}

export function setupDashboardHandlers(injectedDeps: DashboardDeps): void {
  deps = injectedDeps;

  dashboardModal = document.getElementById("dashboard-modal");
  const toggleMenuBtn = document.getElementById("toggle-dashboard-menu-btn");
  const toggleBtn = document.getElementById("toggle-dashboard-btn");
  const closeBtn = document.getElementById("close-dashboard-btn");
  const resetBtn = document.getElementById("kpi-reset-filter-btn");
  const towerSelect = document.getElementById("kpi-tower-select") as HTMLSelectElement | null;
  const storeySelect = document.getElementById("kpi-storey-select") as HTMLSelectElement | null;
  const snapshotBtn = document.getElementById("kpi-take-snapshot-btn");

  toggleMenuBtn?.addEventListener("click", () => openDashboardModal());
  toggleBtn?.addEventListener("click", () => openDashboardModal());
  closeBtn?.addEventListener("click", () => closeDashboardModal());

  towerSelect?.addEventListener("change", async () => {
    activeTower = towerSelect.value;
    await applyFilterAndDrillDown(activeTower, activeStorey);
  });

  storeySelect?.addEventListener("change", async () => {
    activeStorey = storeySelect.value;
    await applyFilterAndDrillDown(activeTower, activeStorey);
  });

  resetBtn?.addEventListener("click", async () => {
    activeTower = "";
    activeStorey = "";
    if (towerSelect) towerSelect.value = "";
    if (storeySelect) storeySelect.value = "";
    const v = deps.getViewer();
    if (v) {
      await v.showAll();
      await v.fitAll();
    }
    await reloadKPIs();
  });

  snapshotBtn?.addEventListener("click", async () => {
    const pid = deps.getProjectId();
    if (!pid) return;
    try {
      if (snapshotBtn) snapshotBtn.textContent = "⏳ Saving...";
      const res = await triggerKPISnapshot(pid);
      deps.showStatusPill(`KPI Snapshot saved (#${res.snapshot_id})`, 3000);
      await reloadHistory();
    } catch (err: any) {
      alert("Failed to create snapshot: " + err.message);
    } finally {
      if (snapshotBtn) snapshotBtn.textContent = "📸 Take Snapshot";
    }
  });
}

export async function openDashboardModal(): Promise<void> {
  const pid = deps.getProjectId();
  if (!dashboardModal || !requireProject(pid)) return;

  openDock("dashboard-modal");
  dashboardModal.style.display = "flex";
  activeTower = "";
  activeStorey = "";

  const towerSelect = document.getElementById("kpi-tower-select") as HTMLSelectElement | null;
  const storeySelect = document.getElementById("kpi-storey-select") as HTMLSelectElement | null;
  if (towerSelect) towerSelect.value = "";
  if (storeySelect) storeySelect.value = "";

  await reloadKPIs();
  await reloadHistory();
}

export function closeDashboardModal(): void {
  if (dashboardModal) dashboardModal.style.display = "none";
}

async function reloadKPIs(): Promise<void> {
  const pid = deps.getProjectId();
  if (!pid) return;

  try {
    const data = await getProjectKPIs(pid, activeTower || undefined, activeStorey || undefined);
    renderDashboardUI(data);
  } catch (err: any) {
    console.error("Failed to load KPIs:", err);
    deps.showStatusPill("Could not load KPIs: " + err.message, 4000);
  }
}

async function reloadHistory(): Promise<void> {
  const pid = deps.getProjectId();
  if (!pid) return;

  try {
    const hist = await getProjectKPIHistory(pid, "sold_pct", activeTower || undefined);
    renderTrendSection(hist);
  } catch (err: any) {
    console.warn("Could not load KPI history:", err);
  }
}

async function applyFilterAndDrillDown(tower: string, storey: string): Promise<void> {
  await reloadKPIs();

  const v = deps.getViewer();
  if (!v) return;

  if (tower) {
    // Locate model for this tower
    const models = Array.from(v.loadedModels.values());
    const matchedModel = models.find((info) => {
      const fn = (info.record.filename || "").toLowerCase();
      const tLower = tower.toLowerCase();
      return fn.includes(tLower) || tLower.includes(fn.replace(".ifc", ""));
    });

    if (matchedModel) {
      await v.isolateModel(matchedModel.record.id);
      await v.flyToModel(matchedModel.record.id);
      deps.showStatusPill(`Drill-down: Isolated ${tower}`, 2500);
    }
  } else if (!storey) {
    await v.showAll();
    await v.fitAll();
  }
}

function renderDashboardUI(kpi: ProjectKPIResponse): void {
  const s = kpi.summary;
  const role = deps.getUserRole();
  const isViewer = role === "viewer";

  // 1. Metric Cards
  const uTotal = document.getElementById("kpi-total-units");
  const uSold = document.getElementById("kpi-sold-units");
  const uSoldPct = document.getElementById("kpi-sold-pct");
  const uSoldBar = document.getElementById("kpi-sold-bar") as HTMLElement | null;
  const uAvail = document.getElementById("kpi-avail-units");
  const uArea = document.getElementById("kpi-saleable-area");
  const valCard = document.getElementById("kpi-value-card");
  const valTotal = document.getElementById("kpi-total-value");
  const gfaArea = document.getElementById("kpi-gfa-area");
  const roomsArea = document.getElementById("kpi-rooms-area");
  const healthScore = document.getElementById("kpi-health-score");
  const openIssues = document.getElementById("kpi-open-issues");

  if (uTotal) uTotal.textContent = String(s.total_units);
  if (uSold) uSold.textContent = `${s.sold_units} sold`;
  if (uSoldPct) uSoldPct.textContent = `${s.sold_pct}%`;
  if (uSoldBar) uSoldBar.style.width = `${Math.min(100, Math.max(0, s.sold_pct))}%`;
  if (uAvail) uAvail.textContent = String(s.available_units);
  if (uArea) uArea.textContent = `${s.total_saleable_area_m2.toLocaleString()} m²`;

  // Value Card (Hidden for viewers or when absent)
  if (valCard) {
    if (isViewer || s.total_value === undefined || s.total_value === null) {
      valCard.style.display = "none";
    } else {
      valCard.style.display = "flex";
      if (valTotal) valTotal.textContent = `${s.total_value.toLocaleString()} ${s.currency || "AED"}`;
    }
  }

  // Areas
  if (gfaArea) gfaArea.textContent = `${s.total_areas_gfa_m2.toLocaleString()} m² (${s.total_areas_count})`;
  if (roomsArea) roomsArea.textContent = `${s.total_rooms_area_m2.toLocaleString()} m² (${s.total_rooms_count})`;

  // Health & Quality
  if (healthScore) {
    healthScore.textContent = `${s.model_health_score} / 100`;
    const scoreColor = s.model_health_score >= 90 ? "#22c55e" : s.model_health_score >= 75 ? "#f59e0b" : "#ef4444";
    healthScore.style.color = scoreColor;
  }
  if (openIssues) openIssues.textContent = `${s.open_issues_count} active issues`;

  // 2. Populate Dropdowns (if not already populated)
  populateFilterDropdowns(kpi);

  // 3. Render Towers Table with Drill-down
  renderTowersTable(kpi.units.by_tower, isViewer);

  // 4. Render Data Gaps Box
  renderDataGapsBox(kpi);

  // 5. Update Export Links
  const pid = kpi.project_id;
  const xlBtn = document.getElementById("kpi-export-excel-btn") as HTMLAnchorElement | null;
  const pdfBtn = document.getElementById("kpi-export-pdf-btn") as HTMLAnchorElement | null;
  if (xlBtn) xlBtn.href = getKPIExcelExportUrl(pid, activeTower, activeStorey);
  if (pdfBtn) pdfBtn.href = getKPIPDFExportUrl(pid, activeTower, activeStorey);
}

function populateFilterDropdowns(kpi: ProjectKPIResponse): void {
  const towerSelect = document.getElementById("kpi-tower-select") as HTMLSelectElement | null;
  const storeySelect = document.getElementById("kpi-storey-select") as HTMLSelectElement | null;

  if (towerSelect && towerSelect.options.length <= 1) {
    const towers = kpi.units.by_tower.map((t) => t.building).filter(Boolean);
    towerSelect.innerHTML = '<option value="">All Towers & Buildings</option>' +
      towers.map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join("");
    towerSelect.value = activeTower;
  }

  if (storeySelect && storeySelect.options.length <= 1) {
    const storeys = kpi.areas.rooms.by_storey.map((s) => s.storey).filter(Boolean);
    storeySelect.innerHTML = '<option value="">All Levels</option>' +
      storeys.map((st) => `<option value="${escapeHtml(st)}">${escapeHtml(st)}</option>`).join("");
    storeySelect.value = activeStorey;
  }
}

function renderTowersTable(towers: KPITowerItem[], isViewer: boolean): void {
  const tbody = document.getElementById("kpi-towers-table-body");
  if (!tbody) return;

  if (towers.length === 0) {
    tbody.innerHTML = `<tr><td colspan="${isViewer ? 7 : 8}" style="padding: 16px; text-align: center; color: #64748b;">No towers match current filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = "";
  for (const t of towers) {
    const tr = document.createElement("tr");
    tr.style.borderBottom = "1px solid var(--border-color)";
    tr.style.cursor = "pointer";
    tr.className = "kpi-tower-row";
    if (activeTower === t.building) {
      tr.style.backgroundColor = "rgba(14, 165, 233, 0.15)";
    }

    const valCell = isViewer
      ? ""
      : `<td style="padding: 8px; text-align: right; font-size: 11px; color: #94a3b8;">${t.value ? t.value.toLocaleString() + " AED" : "--"}</td>`;

    tr.innerHTML = `
      <td style="padding: 8px; font-weight: 600; color: #f8fafc; font-size: 12px;">
        <span class="kpi-drill-pill" style="cursor: pointer; text-decoration: underline;" title="Click to isolate and frame in 3D">
          🏢 ${escapeHtml(t.building)}
        </span>
      </td>
      <td style="padding: 8px; text-align: right; font-size: 11px;">${t.count}</td>
      <td style="padding: 8px; text-align: right; font-size: 11px; color: #94a3b8;">${t.total_area_m2.toLocaleString()} m²</td>
      <td style="padding: 8px; text-align: right; font-size: 11px; color: #22c55e;">${t.available}</td>
      <td style="padding: 8px; text-align: right; font-size: 11px; color: #3b82f6;">${t.sold}</td>
      <td style="padding: 8px; text-align: right; font-size: 11px; color: #6b7280;">${t.blocked}</td>
      <td style="padding: 8px; text-align: right; font-size: 11px;">
        <div style="display: flex; align-items: center; justify-content: flex-end; gap: 6px;">
          <div style="width: 50px; height: 6px; background: rgba(255,255,255,0.1); border-radius: 3px; overflow: hidden;">
            <div style="width: ${Math.min(100, t.sold_pct)}%; height: 100%; background: #3b82f6;"></div>
          </div>
          <span style="font-size: 10px; font-weight: 600; color: #38bdf8;">${t.sold_pct}%</span>
        </div>
      </td>
      ${valCell}
    `;

    tr.addEventListener("click", async () => {
      activeTower = t.building;
      const towerSelect = document.getElementById("kpi-tower-select") as HTMLSelectElement | null;
      if (towerSelect) towerSelect.value = activeTower;
      await applyFilterAndDrillDown(activeTower, activeStorey);
    });

    tbody.appendChild(tr);
  }
}

function renderDataGapsBox(kpi: ProjectKPIResponse): void {
  const box = document.getElementById("kpi-data-gaps-box");
  if (!box) return;

  const missingCount = kpi.summary.missing_data_count || 0;
  const ks = kpi.units.key_source_breakdown || {};
  const inferredCount = ks["model-inferred"]?.count || 0;
  const excelCount = ks["excel"]?.count || 0;

  let notesHtml = "";
  if (inferredCount > 0) {
    notesHtml += `<li style="margin-bottom: 4px;">• <strong>Tower 5:</strong> ${inferredCount} residential units inferred from Floor 3 geometric layout.</li>`;
  }
  if (excelCount > 0) {
    notesHtml += `<li style="margin-bottom: 4px;">• <strong>Excel Schedules:</strong> ${excelCount} units lack 3D room geometry in IFC models and use schedule geometry.</li>`;
  }
  if (missingCount === 0 && inferredCount === 0 && excelCount === 0) {
    notesHtml += `<li>• All sellable units have explicit model room numbers and geometry.</li>`;
  }

  box.innerHTML = `
    <div style="font-size: 11px; font-weight: 600; color: #f59e0b; margin-bottom: 4px; display: flex; align-items: center; gap: 6px;">
      <span>⚠️ Data Completeness & Handover Notes:</span>
      <span style="background: rgba(245, 158, 11, 0.2); padding: 1px 6px; border-radius: 3px; font-size: 10px;">${missingCount} gaps flagged</span>
    </div>
    <ul style="margin: 0; padding-left: 14px; font-size: 10.5px; color: #cbd5e1; line-height: 1.4;">
      ${notesHtml}
    </ul>
  `;
}

function renderTrendSection(hist: KPIHistoryItem[]): void {
  const container = document.getElementById("kpi-trend-container");
  if (!container) return;

  if (hist.length === 0) {
    container.innerHTML = `<div style="padding: 12px; text-align: center; color: #64748b; font-size: 11px;">No historical snapshots taken yet. Snapshots record automatically upon commercial commit or register rebuild.</div>`;
    return;
  }

  let pointsHtml = "";
  for (const h of hist) {
    const dStr = h.taken_at ? new Date(h.taken_at).toLocaleDateString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
    pointsHtml += `
      <div style="display: flex; flex-direction: column; align-items: center; gap: 4px; flex-shrink: 0;">
        <span style="font-size: 10px; font-weight: 700; color: #38bdf8;">${h.value}%</span>
        <div style="width: 14px; height: ${Math.max(12, Math.round(h.value * 0.8))}px; background: #0284c7; border-radius: 2px;"></div>
        <span style="font-size: 9px; color: #94a3b8; white-space: nowrap;">${escapeHtml(h.reason)}</span>
        <span style="font-size: 8px; color: #64748b; white-space: nowrap;">${dStr}</span>
      </div>
    `;
  }

  container.innerHTML = `
    <div style="display: flex; align-items: flex-end; gap: 16px; overflow-x: auto; padding: 8px 4px;">
      ${pointsHtml}
    </div>
  `;
}

/**
 * Masterplan Twin - Phase D1: Data Completion & Model Health Workflow.
 *
 * Displays traffic-light status per model:
 * - Green: Rooms present & numbered, coordinates verified
 * - Amber: Partially complete, inferred/excel units
 * - Red: Missing rooms, unnumbered spaces, misplaced coordinates
 * Provides direct download of in-memory unit schedule template
 * and direct links to REVIT_ROOM_EXPORT_CHECKLIST.md sections.
 */

import { getProjectDataHealth, getScheduleTemplateUrl } from "./api";
import type { ModelDataHealth } from "./types";
import type { MasterplanViewer } from "./viewer";

export interface HealthDeps {
  getProjectId: () => number | null;
  getViewer: () => MasterplanViewer | null;
  showStatusPill: (msg: string, timeoutMs?: number) => void;
}

let deps: HealthDeps;
let healthModal: HTMLElement | null = null;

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

export function setupHealthHandlers(injectedDeps: HealthDeps): void {
  deps = injectedDeps;
  healthModal = document.getElementById("health-modal");

  const toggleMenuBtn = document.getElementById("toggle-health-menu-btn");
  const closeBtn = document.getElementById("close-health-btn");

  toggleMenuBtn?.addEventListener("click", () => openHealthModal());
  closeBtn?.addEventListener("click", () => closeHealthModal());
}

export async function openHealthModal(): Promise<void> {
  const pid = deps.getProjectId();
  if (!pid || !healthModal) return;

  healthModal.style.display = "flex";

  const templateBtn = document.getElementById("health-download-template-btn") as HTMLAnchorElement | null;
  if (templateBtn) {
    templateBtn.href = getScheduleTemplateUrl(pid);
  }

  await reloadDataHealth();
}

export function closeHealthModal(): void {
  if (healthModal) healthModal.style.display = "none";
}

async function reloadDataHealth(): Promise<void> {
  const pid = deps.getProjectId();
  if (!pid) return;

  const tbody = document.getElementById("health-table-body");
  if (tbody) {
    tbody.innerHTML = '<tr><td colspan="7" style="padding: 20px; text-align: center; color: #94a3b8;">Loading model health audits...</td></tr>';
  }

  try {
    const data = await getProjectDataHealth(pid);
    renderHealthUI(data);
  } catch (err: any) {
    console.error("Failed to load data health:", err);
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="7" style="padding: 20px; text-align: center; color: #ef4444;">Error loading data health: ${escapeHtml(err.message)}</td></tr>`;
    }
    deps.showStatusPill("Could not load data health: " + err.message, 4000);
  }
}

function renderHealthUI(items: ModelDataHealth[]): void {
  const tbody = document.getElementById("health-table-body");
  if (!tbody) return;

  const greenCount = items.filter((i) => i.status === "green").length;
  const amberCount = items.filter((i) => i.status === "amber").length;
  const redCount = items.filter((i) => i.status === "red").length;

  const gPill = document.getElementById("health-green-count");
  const aPill = document.getElementById("health-amber-count");
  const rPill = document.getElementById("health-red-count");
  const tPill = document.getElementById("health-total-count");

  if (gPill) gPill.textContent = String(greenCount);
  if (aPill) aPill.textContent = String(amberCount);
  if (rPill) rPill.textContent = String(redCount);
  if (tPill) tPill.textContent = String(items.length);

  if (items.length === 0) {
    tbody.innerHTML = '<tr><td colspan="7" style="padding: 20px; text-align: center; color: #94a3b8;">No models found in this project.</td></tr>';
    return;
  }

  tbody.innerHTML = "";

  for (const m of items) {
    const tr = document.createElement("tr");
    tr.style.borderBottom = "1px solid var(--border-color)";
    tr.className = "health-model-row";

    // Status badge
    const palette: Record<string, [string, string, string]> = {
      green: ["#22c55e", "rgba(34, 197, 94, 0.15)", "🟢"],
      amber: ["#f59e0b", "rgba(245, 158, 11, 0.15)", "🟡"],
      grey: ["#94a3b8", "rgba(148, 163, 184, 0.15)", "⚪"], // rooms but no sellable units (non-residential)
      red: ["#ef4444", "rgba(239, 68, 68, 0.15)", "🔴"],
    };
    const [badgeColor, badgeBg, badgeIcon] = palette[m.status] || palette.red;

    // Coordinates pill
    const coordPill = m.coordinates_ok
      ? '<span style="color: #22c55e; font-size: 10px;">✓ Placed</span>'
      : '<span style="color: #ef4444; font-weight: 600; font-size: 10px;" title="Paired distance >300m">⚠️ Misplaced</span>';

    // Checklist link
    let checklistHtml = '<span style="color: #64748b; font-size: 10px;">--</span>';
    if (m.checklist_section) {
      checklistHtml = `<a href="docs/reports/REVIT_ROOM_EXPORT_CHECKLIST.md" class="app-btn app-btn-sm" style="font-size: 10px; padding: 2px 6px; text-decoration: none;" target="_blank" title="${escapeHtml(m.checklist_section)}">📋 Checklist</a>`;
    }

    // Progress note
    const noteHtml = m.progress_note
      ? `<div style="font-size: 10px; color: #38bdf8; margin-top: 3px; font-style: italic;">• ${escapeHtml(m.progress_note)}</div>`
      : "";

    tr.innerHTML = `
      <td style="padding: 8px; font-weight: 600; color: #f8fafc; font-size: 11.5px;">
        <span class="health-model-drill" style="cursor: pointer; text-decoration: underline;" title="Click to isolate model in 3D">
          🏢 ${escapeHtml(m.building)}
        </span>
        <div style="font-size: 9.5px; color: #64748b; font-weight: normal; margin-top: 1px;">${escapeHtml(m.filename)} (v${m.version})</div>
      </td>
      <td style="padding: 8px; text-align: center;">
        <span style="display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 4px; font-size: 10.5px; font-weight: 600; color: ${badgeColor}; background: ${badgeBg};">
          <span>${badgeIcon}</span> ${m.status.toUpperCase()}
        </span>
      </td>
      <td style="padding: 8px; font-size: 11px; text-align: right;">
        <div><strong>${m.rooms_count}</strong> rooms</div>
        <div style="font-size: 9.5px; color: ${m.rooms_with_unit_number_pct >= 90 ? "#22c55e" : "#f59e0b"};">${m.rooms_with_unit_number_pct}% with a unit key</div>
      </td>
      <td style="padding: 8px; font-size: 11px; text-align: center;">
        ${coordPill}
      </td>
      <td style="padding: 8px; font-size: 10.5px; text-align: right; color: #94a3b8;">
        <div><strong style="color: #22c55e;">${m.units_explicit}</strong> explicit</div>
        <div><strong style="color: #38bdf8;">${m.units_inferred}</strong> inf / <strong style="color: #f59e0b;">${m.units_excel}</strong> xls</div>
        ${m.units_missing === null || m.units_missing === undefined
          ? `<div style="color: #94a3b8;">${m.units_missing_text}</div>`
          : m.units_missing > 0 ? `<div style="color: #ef4444; font-weight: 600;">${m.units_missing} missing</div>` : ""}
      </td>
      <td style="padding: 8px; font-size: 10.5px; color: #cbd5e1; max-width: 240px;">
        <div>${escapeHtml(m.status_reason)}</div>
        ${noteHtml}
      </td>
      <td style="padding: 8px; text-align: center;">
        ${checklistHtml}
      </td>
    `;

    // Click on model name to isolate in 3D
    const drillSpan = tr.querySelector(".health-model-drill");
    drillSpan?.addEventListener("click", async () => {
      const v = deps.getViewer();
      if (!v) return;
      await v.isolateModel(m.model_id);
      await v.flyToModel(m.model_id);
      deps.showStatusPill(`Isolated ${m.building} (#${m.model_id})`, 2500);
    });

    tbody.appendChild(tr);
  }
}

/**
 * C3: 5D cost panel (Project ▾ → 💰 5D cost; editors and admins only — cost is confidential like prices).
 * Rate sheet template (pre-filled with model quantities) → preview / import → total cost, cost by building and
 * category, and the cash flow (planned cost per month vs earned value from the 4D programme).
 * The panel builds its own markup (no index.html changes).
 */
import { apiErrorMessage, getAuthHeaders } from "./api";
import { openDock, requireProject } from "./ui";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const money = (v: number, cur = "AED") => `${cur} ${Math.round(v).toLocaleString()}`;
const short = (v: number) => (Math.abs(v) >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : Math.abs(v) >= 1e3 ? `${(v / 1e3).toFixed(0)}k` : `${Math.round(v)}`);

export function setupCostPanel(getProjectId: () => number | null, canSeeCost: () => boolean) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-cost-menu-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-cost-menu-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "5D cost: model quantities × your rate sheet, cash flow from the 4D programme (editors only)";
  btn.textContent = "💰 5D cost";
  menu.appendChild(btn);

  const dock = document.createElement("div");
  dock.id = "cost-modal";
  dock.className = "sales-dock";
  dock.style.display = "none";
  dock.innerHTML = `
    <div class="modal-card" style="display: flex; flex-direction: column; height: 100%;">
      <div class="modal-header" style="border-bottom: 1px solid var(--border-color);">
        <h3 style="margin: 0; font-size: 15px; font-weight: 600; color: #fff;">💰 5D cost</h3>
        <button id="close-cost-btn" class="modal-close-btn">×</button>
      </div>
      <div class="cost-body">
        <div class="cost-row">
          <a id="cost-template-link" class="app-btn app-btn-sm" href="#" title="Excel rate sheet, one row per category, with the model's quantities">📄 Rate sheet template</a>
          <input id="cost-file-input" type="file" accept=".xlsx,.xls,.csv" />
          <button id="cost-preview-btn" class="app-btn app-btn-sm">Preview</button>
          <button id="cost-commit-btn" class="app-btn app-btn-sm app-btn-primary">Import</button>
          <a id="cost-export-link" class="app-btn app-btn-sm" href="#" style="display:none">📊 Excel</a>
        </div>
        <div id="cost-status" class="cost-status"></div>
        <div id="cost-content"></div>
      </div>
    </div>`;
  document.body.appendChild(dock);
  const style = document.createElement("style");
  style.textContent = `
    .cost-body { overflow-y: auto; padding: 10px 12px; display: flex; flex-direction: column; gap: 10px; font-size: 12px; color: #e2e8f0; }
    .cost-row { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
    .cost-row a { text-decoration: none; color: #e2e8f0; font-size: 11px; }
    .cost-row input { font-size: 11px; max-width: 190px; }
    .cost-status { color: #94a3b8; min-height: 16px; }
    .cost-total { font-size: 26px; font-weight: 700; color: #fff; }
    .cost-sub { color: #94a3b8; }
    .cost-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 8px; }
    .cost-card { background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 8px 10px; }
    .cost-card b { display: block; font-size: 16px; color: #fff; }
    .cost-table { width: 100%; border-collapse: collapse; }
    .cost-table th, .cost-table td { text-align: left; padding: 4px 6px; border-bottom: 1px solid #1e293b; }
    .cost-table td.n { text-align: right; font-family: monospace; }
    .cost-bar { height: 6px; background: #f59e0b; border-radius: 3px; }`;
  document.head.appendChild(style);
  const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
  const hook: any = ((window as any).__mtCost = { loaded: false, summary: null, cashflow: null });

  const refreshRole = () => { btn.style.display = canSeeCost() ? "" : "none"; };
  refreshRole();
  // the role is known only after sign-in: check again whenever the Project menu opens
  document.getElementById("menu-project-btn")?.addEventListener("click", refreshRole);

  async function download(path: string, fallback: string) {
    const pid = getProjectId();
    if (!pid) return;
    const r = await fetch(`/api/projects/${pid}/${path}`, { headers: getAuthHeaders() });
    if (!r.ok) { $<HTMLElement>("cost-status").textContent = await apiErrorMessage(r, "Download failed"); return; }
    const name = /filename="?([^";]+)"?/.exec(r.headers.get("content-disposition") || "")?.[1] || fallback;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  async function upload(mode: "preview" | "commit") {
    const pid = getProjectId();
    const f = $<HTMLInputElement>("cost-file-input").files?.[0];
    if (!pid || !f) { $<HTMLElement>("cost-status").textContent = "Choose a rate sheet (Excel or CSV) first."; return; }
    const form = new FormData();
    form.append("file", f, f.name);
    $<HTMLElement>("cost-status").textContent = mode === "preview" ? "Checking the rate sheet…" : "Importing…";
    const r = await fetch(`/api/projects/${pid}/cost/rates/import?mode=${mode}`, { method: "POST", body: form, headers: getAuthHeaders() });
    if (!r.ok) { $<HTMLElement>("cost-status").textContent = await apiErrorMessage(r, "Import failed"); return; }
    const rep = await r.json();
    const errs = rep.errors.slice(0, 4).map((e: any) => `row ${e.row}${e.code ? ` (${e.code})` : ""}: ${e.error}`).join("; ");
    $<HTMLElement>("cost-status").textContent = `${mode === "preview" ? "Preview (nothing saved)" : "Imported"}: ${rep.rows_valid} rate lines, ` +
      `total ${money(rep.total_cost)}, ${rep.rows_error} row errors, ${rep.unpriced_elements.toLocaleString()} elements without a rate line, ` +
      `${rep.missing_quantity} without the quantity their line needs${errs ? ` — ${errs}` : ""}`;
    if (mode === "commit") await load(false);
  }

  async function load(resetStatus = true) {
    const pid = getProjectId();
    if (!pid) return;
    hook.loaded = false;
    if (resetStatus) $<HTMLElement>("cost-status").textContent = "Pricing the model…";
    const r = await fetch(`/api/projects/${pid}/cost`, { headers: getAuthHeaders() });
    if (!r.ok) { $<HTMLElement>("cost-status").textContent = await apiErrorMessage(r, "Cost failed"); return; }
    const s = await r.json();
    hook.summary = s;
    const content = $<HTMLElement>("cost-content");
    $<HTMLElement>("cost-export-link").style.display = s.imported ? "" : "none";
    if (!s.imported) {
      content.innerHTML = `<div class="empty-state">No rate sheet yet. Download the <b>📄 Rate sheet template</b> (one row per category, with the model's quantities), fill in the rates (AED per nr / m² / m³ / m), add detail rows if needed, then Preview and Import.</div>`;
      if (resetStatus) $<HTMLElement>("cost-status").textContent = "";
      hook.loaded = true;
      return;
    }
    const cf = await fetch(`/api/projects/${pid}/cost/cashflow`, { headers: getAuthHeaders() });
    const flow = cf.ok ? await cf.json() : null;
    hook.cashflow = flow;
    const max = Math.max(...s.by_building.map((b: any) => b.cost), 1);
    const src = Object.entries(s.quantity_source).map(([k, v]) => `${k} ${(v as number).toLocaleString()}`).join(", ");
    content.innerHTML = `
      <div><div class="cost-sub">Total construction cost (model quantities × rates)</div><div class="cost-total" id="cost-total">${money(s.total_cost, s.currency)}</div>
        <div class="cost-sub">${s.elements_priced.toLocaleString()} of ${s.elements_total.toLocaleString()} elements priced · ${s.unpriced_elements.toLocaleString()} without a rate line · ${s.missing_quantity} missing a quantity · quantities from ${esc(src)}</div></div>
      ${flow ? `<div class="cost-cards">
          <div class="cost-card">Planned to data date<b>${money(flow.planned_to_data_date, flow.currency)}</b></div>
          <div class="cost-card">Earned to data date<b id="cost-earned">${money(flow.earned_to_date, flow.currency)}</b></div>
          <div class="cost-card">Variance<b style="color:${flow.earned_to_date < flow.planned_to_data_date ? "#f87171" : "#4ade80"}">${money(flow.earned_to_date - flow.planned_to_data_date, flow.currency)}</b></div>
          <div class="cost-card">Not in the programme<b>${money(flow.unscheduled_cost, flow.currency)}</b></div></div>
        <div id="cost-chart"></div>` : `<div class="cost-sub">Cash flow: import a construction programme in 🏗️ Construction 4D to spread the cost over time.</div>`}
      <div><b>By building</b><table class="cost-table">${s.by_building.map((b: any) => `<tr><td>${esc(b.building)}</td><td style="width:35%"><div class="cost-bar" style="width:${(100 * b.cost / max).toFixed(1)}%"></div></td><td class="n">${short(b.cost)}</td></tr>`).join("")}</table></div>
      <div><b>By category</b><table class="cost-table">${s.by_category.map((c: any) => `<tr><td>${esc(c.category)}</td><td class="n">${money(c.cost, s.currency)}</td></tr>`).join("")}</table></div>
      <div><b>Rate lines</b><table class="cost-table"><tr><th>Code</th><th>Description</th><th>Qty</th><th>Rate</th><th>Cost</th></tr>${s.lines.map((l: any) => `<tr><td>${esc(l.code)}</td><td>${esc(l.description)}${l.missing_quantity ? ` <span style="color:#f59e0b">(${l.missing_quantity} without ${esc(l.measure)})</span>` : ""}</td><td class="n">${l.quantity.toLocaleString()} ${esc(l.unit)}</td><td class="n">${l.rate.toLocaleString()}</td><td class="n">${short(l.cost)}</td></tr>`).join("")}</table></div>`;
    if (flow) renderChart(flow);
    if (resetStatus) $<HTMLElement>("cost-status").textContent = "";
    hook.loaded = true;
  }

  function renderChart(flow: any) {
    const ms = flow.months as any[];
    if (!ms.length) return;
    const W = 500, H = 190, P = 34;
    const maxBar = Math.max(...ms.map((m) => Math.max(m.planned, m.earned ?? 0)), 1);
    const maxCum = Math.max(flow.scheduled_cost, 1);
    const bw = (W - 2 * P) / ms.length;
    const x = (i: number) => P + i * bw;
    const yb = (v: number) => H - P - (v / maxBar) * (H - 2 * P) * 0.9;
    const yc = (v: number) => H - P - (v / maxCum) * (H - 2 * P);
    const line = (key: string) => ms.filter((m) => m[key] !== null).map((m, i) => `${i ? "L" : "M"}${(x(ms.indexOf(m)) + bw / 2).toFixed(1)},${yc(m[key]).toFixed(1)}`).join(" ");
    const step = Math.ceil(ms.length / 8);
    $<HTMLElement>("cost-chart").innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Monthly cash flow">
      ${ms.map((m, i) => `<rect x="${(x(i) + 1).toFixed(1)}" y="${yb(m.planned).toFixed(1)}" width="${Math.max(bw / 2 - 1, 1).toFixed(1)}" height="${(H - P - yb(m.planned)).toFixed(1)}" fill="#60a5fa" opacity="0.6"><title>${m.month} planned ${Math.round(m.planned).toLocaleString()}</title></rect>` +
        (m.earned !== null ? `<rect x="${(x(i) + bw / 2).toFixed(1)}" y="${yb(m.earned).toFixed(1)}" width="${Math.max(bw / 2 - 1, 1).toFixed(1)}" height="${(H - P - yb(m.earned)).toFixed(1)}" fill="#22c55e" opacity="0.7"><title>${m.month} earned ${Math.round(m.earned).toLocaleString()}</title></rect>` : "")).join("")}
      <path d="${line("planned_cum")}" fill="none" stroke="#60a5fa" stroke-width="2" stroke-dasharray="5 3"/>
      <path d="${line("earned_cum")}" fill="none" stroke="#22c55e" stroke-width="2.5"/>
      ${ms.map((m, i) => (i % step === 0 ? `<text x="${(x(i) + bw / 2).toFixed(1)}" y="${H - P + 12}" fill="#94a3b8" font-size="9" text-anchor="middle">${m.month}</text>` : "")).join("")}
      <text x="${P}" y="12" fill="#60a5fa" font-size="10">▮ planned / month · — — cumulative</text>
      <text x="${P + 220}" y="12" fill="#22c55e" font-size="10">▮ earned / month · —— cumulative</text>
      <text x="${W - P}" y="${yc(maxCum) - 3}" fill="#94a3b8" font-size="9" text-anchor="end">${short(maxCum)}</text></svg>`;
  }

  btn.addEventListener("click", () => {
    if (dock.style.display === "none") {
      if (!requireProject(getProjectId())) return;
      openDock("cost-modal");
      dock.style.display = "";
      load();
    } else dock.style.display = "none";
  });
  $<HTMLButtonElement>("close-cost-btn").addEventListener("click", () => { dock.style.display = "none"; });
  $<HTMLButtonElement>("cost-preview-btn").addEventListener("click", () => upload("preview"));
  $<HTMLButtonElement>("cost-commit-btn").addEventListener("click", () => upload("commit"));
  $<HTMLAnchorElement>("cost-template-link").addEventListener("click", (e) => { e.preventDefault(); download("cost/template", "rate_sheet_template.xlsx"); });
  $<HTMLAnchorElement>("cost-export-link").addEventListener("click", (e) => { e.preventDefault(); download("cost/export.xlsx", "5D_cost.xlsx"); });
  (window as any).__mtCostRefreshRole = refreshRole;
}

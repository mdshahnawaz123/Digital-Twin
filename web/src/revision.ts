/**
 * V2: Revision change report (Project ▾ → 📑 Revision report). Compares a baseline (📌 Set baseline, e.g. before the
 * fix pack goes to the design team) with now, or with any saved snapshot (one is saved after every upload):
 * revised / moved models, unit changes with ⚠ sold / reserved units, fix-pack issues fixed and new. Excel and PDF.
 * The whole panel is built here (no index.html markup) and reuses the app's modal styles.
 */
import { apiErrorMessage, getAuthHeaders } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const when = (iso: string) => (iso || "").slice(0, 16).replace("T", " ");

export function setupRevisionReport(getProjectId: () => number | null, canEdit: () => boolean) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-revision-menu-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-revision-menu-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "What changed since the baseline: models, units (sold units flagged), fix-pack issues";
  btn.textContent = "📑 Revision report";
  menu.appendChild(btn);

  const modal = document.createElement("div");
  modal.id = "revision-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 980px; max-height: 88vh; display: flex; flex-direction: column;">
      <div class="modal-header">
        <span style="font-weight: 600; font-size: 15px; color: #fff;">📑 Revision change report</span>
        <button id="close-revision-btn" class="modal-close-btn">×</button>
      </div>
      <div class="modal-body rev-body">
        <div class="rev-bar">
          <label>Before <select id="rev-before" class="app-select"></select></label>
          <label>After <select id="rev-after" class="app-select"></select></label>
          <button id="rev-baseline-btn" class="app-btn app-btn-sm" title="Save the project's state now as the baseline to compare against later">📌 Set baseline</button>
          <a id="rev-xlsx" class="app-btn app-btn-sm" href="#">📊 Excel</a>
          <a id="rev-pdf" class="app-btn app-btn-sm" href="#">📄 PDF</a>
        </div>
        <div id="rev-status" class="rev-status"></div>
        <div id="rev-content"></div>
      </div>
    </div>`;
  document.body.appendChild(modal);
  const style = document.createElement("style");
  style.textContent = `
    .rev-body { overflow-y: auto; font-size: 12px; color: #e2e8f0; display: flex; flex-direction: column; gap: 10px; }
    .rev-bar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .rev-bar label { color: #94a3b8; font-size: 11px; display: flex; gap: 4px; align-items: center; }
    .rev-bar select { font-size: 11px; max-width: 260px; }
    .rev-bar a { text-decoration: none; color: #e2e8f0; }
    .rev-status { color: #94a3b8; min-height: 16px; }
    .rev-kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
    .rev-kpi { background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 8px 10px; }
    .rev-kpi b { display: block; font-size: 18px; color: #fff; }
    .rev-kpi span.d { font-size: 11px; } .rev-kpi span.up { color: #4ade80; } .rev-kpi span.down { color: #f87171; }
    .rev-sec h4 { margin: 6px 0; font-size: 13px; }
    .rev-sec table { width: 100%; border-collapse: collapse; }
    .rev-sec th, .rev-sec td { text-align: left; padding: 4px 6px; border-bottom: 1px solid #1e293b; vertical-align: top; }
    .rev-sec tr.warn td { background: rgba(251, 191, 36, 0.12); }
    .rev-empty { color: #64748b; }`;
  document.head.appendChild(style);

  const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
  const hook: any = ((window as any).__mtRevision = { loaded: false, report: null });

  const query = () => {
    const b = $<HTMLSelectElement>("rev-before").value;
    const a = $<HTMLSelectElement>("rev-after").value;
    return new URLSearchParams({ ...(b ? { before: b } : {}), ...(a && a !== "current" ? { after: a } : {}) }).toString();
  };

  async function download(ext: "xlsx" | "pdf") {
    const pid = getProjectId();
    if (!pid) return;
    $<HTMLElement>("rev-status").textContent = "Preparing…";
    const r = await fetch(`/api/projects/${pid}/revisions/report.${ext}?${query()}`, { headers: getAuthHeaders() });
    if (!r.ok) { $<HTMLElement>("rev-status").textContent = await apiErrorMessage(r, "Download failed"); return; }
    const name = /filename="?([^";]+)"?/.exec(r.headers.get("content-disposition") || "")?.[1] || `revision_report.${ext}`;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    $<HTMLElement>("rev-status").textContent = `Downloaded ${name}`;
  }

  async function loadSnapshots() {
    const pid = getProjectId();
    if (!pid) return [];
    const r = await fetch(`/api/projects/${pid}/revisions/snapshots`, { headers: getAuthHeaders() });
    const snaps = r.ok ? (await r.json()).snapshots : [];
    const label = (s: any) => `${when(s.taken_at)} · ${s.kind === "baseline" ? "📌 " : ""}${s.reason}`;
    const before = $<HTMLSelectElement>("rev-before");
    const after = $<HTMLSelectElement>("rev-after");
    const lastBase = [...snaps].reverse().find((s: any) => s.kind === "baseline") || snaps[snaps.length - 1];
    before.innerHTML = snaps.map((s: any) => `<option value="${esc(s.id)}"${lastBase && s.id === lastBase.id ? " selected" : ""}>${esc(label(s))}</option>`).join("");
    after.innerHTML = `<option value="current">Now (live)</option>` + snaps.map((s: any) => `<option value="${esc(s.id)}">${esc(label(s))}</option>`).join("");
    return snaps;
  }

  async function load() {
    const pid = getProjectId();
    if (!pid) return;
    hook.loaded = false;
    $<HTMLElement>("rev-baseline-btn").style.display = canEdit() ? "" : "none";
    const content = $<HTMLElement>("rev-content");
    const snaps = await loadSnapshots();
    if (!snaps.length) {
      content.innerHTML = `<div class="empty-state">No baseline yet. Click <b>📌 Set baseline</b> now (for example before sending the fix pack to the design team). After the re-exported files are uploaded, this report shows exactly what changed.</div>`;
      $<HTMLElement>("rev-status").textContent = "";
      hook.loaded = true;
      return;
    }
    $<HTMLElement>("rev-status").textContent = "Comparing…";
    const r = await fetch(`/api/projects/${pid}/revisions/report?${query()}`, { headers: getAuthHeaders() });
    if (!r.ok) { $<HTMLElement>("rev-status").textContent = await apiErrorMessage(r, "Report failed"); return; }
    const rep = await r.json();
    hook.report = rep;
    render(rep);
    $<HTMLElement>("rev-status").textContent = `${when(rep.before.taken_at)} (${rep.before.reason}) → ${rep.after.id === "current" ? "now" : when(rep.after.taken_at)}`;
    hook.loaded = true;
  }

  function kpi(label: string, v: number, d: number, goodUp: boolean, unit = "") {
    const cls = d === 0 ? "" : (d > 0) === goodUp ? "up" : "down";
    return `<div class="rev-kpi">${esc(label)}<b>${v.toLocaleString()}${unit}</b><span class="d ${cls}">${d > 0 ? "+" : ""}${d.toLocaleString()}${unit}</span></div>`;
  }

  function render(r: any) {
    const k = r.kpis.after, d = r.kpis.delta, fp = r.fix_pack;
    const unitRows = (list: any[]) => list.map((u) => `<tr class="${u.sold_affected ? "warn" : ""}" data-unit="${esc(u.unit_key)}"><td>${esc(u.unit_key)}</td><td>${esc(u.change)}</td><td>${esc(u.building)} · ${esc(u.storey)}</td><td>${esc(u.what.join("; "))}</td><td>${u.sold_affected ? "⚠ " : ""}${esc(u.status)}</td></tr>`).join("");
    const cats = (o: Record<string, number>) => Object.entries(o).map(([c, n]) => `${esc(c.replace(/_/g, " "))} ${n}`).join(", ") || "none";
    const c = r.carbon;
    const carbonBlock = c
      ? `<div class="rev-sec" id="rev-carbon-sec"><h4>🌱 Embodied carbon (A1–A3, indicative — not certified)</h4>
          <div style="margin-bottom:6px;color:#94a3b8;font-size:11px;">${esc(c.honesty_notice || "")}</div>
          <div style="margin-bottom:6px;">Total: <b>${Number(c.base.total_tonnes_co2e).toFixed(2)} → ${Number(c.target.total_tonnes_co2e).toFixed(2)} tCO₂e</b> (${c.delta_tonnes_co2e > 0 ? "+" : ""}${Number(c.delta_tonnes_co2e).toFixed(2)} tCO₂e)</div>
          ${c.by_category?.length ? `<table><tr><th>Material</th><th>Before tCO₂e</th><th>After tCO₂e</th><th>Delta tCO₂e</th><th>Source</th></tr>${c.by_category.map((row: any) => `<tr><td>${esc(row.category)}</td><td>${Number(row.base_tonnes_co2e).toFixed(3)}</td><td>${Number(row.target_tonnes_co2e).toFixed(3)}</td><td>${row.delta_tonnes_co2e > 0 ? "+" : ""}${Number(row.delta_tonnes_co2e).toFixed(3)}</td><td style="font-size:10px;color:#94a3b8;">${esc(row.factor_source)}</td></tr>`).join("")}</table>` : `<div class="rev-empty">No calculated material carbon in these versions.</div>`}
        </div>`
      : "";
    $<HTMLElement>("rev-content").innerHTML = `
      <div class="rev-kpis">
        ${kpi("Units", k.units, d.units, true)}
        ${kpi("Units with unknown area", k.units_area_unknown, d.units_area_unknown, false)}
        ${kpi("Known unit area", k.area_known_m2, d.area_known_m2, true, " m²")}
        ${kpi("Fix-pack issues open", k.fix_pack_open, d.fix_pack_open, false)}
        ${c ? kpi("Embodied carbon (A1–A3)", Number(c.target.total_tonnes_co2e), Number(c.delta_tonnes_co2e), false, " tCO₂e") : ""}
        <div class="rev-kpi">Sold / reserved affected<b id="rev-sold-count" style="color:${r.sold_affected.length ? "#fbbf24" : "#fff"}">${r.sold_affected.length}</b></div>
      </div>
      ${carbonBlock}
      <div class="rev-sec"><h4>🧰 Fix pack: <span id="rev-fixed">${fp.fixed}</span> fixed, <span id="rev-new">${fp.new}</span> new</h4>
        <div>Fixed: ${cats(fp.fixed_by_category)} · New: ${cats(fp.new_by_category)}</div></div>
      ${r.sold_affected.length ? `<div class="rev-sec"><h4>⚠ Sold / reserved units affected</h4><table><tr><th>Unit</th><th>Change</th><th>Where</th><th>What changed</th><th>Status</th></tr>${unitRows(r.sold_affected)}</table></div>` : ""}
      <div class="rev-sec"><h4>🏢 Models (${r.models.length})</h4>${r.models.length ? `<table><tr><th>File</th><th>Change</th><th>Details</th><th>Elements</th></tr>${r.models.map((m: any) => `<tr><td>${esc(m.filename)}</td><td>${esc(m.change)}</td><td>${esc(m.details.join("; "))}</td><td>${m.elements ? `+${m.elements.added} / −${m.elements.removed}` : ""}</td></tr>`).join("")}</table>` : `<div class="rev-empty">No model changes.</div>`}</div>
      <div class="rev-sec"><h4>🏠 Unit changes (${r.units.length})</h4>${r.units.length ? `<table id="rev-units"><tr><th>Unit</th><th>Change</th><th>Where</th><th>What changed</th><th>Status</th></tr>${unitRows(r.units.slice(0, 300))}</table>${r.units.length > 300 ? `<div class="rev-empty">${r.units.length - 300} more in the Excel</div>` : ""}` : `<div class="rev-empty">No unit changes.</div>`}</div>`;
  }

  btn.addEventListener("click", () => { modal.style.display = "flex"; load(); });
  $<HTMLButtonElement>("close-revision-btn").addEventListener("click", () => { modal.style.display = "none"; });
  modal.addEventListener("click", (e) => { if (e.target === modal) modal.style.display = "none"; });
  $<HTMLSelectElement>("rev-before").addEventListener("change", load);
  $<HTMLSelectElement>("rev-after").addEventListener("change", load);
  $<HTMLAnchorElement>("rev-xlsx").addEventListener("click", (e) => { e.preventDefault(); download("xlsx"); });
  $<HTMLAnchorElement>("rev-pdf").addEventListener("click", (e) => { e.preventDefault(); download("pdf"); });
  $<HTMLButtonElement>("rev-baseline-btn").addEventListener("click", async () => {
    const pid = getProjectId();
    if (!pid) return;
    const r = await fetch(`/api/projects/${pid}/revisions/baseline`, { method: "POST", headers: getAuthHeaders() });
    $<HTMLElement>("rev-status").textContent = r.ok ? "📌 Baseline saved: later uploads are compared with this state." : await apiErrorMessage(r, "Could not save the baseline");
    if (r.ok) await load();
  });
}

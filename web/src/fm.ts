/**
 * Project ▾ → 🛠 Facility management (backend app/fm.py): the asset register after handover, warranties, planned
 * maintenance, the service log and maintenance tickets (issues of type "Maintenance" linked to the element).
 */
import { apiErrorMessage, getAuthHeaders } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const hook: any = ((window as any).__mtFm = { register: null, detail: null });

const W_LABEL: Record<string, [string, string]> = {
  active: ["Warranty active", "#166534"], expiring: ["Warranty ending soon", "#a16207"], expired: ["Warranty expired", "#991b1b"], unknown: ["Warranty unknown", "#334155"],
};
const S_LABEL: Record<string, [string, string]> = {
  ok: ["Service ok", "#166534"], due_soon: ["Service due soon", "#a16207"], overdue: ["Service overdue", "#991b1b"],
  no_plan: ["No service plan", "#334155"], no_start_date: ["Plan has no start date", "#334155"],
};
const chip = (m: Record<string, [string, string]>, k: string) => `<span class="badge" style="background:${(m[k] || ["", "#334155"])[1]}">${esc((m[k] || [k])[0])}</span>`;
const d10 = (v: any) => (v ? String(v).slice(0, 10) : "");

export function setupFacilityManagement(getViewer: () => any, getProjectId: () => number | null, canEdit: () => boolean) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-fm-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-fm-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Facility management: asset register, warranties, planned maintenance, service log, tickets";
  btn.textContent = "🛠 Facility management";
  menu.appendChild(btn);

  const m = document.createElement("div");
  m.id = "fm-modal";
  m.className = "modal-backdrop";
  m.style.display = "none";
  m.innerHTML = `<div class="modal-card" style="max-width:1100px;width:97vw;max-height:92vh;display:flex;flex-direction:column">
    <div class="modal-header"><span style="font-weight:600;font-size:15px;color:#fff">🛠 Facility management</span>
      <button class="modal-close-btn" data-close aria-label="Close">×</button></div>
    <div class="modal-body" style="overflow:auto;font-size:12px;color:#e2e8f0;display:flex;flex-direction:column;gap:10px">
      <div id="fm-tiles" style="display:flex;gap:8px;flex-wrap:wrap"></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        <select id="fm-state" class="app-select"><option value="">All assets</option><option value="overdue">Service overdue</option>
          <option value="due_soon">Service due soon</option><option value="warranty_expiring">Warranty ending soon</option>
          <option value="warranty_expired">Warranty expired</option><option value="tickets">Open tickets</option></select>
        <input id="fm-filter" class="app-text-input" placeholder="Filter by name, type, storey, tag" style="flex:1 1 220px">
        <a id="fm-xlsx" class="app-btn app-btn-sm" href="#">⬇ Asset register (Excel)</a></div>
      <div id="fm-list" style="max-height:38vh;overflow:auto"></div>
      <div id="fm-detail"></div>
      <div style="color:#94a3b8;font-size:11px">Managed assets are the model's equipment, fixtures, doors, windows and furniture (the COBie components).
        Dates come from the model (Pset_Warranty, Pset_ManufacturerOccurrence) or are recorded here; nothing is estimated.</div>
    </div></div>`;
  document.body.appendChild(m);
  const $ = (s: string) => m.querySelector(s) as HTMLElement;
  const close = () => (m.style.display = "none");
  m.querySelector("[data-close]")!.addEventListener("click", close);
  m.addEventListener("click", (e) => { if (e.target === m) close(); });

  async function load() {
    const pid = getProjectId();
    if (!pid) return;
    (m.querySelector("#fm-xlsx") as HTMLAnchorElement).href = `/api/projects/${pid}/fm/assets.xlsx`;
    const st = (m.querySelector("#fm-state") as HTMLSelectElement).value;
    const r = await fetch(`/api/projects/${pid}/fm/assets${st ? `?state=${st}` : ""}`, { headers: getAuthHeaders() });
    if (!r.ok) { $("#fm-list").textContent = await apiErrorMessage(r, "Could not load the asset register"); return; }
    hook.register = await r.json();
    const c = hook.register.counts;
    $("#fm-tiles").innerHTML = [["Assets", c.assets], ["Service overdue", c.service_overdue], ["Due in 30 days", c.service_due_soon],
      ["Warranty ending (90 days)", c.warranty_expiring || 0], ["Warranty expired", c.warranty_expired || 0], ["Open tickets", c.open_tickets]]
      .map(([k, v]) => `<div style="border:1px solid #1e293b;border-radius:6px;padding:6px 10px"><b style="display:block;font-size:17px;color:#fff">${v}</b>${k}</div>`).join("");
    render();
  }

  function render() {
    const q = (m.querySelector("#fm-filter") as HTMLInputElement).value.trim().toLowerCase();
    const rows = (hook.register?.assets || []).filter((a: any) => !q || `${a.name} ${a.type_name} ${a.ifc_type} ${a.storey} ${a.asset_tag} ${a.serial_number}`.toLowerCase().includes(q));
    $("#fm-list").innerHTML = rows.length ? `<table style="width:100%;border-collapse:collapse">
      <tr style="color:#94a3b8;text-align:left;position:sticky;top:0;background:#0f172a"><th>Asset</th><th>Where</th><th>Tag / serial</th><th>Warranty</th><th>Service</th><th>Tickets</th></tr>
      ${rows.slice(0, 2000).map((a: any) => `<tr class="fm-row" data-gid="${esc(a.global_id)}" style="border-top:1px solid #1e293b;cursor:pointer">
        <td><b>${esc(a.type_name)}</b><div style="color:#94a3b8">${esc(a.ifc_type)}</div></td><td>${esc(a.building || "")} ${esc(a.storey || "")}</td>
        <td>${esc(a.asset_tag || "—")}<div style="color:#94a3b8">${esc(a.serial_number || "")}</div></td>
        <td>${chip(W_LABEL, a.warranty_state)}<div style="color:#94a3b8">${d10(a.warranty_end)}</div></td>
        <td>${chip(S_LABEL, a.service_state)}<div style="color:#94a3b8">${a.next_service_due ? "due " + d10(a.next_service_due) : ""}</div></td>
        <td>${a.open_tickets || ""}</td></tr>`).join("")}</table>${rows.length > 2000 ? `<div style="color:#94a3b8">First 2,000 shown; the Excel has all ${rows.length}.</div>` : ""}`
      : `<div style="color:#94a3b8">No managed assets match.</div>`;
    m.querySelectorAll<HTMLElement>(".fm-row").forEach((tr) => (tr.onclick = () => openDetail(tr.dataset.gid!)));
  }

  async function openDetail(gid: string) {
    const pid = getProjectId();
    if (!pid) return;
    const r = await fetch(`/api/projects/${pid}/fm/assets/${encodeURIComponent(gid)}`, { headers: getAuthHeaders() });
    if (!r.ok) { $("#fm-detail").textContent = await apiErrorMessage(r, "Could not load the asset"); return; }
    const a = (hook.detail = await r.json());
    const edit = canEdit();
    const inp = (k: string, type = "text", extra = "") => `<label style="display:flex;flex-direction:column;gap:2px">${esc(k.replace(/_/g, " "))}
      <input data-k="${k}" type="${type}" class="app-text-input" value="${esc(type === "date" ? d10(a[k]) : (a[k] ?? ""))}" ${edit ? "" : "disabled"} ${extra}></label>`;
    $("#fm-detail").innerHTML = `<div style="border:1px solid #3b82f6;border-radius:8px;padding:10px;display:flex;flex-direction:column;gap:8px">
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><b style="font-size:14px">${esc(a.type_name)}</b>
        <span style="color:#94a3b8">${esc(a.global_id)}${a.manufacturer ? " · " + esc(a.manufacturer) : ""}${a.model_reference ? " " + esc(a.model_reference) : ""}</span>
        ${chip(W_LABEL, a.warranty_state)} ${chip(S_LABEL, a.service_state)}
        <button id="fm-show" class="app-btn app-btn-sm">Show in 3D</button></div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px">
        ${inp("asset_tag")}${inp("serial_number")}${inp("installation_date", "date")}${inp("warranty_start", "date")}${inp("warranty_end", "date")}
        ${inp("service_interval_months", "number", 'min="0" max="240"')}
        <label style="display:flex;flex-direction:column;gap:2px">condition<select data-k="condition" class="app-select" ${edit ? "" : "disabled"}>
          ${["", "good", "fair", "poor", "failed"].map((c) => `<option value="${c}" ${a.condition === c || (!a.condition && !c) ? "selected" : ""}>${c || "—"}</option>`).join("")}</select></label></div>
      <label style="display:flex;flex-direction:column;gap:2px">notes<input data-k="notes" class="app-text-input" value="${esc(a.notes || "")}" ${edit ? "" : "disabled"}></label>
      ${edit ? `<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><button id="fm-save" class="app-btn app-btn-sm app-btn-primary">Save</button>
        <span style="border-left:1px solid #334155;height:18px"></span>
        <input id="fm-svc-date" type="date" class="app-text-input" value="${new Date().toISOString().slice(0, 10)}" style="width:auto">
        <select id="fm-svc-kind" class="app-select"><option value="planned">Planned service</option><option value="inspection">Inspection</option><option value="reactive">Repair</option></select>
        <input id="fm-svc-note" class="app-text-input" placeholder="What was done" style="flex:1 1 160px"><button id="fm-svc" class="app-btn app-btn-sm">Log service</button>
        <span style="border-left:1px solid #334155;height:18px"></span>
        <input id="fm-tk-title" class="app-text-input" placeholder="Problem (new ticket)" style="flex:1 1 160px"><button id="fm-tk" class="app-btn app-btn-sm">Raise ticket</button>
        <span id="fm-msg" style="color:#fbbf24"></span></div>` : ""}
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px">
        <div><b>Service log</b>${a.service_log.length ? a.service_log.map((s: any) => `<div style="border-bottom:1px solid #1e293b;padding:2px 0">${d10(s.service_date)} · ${esc(s.kind)} · ${esc(s.done_by)}${s.note ? " — " + esc(s.note) : ""}</div>`).join("") : `<div style="color:#94a3b8">None yet.</div>`}</div>
        <div><b>Tickets</b>${a.tickets.length ? a.tickets.map((t: any) => `<div style="border-bottom:1px solid #1e293b;padding:2px 0">#${t.id} ${esc(t.title)} · ${esc(t.status)} · ${esc(t.priority)}</div>`).join("") : `<div style="color:#94a3b8">None.</div>`}</div>
        <div><b>Handover documents</b>${a.documents.length ? a.documents.map((d: any) => `<div><a href="/api/projects/${pid}/handover/documents/${d.id}/file" target="_blank" rel="noopener" style="color:#93c5fd">${esc(d.title)}</a></div>`).join("") : `<div style="color:#94a3b8">None linked.</div>`}</div>
      </div></div>`;
    const msg = (t: string) => { const e = m.querySelector("#fm-msg"); if (e) e.textContent = t; };
    m.querySelector("#fm-show")?.addEventListener("click", async () => {
      const v = getViewer();
      try { await v?.selectElement?.(a.model_id, a.global_id); await v?.flyToElement?.(a.model_id, a.global_id); } catch { /* not loaded */ }
    });
    m.querySelector("#fm-save")?.addEventListener("click", async () => {
      const body: any = {};
      m.querySelectorAll<HTMLInputElement | HTMLSelectElement>("#fm-detail [data-k]").forEach((el) => {
        const k = el.dataset.k!;
        const v = el.value.trim();
        body[k] = k === "service_interval_months" ? (v ? Number(v) : 0) : (v || (k === "notes" ? "" : null));
      });
      const r2 = await fetch(`/api/projects/${pid}/fm/assets/${encodeURIComponent(gid)}`, { method: "PATCH", headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
      if (!r2.ok) { msg(await apiErrorMessage(r2, "Save failed")); return; }
      await load(); await openDetail(gid); msg("Saved.");
    });
    m.querySelector("#fm-svc")?.addEventListener("click", async () => {
      const body = { service_date: (m.querySelector("#fm-svc-date") as HTMLInputElement).value, kind: (m.querySelector("#fm-svc-kind") as HTMLSelectElement).value,
        note: (m.querySelector("#fm-svc-note") as HTMLInputElement).value.trim() };
      const r2 = await fetch(`/api/projects/${pid}/fm/assets/${encodeURIComponent(gid)}/service`, { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
      if (!r2.ok) { msg(await apiErrorMessage(r2, "Could not log the service")); return; }
      await load(); await openDetail(gid); msg("Service logged.");
    });
    m.querySelector("#fm-tk")?.addEventListener("click", async () => {
      const title = (m.querySelector("#fm-tk-title") as HTMLInputElement).value.trim();
      if (!title) { msg("Describe the problem first."); return; }
      const r2 = await fetch(`/api/projects/${pid}/fm/assets/${encodeURIComponent(gid)}/ticket`, { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify({ title }) });
      if (!r2.ok) { msg(await apiErrorMessage(r2, "Could not raise the ticket")); return; }
      await load(); await openDetail(gid); msg("Ticket raised (it is in Issues too).");
    });
  }

  m.querySelector("#fm-state")!.addEventListener("change", load);
  m.querySelector("#fm-filter")!.addEventListener("input", render);
  btn.addEventListener("click", async () => { m.style.display = "flex"; $("#fm-detail").innerHTML = ""; await load(); });
}

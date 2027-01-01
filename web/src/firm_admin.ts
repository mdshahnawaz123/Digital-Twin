/**
 * Platform: Firm settings (Project ▾ → 🏢 Firm settings), for firm admins (or everyone when sign-in is off).
 * AI for the firm (on / off / install default) and its monthly token budget, this month's AI use per project, the
 * current project's AI switch, and the firm's audit trail (latest 100, more on demand, CSV download).
 * Built here (no index.html markup), reusing the app's modal styles.
 */
import { personName } from "./people";
import { apiErrorMessage, getAuthHeaders } from "./api";
import { accessSectionsHtml, setupAccessSections } from "./firm_access";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const fmt = (n: number | null | undefined) => (n === null || n === undefined ? "—" : Number(n).toLocaleString("en-GB"));

export function setupFirmAdmin(getProjectId: () => number | null, isAdmin: () => boolean) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-firm-menu-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-firm-menu-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Firm settings: AI on/off and budget, AI use, people (invitations, members, guests), audit trail";
  btn.textContent = "🏛️ Firm settings";
  menu.appendChild(btn);
  const refreshRole = () => (btn.style.display = isAdmin() ? "" : "none");
  refreshRole();
  document.getElementById("menu-project-btn")?.addEventListener("click", refreshRole);

  const modal = document.createElement("div");
  modal.id = "firm-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 900px; max-height: 88vh; display: flex; flex-direction: column;">
      <div class="modal-header">
        <span style="font-weight: 600; font-size: 15px; color: #fff;">🏢 Firm settings <span id="firm-name" class="firm-quiet"></span></span>
        <button id="close-firm-btn" class="modal-close-btn">×</button>
      </div>
      <div class="modal-body firm-body">
        <section>
          <h4>AI for the firm</h4>
          <div class="firm-row">
            <label>AI <select id="firm-ai-enabled" class="app-select">
              <option value="inherit">Install default</option><option value="on">On</option><option value="off">Off</option></select></label>
            <label>Monthly budget (tokens) <input id="firm-ai-budget" class="app-text-input" type="number" min="0" step="1000" placeholder="no cap"></label>
            <button id="firm-ai-save" class="app-btn app-btn-sm">Save</button>
            <span id="firm-ai-effective" class="firm-quiet"></span>
          </div>
          <div class="firm-row" id="firm-project-ai-row">
            <label>This project <select id="firm-project-ai" class="app-select">
              <option value="inherit">Follow the firm</option><option value="off">AI off for this project</option></select></label>
            <span id="firm-project-ai-state" class="firm-quiet"></span>
          </div>
        </section>
        <section>
          <h4>AI use this month <span id="firm-usage-month" class="firm-quiet"></span></h4>
          <div id="firm-usage"></div>
        </section>
        ${accessSectionsHtml()}
        <section>
          <h4>Audit trail <a id="firm-audit-csv" class="app-btn app-btn-sm" href="#">⬇ CSV</a></h4>
          <div class="firm-row"><input id="firm-audit-filter" class="app-text-input" placeholder="Filter by action, e.g. cost or /tours"></div>
          <div id="firm-audit"></div>
          <button id="firm-audit-more" class="app-btn app-btn-sm" style="display:none">Show older</button>
        </section>
        <div id="firm-status" class="firm-quiet"></div>
      </div>
    </div>`;
  document.body.appendChild(modal);
  const style = document.createElement("style");
  style.textContent = `
    .firm-body { overflow-y: auto; font-size: 12px; color: #e2e8f0; display: flex; flex-direction: column; gap: 14px; }
    .firm-body h4 { margin: 0 0 6px; font-size: 13px; display: flex; gap: 8px; align-items: center; }
    .firm-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-bottom: 6px; }
    .firm-row label { display: flex; gap: 6px; align-items: center; color: #94a3b8; }
    .firm-row input { width: 140px; }
    .firm-quiet { color: #94a3b8; font-weight: 400; font-size: 11px; }
    .firm-body table { width: 100%; border-collapse: collapse; }
    .firm-body th, .firm-body td { text-align: left; padding: 4px 6px; border-bottom: 1px solid #1e293b; }
    .firm-body td.num, .firm-body th.num { text-align: right; }
    .firm-body a { color: #e2e8f0; text-decoration: none; }`;
  document.head.appendChild(style);

  const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
  const loadPeople = setupAccessSections(getProjectId);
  const hook: any = ((window as any).__mtFirm = { ai: null, usage: null, audit: [] as any[] });
  const status = (t: string) => ($("firm-status").textContent = t);
  let nextBefore: number | null = null;

  async function loadAi() {
    const r = await fetch("/api/firm/ai", { headers: getAuthHeaders() });
    if (!r.ok) { status(await apiErrorMessage(r, "Could not load the firm's AI settings")); return; }
    const ai = (hook.ai = await r.json());
    $("firm-name").textContent = `· ${ai.firm}`;
    $<HTMLSelectElement>("firm-ai-enabled").value = ai.ai_enabled === null ? "inherit" : ai.ai_enabled ? "on" : "off";
    $<HTMLInputElement>("firm-ai-budget").value = ai.ai_monthly_token_budget ?? "";
    $("firm-ai-effective").textContent = `AI is ${ai.effective ? "on" : "off"} for the firm now`;
  }

  async function loadProjectAi() {
    const pid = getProjectId();
    $("firm-project-ai-row").style.display = pid ? "" : "none";
    if (!pid) return;
    const r = await fetch(`/api/projects/${pid}/ai`, { headers: getAuthHeaders() });
    if (!r.ok) return;
    const p = await r.json();
    $<HTMLSelectElement>("firm-project-ai").value = p.ai_enabled === false ? "off" : "inherit";
    $("firm-project-ai-state").textContent = p.available ? "AI available here" : `Not available: ${p.reason?.message ?? ""}`;
  }

  async function loadUsage() {
    const r = await fetch("/api/firm/ai/usage", { headers: getAuthHeaders() });
    if (!r.ok) return;
    const u = (hook.usage = await r.json());
    $("firm-usage-month").textContent = u.month;
    const budget = u.budget ? ` of ${fmt(u.budget)} (${Math.round((u.tokens / u.budget) * 100)}%)` : " (no cap)";
    $("firm-usage").innerHTML = `<div class="firm-row"><b>${fmt(u.tokens)} tokens</b>${esc(budget)} · ${fmt(u.requests)} questions</div>` +
      (u.projects.length ? `<table><thead><tr><th>Project</th><th class="num">Questions</th><th class="num">Tokens</th></tr></thead><tbody>${
        u.projects.map((p: any) => `<tr><td>${esc(p.name)}</td><td class="num">${fmt(p.requests)}</td><td class="num">${fmt(p.tokens)}</td></tr>`).join("")}</tbody></table>`
        : `<div class="firm-quiet">No AI use this month.</div>`);
  }

  async function loadAudit(more = false) {
    const f = $<HTMLInputElement>("firm-audit-filter").value.trim();
    const q = new URLSearchParams({ limit: "100", ...(f ? { action: f } : {}), ...(more && nextBefore ? { before_id: String(nextBefore) } : {}) });
    const r = await fetch(`/api/firm/audit?${q}`, { headers: getAuthHeaders() });
    if (!r.ok) { $("firm-audit").textContent = await apiErrorMessage(r, "Could not load the audit trail"); return; }
    const d = await r.json();
    hook.audit = more ? hook.audit.concat(d.entries) : d.entries;
    nextBefore = d.next_before_id;
    $("firm-audit-more").style.display = nextBefore ? "" : "none";
    $("firm-audit").innerHTML = hook.audit.length ? `<table><thead><tr><th>When (UTC)</th><th>Who</th><th>Action</th><th>Project</th><th>Objects</th></tr></thead><tbody>${
      hook.audit.map((e: any) => `<tr><td>${esc(e.at.replace("T", " ").replace("Z", ""))}</td><td>${esc(personName(e.username))}</td><td>${esc(e.method)} ${esc(e.action)}</td><td>${esc(e.project_id ?? "")}</td><td>${esc(e.object_ids)}</td></tr>`).join("")
    }</tbody></table>` : `<div class="firm-quiet">No entries${f ? " for this filter" : ""}.</div>`;
  }

  async function patch(url: string, body: any) {
    return fetch(url, { method: "PATCH", headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
  }

  $("firm-ai-save").addEventListener("click", async () => {
    const v = $<HTMLSelectElement>("firm-ai-enabled").value;
    const b = $<HTMLInputElement>("firm-ai-budget").value.trim();
    const body = { ai_enabled: v === "inherit" ? null : v === "on", ai_monthly_token_budget: b === "" ? null : Math.round(Number(b)) };
    const r = await patch("/api/firm/ai", body);
    status(r.ok ? "Saved." : await apiErrorMessage(r, "Saving failed"));
    await Promise.all([loadAi(), loadProjectAi(), loadAudit()]);
  });
  $("firm-project-ai").addEventListener("change", async () => {
    const pid = getProjectId();
    if (!pid) return;
    const r = await patch(`/api/projects/${pid}/ai`, { ai_enabled: $<HTMLSelectElement>("firm-project-ai").value === "off" ? false : null });
    status(r.ok ? "Saved." : await apiErrorMessage(r, "Saving failed"));
    await Promise.all([loadProjectAi(), loadAudit()]);
  });
  let t = 0;
  $("firm-audit-filter").addEventListener("input", () => { clearTimeout(t); t = window.setTimeout(() => loadAudit(), 300); });
  $("firm-audit-more").addEventListener("click", () => loadAudit(true));
  $("firm-audit-csv").addEventListener("click", async (e) => {
    e.preventDefault();
    const f = $<HTMLInputElement>("firm-audit-filter").value.trim();
    const r = await fetch(`/api/firm/audit.csv${f ? `?action=${encodeURIComponent(f)}` : ""}`, { headers: getAuthHeaders() });
    if (!r.ok) { status(await apiErrorMessage(r, "Download failed")); return; }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = "audit_log.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
  });

  const close = () => (modal.style.display = "none");
  $("close-firm-btn").addEventListener("click", close);
  modal.addEventListener("click", (e) => { if (e.target === modal) close(); });
  btn.addEventListener("click", async () => {
    modal.style.display = "flex";
    status("");
    await Promise.all([loadAi(), loadProjectAi(), loadUsage(), loadAudit(), loadPeople()]);
    hook.loaded = true;
  });
}

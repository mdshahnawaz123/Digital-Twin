/**
 * Buyer / investor share links.
 * Staff (editors, admins): Project ▾ → 🔗 Share with buyers: make a view-only link for a guided tour, a flight to a unit
 * or the whole project, with an expiry; see how often each was opened; revoke.
 * Buyers: opening …/#share=TOKEN starts a view-only session (no account) and reloads into the project. The tour or the
 * flight plays by itself; editing, AI and menus are hidden; a banner says who shared it and until when.
 */
import { apiErrorMessage, getAuthHeaders } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const day = (iso: string | null | undefined) => (iso ? String(iso).slice(0, 10) : "—");
const hook: any = ((window as any).__mtShare = { links: [], lastUrl: "", me: null, played: false, loaded: false });

const waitFor = async (ok: () => boolean, ms = 300_000) => {
  for (let t = 0; t < ms && !ok(); t += 250) await new Promise((r) => setTimeout(r, 250));
  return ok();
};
const modelsLoaded = () => (document.getElementById("load-progress-label")?.textContent || "").includes("models loaded");

// ------------------------------------------------------------------ buyer side: open a link
async function openFromFragment(): Promise<boolean> {
  const m = location.hash.match(/(?:^#|&)share=([A-Za-z0-9_-]{10,200})/);
  if (!m) return false;
  history.replaceState(null, "", location.pathname);
  const r = await fetch("/api/share/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: m[1] }) });
  if (!r.ok) {
    document.body.insertAdjacentHTML("beforeend", `<div id="share-dead" class="share-dead"><div><b>This link is not valid any more.</b><br>
      ${esc(await apiErrorMessage(r, "Ask the sender for a new one."))}</div></div>`);
    return true;
  }
  const d = await r.json();
  const q = new URLSearchParams({ project: String(d.project_id), shared: "1" });
  if (d.kind === "unit" && d.target) q.set("fly", d.target);
  if (d.kind === "tour" && d.target) q.set("tour", d.target);
  location.replace(`${location.pathname}?${q}`);
  return true;
}

function shareStyle() {
  const s = document.createElement("style");
  s.textContent = `
    body.share-mode #new-project-btn, body.share-mode #menu-project-btn, body.share-mode #menu-data-btn,
    body.share-mode #toggle-ask-btn, body.share-mode #upload-ifc-btn, body.share-mode #menu-user-btn,
    body.share-mode #project-select, body.share-mode #import-live-btn, body.share-mode #ai-status-badge,
    body.share-mode #login-modal { display: none !important; }
    #share-banner { position: fixed; left: 50%; bottom: 14px; transform: translateX(-50%); z-index: 60; display: flex; gap: 10px;
      align-items: center; flex-wrap: wrap; justify-content: center; max-width: calc(100vw - 24px); background: rgba(15,23,42,.94);
      border: 1px solid #334155; border-radius: 12px; padding: 8px 12px; color: #e2e8f0; font-size: 12.5px; box-shadow: 0 8px 30px rgba(0,0,0,.4); }
    #share-banner b { color: #fff; }
    #share-banner .q { color: #94a3b8; }
    .share-dead { position: fixed; inset: 0; z-index: 4000; display: flex; align-items: center; justify-content: center;
      background: #0b1120; color: #e2e8f0; text-align: center; font-size: 15px; padding: 24px; }
    .sh-body { overflow-y: auto; font-size: 12px; color: #e2e8f0; display: flex; flex-direction: column; gap: 12px; }
    .sh-body h4 { margin: 0 0 6px; font-size: 13px; }
    .sh-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 6px; }
    .sh-row label { display: flex; gap: 6px; align-items: center; color: #94a3b8; }
    .sh-quiet { color: #94a3b8; font-size: 11px; } .sh-warn { color: #fbbf24; font-size: 11px; }
    .sh-body table { width: 100%; border-collapse: collapse; }
    .sh-body th, .sh-body td { text-align: left; padding: 4px 6px; border-bottom: 1px solid #1e293b; }
    #sh-link { width: 100%; font-family: monospace; font-size: 11px; }`;
  document.head.appendChild(s);
}

async function enterShareMode() {
  const r = await fetch("/api/share/me", { headers: getAuthHeaders() });
  if (!r.ok) return;
  const me = (hook.me = await r.json());
  if (!me.share) return;
  document.body.classList.add("share-mode");
  const unitName = (k: string) => (/^unit\b/i.test(k) ? k : `Unit ${k}`);
  const what = me.kind === "tour" ? "Guided tour" : me.kind === "unit" ? esc(unitName(me.target)) : "Project view";
  document.body.insertAdjacentHTML("beforeend", `<div id="share-banner">
    <span><b>${esc(me.project)}</b> · ${what}${me.label ? ` · ${esc(me.label)}` : ""}</span>
    <span class="q">Shared by ${esc(me.firm || "the developer")} · view only · until ${day(me.expires_at)}</span>
    ${me.kind !== "project" ? `<button id="share-replay" class="app-btn app-btn-sm">▶ Play again</button>` : ""}</div>`);
  const play = async () => {
    if (me.kind === "tour") {
      await waitFor(() => !!(window as any).__mtTours?.playTour);
      await (window as any).__mtTours.playTour(me.target, false);
    } else if (me.kind === "unit") {
      window.dispatchEvent(new CustomEvent("mt-fly-unit", { detail: { unitKey: me.target } }));
    }
    hook.played = true;
  };
  $("share-replay")?.addEventListener("click", play);
  // the unit flight starts from ?fly= (handled by the app); a tour starts here once the models are on screen
  if (me.kind === "tour" && new URLSearchParams(location.search).get("tour")) {
    await waitFor(modelsLoaded);
    await play();
  }
}

// ------------------------------------------------------------------ staff side
export function setupShare(getProjectId: () => number | null, canShare: () => boolean) {
  shareStyle();
  openFromFragment().then((handled) => { if (!handled) enterShareMode(); });

  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-share-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-share-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Share a view-only link with a buyer or investor: guided tour, flight to a unit or the whole project";
  btn.textContent = "🔗 Share with buyers";
  menu.appendChild(btn);
  const refreshRole = () => (btn.style.display = canShare() ? "" : "none");
  refreshRole();
  document.getElementById("menu-project-btn")?.addEventListener("click", refreshRole);

  const modal = document.createElement("div");
  modal.id = "share-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 860px; width: 96vw; max-height: 88vh; display: flex; flex-direction: column;">
      <div class="modal-header"><span style="font-weight:600;font-size:15px;color:#fff">🔗 Share with buyers</span>
        <button id="close-share-btn" class="modal-close-btn" aria-label="Close">×</button></div>
      <div class="modal-body sh-body">
        <section>
          <h4>New view-only link</h4>
          <div class="sh-row">
            <label>Show <select id="sh-kind" class="app-select">
              <option value="unit">Flight to a unit</option><option value="tour">Guided tour</option><option value="project">Whole project</option></select></label>
            <label id="sh-unit-wrap">Unit <input id="sh-unit" class="app-text-input" list="sh-unit-list" placeholder="e.g. T5-02-005" style="width:140px"></label>
            <datalist id="sh-unit-list"></datalist>
            <label id="sh-tour-wrap" style="display:none">Tour <select id="sh-tour" class="app-select"></select></label>
            <label>For <input id="sh-label" class="app-text-input" maxlength="200" placeholder="e.g. Mr Khan, Unit 301" style="width:180px"></label>
            <label>Valid for <select id="sh-days" class="app-select">
              <option value="3">3 days</option><option value="7">7 days</option><option value="14" selected>14 days</option>
              <option value="30">30 days</option><option value="90">90 days</option></select></label>
            <button id="sh-create" class="app-btn app-btn-sm app-btn-primary">Create link</button>
          </div>
          <div id="sh-link-box" style="display:none">
            <div class="sh-row"><input id="sh-link" class="app-text-input" readonly><button id="sh-copy" class="app-btn app-btn-sm">Copy</button></div>
            <div class="sh-quiet">Shown once. Anyone with the link can view this project until it expires: no prices, no changes, no AI.
              To test it yourself, open it in a private window (it signs this browser out).</div>
          </div>
          <div id="sh-warn" class="sh-warn" style="display:none"></div>
          <div id="sh-status" class="sh-quiet"></div>
        </section>
        <section><h4>Links for this project</h4><div id="sh-list"></div></section>
      </div>
    </div>`;
  document.body.appendChild(modal);

  const status = (t: string) => ($("sh-status").textContent = t);
  const kindChanged = () => {
    const k = $<HTMLSelectElement>("sh-kind").value;
    $("sh-unit-wrap").style.display = k === "unit" ? "" : "none";
    $("sh-tour-wrap").style.display = k === "tour" ? "" : "none";
  };
  $("sh-kind").addEventListener("change", kindChanged);

  async function loadChoices(pid: number) {
    const [ru, rt] = await Promise.all([fetch(`/api/projects/${pid}/units`, { headers: getAuthHeaders() }), fetch(`/api/projects/${pid}/tours`, { headers: getAuthHeaders() })]);
    const units = ru.ok ? (await ru.json()).units || [] : [];
    $("sh-unit-list").innerHTML = units.slice(0, 5000).map((u: any) => `<option value="${esc(u.unit_key)}">`).join("");
    const tours = rt.ok ? (await rt.json()).tours || [] : [];
    $("sh-tour").innerHTML = tours.length ? tours.map((t: any) => `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join("")
      : `<option value="">No tours yet (record one in View ▾ → Tours)</option>`;
  }

  async function loadLinks() {
    const pid = getProjectId();
    if (!pid) return;
    const r = await fetch(`/api/projects/${pid}/share-links`, { headers: getAuthHeaders() });
    if (!r.ok) { $("sh-list").textContent = await apiErrorMessage(r, "Could not load the links"); return; }
    const d = await r.json();
    hook.links = d.links;
    const warn = $("sh-warn");
    warn.style.display = d.reachable ? "none" : "";
    warn.textContent = d.reachable ? "" : `Links point to ${d.base}, which only works on this computer. Ask your IT admin to set MT_PUBLIC_URL to an address buyers can reach before sending links.`;
    const what = (l: any) => (l.kind === "unit" ? `Flight to ${esc(l.target)}` : l.kind === "tour" ? "Guided tour" : "Whole project");
    $("sh-list").innerHTML = d.links.length ? `<table><thead><tr><th>For</th><th>Shows</th><th>Opened</th><th>Last opened</th><th>Until</th><th>State</th><th></th></tr></thead><tbody>${
      d.links.map((l: any) => `<tr><td>${esc(l.label || "—")}</td><td>${what(l)}</td><td>${l.view_count}×</td><td>${day(l.last_viewed_at)}</td>
        <td>${day(l.expires_at)}</td><td>${esc(l.state)}</td><td>${l.state === "active" ? `<button class="app-btn app-btn-sm" data-revoke="${l.id}">Revoke</button>` : ""}</td></tr>`).join("")
    }</tbody></table>` : `<div class="sh-quiet">No links yet.</div>`;
    document.querySelectorAll<HTMLButtonElement>("#sh-list [data-revoke]").forEach((b) => b.onclick = async () => {
      const rr = await fetch(`/api/projects/${getProjectId()}/share-links/${b.dataset.revoke}`, { method: "DELETE", headers: getAuthHeaders() });
      status(rr.ok ? "Link revoked: it stops working now." : await apiErrorMessage(rr, "Could not revoke"));
      await loadLinks();
    });
    hook.loaded = true;
  }

  $("sh-create").addEventListener("click", async () => {
    const pid = getProjectId();
    if (!pid) return;
    const kind = $<HTMLSelectElement>("sh-kind").value;
    const target = kind === "unit" ? $<HTMLInputElement>("sh-unit").value.trim() : kind === "tour" ? $<HTMLSelectElement>("sh-tour").value : "";
    if (kind !== "project" && !target) { status(kind === "unit" ? "Type the unit." : "Choose a tour."); return; }
    const r = await fetch(`/api/projects/${pid}/share-links`, { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ kind, target, label: $<HTMLInputElement>("sh-label").value.trim(), days: Number($<HTMLSelectElement>("sh-days").value) }) });
    if (!r.ok) { status(await apiErrorMessage(r, "Could not create the link")); return; }
    const d = await r.json();
    hook.lastUrl = d.url;
    $<HTMLInputElement>("sh-link").value = d.url;
    $("sh-link-box").style.display = "";
    status("");
    await loadLinks();
  });
  $("sh-copy").addEventListener("click", async () => {
    const i = $<HTMLInputElement>("sh-link");
    i.select();
    try { await navigator.clipboard.writeText(i.value); status("Link copied."); } catch { status("Select the link and copy it."); }
  });

  const close = () => (modal.style.display = "none");
  $("close-share-btn").addEventListener("click", close);
  modal.addEventListener("click", (e) => { if (e.target === modal) close(); });
  btn.addEventListener("click", async () => {
    const pid = getProjectId();
    modal.style.display = "flex";
    kindChanged();
    if (pid) await Promise.all([loadChoices(pid), loadLinks()]);
  });
}

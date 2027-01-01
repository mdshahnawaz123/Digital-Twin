/**
 * Platform F2 step 2 screens:
 * - the firm this sign-in works in, shown in the ⋯ menu, with "Switch firm" when the person belongs to several firms;
 * - Firm settings → People: one-time invitation links (member of the firm, or guest of one project), open invitations,
 *   members from other firms, and the guests of the current project;
 * - accepting an invitation link (…/#invite=TOKEN): signed in → add it to this account; not signed in → create an account.
 * The token travels in the URL fragment (never sent to the server in a page request) and is removed from the address bar.
 */
import { personName } from "./people";
import { apiErrorMessage, getAuthHeaders, type AuthStatus } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const day = (iso: string | null | undefined) => (iso ? String(iso).slice(0, 10) : "—");
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const hook: any = ((window as any).__mtFirmAccess = { firms: null, invitations: [], members: [], guests: [], lastLink: "" });

let pendingInvite: string | null = null;
try { pendingInvite = sessionStorage.getItem("mt_invite"); } catch { /* storage blocked */ }

function takeInviteFromUrl() {
  const m = location.hash.match(/(?:^#|&)invite=([A-Za-z0-9_-]{10,200})/);
  if (!m) return;
  pendingInvite = m[1];
  try { sessionStorage.setItem("mt_invite", pendingInvite); } catch { /* ignore */ }
  history.replaceState(null, "", location.pathname + location.search);
}
takeInviteFromUrl();

function clearInvite() {
  pendingInvite = null;
  try { sessionStorage.removeItem("mt_invite"); } catch { /* ignore */ }
}

function injectStyle() {
  if ($("firm-access-style")) return;
  const s = document.createElement("style");
  s.id = "firm-access-style";
  s.textContent = `
    .fa-modal .modal-card { max-width: 440px; }
    .fa-body { display: flex; flex-direction: column; gap: 10px; font-size: 13px; color: #e2e8f0; }
    .fa-body label { display: flex; flex-direction: column; gap: 4px; color: #94a3b8; font-size: 12px; }
    .fa-firm { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 8px 10px;
               border: 1px solid #1e293b; border-radius: 6px; }
    .fa-firm.active { border-color: #3b82f6; }
    .fa-err { color: #f87171; font-size: 12px; min-height: 1em; }
    .fa-link { width: 100%; font-family: monospace; font-size: 11px; }
    .fa-chip { color: #94a3b8; font-size: 11px; }
    #invite-modal { z-index: 3000; }`;
  document.head.appendChild(s);
}

function modal(id: string, title: string, body: string) {
  injectStyle();
  let m = $(id);
  if (!m) {
    m = document.createElement("div");
    m.id = id;
    m.className = "modal-backdrop fa-modal";
    document.body.appendChild(m);
  }
  m.innerHTML = `<div class="modal-card"><div class="modal-header"><span style="font-weight:600;color:#fff">${title}</span>
    <button class="modal-close-btn" data-close>×</button></div><div class="modal-body fa-body">${body}</div></div>`;
  m.style.display = "flex";
  const close = () => { m!.style.display = "none"; };
  m.querySelector("[data-close]")!.addEventListener("click", close);
  m.addEventListener("click", (e) => { if (e.target === m) close(); });
  return { el: m, close };
}

// ------------------------------------------------------------------ firm label + switcher (⋯ menu)
export function onAuthChecked(auth: AuthStatus) {
  const panel = $("menu-user-panel");
  let line = $("firm-current-line");
  let sw = $<HTMLButtonElement>("switch-firm-btn");
  if (panel && !line) {
    line = document.createElement("div");
    line.id = "firm-current-line";
    line.className = "menu-item menu-static";
    sw = document.createElement("button");
    sw.id = "switch-firm-btn";
    sw.className = "app-btn menu-item";
    sw.setAttribute("role", "menuitem");
    sw.textContent = "🏢 Switch firm…";
    sw.addEventListener("click", openSwitcher);
    const first = panel.querySelector(".menu-static");
    (first?.nextSibling ? panel.insertBefore(line, first.nextSibling) : panel.appendChild(line));
    panel.insertBefore(sw, line.nextSibling);
  }
  const signedIn = auth.auth_enabled && auth.authenticated && !!auth.firm_name;
  if (line) {
    line.style.display = signedIn ? "" : "none";
    line.innerHTML = signedIn ? `Firm: <b>${esc(auth.firm_name)}</b> <span class="fa-chip">(${esc(auth.role)})</span>` : "";
  }
  if (sw) sw.style.display = signedIn && (auth.firm_count ?? 1) > 1 ? "" : "none";
  hook.auth = auth;
  if (pendingInvite && auth.auth_enabled) showInvite(auth);
}

async function openSwitcher() {
  const r = await fetch("/api/me/firms", { headers: getAuthHeaders() });
  if (!r.ok) return;
  const d = (hook.firms = await r.json());
  const { el } = modal("firm-switch-modal", "🏢 Switch firm", `
    <div class="fa-chip">You work in one firm at a time. Projects, people and settings follow the firm you choose.</div>
    ${d.firms.map((f: any) => `<div class="fa-firm${f.active ? " active" : ""}">
      <span><b>${esc(f.name)}</b> <span class="fa-chip">${esc(f.role)}${f.home ? " · home firm" : ""}</span></span>
      ${f.active ? `<span class="fa-chip">current</span>` : `<button class="app-btn app-btn-sm" data-firm="${f.id}">Work here</button>`}
    </div>`).join("")}
    <div class="fa-err" id="firm-switch-err"></div>`);
  el.querySelectorAll<HTMLButtonElement>("[data-firm]").forEach((b) => b.addEventListener("click", async () => {
    const res = await fetch("/api/me/firm", { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ org_id: Number(b.dataset.firm) }) });
    if (!res.ok) { $("firm-switch-err").textContent = await apiErrorMessage(res, "Could not switch"); return; }
    location.replace(location.pathname + "?" + new URLSearchParams([...new URLSearchParams(location.search)].filter(([k]) => k !== "project")));
  }));
}

// ------------------------------------------------------------------ accept an invitation
function showInvite(auth: AuthStatus) {
  const signedIn = auth.authenticated;
  const { el, close } = modal("invite-modal", "✉️ You have been invited", signedIn
    ? `<div>Add this invitation to your account <b>${esc(auth.username)}</b>?</div>
       <div class="fa-chip">It may give you access to another firm, or to one project as a guest.</div>
       <div class="fa-err" id="invite-err"></div>
       <div style="display:flex;gap:8px;justify-content:flex-end"><button class="app-btn" id="invite-later">Not now</button>
       <button class="app-btn app-btn-primary" id="invite-accept">Accept</button></div>`
    : `<div>Create your account to accept. Already have one? Sign in first and the invitation will be offered again.</div>
       <label>Username <input id="invite-username" class="app-text-input" autocomplete="username"></label>
       <label>Password (at least 8 characters) <input id="invite-password" type="password" class="app-text-input" autocomplete="new-password"></label>
       <label>Repeat password <input id="invite-password2" type="password" class="app-text-input" autocomplete="new-password"></label>
       <div class="fa-err" id="invite-err"></div>
       <div style="display:flex;gap:8px;justify-content:flex-end"><button class="app-btn" id="invite-later">I'll sign in first</button>
       <button class="app-btn app-btn-primary" id="invite-accept">Create account</button></div>`);
  $("invite-later").addEventListener("click", close);
  $("invite-accept").addEventListener("click", async () => {
    const body: any = { token: pendingInvite };
    if (!signedIn) {
      body.username = $<HTMLInputElement>("invite-username").value.trim();
      body.password = $<HTMLInputElement>("invite-password").value;
      if (body.password !== $<HTMLInputElement>("invite-password2").value) { $("invite-err").textContent = "The passwords do not match"; return; }
    }
    const r = await fetch("/api/invitations/accept", { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
    if (!r.ok) {
      $("invite-err").textContent = await apiErrorMessage(r, "The invitation could not be used");
      if (r.status === 400 && /not valid|expired/.test($("invite-err").textContent || "")) clearInvite();
      return;
    }
    const d = await r.json();
    clearInvite();
    hook.accepted = d;
    el.querySelector(".fa-body")!.innerHTML = signedIn
      ? `<div>Done. ${d.kind === "guest" ? "The project is now in your project list." : "Use ⋯ → 🏢 Switch firm to work in the new firm."}</div>
         <div style="text-align:right"><button class="app-btn app-btn-primary" id="invite-done">OK</button></div>`
      : `<div>Your account <b>${esc(d.username)}</b> is ready. Sign in with it now.</div>
         <div style="text-align:right"><button class="app-btn app-btn-primary" id="invite-done">Sign in</button></div>`;
    $("invite-done").addEventListener("click", () => location.reload());
  });
}

// ------------------------------------------------------------------ Firm settings → People
export function accessSectionsHtml() {
  return `
    <section id="firm-people">
      <h4>Invite people</h4>
      <div class="firm-row">
        <label>Invite as <select id="inv-kind" class="app-select">
          <option value="member">Member of the firm</option><option value="guest">Guest of this project</option></select></label>
        <label>Role <select id="inv-role" class="app-select"></select></label>
        <label id="inv-days-wrap" style="display:none">Access for (days) <input id="inv-days" class="app-text-input" type="number" min="1" max="3650" placeholder="no end"></label>
        <label>Note <input id="inv-note" class="app-text-input" maxlength="200" placeholder="e.g. who it is for"></label>
        <button id="inv-create" class="app-btn app-btn-sm">Create link</button>
      </div>
      <div id="inv-link-box" class="firm-row" style="display:none">
        <input id="inv-link" class="app-text-input fa-link" readonly>
        <button id="inv-copy" class="app-btn app-btn-sm">Copy</button>
        <span class="firm-quiet">Shown once. Works one time, for 7 days. Send it to the person yourself.</span>
      </div>
      <h4>Invitations</h4><div id="inv-list"></div>
      <h4>Members from other firms</h4><div id="members-list"></div>
      <h4 id="guests-title">Guests of this project</h4><div id="guests-list"></div>
      <div id="people-status" class="firm-quiet"></div>
    </section>`;
}

export function setupAccessSections(getProjectId: () => number | null) {
  const status = (t: string) => ($("people-status").textContent = t);
  const roles = () => {
    const guest = $<HTMLSelectElement>("inv-kind").value === "guest";
    $<HTMLSelectElement>("inv-role").innerHTML = (guest ? ["viewer", "editor"] : ["viewer", "editor", "admin"])
      .map((r) => `<option value="${r}">${r}</option>`).join("");
    $("inv-days-wrap").style.display = guest ? "" : "none";
  };
  $("inv-kind").addEventListener("change", roles);
  roles();

  $("inv-create").addEventListener("click", async () => {
    const kind = $<HTMLSelectElement>("inv-kind").value;
    const body: any = { kind, role: $<HTMLSelectElement>("inv-role").value, note: $<HTMLInputElement>("inv-note").value.trim() };
    if (kind === "guest") {
      const pid = getProjectId();
      if (!pid) { status("Open a project first to invite a guest to it."); return; }
      body.project_id = pid;
      const d = $<HTMLInputElement>("inv-days").value.trim();
      if (d) body.guest_days = Math.round(Number(d));
    }
    const r = await fetch("/api/firm/invitations", { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
    if (!r.ok) { status(await apiErrorMessage(r, "Could not create the invitation")); return; }
    const inv = await r.json();
    hook.lastLink = `${location.origin}/#invite=${inv.token}`;
    $<HTMLInputElement>("inv-link").value = hook.lastLink;
    $("inv-link-box").style.display = "";
    status("");
    await load();
  });
  $("inv-copy").addEventListener("click", async () => {
    const i = $<HTMLInputElement>("inv-link");
    i.select();
    try { await navigator.clipboard.writeText(i.value); status("Link copied."); } catch { status("Select the link and copy it."); }
  });

  const act = async (url: string) => {
    const r = await fetch(url, { method: "DELETE", headers: getAuthHeaders() });
    status(r.ok ? "Done." : await apiErrorMessage(r, "That did not work"));
    await load();
  };

  async function load() {
    $("inv-link-box").style.display = hook.lastLink && $<HTMLInputElement>("inv-link").value ? "" : "none";
    const pid = getProjectId();
    const [ri, rm, rg] = await Promise.all([
      fetch("/api/firm/invitations", { headers: getAuthHeaders() }),
      fetch("/api/firm/members", { headers: getAuthHeaders() }),
      pid ? fetch(`/api/projects/${pid}/guests`, { headers: getAuthHeaders() }) : Promise.resolve(null),
    ]);
    hook.invitations = ri.ok ? await ri.json() : [];
    hook.members = rm.ok ? await rm.json() : [];
    hook.guests = rg && rg.ok ? await rg.json() : [];
    $("inv-list").innerHTML = hook.invitations.length ? `<table><thead><tr><th>Kind</th><th>Role</th><th>Project</th><th>Note</th><th>Expires</th><th>State</th><th></th></tr></thead><tbody>${
      hook.invitations.map((i: any) => `<tr><td>${esc(i.kind)}</td><td>${esc(i.role)}</td><td>${esc(i.project_name ?? "")}</td><td>${esc(i.note)}</td>
        <td>${day(i.expires_at)}</td><td>${esc(i.state)}</td><td>${i.state === "open" ? `<button class="app-btn app-btn-sm" data-cancel="${i.id}">Cancel</button>` : ""}</td></tr>`).join("")
    }</tbody></table>` : `<div class="firm-quiet">No invitations yet.</div>`;
    $("members-list").innerHTML = hook.members.length ? `<table><thead><tr><th>Person</th><th>Home firm</th><th>Role here</th><th></th></tr></thead><tbody>${
      hook.members.map((m: any) => `<tr><td>${esc(personName(m.username))}</td><td>${esc(m.home_firm)}</td><td>${esc(m.role)}</td>
        <td><button class="app-btn app-btn-sm" data-member="${m.id}">Remove</button></td></tr>`).join("")
    }</tbody></table>` : `<div class="firm-quiet">Nobody from another firm.</div>`;
    $("guests-title").style.display = pid ? "" : "none";
    $("guests-list").style.display = pid ? "" : "none";
    $("guests-list").innerHTML = hook.guests.length ? `<table><thead><tr><th>Guest</th><th>Role</th><th>Access until</th><th></th></tr></thead><tbody>${
      hook.guests.map((g: any) => `<tr><td>${esc(personName(g.username))}</td><td>${esc(g.role)}</td><td>${g.expires_at ? day(g.expires_at) : "no end"}${g.expired ? " (expired)" : ""}</td>
        <td><button class="app-btn app-btn-sm" data-guest="${g.user_id}">Remove</button></td></tr>`).join("")
    }</tbody></table>` : `<div class="firm-quiet">No guests on this project.</div>`;
    document.querySelectorAll<HTMLButtonElement>("#inv-list [data-cancel]").forEach((b) => b.onclick = () => act(`/api/firm/invitations/${b.dataset.cancel}`));
    document.querySelectorAll<HTMLButtonElement>("#members-list [data-member]").forEach((b) => b.onclick = () => act(`/api/firm/members/${b.dataset.member}`));
    document.querySelectorAll<HTMLButtonElement>("#guests-list [data-guest]").forEach((b) => b.onclick = () => act(`/api/projects/${getProjectId()}/guests/${b.dataset.guest}`));
    hook.loaded = true;
  }
  return load;
}

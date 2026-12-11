/**
 * ACC connector (Project ▾ → ☁ ACC), separate from the normal upload (2026-11-10).
 * Sign in with Autodesk, browse hub → project → folders, and make a link set: geometry from .ifc files (downloaded and
 * shown in 3D) + parameters from one .nwd / .nwc (read from the translation ACC already made), linked by GlobalId.
 * The element panel shows the linked NWD parameters ("☁ ACC parameters"). Server: app/acc.py, app/api/acc.py.
 */
import { apiErrorMessage, getAuthHeaders, isOldServer, OLD_SERVER_MSG } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const nf = (v: any) => (typeof v === "number" ? v.toLocaleString("en-GB") : "—");
const mb = (b: any) => (typeof b === "number" ? `${(b / 1048576).toFixed(b > 1048576 * 10 ? 0 : 1)} MB` : "");

type Entry = { id: string; name: string; kind: "folder" | "geometry" | "params" | "other"; version?: number; size?: number; modified?: string };

async function call(method: string, url: string, body?: any): Promise<any> {
  const res = await fetch(url, { method, credentials: "include", headers: getAuthHeaders(body ? { "Content-Type": "application/json" } : {}),
    body: body ? JSON.stringify(body) : undefined });
  if (!res.ok) {
    if (await isOldServer(res)) throw new Error(OLD_SERVER_MSG);
    throw new Error(await apiErrorMessage(res, "ACC"));
  }
  return res.json();
}

export function setupAcc(getViewer: () => any, getProjectIdRaw: () => number | null, canEdit: () => boolean, isAdmin: () => boolean,
                         refreshModels: () => Promise<void> | void) {
  // the project chosen in the top bar, even while the page is still loading it
  const getProjectId = (): number | null => {
    const id = getProjectIdRaw();
    if (id) return id;
    const v = Number((document.getElementById("project-select") as HTMLSelectElement | null)?.value);
    return Number.isInteger(v) && v > 0 ? v : null;
  };
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-acc-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-acc-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Autodesk Construction Cloud: import IFC models (3D + data) and keep them in step with ACC";
  btn.textContent = "☁ ACC";
  menu.appendChild(btn);

  const style = document.createElement("style");
  style.textContent = `
    #acc-panel { position: fixed; top: 56px; right: 0; bottom: 0; width: min(560px, 100vw); z-index: 61; background: #0b1220f7;
      border-left: 2px solid #1e3a5f; color: #e2e8f0; font-size: 12px; display: flex; flex-direction: column; }
    #acc-panel .acc-head { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border-bottom: 1px solid #1e293b; }
    #acc-panel .acc-body { overflow: auto; padding: 10px 12px 40px; flex: 1; }
    #acc-panel h4 { margin: 14px 0 6px; font-size: 12px; color: #93c5fd; text-transform: uppercase; letter-spacing: .04em; }
    #acc-panel .acc-card { background: #0f172a; border: 1px solid #1e293b; border-radius: 6px; padding: 10px; margin-bottom: 8px; }
    #acc-panel .acc-row { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin: 4px 0; }
    #acc-panel .acc-muted { color: #94a3b8; } #acc-panel .acc-err { color: #fca5a5; } #acc-panel .acc-ok { color: #86efac; }
    #acc-panel .acc-files { max-height: 280px; overflow: auto; border: 1px solid #1e293b; border-radius: 4px; }
    #acc-panel .acc-file { user-select: none; display: flex; gap: 6px; align-items: center; padding: 4px 6px; border-bottom: 1px solid #111c30; }
    #acc-panel .acc-file:hover { background: #13203a; } #acc-panel .acc-file .nm { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    #acc-panel .acc-tag { font-size: 10px; padding: 1px 6px; border-radius: 9px; background: #1e293b; color: #cbd5e1; }
    #acc-panel .acc-tag.geo { background: #064e3b; color: #a7f3d0; } #acc-panel .acc-tag.par { background: #3b0764; color: #e9d5ff; }
    #acc-panel input.app-input, #acc-panel select.app-select { min-width: 0; }
    #acc-panel table { border-collapse: collapse; width: 100%; } #acc-panel td { padding: 2px 4px; border-bottom: 1px solid #111c30; }
    #acc-panel a { color: #93c5fd; font-size: 12px; text-decoration: none; } #acc-panel a:hover { text-decoration: underline; }
    #acc-panel summary { font-size: 12px; }
    .acc-params summary { cursor: pointer; color: #c4b5fd; font-weight: 600; font-size: 12px; margin: 4px 0; }
    .acc-params table { width: 100%; border-collapse: collapse; font-size: 11px; } .acc-params td { padding: 2px 4px; border-bottom: 1px solid #1e293b; vertical-align: top; }
    .acc-params td:first-child { color: #94a3b8; width: 45%; }`;
  document.head.appendChild(style);

  const panel = document.createElement("div");
  panel.id = "acc-panel";
  panel.style.display = "none";
  panel.innerHTML = `
    <div class="acc-head"><b>☁ ACC</b><span class="acc-muted">IFC models from Autodesk Construction Cloud: 3D and data, kept in step</span>
      <span style="flex:1"></span><button class="app-btn app-btn-sm" id="acc-close" title="Close">×</button></div>
    <div class="acc-body">
      <div id="acc-conn" class="acc-card"></div>
      <h4>Link sets in this project</h4><div id="acc-sets"></div>
      <h4 id="acc-new-h">New link set</h4><div id="acc-new" class="acc-card"></div>
      <div id="acc-report"></div>
    </div>`;
  document.body.appendChild(panel);
  const $ = <T extends HTMLElement>(sel: string) => panel.querySelector(sel) as T;
  let status: any = null;
  let poll: any = null;
  let wasRunning = new Set<string>();
  // wizard state
  const wiz: any = { hubs: [], hub: null, projects: [], project: null, path: [] as Array<{ id: string; name: string }>, entries: [] as Entry[],
    geometry: new Map<string, Entry>(), params: null as Entry | null, follow: null as { id: string; name: string } | null };

  btn.addEventListener("click", () => { panel.style.display === "none" ? open() : close(); });
  $("#acc-close").addEventListener("click", close);

  function close() { panel.style.display = "none"; if (poll) clearInterval(poll); poll = null; }
  async function open() {
    panel.style.display = "flex";
    await renderConn();
    await renderSets();
    renderWizard();
  }

  async function renderConn() {
    const el = $("#acc-conn");
    try { status = await call("GET", "/api/acc/status"); } catch (e: any) { el.innerHTML = `<span class="acc-err">${esc(e.message)}</span>`; return; }
    const app = status.app || {};
    let html = "";
    if (status.connected && status.access === "app") html += `<div class="acc-row"><span class="acc-ok">● Connected to Autodesk (APS app access)</span>
      <span class="acc-muted">no personal sign-in needed</span></div>`;
    else if (status.connected) html += `<div class="acc-row"><span class="acc-ok">● Connected to Autodesk</span><span style="flex:1"></span>
      ${canEdit() ? `<button class="app-btn app-btn-sm" id="acc-logout">Disconnect</button>` : ""}</div>`;
    else if (status.configured) html += `<div class="acc-row"><span class="acc-muted">Not connected.</span>
      ${canEdit() ? `<button class="app-btn app-btn-sm" id="acc-login">🔑 Connect with Autodesk</button>` : `<span class="acc-muted">Editors and admins connect.</span>`}</div>`;
    else html += `<div class="acc-muted">The APS app is not set up yet. ${isAdmin() ? "Enter its Client ID and Secret below." : "Ask an admin to enter the APS app's Client ID and Secret."}</div>`;
    const fromEnv: string[] = app.from_env || [];
    if (isAdmin() && fromEnv.includes("client_id") && fromEnv.includes("client_secret")) {
      html += `<div class="acc-muted" style="margin-top:6px">APS app: Client ID and Secret come from <code>${esc(app.env_file)}</code>
        (access: ${app.access === "app" ? "APS app access" : "each editor signs in"}). Edit that file and restart to change them.</div>`;
    } else if (isAdmin()) {
      html += `<details ${status.configured ? "" : "open"} style="margin-top:6px"><summary class="acc-muted">APS app (admin)</summary>
        <div class="acc-row"><label style="width:90px">Client ID</label><input id="acc-cid" class="app-input" style="flex:1" value="${esc(app.client_id || "")}"></div>
        <div class="acc-row"><label style="width:90px">Client Secret</label><input id="acc-sec" type="password" autocomplete="new-password" class="app-input" style="flex:1"
          placeholder="${app.secret_set ? "saved (leave empty to keep)" : "paste the secret from aps.autodesk.com"}"></div>
        <div class="acc-row"><label style="width:90px">Callback URL</label><input id="acc-cb" class="app-input" style="flex:1" value="${esc(app.callback_url || "")}"></div>
        <div class="acc-row"><label style="width:90px">Access</label><select id="acc-access" class="app-select" style="flex:1">
          <option value="app" ${app.access === "app" ? "selected" : ""}>APS app access (no sign-in; the app is a Custom Integration in ACC)</option>
          <option value="user" ${app.access === "user" ? "selected" : ""}>Each editor signs in with Autodesk (needs the callback URL on the APS app)</option></select></div>
        ${(app.from_env || []).length ? `<div class="acc-muted">From ${esc(app.env_file)}: ${esc(app.from_env.join(", "))} (the .env file wins over these boxes).</div>` : ""}
        <div class="acc-row"><button class="app-btn app-btn-sm" id="acc-save-app">💾 Save</button><span id="acc-app-msg" class="acc-muted"></span></div>
        <div class="acc-muted">Put the same callback URL on the APS app page (Callback URL), and ask the ACC account admin to add the
          Client ID under Account Admin → Custom Integrations. The secret stays on this computer and is never shown again.</div></details>`;
    }
    el.innerHTML = html;
    el.querySelector("#acc-login")?.addEventListener("click", async () => {
      try { location.href = (await call("POST", "/api/acc/login")).url; } catch (e: any) { alert(e.message); }
    });
    el.querySelector("#acc-logout")?.addEventListener("click", async () => { await call("POST", "/api/acc/logout"); await renderConn(); renderWizard(); });
    el.querySelector("#acc-save-app")?.addEventListener("click", async () => {
      const msg = el.querySelector("#acc-app-msg") as HTMLElement;
      try {
        await call("PUT", "/api/acc/app", { client_id: (el.querySelector("#acc-cid") as HTMLInputElement).value,
          client_secret: (el.querySelector("#acc-sec") as HTMLInputElement).value || null, callback_url: (el.querySelector("#acc-cb") as HTMLInputElement).value,
          access: (el.querySelector("#acc-access") as HTMLSelectElement).value });
        await renderConn(); renderWizard();
      } catch (e: any) { msg.className = "acc-err"; msg.textContent = e.message; }
    });
  }

  // ------------------------------------------------------------------------------------------------ link sets
  let projectModelCount = 0;
  const othersInProject = (s: any) => projectModelCount > s.geometry.filter((g: any) => g.model_id).length;

  /** Per-model progress and the import check (every IFC product stored; quantities and materials prepared). */
  function modelSummary(s: any): string {
    const geo: any[] = s.geometry;
    if (!geo.length) return `<div class="acc-muted">No IFC files yet: press ⟳ Sync IFC from ACC.</div>`;
    const n = (f: (g: any) => boolean) => geo.filter(f).length;
    const imported = n((g) => !!g.model_id), ready = n((g) => g.status === "ready"), failed = n((g) => g.status === "failed");
    const checked = geo.filter((g) => g.report);
    const sum = (k: (r: any) => number) => checked.reduce((a, g) => a + (k(g.report) || 0), 0);
    const missing = sum((r) => r.missing_in_store), products = sum((r) => r.ifc_products);
    const qm = sum((r) => r.quantities?.from_model), qg = sum((r) => r.quantities?.from_geometry), qn = sum((r) => r.quantities?.none);
    let html = `<div class="acc-row"><span>${geo.length} IFC file(s)</span><span class="acc-muted">${imported} imported · ${ready} ready in 3D${failed ? ` · <span class="acc-err">${failed} failed</span>` : ""}
      · ${checked.length} checked</span></div>`;
    if (checked.length) html += `<div class="acc-row"><span class="${missing ? "acc-err" : "acc-ok"}">${missing ? `⚠ ${nf(missing)} of ${nf(products)} IFC elements are not in the store`
      : `✓ All ${nf(products)} IFC elements stored`}</span><span class="acc-muted">${nf(sum((r) => r.property_values))} parameter values ·
      quantities: ${nf(qm)} from the model, ${nf(qg)} measured from geometry, ${nf(qn)} none · ${nf(sum((r) => r.elements_with_material))} with materials</span></div>`;
    html += `<details><summary class="acc-muted">Files</summary><table>${geo.map((g) => `<tr><td title="${esc(g.name)}">${esc(g.name)}</td>
      <td>${g.version ? `V${g.version}` : "—"}</td><td>${esc(g.status || "not imported")}</td>
      <td>${g.report ? (g.report.missing_in_store ? `<span class="acc-err">⚠ ${nf(g.report.missing_in_store)} missing</span>` : `<span class="acc-ok">✓ ${nf(g.report.ifc_products)}</span>`) : ""}</td></tr>`).join("")}</table></details>`;
    return html;
  }

  async function renderSets() {
    const el = $("#acc-sets");
    const pid = getProjectId();
    if (!pid) {
      el.innerHTML = `<div class="acc-err">No project is open: the project list did not load. Reload the page (Ctrl + F5); if it stays empty, restart Masterplan Twin.</div>`;
      setTimeout(() => { if (panel.style.display !== "none" && getProjectId()) renderSets(); }, 3000);
      return;
    }
    let sets: any[] = [];
    try {
      sets = await call("GET", `/api/projects/${pid}/acc/sets`);
      projectModelCount = (await call("GET", `/api/projects/${pid}/models`)).filter((m: any) => m.is_latest !== false).length;
    } catch (e: any) { el.innerHTML = `<div class="acc-err">${esc(e.message)}</div>`; return; }
    const busy = (s: any) => s.running || s.geometry.some((g: any) => g.model_id && !["ready", "failed"].includes(g.status))
      || s.geometry.some((g: any) => g.status === "ready" && !g.report);
    const running = new Set(sets.filter(busy).map((s) => s.id));
    if ([...wasRunning].some((id) => !running.has(id))) await refreshModels(); // a job finished: new model versions may exist
    wasRunning = running;
    if (running.size && !poll) poll = setInterval(renderSets, 3000);
    if (!running.size && poll) { clearInterval(poll); poll = null; }
    if (!sets.length) { el.innerHTML = `<div class="acc-muted">None yet. Make one below.</div>`; return; }
    el.innerHTML = sets.map((s) => {
      const st = s.state || {}; const k = s.stats;
      return `<div class="acc-card" data-id="${esc(s.id)}">
        <div class="acc-row"><b>${esc(s.name)}</b><span class="acc-muted">${esc(s.acc_project?.name || "")}</span><span style="flex:1"></span>
          ${s.running ? `<span class="acc-muted">⏳ working…</span>` : ""}</div>
        ${s.folder ? `<div class="acc-muted">📁 Follows the ACC folder “${esc(s.folder.name)}”: new IFC files there are imported too.</div>` : ""}
        ${modelSummary(s)}
        ${s.params ? `<div class="acc-row"><span class="acc-tag par" title="Parameters">${esc(s.params.name)}${s.params.version ? ` · V${s.params.version}` : ""}</span></div>` : ""}
        <div class="${st.error ? "acc-err" : "acc-muted"}">${esc(st.message || "")}</div>
        ${k ? `<div class="acc-row"><span class="acc-ok">${nf(k.linked_ifc_elements)} of ${nf(k.ifc_elements)} IFC elements linked (${k.linked_pct}%)</span>
          <span class="acc-muted">${Object.entries(k.by_method || {}).map(([m, n]) => `${esc(m)}: ${nf(n)}`).join(" · ")}</span></div>` : ""}
        ${canEdit() ? `<div class="acc-row">
          ${s.geometry.some((g: any) => g.model_id) && othersInProject(s) ? `<button class="app-btn app-btn-sm app-btn-primary" data-act="own-project" ${s.running ? "disabled" : ""}
            title="Move this set's models into their own project with its own origin, away from the other models here">⇢ Own project</button>` : ""}
          ${s.geometry.some((g: any) => g.status === "ready") ? `<button class="app-btn app-btn-sm" data-act="reread" ${s.running ? "disabled" : ""}
            title="Read the IFC files already on this computer again (no download). Use it once after an update that reads more data: type parameters, classification codes.">↻ Re-read data</button>` : ""}
          <button class="app-btn app-btn-sm" data-act="import-geometry" ${s.running ? "disabled" : ""} title="Bring in what changed in ACC: new IFC versions become model versions; unchanged files are skipped">⟳ Sync IFC from ACC</button>
          ${s.params ? `<button class="app-btn app-btn-sm" data-act="read-parameters" ${s.running ? "disabled" : ""} title="Read the latest NWD/NWC parameters from ACC, then link">⬇ Read NWD parameters</button>
          <button class="app-btn app-btn-sm" data-act="link" ${s.running ? "disabled" : ""} title="Link again by GlobalId (after the 3D models are ready)">🔗 Link</button>
          <button class="app-btn app-btn-sm" data-act="report" title="Linked / not linked">📋 Report</button>` : ""}
          <button class="app-btn app-btn-sm" data-act="delete" ${s.running ? "disabled" : ""} title="Delete this link set (the imported models stay)">🗑</button></div>` : ""}
      </div>`;
    }).join("");
    el.querySelectorAll<HTMLButtonElement>("button[data-act]").forEach((b) => b.addEventListener("click", async () => {
      const id = (b.closest("[data-id]") as HTMLElement).dataset.id!;
      const act = b.dataset.act!;
      try {
        if (act === "report") return showReport(id);
        if (act === "own-project") {
          const set = sets.find((x) => x.id === id);
          const name = prompt("Name of the new project for these models:", set?.acc_project?.name || set?.name || "ACC project");
          if (!name) return;
          b.disabled = true; b.textContent = "Moving…";
          const r = await call("POST", `/api/projects/${pid}/acc/sets/${id}/own-project`, { name });
          location.href = `/?project=${r.project_id}&acc=open`;
          return;
        }
        if (act === "delete") {
          if (!confirm("Delete this link set? The imported IFC models stay in the project.")) return;
          await call("DELETE", `/api/projects/${pid}/acc/sets/${id}`);
        } else await call("POST", `/api/projects/${pid}/acc/sets/${id}/${act}`);
      } catch (e: any) { alert(e.message); }
      await renderSets();
    }));
  }

  async function showReport(id: string) {
    const pid = getProjectId();
    const el = $("#acc-report");
    try {
      const r = await call("GET", `/api/projects/${pid}/acc/sets/${id}/report`);
      const k = r.stats;
      if (!k) { el.innerHTML = `<div class="acc-card acc-muted">Not linked yet: import the geometry, read the parameters, then 🔗 Link.</div>`; return; }
      const items = Object.entries(r.linked as Record<string, string[]>).flatMap(([m, gs]) => gs.map((g) => ({ model_id: Number(m), global_id: g })));
      el.innerHTML = `<h4>Report · ${esc(r.set.name)}</h4><div class="acc-card">
        <table><tr><td>NWD objects with parameters</td><td>${nf(k.nwd_with_parameters)}</td></tr>
        <tr><td>IFC elements</td><td>${nf(k.ifc_elements)}</td></tr>
        <tr><td>IFC elements linked</td><td class="acc-ok">${nf(k.linked_ifc_elements)} (${k.linked_pct}%)</td></tr>
        ${Object.entries(k.by_method || {}).map(([m, n]) => `<tr><td>&nbsp;&nbsp;by ${esc(m)}</td><td>${nf(n)}</td></tr>`).join("")}
        <tr><td>NWD objects not linked</td><td>${nf(k.unmatched_nwd)}</td></tr></table>
        <div class="acc-row"><button class="app-btn app-btn-sm" id="acc-hl">◎ Highlight linked in 3D</button>
          <button class="app-btn app-btn-sm" id="acc-only">👁 Show only linked</button><button class="app-btn app-btn-sm" id="acc-all">↺ Show all</button></div>
        ${r.unmatched.length ? `<details><summary class="acc-muted">First ${r.unmatched.length} NWD objects not linked</summary><table>
          <tr><td class="acc-muted">Name</td><td class="acc-muted">Source file</td><td class="acc-muted">Element ID</td><td class="acc-muted">Had a GUID</td></tr>
          ${r.unmatched.map((u: any) => `<tr><td>${esc(u.name)}</td><td>${esc(u.source)}</td><td>${esc(u.element_id)}</td><td>${u.had_guid ? "yes" : "no"}</td></tr>`).join("")}</table>
          <div class="acc-muted">Objects with no GUID and no Element ID cannot be linked. Export the NWC from Revit with "Convert element IDs"
            and "Convert element properties" on, or add the IfcGUID parameter in Revit (IFC export → "Store the IFC GUID").</div></details>` : ""}
      </div>`;
      el.querySelector("#acc-hl")?.addEventListener("click", async () => { await getViewer()?.highlightItems(items); });
      el.querySelector("#acc-only")?.addEventListener("click", async () => { await getViewer()?.showOnlyItems(items); });
      el.querySelector("#acc-all")?.addEventListener("click", async () => { await getViewer()?.unhideAll(); });
      el.scrollIntoView({ behavior: "smooth" });
    } catch (e: any) { el.innerHTML = `<div class="acc-err">${esc(e.message)}</div>`; }
  }

  // ------------------------------------------------------------------------------------------------ new link set
  function renderWizard() {
    const el = $("#acc-new");
    const show = canEdit();
    $("#acc-new-h").style.display = el.style.display = show ? "" : "none";
    if (!show) return;
    if (!status?.connected) { el.innerHTML = `<div class="acc-muted">Connect with Autodesk first.</div>`; return; }
    const crumbs = wiz.path.map((p: any, i: number) => `<a href="#" data-crumb="${i}">${esc(p.name)}</a>`).join(" / ");
    el.innerHTML = `
      <div class="acc-row"><label style="width:60px">Hub</label><select id="acc-hub" class="app-select" style="flex:1"><option value="">Loading…</option></select></div>
      <div class="acc-row"><label style="width:60px">Project</label><select id="acc-proj" class="app-select" style="flex:1" ${wiz.hub ? "" : "disabled"}>
        <option value="">${wiz.hub ? "Choose…" : "Choose a hub first"}</option></select></div>
      ${wiz.project ? `<div class="acc-row acc-muted">📁 ${crumbs || "Folders"}</div><div class="acc-files" id="acc-files"><div class="acc-muted" style="padding:6px">Loading…</div></div>` : ""}
      <div id="acc-sum"></div>
      <div class="acc-row"><label title="Real-world models far from the models already here are hard to view together">
        <input type="checkbox" id="acc-newproj" ${wiz.newProject !== false ? "checked" : ""}> Put these models in a new project of their own (recommended)</label></div>
      <div class="acc-row"><input id="acc-name" class="app-input" style="flex:1" placeholder="Link set name" value="${esc(wiz.name || "")}">
        <button class="app-btn app-btn-sm" id="acc-create" ${wiz.geometry.size || wiz.follow ? "" : "disabled"}>＋ Create link set</button></div>
      <div id="acc-wiz-msg" class="acc-err"></div>`;
    const hubSel = $("#acc-hub") as HTMLSelectElement;
    const projSel = $("#acc-proj") as HTMLSelectElement;
    const fillHubs = () => {
      hubSel.innerHTML = `<option value="">Choose…</option>` + wiz.hubs.map((h: any) => `<option value="${esc(h.id)}" ${wiz.hub?.id === h.id ? "selected" : ""}>${esc(h.name)}</option>`).join("");
    };
    if (wiz.hubs.length) fillHubs();
    else call("GET", "/api/acc/hubs").then((h) => { wiz.hubs = h; fillHubs(); }).catch((e) => { $("#acc-wiz-msg").textContent = e.message; });
    if (wiz.hub) {
      const fill = () => { projSel.innerHTML = `<option value="">Choose…</option>` + wiz.projects.map((p: any) => `<option value="${esc(p.id)}" ${wiz.project?.id === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join(""); };
      if (wiz.projects.length) fill();
      else call("GET", `/api/acc/hubs/${encodeURIComponent(wiz.hub.id)}/projects`).then((p) => { wiz.projects = p; fill(); }).catch((e) => { $("#acc-wiz-msg").textContent = e.message; });
    }
    hubSel.addEventListener("change", () => {
      wiz.hub = wiz.hubs.find((h: any) => h.id === hubSel.value) || null;
      Object.assign(wiz, { projects: [], project: null, path: [], entries: [], follow: null }); wiz.geometry.clear(); wiz.params = null;
      renderWizard();
    });
    projSel.addEventListener("change", () => {
      wiz.project = wiz.projects.find((p: any) => p.id === projSel.value) || null;
      Object.assign(wiz, { path: [], entries: [], follow: null }); wiz.geometry.clear(); wiz.params = null;
      renderWizard();
    });
    el.querySelectorAll<HTMLAnchorElement>("a[data-crumb]").forEach((a) => a.addEventListener("click", (ev) => {
      ev.preventDefault(); wiz.path = wiz.path.slice(0, Number(a.dataset.crumb) + 1); wiz.entries = []; renderWizard();
    }));
    ($("#acc-name") as HTMLInputElement).addEventListener("input", (ev) => (wiz.name = (ev.target as HTMLInputElement).value));
    $("#acc-create").addEventListener("click", createSet);
    ($("#acc-newproj") as HTMLInputElement).addEventListener("change", (ev) => (wiz.newProject = (ev.target as HTMLInputElement).checked));
    refreshSummary();
    if (wiz.project) loadFolder();
  }

  /** The "what is chosen" lines and the Create button, without redrawing the file list (keeps its scroll position). */
  function refreshSummary() {
    const sum = $("#acc-sum");
    if (!sum) return;
    sum.innerHTML = `<div class="acc-row" style="margin-top:8px"><span class="acc-tag geo">IFC models</span>
        <span>${wiz.geometry.size ? `${wiz.geometry.size} file(s) ticked` : `<span class="acc-muted">tick .ifc files (Shift+click ticks a range), or follow a folder</span>`}
        ${wiz.follow ? ` · follows “${esc(wiz.follow.name)}”` : ""}</span>
        ${wiz.geometry.size ? `<a href="#" id="acc-untick">clear</a>` : ""}</div>
      ${wiz.params ? `<div class="acc-row"><span class="acc-tag par">Extra parameters</span><span>${esc(wiz.params.name)}</span>
        <a href="#" id="acc-no-par">remove</a></div>` : ""}`;
    ($("#acc-create") as HTMLButtonElement).disabled = !(wiz.geometry.size || wiz.follow);
    const nameEl = $("#acc-name") as HTMLInputElement;
    if (nameEl && wiz.name && !nameEl.value) nameEl.value = wiz.name;
    const box = panel.querySelector("#acc-files");
    box?.querySelectorAll<HTMLInputElement>("input[data-geo]").forEach((c) => (c.checked = wiz.geometry.has(c.dataset.geo!)));
    box?.querySelectorAll<HTMLInputElement>("input[data-par]").forEach((c) => (c.checked = wiz.params?.id === c.dataset.par));
    sum.querySelector("#acc-no-par")?.addEventListener("click", (ev) => { ev.preventDefault(); wiz.params = null; refreshSummary(); });
    sum.querySelector("#acc-untick")?.addEventListener("click", (ev) => { ev.preventDefault(); wiz.geometry.clear(); refreshSummary(); });
  }

  async function loadFolder() {
    const box = $("#acc-files");
    if (!box) return;
    try {
      if (!wiz.entries.length) {
        wiz.entries = wiz.path.length
          ? await call("GET", `/api/acc/projects/${encodeURIComponent(wiz.project.id)}/folders/${encodeURIComponent(wiz.path[wiz.path.length - 1].id)}`)
          : await call("GET", `/api/acc/hubs/${encodeURIComponent(wiz.hub.id)}/projects/${encodeURIComponent(wiz.project.id)}/folders`);
      }
    } catch (e: any) { box.innerHTML = `<div class="acc-err" style="padding:6px">${esc(e.message)}</div>`; return; }
    const rows = wiz.entries.filter((e: Entry) => e.kind !== "other");
    const others = wiz.entries.length - rows.length;
    const ifcs = rows.filter((e: Entry) => e.kind === "geometry");
    const here = wiz.path[wiz.path.length - 1];
    box.innerHTML = (wiz.path.length ? `<div class="acc-file"><a href="#" data-up="1">⬆ Up</a>
      ${ifcs.length ? `<span style="flex:1"></span><a href="#" id="acc-tick-all">☑ Tick all ${ifcs.length} IFC</a>` : ""}
      ${here ? `<label title="IFC files added to this folder later are imported on the next sync"><input type="checkbox" id="acc-follow" ${wiz.follow?.id === here.id ? "checked" : ""}> follow this folder</label>` : ""}</div>` : "") + (rows.map((e: Entry) => {
      if (e.kind === "folder") return `<div class="acc-file"><span>📁</span><a href="#" class="nm" data-folder="${esc(e.id)}">${esc(e.name)}</a></div>`;
      const meta = `<span class="acc-muted">${e.version ? `V${e.version}` : ""} ${mb(e.size)}</span>`;
      if (e.kind === "geometry") return `<label class="acc-file"><input type="checkbox" data-geo="${esc(e.id)}" ${wiz.geometry.has(e.id) ? "checked" : ""}>
        <span class="acc-tag geo">IFC</span><span class="nm" title="${esc(e.name)}">${esc(e.name)}</span>${meta}</label>`;
      return `<label class="acc-file"><input type="radio" name="acc-par" data-par="${esc(e.id)}" ${wiz.params?.id === e.id ? "checked" : ""}>
        <span class="acc-tag par">${esc(e.name.split(".").pop()!.toUpperCase())}</span><span class="nm" title="${esc(e.name)}">${esc(e.name)}</span>${meta}</label>`;
    }).join("") || `<div class="acc-muted" style="padding:6px">No folders, IFC, NWD or NWC files here.</div>`)
      + (others ? `<div class="acc-muted" style="padding:4px 6px">${others} other file(s) hidden</div>` : "");
    const defaultName = () => { if (!wiz.name && here) wiz.name = `${wiz.project?.name || "ACC"} · ${here.name}`; };
    box.querySelector("#acc-tick-all")?.addEventListener("click", (ev) => {
      ev.preventDefault(); for (const e of ifcs) wiz.geometry.set(e.id, e);
      defaultName(); refreshSummary();
    });
    box.querySelector<HTMLInputElement>("#acc-follow")?.addEventListener("change", (ev) => {
      wiz.follow = (ev.target as HTMLInputElement).checked ? { id: here.id, name: here.name } : null;
      if (wiz.follow) defaultName();
      refreshSummary();
    });
    box.querySelector("a[data-up]")?.addEventListener("click", (ev) => { ev.preventDefault(); wiz.path.pop(); wiz.entries = []; renderWizard(); });
    box.querySelectorAll<HTMLAnchorElement>("a[data-folder]").forEach((a) => a.addEventListener("click", (ev) => {
      ev.preventDefault();
      const e = wiz.entries.find((x: Entry) => x.id === a.dataset.folder);
      wiz.path.push({ id: e.id, name: e.name }); wiz.entries = []; renderWizard();
    }));
    // tick one, or Shift+click to tick / untick the whole range since the last click
    const geoBoxes = [...box.querySelectorAll<HTMLInputElement>("input[data-geo]")];
    let lastIdx = -1;
    geoBoxes.forEach((c, idx) => c.addEventListener("click", (ev) => {
      const range = (ev as MouseEvent).shiftKey && lastIdx >= 0 ? [Math.min(lastIdx, idx), Math.max(lastIdx, idx)] : [idx, idx];
      for (let i = range[0]; i <= range[1]; i++) {
        const e = wiz.entries.find((x: Entry) => x.id === geoBoxes[i].dataset.geo);
        c.checked ? wiz.geometry.set(e.id, e) : wiz.geometry.delete(e.id);
      }
      lastIdx = idx;
      if (wiz.geometry.size > 1) defaultName();
      refreshSummary();
    }));
    box.querySelectorAll<HTMLInputElement>("input[data-par]").forEach((c) => c.addEventListener("change", () => {
      wiz.params = wiz.entries.find((x: Entry) => x.id === c.dataset.par);
      if (!wiz.name) wiz.name = wiz.params.name.replace(/\.(nwd|nwc)$/i, "");
      refreshSummary();
    }));
  }

  async function createSet() {
    const pid = getProjectId();
    if (!pid) {
      $("#acc-wiz-msg").textContent = "The project list has not loaded yet. Choose a project in the top bar (or reload the page), then create the set.";
      return;
    }
    try {
      let target = pid;
      if (wiz.newProject !== false) {
        target = (await call("POST", "/api/projects", { name: (wiz.name || wiz.project?.name || "ACC project").slice(0, 120),
          description: `From ACC: ${wiz.project?.name || ""}` })).id;
      }
      await call("POST", `/api/projects/${target}/acc/sets`, {
        name: wiz.name || "ACC link set", hub: wiz.hub, acc_project: wiz.project,
        geometry: [...wiz.geometry.values()].map((g: Entry) => ({ id: g.id, name: g.name })),
        params: wiz.params ? { id: wiz.params.id, name: wiz.params.name } : null, folder: wiz.follow });
      wiz.geometry.clear(); wiz.params = null; wiz.follow = null; wiz.name = "";
      if (target !== pid) { location.href = `/?project=${target}&acc=open`; return; }
      renderWizard();
      await renderSets();
    } catch (e: any) { $("#acc-wiz-msg").textContent = e.message; }
  }

  // back from Autodesk sign-in
  const q = new URLSearchParams(location.search);
  if (q.get("acc") === "connected" || q.get("acc") === "open") {
    q.delete("acc");
    history.replaceState(null, "", location.pathname + (q.toString() ? `?${q}` : "") + location.hash);
    setTimeout(() => { if (getProjectId()) open(); else setTimeout(open, 2500); }, 800);
  }
}

/** "☁ ACC parameters" in the element panel: the NWD/NWC parameters linked to this IFC element by GlobalId. */
export async function mountAccParams(panel: HTMLElement, projectId: number | null, modelId: number, globalId: string) {
  if (!projectId) return;
  let data: any[] = [];
  try {
    const res = await fetch(`/api/projects/${projectId}/acc/element?model_id=${modelId}&global_id=${encodeURIComponent(globalId)}`,
      { credentials: "include", headers: getAuthHeaders() });
    if (!res.ok) return;
    data = await res.json();
  } catch { return; }
  if (!data.length || panel.querySelector("#acc-params")) return;
  const box = document.createElement("div");
  box.id = "acc-params";
  box.className = "acc-params";
  box.style.cssText = "background:#0f172a;border:1px solid #3b0764;border-radius:6px;padding:8px;margin:0 0 16px";
  box.innerHTML = data.map((d) => `<div><div style="font-size:11px;color:#c4b5fd;margin-bottom:4px">☁ ACC parameters · ${esc(d.file)}${d.version ? ` V${d.version}` : ""}
      <span style="color:#94a3b8">(${esc(d.link)})</span></div>
    ${Object.entries(d.groups as Record<string, Record<string, any>>).map(([g, props], i) => `<details ${i < 2 ? "open" : ""}><summary>${esc(g)}
      <span style="color:#64748b;font-weight:400">(${Object.keys(props).length})</span></summary><table>
      ${Object.entries(props).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table></details>`).join("")}</div>`).join("");
  const header = panel.querySelector("#tt-bar") || panel.querySelector(".element-header");
  if (header) header.after(box);
  else panel.prepend(box);
}

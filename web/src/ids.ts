/**
 * Project ▾ → ✅ IDS checks: upload a buildingSMART IDS file (the client's information requirements) and check the
 * latest models against it (backend app/ids.py). Specifications show pass / fail / not checked; failing elements
 * can be selected in 3D. And Project ▾ → 🗂 Information status: the ISO 19650 register of models and documents.
 */
import { apiErrorMessage, getAuthHeaders } from "./api";
import { personName } from "./people";
import { STATE_LABEL, infoStatusChip, openInfoStatusDialog } from "./info_status";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const hook: any = ((window as any).__mtIds = { list: [], report: null });

function modal(id: string, title: string, body: string): HTMLElement {
  const m = document.createElement("div");
  m.id = id;
  m.className = "modal-backdrop";
  m.style.display = "none";
  m.innerHTML = `<div class="modal-card" style="max-width:980px;width:96vw;max-height:90vh;display:flex;flex-direction:column">
    <div class="modal-header"><span style="font-weight:600;font-size:15px;color:#fff">${title}</span>
      <button class="modal-close-btn" data-close aria-label="Close">×</button></div>
    <div class="modal-body" style="overflow-y:auto;font-size:12px;color:#e2e8f0;display:flex;flex-direction:column;gap:10px">${body}</div></div>`;
  document.body.appendChild(m);
  const close = () => (m.style.display = "none");
  m.querySelector("[data-close]")!.addEventListener("click", close);
  m.addEventListener("click", (e) => { if (e.target === m) close(); });
  return m;
}

function menuButton(id: string, text: string, title: string): HTMLButtonElement | null {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById(id)) return null;
  const b = document.createElement("button");
  b.id = id;
  b.className = "app-btn menu-item";
  b.setAttribute("role", "menuitem");
  b.title = title;
  b.textContent = text;
  menu.appendChild(b);
  return b;
}

const STATUS_STYLE: Record<string, string> = { pass: "background:#166534", fail: "background:#991b1b", not_checked: "background:#854d0e" };

export function setupIds(getViewer: () => any, getProjectId: () => number | null, canEdit: () => boolean) {
  const btn = menuButton("toggle-ids-btn", "✅ IDS checks", "Check the models against the client's IDS file (buildingSMART Information Delivery Specification)");
  if (!btn) return;
  const m = modal("ids-modal", "✅ IDS checks (Information Delivery Specification)", `
    <div style="color:#94a3b8">An IDS file states the information the client requires (for example: every door has a fire rating, every space a Uniclass code).
      ArchiTwin Hub checks it against the data of the latest models. Anything it does not keep (such as predefined types) is shown as <b>not checked</b>, never as passed.</div>
    <div id="ids-upload-row" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
      <input id="ids-file" type="file" accept=".ids,.xml"><button id="ids-upload" class="app-btn app-btn-sm app-btn-primary">Upload IDS</button>
      <span id="ids-msg" style="color:#fbbf24"></span></div>
    <div id="ids-list"></div>
    <div id="ids-report"></div>`);
  const $ = (s: string) => m.querySelector(s) as HTMLElement;

  async function loadList() {
    const pid = getProjectId();
    if (!pid) return;
    const r = await fetch(`/api/projects/${pid}/ids`, { headers: getAuthHeaders() });
    hook.list = r.ok ? await r.json() : [];
    $("#ids-upload-row").style.display = canEdit() ? "flex" : "none";
    $("#ids-list").innerHTML = hook.list.length ? hook.list.map((d: any) => `
      <div style="display:flex;gap:8px;align-items:center;border-bottom:1px solid #1e293b;padding:5px 0;flex-wrap:wrap">
        <b style="flex:1 1 240px">${esc(d.title)}</b><span style="color:#94a3b8">${esc(d.filename)} · ${d.specification_count} specification(s) · ${esc(String(d.created_at).slice(0, 10))}</span>
        <button class="app-btn app-btn-sm" data-run="${d.id}">Check</button>
        ${d.reference_engine ? `<button class="app-btn app-btn-sm" data-ref="${d.id}" title="${esc(d.reference_engine)} reads the IFC files themselves and checks every facet (slower on big models)">Check with ${esc(d.reference_engine.split(" ")[0])}</button>` : ""}
        <a class="app-btn app-btn-sm" href="/api/projects/${pid}/ids/${d.id}/report.xlsx">⬇ Excel</a>
        ${canEdit() ? `<button class="app-btn app-btn-sm" data-del="${d.id}">Delete</button>` : ""}
      </div>`).join("") : `<div style="color:#94a3b8">No IDS file yet.</div>`;
    m.querySelectorAll<HTMLButtonElement>("[data-run]").forEach((b) => (b.onclick = () => run(Number(b.dataset.run))));
    m.querySelectorAll<HTMLButtonElement>("[data-ref]").forEach((b) => (b.onclick = () => run(Number(b.dataset.ref), "reference")));
    m.querySelectorAll<HTMLButtonElement>("[data-del]").forEach((b) => (b.onclick = async () => {
      const r2 = await fetch(`/api/projects/${pid}/ids/${b.dataset.del}`, { method: "DELETE", headers: getAuthHeaders() });
      $("#ids-msg").textContent = r2.ok ? "Deleted." : await apiErrorMessage(r2, "Delete failed");
      $("#ids-report").innerHTML = "";
      await loadList();
    }));
  }

  async function run(id: number, engine: "masterplan" | "reference" = "masterplan") {
    const pid = getProjectId();
    if (!pid) return;
    $("#ids-report").innerHTML = `<div style="color:#94a3b8">${engine === "reference" ? "Opening the IFC files and checking…" : "Checking…"}</div>`;
    const r = await fetch(`/api/projects/${pid}/ids/${id}/report?engine=${engine}`, { headers: getAuthHeaders() });
    if (!r.ok) { $("#ids-report").textContent = await apiErrorMessage(r, "The check failed"); return; }
    const rep = (hook.report = await r.json());
    const t = rep.totals;
    $("#ids-report").innerHTML = `
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <span class="badge" style="${STATUS_STYLE.pass}">${t.pass} pass</span><span class="badge" style="${STATUS_STYLE.fail}">${t.fail} fail</span>
        <span class="badge" style="${STATUS_STYLE.not_checked}">${t.not_checked} not checked</span>
        <span style="color:#94a3b8">Models: ${esc(rep.models.map((x: any) => x.filename).join(", ") || "none ready")}</span>
        <a class="app-btn app-btn-sm" href="/api/projects/${pid}/ids/${id}/report.xlsx?engine=${engine}">⬇ Excel of this check</a></div>
      ${(rep.skipped || []).map((x: string) => `<div style="color:#fcd34d">Not opened: ${esc(x)}</div>`).join("")}
      <div style="color:#94a3b8;font-size:11px">${esc(rep.method)}</div>
      ${rep.specifications.map((s: any, i: number) => `
        <details class="ids-spec" data-status="${s.status}" style="border:1px solid #1e293b;border-radius:6px;padding:6px 8px" ${s.status === "fail" ? "open" : ""}>
          <summary style="cursor:pointer"><span class="badge" style="${STATUS_STYLE[s.status]}">${s.status.replace("_", " ")}</span>
            <b>${esc(s.name)}</b> <span style="color:#94a3b8">${s.applicable == null ? "" : `${s.passed}/${s.applicable} elements`} · ${esc(s.usage)}</span></summary>
          <div style="margin:6px 0;color:#cbd5e1">Applies to: ${esc(s.applicability.join("; "))}<br>Requires: ${esc(s.requirements.map((q: any) => `${q.facet} (${q.cardinality})`).join("; ") || "nothing beyond applicability")}</div>
          ${(s.notes || []).map((n: string) => `<div style="color:#fca5a5">${esc(n)}</div>`).join("")}
          ${(s.not_checked || []).map((n: any) => `<div style="color:#fcd34d">Not checked: ${esc(n.facet)} — ${esc(n.reason)}</div>`).join("")}
          ${s.failures && s.failures.length ? `<div style="max-height:220px;overflow:auto"><table style="width:100%;border-collapse:collapse">
            <tr style="color:#94a3b8;text-align:left"><th>Element</th><th>Class</th><th>Why</th><th></th></tr>
            ${s.failures.map((f: any, j: number) => `<tr style="border-top:1px solid #1e293b"><td>${esc(f.name || f.global_id)}</td><td>${esc(f.ifc_type)}</td>
              <td>${esc(f.reasons.join("; "))}</td><td><button class="app-btn app-btn-sm" data-show="${i}:${j}">Show</button></td></tr>`).join("")}
          </table>${s.failures_truncated ? `<div style="color:#94a3b8">First ${s.failures.length} shown; the Excel lists them too.</div>` : ""}</div>` : ""}
        </details>`).join("")}`;
    m.querySelectorAll<HTMLButtonElement>("[data-show]").forEach((b) => (b.onclick = async () => {
      const [i, j] = b.dataset.show!.split(":").map(Number);
      const f = rep.specifications[i].failures[j];
      const v = getViewer();
      try { await v?.selectElement?.(f.model_id, f.global_id); await v?.flyToElement?.(f.model_id, f.global_id); } catch { /* not loaded */ }
    }));
  }

  $("#ids-upload").addEventListener("click", async () => {
    const pid = getProjectId();
    const f = (m.querySelector("#ids-file") as HTMLInputElement).files?.[0];
    if (!pid || !f) { $("#ids-msg").textContent = "Choose an .ids file first."; return; }
    const fd = new FormData();
    fd.append("file", f);
    const r = await fetch(`/api/projects/${pid}/ids`, { method: "POST", headers: getAuthHeaders(), body: fd });
    if (!r.ok) { $("#ids-msg").textContent = await apiErrorMessage(r, "Upload failed"); return; }
    const d = await r.json();
    $("#ids-msg").textContent = `Uploaded: ${d.specification_count} specification(s).`;
    (m.querySelector("#ids-file") as HTMLInputElement).value = "";
    await loadList();
    await run(d.id);
  });
  btn.addEventListener("click", async () => { m.style.display = "flex"; await loadList(); });
}

export function setupInfoStatusRegister(getProjectId: () => number | null, canEdit: () => boolean, isAdmin: () => boolean) {
  const btn = menuButton("toggle-info-status-btn", "🗂 Information status", "ISO 19650 status of every model and handover document, with the change history");
  if (!btn) return;
  const m = modal("info-status-modal", "🗂 Information status (ISO 19650)", `
    <div id="isr-counts" style="display:flex;gap:8px;flex-wrap:wrap"></div>
    <div id="isr-items"></div>
    <h4 style="margin:6px 0 0">History</h4><div id="isr-history"></div>
    <div id="isr-source" style="color:#94a3b8;font-size:11px"></div>`);
  const $ = (s: string) => m.querySelector(s) as HTMLElement;
  async function load() {
    const pid = getProjectId();
    if (!pid) return;
    const [r, h] = await Promise.all([fetch(`/api/projects/${pid}/info-status`, { headers: getAuthHeaders() }),
      fetch(`/api/projects/${pid}/info-status/history?limit=100`, { headers: getAuthHeaders() })]);
    if (!r.ok) { $("#isr-items").textContent = await apiErrorMessage(r, "Could not load the statuses"); return; }
    const d = await r.json();
    const hist = h.ok ? await h.json() : [];
    $("#isr-counts").innerHTML = Object.entries(d.counts).map(([k, n]) => `<span class="badge" style="background:#1e293b">${esc(STATE_LABEL[k] || "Not set")}: ${n}</span>`).join("");
    $("#isr-items").innerHTML = d.items.length ? `<table style="width:100%;border-collapse:collapse">
      <tr style="color:#94a3b8;text-align:left"><th>Status</th><th>Kind</th><th>Name</th><th>Meaning</th></tr>
      ${d.items.map((it: any, i: number) => `<tr style="border-top:1px solid #1e293b"><td>${infoStatusChip(it.info_status, it.info_revision, { clickable: canEdit() })}</td>
        <td>${it.kind === "model" ? "Model" : "Document"}</td><td data-i="${i}" style="overflow-wrap:anywhere">${esc(it.name)}</td><td style="color:#94a3b8">${esc(it.info_status_meaning || "—")}</td></tr>`).join("")}
    </table>` : `<div style="color:#94a3b8">No models or documents yet.</div>`;
    m.querySelectorAll<HTMLElement>("#isr-items .info-status-chip").forEach((chip, i) => {
      if (!canEdit()) return;
      chip.onclick = async () => {
        const it = d.items[i];
        if (await openInfoStatusDialog(pid, it.kind, it.id, it.name, it, isAdmin())) await load();
      };
    });
    const nameOf = (k: string, id: number) => d.items.find((x: any) => x.kind === k && x.id === id)?.name || `${k} ${id}`;
    $("#isr-history").innerHTML = hist.length ? hist.map((x: any) => `<div style="border-bottom:1px solid #1e293b;padding:3px 0">
      ${esc(String(x.changed_at).slice(0, 16).replace("T", " "))} · <b>${esc(x.changed_by ? personName(x.changed_by) : "—")}</b> · ${esc(nameOf(x.kind, x.object_id))}:
      ${esc(x.from_code || "not set")} → <b>${esc(x.to_code || "not set")}</b>${x.to_revision ? ` (${esc(x.to_revision)})` : ""}${x.note ? ` — ${esc(x.note)}` : ""}</div>`).join("")
      : `<div style="color:#94a3b8">No changes yet.</div>`;
    $("#isr-source").textContent = `Codes: ${d.source}. Authorising (A, B, CR) is for admins.`;
  }
  btn.addEventListener("click", async () => { m.style.display = "flex"; await load(); });
}

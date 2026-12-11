/**
 * Handover pack (Project ▾ → 📦 Handover): documents on elements and units (warranties, O&M manuals, datasheets,
 * certificates, as-built drawings), the COBie workbook, and QR label sheets. A scanned label opens
 * `?project=<id>&handover=unit:<key>` or `…&handover=el:<model>:<GlobalId>`: the panel opens on that unit / element and
 * the 3D view flies to it. Works at phone width (labels are scanned on site).
 */
import { apiErrorMessage, getAuthHeaders } from "./api";
import { t } from "./i18n";
import { infoStatusChip, openInfoStatusDialog } from "./info_status";
import { isMarkupableSheet, openSheetMarkupModal } from "./sheet_markup";

type Target = { kind: "element"; model_id: number; global_id: string; label?: string } | { kind: "unit"; unit_key: string; label?: string };

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const kb = (n: number) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
const hook: any = ((window as any).__mtHandover = { summary: null, documents: [], focus: null, selection: null, loaded: false });

export function setupHandover(getViewer: () => any, getProjectId: () => number | null, canEdit: () => boolean,
  isAdmin: () => boolean = () => false) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-handover-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-handover-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Handover: documents on elements and units, COBie, QR labels";
  btn.dataset.i18n = "header.handoverMenu";
  btn.textContent = t("header.handoverMenu");
  menu.appendChild(btn);

  hook.viewer = getViewer; // test hook
  // remember the element selected in 3D (chained: the app's own handler still runs)
  const v = getViewer();
  if (v) {
    const prev = v.onElementSelected;
    v.onElementSelected = async (modelId: number, globalId: string) => {
      hook.selection = { model_id: modelId, global_id: globalId };
      renderSelection();
      return prev?.(modelId, globalId);
    };
    const prevClear = v.onSelectionCleared;
    v.onSelectionCleared = () => { hook.selection = null; renderSelection(); prevClear?.(); };
  }

  const modal = document.createElement("div");
  modal.id = "handover-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card ho-card">
      <div class="modal-header">
        <span style="font-weight:600;font-size:15px;color:#fff" data-i18n="handover.title">${esc(t("handover.title"))}</span>
        <button id="close-handover-btn" class="modal-close-btn" aria-label="Close" data-i18n-aria="viewer.close">×</button>
      </div>
      <div class="modal-body ho-body">
        <div id="ho-focus" class="ho-focus" style="display:none"></div>
        <div id="ho-tiles" class="ho-tiles"></div>
        <section>
          <h4 data-i18n="handover.downloads">${esc(t("handover.downloads"))}</h4>
          <div class="ho-row">
            <a id="ho-cobie" class="app-btn app-btn-sm" href="#" data-i18n="handover.cobieExcel">${esc(t("handover.cobieExcel"))}</a>
            <a id="ho-cobie-pub" class="app-btn app-btn-sm" href="#" title="COBie whose Document sheet lists only ISO 19650 authorised documents (A, B, CR)" data-i18n="handover.cobiePublished">${esc(t("handover.cobiePublished"))}</a>
            <a id="ho-qr-units" class="app-btn app-btn-sm" href="#" data-i18n="handover.qrUnits">${esc(t("handover.qrUnits"))}</a>
            <a id="ho-qr-docs" class="app-btn app-btn-sm" href="#" data-i18n="handover.qrDocs">${esc(t("handover.qrDocs"))}</a>
            <a id="ho-decisions" class="app-btn app-btn-sm" href="#" title="Approved Decision Room decisions: who, when, why and the figures" data-i18n="handover.designDecisions">${esc(t("handover.designDecisions"))}</a>
          </div>
          <div id="ho-qr-warn" class="ho-warn" style="display:none"></div>
        </section>
        <section id="ho-upload-sec">
          <h4 data-i18n="handover.addDocument">${esc(t("handover.addDocument"))}</h4>
          <div class="ho-row">
            <input id="ho-file" type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,.docx,.xlsx,.dwg,.txt,.csv">
            <input id="ho-title" class="app-text-input" placeholder="Title (default: file name)" data-i18n-placeholder="handover.titlePlaceholder" maxlength="255">
            <select id="ho-type" class="app-select"></select>
          </div>
          <div class="ho-row">
            <label><input type="radio" name="ho-link" value="selection" checked> <span data-i18n="handover.selectedElement">${esc(t("handover.selectedElement"))}</span> <span id="ho-sel-name" class="ho-quiet" data-i18n="handover.selectIn3d">${esc(t("handover.selectIn3d"))}</span></label>
            <label><input type="radio" name="ho-link" value="unit"> <span data-i18n="handover.unit">${esc(t("handover.unit"))}</span> <input id="ho-unit" class="app-text-input" list="ho-unit-list" placeholder="e.g. T5-02-005" style="width:130px"></label>
            <label><input type="radio" name="ho-link" value="none"> <span data-i18n="handover.wholeProject">${esc(t("handover.wholeProject"))}</span></label>
            <datalist id="ho-unit-list"></datalist>
          </div>
          <div class="ho-row"><button id="ho-upload" class="app-btn app-btn-sm app-btn-primary" data-i18n="handover.upload">${esc(t("handover.upload"))}</button><span id="ho-status" class="ho-quiet"></span></div>
        </section>
        <section>
          <h4><span data-i18n="handover.documents">${esc(t("handover.documents"))}</span> <span id="ho-count" class="ho-quiet"></span></h4>
          <div class="ho-row">
            <input id="ho-filter" class="app-text-input" placeholder="Filter by title or link" data-i18n-placeholder="handover.filterPlaceholder">
            <select id="ho-type-filter" class="app-select"><option value="" data-i18n="handover.allTypes">${esc(t("handover.allTypes"))}</option></select>
            <label title="Only documents authorised under ISO 19650 (A, B or CR): what a client handover would contain"><input id="ho-published-only" type="checkbox"> <span data-i18n="handover.publishedOnly">${esc(t("handover.publishedOnly"))}</span></label>
            <button id="ho-clear-focus" class="app-btn app-btn-sm" style="display:none" data-i18n="handover.showAll">${esc(t("handover.showAll"))}</button>
          </div>
          <div id="ho-list"></div>
        </section>
      </div>
    </div>`;
  document.body.appendChild(modal);
  const style = document.createElement("style");
  style.textContent = `
    .ho-card { max-width: 920px; width: 96vw; max-height: 90vh; display: flex; flex-direction: column; }
    .ho-body { overflow-y: auto; font-size: 12px; color: #e2e8f0; display: flex; flex-direction: column; gap: 12px; }
    .ho-body h4 { margin: 0 0 6px; font-size: 13px; display: flex; gap: 8px; align-items: center; }
    .ho-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 6px; }
    .ho-row label { display: flex; gap: 6px; align-items: center; color: #cbd5e1; }
    .ho-quiet { color: #94a3b8; font-size: 11px; font-weight: 400; }
    .ho-warn { color: #fbbf24; font-size: 11px; }
    .ho-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
    .ho-tile { border: 1px solid #1e293b; border-radius: 6px; padding: 8px 10px; }
    .ho-tile b { display: block; font-size: 18px; color: #fff; }
    .ho-focus { border: 1px solid #3b82f6; border-radius: 6px; padding: 8px 10px; background: rgba(59,130,246,.08); }
    .ho-doc { display: flex; gap: 8px; align-items: center; justify-content: space-between; border-bottom: 1px solid #1e293b; padding: 6px 2px; flex-wrap: wrap; }
    .ho-doc .ho-main { flex: 1 1 260px; min-width: 0; }
    .ho-doc .ho-title { font-weight: 600; overflow-wrap: anywhere; }
    .ho-chip { display: inline-block; border: 1px solid #334155; border-radius: 10px; padding: 0 6px; margin-top: 2px; margin-inline-end: 4px; font-size: 10.5px; color: #cbd5e1; cursor: pointer; background: none; }
    .ho-actions { display: flex; gap: 6px; }
    .ho-body a.app-btn { display: inline-flex; align-items: center; text-decoration: none; color: #e2e8f0; background: #1e293b;
                         border: 1px solid #334155; border-radius: 6px; padding: 4px 10px; }
    .ho-body a.app-btn:hover { background: #273449; }
    .ho-row .app-text-input { width: auto; flex: 1 1 220px; }
    .ho-row .app-select { flex: 0 0 auto; width: auto; }
    @media (max-width: 640px) {
      #handover-modal { align-items: stretch; }
      .ho-card { width: 100vw; max-width: 100vw; max-height: 100vh; height: 100vh; border-radius: 0; }
      .ho-body { font-size: 14px; }
      .ho-body .app-btn, .ho-body .app-select, .ho-body .app-text-input, .ho-chip { min-height: 40px; }
      .ho-row > * { flex: 1 1 100%; }
      .ho-row label { flex-wrap: wrap; }
    }`;
  document.head.appendChild(style);

  const status = (t: string) => ($("ho-status").textContent = t);
  let docTypes: Record<string, string> = {};
  let units: any[] = [];

  function renderSelection() {
    const el = $("ho-sel-name");
    if (!el) return;
    el.textContent = hook.selection ? `(${hook.selection.global_id})` : "(select one in 3D)";
  }

  const unitName = (key: string) => (/^unit\b/i.test(key) ? key : `Unit ${key}`);
  function targetText(t: any) {
    return t.kind === "unit" ? unitName(t.unit_key) : (t.label || t.global_id);
  }

  async function loadSummary(pid: number) {
    const r = await fetch(`/api/projects/${pid}/handover/summary`, { headers: getAuthHeaders() });
    if (!r.ok) { $("ho-tiles").textContent = await apiErrorMessage(r, "Could not load the handover summary"); return; }
    const s = (hook.summary = await r.json());
    docTypes = s.doc_types;
    const opts = Object.entries(docTypes).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
    if (!$<HTMLSelectElement>("ho-type").options.length) {
      $("ho-type").innerHTML = opts;
      $("ho-type-filter").insertAdjacentHTML("beforeend", opts);
    }
    const pct = s.units_total ? Math.round((s.units_with_documents / s.units_total) * 100) : 0;
    $("ho-tiles").innerHTML = `
      <div class="ho-tile"><b>${s.documents}</b>documents</div>
      <div class="ho-tile"><b>${s.units_with_documents} / ${s.units_total}</b>units with documents${s.units_total ? ` (${pct}%)` : ""}</div>
      <div class="ho-tile"><b>${s.elements_with_documents}</b>elements with documents</div>
      <div class="ho-tile"><b>${s.assets_total}</b>equipment items in the models (COBie components)</div>`;
    const warn = $("ho-qr-warn");
    warn.style.display = s.qr_phone_reachable ? "none" : "";
    warn.textContent = s.qr_phone_reachable ? "" :
      `QR labels will point to ${s.qr_base}, which phones cannot open. Ask your IT admin to set MT_PUBLIC_URL to the server's address on the firm network before printing.`;
  }

  async function loadUnits(pid: number) {
    const r = await fetch(`/api/projects/${pid}/units`, { headers: getAuthHeaders() });
    units = r.ok ? (await r.json()).units || [] : [];
    $("ho-unit-list").innerHTML = units.slice(0, 5000).map((u: any) => `<option value="${esc(u.unit_key)}">`).join("");
  }

  async function loadDocs(pid: number) {
    const r = await fetch(`/api/projects/${pid}/handover/documents`, { headers: getAuthHeaders() });
    hook.documents = r.ok ? await r.json() : [];
    renderDocs();
  }

  function focusMatch(d: any) {
    const f: Target | null = hook.focus;
    if (!f) return true;
    return d.links.some((l: any) => f.kind === "unit" ? l.kind === "unit" && l.unit_key === f.unit_key
      : l.kind === "element" && l.global_id === f.global_id && l.model_id === f.model_id);
  }

  function renderDocs() {
    const pid = getProjectId();
    const q = $<HTMLInputElement>("ho-filter").value.trim().toLowerCase();
    const tf = $<HTMLSelectElement>("ho-type-filter").value;
    const pubOnly = $<HTMLInputElement>("ho-published-only").checked;
    const edit = canEdit();
    const rows = hook.documents.filter((d: any) => focusMatch(d) && (!tf || d.doc_type === tf) && (!pubOnly || d.cde_state === "published") &&
      (!q || (d.title + " " + d.filename + " " + d.links.map(targetText).join(" ")).toLowerCase().includes(q)));
    $("ho-count").textContent = `${rows.length}${rows.length !== hook.documents.length ? ` of ${hook.documents.length}` : ""}`;
    $("ho-list").innerHTML = rows.length ? rows.map((d: any) => `
      <div class="ho-doc" data-doc="${d.id}">
        <div class="ho-main">
          <div class="ho-title">${infoStatusChip(d.info_status, d.info_revision, { clickable: edit })} ${esc(d.title)}</div>
          <div class="ho-quiet">${esc(d.doc_type_label)} · ${esc(d.filename)} · ${kb(d.size)} · ${esc(String(d.created_at).slice(0, 10))}${d.uploaded_by ? " · " + esc(d.uploaded_by) : ""}</div>
          <div>${d.links.length ? d.links.map((l: any, i: number) => `<button class="ho-chip" data-show="${d.id}:${i}" title="Show in 3D">${l.kind === "unit" ? "🏠" : "🔧"} ${esc(targetText(l))}</button>`).join("") : `<span class="ho-quiet">Whole project</span>`}</div>
        </div>
        <div class="ho-actions">
          <a class="app-btn app-btn-sm" href="/api/projects/${pid}/handover/documents/${d.id}/file" target="_blank" rel="noopener">Open</a>
          ${edit && isMarkupableSheet(d.content_type, d.filename) ? `<button class="app-btn app-btn-sm ho-markup-btn" data-markup="${d.id}" title="Draw review markup on this 2D sheet">✏️ Markup</button>` : ""}
          ${edit ? `<button class="app-btn app-btn-sm" data-del="${d.id}">Delete</button>` : ""}
        </div>
      </div>`).join("") : `<div class="ho-quiet">${hook.focus ? "No documents for this one yet." : "No documents yet."}</div>`;
    document.querySelectorAll<HTMLButtonElement>("#ho-list [data-show]").forEach((b) => b.onclick = () => {
      const [id, i] = b.dataset.show!.split(":").map(Number);
      const d = hook.documents.find((x: any) => x.id === id);
      if (d) showInModel(d.links[i]);
    });
    document.querySelectorAll<HTMLElement>("#ho-list .info-status-chip").forEach((chip) => {
      if (!edit) return;
      chip.onclick = async () => {
        const id = Number(chip.closest<HTMLElement>("[data-doc]")!.dataset.doc);
        const d = hook.documents.find((x: any) => x.id === id);
        if (!d || !pid) return;
        const res = await openInfoStatusDialog(pid, "document", id, d.title, d, isAdmin());
        if (res) { Object.assign(d, res); renderDocs(); }
      };
    });
    document.querySelectorAll<HTMLButtonElement>("#ho-list [data-markup]").forEach((b) => b.onclick = () => {
      const id = Number(b.dataset.markup);
      const d = hook.documents.find((x: any) => x.id === id);
      if (!d || !pid) return;
      modal.style.display = "none";
      void openSheetMarkupModal({
        mode: "draw",
        sheet: {
          document_id: d.id,
          project_id: pid,
          title: d.title || d.filename,
          filename: d.filename,
          content_type: d.content_type,
        },
        canEdit: edit,
      });
    });
    document.querySelectorAll<HTMLButtonElement>("#ho-list [data-del]").forEach((b) => b.onclick = async () => {
      const r = await fetch(`/api/projects/${pid}/handover/documents/${b.dataset.del}`, { method: "DELETE", headers: getAuthHeaders() });
      status(r.ok ? "Deleted." : await apiErrorMessage(r, "Delete failed"));
      await refresh();
    });
  }

  async function showInModel(t: any) {
    const v = getViewer();
    if (!v) return;
    try {
      if (t.kind === "element") {
        await v.selectElement(t.model_id, t.global_id);
        await v.flyToElement(t.model_id, t.global_id);
      } else {
        const u = units.find((x: any) => x.unit_key === t.unit_key);
        const gid = u?.member_element_guids?.[0];
        if (u?.model_id && gid) {
          await v.selectElement(u.model_id, gid);
          await v.flyToElement(u.model_id, gid);
        }
      }
    } catch { /* model not loaded yet */ }
  }

  function renderFocus() {
    const f: Target | null = hook.focus;
    $("ho-focus").style.display = f ? "" : "none";
    $("ho-clear-focus").style.display = f ? "" : "none";
    if (f) $("ho-focus").innerHTML = `<b>${f.kind === "unit" ? "🏠 " + esc(unitName(f.unit_key)) : "🔧 " + esc(f.label || f.global_id)}</b>
      <span class="ho-quiet">Documents for this ${f.kind === "unit" ? "unit" : "item"} are listed below.</span>`;
  }

  async function refresh() {
    const pid = getProjectId();
    if (!pid) return;
    $("ho-cobie").setAttribute("href", `/api/projects/${pid}/handover/cobie.xlsx`);
    $("ho-cobie-pub").setAttribute("href", `/api/projects/${pid}/handover/cobie.xlsx?published_only=true`);
    $("ho-qr-units").setAttribute("href", `/api/projects/${pid}/handover/qr-labels.pdf?which=units`);
    $("ho-qr-docs").setAttribute("href", `/api/projects/${pid}/handover/qr-labels.pdf?which=documented`);
    $("ho-decisions").setAttribute("href", `/api/projects/${pid}/handover/decisions.pdf`);
    $("ho-upload-sec").style.display = canEdit() ? "" : "none";
    renderSelection();
    renderFocus();
    await Promise.all([loadSummary(pid), loadDocs(pid), units.length ? Promise.resolve() : loadUnits(pid)]);
    hook.loaded = true;
  }

  $("ho-upload").addEventListener("click", async () => {
    const pid = getProjectId();
    const f = $<HTMLInputElement>("ho-file").files?.[0];
    if (!pid || !f) { status("Choose a file first."); return; }
    const mode = (document.querySelector('input[name="ho-link"]:checked') as HTMLInputElement).value;
    let links: Target[] = [];
    if (mode === "selection") {
      if (!hook.selection) { status("Select an element in the 3D view first, or choose Unit / Whole project."); return; }
      links = [{ kind: "element", ...hook.selection }];
    } else if (mode === "unit") {
      const key = $<HTMLInputElement>("ho-unit").value.trim();
      if (!key) { status("Type the unit key."); return; }
      links = [{ kind: "unit", unit_key: key }];
    }
    const fd = new FormData();
    fd.append("file", f);
    fd.append("title", $<HTMLInputElement>("ho-title").value.trim());
    fd.append("doc_type", $<HTMLSelectElement>("ho-type").value);
    fd.append("links", JSON.stringify(links));
    status("Uploading…");
    const r = await fetch(`/api/projects/${pid}/handover/documents`, { method: "POST", headers: getAuthHeaders(), body: fd });
    if (!r.ok) { status(await apiErrorMessage(r, "Upload failed")); return; }
    status("Uploaded.");
    $<HTMLInputElement>("ho-file").value = "";
    $<HTMLInputElement>("ho-title").value = "";
    await refresh();
  });
  $("ho-filter").addEventListener("input", renderDocs);
  $("ho-type-filter").addEventListener("change", renderDocs);
  $("ho-published-only").addEventListener("change", renderDocs);
  $("ho-clear-focus").addEventListener("click", () => { hook.focus = null; renderFocus(); renderDocs(); });

  const open = async () => { modal.style.display = "flex"; await refresh(); };
  const close = () => (modal.style.display = "none");
  btn.addEventListener("click", open);
  $("close-handover-btn").addEventListener("click", close);
  modal.addEventListener("click", (e) => { if (e.target === modal) close(); });

  // A scanned QR label: ?project=…&handover=unit:<key> | el:<model>:<GlobalId>
  const param = new URLSearchParams(location.search).get("handover");
  if (param) {
    const m = param.match(/^el:(\d+):(.+)$/);
    const target: Target | null = m ? { kind: "element", model_id: Number(m[1]), global_id: m[2] }
      : param.startsWith("unit:") ? { kind: "unit", unit_key: param.slice(5) } : null;
    if (target) {
      (async () => {
        for (let i = 0; i < 600 && !getProjectId(); i++) await new Promise((r) => setTimeout(r, 250));
        hook.focus = target;
        await open();
        if (target.kind === "element") {
          const d = hook.documents.flatMap((x: any) => x.links).find((l: any) => l.kind === "element" && l.global_id === target.global_id);
          if (d) { (target as any).label = d.label; renderFocus(); }
        }
        const label = document.getElementById("load-progress-label");
        for (let i = 0; i < 600 && !(label?.textContent || "").includes("models loaded"); i++) await new Promise((r) => setTimeout(r, 500));
        await showInModel(target);
        hook.flown = true;
      })();
    }
  }
}

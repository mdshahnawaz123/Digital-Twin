/**
 * Schedules (Project ▾ → 📋 Schedules): Revit-style schedule builder (2026-11-10).
 * Fields (category, parameter search, available → scheduled, order), Filter (up to 4), Sorting/Grouping (up to 3,
 * itemize every instance, group headers, grand totals), preview, click a row to highlight its elements in 3D,
 * Excel export, saved schedules (editors). Server: app/schedules.py.
 */
import { apiErrorMessage, getAuthHeaders, isOldServer, OLD_SERVER_MSG } from "./api";
import { t } from "./i18n";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const fmt = (v: any, id: string) => (v === null || v === undefined || v === "" ? "" : typeof v === "number" ? v.toLocaleString("en-GB", { maximumFractionDigits: id === "b:count" ? 0 : 2 }) : String(v));
const OPS: Array<[string, string]> = [["equals", "equals"], ["not_equals", "does not equal"], ["contains", "contains"], ["not_contains", "does not contain"],
  ["begins_with", "begins with"], ["gt", "is greater than"], ["gte", "is greater than or equal to"], ["lt", "is less than"], ["lte", "is less than or equal to"],
  ["has_value", "has a value"], ["has_no_value", "has no value"]];
// quick starts (used when the project has that category)
const TEMPLATES: Array<{ name: string; cat: string; fields: string[]; sort: string[]; itemize: boolean }> = [
  { name: "Door schedule", cat: "rvt:Doors", fields: ["b:family", "b:type", "b:count"], sort: ["b:family", "b:type"], itemize: false },
  { name: "Window schedule", cat: "rvt:Windows", fields: ["b:family", "b:type", "b:count"], sort: ["b:family", "b:type"], itemize: false },
  { name: "Wall schedule (quantities)", cat: "rvt:Walls", fields: ["b:family_type", "b:count", "q:area", "q:volume"], sort: ["b:family_type"], itemize: false },
  { name: "Floor schedule (quantities)", cat: "rvt:Floors", fields: ["b:family_type", "b:count", "q:area", "q:volume"], sort: ["b:family_type"], itemize: false },
  { name: "Room schedule", cat: "rvt:Rooms", fields: ["b:level", "b:name", "b:count"], sort: ["b:level", "b:name"], itemize: true },
  // the same for a plain IFC model (no Revit categories in it)
  { name: "Door schedule", cat: "ifc:IfcDoor", fields: ["b:name", "b:level", "b:count"], sort: ["b:name", "b:level"], itemize: false },
  { name: "Window schedule", cat: "ifc:IfcWindow", fields: ["b:name", "b:level", "b:count"], sort: ["b:name", "b:level"], itemize: false },
  { name: "Wall schedule (quantities)", cat: "ifc:IfcWall", fields: ["b:level", "b:count", "q:area", "q:volume"], sort: ["b:level"], itemize: false },
  { name: "Slab schedule (quantities)", cat: "ifc:IfcSlab", fields: ["b:level", "b:count", "q:area", "q:volume"], sort: ["b:level"], itemize: false },
  { name: "Room schedule", cat: "ifc:IfcSpace", fields: ["b:level", "b:name", "b:count"], sort: ["b:level", "b:name"], itemize: true },
];

export function setupSchedules(getViewer: () => any, getProjectId: () => number | null, canEdit: () => boolean) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-schedules-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-schedules-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Revit-style schedules: choose a category and fields, filter, sort and group, export to Excel";
  btn.dataset.i18n = "header.schedulesMenu";
  btn.textContent = t("header.schedulesMenu");
  menu.appendChild(btn);

  const modal = document.createElement("div");
  modal.id = "schedules-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 1180px; width: 97vw; max-height: 92vh; display: flex; flex-direction: column;">
      <div class="modal-header"><span style="font-weight:600;font-size:15px;color:#fff" data-i18n="schedules.title">${esc(t("schedules.title"))}</span>
        <button id="close-schedules-btn" class="modal-close-btn" aria-label="Close" data-i18n-aria="viewer.close">×</button></div>
      <div class="modal-body sc-body">
        <div class="sc-row">
          <label class="sc-quiet"><span data-i18n="schedules.saved">${esc(t("schedules.saved"))}</span> <select id="sc-saved" class="app-select"><option value="">—</option></select></label>
          <button class="app-btn app-btn-sm sc-edit" id="sc-del" title="Delete the chosen saved schedule">🗑</button>
          <label class="sc-quiet"><span data-i18n="schedules.quickStart">${esc(t("schedules.quickStart"))}</span> <select id="sc-template" class="app-select"><option value="">—</option></select></label>
          <label class="sc-quiet"><span data-i18n="schedules.name">${esc(t("schedules.name"))}</span> <input id="sc-name" class="app-input" value="New schedule" style="width:200px"></label>
          <span style="flex:1"></span>
          <button class="app-btn app-btn-sm app-btn-primary" id="sc-run" data-i18n="schedules.preview">${esc(t("schedules.preview"))}</button>
          <button class="app-btn app-btn-sm" id="sc-xlsx" data-i18n="schedules.excel">${esc(t("schedules.excel"))}</button>
          <button class="app-btn app-btn-sm sc-edit" id="sc-save" data-i18n="schedules.save">${esc(t("schedules.save"))}</button>
        </div>
        <div class="sc-tabs"><button class="sc-tab sc-on" data-tab="fields" data-i18n="schedules.tabFields">${esc(t("schedules.tabFields"))}</button><button class="sc-tab" data-tab="filter" data-i18n="schedules.tabFilter">${esc(t("schedules.tabFilter"))}</button>
          <button class="sc-tab" data-tab="sort" data-i18n="schedules.tabSort">${esc(t("schedules.tabSort"))}</button></div>
        <div id="sc-tab-fields" class="sc-pane">
          <div class="sc-row"><label class="sc-quiet"><span data-i18n="schedules.selectCategory">${esc(t("schedules.selectCategory"))}</span> <select id="sc-cat" class="app-select" style="min-width:260px"></select></label>
            <label class="sc-quiet"><span data-i18n="schedules.paramSearch">${esc(t("schedules.paramSearch"))}</span> <input id="sc-search" class="app-input" style="width:240px"></label></div>
          <div class="sc-lists">
            <div><div class="sc-quiet"><span data-i18n="schedules.availableFields">${esc(t("schedules.availableFields"))}</span> <span id="sc-av-n"></span></div><select id="sc-avail" multiple size="14" class="sc-list"></select></div>
            <div class="sc-mid"><button class="app-btn app-btn-sm" id="sc-add" title="Add">➜</button><button class="app-btn app-btn-sm" id="sc-rem" title="Remove">⬅</button></div>
            <div><div class="sc-quiet" data-i18n="schedules.scheduledFields">${esc(t("schedules.scheduledFields"))}</div><select id="sc-sched" multiple size="14" class="sc-list"></select></div>
            <div class="sc-mid"><button class="app-btn app-btn-sm" id="sc-up" title="Move up">⬆</button><button class="app-btn app-btn-sm" id="sc-down" title="Move down">⬇</button></div>
          </div>
        </div>
        <div id="sc-tab-filter" class="sc-pane" style="display:none"><div id="sc-filters"></div></div>
        <div id="sc-tab-sort" class="sc-pane" style="display:none"><div id="sc-sorts"></div>
          <div class="sc-row" style="margin-top:8px"><label><input type="checkbox" id="sc-itemize" checked> <span data-i18n="schedules.itemize">${esc(t("schedules.itemize"))}</span></label>
            <label><input type="checkbox" id="sc-headers"> <span data-i18n="schedules.groupHeaders">${esc(t("schedules.groupHeaders"))}</span></label><label><input type="checkbox" id="sc-totals" checked> <span data-i18n="schedules.grandTotals">${esc(t("schedules.grandTotals"))}</span></label></div>
          <div class="sc-quiet" data-i18n="schedules.notItemizedHint">${esc(t("schedules.notItemizedHint"))}</div>
        </div>
        <div id="sc-status" class="sc-quiet"></div>
        <div id="sc-3d" class="sc-row" style="display:none"><span class="sc-quiet" data-i18n="schedules.clickRowHint">${esc(t("schedules.clickRowHint"))}</span>
          <button class="app-btn app-btn-sm" id="sc-only" data-i18n="schedules.showOnlyRow">${esc(t("schedules.showOnlyRow"))}</button><button class="app-btn app-btn-sm" id="sc-showall" data-i18n="schedules.showAll">${esc(t("schedules.showAll"))}</button></div>
        <div id="sc-preview"></div>
      </div>
    </div>`;
  document.body.appendChild(modal);
  const style = document.createElement("style");
  style.textContent = `
    .sc-body { overflow-y: auto; font-size: 12px; color: #e2e8f0; display: flex; flex-direction: column; gap: 10px; }
    .sc-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; } .sc-quiet { color: #94a3b8; font-size: 11px; }
    .sc-tabs { display: flex; gap: 2px; border-bottom: 1px solid #334155; }
    .sc-tab { background: none; border: 1px solid transparent; color: #94a3b8; padding: 5px 12px; cursor: pointer; border-radius: 4px 4px 0 0; }
    .sc-tab.sc-on { color: #fff; border-color: #334155; border-bottom-color: #0f172a; background: #0f172a; }
    .sc-pane { border: 1px solid #1e293b; border-top: none; padding: 10px; border-radius: 0 0 6px 6px; }
    .sc-lists { display: grid; grid-template-columns: 1fr auto 1fr auto; gap: 8px; margin-top: 8px; }
    .sc-list { width: 100%; background: #0f172a; color: #e2e8f0; border: 1px solid #334155; border-radius: 4px; font-size: 12px; }
    .sc-mid { display: flex; flex-direction: column; justify-content: center; gap: 6px; }
    .sc-body table { border-collapse: collapse; width: 100%; } .sc-body th, .sc-body td { padding: 4px 8px; border-bottom: 1px solid #1e293b; text-align: start; }
    .sc-body th { background: #1e293b; text-align: center; position: sticky; top: 0; } .sc-body td.num { text-align: end; font-variant-numeric: tabular-nums; }
    .sc-body tr.sc-grp td { font-weight: 600; background: #111c30; } .sc-body tr.sc-tot td { font-weight: 700; border-top: 2px solid #334155; }
    .sc-body tr.sc-r { cursor: pointer; } .sc-body tr.sc-r:hover td { background: #172033; } .sc-body tr.sc-sel td { background: #3b1d2c; }
    #sc-preview { max-height: 46vh; overflow: auto; } .sc-title { color: #f87171; font-style: italic; text-align: center; font-size: 14px; margin: 4px 0; }`;
  document.head.appendChild(style);

  const hook: any = ((window as any).__mtSchedules = { result: null, fields: [], loaded: false });
  let fieldsById: Record<string, any> = {};
  let scheduled: string[] = [];
  let selRow: number | null = null;
  const status = (t: string) => ($("sc-status").innerHTML = t);
  const pid = () => getProjectId();
  const post = (url: string, body: any) => fetch(url, { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
  const labelOf = (id: string) => { const f = fieldsById[id]; return f ? (f.group && f.group !== "Built-in" ? `${f.label}  (${f.group})` : f.label) : id; };

  async function open() {
    modal.style.display = "flex";
    document.querySelectorAll<HTMLElement>(".sc-edit").forEach((e) => (e.style.display = canEdit() ? "" : "none"));
    if (!pid()) { status("Open a project first."); return; }
    status("Loading categories…");
    const [cr, sr] = await Promise.all([fetch(`/api/projects/${pid()}/schedules/categories`, { headers: getAuthHeaders() }),
      fetch(`/api/projects/${pid()}/schedules`, { headers: getAuthHeaders() })]);
    if (!cr.ok) { status(esc((await isOldServer(cr)) ? OLD_SERVER_MSG : await apiErrorMessage(cr, "Could not list categories"))); return; }
    const cats = await cr.json();
    hook.categories = cats;
    const cur = ($("sc-cat") as HTMLSelectElement).value;
    $("sc-cat").innerHTML = cats.map((c: any) => `<option value="${esc(c.key)}">${esc(c.label)} (${c.count.toLocaleString("en-GB")})${c.source.startsWith("IFC") ? " · IFC" : ""}</option>`).join("");
    const keys = new Set(cats.map((c: any) => c.key));
    $("sc-template").innerHTML = '<option value="">—</option>' + TEMPLATES.map((t, i) => keys.has(t.cat) ? `<option value="${i}">${esc(t.name)}</option>` : "").join("");
    hook.saved = sr.ok ? await sr.json() : [];
    $("sc-saved").innerHTML = '<option value="">—</option>' + hook.saved.map((s: any) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("");
    if (cur && keys.has(cur)) ($("sc-cat") as HTMLSelectElement).value = cur;
    else if (keys.has("rvt:Doors")) ($("sc-cat") as HTMLSelectElement).value = "rvt:Doors";
    if (cats.length === 0) {
      $("sc-avail").innerHTML = "";
      $("sc-sched").innerHTML = "";
      $("sc-av-n").textContent = "0 items";
      const hostedDemoBtn = (window as any).__mtOnboarding?.getState?.().hosted
        ? `<button type="button" class="app-btn app-btn-sm" id="sc-empty-demo">Open the demo project</button>`
        : "";
      $("sc-preview").innerHTML = `<div class="empty-state-card" id="schedules-empty-state">
        <div class="empty-title">No schedules yet</div>
        <div>Schedules build Revit-style element tables linked to the 3D view. Upload an IFC model to start scheduling elements.</div>
        <div class="empty-state-actions">
          <button type="button" class="app-btn app-btn-sm app-btn-primary" id="sc-empty-upload">Upload an IFC model</button>
          ${hostedDemoBtn}
        </div>
      </div>`;
      $("sc-empty-upload")?.addEventListener("click", () => { modal.style.display = "none"; document.getElementById("upload-ifc-btn")?.click(); });
      $("sc-empty-demo")?.addEventListener("click", async () => { modal.style.display = "none"; await (window as any).__mtOnboarding?.openDemoProject?.(true); });
      hook.loaded = true;
      status("");
      return;
    }
    await loadFields(false);
    if (!$("sc-preview").innerHTML.trim()) {
      $("sc-preview").innerHTML = `<div class="empty-state-card" id="schedules-empty-state">
        <div class="empty-title">Build or pick a schedule</div>
        <div>Schedules turn your BIM elements into filterable, Excel-ready tables linked to 3D selection.</div>
        <div class="empty-state-actions">
          <button type="button" class="app-btn app-btn-sm app-btn-primary" id="sc-empty-run">▶ Preview schedule</button>
        </div>
      </div>`;
      $("sc-empty-run")?.addEventListener("click", () => $("sc-run")?.click());
    }
    status("");
  }

  async function loadFields(resetScheduled = true) {
    const cat = ($("sc-cat") as HTMLSelectElement).value;
    if (!cat) return;
    $("sc-avail").innerHTML = "<option disabled>Loading…</option>";
    const r = await fetch(`/api/projects/${pid()}/schedules/fields?category=${encodeURIComponent(cat)}`, { headers: getAuthHeaders() });
    if (!r.ok) { status(esc(await apiErrorMessage(r, "Could not list fields"))); return; }
    hook.fields = await r.json();
    fieldsById = Object.fromEntries(hook.fields.map((f: any) => [f.id, f]));
    if (resetScheduled) scheduled = [];
    scheduled = scheduled.filter((id) => fieldsById[id]);
    renderLists();
    renderFilterSort();
    hook.loaded = true;
  }

  function renderLists() {
    const q = ($("sc-search") as HTMLInputElement).value.trim().toLowerCase();
    const av = hook.fields.filter((f: any) => !scheduled.includes(f.id) && (!q || f.label.toLowerCase().includes(q) || (f.group || "").toLowerCase().includes(q)));
    $("sc-av-n").textContent = `${av.length} items`;
    $("sc-avail").innerHTML = av.map((f: any) => `<option value="${esc(f.id)}" title="${esc(f.group)} · on ~${f.count.toLocaleString("en-GB")} elements">${esc(labelOf(f.id))}</option>`).join("");
    $("sc-sched").innerHTML = scheduled.map((id) => `<option value="${esc(id)}">${esc(labelOf(id))}</option>`).join("");
  }

  const fieldOptions = (cur: string) => '<option value="">(none)</option>' + [...scheduled, ...hook.fields.map((f: any) => f.id).filter((id: string) => !scheduled.includes(id))]
    .map((id) => `<option value="${esc(id)}" ${id === cur ? "selected" : ""}>${esc(labelOf(id))}</option>`).join("");
  let filters: any[] = [{}, {}, {}, {}];
  let sorts: any[] = [{}, {}, {}];
  function renderFilterSort() {
    $("sc-filters").innerHTML = filters.map((f, i) => `<div class="sc-row" style="margin-bottom:6px"><span class="sc-quiet" style="width:70px">${i ? "And:" : "Filter by:"}</span>
      <select class="app-select sc-ff" data-i="${i}" style="min-width:260px">${fieldOptions(f.field || "")}</select>
      <select class="app-select sc-fo" data-i="${i}">${OPS.map(([v, l]) => `<option value="${v}" ${v === (f.op || "equals") ? "selected" : ""}>${l}</option>`).join("")}</select>
      <input class="app-input sc-fv" data-i="${i}" value="${esc(f.value || "")}" style="width:200px"></div>`).join("");
    $("sc-sorts").innerHTML = sorts.map((s, i) => `<div class="sc-row" style="margin-bottom:6px"><span class="sc-quiet" style="width:70px">${i ? "Then by:" : "Sort by:"}</span>
      <select class="app-select sc-sf" data-i="${i}" style="min-width:260px">${fieldOptions(s.field || "")}</select>
      <label><input type="radio" name="sc-dir-${i}" value="asc" ${!s.desc ? "checked" : ""} class="sc-sd" data-i="${i}"> Ascending</label>
      <label><input type="radio" name="sc-dir-${i}" value="desc" ${s.desc ? "checked" : ""} class="sc-sd" data-i="${i}"> Descending</label></div>`).join("");
    document.querySelectorAll<HTMLSelectElement>(".sc-ff").forEach((e) => (e.onchange = () => (filters[+e.dataset.i!].field = e.value)));
    document.querySelectorAll<HTMLSelectElement>(".sc-fo").forEach((e) => (e.onchange = () => (filters[+e.dataset.i!].op = e.value)));
    document.querySelectorAll<HTMLInputElement>(".sc-fv").forEach((e) => (e.oninput = () => (filters[+e.dataset.i!].value = e.value)));
    document.querySelectorAll<HTMLSelectElement>(".sc-sf").forEach((e) => (e.onchange = () => (sorts[+e.dataset.i!].field = e.value)));
    document.querySelectorAll<HTMLInputElement>(".sc-sd").forEach((e) => (e.onchange = () => (sorts[+e.dataset.i!].desc = e.value === "desc")));
  }

  function spec() {
    return { category: ($("sc-cat") as HTMLSelectElement).value, fields: scheduled,
      filters: filters.filter((f) => f.field).map((f) => ({ field: f.field, op: f.op || "equals", value: f.value || "" })),
      sort: sorts.filter((s) => s.field).map((s) => ({ field: s.field, desc: !!s.desc })),
      itemize: ($("sc-itemize") as HTMLInputElement).checked, headers: ($("sc-headers") as HTMLInputElement).checked,
      totals: ($("sc-totals") as HTMLInputElement).checked };
  }

  async function preview() {
    if (!scheduled.length) { status("Add at least one field to the schedule (Fields tab)."); return; }
    status("Building the schedule…");
    const r = await post(`/api/projects/${pid()}/schedules/run`, { spec: spec() });
    if (!r.ok) { status(esc(await apiErrorMessage(r, "Could not build the schedule"))); return; }
    const d = (hook.result = await r.json());
    selRow = null;
    const name = ($("sc-name") as HTMLInputElement).value || "Schedule";
    let prev: any = Symbol();
    const body = d.rows.map((row: any, i: number) => {
      let g = "";
      if (d.headers && row.group?.length && row.group[0] !== prev) { prev = row.group[0]; g = `<tr class="sc-grp"><td colspan="${d.columns.length}">${esc(prev ?? "(none)")}</td></tr>`; }
      return g + `<tr class="sc-r" data-r="${i}">${row.cells.map((v: any, j: number) => `<td class="${d.columns[j].numeric ? "num" : ""}">${esc(fmt(v, d.columns[j].id))}</td>`).join("")}</tr>`;
    }).join("");
    const tot = ($("sc-totals") as HTMLInputElement).checked && d.totals.some((t: any) => t !== null)
      ? `<tr class="sc-tot">${d.totals.map((t: any, j: number) => `<td class="${d.columns[j].numeric ? "num" : ""}">${t === null ? (j === 0 ? "Grand total" : "") : esc(fmt(t, d.columns[j].id))}</td>`).join("")}</tr>` : "";
    $("sc-preview").innerHTML = `<div class="sc-title">&lt;${esc(name)}&gt;</div><table><thead><tr>${d.columns.map((c: any) => `<th title="${esc(c.group)}">${esc(c.label)}</th>`).join("")}</tr></thead>
      <tbody>${body}${tot}</tbody></table>`;
    status(`${d.row_count.toLocaleString("en-GB")} rows from ${d.elements.toLocaleString("en-GB")} elements${d.truncated ? " (first 2,000 rows shown; the Excel file has all)" : ""}.`);
    $("sc-3d").style.display = d.rows.length ? "" : "none";
    document.querySelectorAll<HTMLElement>("#sc-preview tr.sc-r").forEach((tr) => (tr.onclick = () => pickRow(+tr.dataset.r!, "highlight")));
  }

  async function pickRow(i: number, mode: "highlight" | "only") {
    selRow = i;
    document.querySelectorAll<HTMLElement>("#sc-preview tr.sc-r").forEach((tr) => tr.classList.toggle("sc-sel", +tr.dataset.r! === i));
    const r = await post(`/api/projects/${pid()}/schedules/run`, { spec: spec(), row: i });
    if (!r.ok) { status(esc(await apiErrorMessage(r, "Could not find the elements"))); return; }
    const models: Record<string, string[]> = (await r.json()).models;
    const items = Object.entries(models).flatMap(([m, gs]) => gs.map((g) => ({ model_id: Number(m), global_id: g })));
    const v = getViewer();
    const n = mode === "only" ? await v.showOnlyItems(items) : await v.highlightItems(items);
    hook.row = { row: i, mode, shown: n, items: items.length };
    status(`Row ${i + 1}: ${n.toLocaleString("en-GB")} element${n === 1 ? "" : "s"} ${mode === "only" ? "shown alone" : "highlighted"} in 3D.`);
  }

  async function exportXlsx() {
    if (!scheduled.length) { status("Add at least one field first."); return; }
    const name = ($("sc-name") as HTMLInputElement).value || "Schedule";
    status("Building the Excel file…");
    const r = await post(`/api/projects/${pid()}/schedules/export.xlsx`, { spec: spec(), name });
    if (!r.ok) { status(esc(await apiErrorMessage(r, "Export failed"))); return; }
    const fn = /filename="([^"]+)"/.exec(r.headers.get("content-disposition") || "")?.[1] || "schedule.xlsx";
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = fn;
    document.body.appendChild(a); a.click(); a.remove();
    hook.downloaded = fn;
    status(`Downloaded ${esc(fn)}.`);
  }

  async function save() {
    const name = ($("sc-name") as HTMLInputElement).value.trim();
    const r = await post(`/api/projects/${pid()}/schedules`, { name, spec: spec() });
    if (!r.ok) { status(esc(await apiErrorMessage(r, "Could not save"))); return; }
    await open();
    ($("sc-saved") as HTMLSelectElement).value = (await r.json()).id;
    status(`Saved "${esc(name)}" for this project.`);
  }

  async function applySpec(name: string, sp: any) {
    ($("sc-name") as HTMLInputElement).value = name;
    ($("sc-cat") as HTMLSelectElement).value = sp.category;
    await loadFields(true);
    scheduled = (sp.fields || []).filter((id: string) => fieldsById[id]);
    filters = [0, 1, 2, 3].map((i) => ({ ...(sp.filters?.[i] || {}) }));
    sorts = [0, 1, 2].map((i) => ({ ...(sp.sort?.[i] || {}) }));
    ($("sc-itemize") as HTMLInputElement).checked = sp.itemize !== false;
    ($("sc-headers") as HTMLInputElement).checked = !!sp.headers;
    ($("sc-totals") as HTMLInputElement).checked = sp.totals !== false;
    renderLists();
    renderFilterSort();
    await preview();
  }

  btn.onclick = () => open();
  $("close-schedules-btn").onclick = () => (modal.style.display = "none");
  modal.addEventListener("click", (e) => { if (e.target === modal) modal.style.display = "none"; });
  document.querySelectorAll<HTMLElement>(".sc-tab").forEach((t) => (t.onclick = () => {
    document.querySelectorAll<HTMLElement>(".sc-tab").forEach((x) => x.classList.toggle("sc-on", x === t));
    for (const k of ["fields", "filter", "sort"]) $(`sc-tab-${k}`).style.display = t.dataset.tab === k ? "" : "none";
    if (t.dataset.tab !== "fields") renderFilterSort();
  }));
  $("sc-cat").addEventListener("change", () => loadFields(true));
  $("sc-search").addEventListener("input", () => renderLists());
  const selected = (id: string) => [...($(id) as HTMLSelectElement).selectedOptions].map((o) => o.value);
  $("sc-add").onclick = () => { scheduled.push(...selected("sc-avail")); renderLists(); };
  $("sc-avail").addEventListener("dblclick", () => { scheduled.push(...selected("sc-avail")); renderLists(); });
  $("sc-rem").onclick = () => { const s = new Set(selected("sc-sched")); scheduled = scheduled.filter((x) => !s.has(x)); renderLists(); };
  $("sc-sched").addEventListener("dblclick", () => { const s = new Set(selected("sc-sched")); scheduled = scheduled.filter((x) => !s.has(x)); renderLists(); });
  const move = (d: number) => {
    const s = selected("sc-sched");
    if (s.length !== 1) return;
    const i = scheduled.indexOf(s[0]), j = i + d;
    if (j < 0 || j >= scheduled.length) return;
    [scheduled[i], scheduled[j]] = [scheduled[j], scheduled[i]];
    renderLists();
    ($("sc-sched") as HTMLSelectElement).value = s[0];
  };
  $("sc-up").onclick = () => move(-1);
  $("sc-down").onclick = () => move(1);
  $("sc-run").onclick = () => preview();
  $("sc-xlsx").onclick = () => exportXlsx();
  $("sc-save").onclick = () => save();
  $("sc-only").onclick = () => { if (selRow !== null) pickRow(selRow, "only"); else status("Click a row first."); };
  $("sc-showall").onclick = async () => { await getViewer()?.unhideAll?.(); status("Everything visible again."); };
  $("sc-template").addEventListener("change", () => {
    const t = TEMPLATES[Number(($("sc-template") as HTMLSelectElement).value)];
    if (t) applySpec(t.name, { category: t.cat, fields: t.fields, sort: t.sort.map((f) => ({ field: f })), itemize: t.itemize, totals: true });
  });
  $("sc-saved").addEventListener("change", () => {
    const s = (hook.saved || []).find((x: any) => x.id === ($("sc-saved") as HTMLSelectElement).value);
    if (s) applySpec(s.name, s.spec);
  });
  $("sc-del").onclick = async () => {
    const id = ($("sc-saved") as HTMLSelectElement).value;
    if (!id) { status("Choose a saved schedule to delete."); return; }
    const r = await fetch(`/api/projects/${pid()}/schedules/${id}`, { method: "DELETE", headers: getAuthHeaders() });
    const msg = r.ok ? "Deleted." : esc(await apiErrorMessage(r, "Could not delete"));
    await open();
    status(msg);
  };
  hook.open = open;
  hook.applySpec = applySpec;
  hook.setScheduled = (ids: string[]) => { scheduled = ids.filter((id) => fieldsById[id]); renderLists(); };
}

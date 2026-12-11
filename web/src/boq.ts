/**
 * Quantities (BOQ) (Project ▾ → 📐 Quantities (BOQ)): every element of the latest models grouped by section and type,
 * with count, length, area and volume, and a detailed Excel export (Summary, BOQ by type, By building & level,
 * Elements, How measured). Quantities only, no prices: every role may use it.
 */
import { apiErrorMessage, getAuthHeaders, isOldServer, OLD_SERVER_MSG } from "./api";
import { formatNumber, t } from "./i18n";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const num = (v: any, d = 0) => (typeof v === "number" && isFinite(v) ? formatNumber(v, { maximumFractionDigits: d }) : "—");
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

// one colour per BOQ section (01..19); each can be overridden on the screen
const PALETTE: Record<string, string> = { "01": "#7c3aed", "02": "#dc2626", "03": "#ea580c", "04": "#2563eb", "05": "#0891b2", "06": "#9333ea",
  "07": "#16a34a", "08": "#0ea5e9", "09": "#64748b", "10": "#38bdf8", "11": "#a16207", "12": "#f59e0b", "13": "#e879f9", "14": "#f472b6",
  "15": "#14b8a6", "16": "#84cc16", "17": "#f43f5e", "18": "#94a3b8", "19": "#78716c" };

export function setupBoq(getViewer: () => any, getProjectId: () => number | null) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-boq-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-boq-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Bill of quantities from the models: count, length, area and volume by type";
  btn.dataset.i18n = "header.boqMenu";
  btn.textContent = t("header.boqMenu");
  menu.appendChild(btn);

  const modal = document.createElement("div");
  modal.id = "boq-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 1000px; width: 96vw; max-height: 90vh; display: flex; flex-direction: column;">
      <div class="modal-header"><span style="font-weight:600;font-size:15px;color:#fff" data-i18n="boq.title">${esc(t("boq.title"))}</span>
        <button id="close-boq-btn" class="modal-close-btn" aria-label="Close" data-i18n-aria="viewer.close">×</button></div>
      <div class="modal-body bq-body">
        <div class="bq-row">
          <label class="bq-quiet"><span data-i18n="boq.building">${esc(t("boq.building"))}</span> <select id="bq-building" class="app-select"><option value="" data-i18n="boq.allBuildings">${esc(t("boq.allBuildings"))}</option></select></label>
          <label class="bq-quiet"><input type="checkbox" id="bq-elements" checked> <span data-i18n="boq.includeElements">${esc(t("boq.includeElements"))}</span></label>
          <button class="app-btn app-btn-sm app-btn-primary" id="bq-download" data-i18n="boq.downloadExcel">${esc(t("boq.downloadExcel"))}</button>
          <button class="app-btn app-btn-sm" id="bq-mat-btn" title="Quantities by material, and wall/floor build-ups layer by layer" data-i18n="boq.materials">${esc(t("boq.materials"))}</button>
          <button class="app-btn app-btn-sm" id="bq-ver-btn" title="What changed in the quantities between two versions of a model" data-i18n="boq.compareVersions">${esc(t("boq.compareVersions"))}</button>
          <span id="bq-status" class="bq-quiet"></span>
        </div>
        <div id="bq-mat" class="bq-3d" style="display:none"></div>
        <div id="bq-ver" class="bq-3d" style="display:none"></div>
        <div id="bq-head" class="bq-quiet"></div>
        <div class="bq-row bq-3d">
          <b data-i18n="boq.view3d">${esc(t("boq.view3d"))}</b>
          <input id="bq-find" class="app-input" placeholder="Find types, e.g. column, 200mm, landing" data-i18n-placeholder="boq.findPlaceholder" style="width:240px">
          <button class="app-btn app-btn-sm" id="bq-colour" title="Colour the ticked sections/types; everything else becomes a faint ghost" data-i18n="boq.colourTicked">${esc(t("boq.colourTicked"))}</button>
          <button class="app-btn app-btn-sm" id="bq-only" title="Show only the ticked sections/types; hide everything else" data-i18n="boq.showOnlyTicked">${esc(t("boq.showOnlyTicked"))}</button>
          <button class="app-btn app-btn-sm" id="bq-reset" title="Back to normal colours, everything visible" data-i18n="boq.reset3d">${esc(t("boq.reset3d"))}</button>
          <span id="bq-3d-status" class="bq-quiet"></span>
        </div>
        <div id="bq-table"></div>
        <div class="bq-quiet" data-i18n="boq.footnote">${esc(t("boq.footnote"))}</div>
      </div>
    </div>`;
  document.body.appendChild(modal);
  const style = document.createElement("style");
  style.textContent = `
    .bq-body { overflow-y: auto; font-size: 12px; color: #e2e8f0; display: flex; flex-direction: column; gap: 10px; }
    .bq-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
    .bq-quiet { color: #94a3b8; font-size: 11px; } .bq-warn { color: #fbbf24; }
    .bq-body table { width: 100%; border-collapse: collapse; }
    .bq-body th, .bq-body td { text-align: start; padding: 4px 6px; border-bottom: 1px solid #1e293b; }
    .bq-body td.num, .bq-body th.num { text-align: end; font-variant-numeric: tabular-nums; }
    .bq-body tr.bq-total td { font-weight: 600; border-top: 1px solid #334155; }
    .bq-3d { border: 1px solid #1e293b; border-radius: 6px; padding: 6px 8px; }
    .bq-body input[type=color] { width: 26px; height: 20px; padding: 0; border: none; background: none; cursor: pointer; vertical-align: middle; }
    .bq-body .bq-sec { cursor: pointer; } .bq-body .bq-sec:hover { color: #fff; text-decoration: underline; }
    .bq-body tr.bq-type td { background: #0f172a; font-size: 11px; } .bq-body tr.bq-type td.bq-tname { padding-inline-start: 28px; }
    .bq-act { padding: 1px 6px !important; font-size: 11px !important; }`;
  document.head.appendChild(style);

  const hook: any = ((window as any).__mtBoq = { data: null, loaded: false });
  const colours: Record<string, string> = {};          // section_no -> colour (override)
  const typeColours: Record<string, string> = {};      // "sec|type" -> colour (override)
  const ticked = new Set<string>();                    // "s:07" or "t:07|Basic Wall: 200mm"
  const open = new Set<string>();                      // expanded sections
  const colourOf = (sec: string) => colours[sec] || PALETTE[sec] || "#94a3b8";
  const status = (t: string) => ($("bq-status").textContent = t);

  async function load() {
    const pid = getProjectId();
    if (!pid) { $("bq-head").textContent = "Open a project first."; return; }
    const b = ($("bq-building") as HTMLSelectElement).value;
    $("bq-head").textContent = "Measuring…";
    const r = await fetch(`/api/projects/${pid}/boq${b ? `?building=${encodeURIComponent(b)}` : ""}`, { headers: getAuthHeaders() });
    if (!r.ok) { $("bq-head").textContent = await apiErrorMessage(r, "Could not measure the models"); return; }
    const d = (hook.data = await r.json());
    hook.loaded = true;
    const sel = $("bq-building") as HTMLSelectElement;
    if (!b && sel.options.length === 1) sel.innerHTML += d.buildings.map((x: string) => `<option>${esc(x)}</option>`).join("");
    $("bq-head").innerHTML = d.elements
      ? `${esc(t("boq.summary", { elements: num(d.elements), types: num(d.types), models: num(d.models) }))}.`
      : esc(t("boq.noMeasurable"));
    const T = d.sections.reduce((a: any, s: any) => ({ count: a.count + s.count, area: a.area + s.area, volume: a.volume + s.volume, length: a.length + s.length, missing: a.missing + s.missing }),
      { count: 0, area: 0, volume: 0, length: 0, missing: 0 });
    hook.total = T;
    renderTable();
  }

  function renderTable() {
    const d = hook.data;
    if (!d || !d.sections.length) { $("bq-table").innerHTML = ""; return; }
    const T = hook.total;
    const find = ($("bq-find") as HTMLInputElement).value.trim().toLowerCase();
    const typesOf = (sec: string) => d.by_type.filter((t: any) => t.section_no === sec && (!find || t.type.toLowerCase().includes(find) || t.section.toLowerCase().includes(find)));
    const rows = d.sections.map((s: any) => {
      const types = typesOf(s.section_no);
      if (find && !types.length) return "";
      const isOpen = open.has(s.section_no) || !!find;
      const sk = `s:${s.section_no}`;
      const head = `<tr data-sec="${esc(s.section_no)}"><td><input type="checkbox" class="bq-tick" data-k="${esc(sk)}" ${ticked.has(sk) ? "checked" : ""}></td>
        <td><input type="color" class="bq-col" data-sec="${esc(s.section_no)}" value="${colourOf(s.section_no)}" title="Colour for this section in 3D"></td>
        <td>${esc(s.section_no)}</td><td><span class="bq-sec" data-open="${esc(s.section_no)}" title="Show the types">${isOpen ? "▾" : "▸"} ${esc(s.section)}</span> <span class="bq-quiet">${types.length} types</span></td>
        <td class="num">${num(s.main_qty, 1)}</td><td>${esc(s.unit)}</td><td class="num">${num(s.count)}</td><td class="num">${num(s.area, 1)}</td>
        <td class="num">${num(s.volume, 1)}</td><td class="num">${num(s.length, 1)}</td><td class="num ${s.missing ? "bq-warn" : ""}">${num(s.missing)}</td>
        <td style="white-space:nowrap"><button class="app-btn app-btn-sm bq-act" data-only="${esc(sk)}" title="Show only this section in 3D">${esc(t("boq.only"))}</button>
          <button class="app-btn app-btn-sm bq-act" data-col1="${esc(sk)}" title="Colour only this section; ghost the rest">${esc(t("boq.colour"))}</button></td></tr>`;
      const sub = isOpen ? types.map((tp: any) => {
        const tk = `t:${tp.section_no}|${tp.type}`;
        return `<tr class="bq-type"><td><input type="checkbox" class="bq-tick" data-k="${esc(tk)}" ${ticked.has(tk) ? "checked" : ""}></td>
          <td><input type="color" class="bq-tcol" data-tk="${esc(tk)}" value="${typeColours[tk] || colourOf(tp.section_no)}" title="Colour for this type"></td>
          <td></td><td class="bq-tname">${esc(tp.type)}</td><td class="num">${num(tp.main_qty, 1)}</td><td>${esc(tp.unit)}</td><td class="num">${num(tp.count)}</td>
          <td colspan="3"></td><td class="num ${tp.missing ? "bq-warn" : ""}">${num(tp.missing)}</td>
          <td style="white-space:nowrap"><button class="app-btn app-btn-sm bq-act" data-only="${esc(tk)}">${esc(t("boq.only"))}</button>
            <button class="app-btn app-btn-sm bq-act" data-col1="${esc(tk)}">${esc(t("boq.colour"))}</button></td></tr>`;
      }).join("") : "";
      return head + sub;
    }).join("");
    $("bq-table").innerHTML = `<table><thead><tr><th title="Tick to include in the 3D view"></th><th>${esc(t("boq.colColour"))}</th><th>${esc(t("boq.colNo"))}</th><th>${esc(t("boq.colSectionType"))}</th><th class="num">${esc(t("boq.colMainQty"))}</th><th>${esc(t("boq.colUnit"))}</th>
      <th class="num">${esc(t("boq.colElements"))}</th><th class="num">${esc(t("boq.colArea"))}</th><th class="num">${esc(t("boq.colVolume"))}</th><th class="num">${esc(t("boq.colLength"))}</th><th class="num">${esc(t("boq.colMissing"))}</th><th>${esc(t("boq.colAction"))}</th></tr></thead><tbody>
      ${rows}<tr class="bq-total"><td></td><td></td><td></td><td>${esc(t("boq.total"))}</td><td></td><td></td><td class="num">${num(T.count)}</td><td class="num">${num(T.area, 1)}</td>
        <td class="num">${num(T.volume, 1)}</td><td class="num">${num(T.length, 1)}</td><td class="num">${num(T.missing)}</td><td></td></tr></tbody></table>`;
    document.querySelectorAll<HTMLInputElement>(".bq-tick").forEach((i) => (i.onchange = () => { i.checked ? ticked.add(i.dataset.k!) : ticked.delete(i.dataset.k!); }));
    document.querySelectorAll<HTMLInputElement>(".bq-col").forEach((i) => (i.oninput = () => { colours[i.dataset.sec!] = i.value; }));
    document.querySelectorAll<HTMLInputElement>(".bq-tcol").forEach((i) => (i.oninput = () => { typeColours[i.dataset.tk!] = i.value; }));
    document.querySelectorAll<HTMLElement>("[data-open]").forEach((el) => (el.onclick = () => {
      const k = el.dataset.open!; open.has(k) ? open.delete(k) : open.add(k); renderTable();
    }));
    document.querySelectorAll<HTMLElement>("[data-only]").forEach((b) => (b.onclick = () => show3d([b.dataset.only!], "isolate")));
    document.querySelectorAll<HTMLElement>("[data-col1]").forEach((b) => (b.onclick = () => show3d([b.dataset.col1!], "colour")));
  }

  function groupOf(k: string) {
    const d = hook.data;
    if (k.startsWith("s:")) {
      const sec = k.slice(2), s = d.sections.find((x: any) => x.section_no === sec);
      return { key: k, section_no: sec, color: colourOf(sec), label: `${sec} ${s?.section || ""}`, count: s?.count || 0 };
    }
    const [sec, ...rest] = k.slice(2).split("|");
    const type = rest.join("|"), t = d.by_type.find((x: any) => x.section_no === sec && x.type === type);
    return { key: k, section_no: sec, type, color: typeColours[k] || colourOf(sec), label: type, count: t?.count || 0 };
  }

  async function show3d(keys: string[], mode: "colour" | "isolate") {
    const v = getViewer(), pid = getProjectId();
    const st = (t: string) => ($("bq-3d-status").textContent = t);
    if (!v || !pid) { st("Open a project with models first."); return; }
    // a ticked type inside a ticked section: the type wins (its own colour), the rest of the section keeps the section's
    const groups = keys.map(groupOf);
    if (!groups.length) { st("Tick one or more sections or types first (or use Only / Colour on a row)."); return; }
    if (groups.length > 30) { st("Up to 30 at a time: tick whole sections instead of many types."); return; }
    st("Finding the elements…");
    const b = ($("bq-building") as HTMLSelectElement).value;
    const q = new URLSearchParams({ groups: JSON.stringify(groups.map(({ key, section_no, type }) => (type === undefined ? { key, section_no } : { key, section_no, type }))) });
    if (b) q.set("building", b);
    const r = await fetch(`/api/projects/${pid}/boq/elements?${q}`, { headers: getAuthHeaders() });
    if (!r.ok) { st(await apiErrorMessage(r, "Could not find the elements")); return; }
    const res = await r.json();
    const byKey: Record<string, any> = Object.fromEntries(res.groups.map((g: any) => [g.key, g]));
    // types listed after sections, so a type's colour paints over its section's
    const ordered = [...groups].sort((a, b2) => Number(!!a.type) - Number(!!b2.type));
    st("Colouring the 3D view…");
    const n = await v.applyBoqGroups(ordered.map((g) => ({ color: g.color, models: byKey[g.key]?.models || {} })), mode);
    hook.applied = { mode, keys, shown: n };
    st(n ? `${num(n)} elements ${mode === "isolate" ? "shown alone" : "coloured"}${res.truncated ? " (first 300,000)" : ""}.` : "None of these elements is in the loaded 3D models.");
    legend(groups, mode, byKey);
    if (n) modal.style.display = "none";
  }

  function legend(groups: any[], mode: string, byKey: Record<string, any>) {
    const ov = document.getElementById("legend-overlay"), title = document.getElementById("legend-title"), items = document.getElementById("legend-items");
    if (!ov || !title || !items) return;
    title.textContent = `Quantities: ${mode === "isolate" ? "shown alone" : "coloured"} (click a row to show it alone)`;
    items.innerHTML = "";
    for (const g of groups) {
      const row = document.createElement("div");
      row.className = "legend-item bq-legend-row";
      row.innerHTML = `<span class="legend-swatch" style="display:inline-block;width:12px;height:12px;border-radius:2px;background:${g.color}"></span>
        <span class="legend-label" style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(g.label)}</span>
        <span class="legend-count" style="font-size:11px;color:#94a3b8;font-weight:600">${num(byKey[g.key]?.count ?? g.count)}</span>`;
      row.onclick = () => show3d([g.key], "isolate");
      items.appendChild(row);
    }
    const reset = document.createElement("div");
    reset.className = "legend-item";
    reset.innerHTML = '<span class="legend-label" style="color:#7dd3fc">↺ Reset 3D</span>';
    reset.onclick = () => reset3d();
    items.appendChild(reset);
    ov.style.display = "block";
  }

  async function reset3d() {
    await getViewer()?.clearBoqGroups?.();
    hook.applied = null;
    const ov = document.getElementById("legend-overlay");
    if (ov && document.querySelector(".bq-legend-row")) ov.style.display = "none";
    $("bq-3d-status").textContent = "3D view back to normal.";
  }

  async function download() {
    const pid = getProjectId();
    if (!pid) return;
    const b = ($("bq-building") as HTMLSelectElement).value;
    const q = new URLSearchParams();
    if (b) q.set("building", b);
    if (!($("bq-elements") as HTMLInputElement).checked) q.set("elements", "false");
    status("Building the Excel file…");
    const r = await fetch(`/api/projects/${pid}/boq.xlsx?${q}`, { headers: getAuthHeaders() });
    if (!r.ok) { status(await apiErrorMessage(r, "Export failed")); return; }
    const name = /filename="([^"]+)"/.exec(r.headers.get("content-disposition") || "")?.[1] || "BOQ.xlsx";
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    status(`Downloaded ${name}.`);
    hook.downloaded = name;
  }

  btn.onclick = () => { modal.style.display = "flex"; status(""); load(); };
  $("close-boq-btn").onclick = () => (modal.style.display = "none");
  modal.addEventListener("click", (e) => { if (e.target === modal) modal.style.display = "none"; });
  $("bq-building").addEventListener("change", () => load());
  $("bq-download").onclick = () => download();
  $("bq-find").addEventListener("input", () => renderTable());
  $("bq-colour").onclick = () => show3d([...ticked], "colour");
  $("bq-only").onclick = () => show3d([...ticked], "isolate");
  $("bq-reset").onclick = () => reset3d();
  hook.show3d = show3d;

  // ---------------------------------------------------------------- 🧱 materials
  const toItems = (models: Record<string, string[]>) => Object.entries(models).flatMap(([m, gs]) => gs.map((g) => ({ model_id: Number(m), global_id: g })));
  async function materials() {
    const box = $("bq-mat"), pid = getProjectId();
    if (!pid) return;
    box.style.display = ""; $("bq-ver").style.display = "none";
    const st = await (await fetch(`/api/projects/${pid}/materials/status`, { headers: getAuthHeaders() })).json().catch(() => null);
    if (!st) { box.innerHTML = `<span class="bq-warn">${esc(OLD_SERVER_MSG)}</span>`; return; }
    if (st.ready < st.models || st.running) {
      box.innerHTML = `<b>🧱 Materials</b> <span class="bq-quiet">Materials are read from the IFC files once (a few seconds per file) and kept.</span>
        <div style="margin-top:6px">${st.ready} of ${st.models} models read${st.running ? ` · reading ${esc(st.current || "")}…` : ""}${st.error ? ` · <span class="bq-warn">${esc(st.error)}</span>` : ""}</div>
        ${st.running ? "" : `<button class="app-btn app-btn-sm app-btn-primary" id="bq-mat-read" style="margin-top:6px">Read materials from the models</button>`}`;
      $("bq-mat-read")?.addEventListener("click", async () => {
        await fetch(`/api/projects/${pid}/materials/prepare`, { method: "POST", headers: getAuthHeaders() });
        hook.matPolling = true;
        const poll = async () => { const s2 = await (await fetch(`/api/projects/${pid}/materials/status`, { headers: getAuthHeaders() })).json();
          if (s2.running) { box.querySelector("div")!.textContent = `${s2.ready} of ${s2.models} models read · reading ${s2.current || ""}…`; setTimeout(poll, 1000); }
          else { hook.matPolling = false; materials(); } };
        setTimeout(poll, 500);
      });
      if (st.running) setTimeout(materials, 1500);
      if (!st.ready) return;
    }
    const b = ($("bq-building") as HTMLSelectElement).value;
    const r = await fetch(`/api/projects/${pid}/materials${b ? `?building=${encodeURIComponent(b)}` : ""}`, { headers: getAuthHeaders() });
    if (!r.ok) { box.innerHTML = esc(await apiErrorMessage(r, "Could not list materials")); return; }
    const d = (hook.materials = await r.json());
    const head = box.innerHTML.includes("models read") && st.ready < st.models ? box.innerHTML : "";
    box.innerHTML = `${head}<div class="bq-row"><b>🧱 Materials</b><span class="bq-quiet">${d.materials.length} materials${d.missing_models.length ? ` · not read yet: ${esc(d.missing_models.join(", "))}` : ""}. Click a material to select it in 3D.</span>
        <a class="app-btn app-btn-sm" id="bq-mat-xlsx" href="#">⬇ Materials Excel</a></div>
      <div style="max-height:220px;overflow:auto"><table><thead><tr><th>Material</th><th class="num">Elements</th><th class="num">Area m²</th><th class="num">Volume m³</th><th class="num">No volume</th><th>Mostly in</th><th>3D</th></tr></thead><tbody>
      ${d.materials.map((m: any, i: number) => `<tr class="bq-mrow" data-i="${i}" style="cursor:pointer"><td>${esc(m.material)}</td><td class="num">${num(m.elements)}</td><td class="num">${num(m.area, 1)}</td>
        <td class="num">${num(m.volume, 2)}</td><td class="num ${m.no_volume ? "bq-warn" : ""}">${num(m.no_volume)}</td><td class="bq-quiet">${esc(Object.keys(m.sections).slice(0, 2).join(", "))}</td>
        <td><button class="app-btn app-btn-sm bq-act bq-monly" data-i="${i}">Only</button></td></tr>`).join("")}</tbody></table></div>
      ${d.assemblies.length ? `<details style="margin-top:6px"><summary class="bq-quiet" style="cursor:pointer">Build-ups layer by layer (${d.assemblies.length} types)</summary>
        <div style="max-height:200px;overflow:auto"><table><thead><tr><th>Section</th><th>Type</th><th class="num">Elements</th><th class="num">Area m²</th><th class="num">Total mm</th><th>Layers (mm)</th></tr></thead><tbody>
        ${d.assemblies.map((a: any) => `<tr><td>${esc(a.section)}</td><td>${esc(a.type)}</td><td class="num">${num(a.elements)}</td><td class="num">${num(a.area, 1)}</td>
          <td class="num">${a.total_mm ?? "—"}</td><td>${a.layers.map((l: any) => `${esc(l[0])}${l[1] ? ` <b>${l[1]}</b>` : ""}`).join(" | ")}</td></tr>`).join("")}</tbody></table></div></details>` : ""}`;
    ($("bq-mat-xlsx") as HTMLAnchorElement).onclick = async (e) => {
      e.preventDefault();
      const x = await fetch(`/api/projects/${pid}/materials.xlsx${b ? `?building=${encodeURIComponent(b)}` : ""}`, { headers: getAuthHeaders() });
      const a = document.createElement("a"); a.href = URL.createObjectURL(await x.blob()); a.download = "Materials.xlsx"; document.body.appendChild(a); a.click(); a.remove();
      hook.matDownloaded = true;
    };
    const pick = async (i: number, only: boolean) => {
      const m = d.materials[i];
      const q = new URLSearchParams({ material: m.material }); if (b) q.set("building", b);
      const x = await fetch(`/api/projects/${pid}/materials/elements?${q}`, { headers: getAuthHeaders() });
      if (!x.ok) return;
      const items = toItems((await x.json()).models);
      const v = getViewer();
      const n = only ? await v.showOnlyItems(items) : await v.highlightItems(items);
      hook.matSelected = { material: m.material, shown: n, only };
      $("bq-3d-status").textContent = `${m.material}: ${num(n)} elements ${only ? "shown alone" : "selected"} in 3D.`;
      if (only) modal.style.display = "none";
    };
    box.querySelectorAll<HTMLElement>(".bq-mrow").forEach((tr) => (tr.onclick = (e) => { if ((e.target as HTMLElement).tagName !== "BUTTON") pick(+tr.dataset.i!, false); }));
    box.querySelectorAll<HTMLElement>(".bq-monly").forEach((bt) => (bt.onclick = () => pick(+bt.dataset.i!, true)));
  }

  // ---------------------------------------------------------------- Δ compare versions
  async function compareVersions() {
    const box = $("bq-ver"), pid = getProjectId();
    if (!pid) return;
    box.style.display = ""; $("bq-mat").style.display = "none";
    const r = await fetch(`/api/projects/${pid}/boq/versions`, { headers: getAuthHeaders() });
    if (!r.ok) { box.innerHTML = esc((await isOldServer(r)) ? OLD_SERVER_MSG : await apiErrorMessage(r, "Could not list versions")); return; }
    const models = await r.json();
    const multi = models.filter((m: any) => m.versions.length > 1);
    const all = models.flatMap((m: any) => m.versions.map((v: any) => ({ ...v, name: m.name })));
    const opt = (sel: number) => all.map((v: any) => `<option value="${v.id}" ${v.id === sel ? "selected" : ""}>${esc(v.name)} · v${v.version}${v.is_latest ? " (latest)" : ""}</option>`).join("");
    const first = multi[0];
    const tgt = first ? first.versions[0].id : all[0]?.id, base = first ? first.versions[1].id : all[1]?.id ?? all[0]?.id;
    box.innerHTML = `<div class="bq-row"><b>Δ Compare versions</b>
      <span class="bq-quiet">${multi.length ? `${multi.length} model${multi.length === 1 ? " has" : "s have"} more than one version.` : "Each model has one version so far: upload a new version to compare, or compare two models."}</span></div>
      <div class="bq-row" style="margin-top:4px"><label class="bq-quiet">Before <select id="bq-v-base" class="app-select">${opt(base)}</select></label>
        <label class="bq-quiet">After <select id="bq-v-tgt" class="app-select">${opt(tgt)}</select></label>
        <label class="bq-quiet"><input type="checkbox" id="bq-v-same"> show unchanged types</label>
        <button class="app-btn app-btn-sm app-btn-primary" id="bq-v-go">Compare</button><span id="bq-v-sum" class="bq-quiet"></span></div><div id="bq-v-out"></div>`;
    $("bq-v-go").onclick = async () => {
      const q = new URLSearchParams({ base_model_id: ($("bq-v-base") as HTMLSelectElement).value, target_model_id: ($("bq-v-tgt") as HTMLSelectElement).value });
      $("bq-v-sum").textContent = "Comparing…";
      const x = await fetch(`/api/projects/${pid}/boq/changes?${q}`, { headers: getAuthHeaders() });
      if (!x.ok) { $("bq-v-sum").textContent = await apiErrorMessage(x, "Could not compare"); return; }
      const d = (hook.changes = await x.json());
      const showSame = ($("bq-v-same") as HTMLInputElement).checked;
      const s2 = d.summary;
      $("bq-v-sum").textContent = `${s2.added} types added, ${s2.removed} removed, ${s2.changed} changed, ${s2.same} unchanged.`;
      const colour: Record<string, string> = { added: "#4ade80", removed: "#f87171", changed: "#fbbf24", same: "#94a3b8" };
      const mk = (r2: any, q2: string, dg: number) => `${num(r2[q2 + "_before"], dg)} → ${num(r2[q2 + "_after"], dg)} <b style="color:${r2[q2 + "_change"] > 0 ? "#4ade80" : r2[q2 + "_change"] < 0 ? "#f87171" : "#94a3b8"}">${r2[q2 + "_change"] > 0 ? "+" : ""}${num(r2[q2 + "_change"], dg)}</b>`;
      const rows = d.rows.filter((r2: any) => showSame || r2.status !== "same");
      $("bq-v-out").innerHTML = rows.length ? `<div style="max-height:260px;overflow:auto"><table><thead><tr><th>Status</th><th>Section</th><th>Type</th><th>Count</th><th>Main quantity</th></tr></thead><tbody>
        ${rows.map((r2: any) => { const mq = r2.unit === "nr" ? "count" : r2.unit === "m²" ? "area" : r2.unit === "m³" ? "volume" : "length";
          return `<tr><td style="color:${colour[r2.status]}">${r2.status}${r2.elements_added || r2.elements_removed ? ` <span class="bq-quiet">(+${r2.elements_added || 0}/−${r2.elements_removed || 0})</span>` : ""}</td>
          <td>${esc(r2.section)}</td><td>${esc(r2.type)}</td><td>${mk(r2, "count", 0)}</td><td>${mq === "count" ? "" : mk(r2, mq, 1) + " " + esc(r2.unit)}</td></tr>`; }).join("")}</tbody></table></div>`
        : '<div class="bq-quiet">No quantity changes between these two.</div>';
    };
  }
  $("bq-mat-btn").onclick = () => materials();
  $("bq-ver-btn").onclick = () => compareVersions();
  hook.materialsOpen = materials;
  hook.reset3d = reset3d;
}

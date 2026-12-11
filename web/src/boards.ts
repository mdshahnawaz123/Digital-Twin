/**
 * Boards (Project ▾ → 📊 Boards): Vyssuals-style chart boards on the model data (2026-11-10).
 * A docked panel over the 3D view: chart cards (bar, donut, total, ratio) built in three picks (category → parameter →
 * chart), board-wide filters with value suggestions that can be switched off, click a bar/slice to select its elements
 * in 3D, colour the whole model by a chart (with its colours as the legend), colour picker per value, saved boards and
 * firm templates. Server: app/boards.py (numbers from the schedule engine, so they match Schedules and the BOQ).
 */
import { apiErrorMessage, getAuthHeaders, isOldServer, OLD_SERVER_MSG } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const nf = (v: any, d = 0) => (typeof v === "number" && isFinite(v) ? v.toLocaleString("en-GB", { maximumFractionDigits: d }) : "—");
const PALETTE = ["#3b82f6", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6", "#06b6d4", "#f97316", "#84cc16", "#ec4899", "#14b8a6", "#eab308", "#6366f1",
  "#22c55e", "#e11d48", "#0ea5e9", "#a855f7", "#d946ef", "#64748b"];
const KINDS: Array<[string, string]> = [["bar", "Bar"], ["donut", "Donut"], ["total", "Total"], ["ratio", "Ratio (part of total)"],
  ["rule", "Rule check (pass/fail)"], ["missing", "Missing values"]];
// 🩺 Model check: missing-value checks added for these parameters when the category has them
const CHECKS: Array<[string, string[]]> = [["rvt:Doors", ["Fire Rating", "Mark"]], ["rvt:Walls", ["Fire Rating"]], ["rvt:Rooms", ["Department", "Name"]],
  ["rvt:Windows", ["Mark"]], ["rvt:Floors", ["Assembly Code"]]];
const OPS: Array<[string, string]> = [["equals", "="], ["not_equals", "≠"], ["contains", "contains"], ["not_contains", "doesn't contain"],
  ["begins_with", "begins with"], ["gt", ">"], ["lt", "<"], ["has_value", "has a value"], ["has_no_value", "has no value"]];

type Card = { id: string; kind: string; category: string; group_by?: string; measure?: string; title?: string; colors?: Record<string, string>;
  condition?: { field: string; op: string; value: string }; rules?: Array<{ field: string; op: string; value: string }>; field?: string };
type Filter = { field: string; op: string; value: string; enabled: boolean; category?: string };

export function setupBoards(getViewer: () => any, getProjectId: () => number | null, canEdit: () => boolean) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-boards-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-boards-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Chart boards on the model data: click a chart to select or colour elements in 3D";
  btn.textContent = "📈 Boards";
  menu.appendChild(btn);

  const panel = document.createElement("div");
  panel.id = "boards-panel";
  panel.style.display = "none";
  panel.innerHTML = `
    <div class="bd-head">
      <b>📊 Boards</b>
      <select id="bd-saved" class="app-select" title="Saved boards"><option value="">New board</option></select>
      <input id="bd-name" class="app-input" value="New board" style="width:170px" title="Board name">
      <button class="app-btn app-btn-sm bd-edit" id="bd-save">💾 Save</button>
      <button class="app-btn app-btn-sm bd-edit" id="bd-del" title="Delete this saved board">🗑</button>
      <select id="bd-template" class="app-select" title="Start from a firm template"><option value="">Templates…</option></select>
      <button class="app-btn app-btn-sm bd-edit" id="bd-save-tpl" title="Save this board as a template for every project of the firm">Save as template</button>
      <button class="app-btn app-btn-sm" id="bd-check" title="Add missing-value checks for common parameters (Fire Rating, Mark, Department, …)">🩺 Model check</button>
      <button class="app-btn app-btn-sm" id="bd-xlsx" title="Every chart on its own sheet; checks list the elements to fix">⬇ Excel</button>
      <span style="flex:1"></span>
      <button class="app-btn app-btn-sm" id="bd-reset3d" title="Normal colours, everything visible">↺ Reset 3D</button>
      <button class="app-btn app-btn-sm" id="bd-size" title="Bigger / smaller">⤢</button>
      <button class="app-btn app-btn-sm" id="bd-min" title="Minimise">▁</button>
      <button class="app-btn app-btn-sm" id="bd-close" title="Close">×</button>
    </div>
    <div class="bd-filters" id="bd-filters"></div>
    <div class="bd-body">
      <div class="bd-add" id="bd-add">
        <b>Add a chart</b>
        <label>1 · Category <select id="bd-new-cat" class="app-select"></select></label>
        <label>2 · Parameter <select id="bd-new-field" class="app-select"></select></label>
        <label>3 · Chart <select id="bd-new-kind" class="app-select">${KINDS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select></label>
        <label id="bd-measure-l">Measure <select id="bd-new-measure" class="app-select"></select></label>
        <span id="bd-new-cond" style="display:none">Condition <select id="bd-cond-field" class="app-select"></select>
          <select id="bd-cond-op" class="app-select">${OPS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>
          <input id="bd-cond-value" class="app-input" list="bd-cond-values" style="width:130px"><datalist id="bd-cond-values"></datalist></span>
        <button class="app-btn app-btn-sm app-btn-primary" id="bd-add-btn">+ Add chart</button>
        <span id="bd-status" class="bd-quiet"></span>
      </div>
      <div class="bd-grid" id="bd-grid"></div>
    </div>`;
  document.body.appendChild(panel);
  const style = document.createElement("style");
  style.textContent = `
    #boards-panel { position: fixed; left: 0; right: 0; bottom: 0; height: 46vh; z-index: 60; background: #0b1220f2; border-top: 2px solid #1e3a5f;
      display: flex; flex-direction: column; color: #e2e8f0; font-size: 12px; backdrop-filter: blur(3px); }
    #boards-panel.bd-big { height: 88vh; } #boards-panel.bd-min { height: auto; } #boards-panel.bd-min .bd-body, #boards-panel.bd-min .bd-filters { display: none; }
    .bd-head { display: flex; gap: 6px; align-items: center; padding: 6px 10px; border-bottom: 1px solid #1e293b; flex-wrap: wrap; }
    .bd-filters { display: flex; gap: 6px; align-items: center; padding: 5px 10px; flex-wrap: wrap; border-bottom: 1px solid #1e293b; }
    .bd-chip { display: inline-flex; gap: 4px; align-items: center; background: #1e293b; border: 1px solid #334155; border-radius: 999px; padding: 2px 8px; }
    .bd-chip.bd-off { opacity: .45; text-decoration: line-through; } .bd-chip button { background: none; border: none; color: #94a3b8; cursor: pointer; padding: 0 2px; }
    .bd-body { overflow: auto; padding: 8px 10px; display: flex; flex-direction: column; gap: 8px; }
    .bd-add { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; } .bd-add label { color: #94a3b8; font-size: 11px; display: flex; gap: 4px; align-items: center; }
    .bd-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(330px, 1fr)); gap: 8px; }
    .bd-card { background: #0f172a; border: 1px solid #1e293b; border-radius: 8px; padding: 8px; min-height: 190px; display: flex; flex-direction: column; }
    .bd-card h5 { margin: 0 0 6px; font-size: 12px; display: flex; gap: 6px; align-items: center; }
    .bd-card h5 span { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .bd-card h5 button { padding: 1px 6px !important; font-size: 11px !important; }
    .bd-quiet { color: #94a3b8; font-size: 11px; } .bd-big-num { font-size: 30px; font-weight: 700; color: #fff; margin-top: 18px; }
    .bd-bars { overflow-y: auto; max-height: 220px; } .bd-bar { display: grid; grid-template-columns: 38% 1fr auto; gap: 6px; align-items: center; padding: 2px 0; cursor: pointer; }
    .bd-bar:hover { background: #172033; } .bd-bar.bd-sel { background: #3b1d2c; } .bd-bar .lbl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .bd-bar .trk { background: #1e293b; height: 12px; border-radius: 3px; overflow: hidden; } .bd-bar .fill { height: 100%; border-radius: 3px; }
    .bd-bar input[type=color], .bd-leg input[type=color] { width: 14px; height: 14px; padding: 0; border: none; background: none; cursor: pointer; vertical-align: middle; }
    .bd-donut { display: flex; gap: 8px; align-items: center; } .bd-donut svg path { cursor: pointer; } .bd-donut svg path:hover { opacity: .8; }
    .bd-leg { max-height: 170px; overflow-y: auto; flex: 1; } .bd-leg div { display: flex; gap: 4px; align-items: center; cursor: pointer; padding: 1px 0; }
    .bd-leg div span.l { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }`;
  document.head.appendChild(style);

  const hook: any = ((window as any).__mtBoards = { cards: [], filters: [], data: {}, loaded: false });
  let cards: Card[] = [];
  let filters: Filter[] = [];
  let boardId: string | null = null;
  const fieldsCache: Record<string, any[]> = {};
  const status = (t: string) => ($("bd-status").innerHTML = t);
  const pid = () => getProjectId();
  const post = (url: string, body: any) => fetch(url, { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
  const uid = () => Math.random().toString(36).slice(2, 10);
  const catLabel = (k: string) => (k || "").split(":").slice(1).join(":");
  const fieldLabel = (cat: string, id: string) => {
    if (!id) return "";
    const f = (fieldsCache[cat] || []).find((x: any) => x.id === id) || Object.values(fieldsCache).flat().find((x: any) => x.id === id);
    return f ? f.label : id.startsWith("p:") ? id.split("\u001f")[1] : id;
  };

  async function fieldsOf(cat: string): Promise<any[]> {
    if (!cat) return [];
    if (fieldsCache[cat]) return fieldsCache[cat];
    const r = await fetch(`/api/projects/${pid()}/schedules/fields?category=${encodeURIComponent(cat)}`, { headers: getAuthHeaders() });
    fieldsCache[cat] = r.ok ? await r.json() : [];
    return fieldsCache[cat];
  }

  async function open() {
    panel.style.display = "flex";
    document.querySelectorAll<HTMLElement>(".bd-edit").forEach((e) => (e.style.display = canEdit() ? "" : "none"));
    if (!pid()) { status("Open a project first."); return; }
    status("Loading…");
    const [cr, br] = await Promise.all([fetch(`/api/projects/${pid()}/schedules/categories`, { headers: getAuthHeaders() }),
      fetch(`/api/projects/${pid()}/boards`, { headers: getAuthHeaders() })]);
    if (!cr.ok || !br.ok) { const bad = !cr.ok ? cr : br; status(esc((await isOldServer(bad)) ? OLD_SERVER_MSG : await apiErrorMessage(bad, "Could not load"))); return; }
    const cats = (hook.categories = await cr.json());
    const b = await br.json();
    hook.saved = b.boards; hook.templates = b.templates;
    $("bd-new-cat").innerHTML = cats.map((c: any) => `<option value="${esc(c.key)}">${esc(c.label)} (${nf(c.count)})</option>`).join("");
    const cur = ($("bd-saved") as HTMLSelectElement).value;
    $("bd-saved").innerHTML = '<option value="">New board</option>' + b.boards.map((x: any) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("");
    if (boardId) ($("bd-saved") as HTMLSelectElement).value = boardId; else ($("bd-saved") as HTMLSelectElement).value = cur && b.boards.some((x: any) => x.id === cur) ? cur : "";
    $("bd-template").innerHTML = '<option value="">Templates…</option>' + b.templates.map((x: any) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("");
    if (cats.some((c: any) => c.key === "rvt:Doors")) ($("bd-new-cat") as HTMLSelectElement).value = "rvt:Doors";
    await newCatChanged();
    status("");
    hook.loaded = true;
    if (!cards.length && !b.boards.length) status("Start with three picks: a category, a parameter, a chart type. Then click any bar to select those elements in 3D.");
    renderFilters();
    renderAll();
  }

  async function newCatChanged() {
    const cat = ($("bd-new-cat") as HTMLSelectElement).value;
    const fs = await fieldsOf(cat);
    const groupable = fs.filter((f: any) => !["b:count", "q:area", "q:volume", "q:length", "b:guid"].includes(f.id));
    const pref = ["b:family_type", "b:level", "b:type"];
    groupable.sort((a: any, b: any) => (pref.indexOf(a.id) + 1 || 99) - (pref.indexOf(b.id) + 1 || 99));
    $("bd-new-field").innerHTML = groupable.map((f: any) => `<option value="${esc(f.id)}">${esc(f.label)}${f.group && f.group !== "Built-in" ? ` (${esc(f.group)})` : ""}</option>`).join("");
    $("bd-new-measure").innerHTML = '<option value="b:count">Count</option>' + fs.filter((f: any) => f.numeric && f.id !== "b:count")
      .map((f: any) => `<option value="${esc(f.id)}">Sum of ${esc(f.label)}${f.group && f.group !== "Built-in" ? ` (${esc(f.group)})` : ""}</option>`).join("");
    $("bd-cond-field").innerHTML = groupable.map((f: any) => `<option value="${esc(f.id)}">${esc(f.label)}</option>`).join("");
    kindChanged();
  }
  function kindChanged() {
    const k = ($("bd-new-kind") as HTMLSelectElement).value;
    $("bd-new-field").parentElement!.style.display = ["bar", "donut", "missing"].includes(k) ? "" : "none";
    $("bd-new-cond").style.display = k === "ratio" || k === "rule" ? "" : "none";
    $("bd-measure-l").style.display = k === "rule" || k === "missing" ? "none" : "";
  }

  async function suggest(input: HTMLInputElement, list: HTMLElement, category: string, field: string) {
    if (!category || !field) return;
    const r = await fetch(`/api/projects/${pid()}/boards/values?${new URLSearchParams({ category, field, q: input.value })}`, { headers: getAuthHeaders() });
    if (r.ok) list.innerHTML = (await r.json()).map((v: any) => `<option value="${esc(v.value === "(no value)" ? "" : v.value)}">${nf(v.count)}</option>`).join("");
  }

  function addCard() {
    const kind = ($("bd-new-kind") as HTMLSelectElement).value;
    const c: Card = { id: uid(), kind, category: ($("bd-new-cat") as HTMLSelectElement).value, measure: ($("bd-new-measure") as HTMLSelectElement).value };
    if (kind === "bar" || kind === "donut") c.group_by = ($("bd-new-field") as HTMLSelectElement).value;
    const cond = { field: ($("bd-cond-field") as HTMLSelectElement).value, op: ($("bd-cond-op") as HTMLSelectElement).value, value: ($("bd-cond-value") as HTMLInputElement).value };
    if (kind === "ratio") c.condition = cond;
    if (kind === "rule") { c.rules = [cond]; c.measure = "b:count"; }
    if (kind === "missing") { c.field = ($("bd-new-field") as HTMLSelectElement).value; c.measure = "b:count"; }
    cards.push(c);
    renderAll();
  }

  // ---------------------------------------------------------------- board filters
  function renderFilters() {
    const el = $("bd-filters");
    const usedCats = [...new Set(cards.map((c) => c.category))];
    el.innerHTML = `<span class="bd-quiet">Board filters:</span>` + filters.map((f, i) => `<span class="bd-chip ${f.enabled ? "" : "bd-off"}" data-i="${i}">
        <input type="checkbox" class="bd-f-on" data-i="${i}" ${f.enabled ? "checked" : ""} title="Switch this filter on/off">
        ${esc(fieldLabel(f.category || "", f.field))} ${esc(OPS.find((o) => o[0] === f.op)?.[1] || f.op)} ${esc(f.value)}
        <button class="bd-f-x" data-i="${i}" title="Remove">×</button></span>`).join("") +
      (filters.length < 3 ? ` <select id="bd-f-field" class="app-select" title="Filter field">${usedCats.length ? "" : "<option value=''>(add a chart first)</option>"}
        ${["b:level", "b:building", "b:family_type", "b:type"].map((id) => `<option value="${id}">${esc(fieldLabel(usedCats[0] || "", id) || id)}</option>`).join("")}
        ${usedCats.flatMap((cat) => (fieldsCache[cat] || []).filter((f: any) => f.id.startsWith("p:")).map((f: any) => `<option value="${esc(f.id)}" data-cat="${esc(cat)}">${esc(f.label)} (${esc(catLabel(cat))})</option>`)).join("")}</select>
        <select id="bd-f-op" class="app-select">${OPS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>
        <input id="bd-f-value" class="app-input" list="bd-f-values" placeholder="value" style="width:150px"><datalist id="bd-f-values"></datalist>
        <button class="app-btn app-btn-sm" id="bd-f-add">+ Filter</button>` : "");
    el.querySelectorAll<HTMLInputElement>(".bd-f-on").forEach((cb) => (cb.onchange = () => { filters[+cb.dataset.i!].enabled = cb.checked; renderFilters(); renderAll(); }));
    el.querySelectorAll<HTMLElement>(".bd-f-x").forEach((b) => (b.onclick = () => { filters.splice(+b.dataset.i!, 1); renderFilters(); renderAll(); }));
    const fv = el.querySelector<HTMLInputElement>("#bd-f-value");
    if (fv) {
      const ff = el.querySelector<HTMLSelectElement>("#bd-f-field")!;
      const catFor = () => (ff.selectedOptions[0]?.dataset.cat) || usedCats[0] || "";
      fv.onfocus = fv.oninput = () => suggest(fv, $("bd-f-values"), catFor(), ff.value);
      el.querySelector<HTMLElement>("#bd-f-add")!.onclick = () => {
        if (!ff.value) return;
        filters.push({ field: ff.value, op: (el.querySelector("#bd-f-op") as HTMLSelectElement).value, value: fv.value, enabled: true, category: catFor() });
        renderFilters();
        renderAll();
      };
    }
    hook.filters = filters;
  }

  // ---------------------------------------------------------------- cards
  const colourOf = (c: Card, v: string, i: number) => c.colors?.[v] || PALETTE[i % PALETTE.length];

  function renderAll() {
    hook.cards = cards;
    if (cards.length === 0) {
      const hasCats = (($("bd-new-cat") as HTMLSelectElement | null)?.options?.length || 0) > 0;
      const hostedDemoBtn = (window as any).__mtOnboarding?.getState?.().hosted
        ? `<button type="button" class="app-btn app-btn-sm" id="bd-empty-demo">Open the demo project</button>`
        : "";
      $("bd-grid").innerHTML = `<div class="empty-state-card" id="boards-empty-state" style="grid-column: 1 / -1;">
        <div class="empty-title">No charts on this board yet</div>
        <div>Boards group live 3D-linked charts and model checks for your project. ${hasCats ? "Add a chart above to inspect quantities and parameters." : "Upload an IFC model first to chart elements."}</div>
        <div class="empty-state-actions">
          ${hasCats
            ? `<button type="button" class="app-btn app-btn-sm app-btn-primary" id="bd-empty-add">+ Add chart</button>`
            : `<button type="button" class="app-btn app-btn-sm app-btn-primary" id="bd-empty-upload">Upload an IFC model</button>`}
          ${hostedDemoBtn}
        </div>
      </div>`;
      $("bd-empty-add")?.addEventListener("click", () => $("bd-add-btn")?.click());
      $("bd-empty-upload")?.addEventListener("click", () => { panel.style.display = "none"; document.getElementById("upload-ifc-btn")?.click(); });
      $("bd-empty-demo")?.addEventListener("click", async () => { panel.style.display = "none"; await (window as any).__mtOnboarding?.openDemoProject?.(true); });
      renderFilters();
      return;
    }
    $("bd-grid").innerHTML = cards.map((c) => `<div class="bd-card" id="bd-c-${c.id}">
        <h5><span title="${esc(catLabel(c.category))}">${esc(c.title || cardTitle(c))}</span>
          ${c.group_by ? `<button class="app-btn app-btn-sm bd-colour" data-c="${c.id}" title="Colour the 3D model by this chart">🎨</button>` : ""}
          <button class="app-btn app-btn-sm bd-x" data-c="${c.id}" title="Remove the chart">×</button></h5>
        <div class="bd-content bd-quiet">Loading…</div></div>`).join("");
    $("bd-grid").querySelectorAll<HTMLElement>(".bd-x").forEach((b) => (b.onclick = () => { cards = cards.filter((c) => c.id !== b.dataset.c); renderAll(); }));
    $("bd-grid").querySelectorAll<HTMLElement>(".bd-colour").forEach((b) => (b.onclick = () => colourModel(cards.find((c) => c.id === b.dataset.c)!)));
    cards.forEach((c) => loadCard(c));
    renderFilters();
  }

  function cardTitle(c: Card) {
    const m = c.measure && c.measure !== "b:count" ? `Sum of ${fieldLabel(c.category, c.measure)}` : "Count";
    if (c.kind === "total") return `${catLabel(c.category)} · ${m}`;
    const cond = (r: any) => `${fieldLabel(c.category, r?.field || "")} ${OPS.find((o) => o[0] === r?.op)?.[1] || ""} ${r?.value || ""}`.trim();
    if (c.kind === "rule") return `✔ ${catLabel(c.category)}: ${(c.rules || []).map(cond).join(" and ")}`;
    if (c.kind === "missing") return `⚠ ${catLabel(c.category)}: missing ${fieldLabel(c.category, c.field || "")}`;
    if (c.kind === "ratio") return `${catLabel(c.category)} · ${m} where ${fieldLabel(c.category, c.condition?.field || "")} ${OPS.find((o) => o[0] === c.condition?.op)?.[1] || ""} ${c.condition?.value || ""}`;
    return `${catLabel(c.category)} · ${m} by ${fieldLabel(c.category, c.group_by || "")}`;
  }

  async function loadCard(c: Card) {
    const box = document.querySelector<HTMLElement>(`#bd-c-${c.id} .bd-content`);
    if (!box) return;
    await fieldsOf(c.category);
    const r = await post(`/api/projects/${pid()}/boards/chart`, { card: c, filters: filters.filter((f) => f.enabled) });
    if (!r.ok) { box.textContent = (await isOldServer(r)) ? OLD_SERVER_MSG : await apiErrorMessage(r, "Could not build this chart"); return; }
    const d = (hook.data[c.id] = await r.json());
    box.classList.remove("bd-quiet");
    const h5 = document.querySelector<HTMLElement>(`#bd-c-${c.id} h5 span`);
    if (h5) h5.textContent = c.title || cardTitle(c);
    if (d.kind === "total") { box.innerHTML = `<div class="bd-big-num">${nf(d.total, 1)}</div><div class="bd-quiet">${esc(d.unit)} · ${nf(d.elements)} elements</div>`; return; }
    if (d.kind === "ratio") {
      box.innerHTML = `<div class="bd-big-num">${d.ratio === null ? "—" : nf(d.ratio * 100, 1) + " %"}</div>
        <div class="bd-quiet">${nf(d.part, 1)} of ${nf(d.total, 1)} ${esc(d.unit)} (${nf(d.part_elements)} of ${nf(d.elements)} elements)</div>`;
      return;
    }
    if (d.kind === "rule" || d.kind === "missing") { renderCheck(c, d, box); return; }
    if (!d.groups.length) { box.innerHTML = '<div class="bd-quiet">No elements match.</div>'; return; }
    const max = Math.max(...d.groups.map((g: any) => g.measure || 0), 1);
    const dig = c.measure && c.measure !== "b:count" ? 1 : 0;
    if (d.kind === "bar") {
      box.innerHTML = `<div class="bd-bars">${d.groups.map((g: any, i: number) => `<div class="bd-bar" data-v="${esc(g.value)}" title="${esc(g.value)}: ${nf(g.measure, 2)} (${nf(g.count)} elements). Click: select in 3D">
          <span class="lbl"><input type="color" value="${colourOf(c, g.value, i)}" data-v="${esc(g.value)}" title="Colour"> ${esc(g.value)}</span>
          <span class="trk"><span class="fill" style="display:block;width:${((g.measure || 0) / max) * 100}%;background:${colourOf(c, g.value, i)}"></span></span>
          <span class="num">${nf(g.measure, dig)}</span></div>`).join("")}</div><div class="bd-quiet">Total ${nf(d.total, dig)} ${esc(d.unit)}</div>`;
    } else {
      const tot = d.groups.reduce((a: number, g: any) => a + (g.measure || 0), 0) || 1;
      let a0 = -Math.PI / 2;
      const arcs = d.groups.map((g: any, i: number) => {
        const a1 = a0 + ((g.measure || 0) / tot) * Math.PI * 2;
        const big = a1 - a0 > Math.PI ? 1 : 0, R = 70, r0 = 42;
        const p = (r: number, a: number) => `${80 + r * Math.cos(a)},${80 + r * Math.sin(a)}`;
        const path = d.groups.length === 1 ? `M80,10 A70,70 0 1 1 79.99,10 L79.99,38 A42,42 0 1 0 80,38 Z`
          : `M${p(R, a0)} A${R},${R} 0 ${big} 1 ${p(R, a1)} L${p(r0, a1)} A${r0},${r0} 0 ${big} 0 ${p(r0, a0)} Z`;
        a0 = a1;
        return `<path d="${path}" fill="${colourOf(c, g.value, i)}" data-v="${esc(g.value)}"><title>${esc(g.value)}: ${nf(g.measure, 2)}</title></path>`;
      }).join("");
      box.innerHTML = `<div class="bd-donut"><svg width="160" height="160" viewBox="0 0 160 160">${arcs}
          <text x="80" y="78" text-anchor="middle" fill="#fff" font-size="15" font-weight="700">${nf(d.total, dig)}</text>
          <text x="80" y="95" text-anchor="middle" fill="#94a3b8" font-size="9">${esc(d.unit.slice(0, 18))}</text></svg>
        <div class="bd-leg">${d.groups.map((g: any, i: number) => `<div data-v="${esc(g.value)}"><input type="color" value="${colourOf(c, g.value, i)}" data-v="${esc(g.value)}">
          <span class="l" title="${esc(g.value)}">${esc(g.value)}</span><span>${nf(g.measure, dig)}</span></div>`).join("")}</div></div>`;
    }
    box.querySelectorAll<HTMLElement>("[data-v]:not(input)").forEach((el) => (el.onclick = (e) => {
      if ((e.target as HTMLElement).tagName === "INPUT") return;
      selectSlice(c, el.dataset.v!, el);
    }));
    box.querySelectorAll<HTMLInputElement>("input[type=color]").forEach((inp) => {
      inp.onclick = (e) => e.stopPropagation();
      inp.onchange = () => { c.colors = { ...(c.colors || {}), [inp.dataset.v!]: inp.value }; loadCard(c); };
    });
  }

  // ---------------------------------------------------------------- rule checks and missing values
  function renderCheck(c: Card, d: any, box: HTMLElement) {
    const rule = d.kind === "rule";
    const bad = rule ? d.fail : d.missing, good = d.total - bad;
    const pct = d.total ? (rule ? d.pass / d.total : 1 - d.missing / d.total) : 1;
    const R = 34, C = 2 * Math.PI * R, ok = pct * C;
    const list = rule ? d.fail_by_type : d.groups;
    const max = Math.max(1, ...list.map((g: any) => g.count));
    box.innerHTML = `<div class="bd-donut"><svg width="96" height="96" viewBox="0 0 96 96">
        <circle cx="48" cy="48" r="${R}" fill="none" stroke="#ef4444" stroke-width="12" class="bd-bad" style="cursor:pointer"><title>${bad} ${rule ? "failing" : "missing"}: click to select</title></circle>
        <circle cx="48" cy="48" r="${R}" fill="none" stroke="#22c55e" stroke-width="12" stroke-dasharray="${ok} ${C - ok}" transform="rotate(-90 48 48)"></circle>
        <text x="48" y="52" text-anchor="middle" fill="#fff" font-size="15" font-weight="700">${d.total ? nf(pct * 100, 0) : "—"}%</text></svg>
      <div style="flex:1"><div><b style="color:${bad ? "#f87171" : "#4ade80"}">${nf(bad)} ${rule ? "fail" : "missing"}</b> · ${nf(good)} ${rule ? "pass" : "have a value"} · ${nf(d.total)} checked</div>
        ${bad ? `<div style="margin-top:4px"><button class="app-btn app-btn-sm bd-sel-bad">◎ Select ${rule ? "failing" : "missing"}</button>
          <button class="app-btn app-btn-sm bd-only-bad">👁 Show only them</button></div>` : `<div class="bd-quiet" style="margin-top:4px">All elements pass.</div>`}</div></div>
      ${list.length ? `<div class="bd-quiet" style="margin:4px 0 2px">${rule ? "Failing" : "Missing"} by type (click to select):</div><div class="bd-bars" style="max-height:110px">${list.map((g: any) =>
        `<div class="bd-bar" data-t="${esc(g.value)}" title="${esc(g.value)}: ${g.count} of ${g.of}"><span class="lbl">${esc(g.value)}</span>
         <span class="trk"><span class="fill" style="display:block;width:${(g.count / max) * 100}%;background:#ef4444"></span></span><span class="num">${nf(g.count)}/${nf(g.of)}</span></div>`).join("")}</div>` : ""}`;
    box.querySelector<HTMLElement>(".bd-sel-bad")?.addEventListener("click", () => selectCheck(c, null, "highlight"));
    box.querySelector<HTMLElement>(".bd-bad")?.addEventListener("click", () => selectCheck(c, null, "highlight"));
    box.querySelector<HTMLElement>(".bd-only-bad")?.addEventListener("click", () => selectCheck(c, null, "only"));
    box.querySelectorAll<HTMLElement>("[data-t]").forEach((el) => (el.onclick = () => {
      document.querySelectorAll(".bd-sel").forEach((x) => x.classList.remove("bd-sel"));
      el.classList.add("bd-sel");
      selectCheck(c, el.dataset.t!, "highlight");
    }));
  }

  async function selectCheck(c: Card, typeValue: string | null, mode: "highlight" | "only") {
    const body: any = { card: c, filters: filters.filter((f) => f.enabled) };
    if (typeValue !== null) body.type_value = typeValue;
    const r = await post(`/api/projects/${pid()}/boards/elements`, body);
    if (!r.ok) { status(esc(await apiErrorMessage(r, "Could not find the elements"))); return; }
    const models = (await r.json()).groups.selected || {};
    const items = Object.entries(models).flatMap(([m, gs]: any) => gs.map((g: string) => ({ model_id: Number(m), global_id: g })));
    const v = getViewer();
    const n = mode === "only" ? await v.showOnlyItems(items) : await v.highlightItems(items);
    hook.selected = { card: c.id, value: typeValue ?? "fail", shown: n, items: items.length, mode };
    status(`${nf(n)} element${n === 1 ? "" : "s"} to fix ${mode === "only" ? "shown alone" : "selected"} in 3D${typeValue ? ` (${esc(typeValue)})` : ""}.`);
  }

  async function modelCheck() {
    const have = new Set((hook.categories || []).map((x: any) => x.key));
    let added = 0;
    for (const [cat, names] of CHECKS) {
      if (!have.has(cat)) continue;
      const fs = await fieldsOf(cat);
      for (const nm of names) {
        const f = fs.find((x: any) => x.label === nm && (x.id.startsWith("p:") || x.id === "b:name"));
        if (f && !cards.some((c) => c.kind === "missing" && c.category === cat && c.field === f.id)) {
          cards.push({ id: uid(), kind: "missing", category: cat, field: f.id, measure: "b:count" });
          added++;
        }
      }
    }
    renderAll();
    status(added ? `Added ${added} missing-value check${added === 1 ? "" : "s"}. Click red bars to select the elements to fix.` :
      "None of the usual parameters (Fire Rating, Mark, Department, …) were found: add a “Missing values” or “Rule check” chart yourself.");
  }

  async function exportXlsx() {
    if (!cards.length) { status("Add a chart first."); return; }
    const name = ($("bd-name") as HTMLInputElement).value || "Board";
    status("Building the Excel file…");
    const r = await post(`/api/projects/${pid()}/boards/export.xlsx`, { name, cards, filters: filters.filter((f) => f.enabled) });
    if (!r.ok) { status(esc((await isOldServer(r)) ? OLD_SERVER_MSG : await apiErrorMessage(r, "Export failed"))); return; }
    const fn = /filename="([^"]+)"/.exec(r.headers.get("content-disposition") || "")?.[1] || "board.xlsx";
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = fn;
    document.body.appendChild(a); a.click(); a.remove();
    hook.downloaded = fn;
    status(`Downloaded ${esc(fn)}.`);
  }

  async function selectSlice(c: Card, value: string, el: HTMLElement) {
    if (value.startsWith("Other (")) { status("“Other” groups the smallest values: add a board filter to see them."); return; }
    document.querySelectorAll(".bd-sel").forEach((x) => x.classList.remove("bd-sel"));
    el.classList.add("bd-sel");
    const r = await post(`/api/projects/${pid()}/boards/elements`, { card: c, filters: filters.filter((f) => f.enabled), values: [value] });
    if (!r.ok) { status(esc(await apiErrorMessage(r, "Could not find the elements"))); return; }
    const models = (await r.json()).groups[value] || {};
    const items = Object.entries(models).flatMap(([m, gs]: any) => gs.map((g: string) => ({ model_id: Number(m), global_id: g })));
    const n = await getViewer().highlightItems(items);
    hook.selected = { card: c.id, value, shown: n, items: items.length };
    status(`<b>${esc(value)}</b>: ${nf(n)} element${n === 1 ? "" : "s"} selected in 3D${n < items.length ? ` (${nf(items.length - n)} in models not loaded)` : ""}.`);
  }

  async function colourModel(c: Card) {
    const d = hook.data[c.id];
    if (!d?.groups) return;
    status("Colouring the model…");
    const vals = d.groups.filter((g: any) => !g.other).map((g: any) => g.value);
    const r = await post(`/api/projects/${pid()}/boards/elements`, { card: c, filters: filters.filter((f) => f.enabled), values: vals });
    if (!r.ok) { status(esc(await apiErrorMessage(r, "Could not colour the model"))); return; }
    const g = (await r.json()).groups;
    const groups = d.groups.filter((x: any) => !x.other).map((x: any, i: number) => ({ color: colourOf(c, x.value, i), models: g[x.value] || {}, label: x.value, count: x.count }));
    const n = await getViewer().applyBoqGroups(groups, "colour");
    hook.coloured = { card: c.id, groups: groups.length, shown: n };
    legend(c, groups);
    status(`Model coloured by “${esc(cardTitle(c))}”: ${nf(n)} elements; the rest is a faint ghost.`);
  }

  function legend(c: Card, groups: any[]) {
    const ov = document.getElementById("legend-overlay"), title = document.getElementById("legend-title"), items = document.getElementById("legend-items");
    if (!ov || !title || !items) return;
    title.textContent = cardTitle(c);
    items.innerHTML = groups.map((g) => `<div class="legend-item bd-legend-row"><span class="legend-swatch" style="display:inline-block;width:12px;height:12px;border-radius:2px;background:${g.color}"></span>
      <span class="legend-label" style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(g.label)}</span><span class="legend-count" style="font-size:11px;color:#94a3b8;font-weight:600">${nf(g.count)}</span></div>`).join("");
    ov.style.display = "block";
    ov.style.zIndex = "61";
    placeLegend();
  }

  // keep the 3D legend above the docked board, and back in its place when the board is closed or minimised
  function placeLegend() {
    const ov = document.getElementById("legend-overlay");
    if (!ov) return;
    const open = panel.style.display !== "none";
    ov.style.bottom = open ? `${panel.offsetHeight + 12}px` : "";
    ov.style.position = open ? "fixed" : "";
    ov.style.right = open ? "380px" : "";
  }

  async function reset3d() {
    await getViewer()?.clearBoqGroups?.();
    await getViewer()?.unhideAll?.();
    document.querySelectorAll(".bd-sel").forEach((x) => x.classList.remove("bd-sel"));
    const ov = document.getElementById("legend-overlay");
    if (ov && document.querySelector(".bd-legend-row")) ov.style.display = "none";
    hook.coloured = null; hook.selected = null;
    status("3D view back to normal.");
  }

  function load(b: any) {
    cards = (b.cards || []).map((c: Card) => ({ ...c, id: c.id || uid() }));
    filters = (b.filters || []).map((f: Filter) => ({ ...f }));
    ($("bd-name") as HTMLInputElement).value = b.name || "New board";
    renderAll();
  }

  async function save(asTemplate: boolean) {
    const name = ($("bd-name") as HTMLInputElement).value.trim();
    const body: any = { name, cards: cards.map(({ id, ...c }) => ({ id, ...c })), filters };
    if (!asTemplate && boardId) body.id = boardId;
    const r = await post(`/api/projects/${pid()}/boards${asTemplate ? "/templates" : ""}`, body);
    if (!r.ok) { status(esc(await apiErrorMessage(r, "Could not save"))); return; }
    const saved = await r.json();
    if (!asTemplate) boardId = saved.id;
    await open();
    status(asTemplate ? `Saved “${esc(name)}” as a template for every project of the firm.` : `Saved “${esc(name)}” for this project.`);
  }

  btn.onclick = () => open();
  $("bd-close").onclick = () => { panel.style.display = "none"; placeLegend(); };
  $("bd-min").onclick = () => { panel.classList.toggle("bd-min"); placeLegend(); };
  $("bd-size").onclick = () => { panel.classList.remove("bd-min"); panel.classList.toggle("bd-big"); placeLegend(); };
  $("bd-new-cat").addEventListener("change", () => newCatChanged());
  $("bd-new-kind").addEventListener("change", () => kindChanged());
  const cv = $("bd-cond-value") as HTMLInputElement;
  cv.onfocus = cv.oninput = () => suggest(cv, $("bd-cond-values"), ($("bd-new-cat") as HTMLSelectElement).value, ($("bd-cond-field") as HTMLSelectElement).value);
  $("bd-add-btn").onclick = () => addCard();
  $("bd-check").onclick = () => modelCheck();
  $("bd-xlsx").onclick = () => exportXlsx();
  $("bd-reset3d").onclick = () => reset3d();
  $("bd-save").onclick = () => save(false);
  $("bd-save-tpl").onclick = () => save(true);
  $("bd-saved").addEventListener("change", () => {
    const id = ($("bd-saved") as HTMLSelectElement).value;
    const b = (hook.saved || []).find((x: any) => x.id === id);
    boardId = b ? b.id : null;
    if (b) load(b); else load({ name: "New board", cards: [], filters: [] });
  });
  $("bd-template").addEventListener("change", () => {
    const t = (hook.templates || []).find((x: any) => x.id === ($("bd-template") as HTMLSelectElement).value);
    if (t) { boardId = null; ($("bd-saved") as HTMLSelectElement).value = ""; load({ ...t, name: `${t.name} (${new Date().toISOString().slice(0, 10)})` }); status(`Started from the template “${esc(t.name)}”: save it to keep it in this project.`); }
    ($("bd-template") as HTMLSelectElement).value = "";
  });
  $("bd-del").onclick = async () => {
    if (!boardId) { status("This board is not saved yet."); return; }
    const r = await fetch(`/api/projects/${pid()}/boards/${boardId}`, { method: "DELETE", headers: getAuthHeaders() });
    if (!r.ok) { status(esc(await apiErrorMessage(r, "Could not delete"))); return; }
    boardId = null;
    load({ name: "New board", cards: [], filters: [] });
    await open();
    status("Deleted.");
  };
  hook.open = open;
  hook.addCard = (c: Partial<Card>) => { cards.push({ id: uid(), kind: "bar", category: "", ...c } as Card); renderAll(); };
  hook.reset3d = reset3d;
}

/**
 * Concepts (Project ▾ → 📐 Concepts): design options handed over from REA Spacio as Concept Packages.
 * Import (editors), versions with verification status, figures, unit mix, checks, the What-if decisions that shaped
 * the option, comparison between versions, the massing and landscape in 3D, and "Add homes to the unit register".
 * Finance and the package file are for editors and admins only (the server enforces it).
 */
import * as THREE from "three";
import { apiErrorMessage, getAuthHeaders, getProjectIssues } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const num = (v: any, d = 0) => (typeof v === "number" && isFinite(v) ? v.toLocaleString("en-GB", { maximumFractionDigits: d }) : "—");

/** REA Spacio's own escape and landscape performance figures, as exported in the package (engine 2), with their method. */
export function screeningBlock(o: any, engine: string): string {
  const E = o?.escape, LP = o?.landscape?.performance;
  if (!E && !LP) return `<div class="cc-quiet" id="cc-screening">Escape and landscape performance: not in this package (made by ${esc(engine || "an older engine")}). Export the concept again from ArchiTwin Concept.</div>`;
  const mark = (ok: any) => (ok === true ? '<span class="cc-good">✓</span>' : ok === false ? '<span class="cc-bad">✗</span>' : "");
  const lim = E?.limits || {};
  const rows = (E?.buildings || []).map((b: any) => `<tr><td>${esc(b.tag)} ${esc(b.name)}</td>
    <td class="num">${num(b.travel_m, 1)} m ${mark(b.travel_ok)}</td><td class="num">${num(b.dead_end_m, 1)} m ${mark(b.dead_end_ok)}</td>
    <td class="num">${b.stairs_apart_m != null ? `${num(b.stairs_apart_m, 1)} / ${num(b.stairs_apart_needed_m, 1)} m ${mark(b.stairs_apart_ok)}` : "one stair"}</td>
    <td class="num">${b.homes_off_corridor ? `<span class="cc-bad">${num(b.homes_off_corridor)}</span>` : "0"}</td></tr>`).join("");
  const g = LP?.green_space_factor || {}, n = LP?.native_trees || {}, ir = LP?.irrigation || {}, pd = LP?.pedestrian;
  return `<div id="cc-screening"><h4>Concept screening by ArchiTwin Concept <span class="cc-quiet">(as exported; not re-checked here)</span></h4>
    ${E ? `<table><thead><tr><th>Building</th><th>Walk to a stair (≤ ${num(lim.max_travel_m)} m)</th><th>Dead end (≤ ${num(lim.max_dead_end_m, 1)} m)</th><th>Stairs apart / needed</th><th>Homes without a corridor door</th></tr></thead><tbody>${rows}</tbody></table>
    <div class="cc-quiet">${esc(E.method)}</div>` : ""}
    ${LP ? `<div class="cc-tiles" style="margin-top:6px">
      <div class="cc-tile" title="${esc(g.method)}"><b>${num(g.value, 2)}</b>Green Space Factor (precedent ${num(g.precedent, 2)}, Bo01 Malmö)</div>
      <div class="cc-tile" title="${esc(n.method)}"><b>${n.pct != null ? num(n.pct, 0) + "%" : "—"}</b>native trees${n.pct == null ? ` · ${esc(n.reason || "")}` : ""}</div>
      <div class="cc-tile" title="${esc(ir.method)}"><b>${ir.complete ? num(ir.m3_per_day, 1) : "—"}</b>m³/day irrigation${ir.complete ? (ir.uses_default_rates ? " · default rates" : "") : ` · missing: ${esc((ir.missing || []).join(", ") || "species for some trees")}`}</div>
      <div class="cc-tile" title="${esc(pd?.method || "")}"><b>${pd ? num(pd.shaded_pct, 0) + "%" : "—"}</b>${pd ? "of the pavement shaded" : "no pavement designed"}</div>
    </div>` : ""}${structureAccessBlock(o)}</div>`;
}

/** Engine 3: the indicative column grid, the accessible-route screen and the cost-plan quantities (as exported). */
export function structureAccessBlock(o: any): string {
  const St = o?.structure, A = o?.accessibility, CP = o?.cost_plan;
  if (!St && !A && !CP) return `<div class="cc-quiet" id="cc-structure">Structure, accessibility and cost-plan quantities: not in this package (ArchiTwin Concept engine 3 adds them). Export the concept again.</div>`;
  const mark = (ok: any) => (ok === true ? '<span class="cc-good">✓</span>' : ok === false ? '<span class="cc-bad">✗</span>' : "");
  const st = (St?.buildings || []).map((b: any) => `<tr><td>${esc(b.name)}</td><td class="num">${b.bays.join(" × ")} bays · ${b.spans_m.map((v: number) => num(v, 1)).join(" × ")} m ${mark(b.largest_span_m <= b.span_limit_m && !b.irregular_plate ? true : b.irregular_plate ? null : false)}</td>
    <td class="num">${b.columns_in_homes ? `<span class="cc-bad">${num(b.columns_in_homes)}</span>` : "0"}</td><td class="num">${b.cores ? `${b.cores - b.cores_off_grid}/${b.cores}` : "—"}</td>
    <td>${b.transfer ? `${b.transfer.not_landing ? `<span class="cc-bad">${num(b.transfer.not_landing)}/${num(b.transfer.columns_over)} miss ${esc(b.transfer.below)}</span>` : `lands on ${esc(b.transfer.below)} ✓`}` : "—"}</td></tr>`).join("");
  const routes = A?.routes || [], bad = routes.filter((r: any) => !r.passed), lifts = A?.lifts || [];
  return `<div id="cc-structure" style="margin-top:8px">
    ${St ? `<table><thead><tr><th>Building</th><th>Indicative grid (limit ${num(St.buildings?.[0]?.span_limit_m, 1)} m)</th><th>Columns in homes</th><th>Cores on grid</th><th>Transfer</th></tr></thead><tbody>${st}</tbody></table>
      <div class="cc-quiet">${esc(St.method)} ${esc(St.source)}</div>` : ""}
    ${A ? `<div style="margin-top:6px">Accessible routes: ${routes.length ? (bad.length ? `<span class="cc-bad">${bad.length} of ${routes.length} blocked</span> (${esc([...new Set(bad.flatMap((r: any) => r.issues))].join("; "))})` : `<span class="cc-good">${routes.length} clear</span>`) : "no accessible bays in surface parking"}
      · Lifts: ${lifts.length ? lifts.map((l: any) => `${esc(l.building)} ${num(l.lifts)} ${mark(l.ok)}`).join(", ") : "—"}</div><div class="cc-quiet">${esc(A.method)}</div>` : ""}
    ${CP ? `<div style="margin-top:6px">Cost-plan quantities (RICS NRM1 order): ${(CP.elements || []).map((e: any) => `${esc(e.element.replace(/^[0-9.–]+ /, ""))} ${num(e.quantity, 0)} ${esc(e.unit.split(" ")[0])}`).join(" · ")}</div>` : ""}
  </div>`;
}
const sgn = (v: any, d = 0) => (typeof v === "number" && isFinite(v) ? (v > 0 ? "+" : v < 0 ? "−" : "±") + num(Math.abs(v), d) : "—");
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const USE_COLORS: Record<string, number> = { residential: 0xe8b86b, office: 0x6ba8e8, retail: 0xd9779b, hotel: 0xa98be0, parking: 0x9aa3b2 };
const ZONE_COLORS: Record<string, number> = { lawn: 0x9fcf7f, planting: 0x5f9e57, paving: 0xddd6c6, road: 0xb7bcc4, water: 0x7fbde6, play: 0xf1c46a, pool: 0xc9e6f3, gravel: 0xe3cfa3, wadi: 0xc9b08a };
const UNIT_LABELS: Record<string, string> = { studio: "Studio", b1: "1 Bed", b2: "2 Bed", b3: "3 Bed", b4: "4 Bed" };
const LABELS: Record<string, string> = { gfa: "GFA (m²)", gia: "GIA (m²)", nia: "NIA (m²)", units: "Homes", storeys: "Storeys", height: "Height (m)", far: "FAR",
  coverage: "Coverage (%)", efficiency_pct: "Efficiency (%)", required: "Parking required", provided: "Parking provided", basements: "Basement levels",
  construction: "Construction (AED)", total_cost: "Total cost (AED)", revenue: "Sales value (AED)", profit: "Profit (AED)", margin_pct: "Margin (%)", landscape_cost: "Landscape (AED)" };

export function setupConcepts(getViewer: () => any, getProjectId: () => number | null, canEdit: () => boolean) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-concepts-btn")) return;
  const btn = document.createElement("button");
  btn.id = "toggle-concepts-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Concepts from ArchiTwin Concept: versions, figures, comparison and 3D massing";
  btn.textContent = "💡 Concepts";
  menu.appendChild(btn);

  const modal = document.createElement("div");
  modal.id = "concepts-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 1000px; width: 96vw; max-height: 90vh; display: flex; flex-direction: column;">
      <div class="modal-header"><span style="font-weight:600;font-size:15px;color:#fff">📐 Concepts from ArchiTwin Concept</span>
        <button id="close-concepts-btn" class="modal-close-btn" aria-label="Close">×</button></div>
      <div class="modal-body cc-body">
        <div class="cc-row" id="cc-import-row">
          <button class="app-btn app-btn-sm app-btn-primary cc-edit-only" id="cc-pull-live-btn" title="1-click pull of the latest active option from local or cloud ArchiTwin Concept onto the 3D site">⚡ Pull Live from Concept</button>
          <button class="app-btn app-btn-sm cc-edit-only" id="cc-seed-studio-btn" title="Send surrounding ArchiTwin Hub 3D BIM building footprints and heights into ArchiTwin Concept as context obstacles">🧬 Send 3D Context to Concept</button>
          <button class="app-btn app-btn-sm" id="cc-export-context-btn" title="Download surrounding 3D BIM context as an offline JSON file for direct import into ArchiTwin Concept">💾 Export Context (Offline)</button>
          <label class="app-btn app-btn-sm cc-edit-only" style="cursor:pointer">Import concept package…
            <input id="cc-file" type="file" accept=".json,application/json" style="display:none"></label>
          <span class="cc-quiet cc-edit-only">1-click Live Sync, drag-drop or upload .concept.json</span>
          <span id="cc-status" class="cc-quiet"></span>
          <button class="app-btn app-btn-sm" id="cc-open-studio-btn" style="margin-left:auto" title="Open ArchiTwin Concept Studio">↗ ArchiTwin Concept</button>
          <button class="app-btn app-btn-sm" id="cc-decide-btn" title="Compare two or three versions side by side and record which one was approved">⚖ Decision Room</button>
          <button class="app-btn app-btn-sm" id="cc-drift-btn" title="Check the live models against the approved concept">📏 Drift</button>
          <button class="app-btn app-btn-sm" id="cc-authority-dossier-btn" title="PDF of the figures held here (unit register, concept totals). Not a submission document; no compliance is checked.">📑 Concept summary (PDF)</button>
          <button class="app-btn app-btn-sm" id="cc-4d-sim-btn" title="Construction phasing comes from the imported programme: opens 4D Progress">🏗️ 4D Phasing</button>
        </div>
        <div id="cc-list"></div>
        <div id="cc-detail"></div>
      </div>
    </div>`;
  document.body.appendChild(modal);
  const style = document.createElement("style");
  style.textContent = `
    .cc-body { overflow-y: auto; font-size: 12px; color: #e2e8f0; display: flex; flex-direction: column; gap: 12px; }
    .cc-body h4 { margin: 0 0 6px; font-size: 13px; }
    .cc-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .cc-quiet { color: #94a3b8; font-size: 11px; } .cc-warn { color: #fbbf24; } .cc-bad { color: #f87171; } .cc-good { color: #4ade80; }
    .cc-body table { width: 100%; border-collapse: collapse; }
    .cc-body th, .cc-body td { text-align: left; padding: 4px 6px; border-bottom: 1px solid #1e293b; }
    .cc-body td.num, .cc-body th.num { text-align: right; font-variant-numeric: tabular-nums; }
    .cc-body tr.cc-pick { cursor: pointer; } .cc-body tr.cc-pick:hover { background: #172033; } .cc-body tr.cc-on { background: #1e3a5f; }
    .cc-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 6px; }
    .cc-tile { border: 1px solid #1e293b; border-radius: 6px; padding: 6px 8px; } .cc-tile b { display: block; font-size: 16px; color: #fff; }
    .cc-cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; }`;
  document.head.appendChild(style);

  const hook: any = ((window as any).__mtConcepts = { versions: [], detail: null, compare: null, shown: null, site: null, loaded: false });
  const status = (t: string) => ($("cc-status").textContent = t);

  const badge = (v: any) => verdict(v) + (v.on_site ? ' <span class="cc-quiet">· on site</span>' : "");
  const verdict = (v: any) => v.verified === true ? `<span class="cc-good" title="${esc(v.verify_note)}">✓ verified</span>`
    : v.verified === false ? `<span class="cc-bad" title="${esc(v.verify_note)}">✗ does not verify</span>`
    : `<span class="cc-warn" title="${esc(v.verify_note)}">– not verified here</span>`;

  async function loadList() {
    const pid = getProjectId();
    if (!pid) return;
    document.querySelectorAll<HTMLElement>("#cc-import-row .cc-edit-only").forEach((el) => (el.style.display = canEdit() ? "" : "none"));
    const r = await fetch(`/api/projects/${pid}/concepts`, { headers: getAuthHeaders() });
    hook.versions = r.ok ? await r.json() : [];
    $("cc-list").innerHTML = hook.versions.length ? `<table><thead><tr><th>Version</th><th>Option</th><th>From</th><th>Exported by</th><th>Imported</th>
      <th>Status</th><th class="num">Homes</th><th class="num">GFA m²</th></tr></thead><tbody>${hook.versions.map((v: any) => `
      <tr class="cc-pick ${hook.detail?.id === v.id ? "cc-on" : ""}" data-v="${v.id}"><td>v${v.version_no}</td><td>${esc(v.option_name)}</td><td>${esc(v.source_project)}</td>
      <td>${esc(v.created_by)}</td><td>${esc(String(v.imported_at).slice(0, 16).replace("T", " "))}</td><td>${badge(v)}</td>
      <td class="num">${num(v.totals.units)}</td><td class="num">${num(v.totals.gfa)}</td></tr>`).join("")}</tbody></table>`
      : `<div class="cc-quiet">No concepts yet.${canEdit() ? " Import a package exported from ArchiTwin Concept." : ""}</div>`;
    document.querySelectorAll<HTMLElement>("#cc-list [data-v]").forEach((tr) => (tr.onclick = () => openDetail(Number(tr.dataset.v))));
    hook.loaded = true;
  }

  async function openDetail(id: number) {
    const pid = getProjectId();
    const r = await fetch(`/api/projects/${pid}/concepts/${id}`, { headers: getAuthHeaders() });
    if (!r.ok) { $("cc-detail").textContent = await apiErrorMessage(r, "Could not open this version"); return; }
    const d = (hook.detail = await r.json());
    hook.compare = null;
    const t = d.totals, o = d.outputs, pk = o.parking || {}, L = o.landscape;
    const older = hook.versions.filter((v: any) => v.id !== d.id);
    const mix = Object.entries(t.mix || {}).map(([k, n]) => `<tr><td>${esc(UNIT_LABELS[k] || k)}</td><td class="num">${num(n)}</td></tr>`).join("");
    const inv = (d.validation?.invariants || []).map((i: any) => `<div class="${i.ok ? "cc-good" : "cc-bad"}">${i.ok ? "✓" : "✗"} ${esc(i.note)}</div>`).join("");
    const warns = (d.validation?.warnings || []).map((w: string) => `<div class="cc-warn">${esc(w)}</div>`).join("");
    const decisions = (d.decisions || []).map((x: any) => `<li>${esc(x.summary)}</li>`).join("");
    const f = d.finance;
    $("cc-detail").innerHTML = `
      <div class="cc-row"><h4 style="margin:0">v${d.version_no} · ${esc(d.option_name)}</h4> ${badge(d)}
        <button class="app-btn app-btn-sm" id="cc-3d">${hook.shown === d.id ? "Hide 3D" : "Show in 3D"}</button>
        ${canEdit() ? `<button class="app-btn app-btn-sm" id="cc-site" ${d.verified === false ? "disabled" : ""}>${d.on_site ? "Take off the site" : "Show on site for everyone"}</button>` : ""}
        ${d.on_site || hook.shown === d.id ? `<button class="app-btn app-btn-sm" id="cc-walk">🌳 Walk the gardens</button>
        <button class="app-btn app-btn-sm" id="cc-microclimate-btn" title="Colour the landscape by surface type (water, planting, paving). No thermal or shade simulation is run.">🎨 Surface types</button>` : ""}
        ${canEdit() ? `<button class="app-btn app-btn-sm" id="cc-register" ${d.verified === false ? "disabled" : ""}>Add homes to unit register</button>
        <button class="app-btn app-btn-sm" id="cc-download">Download package</button>` : ""}
        ${older.length ? `<label class="cc-quiet">Compare with <select id="cc-compare-to" class="app-select"><option value="">—</option>${older.map((v: any) => `<option value="${v.id}">v${v.version_no} ${esc(v.option_name)}</option>`).join("")}</select></label>` : ""}</div>
      <div class="cc-quiet">${esc(d.verify_note)}</div>
      ${placementBlock(d)}
      <div class="cc-tiles">
        <div class="cc-tile"><b>${num(t.gfa)}</b>GFA m²</div><div class="cc-tile"><b>${num(t.nia)}</b>NIA m²</div>
        <div class="cc-tile"><b>${num(t.units)}</b>homes</div><div class="cc-tile"><b>${num(t.storeys)}</b>storeys · ${num(t.height, 1)} m</div>
        <div class="cc-tile"><b>${num(t.far, 2)}</b>FAR</div><div class="cc-tile"><b>${num(pk.required)} / ${num(pk.provided)}</b>parking req. / prov.</div>
        <div class="cc-tile"><b>${pk.basements ?? "—"}</b>basement levels</div>${L ? `<div class="cc-tile"><b>${num(L.green_pct, 1)}%</b>green · ${num(L.trees)} trees</div>` : ""}
      </div>
      <div class="cc-cols">
        <div><h4>Home mix</h4><table><tbody>${mix || '<tr><td class="cc-quiet">No homes</td></tr>'}</tbody></table></div>
        <div><h4>Checks</h4>${inv}${warns}<div class="cc-quiet">${esc(d.validation?.rules_note || "")}</div></div>
        ${decisions ? `<div><h4>Decisions in ArchiTwin Concept (What if?)</h4><ul style="margin:0;padding-left:16px">${decisions}</ul></div>` : ""}
        ${f ? `<div><h4>Finance <span class="cc-quiet">(your assumptions · editors only)</span></h4><table><tbody>
          ${["construction", "total_cost", "revenue", "profit", "margin_pct", "landscape_cost"].map((k) => `<tr><td>${LABELS[k]}</td><td class="num">${num(f[k], k === "margin_pct" ? 1 : 0)}</td></tr>`).join("")}
        </tbody></table></div>` : ""}
      </div>
      ${screeningBlock(o, d.source?.engine_version || d.engine_version || "")}
      <div id="cc-markups" style="margin-top:8px">
        <div class="cc-row" style="justify-content:space-between;">
          <h4 style="margin:0">✏️ Design review markups</h4>
          ${canEdit() ? `<button class="app-btn app-btn-sm" id="cc-add-markup-btn">+ Add markup for v${d.version_no}</button>` : ""}
        </div>
        <div id="cc-markups-list" class="cc-quiet" style="margin-top:4px">Loading markups…</div>
      </div>
      <div id="cc-compare"></div>`;
    $("cc-3d").onclick = () => toggle3D(d);
    $("cc-site")?.addEventListener("click", () => setSite(d, !d.on_site));
    $("cc-walk")?.addEventListener("click", () => walkGardens());
    $("cc-microclimate-btn")?.addEventListener("click", () => {
      const v = getViewer();
      const next = !(v?.landscapeMicroclimateActive);
      v?.applyLandscapeMicroclimate?.(next);
      status(next ? "Landscape coloured by surface type (no thermal simulation)" : "Surface colours off");
    });
    $("cc-register")?.addEventListener("click", () => toRegister(d));
    $("cc-download")?.addEventListener("click", () => download(d));
    $("cc-add-markup-btn")?.addEventListener("click", () => {
      modal.style.display = "none";
      void (window as any).__mtMarkup?.start?.(d.id);
    });
    if (pid) {
      getProjectIssues(pid, { concept_version_id: d.id, has_markup: true })
        .then((mkList) => {
          const box = document.getElementById("cc-markups-list");
          if (!box) return;
          if (!mkList.length) {
            box.innerHTML = '<span class="cc-quiet">No review markups linked to this design option yet.</span>';
            return;
          }
          box.innerHTML = `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:4px;">${mkList
            .map(
              (m) =>
                `<button type="button" class="app-btn app-btn-sm cc-open-markup" data-mk-id="${m.id}" title="Restore viewpoint & markup in 3D">✏️ #${m.id}: ${esc(m.title)} (${esc(m.creation_author)})</button>`
            )
            .join("")}</div>`;
          box.querySelectorAll<HTMLButtonElement>(".cc-open-markup").forEach((b) => {
            b.addEventListener("click", () => {
              void (window as any).__mtOpenIssueMarkup?.(Number(b.dataset.mkId));
            });
          });
        })
        .catch(() => {
          const box = document.getElementById("cc-markups-list");
          if (box) box.textContent = "Could not load markups.";
        });
    }
    wirePlacement(d);
    $("cc-compare-to")?.addEventListener("change", (e) => compareWith(d, Number((e.target as HTMLSelectElement).value)));
    document.querySelectorAll<HTMLElement>("#cc-list [data-v]").forEach((tr) => tr.classList.toggle("cc-on", Number(tr.dataset.v) === d.id));
  }

  // ---------------------------------------------------------------- placement on the site
  function placementBlock(d: any) {
    const pl = d.placement || { x: 0, y: 0, rot_deg: 0, source: "none", note: "" };
    const cls = pl.source === "map" ? "cc-good" : pl.source === "manual" ? "cc-warn" : "cc-bad";
    const label = pl.source === "map" ? "📍 On site from the map location" : pl.source === "manual" ? "✋ Placed by hand" : "⚠ Not placed (shown at the project origin)";
    const gridNeeded = /not a known grid/.test(pl.note || "");
    return `<div id="cc-place" class="cc-row" style="border:1px solid #1e293b;border-radius:6px;padding:6px 8px">
      <span class="${cls}" style="font-weight:600">${label}</span><span class="cc-quiet" id="cc-place-note" style="flex-basis:100%">${esc(pl.note)}</span>
      ${canEdit() ? `<button class="app-btn app-btn-sm" id="cc-place-map">Place from map location</button>
        <span class="cc-quiet">or by hand:</span>
        <label class="cc-quiet">East m <input id="cc-px" class="app-input" type="number" step="0.5" style="width:80px" value="${num(pl.x, 3).replace(/,/g, "")}"></label>
        <label class="cc-quiet">North m <input id="cc-py" class="app-input" type="number" step="0.5" style="width:80px" value="${num(pl.y, 3).replace(/,/g, "")}"></label>
        <label class="cc-quiet">Turn ° <input id="cc-pr" class="app-input" type="number" step="0.5" style="width:64px" value="${num(pl.rot_deg, 4).replace(/,/g, "")}"></label>
        <button class="app-btn app-btn-sm" id="cc-place-save">Save placement</button>
        ${gridNeeded ? `<span style="flex-basis:100%"></span><label class="cc-quiet">Project coordinate system (admins):
          <input id="cc-grid" class="app-input" style="width:110px" placeholder="EPSG:3997"></label>
          <button class="app-btn app-btn-sm" id="cc-grid-save">Set</button>` : ""}` : ""}
    </div>`;
  }

  function wirePlacement(d: any) {
    const pid = getProjectId();
    const send = async (body: any) => {
      const r = await fetch(`/api/projects/${pid}/concepts/${d.id}/placement`, { method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
      if (!r.ok) { status(await apiErrorMessage(r, "Could not place the concept")); return; }
      d.placement = (await r.json()).placement;
      for (const k of ["site", "preview"] as const) if (layers[k].id === d.id && layers[k].group) place(layers[k].group!, d.placement);
      status(d.placement.note);
      hook.placed = d.placement;
      await openDetail(d.id);
    };
    $("cc-place-map")?.addEventListener("click", () => send({ mode: "map" }));
    $("cc-place-save")?.addEventListener("click", () => send({ mode: "manual",
      x: Number(($("cc-px") as HTMLInputElement).value), y: Number(($("cc-py") as HTMLInputElement).value), rot_deg: Number(($("cc-pr") as HTMLInputElement).value) }));
    $("cc-grid-save")?.addEventListener("click", async () => {
      const r = await fetch(`/api/projects/${pid}/grid`, { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ crs: ($("cc-grid") as HTMLInputElement).value.trim() }) });
      if (!r.ok) { status(await apiErrorMessage(r, "Could not set the coordinate system")); return; }
      status(`Project coordinate system: ${(await r.json()).name}. Now press "Place from map location".`);
      await send({ mode: "map" });
    });
  }

  async function compareWith(d: any, otherId: number) {
    if (!otherId) { $("cc-compare").innerHTML = ""; return; }
    const pid = getProjectId();
    const other = hook.versions.find((v: any) => v.id === otherId);
    const [a, b] = other.version_no < d.version_no ? [otherId, d.id] : [d.id, otherId];
    const r = await fetch(`/api/projects/${pid}/concepts/${a}/compare?to=${b}`, { headers: getAuthHeaders() });
    if (!r.ok) { $("cc-compare").textContent = await apiErrorMessage(r, "Could not compare"); return; }
    const c = (hook.compare = await r.json());
    const rows = [...c.totals, ...c.parking.map((p: any) => ({ ...p, delta: typeof p.after === "number" && typeof p.before === "number" ? p.after - p.before : null })),
      ...(c.finance || []).map((p: any) => ({ ...p, delta: typeof p.after === "number" && typeof p.before === "number" ? p.after - p.before : null }))];
    $("cc-compare").innerHTML = `<h4>What changed from v${c.from} to v${c.to}</h4>
      ${rows.length ? `<table><thead><tr><th></th><th class="num">v${c.from}</th><th class="num">v${c.to}</th><th class="num">Change</th></tr></thead><tbody>
      ${rows.map((x: any) => `<tr><td>${esc(LABELS[x.key] || x.key)}</td><td class="num">${num(x.before, 2)}</td><td class="num">${num(x.after, 2)}</td><td class="num">${sgn(x.delta, 2)}</td></tr>`).join("")}</tbody></table>` : '<div class="cc-quiet">No figure changes.</div>'}
      <div class="cc-quiet" style="margin-top:6px">Homes: ${c.units_removed.length} removed, ${c.units_added.length} added, ${c.units_changed.length} changed in type or area.
      ${c.units_removed.length ? `Removed: ${esc(c.units_removed.slice(0, 12).join(", "))}${c.units_removed.length > 12 ? " …" : ""}` : ""}</div>`;
  }

  async function toRegister(d: any) {
    const pid = getProjectId();
    const r = await fetch(`/api/projects/${pid}/concepts/${d.id}/to-register`, { method: "POST", headers: getAuthHeaders() });
    if (!r.ok) { status(await apiErrorMessage(r, "Could not add the homes")); return; }
    const x = await r.json();
    status(`Unit register: ${x.added} added, ${x.updated} updated, ${x.removed} removed${x.kept_with_sales.length ? `, ${x.kept_with_sales.length} kept because they have sales data` : ""}${x.skipped_existing_non_concept ? `, ${x.skipped_existing_non_concept} left alone (from models or Excel)` : ""}.`);
    hook.registered = x;
  }

  async function download(d: any) {
    const r = await fetch(`/api/projects/${getProjectId()}/concepts/${d.id}/file`, { headers: getAuthHeaders() });
    if (!r.ok) { status(await apiErrorMessage(r, "Download failed")); return; }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = `concept_v${d.version_no}.concept.json`;
    document.body.appendChild(a); a.click(); a.remove();
  }

  // ---------------------------------------------------------------- 3D: a personal preview, and the site layer
  // The site layer is the version an editor put "on site": everyone who opens the project sees it (guests and share
  // links too), Walk mode treats its buildings and gardens as solid, and "Walk the gardens" starts a walk in them.
  const layers: Record<"preview" | "site", { group: THREE.Group | null; id: number | null; outputs?: any }> = {
    preview: { group: null, id: null }, site: { group: null, id: null },
  };

  const shapeOf = (s: any) => {
    const sh = new THREE.Shape(s.outer.map(([x, y]: number[]) => new THREE.Vector2(x, y)));
    for (const h of s.holes || []) sh.holes.push(new THREE.Path(h.map(([x, y]: number[]) => new THREE.Vector2(x, y))));
    return sh;
  };

  function buildGroup(o: any, name: string): THREE.Group {
    const g = new THREE.Group();
    g.name = name;
    for (const b of o.buildings || []) {
      for (const s of b.storeys || []) {
        const mat = new THREE.MeshLambertMaterial({ color: USE_COLORS[s.use] ?? 0xcccccc });
        for (const fp of b.footprint || []) {
          const geo = new THREE.ExtrudeGeometry(shapeOf(fp), { depth: Math.max(0.2, s.height - 0.15), bevelEnabled: false });
          geo.rotateX(-Math.PI / 2);
          const m = new THREE.Mesh(geo, mat);
          m.position.y = s.base; m.castShadow = true; m.receiveShadow = true; m.userData.conceptSolid = true;
          g.add(m);
          const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 30), new THREE.LineBasicMaterial({ color: 0x334155 }));
          edges.position.y = s.base;
          g.add(edges);
        }
      }
    }
    for (const z of o.landscape?.zones || []) {
      const water = z.kind === "water";
      const mat = new THREE.MeshLambertMaterial({ color: ZONE_COLORS[z.kind] ?? 0x9fcf7f, side: THREE.DoubleSide,
        transparent: water, opacity: water ? 0.85 : 1, emissive: water ? 0x0b3b5c : 0x000000,
        polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4 });
      for (const s of z.region || []) {
        const geo = new THREE.ShapeGeometry(shapeOf(s)); geo.rotateX(-Math.PI / 2);
        const m = new THREE.Mesh(geo, mat);
        m.position.y = (z.top || 0) + (water ? 0.02 : 0.06); m.receiveShadow = true; m.userData.conceptSolid = true; m.userData.landscapeKind = z.kind;
        g.add(m);
      }
    }
    const trees = o.landscape?.tree_list || [];
    if (trees.length) {
      const crowns = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(1, 1), new THREE.MeshLambertMaterial({ color: 0xffffff }), trees.length);
      const trunks = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.15, 0.2, 1, 6), new THREE.MeshLambertMaterial({ color: 0x7a5a3a }), trees.length);
      const M = new THREE.Matrix4(), Q = new THREE.Quaternion(), V = new THREE.Vector3(), C = new THREE.Color();
      const greens = [0x4f8f46, 0x5c9a4a, 0x3f7f3e, 0x6aa055];
      trees.forEach((t: any, i: number) => {
        const vary = 0.88 + ((i * 37) % 25) / 100; // the same tree always looks the same: no random numbers
        const r = ((t.canopy || 6) / 2) * vary, h = Math.max(1.8, r * 0.9);
        M.compose(new THREE.Vector3(t.x, h / 2, -t.y), Q, V.set(1, h, 1)); trunks.setMatrixAt(i, M);
        Q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), (i * 1.7) % Math.PI);
        M.compose(new THREE.Vector3(t.x, h + r * 0.7, -t.y), Q, V.set(r, r * 0.85, r)); crowns.setMatrixAt(i, M);
        Q.identity();
        crowns.setColorAt(i, C.setHex(greens[i % greens.length]));
      });
      trunks.castShadow = crowns.castShadow = true;
      g.add(trunks, crowns);
    }
    for (const s of o.plot || []) {
      const pts = [...s.outer, s.outer[0]].map(([x, y]: number[]) => new THREE.Vector3(x, 0.05, -y));
      g.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: 0xef4444 })));
    }
    return g;
  }

  /** Spacio plan (x east, y north, metres from the plot's map location) → scene: east/north of the project origin, turned. */
  function place(g: THREE.Group, pl: any) {
    const x = Number(pl?.x) || 0, y = Number(pl?.y) || 0, rot = Number(pl?.rot_deg) || 0;
    g.position.set(x, 0, -y);
    g.rotation.set(0, (rot * Math.PI) / 180, 0);
    g.updateMatrixWorld(true);
    hook.pose = { x: g.position.x, z: g.position.z, rotY: g.rotation.y };
  }

  function clearLayer(kind: "preview" | "site") {
    const L = layers[kind], v = getViewer(), scene = v?.world?.scene?.three;
    if (L.group) {
      scene?.remove(L.group);
      if (kind === "site") v?.walkSolids?.delete(L.group);
      L.group.traverse((o: any) => { o.geometry?.dispose?.(); (Array.isArray(o.material) ? o.material : [o.material]).forEach((m: any) => m?.dispose?.()); });
    }
    L.group = null; L.id = null; L.outputs = undefined;
    if (kind === "preview") { hook.shown = null; hook.meshes = 0; } else { hook.site = null; renderChip(); }
  }

  function showLayer(kind: "preview" | "site", d: any) {
    const v = getViewer(), scene = v?.world?.scene?.three;
    if (!scene) return null;
    clearLayer(kind);
    const g = buildGroup(d.outputs, `concept-${kind}-v${d.version_no}`);
    place(g, d.placement);
    scene.add(g);
    const L = layers[kind];
    L.group = g; L.id = d.id; L.outputs = d.outputs;
    if (kind === "site") { v.walkSolids?.add(g); hook.site = { id: d.id, version_no: d.version_no, meshes: g.children.length }; renderChip(); }
    else { hook.shown = d.id; hook.meshes = g.children.length; }
    return g;
  }

  async function toggle3D(d: any) {
    if (hook.shown === d.id) { clearLayer("preview"); $("cc-3d").textContent = "Show in 3D"; return; }
    if (layers.site.id === d.id) { status("This version is already on the site."); return; }
    const g = showLayer("preview", d);
    if (!g) return;
    $("cc-3d").textContent = "Hide 3D";
    modal.style.display = "none"; // show the model; reopen from Project ▾ → Concepts
    try { await getViewer().world.camera.controls.fitToBox(new THREE.Box3().setFromObject(g), true); } catch { /* camera busy */ }
  }

  /** Used by the Decision Room: show one version in 3D (personal preview), camera on it. */
  hook.preview = async (id: number) => {
    const r = await fetch(`/api/projects/${getProjectId()}/concepts/${id}`, { headers: getAuthHeaders() });
    if (!r.ok) return false;
    const d = await r.json();
    if (layers.site.id === d.id) clearLayer("preview");
    const g = layers.site.id === d.id ? layers.site.group : showLayer("preview", d);
    if (!g) return false;
    try { await getViewer().world.camera.controls.fitToBox(new THREE.Box3().setFromObject(g), true); } catch { /* camera busy */ }
    return true;
  };
  /** Used by the Decision Room after an approval puts a version on the site. */
  hook.reloadSite = async () => {
    const pid = getProjectId();
    const r = await fetch(`/api/projects/${pid}/concepts`, { headers: getAuthHeaders() });
    const on = r.ok ? (await r.json()).find((v: any) => v.on_site) : null;
    if (!on) { clearLayer("site"); return; }
    const dr = await fetch(`/api/projects/${pid}/concepts/${on.id}`, { headers: getAuthHeaders() });
    if (dr.ok && getProjectId() === pid) { if (hook.shown === on.id) clearLayer("preview"); showLayer("site", await dr.json()); }
  };

  async function setSite(d: any, on: boolean) {
    const r = await fetch(`/api/projects/${getProjectId()}/concepts/${d.id}/site`, { method: "POST",
      headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify({ on }) });
    if (!r.ok) { status(await apiErrorMessage(r, "Could not change the site")); return; }
    if (on) { if (hook.shown === d.id) clearLayer("preview"); showLayer("site", d); status(`v${d.version_no} is now on the site for everyone who opens this project.`); }
    else { clearLayer("site"); status("Taken off the site."); }
    await loadList();
    await openDetail(d.id);
  }

  /** Stand in the largest ground garden, looking at the nearest building. */
  function walkGardens() {
    const o = layers.site.outputs || layers.preview.outputs;
    if (!o) return false;
    const zones = (o.landscape?.zones || []).filter((z: any) => z.level !== "roof" && z.region?.length);
    let pt: number[] | null = null, best = 0;
    for (const z of zones) if (z.area > best) {
      const ring = z.region[0].outer;
      const cx = ring.reduce((t: number, p: number[]) => t + p[0], 0) / ring.length, cy = ring.reduce((t: number, p: number[]) => t + p[1], 0) / ring.length;
      best = z.area; pt = [cx, cy];
    }
    const bs = (o.buildings || []).flatMap((b: any) => b.footprint?.[0]?.outer ? [b.footprint[0].outer] : []);
    const centre = (ring: number[][]) => [ring.reduce((t, p) => t + p[0], 0) / ring.length, ring.reduce((t, p) => t + p[1], 0) / ring.length];
    if (!pt) { // no garden: stand on the plot, 15 m in front of the first building
      if (!bs.length) return false;
      const c = centre(bs[0]); pt = [c[0], c[1] - 25];
    }
    const target = bs.length ? bs.map(centre).sort((a: number[], b: number[]) => Math.hypot(a[0] - pt![0], a[1] - pt![1]) - Math.hypot(b[0] - pt![0], b[1] - pt![1]))[0] : [pt[0], pt[1] + 10];
    const g = layers.site.outputs ? layers.site.group : layers.preview.group;
    const toWorld = (p: number[]) => (g ? g.localToWorld(new THREE.Vector3(p[0], 0.06, -p[1])) : new THREE.Vector3(p[0], 0.06, -p[1]));
    const a = toWorld(pt), b = toWorld(target); // plan (x, y) → scene (x, -z), then the concept's placement
    const yaw = Math.atan2(-(b.x - a.x), -(b.z - a.z));
    modal.style.display = "none";
    window.dispatchEvent(new CustomEvent("mt-walk-at", { detail: { x: a.x, y: 0.06, z: a.z, yaw } }));
    hook.walked = { x: pt[0], y: pt[1] };
    return true;
  }

  // a small chip for everyone while a concept with landscape is on the site
  const chip = document.createElement("button");
  chip.id = "cc-walk-chip";
  chip.className = "app-btn app-btn-sm";
  chip.style.cssText = "position:fixed;left:336px;bottom:16px;z-index:45;display:none";
  chip.textContent = "🌳 Walk the gardens";
  chip.title = "Walk mode inside the concept's gardens (W A S D to move, Esc to leave)";
  chip.onclick = () => walkGardens();
  document.body.appendChild(chip);
  function renderChip() {
    const o = layers.site.outputs;
    const walking = !!((window as any).__mt?.walk?.active || (window as any).__mt?.walk?.picking);
    chip.style.display = o && !walking && ((o.landscape?.zones || []).length || (o.landscape?.tree_list || []).length) ? "" : "none";
  }

  // load the site layer whenever the open project changes
  let lastPid: number | null = null;
  async function syncSite() {
    const pid = getProjectId();
    if (pid === lastPid || !getViewer()?.world?.scene?.three) return;
    if (lastPid !== null) { clearLayer("site"); clearLayer("preview"); }
    lastPid = pid;
    if (!pid) return;
    const r = await fetch(`/api/projects/${pid}/concepts`, { headers: getAuthHeaders() });
    const on = r.ok ? (await r.json()).find((v: any) => v.on_site) : null;
    if (!on || getProjectId() !== pid) return;
    const dr = await fetch(`/api/projects/${pid}/concepts/${on.id}`, { headers: getAuthHeaders() });
    if (dr.ok && getProjectId() === pid) showLayer("site", await dr.json());
  }
  setInterval(() => { syncSite(); renderChip(); }, 1000); // also hides the chip while walking
  hook.walkGardens = walkGardens;

  async function pullLive(opts?: { spacio_project_id?: string; alternative_id?: string; show_on_site?: boolean; package?: any }) {
    const pid = getProjectId();
    if (!pid) return null;
    status("Pulling live concept from ArchiTwin Concept…");
    const r = await fetch(`/api/projects/${pid}/concepts/pull-live`, {
      method: "POST",
      headers: getAuthHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(opts || { show_on_site: true }),
    });
    if (!r.ok) { status(await apiErrorMessage(r, "Live sync failed")); return null; }
    const v = await r.json();
    status(`Live synced as v${v.version_no} (${v.option_name || "Option"}). ${v.verify_note}`);
    await loadList();
    await openDetail(v.id);
    if (v.on_site && hook.detail?.id === v.id) showLayer("site", hook.detail);
    return v;
  }
  hook.pullLive = pullLive;
  $("cc-pull-live-btn")?.addEventListener("click", () => void pullLive({ show_on_site: true }));

  async function seedStudio() {
    const pid = getProjectId();
    if (!pid) return null;
    status("Seeding ArchiTwin Concept with ArchiTwin Hub 3D BIM context…");
    const r = await fetch(`/api/projects/${pid}/concepts/seed-studio`, {
      method: "POST",
      headers: getAuthHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({}),
    });
    if (!r.ok) { status(await apiErrorMessage(r, "Could not seed studio context")); return null; }
    const res = await r.json();
    status(res.seeded
      ? `Seeded ArchiTwin Concept with ${res.context_buildings_count} surrounding 3D BIM building(s) (ID: ${res.spacio_project_id}).`
      : `Prepared ${res.context_buildings_count} surrounding 3D BIM building(s) for ArchiTwin Concept context.`);
    hook.lastSeeded = res;
    return res;
  }
  hook.seedStudio = seedStudio;
  $("cc-seed-studio-btn")?.addEventListener("click", () => void seedStudio());

  async function handleConceptPackageFile(file: File) {
    const pid = getProjectId();
    if (!pid) return;
    status("Importing and verifying with ArchiTwin Concept…");
    const fd = new FormData(); fd.append("file", file);
    const r = await fetch(`/api/projects/${pid}/concepts`, { method: "POST", headers: getAuthHeaders(), body: fd });
    if (!r.ok) { status(await apiErrorMessage(r, "Import failed")); return; }
    const v = await r.json();
    status(`Imported as v${v.version_no}. ${v.verify_note}`);
    await loadList();
    await openDetail(v.id);
  }

  $("cc-file").addEventListener("change", async (e) => {
    const input = e.target as HTMLInputElement, file = input.files?.[0];
    if (file) await handleConceptPackageFile(file);
    input.value = "";
  });

  $("cc-export-context-btn")?.addEventListener("click", async () => {
    const pid = getProjectId();
    if (!pid) return;
    status("Exporting 3D BIM Context for offline use…");
    try {
      const res = await fetch(`/api/projects/${pid}/concepts/context/download`, { headers: getAuthHeaders() });
      if (!res.ok) { status(await apiErrorMessage(res, "Export context failed")); return; }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `masterplan-context-p${pid}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      status("Exported 3D BIM context JSON. Drop directly into ArchiTwin Concept offline.");
    } catch (err: any) {
      status(err?.message || "Export failed");
    }
  });

  $("cc-authority-dossier-btn")?.addEventListener("click", async () => {
    const pid = getProjectId();
    if (!pid) return;
    status("Making the concept summary PDF…");
    try {
      const res = await fetch(`/api/projects/${pid}/authority-dossier.pdf`, { headers: getAuthHeaders() });
      if (!res.ok) { status(await apiErrorMessage(res, "Dossier generation failed")); return; }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `concept-summary-p${pid}.pdf`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      status("Concept summary PDF downloaded (not a submission document).");
    } catch (err: any) {
      status(err?.message || "Dossier export failed");
    }
  });

  $("cc-4d-sim-btn")?.addEventListener("click", async () => {
    const pid = getProjectId();
    if (!pid) return;
    try {
      const res = await fetch(`/api/projects/${pid}/phasing/timeline`, { headers: getAuthHeaders() });
      const data = res.ok ? await res.json() : null;
      status(data?.reason || "Use 4D Progress with the imported construction programme.");
    } catch {
      status("Use 4D Progress with the imported construction programme.");
    }
    const prog = document.getElementById("toggle-progress-menu-btn") as HTMLButtonElement | null;
    if (prog) { modal.style.display = "none"; prog.click(); }
  });

  modal.addEventListener("dragover", (e) => { e.preventDefault(); e.stopPropagation(); });
  modal.addEventListener("drop", async (e) => {
    e.preventDefault(); e.stopPropagation();
    const file = e.dataTransfer?.files?.[0];
    if (!file) return;
    if (file.name.endsWith(".json")) {
      if (!canEdit()) { status("Sign in as editor or admin to import concept packages."); return; }
      await handleConceptPackageFile(file);
    }
  });

  const close = () => (modal.style.display = "none");
  $("close-concepts-btn").addEventListener("click", close);
  $("cc-open-studio-btn")?.addEventListener("click", () => {
    close();
    (document.getElementById("toggle-design-options-btn") as HTMLButtonElement | null)?.click();
  });
  modal.addEventListener("click", (e) => { if (e.target === modal) close(); });
  btn.addEventListener("click", async () => { modal.style.display = "flex"; status(""); await loadList(); });
}

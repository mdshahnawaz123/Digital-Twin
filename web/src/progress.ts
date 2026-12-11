/**
 * C2: Construction 4D panel (Project menu → 🏗️ Construction 4D).
 * Import a programme (P6 / MS Project / the template), then move the date slider: elements are coloured by their
 * activity's status (complete / in progress / delayed / not started = ghost). Status rules mirror backend/app/programme.py
 * (activity_status), so the slider is instant; per-building % and the S-curve come from the API.
 */
import { apiErrorMessage, getAuthHeaders } from "./api";
import { formatNumber, t } from "./i18n";
import type { MasterplanViewer as Viewer } from "./viewer";
import { PROGRESS_COLORS, PROGRESS_LEGEND } from "./viewer";
import { openDock, requireProject } from "./ui";

interface Activity {
  activity_id: string; name: string; building: string; level: string; category: string;
  planned_start: string; planned_finish: string; actual_start: string | null; actual_finish: string | null;
  percent_complete: number | null; linked_count: number;
}
interface Programme { imported: boolean; filename?: string; data_date?: string; imported_at?: string; activities: Activity[] }

const DAY = 86_400_000;
const toDay = (iso: string) => Math.round(Date.parse(iso + "T00:00:00Z") / DAY);
const toIso = (day: number) => new Date(day * DAY).toISOString().slice(0, 10);

/** Same rules as programme.activity_status (dates as day numbers). */
export function activityStatus(a: Activity, d: number, mode: string, dataDate: number): string {
  const ps = toDay(a.planned_start), pf = toDay(a.planned_finish);
  if (mode === "planned") return d >= pf ? "complete" : d >= ps ? "in_progress" : "not_started";
  d = Math.min(d, dataDate);
  if (a.actual_finish && toDay(a.actual_finish) <= d) return "complete";
  if (a.actual_start && toDay(a.actual_start) <= d) return d > pf ? "delayed" : "in_progress";
  return d > ps ? "delayed" : "not_started";
}

export function setupProgressHandlers(viewer: Viewer, getProjectId: () => number | null, getRole: () => string | null,
                                      authEnabled: () => boolean) {
  const modal = document.getElementById("progress-modal") as HTMLDivElement | null;
  if (!modal) return;
  const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
  const slider = $<HTMLInputElement>("progress-date-slider");
  const dateLabel = $<HTMLElement>("progress-date-label");
  const modeSel = $<HTMLSelectElement>("progress-mode-select");
  const status = $<HTMLElement>("progress-status");
  const body = $<HTMLElement>("progress-body");
  const empty = $<HTMLElement>("progress-empty");
  const fileInput = $<HTMLInputElement>("progress-file-input");
  const dataDateInput = $<HTMLInputElement>("progress-data-date");
  let prog: Programme = { imported: false, activities: [] };
  let dataDay = 0, startDay = 0, endDay = 0;
  let playing: number | null = null;
  let apiTimer: number | null = null;
  let curve: Array<{ date: string; planned_pct: number; actual_pct: number | null }> = [];
  let loadedFor: number | null = null;
  const hook: any = ((window as any).__mtProgress = { ready: false, lastApplyMs: 0, applied: 0, statuses: {} });

  const canEdit = () => !(authEnabled() && ["viewer"].includes(getRole() || ""));

  const close = async () => {
    stop();
    modal.style.display = "none";
    if (viewer.isProgressActive) await viewer.clearProgressColors();
  };

  const open = async () => {
    if (!requireProject(getProjectId())) return;
    openDock("progress-modal");
    modal.style.display = "";
    $<HTMLElement>("progress-edit-row").style.display = canEdit() ? "" : "none";
    if (!dataDateInput.value) dataDateInput.value = new Date().toISOString().slice(0, 10);
    await load();
  };

  let preview = false;

  async function load() {
    const pid = getProjectId();
    if (!pid) return;
    hook.ready = false;
    status.textContent = "Loading programme…";
    const r = await fetch(`/api/projects/${pid}/programme`, { headers: getAuthHeaders() });
    if (!r.ok) { status.textContent = await apiErrorMessage(r, "Could not load the programme"); return; }
    const p: Programme = await r.json();
    if (!p.imported || !p.activities.length) {
      prog = p;
      preview = false;
      body.style.display = "none";
      empty.style.display = "";
      status.textContent = "";
      $<HTMLElement>("progress-preview-banner").style.display = "none";
      if (viewer.isProgressActive) await viewer.clearProgressColors();
      hook.ready = true;
      return;
    }
    status.textContent = "Linking elements in 3D…";
    const lr = await fetch(`/api/projects/${pid}/programme/links`, { headers: getAuthHeaders() });
    if (!lr.ok) { status.textContent = await apiErrorMessage(lr, "Could not load the element links"); return; }
    const links = await lr.json();
    const sc = await fetch(`/api/projects/${pid}/programme/scurve`, { headers: getAuthHeaders() });
    await show(p, links.links, sc.ok ? (await sc.json()).points : [], false, links.unlinked_activities.length);
  }

  /** Shows a programme in the panel and the 3D (saved, or a preview that is not saved). */
  async function show(p: Programme, links: Record<string, Record<string, string[]>>, points: typeof curve,
                      isPreview: boolean, unlinked: number) {
    const pid = getProjectId();
    prog = p;
    preview = isPreview;
    hook.preview = isPreview;
    empty.style.display = "none";
    body.style.display = "flex";
    $<HTMLElement>("progress-preview-banner").style.display = isPreview ? "" : "none";
    dataDay = toDay(prog.data_date!);
    dataDateInput.value = prog.data_date!;
    startDay = Math.min(...prog.activities.map((a) => toDay(a.planned_start)));
    endDay = Math.max(...prog.activities.map((a) => toDay(a.planned_finish)), dataDay);
    slider.min = String(startDay);
    slider.max = String(endDay);
    if (loadedFor !== pid || +slider.value < startDay || +slider.value > endDay) slider.value = String(Math.min(dataDay, endDay));
    $<HTMLElement>("progress-file-label").textContent =
      `${prog.filename} · ${prog.activities.length} activities · data date ${prog.data_date}${isPreview ? " · PREVIEW (not saved)" : ""}`;
    if (viewer.isProgressActive) await viewer.clearProgressColors();
    const t0 = performance.now();
    const n = await viewer.prepareProgress(links);
    hook.prepareMs = +(performance.now() - t0).toFixed(1);
    status.textContent = `${n.toLocaleString()} elements linked` + (unlinked ? ` · ${unlinked} activities match no element` : "");
    hook.linked = n;
    curve = points;
    loadedFor = pid;
    await apply();
    hook.firstApplyMs = hook.lastApplyMs;
    hook.ready = true;
  }

  async function apply() {
    const d = +slider.value;
    const mode = modeSel.value;
    const t0 = performance.now();
    const st: Record<string, string> = {};
    const counts: Record<string, number> = {};
    for (const a of prog.activities) {
      const s = activityStatus(a, d, mode, dataDay);
      st[a.activity_id] = s;
      counts[s] = (counts[s] || 0) + a.linked_count;
    }
    dateLabel.textContent = toIso(d) + (mode === "actual" && d > dataDay ? `  (actuals known until ${prog.data_date})` : "");
    renderLegend(counts);
    await viewer.applyProgressColors(st);
    hook.statuses = st;
    hook.lastApplyMs = +(performance.now() - t0).toFixed(1);
    hook.applied++;
    renderCurve(d);
    if (apiTimer) clearTimeout(apiTimer);
    apiTimer = window.setTimeout(() => refreshSummary(d, mode), playing ? 600 : 200);
  }

  function renderLegend(counts: Record<string, number>) {
    const labelKeys: Record<string, string> = {
      done: "progress4d.legendDone",
      in_progress: "progress4d.legendInProgress",
      delayed: "progress4d.legendDelayed",
      not_started: "progress4d.legendNotStarted",
      unlinked: "progress4d.legendUnlinked",
    };
    $<HTMLElement>("progress-legend").innerHTML = PROGRESS_LEGEND.map(([k, label]) =>
      `<span class="progress-chip" data-status="${k}"><i style="background:${PROGRESS_COLORS[k]}"></i>${labelKeys[k] ? t(labelKeys[k]) : label}` +
      ` <b data-count="${k}">${formatNumber(counts[k] || 0)}</b></span>`).join("");
  }

  async function refreshSummary(d: number, mode: string) {
    const pid = getProjectId();
    if (!pid) return;
    if (preview) {
      $<HTMLElement>("progress-overall").textContent = "Preview: % per building and the S-curve appear after Import.";
      $<HTMLElement>("progress-buildings").innerHTML = "";
      $<HTMLElement>("progress-delayed").innerHTML = "";
      return;
    }
    const r = await fetch(`/api/projects/${pid}/programme/status?date=${toIso(d)}&mode=${mode}`, { headers: getAuthHeaders() });
    if (!r.ok) return;
    const s = await r.json();
    const o = s.overall;
    const v = +(o.actual_pct - o.planned_pct).toFixed(1);
    $<HTMLElement>("progress-overall").innerHTML =
      `Planned <b>${o.planned_pct}%</b> · Actual <b>${o.actual_pct}%</b> · ` +
      `<span style="color:${v < 0 ? "#f87171" : "#4ade80"}">${v > 0 ? "+" : ""}${v} pts</span>`;
    const esc = (t: string) => t.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" } as any)[c]);
    $<HTMLElement>("progress-buildings").innerHTML = s.buildings.map((b: any) =>
      `<tr><td title="${esc(b.building)}">${esc(b.building)}</td><td>${b.planned_pct}%</td><td>${b.actual_pct}%</td>` +
      `<td style="color:${b.delayed ? "#f87171" : "#94a3b8"}">${b.delayed}</td></tr>`).join("");
    const late = prog.activities.filter((a) => activityStatus(a, d, "actual", dataDay) === "delayed").slice(0, 30);
    $<HTMLElement>("progress-delayed").innerHTML = late.length
      ? late.map((a) => `<li><b>${esc(a.activity_id)}</b> ${esc(a.name)} <span>${t("progress4d.colPlanned")} ${a.planned_start} → ${a.planned_finish}</span></li>`).join("")
      : `<li class="muted">${t("progress4d.noDelayed")}</li>`;
  }

  function renderCurve(d: number) {
    const svg = $<HTMLElement>("progress-scurve");
    if (!curve.length) { svg.innerHTML = ""; return; }
    const W = 480, H = 150, P = 26;
    const x = (iso: string | number) => P + ((typeof iso === "number" ? iso : toDay(iso)) - startDay) / Math.max(endDay - startDay, 1) * (W - 2 * P);
    const y = (p: number) => H - P + 6 - (p / 100) * (H - 2 * P);
    const line = (key: "planned_pct" | "actual_pct") => curve.filter((c) => c[key] !== null)
      .map((c, i) => `${i ? "L" : "M"}${x(c.date).toFixed(1)},${y(c[key] as number).toFixed(1)}`).join(" ");
    svg.innerHTML =
      `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="S-curve planned vs actual">` +
      [0, 50, 100].map((p) => `<line x1="${P}" x2="${W - P}" y1="${y(p)}" y2="${y(p)}" stroke="#334155" stroke-width="1"/>` +
        `<text x="2" y="${y(p) + 4}" fill="#94a3b8" font-size="10">${p}%</text>`).join("") +
      `<path d="${line("planned_pct")}" fill="none" stroke="#60a5fa" stroke-width="2" stroke-dasharray="5 3"/>` +
      `<path d="${line("actual_pct")}" fill="none" stroke="#22c55e" stroke-width="2.5"/>` +
      `<line x1="${x(dataDay)}" x2="${x(dataDay)}" y1="${P - 10}" y2="${H - P + 6}" stroke="#94a3b8" stroke-dasharray="2 3"/>` +
      `<line x1="${x(d)}" x2="${x(d)}" y1="${P - 10}" y2="${H - P + 6}" stroke="#f8fafc" stroke-width="1.5"/>` +
      `<text x="${P}" y="12" fill="#60a5fa" font-size="10">— — Planned</text><text x="${P + 80}" y="12" fill="#22c55e" font-size="10">—— Actual</text>` +
      `<text x="${W - P}" y="${H - 4}" fill="#94a3b8" font-size="10" text-anchor="end">${toIso(endDay)}</text>` +
      `<text x="${P}" y="${H - 4}" fill="#94a3b8" font-size="10">${toIso(startDay)}</text></svg>`;
  }

  function stop() {
    if (playing) clearInterval(playing);
    playing = null;
    $<HTMLButtonElement>("progress-play-btn").textContent = "▶ Play";
  }
  let busy = false;
  function play() {
    if (playing) { stop(); return; }
    const last = modeSel.value === "actual" ? dataDay : endDay;
    if (+slider.value >= last) slider.value = String(startDay);
    $<HTMLButtonElement>("progress-play-btn").textContent = "⏸ Pause";
    const step = Math.max(1, Math.round((last - startDay) / 60)); // about 60 frames for the whole programme
    playing = window.setInterval(async () => {
      if (busy) return;
      busy = true;
      const next = Math.min(+slider.value + step, last);
      slider.value = String(next);
      await apply();
      busy = false;
      if (next >= last) stop();
    }, 180);
  }

  async function upload(mode: "preview" | "commit") {
    const pid = getProjectId();
    const f = fileInput.files?.[0];
    if (!pid || !f) { status.textContent = "Choose a programme file (Excel or CSV) first."; return; }
    const form = new FormData();
    form.append("file", f, f.name);
    status.textContent = mode === "preview" ? "Checking the programme…" : "Importing…";
    const r = await fetch(`/api/projects/${pid}/programme/import?mode=${mode}&data_date=${dataDateInput.value}${mode === "preview" ? "&with_links=true" : ""}`,
      { method: "POST", body: form, headers: getAuthHeaders() });
    if (!r.ok) { status.textContent = await apiErrorMessage(r, "Import failed"); return; }
    const rep = await r.json();
    const errs = rep.errors.slice(0, 5).map((e: any) => `row ${e.row}${e.activity_id ? ` (${e.activity_id})` : ""}: ${e.error}`).join("; ");
    status.textContent = `${mode === "preview" ? "Preview (nothing saved)" : "Imported"}: ${rep.rows_valid} activities, ` +
      `${rep.linked_elements.toLocaleString()} elements linked, ${rep.rows_error} row errors` +
      (rep.unlinked_activities.length ? `, ${rep.unlinked_activities.length} activities match no element` : "") +
      (rep.overlapping_elements ? `, ${rep.overlapping_elements} elements matched several rows (most specific used)` : "") +
      (errs ? ` — ${errs}` : "");
    if (mode === "commit") await load();
    else if (rep.rows_valid && rep.activities) {
      lastPreview = rep;
      $<HTMLButtonElement>("progress-preview-3d-btn").style.display = "";
    }
  }
  let lastPreview: any = null;

  for (const id of ["toggle-progress-menu-btn"]) document.getElementById(id)?.addEventListener("click", () => {
    if (modal.style.display === "none") open(); else close();
  });
  $<HTMLButtonElement>("close-progress-btn").addEventListener("click", close);
  slider.addEventListener("input", () => { stop(); apply(); });
  modeSel.addEventListener("change", () => { stop(); apply(); });
  $<HTMLButtonElement>("progress-play-btn").addEventListener("click", play);
  $<HTMLButtonElement>("progress-today-btn").addEventListener("click", () => { stop(); slider.value = String(Math.min(dataDay, endDay)); apply(); });
  $<HTMLButtonElement>("progress-preview-btn").addEventListener("click", () => upload("preview"));
  $<HTMLButtonElement>("progress-preview-3d-btn").addEventListener("click", async () => {
    if (!lastPreview) return;
    stop();
    hook.ready = false;
    await show({ imported: true, filename: lastPreview.filename, data_date: lastPreview.data_date, activities: lastPreview.activities },
      lastPreview.links, [], true, lastPreview.unlinked_activities.length);
  });
  $<HTMLButtonElement>("progress-commit-btn").addEventListener("click", () => upload("commit"));
  $<HTMLAnchorElement>("progress-template-link").addEventListener("click", async (e) => {
    e.preventDefault();
    const pid = getProjectId();
    if (!pid) return;
    const r = await fetch(`/api/projects/${pid}/programme/template`, { headers: getAuthHeaders() });
    if (!r.ok) { status.textContent = await apiErrorMessage(r, "Template failed"); return; }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = `project_${pid}_programme_template.xlsx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
  });
}

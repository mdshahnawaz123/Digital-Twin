/**
 * W2: Guided walk tours. In Walk mode an editor presses ⏺ Record tour, walks a route (WASD / arrows, look with the
 * mouse, stairs or Fly), presses ⏹ and names it. View ▾ → 🎞️ Tours lists the project's tours: ▶ Play replays the
 * route as a smooth cinematic walk-through (letterbox bars, title card, rooms hidden, long pauses shortened) and
 * 🎥 Record video saves it as an MP4 (or WebM) on this computer. The tour ends in Walk mode where the route ended.
 * Everything here is built in code (no index.html markup); tours are saved as small JSON files by the server.
 */
import * as THREE from "three";
import { apiErrorMessage, getAuthHeaders } from "./api";
import { CinemaRecorder } from "./recorder";
import type { MasterplanViewer } from "./viewer";
import type { WalkMode } from "./walk";

export interface TourPoint { x: number; y: number; z: number; yaw: number; pitch: number; t: number }
interface TourSummary { id: string; name: string; created_at: string; created_by: string; duration_s: number; points: number; length_m: number }

const EYE = 1.7;
const SAMPLE_MS = 200;
const MAX_POINTS = 5000;
const MAX_GAP = 0.6; // a pause longer than this (seconds, standing still) is shortened on playback

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);

/** Prepares recorded points for playback: unwraps yaw, shortens pauses, smooths jitter. Pure (unit-tested). */
export function preparePath(raw: TourPoint[]): TourPoint[] {
  if (raw.length < 2) return raw.map((p) => ({ ...p }));
  const pts = raw.map((p) => ({ ...p }));
  for (let i = 1; i < pts.length; i++) {
    let d = pts[i].yaw - pts[i - 1].yaw;
    while (d > Math.PI) d -= 2 * Math.PI;
    while (d < -Math.PI) d += 2 * Math.PI;
    pts[i].yaw = pts[i - 1].yaw + d;
  }
  // time: keep the walking pace, but shorten stretches where the walker stood still and did not look around
  const out: TourPoint[] = [{ ...pts[0], t: 0 }];
  let still = 0; // seconds of the current standstill already kept
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1], b = pts[i];
    const moved = Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z) > 0.02 || Math.abs(b.yaw - a.yaw) > 0.01 || Math.abs(b.pitch - a.pitch) > 0.01;
    const dt = Math.max(0, b.t - a.t);
    let keep = dt;
    if (moved) still = 0;
    else { keep = Math.max(0, Math.min(dt, MAX_GAP - still)); still += keep; }
    out.push({ ...b, t: out[out.length - 1].t + keep });
  }
  // drop repeated still points (keeps the curve free of zero-length segments)
  const dedup: TourPoint[] = [out[0]];
  for (let i = 1; i < out.length; i++) {
    const a = dedup[dedup.length - 1], b = out[i];
    const same = Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z) < 1e-3 && Math.abs(b.yaw - a.yaw) < 1e-3 && Math.abs(b.pitch - a.pitch) < 1e-3;
    if (same && i < out.length - 1) { a.t = b.t; continue; }
    dedup.push(b);
  }
  // light smoothing of the camera (3-point moving average) so mouse jitter does not shake the video; ends are kept
  const sm = dedup.map((p) => ({ ...p }));
  for (let i = 1; i < dedup.length - 1; i++) {
    for (const k of ["x", "y", "z", "yaw", "pitch"] as const) sm[i][k] = (dedup[i - 1][k] + 2 * dedup[i][k] + dedup[i + 1][k]) / 4;
  }
  return sm;
}

/** Camera pose at time t (seconds) on a prepared path; Catmull-Rom between samples for a smooth glide. */
export function poseAt(path: TourPoint[], t: number): TourPoint {
  const n = path.length;
  if (t <= path[0].t) return path[0];
  if (t >= path[n - 1].t) return path[n - 1];
  let i = 0;
  let lo = 0, hi = n - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (path[m].t <= t) lo = m; else hi = m; }
  i = lo;
  const p0 = path[Math.max(i - 1, 0)], p1 = path[i], p2 = path[i + 1], p3 = path[Math.min(i + 2, n - 1)];
  const u = (t - p1.t) / Math.max(p2.t - p1.t, 1e-6);
  const cr = (a: number, b: number, c: number, d: number) =>
    0.5 * (2 * b + (-a + c) * u + (2 * a - 5 * b + 4 * c - d) * u * u + (-a + 3 * b - 3 * c + d) * u * u * u);
  const out: any = { t };
  for (const k of ["x", "y", "z", "yaw", "pitch"] as const) out[k] = cr(p0[k], p1[k], p2[k], p3[k]);
  out.pitch = Math.max(-1.4, Math.min(1.4, out.pitch));
  return out;
}

export class TourPlayer {
  public state: "idle" | "playing" | "done" = "idle";
  public progress = 0;
  public speed = 1;
  public path: TourPoint[] = [];
  public recording: { mime: string; bytes: number; name: string } | null = null;
  public framesDrawn = 0;
  public name = "";
  private t0 = 0;
  private raf = 0;
  private skip = false;
  private overlay: HTMLElement | null = null;
  private recorder: CinemaRecorder | null = null;
  private hiddenRooms: Array<{ info: any; lids: number[] }> = [];
  private title = { main: "", sub: "" };

  constructor(private viewer: MasterplanViewer, private walk: WalkMode, private projectName: () => string) {}

  public async play(name: string, points: TourPoint[], opts: { record?: boolean } = {}): Promise<boolean> {
    if (this.state === "playing" || points.length < 2) return false;
    if (this.walk.active || this.walk.picking) await this.walk.exit();
    this.path = preparePath(points);
    this.name = name;
    const dur = this.path[this.path.length - 1].t;
    this.title = { main: name, sub: `${this.projectName()}  ·  guided walk  ·  ${fmtDur(dur / this.speed)}` };
    this.enterCinema();
    try { await (this.viewer as any).clearSelection?.(); } catch (_) { /* nothing selected */ }
    await this.hideRooms();
    this.viewer.world.camera.controls.enabled = false;
    this.recording = null;
    this.framesDrawn = 0;
    if (opts.record) {
      this.recorder = new CinemaRecorder(this.viewer, () => this.title, () => this.titleAlpha());
      this.recorder.start();
      (this.overlay!.querySelector(".tour-rec") as HTMLElement).style.display = "";
    }
    const p0 = this.path[0];
    const cam = this.viewer.world.camera.three;
    cam.position.set(p0.x, p0.y, p0.z);
    cam.up.set(0, 1, 0);
    const dir0 = new THREE.Vector3(-Math.sin(p0.yaw) * Math.cos(p0.pitch), Math.sin(p0.pitch), -Math.cos(p0.yaw) * Math.cos(p0.pitch));
    cam.lookAt(cam.position.clone().add(dir0));
    cam.updateMatrixWorld(true);
    this.state = "playing";
    this.skip = false;
    this.progress = 0;
    this.t0 = performance.now();
    this.raf = requestAnimationFrame(this.frame);
    return true;
  }

  public skipToEnd(): void {
    if (this.state === "playing") this.skip = true;
  }

  private frame = async (now: number) => {
    if (this.state !== "playing") return;
    const total = this.path[this.path.length - 1].t;
    const sec = this.skip ? total : Math.min(((now - this.t0) / 1000) * this.speed, total);
    this.progress = total > 0 ? sec / total : 1;
    const p = poseAt(this.path, sec);
    const cam = this.viewer.world.camera.three;
    cam.position.set(p.x, p.y, p.z);
    cam.up.set(0, 1, 0);
    const dir = new THREE.Vector3(-Math.sin(p.yaw) * Math.cos(p.pitch), Math.sin(p.pitch), -Math.cos(p.yaw) * Math.cos(p.pitch));
    cam.lookAt(cam.position.clone().add(dir));
    cam.updateMatrixWorld(true);
    this.updateOverlay();
    if (sec >= total) {
      await this.finish(p);
      return;
    }
    this.raf = requestAnimationFrame(this.frame);
  };

  private async finish(last: TourPoint): Promise<void> {
    this.progress = 1;
    cancelAnimationFrame(this.raf);
    if (this.recorder) {
      await new Promise((r) => setTimeout(r, 600)); // hold the last frame a moment for the video
      this.recording = await this.recorder.stop(`${this.projectName()}_${this.name}_tour`);
      this.framesDrawn = this.recorder.framesDrawn;
      this.recorder = null;
    }
    for (const r of this.hiddenRooms) await r.info.model.setVisible(r.lids, this.viewer.unitsVisible);
    this.hiddenRooms = [];
    this.exitCinema();
    this.viewer.world.camera.controls.enabled = true;
    this.state = "done";
    // continue on foot where the route ended
    await this.walk.enter(new THREE.Vector3(last.x, last.y - EYE, last.z), last.yaw);
  }

  private async hideRooms(): Promise<void> {
    this.hiddenRooms = [];
    for (const info of this.viewer.loadedModels.values()) {
      try {
        const cats = await info.model.getItemsOfCategories([/^IFCSPACE$/i]);
        const lids = Object.values(cats).flat() as number[];
        if (lids.length) {
          await info.model.setVisible(lids, false);
          this.hiddenRooms.push({ info, lids });
        }
      } catch (_) { /* model without rooms */ }
    }
    await (this.viewer.fragments.core as any).update(true);
  }

  private titleAlpha(): number {
    // the title card fades in at the start and out after a few seconds
    const sec = this.progress * (this.path[this.path.length - 1]?.t || 0);
    if (sec < 0.4) return sec / 0.4;
    if (sec < 4) return 1;
    return Math.max(0, 1 - (sec - 4) / 1.2);
  }

  private enterCinema(): void {
    document.body.classList.add("cinema");
    window.dispatchEvent(new Event("resize"));
    let o = document.getElementById("tour-overlay");
    if (!o) {
      o = document.createElement("div");
      o.id = "tour-overlay";
      o.innerHTML = `<div class="bar top"></div><div class="bar bottom"></div>
        <div class="tour-title"><div class="t1"></div><div class="t2"></div></div>
        <div class="tour-progress"><i></i></div>
        <button id="tour-skip-btn" class="app-btn app-btn-sm">Skip →</button>
        <div class="tour-rec" style="display:none">● REC</div>`;
      this.viewer.container.appendChild(o);
      o.querySelector("#tour-skip-btn")!.addEventListener("click", (e) => { e.stopPropagation(); this.skipToEnd(); });
      window.addEventListener("keydown", (e) => {
        if (this.state === "playing" && e.key === "Escape") { e.stopImmediatePropagation(); this.skipToEnd(); }
      }, true);
    }
    o.style.display = "block";
    (o.querySelector(".t1") as HTMLElement).textContent = this.title.main;
    (o.querySelector(".t2") as HTMLElement).textContent = this.title.sub;
    (o.querySelector(".tour-rec") as HTMLElement).style.display = "none";
    this.overlay = o;
  }

  private updateOverlay(): void {
    if (!this.overlay) return;
    (this.overlay.querySelector(".tour-title") as HTMLElement).style.opacity = String(this.titleAlpha());
    (this.overlay.querySelector(".tour-progress i") as HTMLElement).style.width = `${(this.progress * 100).toFixed(1)}%`;
  }

  private exitCinema(): void {
    document.body.classList.remove("cinema");
    if (this.overlay) this.overlay.style.display = "none";
    window.dispatchEvent(new Event("resize"));
  }
}

function fmtDur(s: number): string {
  const m = Math.floor(s / 60), r = Math.round(s % 60);
  return m ? `${m} min ${r ? `${r} s` : ""}`.trim() : `${r} s`;
}

export function setupTours(viewer: MasterplanViewer, walk: WalkMode, getProjectId: () => number | null,
                           canEdit: () => boolean, projectName: () => string): TourPlayer {
  const player = new TourPlayer(viewer, walk, projectName);
  const hook: any = ((window as any).__mtTours = {
    player, recordingNow: false, points: [] as TourPoint[], lastSaved: null as TourSummary | null, tours: [] as TourSummary[],
  });

  const style = document.createElement("style");
  style.textContent = `
    #tour-overlay { position: absolute; inset: 0; z-index: 50; pointer-events: none; display: none; }
    #tour-overlay .bar { position: absolute; left: 0; right: 0; height: 10%; background: #000; }
    #tour-overlay .bar.top { top: 0; } #tour-overlay .bar.bottom { bottom: 0; }
    #tour-overlay .tour-title { position: absolute; left: 5%; bottom: calc(10% + 3%); color: #fff; opacity: 0; text-shadow: 0 2px 12px rgba(0,0,0,0.7); }
    #tour-overlay .tour-title .t1 { font-size: clamp(22px, 5.5vh, 56px); font-weight: 600; }
    #tour-overlay .tour-title .t2 { font-size: clamp(12px, 2.6vh, 26px); color: #fde68a; }
    #tour-overlay .tour-progress { position: absolute; left: 0; right: 0; bottom: 10%; height: 3px; background: rgba(255,255,255,0.15); }
    #tour-overlay .tour-progress i { display: block; height: 100%; width: 0; background: #fbbf24; }
    #tour-overlay #tour-skip-btn { position: absolute; right: 2%; top: calc(10% + 12px); pointer-events: auto; }
    #tour-overlay .tour-rec { position: absolute; left: 2%; top: calc(10% + 14px); color: #f87171; font-weight: 600; font-size: 13px; }
    #walk-hud .tour-rec-btn.on { background: #b91c1c; color: #fff; }
    #tour-save-bar { position: absolute; left: 50%; top: 16px; transform: translateX(-50%); z-index: 45; display: none; gap: 6px;
      align-items: center; background: rgba(15,23,42,0.95); border: 1px solid #334155; border-radius: 10px; padding: 8px 10px; color: #e2e8f0; font-size: 12px; }
    #tour-save-bar input { width: 220px; }
    .tour-body { overflow-y: auto; font-size: 12px; color: #e2e8f0; display: flex; flex-direction: column; gap: 10px; }
    .tour-body table { width: 100%; border-collapse: collapse; }
    .tour-body th, .tour-body td { text-align: left; padding: 5px 6px; border-bottom: 1px solid #1e293b; vertical-align: middle; }
    .tour-body td.act { white-space: nowrap; text-align: right; }
    .tour-hint { color: #94a3b8; } .tour-status { color: #94a3b8; min-height: 16px; }`;
  document.head.appendChild(style);

  // ------------------------------------------------------------------ recording a route (Walk mode HUD)

  let timer = 0;
  let recStart = 0;

  const saveBar = document.createElement("div");
  saveBar.id = "tour-save-bar";
  saveBar.dataset.walkUi = "1"; // Walk mode lets clicks through to this bar (it swallows clicks on the 3D view)
  saveBar.innerHTML = `<span id="tour-save-info"></span>
    <input id="tour-name-input" class="app-text-input" maxlength="80" placeholder="Tour name, e.g. Lobby to sky garden">
    <button id="tour-save-btn" class="app-btn app-btn-sm">💾 Save tour</button>
    <button id="tour-discard-btn" class="app-btn app-btn-sm">Discard</button>`;
  viewer.container.appendChild(saveBar);
  for (const ev of ["pointerdown", "keydown", "click"]) saveBar.addEventListener(ev, (e) => e.stopPropagation());

  const recBtnLabel = () => (hook.recordingNow ? `⏹ Stop (${hook.points.length ? fmtDur(hook.points[hook.points.length - 1].t) : "0 s"})` : "⏺ Record tour");
  const refreshRecBtn = () => {
    const b = document.getElementById("tour-rec-btn");
    if (b) { b.textContent = recBtnLabel(); b.classList.toggle("on", hook.recordingNow); }
  };

  const sample = () => {
    if (!walk.active) { stopRec(); return; }
    if (hook.points.length >= MAX_POINTS) { stopRec(); return; }
    hook.points.push({ x: walk.pos.x, y: walk.pos.y, z: walk.pos.z, yaw: walk.yaw, pitch: walk.pitch, t: (performance.now() - recStart) / 1000 });
    refreshRecBtn();
  };

  function startRec() {
    if (hook.recordingNow || !walk.active) return;
    hook.points = [];
    hook.recordingNow = true;
    saveBar.style.display = "none";
    recStart = performance.now();
    sample();
    timer = window.setInterval(sample, SAMPLE_MS);
    refreshRecBtn();
  }

  function stopRec() {
    if (!hook.recordingNow) return;
    window.clearInterval(timer);
    hook.recordingNow = false;
    if (walk.active) sample0();
    refreshRecBtn();
    const pts: TourPoint[] = hook.points;
    if (pts.length >= 2) {
      const len = pts.slice(1).reduce((s, p, i) => s + Math.hypot(p.x - pts[i].x, p.y - pts[i].y, p.z - pts[i].z), 0);
      (document.getElementById("tour-save-info") as HTMLElement).textContent = `🎞️ ${fmtDur(pts[pts.length - 1].t)} · ${len.toFixed(0)} m`;
      saveBar.style.display = "flex";
      (document.getElementById("tour-name-input") as HTMLInputElement).focus();
    }
  }
  // one last sample at the moment Stop is pressed (so the route ends exactly where the walker stopped)
  function sample0() {
    hook.points.push({ x: walk.pos.x, y: walk.pos.y, z: walk.pos.z, yaw: walk.yaw, pitch: walk.pitch, t: (performance.now() - recStart) / 1000 });
  }

  walk.hudExtras.push((hud) => {
    if (!canEdit()) return;
    const b = document.createElement("button");
    b.id = "tour-rec-btn";
    b.className = "app-btn app-btn-sm tour-rec-btn";
    b.title = "Record this walk as a guided tour (replay it later as a cinematic walk-through or MP4)";
    b.addEventListener("click", (e) => { e.stopPropagation(); if (hook.recordingNow) stopRec(); else startRec(); });
    hud.insertBefore(b, hud.querySelector("#walk-exit-btn"));
    refreshRecBtn();
  });

  async function saveTour() {
    const pid = getProjectId();
    const input = document.getElementById("tour-name-input") as HTMLInputElement;
    const info = document.getElementById("tour-save-info") as HTMLElement;
    const name = input.value.trim();
    if (!name) { input.focus(); info.textContent = "Give the tour a name"; return; }
    if (!pid) return;
    const r = await fetch(`/api/projects/${pid}/tours`, {
      method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ name, points: hook.points.map((p: TourPoint) => ({ ...p, t: Math.round(p.t * 1000) / 1000 })) }),
    });
    if (!r.ok) { info.textContent = await apiErrorMessage(r, "Saving failed"); return; }
    hook.lastSaved = await r.json();
    input.value = "";
    saveBar.style.display = "none";
    hook.points = [];
    if (modal.style.display !== "none") await loadList();
    toast(`Tour “${hook.lastSaved.name}” saved · View ▾ → 🎞️ Tours`);
  }
  saveBar.querySelector("#tour-save-btn")!.addEventListener("click", saveTour);
  saveBar.querySelector("#tour-name-input")!.addEventListener("keydown", (e) => { if ((e as KeyboardEvent).key === "Enter") saveTour(); });
  saveBar.querySelector("#tour-discard-btn")!.addEventListener("click", () => { saveBar.style.display = "none"; hook.points = []; });

  function toast(msg: string) {
    const i = document.getElementById("tour-save-info");
    saveBar.style.display = "flex";
    saveBar.querySelectorAll<HTMLElement>("input,button").forEach((x) => (x.style.display = "none"));
    if (i) i.textContent = msg;
    setTimeout(() => {
      saveBar.style.display = "none";
      saveBar.querySelectorAll<HTMLElement>("input,button").forEach((x) => (x.style.display = ""));
    }, 3500);
  }

  // ------------------------------------------------------------------ tours list (View ▾ → 🎞️ Tours)

  const menu = document.getElementById("menu-view-panel");
  const btn = document.createElement("button");
  btn.id = "toggle-tours-menu-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Guided walk tours: replay recorded walks as cinematic walk-throughs or MP4 videos";
  btn.textContent = "🎞️ Tours";
  if (menu && !document.getElementById("toggle-tours-menu-btn")) menu.appendChild(btn);

  const modal = document.createElement("div");
  modal.id = "tours-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 720px; max-height: 80vh; display: flex; flex-direction: column;">
      <div class="modal-header">
        <span style="font-weight: 600; font-size: 15px; color: #fff;">🎞️ Guided walk tours</span>
        <button id="close-tours-btn" class="modal-close-btn">×</button>
      </div>
      <div class="modal-body tour-body">
        <div class="tour-hint" id="tour-hint"></div>
        <div id="tour-status" class="tour-status"></div>
        <div id="tour-list"></div>
      </div>
    </div>`;
  document.body.appendChild(modal);
  const close = () => (modal.style.display = "none");
  modal.querySelector("#close-tours-btn")!.addEventListener("click", close);
  modal.addEventListener("click", (e) => { if (e.target === modal) close(); });

  async function loadList() {
    const pid = getProjectId();
    const st = document.getElementById("tour-status") as HTMLElement;
    const list = document.getElementById("tour-list") as HTMLElement;
    (document.getElementById("tour-hint") as HTMLElement).textContent = canEdit()
      ? "To record a tour: 🚶 Walk, press ⏺ Record tour, walk the route, press ⏹ Stop and name it."
      : "Tours are recorded by editors in Walk mode.";
    if (!pid) { st.textContent = "Open a project first."; list.innerHTML = ""; return; }
    st.textContent = "Loading…";
    const r = await fetch(`/api/projects/${pid}/tours`, { headers: getAuthHeaders() });
    if (!r.ok) { st.textContent = await apiErrorMessage(r, "Could not load tours"); return; }
    hook.tours = (await r.json()).tours as TourSummary[];
    st.textContent = hook.tours.length ? "" : "No tours yet.";
    list.innerHTML = hook.tours.length ? `<table><thead><tr><th>Tour</th><th>Length</th><th>Recorded</th><th></th></tr></thead><tbody>${
      hook.tours.map((t: TourSummary) => `<tr data-id="${esc(t.id)}"><td><b>${esc(t.name)}</b></td>
        <td>${fmtDur(t.duration_s)} · ${t.length_m.toFixed(0)} m</td>
        <td>${esc((t.created_at || "").slice(0, 16).replace("T", " "))}${t.created_by ? ` · ${esc(t.created_by)}` : ""}</td>
        <td class="act"><button class="app-btn app-btn-sm tour-play">▶ Play</button>
        <button class="app-btn app-btn-sm tour-video" title="Play and save as a video file on this computer">🎥 Video</button>
        ${canEdit() ? `<button class="app-btn app-btn-sm tour-del" title="Delete this tour">🗑</button>` : ""}</td></tr>`).join("")
    }</tbody></table>` : "";
    list.querySelectorAll<HTMLButtonElement>(".tour-play, .tour-video").forEach((b) => b.addEventListener("click", () => {
      const id = b.closest("tr")!.getAttribute("data-id")!;
      playTour(id, b.classList.contains("tour-video"));
    }));
    list.querySelectorAll<HTMLButtonElement>(".tour-del").forEach((b) => b.addEventListener("click", async () => {
      const tr = b.closest("tr")!;
      if (b.dataset.sure !== "1") { b.dataset.sure = "1"; b.textContent = "Delete?"; return; } // two-step, no browser dialog
      const r2 = await fetch(`/api/projects/${pid}/tours/${tr.getAttribute("data-id")}`, { method: "DELETE", headers: getAuthHeaders() });
      if (!r2.ok) { st.textContent = await apiErrorMessage(r2, "Delete failed"); return; }
      await loadList();
    }));
  }

  async function playTour(id: string, record: boolean): Promise<boolean> {
    const pid = getProjectId();
    if (!pid) return false;
    const r = await fetch(`/api/projects/${pid}/tours/${encodeURIComponent(id)}`, { headers: getAuthHeaders() });
    if (!r.ok) { (document.getElementById("tour-status") as HTMLElement).textContent = await apiErrorMessage(r, "Could not load the tour"); return false; }
    const t = await r.json();
    close();
    return player.play(t.name, t.points, { record });
  }
  hook.playTour = playTour;
  hook.startRec = startRec;
  hook.stopRec = stopRec;
  hook.loadList = loadList;

  btn.addEventListener("click", async () => {
    modal.style.display = "flex";
    await loadList();
  });
  return player;
}

/**
 * 4D + 5D Construction Film (Item 3 of Q1 plan).
 * One-click time-lapse playback and MP4/WebM recording of the build month-by-month,
 * from an aerial camera slowly orbiting the masterplan:
 * - Elements appear in programme order (complete = solid, in progress = amber, not started = ghost/hidden).
 * - A caption bar shows the month, % complete (planned vs actual) and, for editor/admin only,
 *   cumulative cost from the C3 cash flow (viewer gets 403, so no cost line).
 * - CinemaRecorder burns letterbox bars and title into video.
 * - Esc / Skip stops and restores camera, colors, and controls.
 */
import * as THREE from "three";
import { apiErrorMessage, getAuthHeaders } from "./api";
import { CinemaRecorder, type Title } from "./recorder";
import type { MasterplanViewer as Viewer } from "./viewer";
import { activityStatus } from "./progress";

export interface Activity {
  activity_id: string;
  name: string;
  building: string;
  level: string;
  category: string;
  planned_start: string;
  planned_finish: string;
  actual_start: string | null;
  actual_finish: string | null;
  percent_complete: number | null;
  linked_count: number;
}

export interface Programme {
  imported: boolean;
  filename?: string;
  data_date?: string;
  imported_at?: string;
  activities: Activity[];
}

export interface FilmOptions {
  monthsPerSecond: number; // 0.5, 1, 2
  mode: "planned" | "actual";
  startMonth: string; // "YYYY-MM"
  endMonth: string; // "YYYY-MM"
  record?: boolean;
  previewProgramme?: { activities: Activity[]; links: Record<string, Record<string, string[]>>; data_date?: string };
}

/** Compute month range array from "YYYY-MM" to "YYYY-MM" inclusive. */
export function monthRange(startMonth: string, endMonth: string): string[] {
  if (!startMonth || !endMonth) return [];
  const [startY, startM] = startMonth.split("-").map(Number);
  const [endY, endM] = endMonth.split("-").map(Number);
  if (isNaN(startY) || isNaN(startM) || isNaN(endY) || isNaN(endM)) return [];
  const months: string[] = [];
  let curY = startY;
  let curM = startM;
  while (curY < endY || (curY === endY && curM <= endM)) {
    months.push(`${curY}-${String(curM).padStart(2, "0")}`);
    curM++;
    if (curM > 12) {
      curM = 1;
      curY++;
    }
  }
  return months;
}

/** Returns the ISO date "YYYY-MM-DD" of the last calendar day in that month. */
export function lastDayOfMonth(yearMonth: string): string {
  const [y, m] = yearMonth.split("-").map(Number);
  const d = new Date(Date.UTC(y, m, 0));
  return d.toISOString().slice(0, 10);
}

/** Format title caption for the film overlay and burnt-in recording bars. */
export function formatFilmCaption(
  month: string,
  overall: { planned_pct: number; actual_pct: number | null },
  _mode: "planned" | "actual",
  cost?: { amount: number; currency: string } | null,
  projectName?: string
): Title {
  const plannedVal = typeof overall?.planned_pct === "number" && isFinite(overall.planned_pct) ? overall.planned_pct : 0;
  const actualStr = overall?.actual_pct !== null && overall?.actual_pct !== undefined && isFinite(overall.actual_pct)
    ? `${overall.actual_pct.toFixed(1)}%`
    : "N/A";
  const main = `${month} · Planned ${plannedVal.toFixed(1)}% · Actual ${actualStr}`;

  let sub = projectName || "";
  if (cost && typeof cost.amount === "number" && isFinite(cost.amount)) {
    const formatted = Math.round(cost.amount).toLocaleString("en-US");
    sub = `Cumulative Cost: ${cost.currency} ${formatted}`;
  }
  return { main, sub };
}

export class ConstructionFilm {
  private active = false;
  private recorder: CinemaRecorder | null = null;
  private currentTitle: Title = { main: "", sub: "" };
  private cancelRequested = false;
  private overlay: HTMLElement | null = null;
  private savedCameraPos: { x: number; y: number; z: number; targetX: number; targetY: number; targetZ: number } | null = null;

  constructor(
    private viewer: Viewer,
    private getProjectId: () => number | null,
    private getProjectName: () => string
  ) {}

  public get isPlaying(): boolean {
    return this.active;
  }

  public stop(): void {
    if (this.active) {
      this.cancelRequested = true;
    }
  }

  /** Run the construction film with specified options. */
  public async play(opts: FilmOptions): Promise<{ completed: boolean; framesDrawn: number; recording?: any }> {
    const pid = this.getProjectId();
    if (!pid) return { completed: false, framesDrawn: 0 };
    if (this.active) return { completed: false, framesDrawn: 0 };

    this.active = true;
    this.cancelRequested = false;

    // 1. Programme data (from preview or saved DB programme)
    let progActivities: Activity[] = [];
    let progLinks: Record<string, Record<string, string[]>> = {};
    let dataDate = "";

    if (opts.previewProgramme) {
      progActivities = opts.previewProgramme.activities;
      progLinks = opts.previewProgramme.links;
      dataDate = opts.previewProgramme.data_date || "";
    } else {
      const progRes = await fetch(`/api/projects/${pid}/programme`, { headers: getAuthHeaders() });
      if (!progRes.ok) {
        this.active = false;
        throw new Error(await apiErrorMessage(progRes, "Could not load construction programme"));
      }
      const prog: Programme = await progRes.json();
      if (!prog.imported || !prog.activities.length) {
        this.active = false;
        throw new Error("Import a programme in Construction 4D first");
      }
      progActivities = prog.activities;
      dataDate = prog.data_date || "";

      const linksRes = await fetch(`/api/projects/${pid}/programme/links`, { headers: getAuthHeaders() });
      if (!linksRes.ok) {
        this.active = false;
        throw new Error(await apiErrorMessage(linksRes, "Could not load programme element links"));
      }
      const linksData = await linksRes.json();
      progLinks = linksData.links || {};
    }

    // 5D cash flow (editor/admin only; viewer gets 403 -> costMap remains null)
    let costMap: Record<string, { amount: number; currency: string }> | null = null;
    try {
      const costRes = await fetch(`/api/projects/${pid}/cost/cashflow`, { headers: getAuthHeaders() });
      if (costRes.ok) {
        const cashflow = await costRes.json();
        costMap = {};
        const curr = cashflow.currency || "AED";
        for (const item of cashflow.months || []) {
          const cum = opts.mode === "actual" && item.earned_cum !== null ? item.earned_cum : item.planned_cum;
          costMap[item.month] = { amount: cum, currency: curr };
        }
      }
    } catch {
      costMap = null;
    }

    // 2. Prepare 3D elements in viewer
    await this.viewer.prepareProgress(progLinks);

    // Save initial camera view
    try {
      const cam = this.viewer.world.camera.three;
      const target = new THREE.Vector3();
      const pos = new THREE.Vector3();
      if (typeof (this.viewer.world.camera.controls as any).getPosition === "function") {
        (this.viewer.world.camera.controls as any).getPosition(pos);
      } else {
        pos.copy(cam.position);
      }
      (this.viewer.world.camera.controls as any).getTarget(target);
      this.savedCameraPos = {
        x: pos.x,
        y: pos.y,
        z: pos.z,
        targetX: target.x,
        targetY: target.y,
        targetZ: target.z,
      };
    } catch {
      this.savedCameraPos = null;
    }

    // Enter cinema mode
    document.body.classList.add("cinema");
    this.viewer.world.camera.controls.enabled = false;
    this.ensureOverlay();
    if (this.overlay) this.overlay.style.display = "block";

    // Setup recorder if requested
    if (opts.record) {
      this.recorder = new CinemaRecorder(this.viewer, () => this.currentTitle, () => 1);
      this.recorder.start();
      const recInd = this.overlay?.querySelector(".film-rec") as HTMLElement | null;
      if (recInd) recInd.style.display = "block";
    }

    // Key escape listener
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        this.cancelRequested = true;
      }
    };
    window.addEventListener("keydown", onKeyDown);

    // Masterplan bounding box for aerial orbit
    const bounds = this.viewer.getCombinedBounds();
    const center = new THREE.Vector3();
    const sphere = new THREE.Sphere();
    if (!bounds.isEmpty()) {
      bounds.getCenter(center);
      bounds.getBoundingSphere(sphere);
    } else {
      sphere.radius = 100;
    }
    const orbitDist = Math.max(sphere.radius * 2.2, 120);
    const orbitAlt = center.y + Math.max(sphere.radius * 0.95, 65);
    const startAngle = Math.PI / 4;
    const totalSweep = Math.PI / 3; // 60 degree orbit sweep

    const months = monthRange(opts.startMonth, opts.endMonth);
    const totalMonths = months.length;
    const stepDurationMs = Math.max(100, Math.round(1000 / opts.monthsPerSecond));

    const DAY = 86_400_000;
    const dataDay = dataDate ? Math.round(Date.parse(dataDate + "T00:00:00Z") / DAY) : Math.round(Date.now() / DAY);
    let framesDrawn = 0;
    let recordingResult: any = undefined;

    // Register test hook
    const hook: any = ((window as any).__mtFilm = {
      state: "playing",
      currentMonth: months[0] || "",
      progress: 0,
      totalMonths,
      lastOverall: { planned_pct: 0, actual_pct: 0 },
      hasCost: costMap !== null,
      recording: !!opts.record,
      recordingResult: null,
      framesDrawn: 0,
      completed: false,
    });

    try {
      for (let i = 0; i < totalMonths; i++) {
        if (this.cancelRequested) break;

        const m = months[i];
        hook.currentMonth = m;
        hook.progress = +(i / Math.max(1, totalMonths - 1)).toFixed(2);

        const targetDate = lastDayOfMonth(m);
        const dayNum = Math.round(Date.parse(targetDate + "T00:00:00Z") / DAY);

        // Fetch official status or compute locally
        let overall = { planned_pct: 0, actual_pct: null as number | null };
        let statusMap: Record<string, string> = {};

        try {
          const stRes = await fetch(`/api/projects/${pid}/programme/status?date=${targetDate}&mode=${opts.mode}`, {
            headers: getAuthHeaders(),
          });
          if (stRes.ok) {
            const stData = await stRes.json();
            overall = stData.overall || overall;
            statusMap = stData.activities || {};
          } else {
            throw new Error();
          }
        } catch {
          // Fallback / preview: local computation using exported activityStatus
          let compCount = 0;
          for (const act of progActivities) {
            const st = activityStatus(act, dayNum, opts.mode, dataDay);
            statusMap[act.activity_id] = st;
            if (st === "complete") compCount++;
          }
          const pct = progActivities.length ? +(compCount / progActivities.length * 100).toFixed(1) : 0;
          overall = { planned_pct: pct, actual_pct: opts.mode === "actual" ? pct : null };
        }

        hook.lastOverall = overall;

        // Batch apply colors
        await this.viewer.applyProgressColors(statusMap);

        // Update captions
        const costInfo = costMap ? costMap[m] : null;
        this.currentTitle = formatFilmCaption(m, overall, opts.mode, costInfo, this.getProjectName());
        this.updateOverlay(m, overall, costInfo, i / totalMonths);

        // Camera orbit interpolation for this month step
        const stepStart = performance.now();
        const t0Norm = i / totalMonths;
        const t1Norm = (i + 1) / totalMonths;

        while (performance.now() - stepStart < stepDurationMs) {
          if (this.cancelRequested) break;
          const elapsed = performance.now() - stepStart;
          const frac = Math.min(1, elapsed / stepDurationMs);
          const currentT = t0Norm + frac * (t1Norm - t0Norm);
          const angle = startAngle + currentT * totalSweep;
          const camX = center.x + orbitDist * Math.cos(angle);
          const camZ = center.z + orbitDist * Math.sin(angle);
          await this.viewer.world.camera.controls.setLookAt(camX, orbitAlt, camZ, center.x, center.y, center.z, false);
          this.viewer.world.camera.three.updateMatrixWorld(true);
          await (this.viewer.fragments.core as any).update(true);
          framesDrawn++;
          hook.framesDrawn = framesDrawn;
          await new Promise((r) => requestAnimationFrame(r));
        }
      }

      // If finished naturally, hold final frame briefly
      if (!this.cancelRequested) {
        hook.progress = 1.0;
        hook.completed = true;
        await new Promise((r) => setTimeout(r, 600));
      }

      // Stop recording if active
      if (this.recorder) {
        recordingResult = await this.recorder.stop(`${this.getProjectName()}_construction_film`);
        this.recorder = null;
        hook.recordingResult = recordingResult;
      }
    } finally {
      window.removeEventListener("keydown", onKeyDown);

      // Restore camera controls
      this.viewer.world.camera.controls.enabled = true;
      if (this.savedCameraPos) {
        await this.viewer.world.camera.controls.setLookAt(
          this.savedCameraPos.x,
          this.savedCameraPos.y,
          this.savedCameraPos.z,
          this.savedCameraPos.targetX,
          this.savedCameraPos.targetY,
          this.savedCameraPos.targetZ,
          false
        );
      }

      // Clear progress colors
      if (this.viewer.isProgressActive) {
        await this.viewer.clearProgressColors();
      }

      // Clean up cinema mode & overlay
      document.body.classList.remove("cinema");
      if (this.overlay) this.overlay.style.display = "none";
      const recInd = this.overlay?.querySelector(".film-rec") as HTMLElement | null;
      if (recInd) recInd.style.display = "none";

      this.active = false;
      hook.state = "idle";
    }

    return { completed: !this.cancelRequested, framesDrawn, recording: recordingResult };
  }

  private ensureOverlay(): void {
    if (this.overlay) return;
    const el = document.createElement("div");
    el.id = "film-overlay";
    el.style.cssText = `
      position: fixed; inset: 0; z-index: 100; pointer-events: none; display: none; font-family: system-ui, sans-serif;
    `;
    el.innerHTML = `
      <div style="position: absolute; top: 0; left: 0; right: 0; height: 10%; background: #000;"></div>
      <div style="position: absolute; bottom: 0; left: 0; right: 0; height: 10%; background: #000;"></div>
      <div class="film-rec" style="position: absolute; top: calc(10% + 12px); left: 20px; color: #ef4444; font-weight: 700; font-size: 13px; display: none;">● REC</div>
      <div style="position: absolute; left: 5%; bottom: calc(10% + 16px); color: #fff; text-shadow: 0 2px 10px rgba(0,0,0,0.8);">
        <div id="film-caption-main" style="font-size: clamp(18px, 4vh, 32px); font-weight: 600;"></div>
        <div id="film-caption-sub" style="font-size: clamp(12px, 2.2vh, 20px); color: #fde68a; margin-top: 4px;"></div>
      </div>
      <div style="position: absolute; bottom: 10%; left: 0; right: 0; height: 4px; background: rgba(255,255,255,0.2);">
        <div id="film-progress-fill" style="height: 100%; width: 0%; background: #fbbf24; transition: width 0.2s;"></div>
      </div>
      <button id="film-skip-btn" style="position: absolute; right: 24px; bottom: calc(10% + 14px); pointer-events: auto; background: rgba(15,23,42,0.85); color: #f8fafc; border: 1px solid #475569; padding: 6px 14px; border-radius: 6px; font-size: 13px; cursor: pointer;">Skip [Esc]</button>
    `;
    document.body.appendChild(el);
    this.overlay = el;

    el.querySelector("#film-skip-btn")?.addEventListener("click", () => {
      this.cancelRequested = true;
    });
  }

  private updateOverlay(
    month: string,
    overall: { planned_pct: number; actual_pct: number | null },
    cost: { amount: number; currency: string } | null,
    progressFrac: number
  ): void {
    if (!this.overlay) return;
    const mainEl = this.overlay.querySelector("#film-caption-main");
    const subEl = this.overlay.querySelector("#film-caption-sub");
    const fillEl = this.overlay.querySelector("#film-progress-fill") as HTMLElement | null;

    const cap = formatFilmCaption(month, overall, "planned", cost, this.getProjectName());
    if (mainEl) mainEl.textContent = cap.main;
    if (subEl) subEl.textContent = cap.sub;
    if (fillEl) fillEl.style.width = `${Math.min(100, Math.round(progressFrac * 100))}%`;
  }
}

/** Setup the Construction Film menu item and dialog in the web UI. */
export function setupConstructionFilm(
  viewer: Viewer,
  getProjectId: () => number | null,
  _getRole: () => string | null,
  getProjectName: () => string,
  _authEnabled: () => boolean,
  showStatusPill: (msg: string, timeout?: number) => void
) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-film-menu-btn")) return;

  const btn = document.createElement("button");
  btn.id = "toggle-film-menu-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "4D + 5D construction film: time-lapse progress and cost";
  btn.textContent = "🎬 Construction film";
  menu.appendChild(btn);

  const film = new ConstructionFilm(viewer, getProjectId, getProjectName);
  (window as any).__filmInstance = film;

  const updateTitle = async () => {
    const pid = getProjectId();
    if (!pid) return;
    try {
      const r = await fetch(`/api/projects/${pid}/programme`, { headers: getAuthHeaders() });
      if (r.ok) {
        const data: Programme = await r.json();
        if (data.imported && data.activities?.length) {
          btn.title = "4D + 5D construction film: time-lapse progress and cost";
          return;
        }
      }
    } catch {}
    btn.title = "Import a programme in Construction 4D first";
  };
  btn.addEventListener("mouseenter", updateTitle);

  // Create options modal
  const modal = document.createElement("div");
  modal.id = "film-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 460px;">
      <div class="modal-header">
        <span style="font-weight: 600; font-size: 15px; color: #fff;">🎬 Construction Film (4D + 5D)</span>
        <button id="close-film-btn" class="modal-close-btn">×</button>
      </div>
      <div class="modal-body" style="display: flex; flex-direction: column; gap: 14px; margin-top: 10px;">
        <div style="font-size: 12px; color: #94a3b8; line-height: 1.4;">
          Play or record an aerial time-lapse of the construction masterplan month by month with progress and cost.
        </div>
        <div style="display: flex; flex-direction: column; gap: 6px;">
          <label style="font-size: 12px; color: #cbd5e1;">Pacing (months / second):</label>
          <select id="film-speed-select" class="app-select">
            <option value="0.5">0.5 months / sec (slow)</option>
            <option value="1" selected>1.0 month / sec (standard)</option>
            <option value="2">2.0 months / sec (fast)</option>
          </select>
        </div>
        <div style="display: flex; flex-direction: column; gap: 6px;">
          <label style="font-size: 12px; color: #cbd5e1;">Progress sequence:</label>
          <select id="film-mode-select" class="app-select">
            <option value="planned" selected>Planned schedule</option>
            <option value="actual">Actual progress</option>
          </select>
        </div>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
          <div style="display: flex; flex-direction: column; gap: 6px;">
            <label style="font-size: 12px; color: #cbd5e1;">Start month:</label>
            <select id="film-start-month" class="app-select"></select>
          </div>
          <div style="display: flex; flex-direction: column; gap: 6px;">
            <label style="font-size: 12px; color: #cbd5e1;">End month:</label>
            <select id="film-end-month" class="app-select"></select>
          </div>
        </div>
        <div style="display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px;">
          <button id="film-cancel-btn" class="app-btn">Cancel</button>
          <button id="film-record-btn" class="app-btn" style="background: #1e3a8a; border-color: #3b82f6;">🎥 Record</button>
          <button id="film-play-btn" class="app-btn app-btn-primary">▶ Play film</button>
        </div>
      </div>
    </div>
  `;
  document.body.appendChild(modal);

  const closeModal = () => (modal.style.display = "none");
  modal.querySelector("#close-film-btn")?.addEventListener("click", closeModal);
  modal.querySelector("#film-cancel-btn")?.addEventListener("click", closeModal);

  btn.addEventListener("click", async () => {
    const pid = getProjectId();
    if (!pid) return;

    // Check if programme exists
    try {
      const r = await fetch(`/api/projects/${pid}/programme`, { headers: getAuthHeaders() });
      if (!r.ok) {
        showStatusPill("Import a programme in Construction 4D first", 4000);
        return;
      }
      const data: Programme = await r.json();
      if (!data.imported || !data.activities || !data.activities.length) {
        showStatusPill("Import a programme in Construction 4D first", 4000);
        return;
      }

      // Populate month options
      const starts = data.activities.map((a) => (a.planned_start || "").slice(0, 7)).filter(Boolean);
      const ends = data.activities.map((a) => (a.planned_finish || "").slice(0, 7)).filter(Boolean);
      starts.sort();
      ends.sort();

      const minMonth = starts[0] || new Date().toISOString().slice(0, 7);
      const maxMonth = ends[ends.length - 1] || minMonth;
      const allMonths = monthRange(minMonth, maxMonth);

      const startSel = modal.querySelector("#film-start-month") as HTMLSelectElement;
      const endSel = modal.querySelector("#film-end-month") as HTMLSelectElement;

      startSel.innerHTML = allMonths.map((m) => `<option value="${m}">${m}</option>`).join("");
      endSel.innerHTML = allMonths.map((m) => `<option value="${m}">${m}</option>`).join("");

      startSel.value = minMonth;
      endSel.value = maxMonth;

      modal.style.display = "flex";
    } catch {
      showStatusPill("Import a programme in Construction 4D first", 4000);
    }
  });

  const runWithDialog = async (record: boolean) => {
    closeModal();
    const speed = Number((modal.querySelector("#film-speed-select") as HTMLSelectElement).value) || 1;
    const mode = (modal.querySelector("#film-mode-select") as HTMLSelectElement).value as "planned" | "actual";
    const startM = (modal.querySelector("#film-start-month") as HTMLSelectElement).value;
    const endM = (modal.querySelector("#film-end-month") as HTMLSelectElement).value;

    try {
      await film.play({
        monthsPerSecond: speed,
        mode,
        startMonth: startM,
        endMonth: endM,
        record,
      });
    } catch (err: any) {
      showStatusPill(err.message || "Failed to run construction film", 4000);
    }
  };

  modal.querySelector("#film-play-btn")?.addEventListener("click", () => runWithDialog(false));
  modal.querySelector("#film-record-btn")?.addEventListener("click", () => runWithDialog(true));
}

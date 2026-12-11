/**
 * T-016: Viewer Render button & panel UI.
 *
 * Lightweight module imported by main.ts. Lazily imports `./render_engine` (which brings
 * in `three-gpu-pathtracer`) only when a render is started, keeping the normal viewer bundle small.
 */
import * as THREE from "three";
import { getProjectLocation } from "./api";
import { t } from "./i18n";
import type { MasterplanViewer } from "./viewer";
import type { ExtractableFragmentModel } from "./render_materials";
import type { ActivePathTraceJob, PathTraceProgress, PathTraceResult, SkyMode } from "./render_engine";

export type RenderQualityKey = "draft" | "good" | "best";
export type RenderSizeKey = "viewport" | "1080p" | "4k";

const QUALITY_SAMPLES: Record<RenderQualityKey, number> = {
  draft: 64,
  good: 256,
  best: 1024,
};

function formatTimeMinutes(minutes: number): string {
  const m = Math.max(0, Math.min(1439, Math.round(minutes)));
  const hh = Math.floor(m / 60);
  const mm = m % 60;
  return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
}

function formatDuration(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms)) return "estimating…";
  const sec = Math.max(0, Math.round(ms / 1000));
  if (sec < 60) return `${sec}s`;
  const min = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${min}m ${rem}s`;
}

function isMobileViewport(): boolean {
  return typeof window !== "undefined" && window.innerWidth <= 768;
}

function resolveSize(
  sizeKey: RenderSizeKey,
  viewerCanvas: HTMLCanvasElement,
  custom?: { width?: number; height?: number }
): { width: number; height: number } {
  if (custom?.width && custom?.height) {
    return { width: Math.round(custom.width), height: Math.round(custom.height) };
  }
  if (sizeKey === "1080p") return { width: 1920, height: 1080 };
  if (sizeKey === "4k") return { width: 3840, height: 2160 };
  const rect = viewerCanvas.getBoundingClientRect();
  const w = Math.max(320, Math.round(rect.width || viewerCanvas.width || 1280));
  const h = Math.max(180, Math.round(rect.height || viewerCanvas.height || 720));
  return { width: w, height: h };
}

function buildModelAdapters(viewer: MasterplanViewer): ExtractableFragmentModel[] {
  const out: ExtractableFragmentModel[] = [];
  for (const [modelId, info] of viewer.loadedModels.entries()) {
    const model = info.model;
    if (!model || !model.object) continue;
    model.object.updateMatrixWorld(true);
    out.push({
      modelId,
      visible: model.object.visible !== false,
      matrixWorld: model.object.matrixWorld.clone(),
      getItemsIdsWithGeometry: () => model.getItemsIdsWithGeometry(),
      getVisible: (ids) => model.getVisible(ids),
      getItemsWithGeometryCategories: () => model.getItemsWithGeometryCategories(),
      getItemsMaterialDefinition: (ids) => model.getItemsMaterialDefinition(ids),
      getItemsGeometry: (ids) => model.getItemsGeometry(ids) as any,
    });
  }
  return out;
}

function buildSectionPlane(viewer: MasterplanViewer): THREE.Plane | null {
  const sp = viewer.activeSectionPlane;
  if (!sp || !sp.enabled) return null;
  const normal = new THREE.Vector3(sp.normal.x, sp.normal.y, sp.normal.z).normalize();
  const point = new THREE.Vector3(sp.point.x, sp.point.y, sp.point.z);
  return new THREE.Plane().setFromNormalAndCoplanarPoint(normal, point);
}

export function setupRenderPanel(
  viewer: MasterplanViewer,
  getProjectId: () => number | null
): void {
  const viewerContainer = document.getElementById("viewer-container");
  if (!viewerContainer || document.getElementById("render-panel")) return;

  // 1. Viewer toolbar "Render" button (floating top-right inside #viewer-container)
  const toolbarBtn = document.createElement("button");
  toolbarBtn.id = "toggle-render-btn";
  toolbarBtn.type = "button";
  toolbarBtn.className = "app-btn app-btn-sm";
  toolbarBtn.title = "High-quality path-traced still render (in-browser, no data leaves your device)";
  toolbarBtn.innerHTML = `🎨 <span data-i18n="viewer.renderBtn">${t("viewer.renderBtn")}</span>`;
  toolbarBtn.style.cssText = `
    position: absolute;
    top: 12px;
    inset-inline-end: 12px;
    z-index: 25;
    background: rgba(15, 23, 42, 0.88);
    backdrop-filter: blur(8px);
    border: 1px solid rgba(148, 163, 184, 0.35);
    color: #f8fafc;
    font-weight: 600;
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.35);
  `;
  viewerContainer.appendChild(toolbarBtn);

  // Also add an entry inside View ▾ menu right after Screenshot
  const viewMenu = document.getElementById("menu-view-panel");
  if (viewMenu && !document.getElementById("toggle-render-menu-btn")) {
    const menuBtn = document.createElement("button");
    menuBtn.id = "toggle-render-menu-btn";
    menuBtn.type = "button";
    menuBtn.className = "app-btn menu-item";
    menuBtn.setAttribute("role", "menuitem");
    menuBtn.title = "High-quality path-traced still render";
    menuBtn.textContent = "🎨 Render still";
    viewMenu.appendChild(menuBtn);
    menuBtn.addEventListener("click", () => openPanel());
  }

  // 2. Render Panel (docked floating card on document.body so #viewer-container keeps a single 3D <canvas>)
  const panel = document.createElement("div");
  panel.id = "render-panel";
  panel.style.cssText = `
    display: none;
    position: fixed;
    top: 108px;
    right: 16px;
    width: min(400px, calc(100vw - 24px));
    max-height: calc(100vh - 124px);
    background: rgba(15, 23, 42, 0.96);
    backdrop-filter: blur(12px);
    border: 1px solid rgba(148, 163, 184, 0.25);
    border-radius: 10px;
    box-shadow: 0 14px 36px rgba(0, 0, 0, 0.65);
    z-index: 80;
    color: #f8fafc;
    font-size: 12px;
    flex-direction: column;
    overflow: hidden;
  `;

  panel.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 14px;background:rgba(30,41,59,0.9);border-bottom:1px solid rgba(255,255,255,0.1);">
      <span style="font-weight:600;font-size:13px;">🎨 Render Still Image</span>
      <button id="close-render-panel-btn" type="button" class="modal-close-btn" aria-label="Close render panel" style="background:none;border:none;color:#cbd5e1;font-size:18px;cursor:pointer;line-height:1;">×</button>
    </div>

    <div style="padding:12px 14px;overflow-y:auto;display:flex;flex-direction:column;gap:10px;">
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
        <div>
          <label for="render-quality-select" style="display:block;font-size:11px;color:#94a3b8;margin-bottom:3px;">Quality</label>
          <select id="render-quality-select" class="app-select" style="width:100%;box-sizing:border-box;">
            <option value="draft">Draft (64 samples)</option>
            <option value="good">Good (256 samples)</option>
            <option value="best">Best (1024 samples)</option>
          </select>
        </div>
        <div>
          <label for="render-size-select" style="display:block;font-size:11px;color:#94a3b8;margin-bottom:3px;">Output size</label>
          <select id="render-size-select" class="app-select" style="width:100%;box-sizing:border-box;">
            <option value="viewport">Viewport</option>
            <option value="1080p">1920 × 1080</option>
            <option value="4k">3840 × 2160</option>
          </select>
        </div>
      </div>

      <div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:3px;">
          <label for="render-sun-slider" style="font-size:11px;color:#94a3b8;">Sun time (local)</label>
          <span id="render-sun-time-label" style="font-family:monospace;font-size:11px;color:#e2e8f0;">14:30</span>
        </div>
        <input id="render-sun-slider" type="range" min="300" max="1200" step="15" value="870" style="width:100%;" />
      </div>

      <div>
        <label for="render-sky-select" style="display:block;font-size:11px;color:#94a3b8;margin-bottom:3px;">Sky</label>
        <select id="render-sky-select" class="app-select" style="width:100%;box-sizing:border-box;">
          <option value="procedural">Procedural sky (sun-aligned)</option>
          <option value="hdri">HDRI — Partly Cloudy Sky (local CC0 2K)</option>
        </select>
      </div>

      <div style="display:flex;gap:8px;align-items:center;">
        <button id="render-start-btn" type="button" class="app-btn app-btn-primary" style="flex:1;">Start Render</button>
        <button id="render-cancel-btn" type="button" class="app-btn" disabled style="background:#7f1d1d;border-color:#991b1b;">Cancel</button>
        <button id="render-download-btn" type="button" class="app-btn" disabled>Download PNG</button>
      </div>

      <div id="render-progress-wrap" style="display:none;flex-direction:column;gap:4px;">
        <div style="display:flex;justify-content:space-between;font-size:11px;color:#cbd5e1;">
          <span id="render-status-text">Ready</span>
          <span id="render-eta-text"></span>
        </div>
        <div style="height:6px;background:#1e293b;border-radius:4px;overflow:hidden;">
          <div id="render-progress-bar" style="height:100%;width:0%;background:linear-gradient(90deg,#38bdf8,#818cf8);transition:width 0.12s;"></div>
        </div>
      </div>

      <div id="render-error-box" style="display:none;background:rgba(127,29,29,0.55);border:1px solid #ef4444;border-radius:6px;padding:8px 10px;color:#fecaca;font-size:11px;"></div>

      <div id="render-preview-wrap" style="display:none;background:#020617;border:1px solid rgba(148,163,184,0.2);border-radius:6px;overflow:hidden;position:relative;">
        <canvas id="render-output-canvas" style="display:block;width:100%;height:auto;max-height:260px;object-fit:contain;"></canvas>
      </div>

      <div style="font-size:10px;color:#64748b;line-height:1.4;">
        Runs 100% locally in your browser GPU (path tracing). Geometry only — no prices or model data leave your device. Moving the camera cancels an active render.
      </div>
    </div>
  `;
  document.body.appendChild(panel);

  const closeBtn = panel.querySelector("#close-render-panel-btn") as HTMLButtonElement;
  const qualitySelect = panel.querySelector("#render-quality-select") as HTMLSelectElement;
  const sizeSelect = panel.querySelector("#render-size-select") as HTMLSelectElement;
  const sunSlider = panel.querySelector("#render-sun-slider") as HTMLInputElement;
  const sunTimeLabel = panel.querySelector("#render-sun-time-label") as HTMLElement;
  const skySelect = panel.querySelector("#render-sky-select") as HTMLSelectElement;
  const startBtn = panel.querySelector("#render-start-btn") as HTMLButtonElement;
  const cancelBtn = panel.querySelector("#render-cancel-btn") as HTMLButtonElement;
  const downloadBtn = panel.querySelector("#render-download-btn") as HTMLButtonElement;
  const progressWrap = panel.querySelector("#render-progress-wrap") as HTMLElement;
  const statusText = panel.querySelector("#render-status-text") as HTMLElement;
  const etaText = panel.querySelector("#render-eta-text") as HTMLElement;
  const progressBar = panel.querySelector("#render-progress-bar") as HTMLElement;
  const errorBox = panel.querySelector("#render-error-box") as HTMLElement;
  const previewWrap = panel.querySelector("#render-preview-wrap") as HTMLElement;
  const outputCanvas = panel.querySelector("#render-output-canvas") as HTMLCanvasElement;

  let activeJob: ActivePathTraceJob | null = null;
  let isRendering = false;
  let hasCompletedImage = false;
  let lastResult: PathTraceResult | null = null;
  let lastProgress: PathTraceProgress | null = null;

  function applyMobileDefaults() {
    if (isMobileViewport()) {
      qualitySelect.value = "draft";
      sizeSelect.value = "viewport";
    }
  }

  function showError(msg: string) {
    errorBox.textContent = msg;
    errorBox.style.display = "block";
  }

  function clearError() {
    errorBox.textContent = "";
    errorBox.style.display = "none";
  }

  function setControlsRunning(running: boolean) {
    isRendering = running;
    startBtn.disabled = running;
    cancelBtn.disabled = !running;
    qualitySelect.disabled = running;
    sizeSelect.disabled = running;
    sunSlider.disabled = running;
    skySelect.disabled = running;
    downloadBtn.disabled = running || !hasCompletedImage;
  }

  function cancelActiveRender(reason?: string) {
    if (!activeJob) return;
    const job = activeJob;
    activeJob = null;
    const disposal = job.cancel();
    setControlsRunning(false);
    progressWrap.style.display = "flex";
    statusText.textContent = reason || "Render cancelled.";
    etaText.textContent = "";
    progressBar.style.width = "0%";
    hook.lastDisposal = disposal;
    hook.state = "cancelled";
  }

  function openPanel() {
    applyMobileDefaults();
    // Sync initial sun slider with active SunSkyController if open
    const sunCtrl = (window as any).__mtSun;
    if (sunCtrl && typeof sunCtrl.currentTimeMinutes === "number" && !isRendering) {
      const clamped = Math.max(300, Math.min(1200, sunCtrl.currentTimeMinutes));
      sunSlider.value = String(clamped);
      sunTimeLabel.textContent = formatTimeMinutes(clamped);
    }
    panel.style.display = "flex";
  }

  function closePanel() {
    if (isRendering) {
      cancelActiveRender("Render cancelled (panel closed).");
    }
    panel.style.display = "none";
  }

  toolbarBtn.addEventListener("click", () => {
    if (panel.style.display === "none" || !panel.style.display) {
      openPanel();
    } else {
      closePanel();
    }
  });
  closeBtn.addEventListener("click", closePanel);

  sunSlider.addEventListener("input", () => {
    sunTimeLabel.textContent = formatTimeMinutes(Number(sunSlider.value));
  });

  // Cancel active render if the user moves the camera
  const onCameraStart = () => {
    if (isRendering) {
      cancelActiveRender("Render cancelled (camera moved).");
    }
  };
  try {
    viewer.world.camera.controls?.addEventListener("controlstart", onCameraStart);
  } catch (_) {}

  async function runRender(overrides?: {
    width?: number;
    height?: number;
    samples?: number;
    skyMode?: SkyMode;
    sunTimeMinutes?: number;
  }): Promise<PathTraceResult | null> {
    if (isRendering) return null;
    clearError();
    hasCompletedImage = false;
    lastResult = null;
    setControlsRunning(true);
    progressWrap.style.display = "flex";
    previewWrap.style.display = "block";
    statusText.textContent = "Loading path tracer…";
    etaText.textContent = "";
    progressBar.style.width = "0%";
    hook.state = "running";

    try {
      // Lazy-load the path-tracer engine so it never bloats the initial viewer bundle
      const engine = await import("./render_engine");

      const qualityKey = (qualitySelect.value as RenderQualityKey) || "draft";
      const sizeKey = (sizeSelect.value as RenderSizeKey) || "viewport";
      const targetSamples = overrides?.samples ?? QUALITY_SAMPLES[qualityKey] ?? 64;
      const { width, height } = resolveSize(sizeKey, viewer.canvas, overrides);
      const skyMode: SkyMode = overrides?.skyMode ?? ((skySelect.value as SkyMode) || "procedural");
      const sunTimeMinutes = overrides?.sunTimeMinutes ?? Number(sunSlider.value || 870);

      // Load site coordinates from project location (matching sun.ts / sun_controller.ts)
      let location = { lat: 24.963, lon: 55.15, true_north_deg: 0.0 };
      const pid = getProjectId();
      if (pid) {
        try {
          const loc = await getProjectLocation(pid);
          location = { lat: loc.lat, lon: loc.lon, true_north_deg: loc.true_north_deg || 0.0 };
        } catch (_) {}
      }

      const models = buildModelAdapters(viewer);
      const extraObjects = Array.from(viewer.walkSolids || []);
      const sectionPlane = buildSectionPlane(viewer);

      const job = engine.startPathTraceRender({
        width,
        height,
        targetSamples,
        skyMode,
        sunTimeMinutes,
        location,
        camera: viewer.world.camera.three,
        models,
        extraObjects,
        sectionPlane,
        outputCanvas,
        onProgress: (p) => {
          lastProgress = p;
          hook.progress = p;
          statusText.textContent = p.message || `${p.samplesDone} / ${p.totalSamples} samples`;
          if (p.phase === "rendering") {
            etaText.textContent = `ETA ${formatDuration(p.etaMs)}`;
            progressBar.style.width = `${p.percent}%`;
          } else if (p.phase === "done") {
            etaText.textContent = "";
            progressBar.style.width = "100%";
          }
        },
      });

      activeJob = job;
      const result = await job.promise;
      activeJob = null;
      lastResult = result;
      hook.lastResult = result;
      hook.lastDisposal = result.disposal;

      if (!result.cancelled) {
        hasCompletedImage = true;
        hook.state = "done";
      } else {
        hook.state = "cancelled";
      }
      setControlsRunning(false);
      return result;
    } catch (err: any) {
      activeJob = null;
      setControlsRunning(false);
      if (err?.name !== "AbortError") {
        const msg = err?.message || "Render failed.";
        showError(msg);
        statusText.textContent = "Failed";
        etaText.textContent = "";
        hook.state = "error";
        hook.lastError = msg;
      }
      return null;
    }
  }

  startBtn.addEventListener("click", () => {
    void runRender();
  });

  cancelBtn.addEventListener("click", () => {
    cancelActiveRender("Render cancelled.");
  });

  downloadBtn.addEventListener("click", () => {
    if (!hasCompletedImage) return;
    outputCanvas.toBlob((blob) => {
      if (!blob) return;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const pid = getProjectId();
      a.download = `masterplan_render_${pid ? `p${pid}_` : ""}${outputCanvas.width}x${outputCanvas.height}.png`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    }, "image/png");
  });

  // Expose lightweight test & inspection hook
  const hook: any = {
    state: "idle",
    progress: lastProgress,
    lastResult,
    lastDisposal: null,
    lastError: null,
    open: openPanel,
    close: closePanel,
    start: (opts?: { width?: number; height?: number; samples?: number; skyMode?: SkyMode; sunTimeMinutes?: number }) =>
      runRender(opts),
    cancel: () => cancelActiveRender("Render cancelled."),
    getCanvas: () => outputCanvas,
    isRendering: () => isRendering,
  };
  (window as any).__mtRender = hook;
}

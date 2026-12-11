/**
 * T-016: Lazy-loaded in-browser WebGL path tracer engine built on three-gpu-pathtracer (MIT).
 *
 * Dynamically imported by render_panel.ts only when the user starts a render so the
 * normal 3D viewer bundle does not get heavier.
 */
import * as THREE from "three";
import { WebGLPathTracer, ProceduralEquirectTexture } from "three-gpu-pathtracer";
import { RGBELoader } from "three/examples/jsm/loaders/RGBELoader.js";
import { sunPosition, sunDirection } from "./sun";
import {
  extractVisibleScene,
  disposeRenderResources,
  MAX_RENDER_TRIANGLES,
  type ExtractableFragmentModel,
  type DisposalReport,
} from "./render_materials";

export const LOCAL_HDRI_PATH = "/hdri/kloofendal_48d_partly_cloudy_puresky_2k.hdr";

export type SkyMode = "procedural" | "hdri";

export interface PathTraceJobOptions {
  /** Target output width in pixels. */
  width: number;
  /** Target output height in pixels. */
  height: number;
  /** Total path-tracing samples to accumulate (e.g. 64 / 256 / 1024). */
  targetSamples: number;
  /** Sky lighting mode: procedural physical sky or local CC0 HDRI. */
  skyMode: SkyMode;
  /** Sun time in minutes from midnight local time (Dubai UTC+4, 0..1440). */
  sunTimeMinutes: number;
  /** Site coordinates & true north from project location / sun.ts. */
  location: { lat: number; lon: number; true_north_deg: number };
  /** Date for sun calculation (defaults to June 21 or current date). */
  date?: Date;
  /** Active viewer camera to clone. */
  camera: THREE.Camera;
  /** Visible fragment models extracted from MasterplanViewer. */
  models: ExtractableFragmentModel[];
  /** Optional extra plain Three.js objects (e.g. concept massing/gardens). */
  extraObjects?: THREE.Object3D[];
  /** Optional active section plane. */
  sectionPlane?: THREE.Plane | null;
  /** Maximum triangle count before refusing (default 3,000,000). */
  maxTriangles?: number;
  /** Optional 2D output canvas where progressive/final pixels are blitted. */
  outputCanvas: HTMLCanvasElement;
  /** Progress callback fired on phase transitions and completed tiles/samples. */
  onProgress?: (progress: PathTraceProgress) => void;
}

export interface PathTraceProgress {
  phase: "extracting" | "building_bvh" | "rendering" | "done" | "cancelled" | "error";
  samplesDone: number;
  totalSamples: number;
  percent: number;
  elapsedMs: number;
  etaMs: number | null;
  triangleCount?: number;
  message?: string;
}

export interface PathTraceResult {
  cancelled: boolean;
  width: number;
  height: number;
  samplesDone: number;
  triangleCount: number;
  meshCount: number;
  extractMs: number;
  bvhMs: number;
  renderMs: number;
  totalMs: number;
  gpuRenderer: string;
  disposal: DisposalReport;
}

export interface ActivePathTraceJob {
  cancel: () => DisposalReport;
  promise: Promise<PathTraceResult>;
}

/** Compute solar direction and lighting parameters from sun.ts for Dubai local time (UTC+4). */
export function computeSunLighting(
  sunTimeMinutes: number,
  location: { lat: number; lon: number; true_north_deg: number },
  date: Date = new Date()
): {
  sunDir: THREE.Vector3;
  elevation: number;
  azimuth: number;
  sunColor: THREE.Color;
  sunIntensity: number;
  envIntensity: number;
} {
  const y = date.getUTCFullYear();
  const m = date.getUTCMonth();
  const d = date.getUTCDate();
  const hoursUTC = sunTimeMinutes / 60.0 - 4.0;
  const dateUTC = new Date(Date.UTC(y, m, d, 0, 0, 0) + hoursUTC * 3600000.0);

  const pos = sunPosition(dateUTC, location.lat, location.lon);
  const sunDir = sunDirection(pos.elevation, pos.azimuth, location.true_north_deg || 0);

  let sunColor: THREE.Color;
  let sunIntensity: number;
  let envIntensity: number;

  if (pos.elevation > 45) {
    sunColor = new THREE.Color(0xfff9f0);
    sunIntensity = 4.2;
    envIntensity = 1.0;
  } else if (pos.elevation > 18) {
    sunColor = new THREE.Color(0xffe9c8);
    sunIntensity = 3.6;
    envIntensity = 0.9;
  } else if (pos.elevation > 4) {
    sunColor = new THREE.Color(0xffb463);
    sunIntensity = 2.6;
    envIntensity = 0.7;
  } else if (pos.elevation > -2) {
    sunColor = new THREE.Color(0xff7d3b);
    sunIntensity = 1.2;
    envIntensity = 0.45;
  } else {
    sunColor = new THREE.Color(0x4b648f);
    sunIntensity = 0.15;
    envIntensity = 0.2;
  }

  return { sunDir, elevation: pos.elevation, azimuth: pos.azimuth, sunColor, sunIntensity, envIntensity };
}

/**
 * Create a physically inspired procedural equirectangular sky texture aligned with `sunDir`.
 * Runs 100% locally with zero network requests.
 */
function createProceduralSkyTexture(
  sunDir: THREE.Vector3,
  elevationDeg: number,
  resolution = 128
): ProceduralEquirectTexture {
  const tex = new ProceduralEquirectTexture(resolution * 2, resolution);
  const dir = new THREE.Vector3();
  const zenithCol = new THREE.Color();
  const horizonCol = new THREE.Color();
  const groundCol = new THREE.Color();
  const sunCol = new THREE.Color();

  if (elevationDeg > 20) {
    zenithCol.setRGB(0.24, 0.52, 0.95);
    horizonCol.setRGB(0.76, 0.85, 0.96);
    groundCol.setRGB(0.28, 0.26, 0.23);
    sunCol.setRGB(2.6, 2.45, 2.15);
  } else if (elevationDeg > 3) {
    zenithCol.setRGB(0.18, 0.34, 0.68);
    horizonCol.setRGB(0.95, 0.68, 0.44);
    groundCol.setRGB(0.22, 0.19, 0.17);
    sunCol.setRGB(2.4, 1.55, 0.9);
  } else if (elevationDeg > -4) {
    zenithCol.setRGB(0.06, 0.11, 0.25);
    horizonCol.setRGB(0.65, 0.32, 0.22);
    groundCol.setRGB(0.09, 0.08, 0.09);
    sunCol.setRGB(1.4, 0.65, 0.35);
  } else {
    zenithCol.setRGB(0.015, 0.025, 0.06);
    horizonCol.setRGB(0.04, 0.06, 0.12);
    groundCol.setRGB(0.02, 0.02, 0.03);
    sunCol.setRGB(0.15, 0.2, 0.35);
  }

  (tex as any).generationCallback = (
    polar: THREE.Spherical,
    _uv: THREE.Vector2,
    _coord: THREE.Vector2,
    color: THREE.Color
  ) => {
    dir.setFromSpherical(polar).normalize();
    if (dir.y >= 0) {
      const t = Math.pow(Math.min(1, Math.max(0, dir.y)), 0.55);
      color.lerpColors(horizonCol, zenithCol, t);
      const sunDot = Math.max(0, dir.dot(sunDir));
      // Soft atmospheric Mie halo + crisp sun disc
      const halo = Math.pow(sunDot, 16) * 0.45;
      const disc = sunDot > 0.9992 ? 1.0 : Math.pow(sunDot, 256) * 0.8;
      color.r += sunCol.r * (halo * 0.12 + disc);
      color.g += sunCol.g * (halo * 0.12 + disc);
      color.b += sunCol.b * (halo * 0.12 + disc);
    } else {
      const t = Math.min(1, Math.pow(-dir.y, 0.5));
      color.lerpColors(horizonCol, groundCol, t);
    }
  };
  tex.update();
  return tex;
}

/** Load the local CC0 Poly Haven HDRI from /hdri/ (never from an external URL). */
async function loadLocalHdriTexture(): Promise<THREE.DataTexture> {
  const loader = new RGBELoader();
  const texture = await loader.loadAsync(LOCAL_HDRI_PATH);
  texture.mapping = THREE.EquirectangularReflectionMapping;
  return texture;
}

/** Clone the active viewer camera and match the target output aspect ratio. */
function cloneCameraForOutput(source: THREE.Camera, width: number, height: number): THREE.Camera {
  source.updateMatrixWorld(true);
  const aspect = Math.max(0.05, width / Math.max(1, height));

  if ((source as THREE.PerspectiveCamera).isPerspectiveCamera) {
    const src = source as THREE.PerspectiveCamera;
    const cam = src.clone();
    cam.aspect = aspect;
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld(true);
    return cam;
  }

  if ((source as THREE.OrthographicCamera).isOrthographicCamera) {
    const src = source as THREE.OrthographicCamera;
    const cam = src.clone();
    const halfH = Math.abs(src.top - src.bottom) / 2;
    const halfW = halfH * aspect;
    cam.left = -halfW;
    cam.right = halfW;
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld(true);
    return cam;
  }

  return source.clone();
}

function getGpuRendererName(renderer: THREE.WebGLRenderer): string {
  try {
    const gl = renderer.getContext();
    const dbg = gl.getExtension("WEBGL_debug_renderer_info");
    if (dbg) {
      return String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || gl.getParameter(gl.RENDERER) || "WebGL");
    }
    return String(gl.getParameter(gl.RENDERER) || "WebGL");
  } catch (_) {
    return "WebGL";
  }
}

/**
 * Start a tiled, cancellable path-tracing render job.
 * Yields to the browser after every tile so the UI remains responsive and Cancel stops immediately.
 */
export function startPathTraceRender(options: PathTraceJobOptions): ActivePathTraceJob {
  const abortController = new AbortController();
  let cancelled = false;
  let rafId: number | null = null;
  let timerId: ReturnType<typeof setTimeout> | null = null;
  let resolveRenderLoop: (() => void) | null = null;
  let disposed = false;

  const trackedGeometries: THREE.BufferGeometry[] = [];
  const trackedMaterials: THREE.Material[] = [];
  const trackedTextures: THREE.Texture[] = [];
  let pathTracer: WebGLPathTracer | null = null;
  let glRenderer: THREE.WebGLRenderer | null = null;
  let offscreenCanvas: HTMLCanvasElement | null = null;
  let lastDisposal: DisposalReport = {
    geometries: 0,
    materials: 0,
    textures: 0,
    renderTargets: 0,
    bvhDisposed: false,
    pathTracerDisposed: false,
    rendererDisposed: false,
  };

  const cleanupAll = (): DisposalReport => {
    if (timerId !== null) {
      clearTimeout(timerId);
      timerId = null;
    }
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    if (disposed) return lastDisposal;
    disposed = true;
    lastDisposal = disposeRenderResources({
      geometries: trackedGeometries,
      materials: trackedMaterials,
      textures: trackedTextures,
      pathTracer,
      renderer: glRenderer,
    });
    pathTracer = null;
    glRenderer = null;
    offscreenCanvas = null;
    return lastDisposal;
  };

  const cancel = (): DisposalReport => {
    cancelled = true;
    abortController.abort();
    const report = cleanupAll();
    if (resolveRenderLoop) {
      const fn = resolveRenderLoop;
      resolveRenderLoop = null;
      fn();
    }
    options.onProgress?.({
      phase: "cancelled",
      samplesDone: 0,
      totalSamples: options.targetSamples,
      percent: 0,
      elapsedMs: 0,
      etaMs: null,
      message: "Render cancelled.",
    });
    return report;
  };

  const promise = (async (): Promise<PathTraceResult> => {
    const jobStart = performance.now();
    const width = Math.max(64, Math.round(options.width));
    const height = Math.max(64, Math.round(options.height));
    const targetSamples = Math.max(1, Math.round(options.targetSamples));

    // Size the 2D output canvas
    options.outputCanvas.width = width;
    options.outputCanvas.height = height;
    const outCtx = options.outputCanvas.getContext("2d");

    // 1. Extract visible scene geometry & PBR materials
    options.onProgress?.({
      phase: "extracting",
      samplesDone: 0,
      totalSamples: targetSamples,
      percent: 0,
      elapsedMs: 0,
      etaMs: null,
      message: "Extracting visible geometry…",
    });

    const extracted = await extractVisibleScene({
      models: options.models,
      extraObjects: options.extraObjects,
      sectionPlane: options.sectionPlane,
      maxTriangles: options.maxTriangles ?? MAX_RENDER_TRIANGLES,
      includeGroundPlane: true,
      signal: abortController.signal,
      onProgress: (p) => {
        options.onProgress?.({
          phase: "extracting",
          samplesDone: 0,
          totalSamples: targetSamples,
          percent: 0,
          elapsedMs: performance.now() - jobStart,
          etaMs: null,
          triangleCount: p.triangles,
          message: `Extracting models (${p.modelsDone}/${p.totalModels}, ${p.triangles.toLocaleString()} tris)…`,
        });
      },
    });

    trackedGeometries.push(...extracted.geometries);
    trackedMaterials.push(...extracted.materials);
    trackedTextures.push(...extracted.textures);

    if (cancelled) {
      const disposal = cleanupAll();
      return {
        cancelled: true,
        width,
        height,
        samplesDone: 0,
        triangleCount: extracted.triangleCount,
        meshCount: extracted.meshCount,
        extractMs: extracted.extractMs,
        bvhMs: 0,
        renderMs: 0,
        totalMs: performance.now() - jobStart,
        gpuRenderer: "cancelled",
        disposal,
      };
    }

    if (extracted.meshCount === 0) {
      cleanupAll();
      throw new Error("Nothing is visible to render. Show at least one model.");
    }

    // 2. Lighting & Sky
    const sunInfo = computeSunLighting(options.sunTimeMinutes, options.location, options.date);
    let envTexture: THREE.Texture;
    if (options.skyMode === "hdri") {
      try {
        envTexture = await loadLocalHdriTexture();
      } catch (_) {
        envTexture = createProceduralSkyTexture(sunInfo.sunDir, sunInfo.elevation);
      }
    } else {
      envTexture = createProceduralSkyTexture(sunInfo.sunDir, sunInfo.elevation);
    }
    trackedTextures.push(envTexture);

    if (cancelled) {
      const disposal = cleanupAll();
      return {
        cancelled: true,
        width,
        height,
        samplesDone: 0,
        triangleCount: extracted.triangleCount,
        meshCount: extracted.meshCount,
        extractMs: extracted.extractMs,
        bvhMs: 0,
        renderMs: 0,
        totalMs: performance.now() - jobStart,
        gpuRenderer: "cancelled",
        disposal,
      };
    }

    extracted.scene.environment = envTexture;
    extracted.scene.background = envTexture;
    extracted.scene.environmentIntensity = sunInfo.envIntensity;
    extracted.scene.backgroundIntensity = 1.0;
    if (options.skyMode === "hdri") {
      const azRad = ((sunInfo.azimuth - (options.location.true_north_deg || 0)) * Math.PI) / 180;
      extracted.scene.environmentRotation.set(0, azRad, 0);
      extracted.scene.backgroundRotation.set(0, azRad, 0);
    }

    // Shift extracted scene + camera to origin so 32-bit float BVH ray offsets stay accurate even for georeferenced models
    const originShift = extracted.bounds.isEmpty()
      ? new THREE.Vector3(0, 0, 0)
      : extracted.bounds.getCenter(new THREE.Vector3());
    if (originShift.lengthSq() > 1e-4) {
      for (const g of extracted.geometries) {
        g.translate(-originShift.x, -originShift.y, -originShift.z);
        g.computeBoundingBox();
        g.computeBoundingSphere();
      }
    }

    // In procedural mode, add directional sunlight matching sun.ts so crisp shadows match the sun study.
    // In HDRI mode, the HDRI itself provides the physical sun + sky lighting (rotated to sun azimuth).
    if (options.skyMode !== "hdri") {
      const sunLight = new THREE.DirectionalLight(sunInfo.sunColor, sunInfo.sunIntensity);
      sunLight.position.copy(sunInfo.sunDir).multiplyScalar(500);
      sunLight.target.position.set(0, 0, 0);
      extracted.scene.add(sunLight);
      extracted.scene.add(sunLight.target);
    } else {
      extracted.scene.environmentIntensity = Math.max(1.0, sunInfo.envIntensity * 1.15);
    }

    // 3. Dedicated offscreen WebGLRenderer + WebGLPathTracer
    options.onProgress?.({
      phase: "building_bvh",
      samplesDone: 0,
      totalSamples: targetSamples,
      percent: 0,
      elapsedMs: performance.now() - jobStart,
      etaMs: null,
      triangleCount: extracted.triangleCount,
      message: `Building ray-tracing BVH (${extracted.triangleCount.toLocaleString()} tris)…`,
    });

    // Yield one frame so the "Building BVH" status paints before synchronous BVH build
    await new Promise((r) => setTimeout(r, 16));
    if (cancelled) {
      const disposal = cleanupAll();
      return {
        cancelled: true,
        width,
        height,
        samplesDone: 0,
        triangleCount: extracted.triangleCount,
        meshCount: extracted.meshCount,
        extractMs: extracted.extractMs,
        bvhMs: 0,
        renderMs: 0,
        totalMs: performance.now() - jobStart,
        gpuRenderer: "cancelled",
        disposal,
      };
    }

    offscreenCanvas = document.createElement("canvas");
    offscreenCanvas.width = width;
    offscreenCanvas.height = height;

    glRenderer = new THREE.WebGLRenderer({
      canvas: offscreenCanvas,
      antialias: false,
      alpha: false,
      preserveDrawingBuffer: true,
      powerPreference: "high-performance",
    });
    glRenderer.setPixelRatio(1);
    glRenderer.setSize(width, height, false);
    glRenderer.toneMapping = THREE.ACESFilmicToneMapping;
    glRenderer.toneMappingExposure = 1.0;
    glRenderer.outputColorSpace = THREE.SRGBColorSpace;

    const gpuRenderer = getGpuRendererName(glRenderer);
    const renderCamera = cloneCameraForOutput(options.camera, width, height);
    if (originShift.lengthSq() > 1e-4) {
      renderCamera.position.sub(originShift);
      renderCamera.updateMatrixWorld(true);
    }

    const bvhStart = performance.now();
    pathTracer = new WebGLPathTracer(glRenderer);
    pathTracer.renderDelay = 0;
    pathTracer.minSamples = 1;
    pathTracer.fadeDuration = 0;
    pathTracer.rasterizeScene = false;
    pathTracer.dynamicLowRes = false;
    pathTracer.bounces = targetSamples >= 256 ? 5 : 3;
    pathTracer.transmissiveBounces = targetSamples >= 256 ? 5 : 3;
    pathTracer.multipleImportanceSampling = true;
    pathTracer.filterGlossyFactor = 0.5;
    // Strip unused volumetric fog and depth-of-field shader branches for faster compile & trace
    const ptMat = (pathTracer as any)._pathTracer?.material;
    if (ptMat?.setDefine) {
      ptMat.setDefine("FEATURE_FOG", 0);
      ptMat.setDefine("FEATURE_DOF", 0);
    }

    // Tiled rendering keeps each step short so the tab stays responsive
    const px = width * height;
    const [tilesX, tilesY] =
      px <= 100_000 ? [2, 1] : px <= 1_000_000 ? [2, 2] : px <= 2_200_000 ? [3, 3] : [4, 4];
    pathTracer.tiles.set(tilesX, tilesY);
    pathTracer.setScene(extracted.scene, renderCamera);
    const bvhMs = performance.now() - bvhStart;

    if (cancelled) {
      const disposal = cleanupAll();
      return {
        cancelled: true,
        width,
        height,
        samplesDone: 0,
        triangleCount: extracted.triangleCount,
        meshCount: extracted.meshCount,
        extractMs: extracted.extractMs,
        bvhMs,
        renderMs: 0,
        totalMs: performance.now() - jobStart,
        gpuRenderer,
        disposal,
      };
    }

    // 4. Tiled progressive rendering loop
    const renderStart = performance.now();
    let samplesDone = 0;
    let lastBlittedSample = 0;

    await new Promise<void>((resolve, reject) => {
      resolveRenderLoop = resolve;
      const done = () => {
        resolveRenderLoop = null;
        resolve();
      };
      const step = () => {
        if (cancelled || !pathTracer || !glRenderer || !offscreenCanvas) {
          done();
          return;
        }
        try {
          pathTracer.renderSample();
          const curSamples = pathTracer.samples;
          samplesDone = Math.min(targetSamples, Math.floor(curSamples + 1e-6));

          // Copy progressive image to 2D output canvas whenever a full sample completes
          if (outCtx && samplesDone > lastBlittedSample) {
            lastBlittedSample = samplesDone;
            outCtx.drawImage(offscreenCanvas, 0, 0, width, height);
          }

          const elapsedRender = performance.now() - renderStart;
          const frac = Math.min(1, curSamples / targetSamples);
          const etaMs =
            curSamples >= 0.5 && frac < 1
              ? Math.max(0, (elapsedRender / curSamples) * (targetSamples - curSamples))
              : null;

          options.onProgress?.({
            phase: "rendering",
            samplesDone,
            totalSamples: targetSamples,
            percent: Math.round(frac * 100),
            elapsedMs: performance.now() - jobStart,
            etaMs,
            triangleCount: extracted.triangleCount,
            message: `Rendering ${samplesDone} / ${targetSamples} samples`,
          });

          if (samplesDone >= targetSamples) {
            if (outCtx) {
              outCtx.drawImage(offscreenCanvas, 0, 0, width, height);
            }
            done();
            return;
          }

          // Yield a macrotask before the next rAF so Cancel clicks and input events run immediately
          timerId = setTimeout(() => {
            timerId = null;
            if (cancelled) {
              done();
              return;
            }
            rafId = requestAnimationFrame(step);
          }, 0);
        } catch (err) {
          resolveRenderLoop = null;
          reject(err);
        }
      };
      rafId = requestAnimationFrame(step);
    });

    const renderMs = performance.now() - renderStart;
    const totalMs = performance.now() - jobStart;

    // Immediately release all GPU memory (the final pixels live on the 2D outputCanvas)
    const disposal = cleanupAll();

    if (!cancelled) {
      options.onProgress?.({
        phase: "done",
        samplesDone,
        totalSamples: targetSamples,
        percent: 100,
        elapsedMs: totalMs,
        etaMs: 0,
        triangleCount: extracted.triangleCount,
        message: `Done — ${samplesDone} samples in ${(totalMs / 1000).toFixed(1)}s`,
      });
    }

    return {
      cancelled,
      width,
      height,
      samplesDone,
      triangleCount: extracted.triangleCount,
      meshCount: extracted.meshCount,
      extractMs: extracted.extractMs,
      bvhMs,
      renderMs,
      totalMs,
      gpuRenderer,
      disposal,
    };
  })().catch((err) => {
    cleanupAll();
    if (!cancelled && err?.name !== "AbortError") {
      options.onProgress?.({
        phase: "error",
        samplesDone: 0,
        totalSamples: options.targetSamples,
        percent: 0,
        elapsedMs: 0,
        etaMs: null,
        message: err?.message || "Render failed.",
      });
    }
    throw err;
  });

  return { cancel, promise };
}

import * as THREE from "three";
import { Sky } from "three/examples/jsm/objects/Sky.js";
import { MasterplanViewer } from "./viewer";
import { sunPosition, sunTimes, sunDirection, SunTimes, clockLabel, clockOffsetHours } from "./sun";
import { getProjectLocation, ProjectLocation, getProjectUnits } from "./api";
import { calculateSunHoursForAllUnits, exportSunHoursCsv, getUnitBox, sunHoursForUnit, UnitSunHoursRow } from "./sun_hours";

export interface SunControllerOptions {
  viewer: MasterplanViewer;
  getProjectId: () => number | null;
  onFpsUpdate?: (fps: number) => void;
  onAutoDisableShadows?: (msg: string) => void;
}

export class SunSkyController {
  private viewer: MasterplanViewer;
  private getProjectId: () => number | null;
  private onFpsUpdate?: (fps: number) => void;
  private onAutoDisableShadows?: (msg: string) => void;

  public active: boolean = false;
  public location: ProjectLocation = {
    lat: 24.963,
    lon: 55.15,
    source: "default",
    true_north_deg: 0.0,
  };

  public currentDate: Date = new Date();
  public currentTimeMinutes: number = 720; // 12:00 Dubai local time (UTC+4)
  public shadowsEnabled: boolean = false;
  public isPlaying: boolean = false;

  private sky: Sky | null = null;
  private starField: THREE.Points | null = null;
  private groundShadowPlane: THREE.Mesh | null = null;
  private hiddenGridMeshes: Array<{ mesh: THREE.Object3D; prevVisible: boolean }> = [];
  private nightGlowGroup = new THREE.Group();

  private dirLight: THREE.DirectionalLight | null = null;
  private ambLight: THREE.AmbientLight | null = null;

  // Saved original scene state for clean restoration
  private origDirLightPos = new THREE.Vector3(50, 100, 50);
  private origDirLightColor = new THREE.Color(0xffffff);
  private origDirLightIntensity = 2.0;
  private origAmbLightColor = new THREE.Color(0xffffff);
  private origAmbLightIntensity = 1.2;
  private origShadowMapEnabled = false;
  private origBackground: THREE.Color | THREE.Texture | null = new THREE.Color(0x13171f);

  private playAnimId: number | null = null;
  private fpsAnimId: number | null = null;
  private fpsSamples: Array<{ time: number; fps: number }> = [];
  private lastFrameTime: number = performance.now();
  private nightModeApplied: boolean = false;
  private cachedUnits: any[] | null = null;

  constructor(options: SunControllerOptions) {
    this.viewer = options.viewer;
    this.getProjectId = options.getProjectId;
    this.onFpsUpdate = options.onFpsUpdate;
    this.onAutoDisableShadows = options.onAutoDisableShadows;
  }

  /** Initialize or update project location. */
  public async loadLocation(): Promise<ProjectLocation> {
    const pid = this.getProjectId();
    if (pid) {
      try {
        this.location = await getProjectLocation(pid);
      } catch (_) {
        this.location = { lat: 24.963, lon: 55.15, source: "default", true_north_deg: 0.0 };
      }
    }
    return this.location;
  }

  /** Activate the Sun & Sky mode. */
  public async activate(): Promise<void> {
    if (this.active) return;
    this.active = true;

    await this.loadLocation();

    // Find scene lights
    const scene = this.viewer.world.scene.three;
    this.dirLight = (scene.children.find((c: any) => c.isDirectionalLight) as THREE.DirectionalLight) || null;
    this.ambLight = (scene.children.find((c: any) => c.isAmbientLight) as THREE.AmbientLight) || null;

    if (this.dirLight) {
      this.origDirLightPos.copy(this.dirLight.position);
      this.origDirLightColor.copy(this.dirLight.color);
      this.origDirLightIntensity = this.dirLight.intensity;
    }
    if (this.ambLight) {
      this.origAmbLightColor.copy(this.ambLight.color);
      this.origAmbLightIntensity = this.ambLight.intensity;
    }
    this.origShadowMapEnabled = !!this.viewer.world.renderer?.three.shadowMap.enabled;
    this.origBackground = scene.background;

    if (!this.nightGlowGroup.parent) {
      scene.add(this.nightGlowGroup);
    }

    // Create Sky
    if (!this.sky) {
      this.sky = new Sky();
      this.sky.scale.setScalar(450000);
      this.sky.name = "mt_sky";
    }
    if (!this.sky.parent) {
      scene.add(this.sky);
    }
    this.sky.visible = true;

    // Create Starfield
    if (!this.starField) {
      const starGeo = new THREE.BufferGeometry();
      const count = 1500;
      const positions = new Float32Array(count * 3);
      for (let i = 0; i < count; i++) {
        // Distribute points on hemisphere dome
        const u = Math.random();
        const v = Math.random();
        const theta = u * 2.0 * Math.PI;
        const phi = Math.acos(2.0 * v - 1.0) * 0.5; // Upper half
        const r = 2500 + Math.random() * 1000;
        positions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
        positions[i * 3 + 1] = Math.max(50, r * Math.cos(phi));
        positions[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);
      }
      starGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
      const starMat = new THREE.PointsMaterial({
        color: 0xffffff,
        size: 2.5,
        transparent: true,
        opacity: 0.9,
      });
      this.starField = new THREE.Points(starGeo, starMat);
      this.starField.name = "mt_starfield";
    }
    if (!this.starField.parent) {
      scene.add(this.starField);
    }
    this.starField.visible = false;

    // Hide the infinite CAD grid while Sun & Sky mode is active so its transparent plane
    // does not cast a shadow onto the ground plane or draw grey grid lines over shadows.
    this.hiddenGridMeshes = [];
    scene.traverse((child: any) => {
      if (
        child.isMesh &&
        child !== this.sky &&
        child !== this.groundShadowPlane &&
        child.material?.type === "ShaderMaterial" &&
        !child.name
      ) {
        this.hiddenGridMeshes.push({ mesh: child, prevVisible: child.visible });
        child.visible = false;
        child.castShadow = false;
        child.receiveShadow = false;
      }
    });

    // Set default shadows: ON if <= 5 models, OFF if > 5 models
    const modelCount = this.viewer.loadedModels.size;
    this.shadowsEnabled = modelCount <= 5;
    this.setShadows(this.shadowsEnabled);

    // Start FPS monitor
    this.startFpsMonitor();

    // Initial time update
    await this.setTime(this.currentTimeMinutes);
  }

  /** Deactivate and cleanly restore the original scene lighting, background, and element colors. */
  public async deactivate(): Promise<void> {
    if (!this.active) return;
    this.active = false;
    this.stopPlay();
    this.stopFpsMonitor();

    const scene = this.viewer.world.scene.three;

    // Remove sky & stars
    if (this.sky && this.sky.parent) {
      scene.remove(this.sky);
      this.sky.visible = false;
    }
    if (this.starField && this.starField.parent) {
      scene.remove(this.starField);
      this.starField.visible = false;
    }
    if (this.groundShadowPlane && this.groundShadowPlane.parent) {
      scene.remove(this.groundShadowPlane);
      this.groundShadowPlane.visible = false;
    }
    for (const entry of this.hiddenGridMeshes) {
      entry.mesh.visible = entry.prevVisible;
    }
    this.hiddenGridMeshes = [];
    this.clearNightGlow();
    if (this.nightGlowGroup.parent) {
      scene.remove(this.nightGlowGroup);
    }

    // Restore lights
    if (this.dirLight) {
      this.dirLight.position.copy(this.origDirLightPos);
      this.dirLight.color.copy(this.origDirLightColor);
      this.dirLight.intensity = this.origDirLightIntensity;
      this.dirLight.castShadow = false;
    }
    if (this.ambLight) {
      this.ambLight.color.copy(this.origAmbLightColor);
      this.ambLight.intensity = this.origAmbLightIntensity;
    }

    // Restore renderer shadow map
    if (this.viewer.world.renderer?.three) {
      this.viewer.world.renderer.three.shadowMap.enabled = this.origShadowMapEnabled;
    }

    // Restore background
    scene.background = this.origBackground || new THREE.Color(0x13171f);

    // Restore unit/element colors if night view had modified them
    if (this.nightModeApplied) {
      this.nightModeApplied = false;
      if (this.viewer.isSalesModeActive) {
        // Re-apply sales colors if sales mode was active
        const pid = this.getProjectId();
        if (pid && this.cachedUnits) {
          await this.viewer.applySalesColors(this.cachedUnits);
        }
      } else {
        await this.viewer.clearColors();
      }
    }
  }

  /** Set date (Date object or YYYY-MM-DD string). */
  public async setDate(d: Date | string): Promise<void> {
    if (typeof d === "string") {
      const [y, m, day] = d.split("-").map(Number);
      this.currentDate = new Date(Date.UTC(y, m - 1, day, 12, 0, 0));
    } else {
      this.currentDate = d;
    }
    await this.setTime(this.currentTimeMinutes);
  }

  /** Get solar times for current date and location in Dubai local time (UTC+4). */
  public getSolarTimes(): SunTimes {
    return sunTimes(this.currentDate, this.location.lat, this.location.lon);
  }

  /** Set time of day in minutes from midnight Dubai local time (0 to 1440). */
  public async setTime(timeMinutes: number): Promise<void> {
    this.currentTimeMinutes = timeMinutes;
    if (!this.active) return;

    // Clock time at the site to UTC
    const y = this.currentDate.getUTCFullYear();
    const m = this.currentDate.getUTCMonth();
    const d = this.currentDate.getUTCDate();
    const hoursLocal = timeMinutes / 60.0;
    const hoursUTC = hoursLocal - clockOffsetHours(this.location.lat, this.location.lon);

    const dateUTC = new Date(Date.UTC(y, m, d, 0, 0, 0) + hoursUTC * 3600000.0);
    const pos = sunPosition(dateUTC, this.location.lat, this.location.lon);
    const sunDir = sunDirection(pos.elevation, pos.azimuth, this.location.true_north_deg);

    await this.applySunPosition(pos.elevation, sunDir);
  }

  /** Apply lighting, sky, shadows, and night glow based on solar elevation. */
  private async applySunPosition(elevation: number, sunDir: THREE.Vector3): Promise<void> {
    const scene = this.viewer.world.scene.three;

    if (elevation > 0.0) {
      // Daytime / Sunset / Dawn
      if (this.sky) {
        this.sky.visible = true;
        const uniforms = this.sky.material.uniforms;
        uniforms["turbidity"].value = 10.0;
        uniforms["rayleigh"].value = Math.max(1.0, 3.5 - (elevation / 90.0) * 1.5);
        uniforms["mieCoefficient"].value = 0.005;
        uniforms["mieDirectionalG"].value = 0.8;
        uniforms["sunPosition"].value.copy(sunDir);
      }
      if (this.starField) this.starField.visible = false;
      if (this.groundShadowPlane) this.groundShadowPlane.visible = this.shadowsEnabled;
      scene.background = null;

      // Color and intensity grading
      let lightColor: THREE.Color;
      let dirIntensity: number;
      let ambColor: THREE.Color;
      let ambIntensity: number;

      if (elevation > 50.0) {
        lightColor = new THREE.Color(0xffffff);
        dirIntensity = 3.8;
        ambColor = new THREE.Color(0xffffff);
        ambIntensity = 0.25;
      } else if (elevation > 20.0) {
        lightColor = new THREE.Color(0xfffaee);
        dirIntensity = 3.6;
        ambColor = new THREE.Color(0xf1f5f9);
        ambIntensity = 0.08;
      } else if (elevation > 6.0) {
        lightColor = new THREE.Color(0xffc57a);
        dirIntensity = 2.2;
        ambColor = new THREE.Color(0xe2e8f0);
        ambIntensity = 0.06;
      } else {
        // Sunset / Sunrise golden hour
        lightColor = new THREE.Color(0xff8c3b);
        dirIntensity = 1.4;
        ambColor = new THREE.Color(0xcbd5e1);
        ambIntensity = 0.12;
      }

      if (this.dirLight) {
        this.dirLight.position.copy(sunDir).multiplyScalar(600);
        this.dirLight.color.copy(lightColor);
        this.dirLight.intensity = dirIntensity;
        this.dirLight.castShadow = this.shadowsEnabled;
      }
      if (this.ambLight) {
        this.ambLight.color.copy(ambColor);
        this.ambLight.intensity = ambIntensity;
      }

      // Re-fit shadow camera if shadows are on
      if (this.shadowsEnabled) {
        this.fitShadowCamera();
      }

      // Restore day colors if night mode was active
      if (this.nightModeApplied) {
        this.nightModeApplied = false;
        this.clearNightGlow();
        if (this.viewer.isSalesModeActive && this.cachedUnits) {
          await this.viewer.applySalesColors(this.cachedUnits);
        } else {
          await this.viewer.clearColors();
          try { await (this.viewer.fragments.core as any).update(true); } catch (_) {}
        }
      }
    } else {
      // Night view (elevation <= 0)
      if (this.sky) this.sky.visible = false;
      if (this.starField) this.starField.visible = true;
      if (this.groundShadowPlane) this.groundShadowPlane.visible = false;
      scene.background = new THREE.Color(0x060913);

      if (this.dirLight) {
        this.dirLight.intensity = 0.0;
        this.dirLight.castShadow = false;
      }
      if (this.ambLight) {
        this.ambLight.color.setHex(0x1a2236);
        this.ambLight.intensity = 0.25;
      }

      // Apply night illumination to unit rooms and random windows
      await this.applyNightIllumination();
    }
  }

  /** Clear all night glow meshes and window lights. */
  public clearNightGlow(): void {
    while (this.nightGlowGroup.children.length > 0) {
      const obj = this.nightGlowGroup.children[0] as THREE.Mesh;
      this.nightGlowGroup.remove(obj);
      obj.geometry?.dispose();
      if (Array.isArray(obj.material)) {
        obj.material.forEach((m) => m.dispose());
      } else {
        (obj.material as THREE.Material)?.dispose?.();
      }
    }
  }

  /** Apply night illumination: glowing unit rooms by sales status and deterministic window lights. */
  private async applyNightIllumination(): Promise<void> {
    if (this.nightModeApplied) return;
    this.nightModeApplied = true;
    this.clearNightGlow();

    if (!this.nightGlowGroup.parent) {
      this.viewer.world.scene.three.add(this.nightGlowGroup);
    }

    // Load units data if not already cached
    const pid = this.getProjectId();
    if (pid && !this.cachedUnits) {
      try {
        const resp = await getProjectUnits(pid);
        this.cachedUnits = resp.units || [];
      } catch (_) {}
    }

    const units = this.cachedUnits || [];

    // If sales preview is active in test/preview mode, read preview status map
    const salesApi = (window as any).__mtSales;
    const statusMap = new Map<string, string>();
    if (salesApi?.units) {
      try {
        for (const su of salesApi.units()) {
          if (su.status && su.status !== "no_status") {
            statusMap.set(su.unit_key, su.status);
          }
        }
      } catch (_) {}
    }

    // Night glow status colors:
    // sold = warm white #ffd28a, reserved = amber #f59e0b, available = soft green #22c55e, no_status = off
    const nightColors: Record<string, number> = {
      sold: 0xffd28a,
      reserved: 0xf59e0b,
      available: 0x22c55e,
    };
    const dimBuildingColor = new THREE.Color(0x151b26);

    // 1. Dim base building models
    for (const info of this.viewer.loadedModels.values()) {
      try {
        await info.model.setColor(undefined, dimBuildingColor);
        await info.model.setOpacity(undefined, 0.35);
      } catch (_) {}
    }
    try {
      this.viewer.applyTransparencyFix();
      await (this.viewer.fragments.core as any).update(true);
    } catch (_) {}

    // 2. Add emissive glowing unit room meshes
    for (const u of units) {
      const effStatus = statusMap.get(u.unit_key) || u.status;
      const col = nightColors[effStatus];
      if (!col) continue;

      let box: THREE.Box3 | null = null;
      try {
        box = await getUnitBox(this.viewer, u);
      } catch (_) {}

      // Fallback: storey bounding box for units without explicit geometry
      if (!box && u.storey) {
        try {
          box = await this.viewer.getStoreyBoxByName(u.storey);
        } catch (_) {}
      }

      if (box && !box.isEmpty() && isFinite(box.min.x)) {
        const size = box.getSize(new THREE.Vector3());
        const center = box.getCenter(new THREE.Vector3());
        const h = Math.max(1.0, Math.min(size.y, 3.5));

        const mat = new THREE.MeshBasicMaterial({
          color: col,
          transparent: true,
          opacity: 1.0,
          depthWrite: false,
          depthTest: false,
        });
        const geom = new THREE.BoxGeometry(size.x + 1.8, h + 0.8, size.z + 1.8);
        const mesh = new THREE.Mesh(geom, mat);
        mesh.position.set(center.x, box.min.y + h / 2, center.z);
        mesh.renderOrder = 999;
        this.nightGlowGroup.add(mesh);
      }
    }

    // 3. For models without units or general facades: deterministic lit window quads
    for (const [modelId, info] of this.viewer.loadedModels.entries()) {
      try {
        let b = (info.model as any).box || (info.model as any).getBox?.();
        if (b && !b.isEmpty() && isFinite(b.min.x)) {
          b = b.clone();
          if (info.model?.object) {
            info.model.object.updateMatrixWorld(true);
            b.applyMatrix4(info.model.object.matrixWorld);
          }
          const s = b.getSize(new THREE.Vector3());
          const c = b.getCenter(new THREE.Vector3());
          const seed = modelId * 7919;
          const numWindows = Math.min(25, Math.max(10, Math.floor((s.x * s.y) / 100)));
          for (let f = 0; f < numWindows; f++) {
            const fx = (((seed * (f + 1)) % 100) / 100 - 0.5) * s.x * 0.85;
            const fy = (((seed * (f + 2)) % 100) / 100) * (s.y - 4);
            const fz = (((seed * (f + 3)) % 100) / 100 - 0.5) * s.z * 0.85;
            const wMesh = new THREE.Mesh(
              new THREE.BoxGeometry(3.0, 2.2, 0.5),
              new THREE.MeshBasicMaterial({ color: 0xffe6a8, transparent: true, opacity: 0.9 })
            );
            wMesh.position.set(c.x + fx, b.min.y + 2 + fy, c.z + fz);
            this.nightGlowGroup.add(wMesh);
          }
        }
      } catch (_) {}
    }
  }

  /** Fit shadow camera to scene bounds. */
  private fitShadowCamera(): void {
    if (!this.dirLight) return;

    const box = new THREE.Box3();
    for (const info of this.viewer.loadedModels.values()) {
      try {
        const b = (info.model as any).box || (info.model as any).getBox?.();
        if (b && !b.isEmpty() && isFinite(b.min.x)) {
          box.union(b);
        }
      } catch (_) {}
    }

    if (box.isEmpty() || !isFinite(box.min.x)) {
      box.set(new THREE.Vector3(-200, 0, -200), new THREE.Vector3(200, 150, 200));
    }

    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());
    const radius = Math.max(size.x, size.z, size.y, 80) * 0.75;

    this.dirLight.target.position.copy(center);
    if (!this.dirLight.target.parent) {
      this.viewer.world.scene.three.add(this.dirLight.target);
    }

    const cam = this.dirLight.shadow.camera;
    cam.left = -radius;
    cam.right = radius;
    cam.top = radius;
    cam.bottom = -radius;
    cam.near = 10;
    cam.far = radius * 4 + 1500;
    cam.updateProjectionMatrix();

    this.dirLight.shadow.bias = -0.0005;
    this.dirLight.shadow.mapSize.width = 2048;
    this.dirLight.shadow.mapSize.height = 2048;

    // Ground plane for soft shadows
    if (!this.groundShadowPlane) {
      const geo = new THREE.PlaneGeometry(8000, 8000);
      const mat = new THREE.MeshLambertMaterial({ color: 0xeae4d4 });
      this.groundShadowPlane = new THREE.Mesh(geo, mat);
      this.groundShadowPlane.rotation.x = -Math.PI / 2;
      this.groundShadowPlane.receiveShadow = true;
      this.groundShadowPlane.name = "mt_ground_shadow";
    }
    this.groundShadowPlane.position.set(center.x, box.min.y - 0.05, center.z);
    if (!this.groundShadowPlane.parent) {
      this.viewer.world.scene.three.add(this.groundShadowPlane);
    }
    this.groundShadowPlane.visible = this.shadowsEnabled;

    // Ensure loaded building meshes cast and receive shadows, but never the ground plane,
    // sky dome, or infinite CAD grid ShaderMaterial.
    this.groundShadowPlane.castShadow = false;
    this.groundShadowPlane.receiveShadow = true;
    this.viewer.world.scene.three.traverse((child: any) => {
      if (
        child.isMesh &&
        child !== this.sky &&
        child !== this.groundShadowPlane &&
        child.material?.type !== "ShaderMaterial"
      ) {
        child.castShadow = true;
        child.receiveShadow = true;
      }
    });
  }

  /** Enable or disable directional shadows. */
  public setShadows(enabled: boolean): void {
    this.shadowsEnabled = enabled;
    const renderer = this.viewer.world.renderer?.three;
    if (renderer) {
      renderer.shadowMap.enabled = enabled;
      renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    }

    if (this.dirLight) {
      this.dirLight.castShadow = enabled;
    }
    if (this.groundShadowPlane) {
      this.groundShadowPlane.visible = enabled;
    }
    if (enabled) {
      this.fitShadowCamera();
    }
  }

  /** Start playing the 20s day cycle from 05:00 to 20:00. */
  public startPlay(): void {
    if (this.isPlaying) return;
    this.isPlaying = true;

    if (this.currentTimeMinutes >= 1200) {
      this.currentTimeMinutes = 300;
    }

    const startTimeMs = performance.now();
    const startMinutes = this.currentTimeMinutes;
    const targetMinutes = 1200; // 20:00
    const totalMinutes = targetMinutes - startMinutes;
    const durationMs = 20000.0; // ~20 seconds

    const step = () => {
      if (!this.isPlaying) return;
      const elapsed = performance.now() - startTimeMs;
      const progress = Math.min(1.0, elapsed / durationMs);
      const curMin = Math.round(startMinutes + progress * totalMinutes);
      this.setTime(curMin);

      if (progress >= 1.0) {
        this.isPlaying = false;
        this.playAnimId = null;
      } else {
        this.playAnimId = requestAnimationFrame(step);
      }
    };
    this.playAnimId = requestAnimationFrame(step);
  }

  /** Stop playing. */
  public stopPlay(): void {
    this.isPlaying = false;
    if (this.playAnimId !== null) {
      cancelAnimationFrame(this.playAnimId);
      this.playAnimId = null;
    }
  }

  /** FPS monitoring and auto-disable shadows if median FPS < 20 for 3s. */
  private startFpsMonitor(): void {
    this.fpsSamples = [];
    this.lastFrameTime = performance.now();

    const checkFps = () => {
      const now = performance.now();
      const delta = now - this.lastFrameTime;
      this.lastFrameTime = now;

      if (delta > 0 && delta < 500) {
        const instantFps = Math.min(120, 1000.0 / delta);
        this.fpsSamples.push({ time: now, fps: instantFps });

        // Keep samples from last 3000 ms
        const cutoff = now - 3000.0;
        this.fpsSamples = this.fpsSamples.filter((s) => s.time >= cutoff);

        if (this.fpsSamples.length > 0) {
          const sorted = [...this.fpsSamples.map((s) => s.fps)].sort((a, b) => a - b);
          const medianFps = Math.round(sorted[Math.floor(sorted.length / 2)]);
          this.onFpsUpdate?.(medianFps);

          // Auto-disable if median FPS stays below 20 for 3 seconds
          const sampleDuration = now - this.fpsSamples[0].time;
          if (this.shadowsEnabled && sampleDuration >= 2800 && medianFps < 20) {
            this.setShadows(false);
            const msg = "Shadows disabled: frame rate dropped below 20 FPS";
            this.onAutoDisableShadows?.(msg);
          }
        }
      }

      this.fpsAnimId = requestAnimationFrame(checkFps);
    };

    this.fpsAnimId = requestAnimationFrame(checkFps);
  }

  private stopFpsMonitor(): void {
    if (this.fpsAnimId !== null) {
      cancelAnimationFrame(this.fpsAnimId);
      this.fpsAnimId = null;
    }
    this.fpsSamples = [];
  }
}


export function setupSunHandlers(
  viewer: MasterplanViewer,
  getProjectId: () => number | null,
  showStatusPill?: (msg: string, duration?: number) => void
): SunSkyController {
  const toggleBtn = document.getElementById("toggle-sun-menu-btn");
  const panel = document.getElementById("sun-panel");
  if (panel) panel.style.zIndex = "30";
  const headerEl = document.querySelector("header");
  if (headerEl) headerEl.style.zIndex = "90"; // above menus and panels, below dialogs (.modal-backdrop is 100)
  const closeBtn = document.getElementById("close-sun-btn");
  const datePicker = document.getElementById("sun-date-picker") as HTMLInputElement | null;
  const timeSlider = document.getElementById("sun-time-slider") as HTMLInputElement | null;
  const timeDisplay = document.getElementById("sun-time-display");
  const locationBadge = document.getElementById("sun-location-badge");
  const shadowsToggle = document.getElementById("sun-shadows-toggle") as HTMLInputElement | null;
  const fpsBadge = document.getElementById("sun-fps-badge");
  const playBtn = document.getElementById("sun-play-btn");
  const playIcon = document.getElementById("sun-play-icon");
  const playText = document.getElementById("sun-play-text");
  const msgToast = document.getElementById("sun-msg-toast");

  const sunController = new SunSkyController({
    viewer,
    getProjectId,
    onFpsUpdate: (fps) => {
      if (fpsBadge) fpsBadge.textContent = `${fps} FPS`;
    },
    onAutoDisableShadows: (msg) => {
      if (shadowsToggle) shadowsToggle.checked = false;
      if (msgToast) {
        msgToast.textContent = msg;
        msgToast.style.display = "block";
        setTimeout(() => {
          if (msgToast) msgToast.style.display = "none";
        }, 4000);
      }
      showStatusPill?.(msg, 3500);
    },
  });

  (window as any).__mtSun = sunController;
  (window as any).__mtSun.sunHoursForUnit = sunHoursForUnit;

  const updateTimeUI = (minutes: number) => {
    if (timeSlider) timeSlider.value = String(minutes);
    if (timeDisplay) {
      const h = Math.floor(minutes / 60) % 24;
      const m = Math.floor(minutes % 60);
      timeDisplay.textContent = `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
    }
  };

  const openPanel = async () => {
    await sunController.activate();
    if (datePicker) {
      const y = sunController.currentDate.getUTCFullYear();
      const m = String(sunController.currentDate.getUTCMonth() + 1).padStart(2, "0");
      const d = String(sunController.currentDate.getUTCDate()).padStart(2, "0");
      datePicker.value = `${y}-${m}-${d}`;
    }
    updateTimeUI(sunController.currentTimeMinutes);
    if (shadowsToggle) shadowsToggle.checked = sunController.shadowsEnabled;
    const clock = document.getElementById("sun-clock");
    if (clock) clock.textContent = clockLabel(sunController.location.lat, sunController.location.lon);
    if (locationBadge) {
      locationBadge.textContent = `${sunController.location.lat.toFixed(2)}° N, ${sunController.location.lon.toFixed(2)}° E`;
      locationBadge.title = `Location source: ${sunController.location.source}, true north: ${sunController.location.true_north_deg}°`;
    }
    if (panel) panel.style.display = "block";
  };

  const closePanel = async () => {
    if (panel) panel.style.display = "none";
    await sunController.deactivate();
    if (playIcon) playIcon.textContent = "▶";
    if (playText) playText.textContent = "Play day (~20s)";
  };

  toggleBtn?.addEventListener("click", async () => {
    if (panel?.style.display === "none" || !panel?.style.display) {
      await openPanel();
    } else {
      await closePanel();
    }
  });

  closeBtn?.addEventListener("click", async () => {
    await closePanel();
  });

  datePicker?.addEventListener("change", async () => {
    if (datePicker.value) {
      await sunController.setDate(datePicker.value);
    }
  });

  timeSlider?.addEventListener("input", async () => {
    const min = Number(timeSlider.value);
    updateTimeUI(min);
    await sunController.setTime(min);
  });

  const applyPreset = async (presetName: string) => {
    const times = sunController.getSolarTimes();
    const offset = clockOffsetHours(sunController.location.lat, sunController.location.lon);
    let min = 720;
    if (presetName === "sunrise") {
      const h = (times.sunrise.getUTCHours() + offset + 24) % 24;
      min = h * 60 + times.sunrise.getUTCMinutes();
    } else if (presetName === "morning") {
      min = 8 * 60 + 30; // 08:30
    } else if (presetName === "noon") {
      const h = (times.solarNoon.getUTCHours() + offset + 24) % 24;
      min = h * 60 + times.solarNoon.getUTCMinutes();
    } else if (presetName === "golden") {
      const h = (times.goldenHour.getUTCHours() + offset + 24) % 24;
      min = h * 60 + times.goldenHour.getUTCMinutes();
    } else if (presetName === "sunset") {
      const h = (times.sunset.getUTCHours() + offset + 24) % 24;
      min = h * 60 + times.sunset.getUTCMinutes();
    } else if (presetName === "night") {
      min = 21 * 60; // 21:00 night
    }
    updateTimeUI(min);
    await sunController.setTime(min);
  };

  document.getElementById("sun-preset-sunrise")?.addEventListener("click", () => applyPreset("sunrise"));
  document.getElementById("sun-preset-morning")?.addEventListener("click", () => applyPreset("morning"));
  document.getElementById("sun-preset-noon")?.addEventListener("click", () => applyPreset("noon"));
  document.getElementById("sun-preset-golden")?.addEventListener("click", () => applyPreset("golden"));
  document.getElementById("sun-preset-sunset")?.addEventListener("click", () => applyPreset("sunset"));
  document.getElementById("sun-preset-night")?.addEventListener("click", () => applyPreset("night"));

  playBtn?.addEventListener("click", () => {
    if (sunController.isPlaying) {
      sunController.stopPlay();
      if (playIcon) playIcon.textContent = "▶";
      if (playText) playText.textContent = "Play day (~20s)";
    } else {
      if (playIcon) playIcon.textContent = "⏸";
      if (playText) playText.textContent = "Pause";
      sunController.startPlay();
    }
  });

  shadowsToggle?.addEventListener("change", () => {
    sunController.setShadows(shadowsToggle.checked);
  });

  const sunHoursAllBtn = document.getElementById("sun-hours-all-btn") as HTMLButtonElement | null;
  const sunHoursCancelBtn = document.getElementById("sun-hours-cancel-btn") as HTMLButtonElement | null;
  const sunHoursProgressContainer = document.getElementById("sun-hours-progress-container");
  const sunHoursProgressLabel = document.getElementById("sun-hours-progress-label");
  const sunHoursProgressPct = document.getElementById("sun-hours-progress-pct");
  const sunHoursProgressBar = document.getElementById("sun-hours-progress-bar") as HTMLElement | null;
  const sunHoursResultsContainer = document.getElementById("sun-hours-results-container");
  const sunHoursResultsSummary = document.getElementById("sun-hours-results-summary");
  const sunHoursDownloadCsvBtn = document.getElementById("sun-hours-download-csv-btn") as HTMLButtonElement | null;
  const sunHoursTableBody = document.getElementById("sun-hours-table-body");

  let isSunHoursCancelled = false;
  let lastSunHoursRows: UnitSunHoursRow[] = [];

  sunHoursCancelBtn?.addEventListener("click", () => {
    isSunHoursCancelled = true;
    if (sunHoursProgressLabel) sunHoursProgressLabel.textContent = "Cancelling…";
  });

  sunHoursAllBtn?.addEventListener("click", async () => {
    const pid = getProjectId();
    if (!pid) return;

    let unitsList: any[] = [];
    try {
      const resp = await getProjectUnits(pid);
      unitsList = resp.units || [];
    } catch (_) {
      showStatusPill?.("Failed to load units for sun hours", 3000);
      return;
    }

    if (unitsList.length === 0) {
      showStatusPill?.("No units in project", 3000);
      return;
    }

    isSunHoursCancelled = false;
    if (sunHoursAllBtn) sunHoursAllBtn.style.display = "none";
    if (sunHoursCancelBtn) sunHoursCancelBtn.style.display = "inline-block";
    if (sunHoursProgressContainer) sunHoursProgressContainer.style.display = "flex";
    if (sunHoursResultsContainer) sunHoursResultsContainer.style.display = "none";

    const targetDate = sunController.currentDate;
    const t0 = performance.now();

    try {
      const rows = await calculateSunHoursForAllUnits(
        unitsList,
        targetDate,
        viewer,
        sunController.location,
        (done, total, curUnit) => {
          const pct = total > 0 ? Math.round((done / total) * 100) : 0;
          if (sunHoursProgressLabel) {
            sunHoursProgressLabel.textContent = `Calculating ${done} of ${total} (${curUnit})…`;
          }
          if (sunHoursProgressPct) {
            sunHoursProgressPct.textContent = `${pct}%`;
          }
          if (sunHoursProgressBar) {
            sunHoursProgressBar.style.width = `${pct}%`;
          }
        },
        () => isSunHoursCancelled
      );

      lastSunHoursRows = rows;
      (window as any).__mtLastAllSunHoursRows = rows;
      const totalMs = performance.now() - t0;
      const avgMs = Math.round(totalMs / Math.max(1, rows.length));
      console.log(`[E1b-SUN-HOURS] Calculated ${rows.length} units in ${(totalMs / 1000).toFixed(2)}s (avg ${avgMs} ms/unit)`);

      if (sunHoursTableBody) {
        sunHoursTableBody.innerHTML = rows
          .map(
            (r) =>
              `<tr style="border-bottom: 1px solid rgba(255,255,255,0.05);">
                <td style="padding: 3px 6px; font-weight: 500;">${r.unit_key}</td>
                <td style="padding: 3px 6px; color: #94a3b8;">${r.building}</td>
                <td style="padding: 3px 6px; color: #94a3b8;">${r.level}</td>
                <td style="padding: 3px 6px; color: #fde047; font-weight: 600;">${r.hours.toFixed(1)} h</td>
              </tr>`
          )
          .join("");
      }

      if (sunHoursResultsSummary) {
        sunHoursResultsSummary.textContent = `${rows.length} units · avg ${avgMs} ms/unit`;
      }
      if (sunHoursResultsContainer) {
        sunHoursResultsContainer.style.display = "flex";
      }
    } finally {
      if (sunHoursAllBtn) sunHoursAllBtn.style.display = "inline-block";
      if (sunHoursCancelBtn) sunHoursCancelBtn.style.display = "none";
      if (sunHoursProgressContainer) sunHoursProgressContainer.style.display = "none";
    }
  });

  sunHoursDownloadCsvBtn?.addEventListener("click", () => {
    if (lastSunHoursRows.length === 0) return;
    const csvContent = exportSunHoursCsv(lastSunHoursRows);
    const y = sunController.currentDate.getUTCFullYear();
    const m = String(sunController.currentDate.getUTCMonth() + 1).padStart(2, "0");
    const d = String(sunController.currentDate.getUTCDate()).padStart(2, "0");
    const filename = `sun_hours_${y}-${m}-${d}.csv`;

    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  });

  return sunController;
}

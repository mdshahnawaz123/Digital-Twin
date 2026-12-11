/**
 * F1: Cinematic flight to a unit. A drone-style camera flight: high above the masterplan → sweep towards the tower →
 * circle it while the unit's floor glows → glide to the unit's facade → into the unit, ending in Walk mode.
 * Letterbox bars and a title card (tower, unit, type, area, view; never a price). Optional 🎥 recording: the flight
 * (title card and bars included) is saved as a video file on this computer (MP4 where the browser can, else WebM).
 * Start: Sales unit card → 🎬 Fly to unit / 🎥 Record video, or a link with ?fly=<unit key>.
 */
import * as THREE from "three";
import type { UnitItem } from "./types";
import type { MasterplanViewer } from "./viewer";
import type { WalkMode } from "./walk";
import { CinemaRecorder } from "./recorder";

interface Key { pos: THREE.Vector3; look: THREE.Vector3; t: number; label: string }

const GOLD = new THREE.Color(0xfbbf24);

export class FlightMode {
  public state: "idle" | "flying" | "done" = "idle";
  public progress = 0;
  public phase = "";
  public speed = 1;
  public keys: Key[] = [];
  public recording: { mime: string; bytes: number; name: string } | null = null;
  public framesDrawn = 0;
  private posCurve: THREE.CatmullRomCurve3 | null = null;
  private lookCurve: THREE.CatmullRomCurve3 | null = null;
  private t0 = 0;
  private raf = 0;
  private skip = false;
  private unit: UnitItem | null = null;
  private glow: THREE.Mesh | null = null;
  private overlay: HTMLElement | null = null;
  private recorder: CinemaRecorder | null = null;
  private title = { main: "", sub: "" };
  private recolored: Array<{ info: any; lids: number[] }> = [];
  private unitBox: THREE.Box3 | null = null;
  private roomsHidden = false;
  private edges: THREE.LineSegments | null = null;
  private hiddenRooms: Array<{ info: any; lids: number[] }> = [];

  constructor(private viewer: MasterplanViewer, private walk: WalkMode | null, private projectName: () => string) {}

  // ------------------------------------------------------------------ public API

  public async play(unit: UnitItem, opts: { record?: boolean } = {}): Promise<boolean> {
    if (this.state === "flying") return false;
    const geo = await this.unitGeometry(unit);
    if (!geo) return false;
    if (this.walk?.active) await this.walk.exit();
    this.unit = unit;
    this.keys = this.buildKeys(geo);
    this.posCurve = new THREE.CatmullRomCurve3(this.keys.map((k) => k.pos), false, "centripetal");
    this.lookCurve = new THREE.CatmullRomCurve3(this.keys.map((k) => k.look), false, "centripetal");
    const area = unit.total_area > 0 ? `${unit.total_area.toFixed(1)} m²` : "area to be confirmed";
    this.title = {
      main: unit.unit_key,
      sub: [unit.building, unit.storey, unit.unit_type, area, unit.view ? `${unit.view} view` : ""].filter(Boolean).join("  ·  "),
    };
    this.enterCinema();
    try { await (this.viewer as any).clearSelection?.(); } catch (_) { /* nothing selected */ }
    await this.hideRooms(); // a clean architectural view: only the chosen unit's rooms are shown
    await this.highlightUnit(unit, geo);
    this.unitBox = geo.unit.clone().expandByScalar(0.3);
    this.roomsHidden = false;
    this.viewer.world.camera.controls.enabled = false;
    if (opts.record) this.startRecording();
    this.state = "flying";
    this.skip = false;
    this.progress = 0;
    this.framesDrawn = 0;
    this.t0 = performance.now();
    this.raf = requestAnimationFrame(this.frame);
    return true;
  }

  /** Jump to the end of the flight (Esc / Skip). */
  public skipToEnd(): void {
    if (this.state === "flying") this.skip = true;
  }

  public info() {
    return { state: this.state, progress: this.progress, phase: this.phase, keys: this.keys.map((k) => k.label),
             recording: this.recording, framesDrawn: this.framesDrawn, duration: this.duration() };
  }

  // ------------------------------------------------------------------ geometry and path

  private duration(): number {
    return (this.keys.length ? this.keys[this.keys.length - 1].t : 18) / this.speed;
  }

  private async unitGeometry(unit: UnitItem) {
    const guids = unit.member_element_guids || [];
    if (!guids.length) return null;
    const order = [...this.viewer.loadedModels.entries()].sort(([a], [b]) => (a === unit.model_id ? -1 : b === unit.model_id ? 1 : 0));
    for (const [, info] of order) {
      const lids = (await info.model.getLocalIdsByGuids(guids)).filter((x: any) => x !== null && x !== undefined) as number[];
      if (!lids.length) continue;
      const ub = await info.model.getMergedBox(lids);
      if (!ub || ub.isEmpty()) continue;
      const vb = info.boundingBox;
      const tower = new THREE.Box3(new THREE.Vector3(vb.min.x, vb.min.y, vb.min.z), new THREE.Vector3(vb.max.x, vb.max.y, vb.max.z));
      const site = new THREE.Box3();
      for (const i of this.viewer.loadedModels.values()) {
        const b = i.boundingBox;
        if (b && Number.isFinite(b.min.x)) site.union(new THREE.Box3(new THREE.Vector3(b.min.x, b.min.y, b.min.z), new THREE.Vector3(b.max.x, b.max.y, b.max.z)));
      }
      const storey = (await this.viewer.getStoreyBoxByName(unit.storey)) || ub.clone();
      // keep the storey band to the unit's building (the same storey name can exist elsewhere)
      const band = storey.clone().intersect(tower.clone().expandByScalar(2));
      return { info, lids, unit: ub, tower, site: site.isEmpty() ? tower.clone() : site, storey: band.isEmpty() ? ub.clone() : band };
    }
    return null;
  }

  private buildKeys(g: { unit: THREE.Box3; tower: THREE.Box3; site: THREE.Box3 }): Key[] {
    const v = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);
    const uc = g.unit.getCenter(new THREE.Vector3());
    const tc = g.tower.getCenter(new THREE.Vector3());
    const sc = g.site.getCenter(new THREE.Vector3());
    const tSize = g.tower.getSize(new THREE.Vector3());
    const sSize = g.site.getSize(new THREE.Vector3());
    const R = Math.max(tSize.x, tSize.z) / 2;
    const Rs = Math.max(sSize.x, sSize.z, 60) / 2;
    const top = g.tower.max.y;
    const floor = g.unit.min.y;
    const eye = floor + 1.7;
    // the unit's side of the building (from the building centre towards the unit), horizontal
    let out = v(uc.x - tc.x, 0, uc.z - tc.z);
    if (out.length() < 0.5) out = v(sc.x - tc.x, 0, sc.z - tc.z).negate();
    if (out.length() < 0.5) out = v(1, 0, 0);
    out.normalize();
    const rot = (deg: number) => out.clone().applyAxisAngle(new THREE.Vector3(0, 1, 0), (deg * Math.PI) / 180);
    const orbitR = R * 1.8 + 25;
    const ring = (deg: number, y: number) => v(tc.x, 0, tc.z).addScaledVector(rot(deg), orbitR).setY(y);
    const lookAtFloor = v(tc.x, floor + 1.5, tc.z);
    const inside = v(uc.x, eye, uc.z);
    const facadeDist = Math.max(8, R * 0.6 + 10 - v(uc.x - tc.x, 0, uc.z - tc.z).length() * 0.5);
    return [
      { label: "aerial", pos: v(sc.x, 0, sc.z).addScaledVector(rot(-140), Rs * 1.3).setY(g.site.max.y + Math.max(Rs * 0.9, 80)), look: v(sc.x, g.site.min.y, sc.z), t: 0 },
      { label: "approach", pos: ring(-110, top + Math.max(40, tSize.y * 0.6)).addScaledVector(rot(-110), orbitR * 0.6), look: v(tc.x, (top + floor) / 2, tc.z), t: 4 },
      { label: "orbit", pos: ring(-75, top + 15), look: lookAtFloor, t: 7.5 },
      { label: "orbit", pos: ring(-35, (top + eye) / 2 + 10), look: lookAtFloor, t: 10.5 },
      { label: "floor", pos: ring(0, eye + 6), look: v(uc.x, eye, uc.z), t: 13.5 },
      { label: "facade", pos: inside.clone().addScaledVector(out, facadeDist), look: inside.clone(), t: 16 },
      { label: "inside", pos: inside.clone(), look: inside.clone().addScaledVector(out, -6), t: 18.5 },
    ];
  }

  // ------------------------------------------------------------------ animation

  private paramAt(sec: number): number {
    // keyframe times → curve parameter (keys evenly spaced on the curve), eased at both ends
    const k = this.keys;
    const T = k[k.length - 1].t;
    let s = Math.min(Math.max(sec / T, 0), 1);
    s = s < 0.5 ? 2 * s * s : 1 - Math.pow(-2 * s + 2, 2) / 2; // ease in-out
    const tt = s * T;
    let i = 0;
    while (i < k.length - 2 && tt > k[i + 1].t) i++;
    const local = (tt - k[i].t) / Math.max(k[i + 1].t - k[i].t, 1e-6);
    this.phase = k[Math.min(i + (local > 0.5 ? 1 : 0), k.length - 1)].label;
    return (i + Math.min(Math.max(local, 0), 1)) / (k.length - 1);
  }

  private frame = async (now: number) => {
    if (this.state !== "flying" || !this.posCurve || !this.lookCurve) return;
    const sec = this.skip ? Infinity : ((now - this.t0) / 1000) * this.speed;
    const total = this.keys[this.keys.length - 1].t;
    const u = this.paramAt(Math.min(sec, total));
    this.progress = Math.min(sec / total, 1);
    const cam = this.viewer.world.camera.three;
    cam.position.copy(this.posCurve.getPoint(u));
    cam.up.set(0, 1, 0);
    cam.lookAt(this.lookCurve.getPoint(u));
    cam.updateMatrixWorld(true);
    this.updateGlow(now);
    this.updateOverlay();
    if (!this.roomsHidden && this.unitBox?.containsPoint(cam.position)) {
      // entering the unit: its room volumes would fill the screen, hide them (Walk mode hides rooms anyway)
      this.roomsHidden = true;
      for (const r of this.recolored) r.info.model.setVisible(r.lids, false);
    }
    if (sec >= total) {
      await this.finish();
      return;
    }
    this.raf = requestAnimationFrame(this.frame);
  };

  private async finish(): Promise<void> {
    this.progress = 1;
    this.state = "done";
    cancelAnimationFrame(this.raf);
    // hold the last frame a moment for the video, then stop recording
    if (this.recorder) {
      await new Promise((r) => setTimeout(r, 600));
      await this.stopRecording();
    }
    await this.clearHighlight();
    this.exitCinema();
    const cam = this.viewer.world.camera;
    const last = this.keys[this.keys.length - 1];
    await cam.controls.setLookAt(last.pos.x, last.pos.y, last.pos.z, last.look.x, last.look.y, last.look.z, false);
    cam.controls.enabled = true;
    const g = this.unit?.member_element_guids?.[0];
    if (this.walk && g) await this.walk.enterAtElement(g); // continue on foot inside the unit
  }

  // ------------------------------------------------------------------ unit glow

  private async highlightUnit(_unit: UnitItem, geo: any): Promise<void> {
    await geo.info.model.setVisible(geo.lids, true);
    await geo.info.model.setColor(geo.lids, GOLD);
    await geo.info.model.setOpacity(geo.lids, 0.55);
    this.recolored = [{ info: geo.info, lids: geo.lids }];
    const s = geo.storey.getSize(new THREE.Vector3());
    const c = geo.storey.getCenter(new THREE.Vector3());
    const h = Math.max(1, Math.min(s.y, 3.6));
    this.glow = new THREE.Mesh(new THREE.BoxGeometry(s.x + 1.5, h, s.z + 1.5),
      new THREE.MeshBasicMaterial({ color: GOLD, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending }));
    this.glow.position.set(c.x, geo.storey.min.y + h / 2, c.z);
    this.glow.userData = { flightGlow: true };
    this.viewer.world.scene.three.add(this.glow);
    this.edges = new THREE.LineSegments(new THREE.EdgesGeometry(this.glow.geometry as THREE.BoxGeometry),
      new THREE.LineBasicMaterial({ color: GOLD, transparent: true, opacity: 0 }));
    this.edges.position.copy(this.glow.position);
    this.edges.userData = { flightGlow: true, edges: true };
    this.viewer.world.scene.three.add(this.edges);
    await (this.viewer.fragments.core as any).update(true);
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
  }

  private updateGlow(now: number): void {
    if (!this.glow) return;
    const on = ["orbit", "floor", "facade"].includes(this.phase);
    const m = this.glow.material as THREE.MeshBasicMaterial;
    m.opacity = on ? 0.32 + 0.16 * Math.sin(now / 260) : Math.max(0, m.opacity - 0.03);
    if (this.edges) (this.edges.material as THREE.LineBasicMaterial).opacity = on ? 0.95 : Math.max(0, (this.edges.material as THREE.LineBasicMaterial).opacity - 0.05);
  }

  private async clearHighlight(): Promise<void> {
    if (this.edges) {
      this.viewer.world.scene.three.remove(this.edges);
      this.edges.geometry.dispose();
      (this.edges.material as THREE.Material).dispose();
      this.edges = null;
    }
    if (this.glow) {
      this.viewer.world.scene.three.remove(this.glow);
      this.glow.geometry.dispose();
      (this.glow.material as THREE.Material).dispose();
      this.glow = null;
    }
    for (const r of this.recolored) {
      await r.info.model.resetColor(r.lids);
      await r.info.model.resetOpacity(r.lids);
      await r.info.model.setVisible(r.lids, this.viewer.unitsVisible);
    }
    this.recolored = [];
    for (const r of this.hiddenRooms) await r.info.model.setVisible(r.lids, this.viewer.unitsVisible);
    this.hiddenRooms = [];
    await (this.viewer.fragments.core as any).update(true);
  }

  // ------------------------------------------------------------------ cinema UI

  private enterCinema(): void {
    document.body.classList.add("cinema");
    window.dispatchEvent(new Event("resize"));
    let o = document.getElementById("flight-overlay");
    if (!o) {
      o = document.createElement("div");
      o.id = "flight-overlay";
      o.innerHTML = `<div class="bar top"></div><div class="bar bottom"></div>
        <div class="flight-title"><div class="t1"></div><div class="t2"></div></div>
        <div class="flight-progress"><i></i></div>
        <button id="flight-skip-btn" class="app-btn app-btn-sm">Skip →</button>
        <div class="flight-rec" style="display:none">● REC</div>`;
      this.viewer.container.appendChild(o);
      o.querySelector("#flight-skip-btn")!.addEventListener("click", (e) => { e.stopPropagation(); this.skipToEnd(); });
      window.addEventListener("keydown", (e) => {
        if (this.state === "flying" && e.key === "Escape") { e.stopImmediatePropagation(); this.skipToEnd(); }
      }, true);
    }
    o.style.display = "block";
    (o.querySelector(".t1") as HTMLElement).textContent = this.title.main;
    (o.querySelector(".t2") as HTMLElement).textContent = this.title.sub;
    (o.querySelector(".flight-rec") as HTMLElement).style.display = "none";
    this.overlay = o;
  }

  private titleAlpha(): number {
    // the title card fades in during the orbit and stays until the facade
    const k = this.keys;
    const T = k[k.length - 1].t;
    const sec = this.progress * T;
    const a = k[2].t, b = k[5].t;
    if (sec < a) return 0;
    if (sec < a + 1.2) return (sec - a) / 1.2;
    if (sec < b) return 1;
    return Math.max(0, 1 - (sec - b) / 1.2);
  }

  private updateOverlay(): void {
    if (!this.overlay) return;
    (this.overlay.querySelector(".flight-title") as HTMLElement).style.opacity = String(this.titleAlpha());
    (this.overlay.querySelector(".flight-progress i") as HTMLElement).style.width = `${(this.progress * 100).toFixed(1)}%`;
  }

  private exitCinema(): void {
    document.body.classList.remove("cinema");
    if (this.overlay) this.overlay.style.display = "none";
    window.dispatchEvent(new Event("resize"));
  }

  // ------------------------------------------------------------------ recording (shared recorder)

  private startRecording(): void {
    this.recorder = new CinemaRecorder(this.viewer, () => this.title, () => this.titleAlpha());
    this.recorder.start();
    const r = this.overlay?.querySelector(".flight-rec") as HTMLElement | null;
    if (r) r.style.display = "";
  }

  private async stopRecording(): Promise<void> {
    if (!this.recorder) return;
    this.recording = await this.recorder.stop(`${this.projectName() || "project"}_${this.unit?.unit_key || "unit"}_flight`);
    this.framesDrawn = this.recorder.framesDrawn;
    this.recorder = null;
  }
}

/**
 * W1: Walk mode - move through the real project at eye level like a pedestrian.
 *
 * View ▾ → 🚶 Walk, then click where to stand (a floor, a podium, the ground). Then:
 *   W A S D / arrow keys = walk · drag the mouse = look around · Shift = run · G = fly (no gravity, Q/E down/up)
 *   + / - = speed · Esc = leave · on-screen arrows for tablets.
 * Physics (no extra engine): rays into the model, cast with a small probe camera through the fragments raycaster:
 *   - down from knee height → the floor under you: you stay 1.7 m above it, step up kerbs and stairs (≤ 0.6 m) and fall
 *     off edges (gravity) until the next floor, or the site level if there is nothing below;
 *   - ahead at waist height in the walking direction → walls, glass, columns and railings stop you; doors do not;
 *   - down, half a metre ahead → a drop of more than 1 m (slab or balcony edge) stops you before it, like a
 *     pedestrian; use stairs or Fly (G) to go down. While walking you never drop more than 1 m (if a check finds a
 *     drop the edge rays missed, you are put back where the floor was). You never walk more than 0.45 m past the last
 *     check, however slow
 *     the checks are (weak PC, many models), so slow probes make walking slower, never unsafe.
 * Rooms (IfcSpace volumes) are hidden while walking so they neither block nor hide anything.
 */
import * as THREE from "three";
import type { MasterplanViewer } from "./viewer";

const EYE = 1.7;
const STEP_UP = 0.6;
const RADIUS = 0.35;
const GRAVITY = 9.81;
const WALK = 1.4; // m/s, a normal walking pace
const RUN_FACTOR = 3;
const EDGE_LOOK = 0.5; // m: where the floor ahead is checked
const MAX_DROP = 1.0; // m: a bigger drop ahead is an edge (balcony, slab edge): you stop like a pedestrian would
const MAX_BLIND = 0.45; // m: never walk further than this past the last probe (less than EDGE_LOOK, so an edge is always seen)

type Hit = { distance: number; point: THREE.Vector3; door: boolean } | null;

export class WalkMode {
  public active = false;
  public picking = false;
  public fly = false;
  public speed = WALK;
  public pos = new THREE.Vector3();
  public yaw = 0;
  public pitch = 0;
  public floorY: number | null = null;
  public blocked = false;
  public probes = 0;
  public lastProbeMs = 0;
  private vy = 0;
  private keys = new Set<string>();
  private dragging: { x: number; y: number; moved: number } | null = null;
  private probeBusy = false;
  private ahead: Hit = null;
  private aheadDir = new THREE.Vector3();
  private aheadFrom = new THREE.Vector3(); // where the walker was when the forward ray was cast
  private unchecked = 0; // metres walked in a direction no forward ray has checked yet
  public edgeAhead = false;
  private floorMisses = 0;
  public rayCasts = 0; // rays cast this walk / rays that hit something (evidence on big models)
  public rayHits = 0;
  private airborne = false; // true after choosing where to stand or leaving Fly: you may fall until you land
  private safe = new THREE.Vector3(); // last position with the floor under the feet (walking never drops > 1 m)
  public blockedBy = "";
  private groundY = 0;
  private raf = 0;
  private last = 0;
  private saved: { pos: THREE.Vector3; target: THREE.Vector3; fov: number; near: number } | null = null;
  private doorIds = new Map<any, Set<number>>();
  private hud: HTMLElement | null = null;
  /** W2: extra HUD buttons (the tour recorder adds its own); each is called after the walking HUD is built. */
  public hudExtras: Array<(hud: HTMLElement) => void> = [];
  private listeners: Array<[EventTarget, string, any, any]> = [];

  constructor(private viewer: MasterplanViewer) {}

  // ------------------------------------------------------------------ public API

  /** Next click on the 3D chooses where to stand. */
  public startPicking(): void {
    if (this.active) return;
    this.picking = true;
    this.showHud("Click where you want to stand (a floor, a podium or the ground) · Esc to cancel");
    this.listen(this.viewer.container, "click", this.onPickClick, true);
    this.listen(window, "keydown", this.onKeyDown, true);
  }

  /** Start walking with the eyes 1.7 m above `feet` (world coordinates). */
  public async enter(feet: THREE.Vector3, yaw?: number, knownFloor = false): Promise<void> {
    this.stopListening();
    this.picking = false;
    const cam = this.viewer.world.camera;
    const target = new THREE.Vector3();
    cam.controls.getTarget(target);
    const persp = cam.three as THREE.PerspectiveCamera;
    this.saved = { pos: persp.position.clone(), target, fov: persp.fov, near: persp.near };
    if (yaw === undefined) {
      const d = target.clone().sub(persp.position);
      yaw = Math.atan2(-d.x, -d.z);
    }
    this.yaw = yaw;
    this.pitch = 0;
    this.pos.set(feet.x, feet.y + EYE, feet.z);
    // a known floor (Walk in: the room's own floor level) is trusted; otherwise it is unknown until the first floor
    // ray (hover in place until then) and you may fall onto whatever is below the point you clicked
    this.floorY = knownFloor ? feet.y : null;
    this.floorMisses = 0;
    this.airborne = !knownFloor;
    this.rayCasts = 0;
    this.rayHits = 0;
    this.safe.copy(this.pos);
    this.vy = 0;
    this.boxes.clear();
    this.visCache.clear();
    this.groundY = this.siteLevel();
    cam.controls.enabled = false;
    persp.fov = 70;
    persp.near = 0.05;
    persp.updateProjectionMatrix();
    await this.prepareModels(true);
    this.active = true;
    this.showHud("");
    this.listen(window, "keydown", this.onKeyDown, true);
    this.listen(window, "keyup", this.onKeyUp, true);
    this.listen(window, "blur", () => this.keys.clear(), false);
    this.listen(this.viewer.container, "pointerdown", this.onPointerDown, true);
    this.listen(window, "pointermove", this.onPointerMove, true);
    this.listen(window, "pointerup", this.onPointerUp, true);
    this.listen(this.viewer.container, "click", this.swallow, true);
    this.listen(this.viewer.container, "dblclick", this.swallow, true);
    this.listen(this.viewer.container, "wheel", this.onWheel, { capture: true, passive: false });
    this.last = performance.now();
    this.applyCamera();
    this.raf = requestAnimationFrame(this.frame);
    this.probeLoop();
  }

  /** Stand in the middle of an element (a unit's room), on its floor. */
  public async enterAtElement(globalId: string): Promise<boolean> {
    if (this.active) await this.exit();
    for (const info of this.viewer.loadedModels.values()) {
      const lid = (await info.model.getLocalIdsByGuids([globalId]))[0];
      if (lid === null || lid === undefined) continue;
      const b = await info.model.getMergedBox([lid]);
      if (!b || b.isEmpty()) continue;
      const c = new THREE.Vector3();
      b.getCenter(c);
      await this.enter(new THREE.Vector3(c.x, b.min.y, c.z), undefined, true); // the room box starts on its floor
      return true;
    }
    return false;
  }

  public async exit(): Promise<void> {
    if (this.picking) {
      this.picking = false;
      this.stopListening();
      this.hideHud();
      return;
    }
    if (!this.active) return;
    this.active = false;
    cancelAnimationFrame(this.raf);
    this.stopListening();
    this.keys.clear();
    this.hideHud();
    await this.prepareModels(false);
    const cam = this.viewer.world.camera;
    const persp = cam.three as THREE.PerspectiveCamera;
    cam.controls.enabled = true;
    if (this.saved) {
      persp.fov = this.saved.fov;
      persp.near = this.saved.near;
      persp.updateProjectionMatrix();
      // leave the orbit camera looking at where the walk ended, from a little behind and above
      const look = this.lookDir();
      const back = this.pos.clone().addScaledVector(new THREE.Vector3(look.x, 0, look.z).normalize(), -12).add(new THREE.Vector3(0, 6, 0));
      await cam.controls.setLookAt(back.x, back.y, back.z, this.pos.x, this.pos.y - EYE, this.pos.z, false);
    }
    document.getElementById("walk-btn")?.classList.remove("active");
  }

  public state() {
    return {
      active: this.active, picking: this.picking, fly: this.fly, speed: this.speed,
      pos: { x: this.pos.x, y: this.pos.y, z: this.pos.z }, feetY: this.pos.y - EYE, floorY: this.floorY,
      yaw: this.yaw, pitch: this.pitch, blocked: this.blocked, blockedBy: this.blockedBy, edgeAhead: this.edgeAhead,
      probes: this.probes, lastProbeMs: this.lastProbeMs, rayCasts: this.rayCasts, rayHits: this.rayHits,
      groundY: this.groundY,
    };
  }

  private toggleFly(): void {
    this.fly = !this.fly;
    if (!this.fly) this.airborne = true; // fall to whatever is below when flying ends
  }

  /** For tests and the on-screen buttons. */
  public press(key: string, down: boolean): void {
    if (down) this.keys.add(key);
    else this.keys.delete(key);
  }

  // ------------------------------------------------------------------ setup

  private siteLevel(): number {
    let y = Infinity;
    for (const info of this.viewer.loadedModels.values()) {
      const b = this.modelBox(info);
      if (b) y = Math.min(y, b.min.y + 1); // modelBox is expanded by 1 m
    }
    return Number.isFinite(y) ? y : 0;
  }

  private async prepareModels(walking: boolean): Promise<void> {
    for (const info of this.viewer.loadedModels.values()) {
      if (walking) {
        // rooms (IfcSpace) and doors by category: the viewer's own room list can still be loading or empty
        try {
          const cats = await info.model.getItemsOfCategories([/^IFCSPACE$/i, /^IFCDOOR$/i]);
          const ids = (re: RegExp) => Object.entries(cats).filter(([k]) => re.test(k)).flatMap(([, v]) => v as number[]);
          this.spaceSets.set(info.model, new Set([...ids(/SPACE/i), ...(info.spaceLocalIds || [])]));
          this.doorIds.set(info.model, new Set(ids(/DOOR/i)));
        } catch (_) {
          this.spaceSets.set(info.model, new Set(info.spaceLocalIds || []));
          this.doorIds.set(info.model, new Set());
        }
      }
      const rooms = [...(this.spaceSets.get(info.model) || [])];
      if (rooms.length) await info.model.setVisible(rooms, walking ? false : this.viewer.unitsVisible);
    }
    await (this.viewer.fragments.core as any).update(true);
  }

  // ------------------------------------------------------------------ ray casting

  /**
   * Nearest VISIBLE, non-room model surface along a ray. The fragments raycaster also returns hidden items, so each
   * model near the ray is cast with raycastAll and hits on rooms (IfcSpace) and hidden items are skipped.
   */
  private async cast(origin: THREE.Vector3, dir: THREE.Vector3, maxDist = 500): Promise<Hit> {
    const canvas = this.viewer.canvas;
    const rect = canvas.getBoundingClientRect();
    // a fresh camera per ray (the worker may read it after this function yields)
    const cam = new THREE.PerspectiveCamera(5, rect.width / Math.max(rect.height, 1), 0.01, 2000);
    cam.position.copy(origin);
    if (Math.abs(dir.y) > 0.99) cam.up.set(0, 0, -1); // looking straight down/up: any horizontal "up" works
    else cam.up.set(0, 1, 0);
    cam.lookAt(origin.clone().add(dir));
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld(true);
    const mouse = new THREE.Vector2(rect.left + rect.width / 2, rect.top + rect.height / 2);
    const ray = new THREE.Ray(origin, dir);
    const near = [...this.viewer.loadedModels.values()].filter((info) => {
      if (!info.model.object.visible) return false;
      const mb = this.modelBox(info);
      return !mb || ray.intersectsBox(mb); // unknown box: cast it anyway (never skip a model by mistake)
    });
    const all: any[] = [];
    for (const info of near) all.push(await info.model.raycastAll({ camera: cam, mouse, dom: canvas }).catch(() => null));
    let best: Hit = null;
    for (let k = 0; k < near.length; k++) {
      const info = near[k];
      const hits = all[k];
      if (!hits) continue;
      const spaces = this.spaceSet(info);
      const cands = hits
        .filter((h: any) => h && h.point && !spaces.has(h.localId))
        .map((h: any) => ({ h, d: h.point.clone().sub(origin).dot(dir) }))
        .filter((c: any) => c.d >= -0.01 && c.d <= maxDist && (!best || c.d < best.distance))
        .sort((a: any, b: any) => a.d - b.d);
      for (const c of cands.slice(0, 6)) {
        const vkey = `${info.id}:${c.h.localId}`;
        let vis = this.visCache.get(vkey);
        if (vis === undefined) {
          vis = (await info.model.getVisible([c.h.localId]).catch(() => [true]))[0] !== false;
          this.visCache.set(vkey, vis);
        }
        if (!vis) continue;
        best = { distance: c.d, point: c.h.point.clone(), door: !!this.doorIds.get(info.model)?.has(c.h.localId) };
        break;
      }
    }
    // plain three.js solids (a concept's massing and gardens): same ray, nearest hit wins
    const extra = this.solidHit(new THREE.Raycaster(origin, dir, 0, maxDist));
    if (extra && (!best || extra.distance < best.distance)) best = { distance: extra.distance, point: extra.point.clone(), door: false };
    this.rayCasts++;
    if (best) this.rayHits++;
    return best;
  }

  /** Nearest visible hit on the viewer's walk solids. */
  private solidHit(rc: THREE.Raycaster): THREE.Intersection | null {
    const objs = [...(this.viewer.walkSolids || [])].filter((o) => {
      for (let p: THREE.Object3D | null = o; p; p = p.parent) if (!p.visible) return false;
      return true;
    });
    if (!objs.length) return null;
    return rc.intersectObjects(objs, true)[0] || null;
  }

  private boxes = new Map<any, THREE.Box3>();
  private visCache = new Map<string, boolean>(); // element visibility during this walk (rooms hidden, user's hide/isolate)
  private spaceSets = new Map<any, Set<number>>();

  /** The model's box from the viewer's load info (the fragments scene object can report an empty box). */
  private modelBox(info: any): THREE.Box3 | null {
    if (!this.boxes.has(info.model)) {
      const vb = info.boundingBox;
      let b: THREE.Box3 | null = null;
      if (vb && vb.min && vb.max && Number.isFinite(vb.min.x) && vb.max.x >= vb.min.x) {
        b = new THREE.Box3(new THREE.Vector3(vb.min.x, vb.min.y, vb.min.z), new THREE.Vector3(vb.max.x, vb.max.y, vb.max.z)).expandByScalar(1);
      } else {
        const o = new THREE.Box3().setFromObject(info.model.object);
        b = o.isEmpty() ? null : o.expandByScalar(1);
      }
      this.boxes.set(info.model, b as any);
    }
    return this.boxes.get(info.model) || null;
  }

  private spaceSet(info: any): Set<number> {
    return this.spaceSets.get(info.model) || new Set(info.spaceLocalIds || []);
  }

  private async probeLoop(): Promise<void> {
    while (this.active) {
      if (this.probeBusy) { await new Promise((r) => setTimeout(r, 10)); continue; }
      this.probeBusy = true;
      const t0 = performance.now();
      const move = this.moveVector(1);
      const flat = move.lengthSq() > 0 ? move.clone().normalize() : null;
      const at = this.pos.clone();
      const down = new THREE.Vector3(0, -1, 0);
      // three rays, one after the other (the fragments worker can drop results of concurrent raycasts): the floor
      // under you, the floor half a metre ahead (edges) and obstacles ahead at waist height
      // floor rays start at knee height (a step up is still found; a head inside the slab above does not matter)
      const knee = at.clone().add(new THREE.Vector3(0, STEP_UP - EYE, 0));
      const under = await this.cast(knee, down);
      const aheadDown = flat ? await this.cast(knee.clone().addScaledVector(flat, EDGE_LOOK), down) : null;
      const fwd = flat ? await this.cast(at.clone().add(new THREE.Vector3(0, STEP_UP + 0.15 - EYE, 0)), flat, 5) : null;
      if (!this.active) break;
      // Only a HIT changes the floor. "No answer" (large models can return no hit for parts outside the view) keeps
      // the current floor: you never fall because a ray came back empty. After 5 empty answers in a row with no floor
      // known at all (clicked into the void), the site level is used.
      if (under) {
        const f = knee.y - under.distance;
        const feetNow = this.pos.y - EYE;
        if (!this.airborne && !this.fly && feetNow - f > MAX_DROP) {
          // walking onto a drop the edge rays did not see (slow or empty answers): back to the last safe spot
          this.pos.x = this.safe.x;
          this.pos.z = this.safe.z;
          this.blockedBy = "edge";
          this.edgeAhead = true;
        } else {
          this.floorY = f;
        }
        this.floorMisses = 0;
      } else {
        this.floorMisses++;
      }
      if (flat) {
        this.ahead = fwd;
        this.aheadDir.copy(flat);
        this.aheadFrom.copy(at);
        const feet = at.y - EYE;
        // an edge needs a HIT below (lower floor, terrace, ground model) or the site level when the model is small
        // enough to answer reliably (both rays empty = unknown: no edge, no fall)
        const floorAhead = aheadDown ? knee.y - aheadDown.distance : under ? this.groundY : null;
        this.edgeAhead = floorAhead !== null && feet - floorAhead > MAX_DROP;
        this.unchecked = 0;
      } else {
        this.ahead = null;
        this.edgeAhead = false;
      }
      this.probes++;
      this.lastProbeMs = +(performance.now() - t0).toFixed(1);
      this.probeBusy = false;
      await new Promise((r) => setTimeout(r, 15));
    }
    this.probeBusy = false;
  }

  // ------------------------------------------------------------------ movement

  private lookDir(): THREE.Vector3 {
    return new THREE.Vector3(-Math.sin(this.yaw) * Math.cos(this.pitch), Math.sin(this.pitch), -Math.cos(this.yaw) * Math.cos(this.pitch));
  }

  private moveVector(dt: number): THREE.Vector3 {
    const k = this.keys;
    const fw = (k.has("w") || k.has("arrowup") ? 1 : 0) - (k.has("s") || k.has("arrowdown") ? 1 : 0);
    const rt = (k.has("d") || k.has("arrowright") ? 1 : 0) - (k.has("a") || k.has("arrowleft") ? 1 : 0);
    const v = new THREE.Vector3();
    if (!fw && !rt) return v;
    const f = new THREE.Vector3(-Math.sin(this.yaw), 0, -Math.cos(this.yaw));
    const r = new THREE.Vector3(Math.cos(this.yaw), 0, -Math.sin(this.yaw));
    v.addScaledVector(f, fw).addScaledVector(r, rt).normalize();
    return v.multiplyScalar(this.speed * (k.has("shift") ? RUN_FACTOR : 1) * dt);
  }

  private frame = (now: number) => {
    if (!this.active) return;
    const dt = Math.min((now - this.last) / 1000, 0.1);
    this.last = now;
    const step = this.moveVector(dt);
    this.blocked = false;
    if (step.lengthSq() > 0) {
      const dir = step.clone().normalize();
      const a = this.ahead;
      // blocked when the last forward ray (same direction) hit a non-door surface closer than radius + this step
      // how far we walked along the last probed direction since those rays were cast
      const travelled = this.pos.clone().sub(this.aheadFrom).dot(this.aheadDir);
      const sameDir = this.aheadDir.dot(dir) > 0.7;
      const wallLeft = a ? a.distance - travelled : Infinity;
      this.blockedBy = "";
      if (!this.fly && sameDir && a && !a.door && wallLeft < RADIUS + step.length()) this.blockedBy = "wall";
      else if (!this.fly && sameDir && this.edgeAhead) this.blockedBy = "edge"; // drop within 0.5 m ahead: stop here
      else if (!this.fly && sameDir && travelled + step.length() > MAX_BLIND) this.blockedBy = "waiting";
      else if (!this.fly && !sameDir && this.unchecked > 0.1) this.blockedBy = "waiting"; // new direction: first rays
      if (this.blockedBy) {
        this.blocked = this.blockedBy !== "waiting";
      } else {
        this.pos.add(step);
        if (!sameDir) this.unchecked += step.length();
      }
    }
    if (this.fly) {
      const up = (this.keys.has("e") ? 1 : 0) - (this.keys.has("q") ? 1 : 0);
      this.pos.y += up * this.speed * (this.keys.has("shift") ? RUN_FACTOR : 1) * dt;
      this.vy = 0;
    } else {
      // a floor higher than a step (a ray hit a ceiling/beam above the feet) is ignored: stay where you are
      const feetNow = this.pos.y - EYE;
      const floor = this.floorY === null
        ? (this.floorMisses >= 5 ? this.groundY : feetNow) // nothing found yet: hover; really nothing below: site level
        : this.floorY <= feetNow + STEP_UP ? this.floorY : feetNow;
      const feet = this.pos.y - EYE;
      if (feet > floor + 0.02) {
        this.vy -= GRAVITY * dt; // falling
        this.pos.y = Math.max(this.pos.y + this.vy * dt, floor + EYE);
        if (this.pos.y <= floor + EYE) this.vy = 0;
      } else {
        this.vy = 0;
        this.pos.y += (floor + EYE - this.pos.y) * Math.min(1, dt * 12); // step up smoothly
        if (this.floorY !== null && Math.abs(feet - this.floorY) < 0.1) {
          this.airborne = false; // landed
          this.safe.copy(this.pos);
        }
      }
    }
    this.applyCamera();
    this.updateHud();
    this.raf = requestAnimationFrame(this.frame);
  };

  private applyCamera(): void {
    // the orbit controls are disabled while walking and do not move the camera: set it directly
    const cam = this.viewer.world.camera.three;
    const t = this.pos.clone().add(this.lookDir());
    cam.position.copy(this.pos);
    cam.up.set(0, 1, 0);
    cam.lookAt(t);
    cam.updateMatrixWorld(true);
  }

  // ------------------------------------------------------------------ input

  private listen(t: EventTarget, type: string, fn: any, opts: any) {
    t.addEventListener(type, fn, opts);
    this.listeners.push([t, type, fn, opts]);
  }

  private stopListening() {
    for (const [t, type, fn, opts] of this.listeners) t.removeEventListener(type, fn, opts);
    this.listeners = [];
  }

  private swallow = (e: Event) => {
    if ((e.target as HTMLElement)?.closest?.("#walk-hud, [data-walk-ui]")) return; // the HUD's own buttons still work
    e.stopPropagation();
    e.preventDefault();
  };

  private onPickClick = async (e: MouseEvent) => {
    if ((e.target as HTMLElement)?.closest?.("#walk-hud, [data-walk-ui]")) return;
    e.stopPropagation();
    e.preventDefault();
    const cam = this.viewer.world.camera.three;
    let hit: any = null;
    try {
      hit = await this.viewer.fragments.raycast({ camera: cam, mouse: new THREE.Vector2(e.clientX, e.clientY), dom: this.viewer.canvas });
    } catch (_) {}
    let feet: THREE.Vector3 | null = hit?.point ? hit.point.clone() : null;
    {
      // a lawn, path or roof garden of a concept under the cursor, if nearer than the model hit
      const rect = this.viewer.canvas.getBoundingClientRect();
      const rc = new THREE.Raycaster();
      rc.setFromCamera(new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1), cam);
      const s = this.solidHit(rc);
      if (s && (!feet || s.point.distanceTo(cam.position) < feet.distanceTo(cam.position))) feet = s.point.clone();
    }
    if (!feet) {
      // nothing under the cursor: stand on the site level where the click ray meets it
      const rect = this.viewer.canvas.getBoundingClientRect();
      const ndc = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
      const rc = new THREE.Raycaster();
      rc.setFromCamera(ndc, cam);
      const p = new THREE.Vector3();
      if (rc.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), -this.siteLevel()), p)) feet = p;
    }
    if (feet) await this.enter(feet);
  };

  private onKeyDown = (e: KeyboardEvent) => {
    const tag = (document.activeElement as HTMLElement | null)?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    const k = e.key.toLowerCase();
    if (k === "escape") {
      e.stopImmediatePropagation();
      e.preventDefault();
      this.exit();
      return;
    }
    if (!this.active) return;
    if (k === "g") this.toggleFly();
    else if (k === "+" || k === "=") this.speed = Math.min(this.speed * 1.5, 30);
    else if (k === "-" || k === "_") this.speed = Math.max(this.speed / 1.5, 0.3);
    else if (["w", "a", "s", "d", "q", "e", "shift", "arrowup", "arrowdown", "arrowleft", "arrowright"].includes(k)) this.keys.add(k);
    else {
      e.stopImmediatePropagation(); // no app shortcut while walking (T = top view, F = fit all would move the camera away)
      return;
    }
    e.stopImmediatePropagation();
    e.preventDefault();
  };

  private onKeyUp = (e: KeyboardEvent) => {
    const k = e.key.toLowerCase();
    if (this.keys.delete(k) || k === "shift") {
      this.keys.delete("shift");
      e.stopImmediatePropagation();
    }
  };

  private onPointerDown = (e: PointerEvent) => {
    if ((e.target as HTMLElement)?.closest?.("#walk-hud, [data-walk-ui]")) return;
    e.stopPropagation();
    this.dragging = { x: e.clientX, y: e.clientY, moved: 0 };
  };

  private onPointerMove = (e: PointerEvent) => {
    if (!this.dragging) return;
    const dx = e.clientX - this.dragging.x, dy = e.clientY - this.dragging.y;
    this.dragging = { x: e.clientX, y: e.clientY, moved: this.dragging.moved + Math.abs(dx) + Math.abs(dy) };
    this.yaw -= dx * 0.004;
    this.pitch = Math.max(-1.4, Math.min(1.4, this.pitch - dy * 0.004));
    e.stopPropagation();
  };

  private onPointerUp = () => {
    this.dragging = null;
  };

  private onWheel = (e: WheelEvent) => {
    e.preventDefault();
    e.stopPropagation();
    this.speed = e.deltaY < 0 ? Math.min(this.speed * 1.25, 30) : Math.max(this.speed / 1.25, 0.3);
  };

  // ------------------------------------------------------------------ HUD

  private showHud(msg: string) {
    let hud = document.getElementById("walk-hud");
    if (!hud) {
      hud = document.createElement("div");
      hud.id = "walk-hud";
      this.viewer.container.appendChild(hud);
    }
    this.hud = hud;
    hud.style.display = "flex";
    if (msg) {
      hud.innerHTML = `<span class="walk-msg">🚶 ${msg}</span><button id="walk-exit-btn" class="app-btn app-btn-sm">Cancel</button>`;
    } else {
      hud.innerHTML =
        `<div class="walk-pad">` +
        [["arrowup", "▲"], ["arrowleft", "◀"], ["arrowdown", "▼"], ["arrowright", "▶"]]
          .map(([k, t]) => `<button class="walk-key" data-key="${k}" aria-label="${k.replace("arrow", "move ")}">${t}</button>`).join("") +
        `</div><div class="walk-info"><b>Walking</b> <span id="walk-readout"></span><br>` +
        `<span class="walk-help">W A S D move · drag to look · Shift run · G fly (Q/E down/up) · + − speed · Esc leave</span></div>` +
        `<button id="walk-fly-btn" class="app-btn app-btn-sm">Fly: off</button><button id="walk-exit-btn" class="app-btn app-btn-sm">Leave walk</button>`;
      hud.querySelectorAll<HTMLButtonElement>(".walk-key").forEach((b) => {
        const k = b.dataset.key!;
        b.addEventListener("pointerdown", (e) => { e.stopPropagation(); this.press(k, true); });
        for (const ev of ["pointerup", "pointerleave", "pointercancel"]) b.addEventListener(ev, () => this.press(k, false));
      });
      hud.querySelector("#walk-fly-btn")!.addEventListener("click", (e) => {
        e.stopPropagation();
        this.toggleFly();
      });
      for (const add of this.hudExtras) add(hud);
    }
    hud.querySelector("#walk-exit-btn")!.addEventListener("click", (e) => {
      e.stopPropagation();
      this.exit();
    });
  }

  private updateHud() {
    const r = document.getElementById("walk-readout");
    if (r) {
      const above = this.pos.y - EYE - this.groundY;
      const why = this.blockedBy === "wall" ? " · wall ahead" : this.blockedBy === "edge" ? " · edge ahead (use stairs or Fly)" : "";
      r.textContent = `· ${this.speed.toFixed(1)} m/s · ${above >= 0 ? "+" : ""}${above.toFixed(1)} m above site${why}`;
    }
    const f = document.getElementById("walk-fly-btn");
    if (f) f.textContent = `Fly: ${this.fly ? "on" : "off"}`;
  }

  private hideHud() {
    if (this.hud) this.hud.style.display = "none";
  }
}

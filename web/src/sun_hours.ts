import * as THREE from "three";
import { sunPosition, sunTimes, sunDirection, clockOffsetHours } from "./sun";
import { MasterplanViewer } from "./viewer";
import { ProjectLocation } from "./api";

export interface SunHoursResult {
  unitKey: string;
  date: string; // YYYY-MM-DD
  hours: number;
  samples: number;
  sunny: number;
  firstSun: string | null; // e.g. "06:15" in Dubai local time (UTC+4)
  lastSun: string | null;  // e.g. "18:45" in Dubai local time (UTC+4)
  firstSunDate?: Date | null;
  lastSunDate?: Date | null;
  durationMs?: number;
}

export interface UnitSunHoursRow {
  unit_key: string;
  building: string;
  level: string;
  hours: number;
}

export interface SunHoursRequestTag {
  unitKey: string;
  date: string;
  seq: number;
}

/**
 * Format Date as YYYY-MM-DD in UTC.
 */
export function formatDateYMD(d: Date): string {
  const y = d.getUTCFullYear();
  const m = String(d.getUTCMonth() + 1).padStart(2, "0");
  const day = String(d.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

/**
 * Shared calculation lock ensuring only one raycast loop runs at a time across the entire app.
 */
export class CalculationLock {
  private chain: Promise<any> = Promise.resolve();

  public run<T>(fn: () => Promise<T>): Promise<T> {
    const prev = this.chain;
    let release!: () => void;
    this.chain = new Promise<void>((resolve) => {
      release = resolve;
    });

    return prev
      .catch(() => {})
      .then(fn)
      .finally(() => {
        release();
      });
  }
}

export const sunHoursLock = new CalculationLock();

/**
 * Stale-result guard for unit card calculations.
 * Tags each request with a counter so only the latest request may update UI or lastResult.
 */
export class SunHoursCardGuard {
  private activeSeq = 0;
  private latestTag: SunHoursRequestTag | null = null;
  private lastResult: SunHoursResult | null = null;

  public createRequest(unitKey: string, date: string): { tag: SunHoursRequestTag; isCurrent: () => boolean } {
    const seq = ++this.activeSeq;
    const tag: SunHoursRequestTag = { unitKey, date, seq };
    this.latestTag = tag;
    return {
      tag,
      isCurrent: () => this.latestTag?.seq === seq,
    };
  }

  public shouldApplyResult(tag: SunHoursRequestTag): boolean {
    return this.latestTag !== null && this.latestTag.seq === tag.seq;
  }

  public applyResult(tag: SunHoursRequestTag, res: SunHoursResult): boolean {
    if (!this.shouldApplyResult(tag)) {
      return false; // Stale! Older result never written
    }
    this.lastResult = res;
    return true;
  }

  public getLatestTag(): SunHoursRequestTag | null {
    return this.latestTag;
  }

  public getLastResult(): SunHoursResult | null {
    return this.lastResult;
  }

  public reset(): void {
    this.activeSeq = 0;
    this.latestTag = null;
    this.lastResult = null;
  }
}

export const cardSunHoursGuard = new SunHoursCardGuard();

/**
 * Return an array of Date objects spaced 15 minutes apart between sunrise and sunset
 * for the given calendar date and coordinates.
 */
export function getSunHourSampleTimes(date: Date, lat: number, lon: number): Date[] {
  const times = sunTimes(date, lat, lon);
  const samples: Date[] = [];
  const stepMs = 15 * 60 * 1000; // 15 minutes
  const endMs = times.sunset.getTime();

  for (let t = times.sunrise.getTime(); t <= endMs; t += stepMs) {
    samples.push(new Date(t));
  }

  return samples;
}

/**
 * Calculate the raycast origin just outside the unit box on the sun side:
 * unit box centre + horizontal part of d (normalised) * (half the box size in that direction + 0.6 m),
 * at floor + 1.5 m.
 */
export function calculateSunOrigin(box: THREE.Box3, sunDir: THREE.Vector3): THREE.Vector3 {
  const center = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3());
  const floorY = box.min.y;

  const h = new THREE.Vector3(sunDir.x, 0, sunDir.z);
  if (h.lengthSq() < 1e-8) {
    return new THREE.Vector3(center.x, floorY + 1.5, center.z);
  }
  h.normalize();

  const halfX = size.x / 2;
  const halfZ = size.z / 2;
  const tx = Math.abs(h.x) > 1e-6 ? halfX / Math.abs(h.x) : Infinity;
  const tz = Math.abs(h.z) > 1e-6 ? halfZ / Math.abs(h.z) : Infinity;
  const distToEdge = Math.min(tx, tz);
  const offset = distToEdge + 0.6;

  return new THREE.Vector3(
    center.x + h.x * offset,
    floorY + 1.5,
    center.z + h.z * offset
  );
}

/**
 * Find the 3D bounding box for a unit by querying its member elements across loaded models.
 */
export async function getUnitBox(viewer: MasterplanViewer, unit: any): Promise<THREE.Box3 | null> {
  const guids: string[] = unit.member_element_guids || [];
  if (guids.length === 0) return null;

  let targetBox: THREE.Box3 | null = null;
  const models = (viewer as any).unitModelsFirst ? (viewer as any).unitModelsFirst(unit) : [...viewer.loadedModels.entries()];

  for (const [, info] of models) {
    try {
      const lids = (await info.model.getLocalIdsByGuids(guids)).filter(
        (id: any): id is number => id !== null && id !== undefined
      );
      if (lids.length > 0) {
        const b = await info.model.getMergedBox(lids);
        if (b && !b.isEmpty() && Number.isFinite(b.min.x)) {
          if (info.model?.object) {
            info.model.object.updateMatrix();
            info.model.object.updateMatrixWorld(true);
            b.applyMatrix4(info.model.object.matrixWorld);
          }
          if (!targetBox) targetBox = b.clone();
          else targetBox.union(b);
        }
      }
    } catch (_) {}
    if (unit.model_id && targetBox) break;
  }

  return targetBox && !targetBox.isEmpty() && Number.isFinite(targetBox.min.x) ? targetBox : null;
}

/**
 * Reusable raycasting context that caches model bounding boxes, room (IfcSpace) IDs, and element visibility.
 */
export class SunRaycastContext {
  public spaceSets = new Map<any, Set<number>>();
  public boxes = new Map<any, THREE.Box3 | null>();
  public visCache = new Map<string, boolean>();

  public getModelBox(info: any): THREE.Box3 | null {
    if (!this.boxes.has(info.model)) {
      const vb = info.boundingBox;
      let b: THREE.Box3 | null = null;
      if (vb && vb.min && vb.max && Number.isFinite(vb.min.x) && vb.max.x >= vb.min.x) {
        b = new THREE.Box3(
          new THREE.Vector3(vb.min.x, vb.min.y, vb.min.z),
          new THREE.Vector3(vb.max.x, vb.max.y, vb.max.z)
        ).expandByScalar(1);
      } else if (info.model?.object) {
        try {
          const o = new THREE.Box3().setFromObject(info.model.object);
          b = o.isEmpty() ? null : o.expandByScalar(1);
        } catch (_) {
          b = null;
        }
      }
      this.boxes.set(info.model, b);
    }
    return this.boxes.get(info.model) || null;
  }

  public async getSpaceSet(info: any): Promise<Set<number>> {
    let set = this.spaceSets.get(info.model);
    if (!set) {
      try {
        const cats = await info.model.getItemsOfCategories([/^IFCSPACE$/i]);
        const ids = Object.entries(cats || {})
          .filter(([k]) => /SPACE/i.test(k))
          .flatMap(([, v]) => v as number[]);
        set = new Set([...ids, ...(info.spaceLocalIds || [])]);
      } catch (_) {
        set = new Set(info.spaceLocalIds || []);
      }
      this.spaceSets.set(info.model, set);
    }
    return set;
  }

  /**
   * Cast a ray towards the sun using the ThatOpen / fragments raycaster.
   * Returns true if a visible non-room element blocks the ray within maxDist.
   * Returns false if clear (sun reaches the facade).
   */
  public async castRay(
    viewer: MasterplanViewer,
    origin: THREE.Vector3,
    dir: THREE.Vector3,
    maxDist = 2000
  ): Promise<boolean> {
    const canvas = viewer.canvas;
    const rect = canvas ? canvas.getBoundingClientRect() : { left: 0, top: 0, width: 800, height: 600 };
    const w = rect.width > 0 ? rect.width : 800;
    const h = rect.height > 0 ? rect.height : 600;

    // Fresh camera per ray as in walk.ts cast()
    const cam = new THREE.PerspectiveCamera(5, w / Math.max(h, 1), 0.01, maxDist);
    cam.position.copy(origin);
    if (Math.abs(dir.y) > 0.99) cam.up.set(0, 0, -1);
    else cam.up.set(0, 1, 0);
    cam.lookAt(origin.clone().add(dir));
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld(true);

    const mouse = new THREE.Vector2(rect.left + w / 2, rect.top + h / 2);
    const ray = new THREE.Ray(origin, dir);

    let near = [...viewer.loadedModels.values()].filter((info) => {
      if (!info.model.object.visible) return false;
      const mb = this.getModelBox(info);
      return !mb || ray.intersectsBox(mb);
    });
    if (near.length === 0) {
      near = [...viewer.loadedModels.values()].filter((info) => info.model?.object?.visible);
    }

    for (const info of near) {
      let hits: any[] | null = null;
      try {
        hits = await info.model.raycastAll({ camera: cam, mouse, dom: canvas });
      } catch (_) {
        hits = null;
      }
      if (!hits || hits.length === 0) continue;

      const spaces = await this.getSpaceSet(info);
      const cands = hits
        .filter((h: any) => h && h.point && !spaces.has(h.localId))
        .map((h: any) => ({ h, d: h.point.clone().sub(origin).dot(dir) }))
        .filter((c: any) => c.d >= 0.05 && c.d <= maxDist)
        .sort((a: any, b: any) => a.d - b.d);

      for (const c of cands.slice(0, 6)) {
        const vkey = `${info.id}:${c.h.localId}`;
        let vis = this.visCache.get(vkey);
        if (vis === undefined) {
          try {
            vis = (await info.model.getVisible([c.h.localId]))[0] !== false;
          } catch (_) {
            vis = true;
          }
          this.visCache.set(vkey, vis);
        }
        if (!vis) continue;

        // Blocked by a visible non-space element
        return true;
      }
    }

    return false; // Clear line of sight
  }
}

/**
 * Estimate direct sun hours for a single unit on a given date.
 */
export async function sunHoursForUnit(
  unit: any,
  date: Date | string,
  viewer: MasterplanViewer,
  location?: ProjectLocation,
  ctx?: SunRaycastContext,
  isCancelled?: () => boolean
): Promise<SunHoursResult> {
  const started = performance.now();
  const loc: ProjectLocation = location || {
    lat: 24.963,
    lon: 55.15,
    source: "default",
    true_north_deg: 0.0,
  };

  let targetDate: Date;
  let dateStr: string;
  if (typeof date === "string") {
    dateStr = date.split("T")[0];
    const [y, m, d] = dateStr.split("-").map(Number);
    targetDate = new Date(Date.UTC(y, m - 1, d, 12, 0, 0));
  } else {
    dateStr = formatDateYMD(date);
    targetDate = date;
  }
  const unitKey = unit?.unit_key || "";

  const box = await getUnitBox(viewer, unit);
  if (!box) {
    return {
      unitKey,
      date: dateStr,
      hours: 0,
      samples: 0,
      sunny: 0,
      firstSun: null,
      lastSun: null,
      firstSunDate: null,
      lastSunDate: null,
      durationMs: performance.now() - started,
    };
  }

  const sampleDates = getSunHourSampleTimes(targetDate, loc.lat, loc.lon);
  const context = ctx || new SunRaycastContext();

  let sunnyCount = 0;
  let firstSunDate: Date | null = null;
  let lastSunDate: Date | null = null;

  const pad = (n: number) => String(n).padStart(2, "0");
  const toDubaiTimeStr = (d: Date) => {
    const h = (d.getUTCHours() + clockOffsetHours(loc.lat, loc.lon) + 24) % 24;
    const m = d.getUTCMinutes();
    return `${pad(h)}:${pad(m)}`;
  };

  for (const sDate of sampleDates) {
    if (isCancelled && isCancelled()) {
      break;
    }

    const pos = sunPosition(sDate, loc.lat, loc.lon);
    if (pos.elevation <= 0) continue;

    const sunDir = sunDirection(pos.elevation, pos.azimuth, loc.true_north_deg);
    const origin = calculateSunOrigin(box, sunDir);

    const hit = await context.castRay(viewer, origin, sunDir, 2000);
    if (!hit) {
      sunnyCount++;
      if (!firstSunDate) firstSunDate = sDate;
      lastSunDate = sDate;
    }
  }

  const hours = Number((sunnyCount * 0.25).toFixed(1));

  return {
    unitKey,
    date: dateStr,
    hours,
    samples: sampleDates.length,
    sunny: sunnyCount,
    firstSun: firstSunDate ? toDubaiTimeStr(firstSunDate) : null,
    lastSun: lastSunDate ? toDubaiTimeStr(lastSunDate) : null,
    firstSunDate,
    lastSunDate,
    durationMs: performance.now() - started,
  };
}

/**
 * Perform a card calculation with queue lock and stale-result guard.
 * Returns null if superseded by a newer card request.
 */
export async function calculateSunHoursForCard(
  unit: any,
  date: Date | string,
  viewer: MasterplanViewer,
  location?: ProjectLocation
): Promise<SunHoursResult | null> {
  const unitKey = unit?.unit_key || "";
  const dateStr = typeof date === "string" ? date.split("T")[0] : formatDateYMD(date);
  const req = cardSunHoursGuard.createRequest(unitKey, dateStr);

  return sunHoursLock.run(async () => {
    // If superseded while waiting in queue, abort immediately
    if (!req.isCurrent()) {
      return null;
    }

    const res = await sunHoursForUnit(
      unit,
      date,
      viewer,
      location,
      undefined,
      () => !req.isCurrent()
    );

    if (!cardSunHoursGuard.applyResult(req.tag, res)) {
      // Stale! Newer request was initiated, discard this result
      return null;
    }

    return res;
  });
}

/**
 * Calculate direct sun hours for all units with geometry for the chosen date.
 * Yields after each unit to ensure the browser UI stays responsive, acquiring
 * the shared lock per unit so card requests can interleave smoothly.
 */
export async function calculateSunHoursForAllUnits(
  units: any[],
  date: Date | string,
  viewer: MasterplanViewer,
  location: ProjectLocation,
  onProgress?: (done: number, total: number, curUnit: string) => void,
  isCancelled?: () => boolean
): Promise<UnitSunHoursRow[]> {
  const context = new SunRaycastContext();
  const rows: UnitSunHoursRow[] = [];

  // Filter units with member element guids (units with geometry)
  const geomUnits = units.filter((u) => u.member_element_guids && u.member_element_guids.length > 0);
  const total = geomUnits.length;

  for (let i = 0; i < total; i++) {
    if (isCancelled?.()) break;

    const u = geomUnits[i];
    onProgress?.(i, total, u.unit_key);

    const res = await sunHoursLock.run(async () => {
      if (isCancelled?.()) return null;
      return await sunHoursForUnit(u, date, viewer, location, context, isCancelled);
    });

    if (isCancelled?.()) break;

    if (res) {
      rows.push({
        unit_key: u.unit_key,
        building: u.building || "",
        level: u.storey || u.level || "",
        hours: res.hours,
      });
    }

    onProgress?.(i + 1, total, u.unit_key);

    // Yield to the event loop so UI stays completely responsive
    await new Promise((resolve) => setTimeout(resolve, 0));
  }

  return rows;
}

/**
 * Export results table as CSV string.
 */
export function exportSunHoursCsv(rows: UnitSunHoursRow[]): string {
  const header = "unit,building,level,hours";
  const lines = rows.map((r) => `"${r.unit_key}","${r.building}","${r.level}",${r.hours.toFixed(1)}`);
  return [header, ...lines].join("\n") + "\n";
}

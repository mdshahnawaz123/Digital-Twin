/**
 * Q3 stage A: remembered massing. After a model has loaded once, its real world box is remembered in this browser
 * (localStorage, a few hundred bytes per model). On the next open the placeholder is drawn at that true size and place
 * at once, so the whole masterplan's massing is on screen before any model has loaded. The key includes the model's
 * sha256 and placement, so a re-upload or a move falls back to the plain placeholder until the model loads again.
 * Nothing is sent anywhere; storage failures are ignored (private window, quota).
 */
export interface Box { min: { x: number; y: number; z: number }; max: { x: number; y: number; z: number } }
interface Rec { id: number; sha256?: string | null; place_x: number; place_y: number; place_z: number; place_rot_deg: number }

const PREFIX = "mt-massing-v1:";

export function massingKey(r: Rec): string {
  const p = [r.place_x, r.place_y, r.place_z, r.place_rot_deg].map((v) => Number(v || 0).toFixed(3)).join(",");
  return `${PREFIX}${r.id}:${r.sha256 || "nohash"}:${p}`;
}

function valid(b: any): b is Box {
  const ok = (v: any) => v && ["x", "y", "z"].every((k) => Number.isFinite(v[k]));
  if (!b || !ok(b.min) || !ok(b.max)) return false;
  const s = ["x", "y", "z"].map((k) => b.max[k] - b.min[k]);
  return s.every((d) => d >= 0 && d < 5000); // a sane building, not a broken box
}

export function rememberMassing(r: Rec, box: Box): void {
  if (!valid(box)) return;
  try {
    // forget older keys of this model (other sha or placement)
    const mine = `${PREFIX}${r.id}:`;
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const k = localStorage.key(i);
      if (k && k.startsWith(mine)) localStorage.removeItem(k);
    }
    const round = (v: { x: number; y: number; z: number }) => ({ x: +v.x.toFixed(2), y: +v.y.toFixed(2), z: +v.z.toFixed(2) });
    localStorage.setItem(massingKey(r), JSON.stringify({ min: round(box.min), max: round(box.max) }));
  } catch (_) { /* storage unavailable */ }
}

export function recalledMassing(r: Rec): Box | null {
  try {
    const raw = localStorage.getItem(massingKey(r));
    if (!raw) return null;
    const b = JSON.parse(raw);
    return valid(b) ? b : null;
  } catch (_) {
    return null;
  }
}

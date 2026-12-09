import { describe, expect, it } from "vitest";
import { poseAt, preparePath, type TourPoint } from "../src/tours";

const P = (x: number, t: number, yaw = 0): TourPoint => ({ x, y: 1.7, z: 0, yaw, pitch: 0, t });

describe("W2 tour path", () => {
  it("shortens long pauses but keeps walking pace", () => {
    const path = preparePath([P(0, 0), P(1, 1), P(1, 1.2), P(1, 10), P(2, 11)]);
    const total = path[path.length - 1].t;
    expect(total).toBeLessThan(3.5); // the 8.8 s standstill is shortened
    expect(total).toBeGreaterThan(1.9);
  });

  it("shortens a standstill sampled every 0.2 s", () => {
    const raw = [P(0, 0), P(1, 0.2)];
    for (let t = 0.4; t <= 5; t += 0.2) raw.push(P(1, t));
    raw.push(P(2, 5.2));
    const path = preparePath(raw);
    expect(path[path.length - 1].t).toBeLessThan(1.2);
  });

  it("unwraps yaw so a turn across ±π does not spin the long way", () => {
    const path = preparePath([P(0, 0, 3.0), P(0.5, 0.2, -3.0), P(1, 0.4, -2.9)]);
    for (let i = 1; i < path.length; i++) expect(Math.abs(path[i].yaw - path[i - 1].yaw)).toBeLessThan(0.5);
  });

  it("poses start and end exactly on the route and stay finite", () => {
    const pts = [P(0, 0), P(1, 0.2), P(2, 0.4), P(4, 0.6), P(4, 0.8, 1)];
    const path = preparePath(pts);
    expect(poseAt(path, -1).x).toBe(0);
    const end = poseAt(path, 99);
    expect(end.x).toBe(4);
    expect(end.yaw).toBe(1);
    for (let t = 0; t <= path[path.length - 1].t; t += 0.05) {
      const p = poseAt(path, t);
      for (const k of ["x", "y", "z", "yaw", "pitch"] as const) expect(Number.isFinite(p[k])).toBe(true);
    }
  });
});

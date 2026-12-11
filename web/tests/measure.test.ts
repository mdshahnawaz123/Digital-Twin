import { describe, it, expect } from "vitest";
import { distance3D, heightDifference, polygonArea3D, Point3D } from "../src/measure";

describe("3D Measurement Mathematics", () => {
  it("calculates accurate 3D Euclidean distances", () => {
    const p1: Point3D = { x: 0, y: 0, z: 0 };
    const p2: Point3D = { x: 3, y: 4, z: 0 };
    expect(distance3D(p1, p2)).toBeCloseTo(5.0, 5);

    const p3: Point3D = { x: 1, y: 2, z: 3 };
    const p4: Point3D = { x: 4, y: 6, z: 3 }; // dx=3, dy=4, dz=0
    expect(distance3D(p3, p4)).toBeCloseTo(5.0, 5);

    const p5: Point3D = { x: 0, y: 0, z: 0 };
    const p6: Point3D = { x: 2, y: 3, z: 6 }; // 4 + 9 + 36 = 49 -> 7
    expect(distance3D(p5, p6)).toBeCloseTo(7.0, 5);
  });

  it("calculates vertical height differences", () => {
    const p1: Point3D = { x: 10, y: 2.5, z: 30 };
    const p2: Point3D = { x: 50, y: 15.0, z: -10 };
    expect(heightDifference(p1, p2)).toBeCloseTo(12.5, 5);

    const p3: Point3D = { x: 0, y: -4.2, z: 0 };
    const p4: Point3D = { x: 0, y: 5.8, z: 0 };
    expect(heightDifference(p3, p4)).toBeCloseTo(10.0, 5);
  });

  it("calculates area on horizontal XZ plane (floor slab)", () => {
    // 10m x 20m horizontal rectangular slab at elevation Y=3.5
    const rect: Point3D[] = [
      { x: 0, y: 3.5, z: 0 },
      { x: 10, y: 3.5, z: 0 },
      { x: 10, y: 3.5, z: 20 },
      { x: 0, y: 3.5, z: 20 },
    ];
    expect(polygonArea3D(rect)).toBeCloseTo(200.0, 5);
  });

  it("calculates area on vertical XY plane (wall surface)", () => {
    // 8m length x 4m height wall at Z=12
    const wall: Point3D[] = [
      { x: 0, y: 0, z: 12 },
      { x: 8, y: 0, z: 12 },
      { x: 8, y: 4, z: 12 },
      { x: 0, y: 4, z: 12 },
    ];
    expect(polygonArea3D(wall)).toBeCloseTo(32.0, 5);
  });

  it("calculates triangle area correctly in 3D", () => {
    // Right triangle with legs 6m and 8m -> Area = 24 m²
    const tri: Point3D[] = [
      { x: 0, y: 0, z: 0 },
      { x: 6, y: 0, z: 0 },
      { x: 0, y: 8, z: 0 },
    ];
    expect(polygonArea3D(tri)).toBeCloseTo(24.0, 5);
  });

  it("handles tilted/rotated planes invariant under rotation", () => {
    // 10m x 10m square tilted at 45 degrees along X axis
    // Expected area is 100 m²
    const s = 10 / Math.SQRT2;
    const tilted: Point3D[] = [
      { x: 0, y: 0, z: 0 },
      { x: 10, y: 0, z: 0 },
      { x: 10, y: s, z: s },
      { x: 0, y: s, z: s },
    ];
    expect(polygonArea3D(tilted)).toBeCloseTo(100.0, 4);
  });

  it("returns 0 for degenerate polygons (< 3 points or colinear)", () => {
    expect(polygonArea3D([])).toBe(0.0);
    expect(polygonArea3D([{ x: 1, y: 1, z: 1 }])).toBe(0.0);
    expect(polygonArea3D([{ x: 0, y: 0, z: 0 }, { x: 5, y: 5, z: 5 }])).toBe(0.0);

    const colinear: Point3D[] = [
      { x: 0, y: 0, z: 0 },
      { x: 2, y: 2, z: 2 },
      { x: 4, y: 4, z: 4 },
    ];
    expect(polygonArea3D(colinear)).toBeCloseTo(0.0, 5);
  });
});

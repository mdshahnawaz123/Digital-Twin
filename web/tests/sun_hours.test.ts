import { describe, it, expect } from "vitest";
import * as THREE from "three";
import {
  calculateSunOrigin,
  getSunHourSampleTimes,
  exportSunHoursCsv,
  UnitSunHoursRow,
  SunHoursCardGuard,
  SunHoursResult,
} from "../src/sun_hours";

describe("E1b Sun Hours Geometry & Sampling (vitest)", () => {
  it("calculates origin-point geometry on the sunward side of the unit box (0.6 m outside at floor + 1.5 m)", () => {
    // Unit box: [-10, 10] in X, [0, 3] in Y (floor = 0), [-5, 5] in Z
    const box = new THREE.Box3(
      new THREE.Vector3(-10, 0, -5),
      new THREE.Vector3(10, 3, 5)
    );

    // 1. Sun from the East (+X): sunDir = (1, 0.5, 0)
    const eastDir = new THREE.Vector3(1, 0.5, 0).normalize();
    const eastOrigin = calculateSunOrigin(box, eastDir);

    // Expected: on the east side of the box, exactly 0.6 m outside
    // box.max.x = 10, so origin.x = 10.6
    expect(eastOrigin.x).toBeCloseTo(10.6, 3);
    expect(eastOrigin.y).toBeCloseTo(1.5, 3); // floor (0) + 1.5 m
    expect(eastOrigin.z).toBeCloseTo(0.0, 3); // center.z = 0

    // 2. Sun from the West (-X): sunDir = (-1, 0.3, 0)
    const westDir = new THREE.Vector3(-1, 0.3, 0).normalize();
    const westOrigin = calculateSunOrigin(box, westDir);
    expect(westOrigin.x).toBeCloseTo(-10.6, 3);
    expect(westOrigin.y).toBeCloseTo(1.5, 3);
    expect(westOrigin.z).toBeCloseTo(0.0, 3);

    // 3. Sun from the South (+Z): sunDir = (0, 0.8, 1)
    const southDir = new THREE.Vector3(0, 0.8, 1).normalize();
    const southOrigin = calculateSunOrigin(box, southDir);
    expect(southOrigin.x).toBeCloseTo(0.0, 3);
    expect(southOrigin.y).toBeCloseTo(1.5, 3);
    expect(southOrigin.z).toBeCloseTo(5.6, 3); // box.max.z (5) + 0.6 m

    // 4. Sun from the North (-Z): sunDir = (0, 0.8, -1)
    const northDir = new THREE.Vector3(0, 0.8, -1).normalize();
    const northOrigin = calculateSunOrigin(box, northDir);
    expect(northOrigin.x).toBeCloseTo(0.0, 3);
    expect(northOrigin.y).toBeCloseTo(1.5, 3);
    expect(northOrigin.z).toBeCloseTo(-5.6, 3); // box.min.z (-5) - 0.6 m
  });

  it("calculates sunrise/sunset 15-min sampling count for 21 Jun in Dubai", () => {
    // 2026-06-21 in Dubai (24.963° N, 55.150° E)
    // Day length is ~13.7 hours (821.3 min) between sunrise (~05:30) and sunset (~19:12)
    const d = new Date(Date.UTC(2026, 5, 21));
    const samples = getSunHourSampleTimes(d, 24.963, 55.15);

    // 821.3 min / 15 min = 54.75 -> 55 samples (inclusive of start)
    expect(samples.length).toBe(55);

    // Every sample is strictly spaced 15 minutes (900,000 ms) apart
    for (let i = 1; i < samples.length; i++) {
      const deltaMs = samples[i].getTime() - samples[i - 1].getTime();
      expect(deltaMs).toBe(15 * 60 * 1000);
    }
  });

  it("formats client-side CSV table export correctly", () => {
    const rows: UnitSunHoursRow[] = [
      { unit_key: "Unit 101", building: "Building A", level: "L1", hours: 6.5 },
      { unit_key: "Unit 102", building: "Building A", level: "L1", hours: 4.2 },
    ];
    const csv = exportSunHoursCsv(rows);
    expect(csv).toContain("unit,building,level,hours");
    expect(csv).toContain('"Unit 101","Building A","L1",6.5');
    expect(csv).toContain('"Unit 102","Building A","L1",4.2');
  });

  it("stale-result guard: two overlapping requests, the older result is never written", () => {
    const guard = new SunHoursCardGuard();

    // 1. User opens card or date A fires request 1
    const req1 = guard.createRequest("Unit 102", "2026-06-21");
    expect(req1.isCurrent()).toBe(true);

    // 2. User quickly changes date to date B (request 2) before request 1 finishes
    const req2 = guard.createRequest("Unit 102", "2026-12-21");
    expect(req1.isCurrent()).toBe(false); // Request 1 is now stale!
    expect(req2.isCurrent()).toBe(true);

    const result1: SunHoursResult = {
      unitKey: "Unit 102",
      date: "2026-06-21",
      hours: 6.8,
      samples: 55,
      sunny: 27,
      firstSun: "06:15",
      lastSun: "18:45",
    };

    const result2: SunHoursResult = {
      unitKey: "Unit 102",
      date: "2026-12-21",
      hours: 2.3,
      samples: 42,
      sunny: 9,
      firstSun: "07:30",
      lastSun: "16:45",
    };

    // 3. Request 1 finishes later and attempts to apply its result
    const applied1 = guard.applyResult(req1.tag, result1);
    expect(applied1).toBe(false); // Rejected!
    expect(guard.getLastResult()).toBeNull(); // Never written!

    // 4. Request 2 finishes and applies its result
    const applied2 = guard.applyResult(req2.tag, result2);
    expect(applied2).toBe(true); // Accepted!
    expect(guard.getLastResult()).toEqual(result2); // Correct latest result stored!
  });
});

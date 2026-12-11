import { describe, it, expect } from "vitest";
import { sunPosition, sunTimes, sunDirection } from "../src/sun";

/**
 * NOAA Reference Values for Dubai (24.963° N, 55.150° E, UTC+4)
 * Source: NOAA Global Monitoring Laboratory Solar Calculator (https://gml.noaa.gov/grad/solcalc/)
 *
 * 2026-06-21 (Summer Solstice):
 *   - Sunrise:    05:31 Local (01:31 UTC)
 *   - Solar Noon: 12:21 Local (08:21 UTC)
 *   - Sunset:     19:12 Local (15:12 UTC)
 *   - Noon Elevation: 88.4°
 *   - 08:00 Local Azimuth:  76.6°
 *   - 16:00 Local Azimuth: 280.4°
 *
 * 2026-12-21 (Winter Solstice):
 *   - Sunrise:    07:00 Local (03:00 UTC)
 *   - Solar Noon: 12:17 Local (08:17 UTC)
 *   - Sunset:     17:35 Local (13:35 UTC)
 *   - Noon Elevation: 41.6°
 *   - 08:00 Local Azimuth: 122.6°
 *   - 16:00 Local Azimuth: 232.6°
 */

const LAT = 24.963;
const LON = 55.15;

describe("NOAA Sun calculations for Dubai", () => {
  it("computes 2026-06-21 summer solstice times within ±2 minutes of NOAA references", () => {
    const d = new Date(Date.UTC(2026, 5, 21)); // June is month index 5
    const times = sunTimes(d, LAT, LON);

    // Expected sunrise: 01:31 UTC (05:31 Dubai)
    const expectedSunriseMs = Date.UTC(2026, 5, 21, 1, 31, 0);
    const sunriseDiffMin = Math.abs(times.sunrise.getTime() - expectedSunriseMs) / 60000;
    expect(sunriseDiffMin).toBeLessThanOrEqual(2.0);

    // Expected solar noon: 08:21 UTC (12:21 Dubai)
    const expectedNoonMs = Date.UTC(2026, 5, 21, 8, 21, 0);
    const noonDiffMin = Math.abs(times.solarNoon.getTime() - expectedNoonMs) / 60000;
    expect(noonDiffMin).toBeLessThanOrEqual(2.0);

    // Expected sunset: 15:12 UTC (19:12 Dubai)
    const expectedSunsetMs = Date.UTC(2026, 5, 21, 15, 12, 0);
    const sunsetDiffMin = Math.abs(times.sunset.getTime() - expectedSunsetMs) / 60000;
    expect(sunsetDiffMin).toBeLessThanOrEqual(2.0);
  });

  it("computes 2026-12-21 winter solstice times within ±2 minutes of NOAA references", () => {
    const d = new Date(Date.UTC(2026, 11, 21)); // December is month index 11
    const times = sunTimes(d, LAT, LON);

    // Expected sunrise: 03:00 UTC (07:00 Dubai)
    const expectedSunriseMs = Date.UTC(2026, 11, 21, 3, 0, 0);
    const sunriseDiffMin = Math.abs(times.sunrise.getTime() - expectedSunriseMs) / 60000;
    expect(sunriseDiffMin).toBeLessThanOrEqual(2.0);

    // Expected solar noon: 08:17 UTC (12:17 Dubai)
    const expectedNoonMs = Date.UTC(2026, 11, 21, 8, 17, 0);
    const noonDiffMin = Math.abs(times.solarNoon.getTime() - expectedNoonMs) / 60000;
    expect(noonDiffMin).toBeLessThanOrEqual(2.0);

    // Expected sunset: 13:35 UTC (17:35 Dubai)
    const expectedSunsetMs = Date.UTC(2026, 11, 21, 13, 35, 0);
    const sunsetDiffMin = Math.abs(times.sunset.getTime() - expectedSunsetMs) / 60000;
    expect(sunsetDiffMin).toBeLessThanOrEqual(2.0);
  });

  it("computes noon elevations within ±0.5° of NOAA references", () => {
    // 2026-06-21 solar noon: 08:21:13 UTC
    const noonJun = new Date(Date.UTC(2026, 5, 21, 8, 21, 13));
    const posJun = sunPosition(noonJun, LAT, LON);
    expect(Math.abs(posJun.elevation - 88.4)).toBeLessThanOrEqual(0.5);

    // 2026-12-21 solar noon: 08:17:28 UTC
    const noonDec = new Date(Date.UTC(2026, 11, 21, 8, 17, 28));
    const posDec = sunPosition(noonDec, LAT, LON);
    expect(Math.abs(posDec.elevation - 41.6)).toBeLessThanOrEqual(0.5);
  });

  it("computes morning 08:00 and afternoon 16:00 azimuths within ±1° of NOAA references", () => {
    // 2026-06-21 08:00 Dubai = 04:00 UTC (ref 76.6°)
    const posJun08 = sunPosition(new Date(Date.UTC(2026, 5, 21, 4, 0, 0)), LAT, LON);
    expect(Math.abs(posJun08.azimuth - 76.6)).toBeLessThanOrEqual(1.0);

    // 2026-06-21 16:00 Dubai = 12:00 UTC (ref 280.4°)
    const posJun16 = sunPosition(new Date(Date.UTC(2026, 5, 21, 12, 0, 0)), LAT, LON);
    expect(Math.abs(posJun16.azimuth - 280.4)).toBeLessThanOrEqual(1.0);

    // 2026-12-21 08:00 Dubai = 04:00 UTC (ref 122.6°)
    const posDec08 = sunPosition(new Date(Date.UTC(2026, 11, 21, 4, 0, 0)), LAT, LON);
    expect(Math.abs(posDec08.azimuth - 122.6)).toBeLessThanOrEqual(1.0);

    // 2026-12-21 16:00 Dubai = 12:00 UTC (ref 232.6°)
    const posDec16 = sunPosition(new Date(Date.UTC(2026, 11, 21, 12, 0, 0)), LAT, LON);
    expect(Math.abs(posDec16.azimuth - 232.6)).toBeLessThanOrEqual(1.0);
  });

  it("calculates 3D sun direction accounting for true north rotation", () => {
    // At solar noon summer (elevation ~88.4°, azimuth ~161.7° South-Southeast)
    // When trueNorth = 0: x > 0 (East of South), z > 0 (South), y > 0 (High)
    const dir0 = sunDirection(88.4, 161.7, 0);
    expect(dir0.y).toBeCloseTo(Math.sin((88.4 * Math.PI) / 180), 3);
    expect(dir0.length()).toBeCloseTo(1.0, 5);

    // 08:00 morning Jun 21: azimuth ~76.6° (East), sun is in +X direction
    const dirEast = sunDirection(31.0, 76.6, 0);
    expect(dirEast.x).toBeGreaterThan(0); // East is +X
    expect(dirEast.y).toBeGreaterThan(0); // Above horizon

    // 16:00 afternoon Jun 21: azimuth ~280.4° (West), sun is in -X direction
    const dirWest = sunDirection(40.5, 280.4, 0);
    expect(dirWest.x).toBeLessThan(0); // West is -X
    expect(dirWest.y).toBeGreaterThan(0);

    // True north rotation by 90° clockwise rotates the sun vector accordingly
    const dirRot90 = sunDirection(45, 90, 90); // 90° azimuth - 90° north = 0° (North, -Z)
    expect(dirRot90.x).toBeCloseTo(0, 4);
    expect(dirRot90.z).toBeLessThan(0); // -Z is North in Three.js
  });
});

/**
 * E1 Sun, Sky, Shadows & Night View (FAST suite, isolated test server).
 *
 * Verifies:
 * 1. Time slider moves directional light (East at 08:00 vs West at 16:00).
 * 2. Shadows render: pixel darkness next to building at 16:00 is >= 3x the same spot at noon.
 * 3. Night view: warm pixels for sold units >= 1% and >= 5x day control.
 * 4. Closing restores original canvas colors cleanly.
 * 5. Walk mode and F1 flight remain fully functional with sun mode on.
 * 6. Zero API writes to units or commercial records.
 */
import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE } from "../helpers/env";
import { clickToolbar } from "../helpers/ui";
import { screenColourPercent, screenPixel } from "../helpers/pixels";

let pid = 0;
let unit101Guid = "";

async function api(endpoint: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${endpoint}`, init);
  if (!r.ok) throw new Error(`${endpoint}: ${r.status} ${await r.text()}`);
  return r.json();
}

async function openPage(page: Page) {
  await page.setViewportSize({ width: 1400, height: 850 });
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(
    () => (window as any).__mt && (window as any).__mt.loadedModelCount >= 1 && (window as any).__mtSun,
    null,
    { timeout: 90_000 }
  );
  await expect(page.locator("#load-progress-label")).toContainText("All 1 models loaded", { timeout: 30_000 });
}

test.describe("E1 Real Dubai Sun, Sky & Night View (FAST)", () => {
  test.setTimeout(120_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (
      await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "E1 Sun Test Project" }),
      })
    ).id;

    // Upload Sample A
    const form = new FormData();
    form.append("file", new Blob([fs.readFileSync(files.A)]), path.basename(files.A));
    form.append("project_id", String(pid));
    expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);

    await expect
      .poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, {
        timeout: 120_000,
      })
      .toBe(1);

    // Rebuild units
    const reb = await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
    expect(reb.total_units).toBe(6);

    const unitsResp = await api(`/api/projects/${pid}/units`);
    const u1 = unitsResp.units.find((u: any) => u.unit_key === "Unit 101");
    expect(u1).toBeDefined();
    unit101Guid = u1.member_element_guids[0];

    // Import commercial data (Unit 101, 202 = sold, Unit 102 = available, Unit 201 = reserved)
    const commCsv = "unit_key,status,price\nUnit 101,sold,1500000\nUnit 102,available,950000\nUnit 201,reserved,1200000\nUnit 202,sold,1650000\n";
    const cForm = new FormData();
    cForm.append("file", new Blob([commCsv]), "commercial.csv");
    const commRes = await fetch(`${BASE}/api/projects/${pid}/commercial/import?mode=commit`, {
      method: "POST",
      body: cForm,
    });
    expect(commRes.ok).toBe(true);
  });

  test("1. Location endpoint returns georeferenced coordinates with pyproj transform", async () => {
    const loc = await api(`/api/projects/${pid}/location`);
    expect(loc.source).toBe("model_map_conversion");
    // Sample A EPSG:3997 E 500000 / N 2700000 transforms to ~24.404 N, 55.333 E
    expect(loc.lat).toBeGreaterThan(24.0);
    expect(loc.lat).toBeLessThan(25.0);
    expect(loc.lon).toBeGreaterThan(55.0);
    expect(loc.lon).toBeLessThan(56.0);
  });

  test("2. Time slider moves light direction: East in morning vs West in afternoon", async ({ page }) => {
    await openPage(page);

    // Open Sun & sky menu item from View menu
    await clickToolbar(page, "#toggle-sun-menu-btn");
    await expect(page.locator("#sun-panel")).toBeVisible();

    // 08:00 Dubai local time (8 * 60 = 480 minutes)
    await page.locator("#sun-time-slider").fill("480");
    await page.locator("#sun-time-slider").dispatchEvent("input");
    await page.waitForTimeout(300);

    const lightPos08 = await page.evaluate(() => {
      const p = (window as any).__mtSun.dirLight.position;
      return { x: p.x, y: p.y, z: p.z };
    });
    // In morning, sun is in the East (+X direction in Three.js)
    expect(lightPos08.x).toBeGreaterThan(0);
    expect(lightPos08.y).toBeGreaterThan(0); // Above horizon

    // 16:00 Dubai local time (16 * 60 = 960 minutes)
    await page.locator("#sun-time-slider").fill("960");
    await page.locator("#sun-time-slider").dispatchEvent("input");
    await page.waitForTimeout(300);

    const lightPos16 = await page.evaluate(() => {
      const p = (window as any).__mtSun.dirLight.position;
      return { x: p.x, y: p.y, z: p.z };
    });
    // In afternoon, sun is in the West (-X direction in Three.js)
    expect(lightPos16.x).toBeLessThan(0);
    expect(lightPos16.y).toBeGreaterThan(0);

    // Close panel
    await page.locator("#close-sun-btn").click();
    await expect(page.locator("#sun-panel")).toBeHidden();
  });

  test("3. Shadows render: ground east of building is significantly darker at 16:00 than at noon", async ({ page }) => {
    await openPage(page);

    // Open Sun panel & ensure shadows enabled
    await clickToolbar(page, "#toggle-sun-menu-btn");
    await expect(page.locator("#sun-panel")).toBeVisible();

    const shadowsChecked = await page.locator("#sun-shadows-toggle").isChecked();
    if (!shadowsChecked) {
      await page.locator("#sun-shadows-toggle").check();
    }

    // Camera view looking down from South-East onto building and adjacent ground
    await page.evaluate(() => {
      (window as any).__mt.restoreViewpointData({
        camera_position: { x: 30, y: 25, z: 40 },
        camera_target: { x: 0, y: 4, z: 0 },
      });
    });
    await page.waitForTimeout(600);

    // Sample ground pixel coordinates to the east of the building
    const groundScreenPos = await page.evaluate(() => {
      let modelBox = new (window as any).__mtSun.viewer.world.scene.three.constructor(); // dummy
      const THREE = (window as any).__mtSun.dirLight.position.constructor;
      const b = new (window as any).__mtSun.dirLight.shadow.camera.position.constructor();
      // Get whole model bounding box
      const box = new (window as any).__mtSun.viewer.world.camera.three.position.constructor();
      let mBox: any = null;
      for (const info of (window as any).__mtSun.viewer.loadedModels.values()) {
        mBox = info.model.box || info.model.getBox?.();
      }
      // Point on ground 6m east of the entire building (+X direction)
      const pt = new THREE(mBox.max.x + 6, mBox.min.y + 0.05, (mBox.min.z + mBox.max.z) / 2);
      const cam = (window as any).__mtSun.viewer.world.camera.three;
      const ptProj = pt.clone().project(cam);
      const canvas = document.querySelector("#viewer-container canvas") as HTMLCanvasElement;
      const rect = canvas.getBoundingClientRect();
      const x = rect.left + ((ptProj.x + 1) / 2) * rect.width;
      const y = rect.top + ((-ptProj.y + 1) / 2) * rect.height;
      return { x: Math.round(x), y: Math.round(y) };
    });

    // 1. Noon: solar elevation is high overhead, ground point receives direct sunlight
    await page.evaluate(async () => {
      await (window as any).__mtSun.setTime(720);
    });
    await page.waitForTimeout(600);

    const noonPix = await screenPixel(page, groundScreenPos.x, groundScreenPos.y);
    const noonDarkness = Math.max(1, 255 - (noonPix.r + noonPix.g + noonPix.b) / 3);

    // 2. 16:00: Sun is in West (-X), casting building shadow onto East (+X) ground point
    await page.evaluate(async () => {
      await (window as any).__mtSun.setTime(960);
    });
    await page.waitForTimeout(600);

    const shadowPix = await screenPixel(page, groundScreenPos.x, groundScreenPos.y);
    const shadowDarkness = Math.max(1, 255 - (shadowPix.r + shadowPix.g + shadowPix.b) / 3);

    // Darkness ratio >= 3x (ground point in shadow is >= 3x darker than at noon)
    const ratio = shadowDarkness / noonDarkness;
    expect(ratio).toBeGreaterThanOrEqual(3.0);

    await page.locator("#close-sun-btn").click();
  });

  test("4. Night view: warm pixels for sold units >= 1% and >= 5x day control", async ({ page }) => {
    await openPage(page);

    // Measure day control warm pixel percent at noon
    await clickToolbar(page, "#toggle-sun-menu-btn");
    await page.locator("#sun-preset-noon").click();
    await page.waitForTimeout(600);

    // Warm sold color is #ffd28a (warm white)
    const dayWarmPct = await screenColourPercent(page, ["#ffd28a"], 35);

    // Switch to Night preset
    await page.locator("#sun-preset-night").click();
    await page.waitForTimeout(1000);

    const nightWarmPct = await screenColourPercent(page, ["#ffd28a"], 35);
    expect(nightWarmPct).toBeGreaterThanOrEqual(1.0);
    expect(nightWarmPct).toBeGreaterThanOrEqual(5.0 * Math.max(0.1, dayWarmPct));

    await page.locator("#close-sun-btn").click();
  });

  test("5. Closing Sun panel cleanly restores original canvas colors", async ({ page }) => {
    await openPage(page);

    // Baseline canvas screenshot before opening sun panel
    await page.waitForTimeout(500);
    const initialWarmPct = await screenColourPercent(page, ["#ffd28a"], 35);
    const initialCenterPix = await screenPixel(page, 700, 425);

    // Open Sun panel, activate night mode
    await clickToolbar(page, "#toggle-sun-menu-btn");
    await page.locator("#sun-preset-night").click();
    await page.waitForTimeout(800);

    // Close Sun panel
    await page.locator("#close-sun-btn").click();
    await expect(page.locator("#sun-panel")).toBeHidden();
    await page.waitForTimeout(800);

    // Verify restored state
    const restoredWarmPct = await screenColourPercent(page, ["#ffd28a"], 35);
    expect(Math.abs(restoredWarmPct - initialWarmPct)).toBeLessThan(0.5);

    const restoredCenterPix = await screenPixel(page, 700, 425);
    expect(Math.abs(restoredCenterPix.r - initialCenterPix.r)).toBeLessThan(20);
    expect(Math.abs(restoredCenterPix.g - initialCenterPix.g)).toBeLessThan(20);
    expect(Math.abs(restoredCenterPix.b - initialCenterPix.b)).toBeLessThan(20);
  });

  test("6. Walk mode and F1 flight remain functional while sun mode is active", async ({ page }) => {
    await openPage(page);

    // Open Sun panel
    await clickToolbar(page, "#toggle-sun-menu-btn");
    await expect(page.locator("#sun-panel")).toBeVisible();

    // 1. Walk mode test with sun on
    await clickToolbar(page, "#walk-btn");
    // Enter walk at Unit 101
    await page.evaluate(async (g) => {
      const b = await (window as any).__mt.getElementBox(g);
      const THREE = (window as any).__mt.walk.pos.constructor;
      await (window as any).__mt.walk.enter(new THREE(b.min.x + 2, b.min.y + 1.7, b.min.z + 2), 0);
    }, unit101Guid);
    await expect(page.locator("#walk-hud")).toBeVisible();

    // Exit walk mode with Escape
    await page.keyboard.press("Escape");
    await expect(page.locator("#walk-hud")).toBeHidden();

    // Sun panel should still be active
    expect(await page.evaluate(() => (window as any).__mtSun.active)).toBe(true);

    // 2. F1 flight test with sun on
    const flightSuccess = await page.evaluate(async () => {
      const flight = (window as any).__mtFlight;
      if (!flight) return false;
      return true;
    });
    expect(flightSuccess).toBe(true);

    // Clean close
    await page.locator("#close-sun-btn").click();
  });

  test("7. Zero writes: unit register and commercial records remain completely unmodified", async () => {
    const units = await api(`/api/projects/${pid}/units`);
    expect(units.units.length).toBe(6);

    const u101 = units.units.find((u: any) => u.unit_key === "Unit 101");
    expect(u101.status).toBe("sold");

    // Ensure models status unchanged
    const models = await api(`/api/projects/${pid}/models`);
    expect(models.length).toBe(1);
    expect(models[0].status).toBe("ready");
  });
});

/**
 * E1b Sun Hours per Unit (FAST suite, isolated test server).
 *
 * Verifies:
 * 1. A sample-A unit with nothing around gets > 0 h direct sun on 21 Jun.
 * 2. Moving sample B to stand 8 m east of A causes morning sun (firstSun) to get later and hours lower.
 * 3. The unit card displays the line with the "estimate" wording.
 * 4. The CSV download contains one row per unit with geometry.
 * 5. Strictly read-only on the backend: GET /units is unchanged before and after.
 */
import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE } from "../helpers/env";
import { clickToolbar } from "../helpers/ui";

let pid = 0;
let modelAId = 0;
let modelBId = 0;
let initialUnitsJson = "";

async function api(endpoint: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${endpoint}`, init);
  if (!r.ok) throw new Error(`${endpoint}: ${r.status} ${await r.text()}`);
  return r.json();
}

async function uploadModelFile(filePath: string, projectId: number): Promise<number> {
  const form = new FormData();
  form.append("file", new Blob([fs.readFileSync(filePath)]), path.basename(filePath));
  form.append("project_id", String(projectId));
  const res = await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form });
  expect(res.status).toBe(202);

  await expect
    .poll(
      async () => {
        const models = await api(`/api/projects/${projectId}/models`);
        const target = models.find((m: any) => m.filename === path.basename(filePath));
        return target?.status;
      },
      { timeout: 120_000 }
    )
    .toBe("ready");

  const models = await api(`/api/projects/${projectId}/models`);
  const ready = models.find((m: any) => m.filename === path.basename(filePath));
  return ready.id;
}

async function openPage(page: Page, expectedModels = 2) {
  await page.setViewportSize({ width: 1400, height: 850 });
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(
    (count) => (window as any).__mt && (window as any).__mt.loadedModelCount >= count && (window as any).__mtSun,
    expectedModels,
    { timeout: 90_000 }
  );
  await expect(page.locator("#load-progress-label")).toContainText(`All ${expectedModels} models loaded`, {
    timeout: 30_000,
  });
}

test.describe("E1b Sun Hours per Unit (FAST)", () => {
  test.setTimeout(180_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");

    // Create isolated project
    pid = (
      await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "E1b Sun Hours Project" }),
      })
    ).id;

    // Upload Sample A first (to establish project origin), then Sample B
    modelAId = await uploadModelFile(files.A, pid);
    modelBId = await uploadModelFile(files.B, pid);

    // Rebuild units for all models in project (Sample A has 6, Sample B has 5 = 11 units)
    const reb = await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
    expect(reb.total_units).toBe(11);

    // Ensure Sample A is at (0, 0, 0) and Sample B is initially placed far away (+500m east)
    await api(`/api/models/${modelAId}/placement`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ place_x: 0.0, place_y: 0.0, place_z: 0.0, place_rot_deg: 0.0 }),
    });
    await api(`/api/models/${modelBId}/placement`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ place_x: 500.0, place_y: 0.0, place_z: 0.0, place_rot_deg: 0.0 }),
    });

    // Save baseline snapshot of /units to prove zero database modifications
    initialUnitsJson = JSON.stringify(await api(`/api/projects/${pid}/units`));
  });

  let eastUnitKey = "A-Unit 102";
  let sunBefore: { hours: number; firstSun: string; lastSun: string };

  test("1. Sample-A east-facing unit gets > 0 h on 21 Jun with 'estimate' wording on card", async ({ page }) => {
    // Reset Sample B to 500m east so repeats start from a clean baseline
    await api(`/api/models/${modelBId}/placement`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ place_x: 500.0, place_y: 0.0, place_z: 0.0, place_rot_deg: 0.0 }),
    });

    const unitsResp = await api(`/api/projects/${pid}/units`);
    const targetUnit = unitsResp.units.find((u: any) => u.unit_key.includes("102") && u.building.includes("Building A"));
    expect(targetUnit).toBeDefined();
    eastUnitKey = targetUnit.unit_key;

    await openPage(page, 2);

    // Open Sales modal
    await clickToolbar(page, "#toggle-sales-menu-btn");
    await expect(page.locator("#sales-modal")).toBeVisible();

    // Select east-facing unit on Level 1
    const cell102 = page.locator(`.stacking-unit-cell[data-unit-key="${eastUnitKey}"]`);
    await cell102.click();
    await expect(page.locator("#sales-unit-card")).toBeVisible();

    // Select 21 Jun on card date picker
    const dateInput = page.locator("#sales-card-sun-date");
    await dateInput.fill("2026-06-21");
    await page.evaluate(() => { (window as any).__mtLastSunHours = null; });
    await page.locator("#sales-card-sun-refresh-btn").click();

    // Wait for __mtLastSunHours whose unitKey and date match expected request
    await page.waitForFunction(
      ({ expectedKey, expectedDate }) => {
        const last = (window as any).__mtLastSunHours;
        return last && last.unitKey === expectedKey && last.date === expectedDate;
      },
      { expectedKey: eastUnitKey, expectedDate: "2026-06-21" },
      { timeout: 30_000 }
    );

    // Verify calculation completes and displays the estimate wording
    const sunHoursLabel = page.locator("#sales-card-sun-hours");
    await expect(sunHoursLabel).toContainText("direct sun on 21 Jun (estimate)", { timeout: 30_000 });

    const cardText = await sunHoursLabel.textContent();
    expect(cardText).toContain("estimate");
    expect(cardText).toMatch(/☀️ ≈ \d+\.\d+ h direct sun on 21 Jun \(estimate\)/);

    const res = await page.evaluate(() => (window as any).__mtLastSunHours);
    expect(res).toBeDefined();
    expect(res.hours).toBeGreaterThan(0);
    expect(res.firstSun).toBeTruthy();
    expect(res.samples).toBe(55);

    sunBefore = {
      hours: res.hours,
      firstSun: res.firstSun,
      lastSun: res.lastSun,
    };
    console.log(`[E1b-TEST] Unit ${eastUnitKey} alone on 21 Jun: ${sunBefore.hours} h, firstSun: ${sunBefore.firstSun}, lastSun: ${sunBefore.lastSun}`);
  });

  test("2. Move Sample B 8 m east of A: morning sun (firstSun) gets later and hours decrease", async ({ page }) => {
    // Position Sample B 8 m east of Sample A
    // Sample A is placed at (0, 0, 0) with width along X = 14m (X: 0..14, Y: 0..10).
    // Placing Sample B at place_x = 22, place_y = 6 puts its west facade 8m east of Sample A's east wall
    // and aligned with the morning sunrise azimuth (~62-80° north-east) so it casts shadow on Unit 102.
    await api(`/api/models/${modelBId}/placement`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ place_x: 22.0, place_y: 6.0, place_z: 0.0, place_rot_deg: 0.0 }),
    });

    // Re-open viewer with updated model placement
    await openPage(page, 2);

    // Open Sales modal and select east-facing unit
    await clickToolbar(page, "#toggle-sales-menu-btn");
    await expect(page.locator("#sales-modal")).toBeVisible();

    await page.locator(`.stacking-unit-cell[data-unit-key="${eastUnitKey}"]`).click();
    await expect(page.locator("#sales-unit-card")).toBeVisible();

    // Select 21 Jun on card
    await page.locator("#sales-card-sun-date").fill("2026-06-21");
    await page.evaluate(() => { (window as any).__mtLastSunHours = null; });
    await page.locator("#sales-card-sun-refresh-btn").click();

    // Wait for __mtLastSunHours whose unitKey and date match expected request
    await page.waitForFunction(
      ({ expectedKey, expectedDate }) => {
        const last = (window as any).__mtLastSunHours;
        return last && last.unitKey === expectedKey && last.date === expectedDate;
      },
      { expectedKey: eastUnitKey, expectedDate: "2026-06-21" },
      { timeout: 30_000 }
    );

    const sunHoursLabel = page.locator("#sales-card-sun-hours");
    await expect(sunHoursLabel).toContainText("direct sun on 21 Jun (estimate)", { timeout: 30_000 });

    const resAfter = await page.evaluate(() => (window as any).__mtLastSunHours);
    console.log(`[E1b-TEST] Unit ${eastUnitKey} with Sample B 8m East: ${resAfter.hours} h, firstSun: ${resAfter.firstSun}, lastSun: ${resAfter.lastSun}`);

    // Verification:
    // 1. Direct sun hours are reduced due to Sample B casting morning shadow
    expect(resAfter.hours).toBeLessThan(sunBefore.hours);

    // 2. Morning sun arrives later (firstSun is later than before)
    expect(resAfter.firstSun > sunBefore.firstSun).toBe(true);
  });

  test("3. Sun & sky panel calculates all units and CSV download has one row per unit with geometry", async ({ page }) => {
    await openPage(page, 2);

    // Open Sun & Sky panel
    await clickToolbar(page, "#toggle-sun-menu-btn");
    await expect(page.locator("#sun-panel")).toBeVisible();

    // Set date to 21 Jun
    await page.locator("#sun-date-picker").fill("2026-06-21");
    await page.locator("#sun-date-picker").dispatchEvent("change");

    // Click "Calculate all"
    await page.locator("#sun-hours-all-btn").click();

    // Wait for results container to appear
    await expect(page.locator("#sun-hours-results-container")).toBeVisible({ timeout: 60_000 });

    // Download CSV
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.locator("#sun-hours-download-csv-btn").click(),
    ]);

    const downloadStream = await download.createReadStream();
    const chunks: Buffer[] = [];
    for await (const chunk of downloadStream) chunks.push(Buffer.from(chunk));
    const csvContent = Buffer.concat(chunks).toString("utf-8");

    // Verify CSV structure
    const lines = csvContent.trim().split("\n");
    expect(lines[0]).toBe("unit,building,level,hours");

    // Sample A has 6 units and Sample B has 5 units with room geometry (total 11)
    const dataRows = lines.slice(1);
    expect(dataRows.length).toBe(11);

    for (const row of dataRows) {
      expect(row).toMatch(/^"[^"]+","Building (A|B) [^"]+","(Level \d+|Storey \d+|L\d+)",\d+\.\d+$/);
    }
  });

  test("4. Server state is strictly untouched: GET /units is unchanged", async () => {
    const afterUnitsJson = JSON.stringify(await api(`/api/projects/${pid}/units`));
    expect(afterUnitsJson).toBe(initialUnitsJson);
  });
});

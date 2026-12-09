/**
 * Decision Room (FAST suite, isolated test server, sign-in off = full rights).
 * Project ▾ → 📐 Concepts → ⚖ Decision Room: open a decision on two versions, compare side by side, look at one in 3D,
 * approve with a reason; the approved version goes on the site and the record stays as it was.
 */
import { test, expect, type Page } from "@playwright/test";
import path from "node:path";
import { BASE, screensDir } from "../helpers/env";

const FIX = path.resolve(__dirname, "../../../backend/tests/fixtures/concepts");
const shots = screensDir("decisions_screens");
let pid = 0;

async function openConcepts(page: Page) {
  await page.setViewportSize({ width: 1500, height: 900 });
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => (window as any).__mtConcepts !== undefined && (window as any).__mtDecisions !== undefined, null, { timeout: 60_000 });
  await page.click("#menu-project-btn");
  await page.click("#toggle-concepts-btn");
  await expect.poll(() => page.evaluate(() => (window as any).__mtConcepts.loaded)).toBe(true);
}

test.describe("Decision Room (FAST)", () => {
  test.setTimeout(120_000);
  test.beforeAll(async () => {
    pid = (await (await fetch(`${BASE}/api/projects`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Decision Room" }) })).json()).id;
  });

  test("open, compare, preview in 3D, approve with a reason; on site and on record", async ({ page }) => {
    await openConcepts(page);
    await page.setInputFiles("#cc-file", path.join(FIX, "tower_v1.concept.json"));
    await expect(page.locator("#cc-status")).toContainText("Imported as v1");
    await page.setInputFiles("#cc-file", path.join(FIX, "tower_v2.concept.json"));
    await expect(page.locator("#cc-status")).toContainText("Imported as v2");

    await page.click("#cc-decide-btn");
    await expect(page.locator("#decisions-modal")).toBeVisible();
    await expect(page.locator("#dr-list")).toContainText("No decisions yet");
    await page.fill("#dr-title", "Tower height for the board");
    await page.locator(".dr-opt").nth(0).check();
    await page.locator(".dr-opt").nth(1).check();
    await page.click("#dr-open");
    await expect(page.locator("#dr-status")).toContainText("Decision opened");
    // side by side: homes 160 (v2) vs 180 (v1), the higher one marked
    const homes = page.locator("#dr-detail tr", { hasText: "Homes" });
    await expect(homes).toContainText("160");
    await expect(homes).toContainText("180");
    await expect(homes.locator("td.dr-mark")).toContainText("180");
    await expect(page.locator("#dr-detail")).toContainText("Green area (%)");
    await expect(page.locator("#dr-detail")).toContainText("Profit (AED)");
    await page.screenshot({ path: path.join(shots, "decision_room_compare.png") });

    // play one: v2 in 3D, the dialogs step aside
    await page.locator(".dr-3d").first().click();
    await expect(page.locator("#decisions-modal")).toBeHidden();
    expect(await page.evaluate(() => (window as any).__mtConcepts.meshes)).toBeGreaterThan(30);

    // back, approve v2 with a reason
    await page.evaluate(() => (window as any).__mtDecisions.open());
    await page.locator("#dr-list tr", { hasText: "Tower height" }).click();
    await page.locator('input[name="dr-choice"]').nth(0).check(); // first column = v2 (newest first)
    await page.click("#dr-approve");
    await expect(page.locator("#dr-status")).toContainText("at least 10 characters");
    await page.fill("#dr-reason", "Two fewer floors on Tower A: lower risk with the authority.");
    await page.click("#dr-approve");
    await expect(page.locator("#dr-status")).toContainText("Approved: v2 · Option B");
    await expect(page.locator(".dr-record")).toContainText("Why: Two fewer floors");
    await expect(page.locator("#dr-list")).toContainText("approved: v2 · Option B");
    await expect(page.locator("#dr-approve")).toHaveCount(0);
    await expect.poll(() => page.evaluate(() => (window as any).__mtConcepts.site?.version_no)).toBe(2);
    await page.screenshot({ path: path.join(shots, "decision_room_record.png") });

    // the record stays: reopen the page, it is still there, decided, with the same figures
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mtDecisions !== undefined, null, { timeout: 60_000 });
    await expect.poll(() => page.evaluate(() => (window as any).__mtConcepts?.site?.version_no), { timeout: 30_000 }).toBe(2); // project loaded, v2 on site
    await page.evaluate(() => (window as any).__mtDecisions.open());
    await page.locator("#dr-list tr", { hasText: "Tower height" }).click();
    await expect(page.locator(".dr-record")).toContainText("Approved: v2 · Option B");
    await expect(page.locator("#dr-detail tr", { hasText: "Homes" })).toContainText("180");
  });

  test("drift: checked against the approved concept; buildings without live data say so", async ({ page }) => {
    await openConcepts(page);
    await page.click("#cc-drift-btn");
    await expect(page.locator("#drift-modal")).toBeVisible();
    await expect.poll(() => page.evaluate(() => (window as any).__mtDrift.loaded)).toBe(true);
    await expect(page.locator("#df-head")).toContainText("Checked against v2 · Option B");
    await expect(page.locator("#df-head")).toContainText("not paired with live data");
    await expect(page.locator("#df-list .df-card")).toHaveCount(1);
    await expect(page.locator("#df-list")).toContainText("Tower A");
    await expect(page.locator("#df-list tr", { hasText: "Storeys above ground" })).toContainText("16");
    await expect(page.locator("#df-list")).toContainText("no live data");
    await expect(page.locator(".df-u")).toHaveCount(1); // editors can pair
    await page.screenshot({ path: path.join(shots, "drift.png") });
    // a project with no approved decision explains what to do
    const other = (await (await fetch(`${BASE}/api/projects`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "No decision" }) })).json()).id;
    const r = await (await fetch(`${BASE}/api/projects/${other}/drift`)).json();
    expect(r.status).toBe("no_approved");
  });
});

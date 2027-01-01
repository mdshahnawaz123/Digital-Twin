/**
 * Concepts from REA Spacio (FAST suite, isolated test server, sign-in off).
 * Project ▾ → 📐 Concepts: import two versions of a design (fixtures exported by the Spacio engine), see the figures and
 * the What-if decision, compare v1 → v2, show the massing + landscape in 3D, add the homes to the unit register.
 */
import { test, expect, type Page } from "@playwright/test";
import path from "node:path";
import { BASE, screensDir } from "../helpers/env";

const FIX = path.resolve(__dirname, "../../../backend/tests/fixtures/concepts");
const shots = screensDir("concepts_screens");
let pid = 0;

async function open(page: Page) {
  await page.setViewportSize({ width: 1500, height: 900 });
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => (window as any).__mtConcepts !== undefined, null, { timeout: 60_000 });
  await page.click("#menu-project-btn");
  await page.click("#toggle-concepts-btn");
  await expect(page.locator("#concepts-modal")).toBeVisible();
  await expect.poll(() => page.evaluate(() => (window as any).__mtConcepts.loaded)).toBe(true);
}

test.describe("Concepts from REA Spacio (FAST)", () => {
  test.setTimeout(120_000);
  test.beforeAll(async () => {
    pid = (await (await fetch(`${BASE}/api/projects`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Concept handoff" }) })).json()).id;
  });

  test("import v1 and v2, compare, 3D massing, unit register", async ({ page }) => {
    await open(page);
    await expect(page.locator("#cc-list")).toContainText("No concepts yet");
    await page.setInputFiles("#cc-file", path.join(FIX, "tower_v1.concept.json"));
    await expect(page.locator("#cc-status")).toContainText("Imported as v1");
    await page.setInputFiles("#cc-file", path.join(FIX, "tower_v2.concept.json"));
    await expect(page.locator("#cc-status")).toContainText("Imported as v2");
    await expect(page.locator("#cc-list tbody tr")).toHaveCount(2);
    // v2 opens after import: figures, mix, the decision made in REA Spacio, finance (sign-in off = full rights)
    await expect(page.locator("#cc-detail")).toContainText("v2 · Option B");
    await expect(page.locator("#cc-detail")).toContainText("160homes");
    await expect(page.locator("#cc-detail")).toContainText("Removing 2 floors on Tower A");
    // REA Spacio's own escape and landscape figures (engine 2 package), labelled as its concept screening
    await expect(page.locator("#cc-screening")).toContainText("Concept screening by ArchiTwin Concept");
    await expect(page.locator("#cc-screening")).toContainText("Walk to a stair");
    await expect(page.locator("#cc-screening")).toContainText("Green Space Factor");
    await expect(page.locator("#cc-structure")).toContainText("Indicative grid");
    await expect(page.locator("#cc-structure")).toContainText("Cost-plan quantities");
    await expect(page.locator("#cc-detail")).toContainText("Total cost (AED)");
    // compare with v1
    await page.selectOption("#cc-compare-to", { label: "v1 Option B" });
    await expect(page.locator("#cc-compare")).toContainText("What changed from v1 to v2");
    const homes = page.locator("#cc-compare tr", { hasText: "Homes" });
    await expect(homes).toContainText("180");
    await expect(homes).toContainText("160");
    await expect(homes).toContainText("−20");
    await expect(page.locator("#cc-compare")).toContainText("20 removed, 0 added");
    await page.screenshot({ path: path.join(shots, "concepts_panel.png") });
    // 3D: storeys, landscape and trees; the dialog closes to show the model
    await page.click("#cc-3d");
    await expect(page.locator("#concepts-modal")).toBeHidden();
    expect(await page.evaluate(() => (window as any).__mtConcepts.meshes)).toBeGreaterThan(30);
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(shots, "concepts_3d.png") });
    // unit register
    await page.click("#menu-project-btn");
    await page.click("#toggle-concepts-btn");
    await page.locator("#cc-list tr", { hasText: "v2" }).click();
    await page.click("#cc-register");
    await expect(page.locator("#cc-status")).toContainText("Unit register: 160 added");
    const units = (await (await fetch(`${BASE}/api/projects/${pid}/units`)).json()).units;
    expect(units.length).toBe(160);
    expect(units[0].key_source).toBe("concept");
    // hide 3D again
    await page.click("#cc-3d");
    await expect(page.locator("#cc-3d")).toHaveText("Show in 3D");
    expect(await page.evaluate(() => (window as any).__mtConcepts.shown)).toBeNull();
  });

  test("on site for everyone: shown on opening, walk the gardens, the tower is solid", async ({ page }) => {
    const list = await (await fetch(`${BASE}/api/projects/${pid}/concepts`)).json();
    const v2 = list.find((v: any) => v.version_no === 2);
    // an editor puts v2 on the site (through the screen)
    await open(page);
    await page.locator("#cc-list tr", { hasText: "v2" }).click();
    await page.click("#cc-site");
    await expect(page.locator("#cc-status")).toContainText("v2 is now on the site");
    await expect(page.locator("#cc-list")).toContainText("on site");
    // anyone opening the project now sees it, without opening any panel
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await expect.poll(() => page.evaluate(() => (window as any).__mtConcepts?.site?.version_no), { timeout: 30_000 }).toBe(2);
    await expect(page.locator("#cc-walk-chip")).toBeVisible();
    // walk the gardens: standing on the lawn (70–110 × 10–40 m in plan), facing the tower to the west
    await page.click("#cc-walk-chip");
    await expect.poll(() => page.evaluate(() => (window as any).__mt?.walk?.state().active), { timeout: 15_000 }).toBe(true);
    const st = await page.evaluate(() => (window as any).__mt.walk.state());
    expect(st.pos.x).toBeGreaterThan(70); expect(st.pos.x).toBeLessThan(110);
    expect(-st.pos.z).toBeGreaterThan(10); expect(-st.pos.z).toBeLessThan(40);
    expect(Math.abs(st.feetY - 0.06)).toBeLessThan(0.3);
    expect(Math.cos(st.yaw - Math.PI / 2)).toBeGreaterThan(0.7); // looking roughly towards −x (the tower)
    await expect(page.locator("#cc-walk-chip")).toBeHidden(); // out of the way of the walking controls
    await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(shots, "concepts_walk_gardens.png") });
    await page.evaluate(() => (window as any).__mt.walk.exit());
    // the tower is solid: start 4 m east of its face (x = 62) and walk west for 4 s
    await page.evaluate(() => window.dispatchEvent(new CustomEvent("mt-walk-at", { detail: { x: 66, y: 0.06, z: -32, yaw: Math.PI / 2 } })));
    await expect.poll(() => page.evaluate(() => (window as any).__mt.walk.state().active)).toBe(true);
    await page.evaluate(() => (window as any).__mt.walk.press("w", true));
    await page.waitForTimeout(4000);
    await page.evaluate(() => (window as any).__mt.walk.press("w", false));
    const after = await page.evaluate(() => (window as any).__mt.walk.state());
    expect(after.pos.x).toBeGreaterThan(62); // stopped at the facade instead of walking into the tower
    expect(after.pos.x).toBeLessThan(66);    // but it did walk
    await page.evaluate(() => (window as any).__mt.walk.exit());
    // taking it off the site removes it for everyone
    await fetch(`${BASE}/api/projects/${pid}/concepts/${v2.id}/site`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ on: false }) });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mtConcepts !== undefined, null, { timeout: 60_000 });
    await page.waitForTimeout(2500);
    expect(await page.evaluate(() => (window as any).__mtConcepts.site)).toBeNull();
    await expect(page.locator("#cc-walk-chip")).toBeHidden();
  });

  test("placement: not placed without a map location, then placed by hand; walking follows the placement", async ({ page }) => {
    await open(page);
    await page.locator("#cc-list tr", { hasText: "v1" }).click();
    await expect(page.locator("#cc-place")).toContainText("Not placed");
    await expect(page.locator("#cc-place-note")).toContainText("no map location");
    // by hand: 150 m east, 40 m south, turned 90° (counter-clockwise)
    await page.fill("#cc-px", "150"); await page.fill("#cc-py", "-40"); await page.fill("#cc-pr", "90");
    await page.click("#cc-place-save");
    await expect(page.locator("#cc-place")).toContainText("Placed by hand");
    await page.screenshot({ path: path.join(shots, "concepts_placement.png") });
    await page.click("#cc-3d");
    await expect.poll(() => page.evaluate(() => (window as any).__mtConcepts.pose)).toEqual({ x: 150, z: 40, rotY: Math.PI / 2 });
    // walk the gardens: the lawn (70–110 × 10–40 m in plan) turned 90° about the plot origin lands at x 110–140, z 0–70 in the scene
    await page.click("#menu-project-btn");
    await page.click("#toggle-concepts-btn");
    await page.locator("#cc-list tr", { hasText: "v1" }).click();
    await page.click("#cc-walk");
    await expect.poll(() => page.evaluate(() => (window as any).__mt?.walk?.state().active), { timeout: 15_000 }).toBe(true);
    const st = await page.evaluate(() => (window as any).__mt.walk.state());
    // plan point (px, py) → turned (−py, px) → scene x = 150 − py, z = 40 − px
    expect(st.pos.x).toBeGreaterThan(150 - 40); expect(st.pos.x).toBeLessThan(150 - 10);
    expect(st.pos.z).toBeGreaterThan(40 - 110); expect(st.pos.z).toBeLessThan(40 - 70);
    await page.evaluate(() => (window as any).__mt.walk.exit());
    // back to the project origin for the other tests
    const list = await (await fetch(`${BASE}/api/projects/${pid}/concepts`)).json();
    const v1 = list.find((v: any) => v.version_no === 1);
    expect(v1.placement.source).toBe("manual");
    await fetch(`${BASE}/api/projects/${pid}/concepts/${v1.id}/placement`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode: "manual", x: 0, y: 0, rot_deg: 0 }) });
  });
});

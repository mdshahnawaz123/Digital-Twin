/**
 * W1 Walk mode (FAST suite, isolated test server, own project with sample A: 3 levels, 14 x 10 m slabs 0.3 m thick,
 * perimeter walls, rooms Unit 101/102 side by side with no wall between them).
 * Checked: click-to-stand lands on a floor (falls from the room top to the level-3 floor), gravity, walls stop you,
 * hidden rooms do not, fly up/down, app shortcuts do not move the camera while walking, Esc restores the orbit camera.
 */
import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

let pid = 0;
let u101 = "", u102 = "", u202 = "", u301 = "";

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

const st = (page: Page) => page.evaluate(() => (window as any).__mt.walk.state());
/** The real camera must be at the walker's eyes (not only the walker's own position). */
async function expectCameraAtEyes(page: Page) {
  const d = await page.evaluate(() => {
    const w = (window as any).__mt.walk;
    const p = w.viewer.world.camera.three.position;
    return Math.hypot(p.x - w.pos.x, p.y - w.pos.y, p.z - w.pos.z);
  });
  expect(d).toBeLessThan(0.01);
}
const box = (page: Page, g: string) => page.evaluate((x) => (window as any).__mt.getElementBox(x), g);

async function open(page: Page) {
  await page.setViewportSize({ width: 1400, height: 850 });
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => (window as any).__mt && (window as any).__mt.loadedModelCount >= 1 && (window as any).__mt.walk, null, { timeout: 90_000 });
  await expect(page.locator("#load-progress-label")).toContainText("All 1 models loaded", { timeout: 30_000 });
}

async function enterAt(page: Page, guid: string, lift: number, yaw: number) {
  const b = await box(page, guid);
  expect(b).not.toBeNull();
  await page.evaluate(async ([b, lift, yaw]: any) => {
    const THREE = (window as any).__mt.walk.pos.constructor;
    await (window as any).__mt.walk.enter(new THREE((b.min.x + b.max.x) / 2, b.min.y + lift, (b.min.z + b.max.z) / 2), yaw);
  }, [b, lift, yaw]);
  return b;
}

async function hold(page: Page, key: string, ms: number) {
  await page.keyboard.down(key);
  await page.waitForTimeout(ms);
  await page.keyboard.up(key);
  await page.waitForTimeout(250);
}

test.describe("W1 Walk mode (FAST)", () => {
  test.setTimeout(120_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "W1 walk project" }) })).id;
    const form = new FormData();
    form.append("file", new Blob([fs.readFileSync(files.A)]), path.basename(files.A));
    form.append("project_id", String(pid));
    expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(1);
    const reb = await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
    expect(reb.total_units).toBe(6);
    const units = (await api(`/api/projects/${pid}/units`)).units;
    const g = (k: string) => {
      const u = units.find((x: any) => x.unit_key === k);
      if (!u) throw new Error(`no unit ${k} in ${units.map((x: any) => x.unit_key).join(", ")}`);
      return u.member_element_guids[0];
    };
    u101 = g("Unit 101"); // one model in the project: keys have no building prefix
    u102 = g("Unit 102");
    u202 = g("Unit 202");
    u301 = g("Unit 301");
  });

  test("View menu → Walk → click a room from above: you land on that level's floor, eyes 1.7 m up", async ({ page }) => {
    await open(page);
    await page.evaluate(() => (window as any).__mt.setTopView());
    await page.waitForTimeout(800);
    const pos = await page.evaluate((g) => (window as any).__mt.getScreenPosition(g), u301);
    expect(pos?.inView).toBeTruthy();
    await openMenuFor(page, "#walk-btn");
    await page.click("#walk-btn");
    await expect(page.locator("#walk-hud")).toContainText("Click where you want to stand");
    await page.mouse.click(pos.x, pos.y);
    await expect.poll(async () => (await st(page)).active).toBe(true);
    const floor3 = (await box(page, u301)).min.y; // the room starts on the level-3 slab
    await expect.poll(async () => Math.abs((await st(page)).feetY - floor3), { timeout: 8000 }).toBeLessThan(0.08);
    const s = await st(page);
    expect(s.pos.y - s.feetY).toBeCloseTo(1.7, 2);
    expect(s.lastProbeMs).toBeLessThan(150);
    await expectCameraAtEyes(page);
    await expect(page.locator("#walk-hud")).toContainText("Walking");
    fs.mkdirSync(path.join(__dirname, "../../../docs/reports/screens/w1"), { recursive: true });
    await page.screenshot({ path: path.join(__dirname, "../../../docs/reports/screens/w1/fast_eye_level_level3.png") });
    await page.keyboard.press("Escape");
    await expect.poll(async () => (await st(page)).active).toBe(false);
    await expect.poll(() => page.evaluate(() => (window as any).__mt.walk.viewer.world.camera.controls.enabled)).toBe(true);
    await expect(page.locator("#walk-hud")).toBeHidden();
  });

  test("gravity, rooms do not block, walls do; fly; shortcuts stay inside walk mode", async ({ page }) => {
    await open(page);
    // start 1 m above the level-1 floor in Unit 101, facing +x (towards Unit 102 and the east wall)
    const b1 = await enterAt(page, u101, 1.0, -Math.PI / 2);
    await expect.poll(async () => Math.abs((await st(page)).feetY - b1.min.y), { timeout: 5000 }).toBeLessThan(0.08);

    // walk east: Unit 101 → Unit 102 (rooms are hidden volumes, no wall between them) → stopped by the east wall
    const b2 = await box(page, u102);
    const x0 = (await st(page)).pos.x;
    await page.keyboard.down("Shift"); // run (4.2 m/s) so the 10 m walk is quick
    await page.keyboard.down("w");
    await expect.poll(async () => (await st(page)).pos.x, { timeout: 8000 }).toBeGreaterThan(b1.max.x + 1);
    await page.waitForTimeout(3000);
    await page.keyboard.up("w");
    await page.keyboard.up("Shift");
    const s = await st(page);
    console.log(`[W1] walked ${(s.pos.x - x0).toFixed(2)} m east, stopped ${(b2.max.x - s.pos.x).toFixed(2)} m before the east wall face, probe ${s.lastProbeMs} ms`);
    expect(s.pos.x).toBeLessThan(b2.max.x - 0.1); // never through the wall
    expect(s.pos.x).toBeGreaterThan(b2.max.x - 1.0); // but close to it
    console.log(`[W1] after the walk: feet ${s.feetY.toFixed(3)}, floor under ${s.floorY?.toFixed(3)}, room floor ${b1.min.y.toFixed(3)}`);
    expect(Math.abs(s.feetY - b1.min.y)).toBeLessThan(0.08); // still on the level-1 floor
    await expectCameraAtEyes(page);

    // app shortcuts (T = top view, F = fit all) must not move the camera out of walk mode
    const before = await page.evaluate(() => (window as any).__mt.walk.viewer.world.camera.three.position.toArray());
    await page.keyboard.press("t");
    await page.keyboard.press("f");
    await page.waitForTimeout(600);
    const after = await page.evaluate(() => (window as any).__mt.walk.viewer.world.camera.three.position.toArray());
    expect(Math.hypot(after[0] - before[0], after[1] - before[1], after[2] - before[2])).toBeLessThan(0.05);

    // fly up with G + E, then gravity brings you back down to the floor
    await page.keyboard.press("g");
    await hold(page, "e", 1200);
    expect((await st(page)).feetY).toBeGreaterThan(b1.min.y + 1.0);
    await page.keyboard.press("g");
    await expect.poll(async () => Math.abs((await st(page)).feetY - b1.min.y), { timeout: 5000 }).toBeLessThan(0.08);

    // look around by dragging: yaw changes, position does not
    const y0 = (await st(page)).yaw;
    const c = await page.locator("canvas").first().boundingBox();
    await page.mouse.move(c!.x + c!.width / 2, c!.y + c!.height / 2);
    await page.mouse.down();
    await page.mouse.move(c!.x + c!.width / 2 + 200, c!.y + c!.height / 2, { steps: 8 });
    await page.mouse.up();
    expect(Math.abs((await st(page)).yaw - y0)).toBeGreaterThan(0.5);
    await page.click("#walk-exit-btn");
    await expect.poll(async () => (await st(page)).active).toBe(false);
  });

  test("edge guard: with the level-2 east wall hidden you stop before the 3.5 m slab edge (no fall); Fly goes over it", async ({ page }) => {
    await open(page);
    const b2 = await box(page, u202); // Unit 202: level 2, east half
    // hide the level-2 east wall (hidden elements never block), like a missing facade
    const hid = await page.evaluate(async (top) => {
      const v = (window as any).__mt.walk.viewer;
      const info = [...v.loadedModels.values()][0] as any;
      const cats = await info.model.getItemsOfCategories([/^IFCWALL/i]);
      const walls = Object.values(cats).flat() as number[];
      const east: number[] = [];
      for (const id of walls) {
        const b = await info.model.getMergedBox([id]);
        if (b.min.x > top.x - 0.6 && b.min.y > top.y - 0.5 && b.max.y < top.y + 3.5) east.push(id);
      }
      await info.model.setVisible(east, false);
      await v.fragments.core.update(true);
      return east.length;
    }, { x: b2.max.x, y: b2.min.y });
    expect(hid).toBe(1);
    await enterAt(page, u202, 0.0, -Math.PI / 2); // facing +x, towards the open edge
    await expect.poll(async () => Math.abs((await st(page)).feetY - b2.min.y), { timeout: 5000 }).toBeLessThan(0.08);
    await page.keyboard.down("Shift");
    await page.keyboard.down("w");
    await page.waitForTimeout(4000);
    await page.keyboard.up("w");
    await page.keyboard.up("Shift");
    const s = await st(page);
    console.log(`[W1] edge: stopped ${(b2.max.x + 0.25 - s.pos.x).toFixed(2)} m before the slab edge, reason ${s.blockedBy || "-"}`);
    expect(Math.abs(s.feetY - b2.min.y)).toBeLessThan(0.08); // did not fall
    expect(s.pos.x).toBeLessThan(b2.max.x + 0.25); // still on the slab (slab edge = room edge + wall 0.25 m)
    expect(s.pos.x).toBeGreaterThan(b2.max.x + 0.25 - 0.9); // within 0.9 m of the edge (edge is seen 0.5 m ahead)
    expect(s.blockedBy).toBe("edge");
    await expect(page.locator("#walk-readout")).toContainText("edge ahead");
    // Fly (G) ignores edges: you float out over the edge and stay at that height
    await page.keyboard.press("g");
    await hold(page, "w", 1000);
    const f = await st(page);
    expect(f.pos.x).toBeGreaterThan(b2.max.x + 0.25);
    expect(Math.abs(f.feetY - b2.min.y)).toBeLessThan(0.05);
    await page.keyboard.press("Escape");
  });

  test("Sales unit card → 🚶 Walk in: you stand inside that unit on its floor", async ({ page }) => {
    await open(page);
    await page.click("#toggle-sales-btn");
    await expect(page.locator(".stacking-unit-cell").first()).toBeVisible({ timeout: 15_000 });
    await page.locator('.stacking-unit-cell[data-unit-key="Unit 202"]').click();
    await expect(page.locator("#sales-card-walk-btn")).toBeEnabled();
    await page.click("#sales-card-walk-btn");
    await expect.poll(async () => (await st(page)).active).toBe(true);
    const units = (await api(`/api/projects/${pid}/units`)).units;
    const b = await box(page, units.find((u: any) => u.unit_key === "Unit 202").member_element_guids[0]);
    const s = await st(page);
    expect(s.pos.x).toBeGreaterThan(b.min.x);
    expect(s.pos.x).toBeLessThan(b.max.x);
    expect(s.pos.z).toBeGreaterThan(b.min.z);
    expect(s.pos.z).toBeLessThan(b.max.z);
    await expect.poll(async () => Math.abs((await st(page)).feetY - b.min.y), { timeout: 5000 }).toBeLessThan(0.08);
    await expectCameraAtEyes(page);
    await page.keyboard.press("Escape");
  });

  test("on-screen arrows walk too (tablet)", async ({ page }) => {
    await open(page);
    await enterAt(page, u101, 0.0, -Math.PI / 2);
    const x0 = (await st(page)).pos.x;
    const up = page.locator('.walk-key[data-key="arrowup"]');
    const bb = (await up.boundingBox())!;
    expect(bb.width).toBeGreaterThanOrEqual(44);
    await page.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2);
    await page.mouse.down();
    await expect.poll(async () => (await st(page)).pos.x - x0, { timeout: 8000 }).toBeGreaterThan(0.8);
    await page.mouse.up();
    const moved = (await st(page)).pos.x - x0;
    expect(moved).toBeLessThan(2.5);
    await page.keyboard.press("Escape");
  });
});

/**
 * Q3 Faster first load (FAST suite, isolated test server, own project with samples A + B).
 * Stage A: after one full load, the next open draws every building's real massing (true size and place) and frames
 * the whole site before any model has loaded; the massing boxes match the loaded models and disappear as they load.
 */
import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE } from "../helpers/env";

let pid = 0;

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

async function openAndLoad(page: Page) {
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => (window as any).__mt && (window as any).__mt.loadedModelCount >= 2, null, { timeout: 90_000 });
  await expect(page.locator("#load-progress-label")).toContainText("All 2 models loaded", { timeout: 30_000 });
}

test.describe("Q3 Faster first load (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Q3 load project" }) })).id;
    for (const k of ["A", "B"]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), path.basename(files[k]));
      form.append("project_id", String(pid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(2);
    // sample B next to A, so the two boxes differ
    const models = await api(`/api/projects/${pid}/models`);
    const b = models.find((m: any) => /sample_building_b/i.test(m.filename));
    await api(`/api/models/${b.id}/placement`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ place_x: 40, place_y: 0, place_z: 0, place_rot_deg: 0 }) });
  });

  test("second open: real massing framed before any model loads, then replaced by the models", async ({ page }) => {
    await page.setViewportSize({ width: 1400, height: 850 });
    // first visit: nothing remembered → plain placeholders, no massing preview
    await openAndLoad(page);
    expect(await page.evaluate(() => (window as any).__mtMassingPreview ?? null)).toBeNull();
    const loaded = await page.evaluate(() => [...(window as any).__mt.walk.viewer.loadedModels.values()].map((i: any) => ({ id: i.id, box: i.boundingBox })));
    expect(loaded.length).toBe(2);

    // slow the frag downloads so the preview can be seen before the models arrive
    await page.route("**/frag**", async (route) => { await new Promise((r) => setTimeout(r, 1500)); await route.continue(); });
    await page.evaluate(() => caches.delete("mt-frag-cache-v1"));
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mtMassingPreview, null, { timeout: 30_000 });
    const pre = await page.evaluate(() => {
      const v = (window as any).__mt.walk.viewer;
      const boxes = [...v.placeholderMeshes.entries()].filter(([, o]: any) => o.userData?.massingPreview).map(([id, o]: any) => {
        const g = o.children[0].geometry.parameters;
        return { id, size: { x: g.width, y: g.height, z: g.depth }, center: { x: o.position.x, y: o.position.y, z: o.position.z } };
      });
      return { preview: (window as any).__mtMassingPreview, loadedAtPreview: v.loadedModels.size, boxes, cam: v.world.camera.three.position.toArray() };
    });
    console.log(`[Q3] massing preview: ${JSON.stringify(pre.preview)}, loaded then: ${pre.loadedAtPreview}`);
    expect(pre.preview.count).toBe(2);
    expect(pre.loadedAtPreview).toBe(0);
    for (const b of pre.boxes) {
      const l = loaded.find((x) => x.id === b.id)!;
      expect(b.size.x).toBeCloseTo(l.box.max.x - l.box.min.x, 1);
      expect(b.size.y).toBeCloseTo(l.box.max.y - l.box.min.y, 1);
      expect(b.center.z).toBeCloseTo((l.box.min.z + l.box.max.z) / 2, 1);
    }
    fs.mkdirSync(path.join(__dirname, "../../../docs/reports/screens/q3"), { recursive: true });
    await page.screenshot({ path: path.join(__dirname, "../../../docs/reports/screens/q3/fast_massing_preview.png") });

    // the models replace the massing as they load
    await expect(page.locator("#load-progress-label")).toContainText("All 2 models loaded", { timeout: 60_000 });
    expect(await page.evaluate(() => (window as any).__mt.walk.viewer.massingPreviewCount())).toBe(0);
  });

  test("a moved model falls back to the plain placeholder until it loads again", async ({ page }) => {
    await page.setViewportSize({ width: 1400, height: 850 });
    await openAndLoad(page);
    const models = await api(`/api/projects/${pid}/models`);
    const b = models.find((m: any) => /sample_building_b/i.test(m.filename));
    await api(`/api/models/${b.id}/placement`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ place_x: 60, place_y: 0, place_z: 0, place_rot_deg: 0 }) });
    await page.route("**/frag**", async (route) => { await new Promise((r) => setTimeout(r, 1500)); await route.continue(); });
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mtMassingPreview, null, { timeout: 30_000 });
    expect((await page.evaluate(() => (window as any).__mtMassingPreview)).count).toBe(1); // only A is remembered as it is
    await expect(page.locator("#load-progress-label")).toContainText("All 2 models loaded", { timeout: 60_000 });
  });
});

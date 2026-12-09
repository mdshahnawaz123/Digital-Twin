/**
 * Quantities (BOQ) (FAST suite, isolated test server, own project with samples A + B).
 * Project ▾ → 📐 Quantities (BOQ): sections with count, area, volume and length; filter by building; Excel download
 * (Summary, BOQ by type, By building & level, Elements, How measured). Maths and roles: backend/tests/test_boq.py.
 */
import { test, expect } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE, screensDir } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

let pid = 0;
const shots = screensDir("boq_screens");

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

test.describe("Quantities (BOQ) (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "BOQ project" }) })).id;
    for (const k of ["A", "B"]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), path.basename(files[k]));
      form.append("project_id", String(pid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(2);
  });

  test("sections, building filter and Excel download", async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mtBoq !== undefined, null, { timeout: 60_000 });
    await openMenuFor(page, "#toggle-boq-btn");
    await page.click("#toggle-boq-btn");
    await expect(page.locator("#boq-modal")).toBeVisible();
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoq.loaded)).toBe(true);
    const all = await page.evaluate(() => (window as any).__mtBoq.data);
    expect(all.elements).toBeGreaterThan(5);
    await expect(page.locator("#bq-table tr", { hasText: "Walls" })).toContainText("m²");
    await expect(page.locator("#bq-table tr.bq-total")).toContainText(String(all.elements));
    await page.screenshot({ path: path.join(shots, "boq_panel.png") });
    // one building
    const b = all.buildings[0];
    await page.selectOption("#bq-building", b);
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoq.data.elements)).toBeLessThan(all.elements);
    // Excel
    const [dl] = await Promise.all([page.waitForEvent("download"), page.click("#bq-download")]);
    expect(dl.suggestedFilename()).toMatch(/_BOQ\.xlsx$/);
    await expect(page.locator("#bq-status")).toContainText("Downloaded");
  });

  test("3D: show only one section, colour override on a type, legend, reset", async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mtBoq !== undefined, null, { timeout: 60_000 });
    await expect.poll(() => page.evaluate(() => ((window as any).__mt?.models || []).length), { timeout: 90_000 }).toBe(2); // both models loaded
    await openMenuFor(page, "#toggle-boq-btn");
    await page.click("#toggle-boq-btn");
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoq.loaded)).toBe(true);
    const d = await page.evaluate(() => (window as any).__mtBoq.data);
    const walls = d.sections.find((s: any) => s.section === "Walls");
    // only the walls
    await page.locator(`tr[data-sec="${walls.section_no}"] [data-only]`).click();
    await expect(page.locator("#boq-modal")).toBeHidden();
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoq.applied?.shown)).toBe(walls.count);
    await expect(page.locator("#legend-overlay")).toBeVisible();
    await expect(page.locator(".bq-legend-row")).toHaveCount(1);
    await page.screenshot({ path: path.join(shots, "boq_walls_only.png") });
    // find a type, give it its own colour, tick it with the slabs section and colour both (the rest ghosted)
    await openMenuFor(page, "#toggle-boq-btn");
    await page.click("#toggle-boq-btn");
    await expect(page.locator("#boq-modal")).toBeVisible();
    const t = d.by_type.find((x: any) => x.section_no === walls.section_no);
    await page.fill("#bq-find", t.type.slice(0, 6));
    const tick = page.locator(`.bq-tick[data-k="t:${walls.section_no}|${t.type}"]`);
    await tick.check();
    await page.locator(`.bq-tcol[data-tk="t:${walls.section_no}|${t.type}"]`).evaluate((el: HTMLInputElement) => { el.value = "#ff00ff"; el.dispatchEvent(new Event("input")); });
    await page.fill("#bq-find", "");
    const slabs = d.sections.find((s: any) => s.section === "Floors and slabs");
    await page.locator(`.bq-tick[data-k="s:${slabs.section_no}"]`).check();
    await page.click("#bq-colour");
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoq.applied?.mode)).toBe("colour");
    expect(await page.evaluate(() => (window as any).__mtBoq.applied.shown)).toBe(t.count + slabs.count);
    await expect(page.locator(".bq-legend-row")).toHaveCount(2);
    await expect(page.locator(".bq-legend-row").first().locator(".legend-swatch")).toHaveAttribute("style", /#ff00ff/);
    await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(shots, "boq_colour_override.png") });
    // legend row: that group alone
    await page.locator(".bq-legend-row").nth(1).click();
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoq.applied?.shown)).toBe(slabs.count);
    // reset
    await page.locator("#legend-items .legend-item", { hasText: "Reset 3D" }).click();
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoq.applied)).toBeNull();
    await expect(page.locator("#legend-overlay")).toBeHidden();
  });

  test("element panel: select same type, hide type, show only type, show all", async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await expect.poll(() => page.evaluate(() => ((window as any).__mt?.models || []).length), { timeout: 90_000 }).toBe(2);
    const d = await (await fetch(`${BASE}/api/projects/${pid}/boq`)).json();
    const walls = d.sections.find((s: any) => s.section === "Walls");
    const g = (await (await fetch(`${BASE}/api/projects/${pid}/boq/elements?groups=${encodeURIComponent(JSON.stringify([{ key: "w", section_no: walls.section_no }]))}`)).json()).groups[0];
    const [mid, guids] = Object.entries(g.models)[0] as [string, string[]];
    const wall = guids[0];
    await page.evaluate(({ m, w }) => (window as any).__mt.selectElement(Number(m), w), { m: mid, w: wall });
    await expect(page.locator("#tt-bar")).toBeVisible({ timeout: 15_000 });
    // same IFC class: every wall
    await page.click("#tt-class");
    await expect.poll(() => page.evaluate(() => (window as any).__mtTypeTools.last?.shown)).toBe(walls.count);
    await expect(page.locator("#tt-status")).toContainText("IfcWall");
    // same type (sample walls have no Family and Type: same class and name)
    await page.click("#tt-same");
    await expect.poll(() => page.evaluate(() => (window as any).__mtTypeTools.last?.scope)).toBe("type");
    await page.screenshot({ path: path.join(shots, "same_type_selected.png") });
    // hide the type: the wall is hidden
    await page.click("#tt-hide-type");
    await expect.poll(() => page.evaluate(({ m, w }) => (window as any).__mt.getElementVisibility(Number(m), [w]).then((r: any) => r[w]), { m: mid, w: wall })).toBe(false);
    await expect(page.locator("#tt-status")).toContainText("hidden");
    // show all: back
    await page.click("#tt-show-all");
    await expect.poll(() => page.evaluate(({ m, w }) => (window as any).__mt.getElementVisibility(Number(m), [w]).then((r: any) => r[w]), { m: mid, w: wall })).toBe(true);
    // show only the type: another wall of a different name is hidden, this one visible
    await page.click("#tt-only-type");
    await expect.poll(() => page.evaluate(() => (window as any).__mtTypeTools.last?.action)).toBe("only-type");
    const vis = await page.evaluate(({ m, ws }) => (window as any).__mt.getElementVisibility(Number(m), ws), { m: mid, ws: guids });
    expect(vis[wall]).toBe(true);
    await page.screenshot({ path: path.join(shots, "show_only_type.png") });
    await page.click("#tt-show-all");
    await expect.poll(() => page.evaluate(() => (window as any).__mtTypeTools.last?.action)).toBe("show-all");
  });

  test("materials (read from the IFC, select in 3D) and compare versions", async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await expect.poll(() => page.evaluate(() => ((window as any).__mt?.models || []).length), { timeout: 90_000 }).toBe(2);
    await openMenuFor(page, "#toggle-boq-btn");
    await page.click("#toggle-boq-btn");
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoq.loaded)).toBe(true);
    await page.click("#bq-mat-btn");
    // materials are prepared at import now; the "Read" button only shows while that has not finished yet
    await expect.poll(async () => (await page.locator("#bq-mat-read").count()) > 0
      || (await page.evaluate(() => ((window as any).__mtBoq.materials?.materials?.length || 0) > 0)), { timeout: 30_000 }).toBe(true);
    if (await page.locator("#bq-mat-read").count()) await page.click("#bq-mat-read").catch(() => {});
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoq.materials?.materials?.length), { timeout: 60_000 }).toBeGreaterThan(0);
    const mats = await page.evaluate(() => (window as any).__mtBoq.materials.materials);
    await page.locator(".bq-mrow").first().click();
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoq.matSelected?.shown)).toBe(mats[0].elements);
    await page.screenshot({ path: path.join(shots, "boq_materials.png") });
    // compare the two sample models (each has one version)
    await page.click("#bq-ver-btn");
    await expect(page.locator("#bq-ver")).toContainText("one version so far");
    await page.click("#bq-v-go");
    await expect(page.locator("#bq-v-sum")).toContainText("types added");
    const ch = await page.evaluate(() => (window as any).__mtBoq.changes);
    expect(ch.rows.length).toBeGreaterThan(0);
    await page.screenshot({ path: path.join(shots, "boq_compare.png") });
  });
});

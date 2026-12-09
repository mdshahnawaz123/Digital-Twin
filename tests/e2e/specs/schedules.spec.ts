/**
 * Schedules (FAST suite, isolated test server, own project with samples A + B; sign-in off = full rights).
 * Project ▾ → 📋 Schedules: category, add fields, sort/group (not itemized), preview with Count and totals, click a row
 * → highlighted in 3D, Excel download, save and reopen. Maths and roles: backend/tests/test_schedules.py.
 */
import { test, expect } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE, screensDir } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

let pid = 0;
const shots = screensDir("schedules_screens");

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

test.describe("Schedules (FAST)", () => {
  test.setTimeout(150_000);
  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Schedule project" }) })).id;
    for (const k of ["A", "B"]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), path.basename(files[k]));
      form.append("project_id", String(pid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(2);
  });

  test("build a wall schedule like Revit: fields, group by name, totals, 3D row, Excel, save", async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await expect.poll(() => page.evaluate(() => ((window as any).__mt?.models || []).length), { timeout: 90_000 }).toBe(2);
    await openMenuFor(page, "#toggle-schedules-btn");
    await page.click("#toggle-schedules-btn");
    await expect(page.locator("#schedules-modal")).toBeVisible();
    await page.selectOption("#sc-cat", "ifc:IfcWall");
    await expect.poll(() => page.evaluate(() => (window as any).__mtSchedules.fields.length)).toBeGreaterThan(10);
    // parameter search, then add Name, Count and Area by double-click
    for (const [q, label] of [["Name", "Name"], ["Count", "Count"], ["Area", "Area (m²)"]]) {
      await page.fill("#sc-search", q);
      await page.locator("#sc-avail option", { hasText: new RegExp(`^${label.replace(/[()]/g, "\\$&")}$`) }).first().dblclick();
    }
    await page.fill("#sc-search", "");
    await expect(page.locator("#sc-sched option")).toHaveCount(3);
    // sorting/grouping: by Name, not itemized, grand totals
    await page.click('.sc-tab[data-tab="sort"]');
    await page.locator('.sc-sf[data-i="0"]').selectOption("b:name");
    await page.uncheck("#sc-itemize");
    await page.fill("#sc-name", "WV_Wall Schedule");
    await page.click("#sc-run");
    await expect.poll(() => page.evaluate(() => (window as any).__mtSchedules.result?.row_count)).toBeGreaterThan(0);
    const d = await page.evaluate(() => (window as any).__mtSchedules.result);
    expect(d.columns.map((c: any) => c.label)).toEqual(["Name", "Count", "Area (m²)"]);
    expect(d.totals[1]).toBe(d.elements);
    await expect(page.locator("#sc-preview .sc-title")).toHaveText("<WV_Wall Schedule>");
    await expect(page.locator("#sc-preview tr.sc-tot")).toContainText("Grand total");
    await page.screenshot({ path: path.join(shots, "schedule_preview.png") });
    // a row in 3D
    await page.locator("#sc-preview tr.sc-r").first().click();
    await expect.poll(() => page.evaluate(() => (window as any).__mtSchedules.row?.shown)).toBe(d.rows[0].cells[1]);
    // Excel
    const [dl] = await Promise.all([page.waitForEvent("download"), page.click("#sc-xlsx")]);
    expect(dl.suggestedFilename()).toMatch(/WV_Wall_Schedule\.xlsx$/);
    // save, reopen from the saved list
    await page.click("#sc-save");
    await expect(page.locator("#sc-status")).toContainText("Saved");
    await expect(page.locator("#sc-saved option", { hasText: "WV_Wall Schedule" })).toHaveCount(1);
    const saved = await api(`/api/projects/${pid}/schedules`);
    expect(saved[0].spec.fields).toEqual(["b:name", "b:count", "q:area"]);
  });
});

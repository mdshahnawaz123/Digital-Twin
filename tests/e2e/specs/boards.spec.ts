/**
 * Boards (FAST suite, isolated test server, own project with samples A + B; sign-in off = full rights).
 * Project ▾ → 📊 Boards: three picks → a bar chart of walls by level; click a bar → its walls selected in 3D; colour the
 * model by the chart; board filter on/off changes every card; donut and total cards; save the board and a template.
 * Maths and roles: backend/tests/test_boards.py.
 */
import { test, expect } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE, screensDir } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

let pid = 0;
const shots = screensDir("boards_screens");

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

test.describe("Boards (FAST)", () => {
  test.setTimeout(150_000);
  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Boards project" }) })).id;
    for (const k of ["A", "B"]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), path.basename(files[k]));
      form.append("project_id", String(pid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(2);
  });

  test("three picks to a chart, select and colour in 3D, filters, save, template", async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await expect.poll(() => page.evaluate(() => ((window as any).__mt?.models || []).length), { timeout: 90_000 }).toBe(2);
    await openMenuFor(page, "#toggle-boards-btn");
    await page.click("#toggle-boards-btn");
    await expect(page.locator("#boards-panel")).toBeVisible();
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoards.loaded)).toBe(true);
    // 1 category, 2 parameter, 3 chart
    await page.selectOption("#bd-new-cat", "ifc:IfcWall");
    await expect(page.locator('#bd-new-field option[value="b:level"]')).toHaveCount(1);
    await page.selectOption("#bd-new-field", "b:level");
    await page.selectOption("#bd-new-kind", "bar");
    await page.click("#bd-add-btn");
    await expect(page.locator(".bd-card .bd-bar").first()).toBeVisible({ timeout: 30_000 });
    const card = await page.evaluate(() => { const b = (window as any).__mtBoards; return b.data[b.cards[0].id]; });
    expect(card.groups.length).toBeGreaterThan(1);
    const walls = card.total;
    // click the first bar: its walls are selected in 3D
    await page.locator(".bd-card .bd-bar").first().click();
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoards.selected?.shown)).toBe(card.groups[0].count);
    // colour the model by the chart
    await page.locator(".bd-card .bd-colour").first().click();
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoards.coloured?.shown)).toBe(walls);
    await expect(page.locator("#legend-overlay")).toBeVisible();
    await page.screenshot({ path: path.join(shots, "board_bar_coloured.png") });
    // a donut (slab area by level) and a total
    await page.selectOption("#bd-new-cat", "ifc:IfcSlab");
    await page.selectOption("#bd-new-field", "b:level");
    await page.selectOption("#bd-new-kind", "donut");
    await page.selectOption("#bd-new-measure", "q:area");
    await page.click("#bd-add-btn");
    await page.selectOption("#bd-new-kind", "total");
    await page.click("#bd-add-btn");
    await expect(page.locator(".bd-card")).toHaveCount(3);
    await expect(page.locator(".bd-card svg path").first()).toBeVisible({ timeout: 30_000 });
    await expect(page.locator(".bd-card .bd-big-num")).toBeVisible();
    // board filter: one level; every card follows; switched off, back to all
    const level = card.groups[0].value;
    await page.selectOption("#bd-f-field", "b:level");
    await page.fill("#bd-f-value", level);
    await page.click("#bd-f-add");
    await expect.poll(() => page.evaluate(() => { const b = (window as any).__mtBoards; return b.data[b.cards[0].id]?.total; })).toBe(card.groups[0].count);
    await page.locator(".bd-f-on").first().uncheck();
    await expect.poll(() => page.evaluate(() => { const b = (window as any).__mtBoards; return b.data[b.cards[0].id]?.total; })).toBe(walls);
    await page.screenshot({ path: path.join(shots, "board_three_cards.png") });
    // save, and save as a firm template
    await page.fill("#bd-name", "Walls and slabs");
    await page.click("#bd-save");
    await expect(page.locator("#bd-status")).toContainText("Saved");
    await page.click("#bd-save-tpl");
    await expect(page.locator("#bd-status")).toContainText("template");
    const lst = await api(`/api/projects/${pid}/boards`);
    expect(lst.boards.map((b: any) => b.name)).toEqual(["Walls and slabs"]);
    expect(lst.boards[0].cards.length).toBe(3);
    expect(lst.templates.map((t: any) => t.name)).toEqual(["Walls and slabs"]);
    await page.click("#bd-reset3d");
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoards.coloured)).toBeNull();
  });

  test("rule check, missing values, model check and Excel export", async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await expect.poll(() => page.evaluate(() => ((window as any).__mt?.models || []).length), { timeout: 90_000 }).toBe(2);
    await openMenuFor(page, "#toggle-boards-btn");
    await page.click("#toggle-boards-btn");
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoards.loaded)).toBe(true);
    await page.selectOption("#bd-saved", "");
    // rule: walls whose name contains "North" pass
    await page.selectOption("#bd-new-cat", "ifc:IfcWall");
    await page.selectOption("#bd-new-kind", "rule");
    await page.selectOption("#bd-cond-field", "b:name");
    await page.selectOption("#bd-cond-op", "contains");
    await page.fill("#bd-cond-value", "North");
    await page.click("#bd-add-btn");
    await expect(page.locator(".bd-card .bd-sel-bad")).toBeVisible({ timeout: 30_000 });
    const rule = await page.evaluate(() => { const b = (window as any).__mtBoards; return b.data[b.cards[0].id]; });
    expect(rule.kind).toBe("rule");
    expect(rule.pass + rule.fail).toBe(rule.total);
    expect(rule.pass).toBeGreaterThan(0);
    // select the failing walls in 3D, then show only them
    await page.locator(".bd-card .bd-sel-bad").click();
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoards.selected?.shown)).toBe(rule.fail);
    await page.locator(".bd-card .bd-only-bad").click();
    await expect.poll(() => page.evaluate(() => (window as any).__mtBoards.selected?.mode)).toBe("only");
    await page.screenshot({ path: path.join(shots, "board_rule_failing_only.png") });
    // missing values: the sample walls have no Revit Family and Type
    await page.selectOption("#bd-new-kind", "missing");
    await page.selectOption("#bd-new-field", "b:family_type");
    await page.click("#bd-add-btn");
    await expect.poll(() => page.evaluate(() => { const b = (window as any).__mtBoards; return b.data[b.cards[1]?.id]?.missing; }), { timeout: 30_000 }).toBe(rule.total);
    // model check: sample models have no Revit categories, so it says so
    await page.click("#bd-check");
    await expect(page.locator("#bd-status")).toContainText("None of the usual parameters");
    // Excel
    await page.fill("#bd-name", "QC board");
    const [dl] = await Promise.all([page.waitForEvent("download"), page.click("#bd-xlsx")]);
    expect(dl.suggestedFilename()).toMatch(/QC_board\.xlsx$/);
    await page.click("#bd-reset3d");
  });
});

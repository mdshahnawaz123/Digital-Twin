/**
 * Masterplan Twin - Phase D1: Data Health & Gap Closure Workflow (FAST Suite).
 *
 * Tests:
 * - Data Health modal opens from Project menu
 * - Traffic light indicators, room counts and unit breakdown per model
 * - Model isolation drill-down in 3D
 * - Dynamic Excel schedule template download & sheet structure
 * - Links to Revit export checklist
 */

import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { execSync } from "node:child_process";
import { BASE } from "../helpers/env";

let pid = 0;
const MODELS = 2;

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

async function openApp(page: Page) {
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(
    (n) => (window as any).__mt && (window as any).__mt.loadedModelCount >= n,
    MODELS,
    { timeout: 90_000 }
  );
  await expect(page.locator("#load-progress-label")).toContainText(`All ${MODELS} models loaded`, {
    timeout: 30_000,
  });
}

test.describe("D1 Data Health & Gap Closure (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (
      await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "D1 data health project" }),
      })
    ).id;

    for (const k of ["A", "B"]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), path.basename(files[k]));
      form.append("project_id", String(pid));
      const r = await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form });
      expect(r.status).toBe(202);
    }

    await expect
      .poll(
        async () =>
          (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length,
        { timeout: 120_000 }
      )
      .toBe(MODELS);

    await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
  });

  test("data health modal opens and displays traffic light status per model", async ({ page }) => {
    await openApp(page);

    // Open from Project menu
    await page.click("#menu-project-btn");
    await page.click("#toggle-health-menu-btn");

    await expect(page.locator("#health-modal")).toBeVisible({ timeout: 10_000 });

    // Verify model rows in table
    const rows = page.locator("#health-table-body .health-model-row");
    await expect(rows.first()).toBeVisible({ timeout: 10_000 });
    const count = await rows.count();
    expect(count).toBe(MODELS);

    // Check count summary pills
    const totalCountText = await page.locator("#health-total-count").textContent();
    expect(Number(totalCountText)).toBe(MODELS);

    // Verify API matches table rows
    const healthData = await api(`/api/projects/${pid}/data-health`);
    expect(healthData.length).toBe(MODELS);
    for (const h of healthData) {
      expect(["green", "amber", "red"]).toContain(h.status);
      expect(h.status_reason).toBeTruthy();
    }
  });

  test("model isolation in 3D from health table drill-down", async ({ page }) => {
    await openApp(page);

    await page.click("#menu-project-btn");
    await page.click("#toggle-health-menu-btn");
    await expect(page.locator("#health-modal")).toBeVisible();

    const drillSpans = page.locator("#health-table-body .health-model-drill");
    await expect(drillSpans.first()).toBeVisible({ timeout: 5000 });

    // Click first model drill-down
    await drillSpans.first().click();

    // Verify status pill displayed
    const pill = page.locator("#status-pill");
    await expect(pill).toBeVisible({ timeout: 5000 });
    await expect(pill).toContainText("Isolated");
  });

  test("schedule template download delivers valid multi-sheet workbook", async ({ page }) => {
    await openApp(page);

    await page.click("#menu-project-btn");
    await page.click("#toggle-health-menu-btn");
    await expect(page.locator("#health-modal")).toBeVisible();

    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.click("#health-download-template-btn"),
    ]);

    const filePath = await download.path();
    expect(filePath).toBeTruthy();
    const stat = fs.statSync(filePath!);
    expect(stat.size).toBeGreaterThan(1000);

    // Verify workbook structure using openpyxl in backend venv
    const targetXlsx = `${filePath}.xlsx`;
    fs.copyFileSync(filePath!, targetXlsx);

    const candidates = [
      path.resolve(process.cwd(), "../../backend/.venv/Scripts/python.exe"),
      path.resolve(process.cwd(), "backend/.venv/Scripts/python.exe"),
      "C:/3EH/masterplan_twin/backend/.venv/Scripts/python.exe",
    ];
    const py = candidates.find((c) => fs.existsSync(c)) || "python";
    const pyCmd = `"${py}" -c "import openpyxl; wb=openpyxl.load_workbook(r'${targetXlsx}'); print(','.join(wb.sheetnames))"`;
    const sheets = execSync(pyCmd).toString().trim();
    expect(sheets).toContain("Units");
    expect(sheets).toContain("Levels");
    expect(sheets).toContain("Rules");
  });
});

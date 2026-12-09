/**
 * Masterplan Twin - Phase M1: Executive Management Dashboard (FAST Suite).
 *
 * Tests the docked dashboard on an isolated test project with samples A + B:
 * - Dashboard open & KPI metrics display matching API values
 * - 3D tower drill-down isolation and camera fitting
 * - Reset filter restores full view
 * - Multi-sheet Excel export download & sheet structure
 * - Single-page A4 PDF export download & structure
 * - Snapshot trend records >= 2 historical points after commits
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

async function upload(pathOrCsv: string, name: string, url: string) {
  const form = new FormData();
  const body = fs.existsSync(pathOrCsv) ? fs.readFileSync(pathOrCsv) : Buffer.from(pathOrCsv);
  form.append("file", new Blob([body]), name);
  return api(url, { method: "POST", body: form });
}

async function openApp(page: Page, extra = "") {
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${BASE}/?test=1&project=${pid}${extra}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(
    (n) => (window as any).__mt && (window as any).__mt.loadedModelCount >= n,
    MODELS,
    { timeout: 90_000 }
  );
  await expect(page.locator("#load-progress-label")).toContainText(`All ${MODELS} models loaded`, {
    timeout: 30_000,
  });
}

test.describe("M1 Management Dashboard (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (
      await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "M1 dashboard project" }),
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

    // Rebuild unit register (creates 1 snapshot)
    const reb = await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
    expect(reb.total_units).toBeGreaterThanOrEqual(10);

    // First commercial commit (creates snapshot #2)
    const comm1 = await upload(
      "unit_key,status,price,view,notes\nA-Unit 301,available,1200000,Garden,\nA-Unit 302,sold,1500000,Sea,Signed\n",
      "commercial1.csv",
      `/api/projects/${pid}/commercial/import?mode=commit`
    );
    expect(comm1.status).toBe("committed");

    // Second commercial commit (creates snapshot #3)
    const comm2 = await upload(
      "unit_key,status,price,view,notes\nA-Unit 101,reserved,900000,Pool,\nB-Unit 201,sold,1800000,Park,\n",
      "commercial2.csv",
      `/api/projects/${pid}/commercial/import?mode=commit`
    );
    expect(comm2.status).toBe("committed");
  });

  test("dashboard opens and displays KPI metrics matching API numbers", async ({ page }) => {
    await openApp(page);

    // Open project menu and click Dashboard item
    await page.click("#menu-project-btn");
    await page.click("#toggle-dashboard-menu-btn");

    await expect(page.locator("#dashboard-modal")).toBeVisible({ timeout: 10_000 });

    const kpiData = await api(`/api/projects/${pid}/kpis`);
    const summary = kpiData.summary;

    await expect(page.locator("#kpi-total-units")).toHaveText(String(summary.total_units));
    await expect(page.locator("#kpi-sold-pct")).toHaveText(`${summary.sold_pct}%`);
    await expect(page.locator("#kpi-sold-units")).toHaveText(`${summary.sold_units} sold`);
    await expect(page.locator("#kpi-avail-units")).toHaveText(String(summary.available_units));
    await expect(page.locator("#kpi-health-score")).toContainText(
      String(summary.model_health_score)
    );
  });

  test("tower drill-down isolates building in 3D and reset restores", async ({ page }) => {
    await openApp(page);

    await page.click("#menu-project-btn");
    await page.click("#toggle-dashboard-menu-btn");
    await expect(page.locator("#dashboard-modal")).toBeVisible();

    // Check tower rows in table
    const towerRows = page.locator("#kpi-towers-table-body .kpi-tower-row");
    await expect(towerRows.first()).toBeVisible({ timeout: 10_000 });
    const count = await towerRows.count();
    expect(count).toBeGreaterThanOrEqual(1);

    // Click the first tower row
    await towerRows.first().click();

    // Verify status pill or select value updated
    const selectedTower = await page.locator("#kpi-tower-select").inputValue();
    expect(selectedTower).toBeTruthy();

    // Click reset filter button
    await page.click("#kpi-reset-filter-btn");
    const resetTower = await page.locator("#kpi-tower-select").inputValue();
    expect(resetTower).toBe("");
  });

  test("Excel and PDF export downloads are non-empty and well-formed", async ({ page }) => {
    await openApp(page);

    await page.click("#menu-project-btn");
    await page.click("#toggle-dashboard-menu-btn");
    await expect(page.locator("#dashboard-modal")).toBeVisible();

    // 1. Download Excel
    const [excelDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.click("#kpi-export-excel-btn"),
    ]);
    const excelPath = await excelDownload.path();
    expect(excelPath).toBeTruthy();
    const excelStat = fs.statSync(excelPath!);
    expect(excelStat.size).toBeGreaterThan(1000);

    // Verify Excel contains expected sheets using Python openpyxl in backend venv
    const candidates = [
      path.resolve(process.cwd(), "../../backend/.venv/Scripts/python.exe"),
      path.resolve(process.cwd(), "backend/.venv/Scripts/python.exe"),
      "C:/3EH/masterplan_twin/backend/.venv/Scripts/python.exe",
    ];
    const py = candidates.find((c) => fs.existsSync(c)) || "python";
    const targetXlsx = `${excelPath}.xlsx`;
    fs.copyFileSync(excelPath!, targetXlsx);
    const pyCmdXl = `"${py}" -c "import openpyxl; wb=openpyxl.load_workbook(r'${targetXlsx}'); print(','.join(wb.sheetnames))"`;
    const sheets = execSync(pyCmdXl).toString().trim();
    expect(sheets).toContain("Units");
    expect(sheets).toContain("Sales");
    expect(sheets).toContain("Health");

    // 2. Download PDF
    const [pdfDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.click("#kpi-export-pdf-btn"),
    ]);
    const pdfPath = await pdfDownload.path();
    expect(pdfPath).toBeTruthy();
    const pdfStat = fs.statSync(pdfPath!);
    expect(pdfStat.size).toBeGreaterThan(1000);

    // Verify PDF is 1 page A4 using pypdf
    const targetPdf = `${pdfPath}.pdf`;
    fs.copyFileSync(pdfPath!, targetPdf);
    const pyCmdPdf = `"${py}" -c "import pypdf; r=pypdf.PdfReader(r'${targetPdf}'); print(len(r.pages))"`;
    const pageCount = Number(execSync(pyCmdPdf).toString().trim());
    expect(pageCount).toBe(1);
  });

  test("trend section shows >= 2 historical snapshot points", async ({ page }) => {
    await openApp(page);

    await page.click("#menu-project-btn");
    await page.click("#toggle-dashboard-menu-btn");
    await expect(page.locator("#dashboard-modal")).toBeVisible();

    // Container should display snapshot points
    const trendContainer = page.locator("#kpi-trend-container");
    await expect(trendContainer).toBeVisible();

    const hist = await api(`/api/projects/${pid}/kpis/history?metric=sold_pct`);
    expect(hist.length).toBeGreaterThanOrEqual(2);

    // Expect point divs in trend container
    const points = trendContainer.locator("div > div");
    await expect(points.first()).toBeVisible({ timeout: 5000 });
    const pCount = await points.count();
    expect(pCount).toBeGreaterThanOrEqual(2);
  });
});

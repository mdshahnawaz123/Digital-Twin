/**
 * L3 Weekly Management Report (FAST suite).
 *
 * Verifies:
 * 1. Menu item #toggle-weekly-report-menu-btn injected into #menu-project-panel.
 * 2. Opening modal #weekly-report-modal displays summary and download buttons.
 * 3. 1-click downloads for PDF and Excel return valid files (proper MIME types, magic bytes, non-empty).
 * 4. Closing modal works as expected.
 */
import { test, expect } from "@playwright/test";
import fs from "node:fs";
import { BASE } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

let pid = 0;

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

test.describe("L3 Weekly Management Report (FAST)", () => {
  test.setTimeout(120_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "L3 Weekly Report Project" }),
    })).id;

    if (files.A && fs.existsSync(files.A)) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files.A)]), "L3-BLD-A.ifc");
      form.append("project_id", String(pid));
      const upRes = await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form });
      expect(upRes.status).toBe(202);
      await expect.poll(
        async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length,
        { timeout: 90_000 }
      ).toBe(1);
      await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
    }
  });

  test("menu -> 1-click modal -> PDF and Excel downloads succeed", async ({ page }) => {
    await page.setViewportSize({ width: 1400, height: 850 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });

    // Wait for viewer or app initialization
    await page.waitForFunction(
      () => (window as any).__mt && typeof (window as any).__mt.loadedModelCount === "number",
      null,
      { timeout: 60_000 }
    );

    // Open Project menu and click Weekly Report button
    await openMenuFor(page, "#toggle-weekly-report-menu-btn");
    await page.click("#toggle-weekly-report-menu-btn");

    // Modal should be visible
    const modal = page.locator("#weekly-report-modal");
    await expect(modal).toBeVisible();

    // Verify PDF link
    const pdfBtn = page.locator("#weekly-report-pdf-btn");
    await expect(pdfBtn).toBeVisible();
    const pdfHref = await pdfBtn.getAttribute("href");
    expect(pdfHref).toBe(`/api/projects/${pid}/weekly-report.pdf`);

    // Verify Excel link
    const xlsxBtn = page.locator("#weekly-report-xlsx-btn");
    await expect(xlsxBtn).toBeVisible();
    const xlsxHref = await xlsxBtn.getAttribute("href");
    expect(xlsxHref).toBe(`/api/projects/${pid}/weekly-report.xlsx`);

    // Download PDF directly and verify format
    const pdfRes = await page.request.get(`${BASE}${pdfHref}`);
    expect(pdfRes.status()).toBe(200);
    expect(pdfRes.headers()["content-type"]).toContain("application/pdf");
    const pdfBuf = await pdfRes.body();
    expect(pdfBuf.length).toBeGreaterThan(1000);
    expect(pdfBuf.subarray(0, 4).toString()).toBe("%PDF");

    // Download Excel directly and verify format
    const xlsxRes = await page.request.get(`${BASE}${xlsxHref}`);
    expect(xlsxRes.status()).toBe(200);
    expect(xlsxRes.headers()["content-type"]).toContain("openxmlformats");
    const xlsxBuf = await xlsxRes.body();
    expect(xlsxBuf.length).toBeGreaterThan(1000);
    expect(xlsxBuf.subarray(0, 4).toString()).toBe("PK\x03\x04");

    // Close modal
    await page.click("#close-weekly-report-btn");
    await expect(modal).not.toBeVisible();
  });
});

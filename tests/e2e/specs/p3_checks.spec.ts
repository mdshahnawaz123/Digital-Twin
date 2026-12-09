import { test, expect } from "@playwright/test";
import { BASE, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT } from "../helpers/env";
import { clickToolbar, openMenuFor } from "../helpers/ui";

test.describe("Phase 3 BIM Data Quality Checks", () => {
  test.setTimeout(120000);

  // The fixture project (global-setup.fast.ts) includes fixture_unassigned.ifc, which has an element outside any
  // storey, so no direct database edits are needed (previously this test modified the owner's real database).

  test.beforeEach(async ({ page }) => {
    await page.goto(`${BASE}/?test=1&project=${FIXTURE_PROJECT_ID}`, { waitUntil: "domcontentloaded" });
    // Wait until all models are loaded and ready
    await page.waitForFunction((n) => {
      const mt = (window as any).__mt;
      const pill = document.querySelector("#status-pill");
      return (mt && mt.loadedModelCount >= n) || (pill && pill.textContent?.includes("All masterplan models ready"));
    }, FIXTURE_MODEL_COUNT, { timeout: 60000 });
  });

  test("1. Model Checks modal opens, executes rules, and renders severity badges", async ({ page }) => {
    const checksBtn = page.locator("#toggle-checks-btn");
    await openMenuFor(page, "#toggle-checks-btn");
    await expect(checksBtn).toBeVisible();
    await openMenuFor(page, "#toggle-checks-btn");
    await checksBtn.click();

    const modal = page.locator("#checks-modal");
    await expect(modal).toBeVisible();

    const runBtn = page.locator("#run-checks-btn");
    await expect(runBtn).toBeVisible();
    await runBtn.click();

    // Wait for run to complete and total badge to show count
    const totalBadge = page.locator("#checks-total-badge");
    await expect(totalBadge).not.toHaveText("0", { timeout: 15000 });

    const totalCountText = await totalBadge.textContent();
    const count = parseInt(totalCountText || "0", 10);
    expect(count).toBeGreaterThan(0);

    // Verify table has rows
    const tableBody = page.locator("#checks-table-body");
    const firstRow = tableBody.locator("tr").first();
    await expect(firstRow).toBeVisible();
    await expect(firstRow.locator(".badge")).toBeVisible();
  });

  test("2. Severity filters update visible rows", async ({ page }) => {
    const checksBtn = page.locator("#toggle-checks-btn");
    await openMenuFor(page, "#toggle-checks-btn");
    await checksBtn.click();

    const modal = page.locator("#checks-modal");
    await expect(modal).toBeVisible();

    // Filter by Errors
    const filterErrBtn = page.locator("#checks-filter-error");
    await filterErrBtn.click();
    await expect(filterErrBtn).toHaveClass(/app-btn-primary/);

    const tableBody = page.locator("#checks-table-body");
    const rows = tableBody.locator("tr");
    const rowCount = await rows.count();
    if (rowCount > 0 && !(await rows.first().textContent())?.includes("No issues")) {
      const firstBadge = rows.first().locator(".badge");
      await expect(firstBadge).toHaveText("ERROR");
    }

    // Reset to All
    const filterAllBtn = page.locator("#checks-filter-all");
    await filterAllBtn.click();
    await expect(filterAllBtn).toHaveClass(/app-btn-primary/);
  });

  test("3. Zoom to offending element and Excel export URL", async ({ page }) => {
    const checksBtn = page.locator("#toggle-checks-btn");
    await openMenuFor(page, "#toggle-checks-btn");
    await checksBtn.click();

    const modal = page.locator("#checks-modal");
    await expect(modal).toBeVisible();

    // Verify Excel export link
    const exportBtn = page.locator("#export-checks-excel-btn");
    await expect(exportBtn).toBeVisible();
    const href = await exportBtn.getAttribute("href");
    expect(href).toContain(`/api/projects/${FIXTURE_PROJECT_ID}/checks/export-excel`);

    // Click Zoom on first row with an action button
    const tableBody = page.locator("#checks-table-body");
    const zoomBtn = tableBody.locator('button[data-check-zoom]').first();
    if (await zoomBtn.isVisible()) {
      await zoomBtn.click();
      // Modal closes and status pill appears with Focused on
      await expect(modal).toBeHidden();
      const statusPill = page.locator("#status-pill");
      await expect(statusPill).toHaveText(/Focused on/, { timeout: 10000 });
    }
  });
});

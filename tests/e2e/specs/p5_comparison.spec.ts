import { test, expect } from "@playwright/test";
import { BASE, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT } from "../helpers/env";
import { clickToolbar, openMenuFor } from "../helpers/ui";

test.describe("Phase 5 Model Versions & Comparison", () => {
  test.setTimeout(120000);

  test.beforeEach(async ({ page }) => {
    await page.goto(`${BASE}/?test=1&project=${FIXTURE_PROJECT_ID}`, { waitUntil: "domcontentloaded" });
    // Wait until models are loaded
    await page.waitForFunction((n) => {
      const mt = (window as any).__mt;
      const pill = document.querySelector("#status-pill");
      return (mt && mt.loadedModelCount >= n);
    }, FIXTURE_MODEL_COUNT, { timeout: 60000 });
  });

  test("1. Compare modal opens and lists available models in dropdowns", async ({ page }) => {
    const compareBtn = page.locator("#toggle-compare-btn");
    await openMenuFor(page, "#toggle-compare-btn");
    await expect(compareBtn).toBeVisible();
    await openMenuFor(page, "#toggle-compare-btn");
    await compareBtn.click();

    const modal = page.locator("#compare-modal");
    await expect(modal).toBeVisible();

    const baseSelect = page.locator("#compare-base-select");
    const targetSelect = page.locator("#compare-target-select");
    await expect(baseSelect).toBeVisible();
    await expect(targetSelect).toBeVisible();

    // Verify dropdowns have options
    const baseOptions = await baseSelect.locator("option").count();
    expect(baseOptions).toBeGreaterThan(1);
  });

  test("2. Run comparison between two models and verify summary counts", async ({ page }) => {
    const compareBtn = page.locator("#toggle-compare-btn");
    await openMenuFor(page, "#toggle-compare-btn");
    await compareBtn.click();

    const baseSelect = page.locator("#compare-base-select");
    const targetSelect = page.locator("#compare-target-select");

    // Select first and second options
    const optValues = await baseSelect.locator("option").evaluateAll((options: HTMLOptionElement[]) =>
      options.map(o => o.value).filter(v => v !== "")
    );
    expect(optValues.length).toBeGreaterThanOrEqual(2);

    await baseSelect.selectOption(optValues[0]);
    await targetSelect.selectOption(optValues[1]);

    const runBtn = page.locator("#run-compare-btn");
    await runBtn.click();

    // Summary counters update
    const totalCount = page.locator("#compare-count-total");
    await expect(totalCount).not.toHaveText("0", { timeout: 15000 });

    const total = parseInt((await totalCount.textContent()) || "0", 10);
    expect(total).toBeGreaterThan(0);

    // Verify differences table has rows
    const tableBody = page.locator("#compare-table-body");
    const firstRow = tableBody.locator("tr").first();
    await expect(firstRow).toBeVisible();
  });

  test("3. Filter diff table by change type", async ({ page }) => {
    const compareBtn = page.locator("#toggle-compare-btn");
    await openMenuFor(page, "#toggle-compare-btn");
    await compareBtn.click();

    // Ensure comparison has run
    const baseSelect = page.locator("#compare-base-select");
    const targetSelect = page.locator("#compare-target-select");
    const optValues = await baseSelect.locator("option").evaluateAll((options: HTMLOptionElement[]) =>
      options.map(o => o.value).filter(v => v !== "")
    );
    await baseSelect.selectOption(optValues[0]);
    await targetSelect.selectOption(optValues[1]);

    const runBtn = page.locator("#run-compare-btn");
    await runBtn.click();

    const totalCount = page.locator("#compare-count-total");
    await expect(totalCount).not.toHaveText("0", { timeout: 15000 });

    // Click filter Unchanged
    const filterUnchanged = page.locator("#compare-filter-unchanged");
    await filterUnchanged.click();
    await expect(filterUnchanged).toHaveClass(/app-btn-primary/);

    // Click filter All
    const filterAll = page.locator("#compare-filter-all");
    await filterAll.click();
    await expect(filterAll).toHaveClass(/app-btn-primary/);
  });

  test("4. Color 3D by Changes closes modal and applies colors", async ({ page }) => {
    const compareBtn = page.locator("#toggle-compare-btn");
    await openMenuFor(page, "#toggle-compare-btn");
    await compareBtn.click();

    const baseSelect = page.locator("#compare-base-select");
    const targetSelect = page.locator("#compare-target-select");
    const optValues = await baseSelect.locator("option").evaluateAll((options: HTMLOptionElement[]) =>
      options.map(o => o.value).filter(v => v !== "")
    );
    await baseSelect.selectOption(optValues[0]);
    await targetSelect.selectOption(optValues[1]);

    await page.locator("#run-compare-btn").click();
    await expect(page.locator("#compare-count-total")).not.toHaveText("0", { timeout: 15000 });

    const colorBtn = page.locator("#apply-compare-colors-btn");
    await expect(colorBtn).toBeEnabled();
    await colorBtn.click();

    // Modal closes
    const modal = page.locator("#compare-modal");
    await expect(modal).toBeHidden();

    // Status pill verifies 3D coloring
    const pill = page.locator("#status-pill");
    await expect(pill).toBeVisible({ timeout: 5000 });
    await expect(pill).toContainText("colored by version changes");
  });

  test("5. Export comparison to Excel generates valid .xlsx file", async ({ page, request }) => {
    const compareBtn = page.locator("#toggle-compare-btn");
    await openMenuFor(page, "#toggle-compare-btn");
    await compareBtn.click();

    const baseSelect = page.locator("#compare-base-select");
    const targetSelect = page.locator("#compare-target-select");
    const optValues = await baseSelect.locator("option").evaluateAll((options: HTMLOptionElement[]) =>
      options.map(o => o.value).filter(v => v !== "")
    );
    await baseSelect.selectOption(optValues[0]);
    await targetSelect.selectOption(optValues[1]);

    await page.locator("#run-compare-btn").click();
    await expect(page.locator("#compare-count-total")).not.toHaveText("0", { timeout: 15000 });

    const exportBtn = page.locator("#export-compare-excel-btn");
    await expect(exportBtn).toBeVisible();
    const href = await exportBtn.getAttribute("href");
    expect(href).toContain("/api/models/compare/export-excel");

    const response = await request.get(`${BASE}${href}`);
    expect(response.status()).toBe(200);
    expect(response.headers()["content-type"]).toContain("spreadsheetml");
    const buf = await response.body();
    expect(buf.length).toBeGreaterThan(1000);
  });
});

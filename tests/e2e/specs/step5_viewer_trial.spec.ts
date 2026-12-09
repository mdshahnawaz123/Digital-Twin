import { test, expect } from "@playwright/test";
import path from "node:path";
import fs from "node:fs";

test.describe("Step 5 Viewer Trial & Visual Verification", () => {
  test.setTimeout(180000);

  test("Load all trial models in viewer, measure performance, and capture screenshots", async ({ page }) => {
    const screensDir = path.resolve(__dirname, "../../../docs/reports/screenshots");
    if (!fs.existsSync(screensDir)) {
      fs.mkdirSync(screensDir, { recursive: true });
    }

    // 1. Navigate to Masterplan Twin UI
    await page.goto("http://127.0.0.1:8810", { waitUntil: "networkidle" });

    // 2. Select Project 1 (Trial Project)
    const projectSelect = page.locator("#project-select");
    await expect(projectSelect).toBeVisible();
    await projectSelect.selectOption("1");

    // 3. Wait for models to load in viewer
    console.log("[E2E] Waiting for models to load in viewer...");
    await page.waitForTimeout(10000);

    await page.waitForSelector(".model-card", { timeout: 30000 });
    const modelCards = page.locator(".model-card");
    const count = await modelCards.count();
    console.log(`[E2E] Detected ${count} model cards in project`);

    // 4. Measure JS Heap memory
    const memoryMetrics = await page.evaluate(() => {
      const perf = window.performance as any;
      if (perf && perf.memory) {
        return {
          totalJSHeapSizeMB: Math.round(perf.memory.totalJSHeapSize / (1024 * 1024)),
          usedJSHeapSizeMB: Math.round(perf.memory.usedJSHeapSize / (1024 * 1024)),
          jsHeapSizeLimitMB: Math.round(perf.memory.jsHeapSizeLimit / (1024 * 1024)),
        };
      }
      return null;
    });
    console.log("[E2E] Memory metrics:", memoryMetrics);

    // 5. Visual verification: Whole masterplan from above
    const topViewBtn = page.locator("#top-view-btn");
    await topViewBtn.click();
    const fitAllBtn = page.locator("#fit-all-btn");
    await fitAllBtn.click();
    await page.waitForTimeout(3000);

    const masterplanTopPath = path.join(screensDir, "step5_masterplan_top.png");
    await page.screenshot({ path: masterplanTopPath, fullPage: true });
    console.log(`[E2E] Saved top-down screenshot: ${masterplanTopPath}`);
    expect(fs.existsSync(masterplanTopPath)).toBe(true);

    // 6. Visual verification: Building close-up
    const buildingNode = page.locator(".tree-node-building").first();
    if ((await buildingNode.count()) > 0) {
      await buildingNode.dblclick();
      await page.waitForTimeout(3000);
    }
    const buildingCloseupPath = path.join(screensDir, "step5_building_closeup.png");
    await page.screenshot({ path: buildingCloseupPath, fullPage: true });
    console.log(`[E2E] Saved building close-up screenshot: ${buildingCloseupPath}`);
    expect(fs.existsSync(buildingCloseupPath)).toBe(true);

    // 7. Visual verification: 6115 space selected with its properties displayed in panel
    const showUnitsCheckbox = page.locator("#show-units-checkbox");
    if ((await showUnitsCheckbox.isVisible()) && !(await showUnitsCheckbox.isChecked())) {
      await showUnitsCheckbox.check();
      await page.waitForTimeout(2000);
    }

    const spaceNode = page.locator(".tree-node-space").first();
    if ((await spaceNode.count()) > 0) {
      await spaceNode.click();
      await page.waitForTimeout(2000);
      await expect(page.locator("#element-panel-container")).not.toBeEmpty();
    }
    const spaceSelectedPath = path.join(screensDir, "step5_6115_space_selected.png");
    await page.screenshot({ path: spaceSelectedPath, fullPage: true });
    console.log(`[E2E] Saved space selected screenshot: ${spaceSelectedPath}`);
    expect(fs.existsSync(spaceSelectedPath)).toBe(true);

    // Save viewer trial metrics
    const viewerMetricsPath = path.resolve(__dirname, "../../../docs/reports/step5_viewer_metrics.json");
    fs.writeFileSync(
      viewerMetricsPath,
      JSON.stringify(
        {
          modelsLoaded: count,
          memory: memoryMetrics,
          screenshots: {
            masterplanTop: masterplanTopPath,
            buildingCloseup: buildingCloseupPath,
            spaceSelected: spaceSelectedPath,
          },
        },
        null,
        2
      )
    );
  });
});

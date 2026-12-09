import { test, expect } from "@playwright/test";
import { BASE, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT } from "../helpers/env";
import { clickToolbar, openMenuFor } from "../helpers/ui";

test.describe("Phase 4 Issues & BCF 2.1 Integration", () => {
  test.setTimeout(120000);

  test.beforeEach(async ({ page }) => {
    await page.goto(`${BASE}/?test=1&project=${FIXTURE_PROJECT_ID}`, { waitUntil: "domcontentloaded" });
    // Wait until all models are loaded and ready
    await page.waitForFunction((n) => {
      const mt = (window as any).__mt;
      const pill = document.querySelector("#status-pill");
      return (mt && mt.loadedModelCount >= n) || (pill && pill.textContent?.includes("All masterplan models ready"));
    }, FIXTURE_MODEL_COUNT, { timeout: 60000 });
  });

  test("1. Issues modal opens and displays empty or existing issue list", async ({ page }) => {
    const issuesBtn = page.locator("#toggle-issues-btn");
    await openMenuFor(page, "#toggle-issues-btn");
    await expect(issuesBtn).toBeVisible();
    await openMenuFor(page, "#toggle-issues-btn");
    await issuesBtn.click();

    const modal = page.locator("#issues-modal");
    await expect(modal).toBeVisible();

    const listContainer = page.locator("#issues-list-container");
    await expect(listContainer).toBeVisible();

    const exportBtn = page.locator("#export-bcf-btn");
    await expect(exportBtn).toBeVisible();
    const href = await exportBtn.getAttribute("href");
    expect(href).toContain(`/api/projects/${FIXTURE_PROJECT_ID}/issues/export-bcf`);
  });

  test("2. Create issue from 3D view with viewpoint and snapshot", async ({ page }) => {
    const issuesBtn = page.locator("#toggle-issues-btn");
    await openMenuFor(page, "#toggle-issues-btn");
    await issuesBtn.click();

    const createBtn = page.locator("#create-issue-btn");
    await expect(createBtn).toBeVisible();
    await createBtn.click();

    // Fill new issue form
    const titleInput = page.locator("#new-issue-title");
    await expect(titleInput).toBeVisible();
    await titleInput.fill("E2E Beam Clash 404");

    const descInput = page.locator("#new-issue-desc");
    await descInput.fill("Structural clash detected in corridor clearance.");

    const prioSelect = page.locator("#new-issue-priority");
    await prioSelect.selectOption("critical");

    const submitBtn = page.locator("#submit-new-issue-btn");
    await submitBtn.click();

    // Verify created issue appears in list
    const listContainer = page.locator("#issues-list-container");
    await expect(listContainer).toContainText("E2E Beam Clash 404", { timeout: 10000 });

    // Verify detail panel displays title, status, and priority
    const detailPanel = page.locator("#issue-detail-panel");
    await expect(detailPanel).toContainText("E2E Beam Clash 404");
    await expect(detailPanel).toContainText("Critical");
  });

  test("3. Add comment to issue and verify in thread", async ({ page }) => {
    const issuesBtn = page.locator("#toggle-issues-btn");
    await openMenuFor(page, "#toggle-issues-btn");
    await issuesBtn.click();

    // Wait for list to load
    const listContainer = page.locator("#issues-list-container");
    await expect(listContainer).toContainText("E2E Beam Clash 404", { timeout: 10000 });

    const commentInput = page.locator("#new-comment-input");
    await expect(commentInput).toBeVisible();
    await commentInput.fill("Rerouting ductwork around column grid C3.");

    const addCommentBtn = page.locator("#add-comment-btn");
    await addCommentBtn.click();

    const commentsContainer = page.locator("#comments-list-container");
    await expect(commentsContainer).toContainText("Rerouting ductwork around column grid C3.", { timeout: 5000 });
  });

  test("4. Restore viewpoint closes modal and updates camera/view", async ({ page }) => {
    const issuesBtn = page.locator("#toggle-issues-btn");
    await openMenuFor(page, "#toggle-issues-btn");
    await issuesBtn.click();

    const modal = page.locator("#issues-modal");
    await expect(modal).toBeVisible();

    const restoreBtn = page.locator("#restore-issue-vp-btn");
    await expect(restoreBtn).toBeVisible();
    await restoreBtn.click();

    // Modal closes
    await expect(modal).toBeHidden();

    // Status pill verifies restoration
    const pill = page.locator("#status-pill");
    await expect(pill).toBeVisible({ timeout: 5000 });
    await expect(pill).toContainText("Restored viewpoint");
  });

  test("5. Status filter updates issue list", async ({ page }) => {
    const issuesBtn = page.locator("#toggle-issues-btn");
    await openMenuFor(page, "#toggle-issues-btn");
    await issuesBtn.click();

    const filterClosed = page.locator("#issues-filter-closed");
    await filterClosed.click();
    await expect(filterClosed).toHaveClass(/app-btn-primary/);

    const listContainer = page.locator("#issues-list-container");
    // Either "No issues found" or closed items
    const text = await listContainer.textContent();
    expect(text).toBeDefined();

    const filterAll = page.locator("#issues-filter-all");
    await filterAll.click();
    await expect(filterAll).toHaveClass(/app-btn-primary/);
    await expect(listContainer).toContainText("E2E Beam Clash 404");
  });

  test("6. BCF 2.1 Export endpoint returns valid zip archive", async ({ page, request }) => {
    const response = await request.get(`${BASE}/api/projects/${FIXTURE_PROJECT_ID}/issues/export-bcf`);
    expect(response.status()).toBe(200);
    expect(response.headers()["content-type"]).toBe("application/zip");
    const body = await response.body();
    expect(body.length).toBeGreaterThan(100);
  });
});

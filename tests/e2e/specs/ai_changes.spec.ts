/**
 * T-015: Playwright E2E for Admin API Keys (edit scope) & Coordinate AI Changes (undo).
 */
import { test, expect } from "@playwright/test";
import { BASE } from "../helpers/env";

let pid = 0;

test.describe("AI Edit Keys & AI Changes Undo (FAST)", () => {
  test.beforeAll(async () => {
    const r = await fetch(`${BASE}/api/projects`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "AI Edit & Undo Test Project" }),
    });
    const data = await r.json();
    pid = data.id;
  });

  test("Admin creates an edit key (shown once); AI changes list shows a change and Undo works", async ({ page }) => {
    await page.setViewportSize({ width: 1400, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });

    // 1. Open Project Menu -> Admin -> API keys
    const menuBtn = page.locator("#menu-project-btn");
    await expect(menuBtn).toBeVisible({ timeout: 15000 });
    await menuBtn.click();

    const apiKeysBtn = page.locator("#toggle-api-keys-btn");
    await expect(apiKeysBtn).toBeVisible();
    await apiKeysBtn.click();

    // 2. Verify API Keys modal is visible
    const apiKeysModal = page.locator("#api-keys-modal");
    await expect(apiKeysModal).toBeVisible();
    await expect(apiKeysModal).toContainText("API Keys & AI Connectors");

    // 3. Switch scope to "project:edit"
    const scopeSelect = page.locator("#key-scope-select");
    await scopeSelect.selectOption("project:edit");

    // Verify warning line and project binding appear
    const editOptions = page.locator("#key-edit-options");
    await expect(editOptions).toBeVisible();
    await expect(editOptions).toContainText("Warning: Edit keys allow external AI clients to directly modify");
    await expect(page.locator("#key-project-display")).toHaveText(String(pid));

    // Fill label and generate key
    await page.fill("#key-label-input", "Playwright Claude Bot");
    await page.fill("#key-days-input", "30");
    await page.click("#key-generate-btn");

    // Verify token is displayed in single-view copy box
    const keyBox = page.locator("#new-key-display-box");
    await expect(keyBox).toBeVisible();
    await expect(keyBox).toContainText("Key Generated Successfully");
    await expect(keyBox).toContainText("stored only as a hash");

    const tokenInput = page.locator("#new-token-val");
    const token = await tokenInput.inputValue();
    expect(token).toBeTruthy();
    expect(token.length).toBeGreaterThanOrEqual(32);

    // Close API Keys modal
    await page.click("#close-api-keys-btn");
    await expect(apiKeysModal).toBeHidden();

    // 4. Use the generated edit token to perform an AI action (create an issue)
    const issueResp = await fetch(`${BASE}/api/projects/${pid}/issues`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        title: "AI Detected Clash in Structural Column",
        description: "Column C2 conflicts with MEP ducting",
        priority: "high",
      }),
    });
    expect(issueResp.status).toBe(201);
    const createdIssue = await issueResp.json();
    expect(createdIssue.change_id).toBeDefined();

    // 5. Open Project Menu -> Coordinate -> AI changes
    await menuBtn.click();
    const aiChangesBtn = page.locator("#toggle-ai-changes-btn");
    await expect(aiChangesBtn).toBeVisible();
    await aiChangesBtn.click();

    // 6. Verify AI Changes modal displays the recorded change
    const changesModal = page.locator("#ai-changes-modal");
    await expect(changesModal).toBeVisible();
    await expect(changesModal).toContainText("AI Changes & History");

    const changeRow = page.locator(`tr[data-change-id="${createdIssue.change_id}"]`);
    await expect(changeRow).toBeVisible();
    await expect(changeRow).toContainText("issue_created");
    await expect(changeRow).toContainText("AI Detected Clash in Structural Column");
    await expect(changeRow).toContainText("Active");

    // 7. Click Undo on the change
    const undoBtn = changeRow.locator(".undo-change-btn");
    await expect(undoBtn).toBeVisible();
    await undoBtn.click();

    // 8. Verify the row reflects "Undone"
    await expect(changeRow).toContainText("Undone");
    await expect(changeRow.locator(".undo-change-btn")).toHaveCount(0);

    // Verify the issue is now closed on backend
    const checkIssueResp = await fetch(`${BASE}/api/issues/${createdIssue.id}`);
    const checkIssue = await checkIssueResp.json();
    expect(checkIssue.status).toBe("closed");
  });
});

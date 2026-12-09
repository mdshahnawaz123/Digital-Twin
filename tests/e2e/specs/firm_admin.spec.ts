/**
 * Platform firm settings (FAST suite, sign-in off as in the isolated test server).
 * Project ▾ → 🏢 Firm settings: switch the firm's AI off with a budget, switch one project's AI off, and see both
 * changes in the audit trail (filter + CSV download).
 */
import { test, expect } from "@playwright/test";
import { BASE } from "../helpers/env";

let pid = 0;

test.describe("Platform firm settings (FAST)", () => {
  test.beforeAll(async () => {
    const r = await fetch(`${BASE}/api/projects`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Firm settings project" }) });
    pid = (await r.json()).id;
  });

  test.afterAll(async () => {
    // leave the shared test server's firm as it was for the other specs
    await fetch(`${BASE}/api/firm/ai`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ai_enabled: null, ai_monthly_token_budget: null }) });
  });

  test("AI switch and budget, project switch, audit trail with filter and CSV", async ({ page }) => {
    await page.setViewportSize({ width: 1400, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mtFirm !== undefined, null, { timeout: 60_000 });
    await page.click("#menu-project-btn");
    await page.click("#toggle-firm-menu-btn");
    await expect(page.locator("#firm-modal")).toBeVisible();
    await expect.poll(() => page.evaluate(() => (window as any).__mtFirm.loaded)).toBe(true);

    await page.selectOption("#firm-ai-enabled", "off");
    await page.fill("#firm-ai-budget", "50000");
    await page.click("#firm-ai-save");
    await expect(page.locator("#firm-status")).toHaveText("Saved.");
    await expect(page.locator("#firm-ai-effective")).toContainText("off");
    const ai = await (await fetch(`${BASE}/api/firm/ai`)).json();
    expect(ai.ai_enabled).toBe(false);
    expect(ai.ai_monthly_token_budget).toBe(50000);
    await expect(page.locator("#firm-project-ai-state")).toContainText("switched off for your firm");

    await page.selectOption("#firm-project-ai", "off");
    await expect(page.locator("#firm-status")).toHaveText("Saved.");
    expect((await (await fetch(`${BASE}/api/projects/${pid}/ai`)).json()).ai_enabled).toBe(false);

    const rows = page.locator("#firm-audit tbody tr");
    await expect(rows.first()).toContainText("PATCH /api/projects/{project_id}/ai");
    await expect(page.locator("#firm-audit")).toContainText("PATCH /api/firm/ai");
    await page.fill("#firm-audit-filter", "/api/firm/ai");
    await expect.poll(async () => (await page.locator("#firm-audit tbody tr").allTextContents()).every((t) => t.includes("/api/firm/ai"))).toBe(true);
    const [dl] = await Promise.all([page.waitForEvent("download"), page.click("#firm-audit-csv")]);
    expect(dl.suggestedFilename()).toBe("audit_log.csv");
    const csv = await (await dl.createReadStream()).toArray().then((c) => Buffer.concat(c).toString("utf-8"));
    expect(csv.split("\n")[0].trim()).toBe("id,at,username,method,action,project_id,object_ids,status");
    expect(csv).toContain("/api/firm/ai");
  });
});

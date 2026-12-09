import { test, expect } from "@playwright/test";
import { BASE, FIXTURE_PROJECT_ID } from "../helpers/env";
import path from "node:path";
import fs from "node:fs";

test.describe("1-Click AI & Agent Connector Live UI Test", () => {
  test.setTimeout(60000);

  test("Opens 1-Click AI Connect modal, verifies Claude MCP, Local Qwen, and custom Opus selection", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${FIXTURE_PROJECT_ID}`, { waitUntil: "domcontentloaded" });

    // 1. Verify 1-Click AI Connect button exists and is clickable
    const aiBtn = page.locator("#ai-connect-btn");
    await expect(aiBtn).toBeVisible({ timeout: 10000 });
    await expect(aiBtn).toContainText("Connect AI");

    // 2. Click 1-Click AI Connect button
    await aiBtn.click();

    // 3. Verify Modal opens with all 3 automated sections
    const modal = page.locator("#ai-connect-modal");
    await expect(modal).toBeVisible();
    await expect(modal).toContainText("1-Click AI & Agent Connector");

    // Section 1: Claude Desktop (MCP)
    await expect(modal).toContainText("Claude AI Desktop (MCP Agent)");
    const claude1ClickBtn = page.locator("#claude-1click-btn");
    await expect(claude1ClickBtn).toBeVisible();
    await expect(claude1ClickBtn).toContainText("1-Click Setup Claude Desktop");

    // Section 2: Local AI (Qwen / Ollama)
    await expect(modal).toContainText("Local AI (Qwen 2.5 / DeepSeek");
    const local1ClickBtn = page.locator("#local-1click-btn");
    await expect(local1ClickBtn).toBeVisible();
    await expect(local1ClickBtn).toContainText("1-Click Connect Local Qwen");

    // Section 3: Cloud AI & Custom Model selection
    const cloudDetails = modal.locator("details");
    await cloudDetails.click();

    const provSelect = page.locator("#cloud-provider-select");
    await expect(provSelect).toBeVisible();

    const modelSelect = page.locator("#cloud-model-preset");
    await expect(modelSelect).toBeVisible();

    // Select Claude 3 Opus
    await modelSelect.selectOption("claude-3-opus-20240229");
    await expect(modelSelect).toHaveValue("claude-3-opus-20240229");

    // Select Custom Model ID
    await modelSelect.selectOption("custom");
    const customInput = page.locator("#cloud-custom-model-input");
    await expect(customInput).toBeVisible();
    await customInput.fill("claude-3-opus-enterprise-custom");
    await expect(customInput).toHaveValue("claude-3-opus-enterprise-custom");

    // Capture screenshot evidence
    const shotPath = path.resolve(__dirname, "../../../docs/reports/screenshots/ai_connect_live_modal.png");
    fs.mkdirSync(path.dirname(shotPath), { recursive: true });
    await page.screenshot({ path: shotPath });
    console.log(`[LIVE TEST] Captured AI Connect UI screenshot: ${shotPath}`);

    // Test closing modal
    const closeBtn = page.locator("#ai-modal-close");
    await closeBtn.click();
    await expect(modal).toBeHidden();
  });
});

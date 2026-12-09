import { test, expect } from "@playwright/test";
import { spawn, type ChildProcess, execSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";
import { freePort, resolvePython, screensDir as evidenceDir } from "../helpers/env";
import { clickToolbar, openMenuFor } from "../helpers/ui";

// Each spec file runs its own backend on a free port (never the owner's app on 8810).
let OWN_PORT = 0;
let BASE = "";

const repoRoot = path.resolve(__dirname, "../../..");
const backendDir = path.resolve(repoRoot, "backend");
const pythonExe = resolvePython();
const screensDir = evidenceDir("step4_screens");
const salesCsvFixture = path.resolve(repoRoot, "tests/fixtures/sales_A.csv");

let serverProc: ChildProcess | null = null;
let tmpDataDir: string = "";
let tmpSamplesDir: string = "";
let sampleFiles: {
  [key: string]: {
    path: string;
    name: string;
    unit101Guid: string;
    unit201Guid?: string;
    unit301Guid?: string;
  };
} = {};

test.beforeAll(async () => {
  OWN_PORT = await freePort();
  BASE = `http://127.0.0.1:${OWN_PORT}`;
  if (!fs.existsSync(screensDir)) {
    fs.mkdirSync(screensDir, { recursive: true });
  }

  tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_data_step4_"));
  tmpSamplesDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_samples_step4_"));

  // Generate source sample IFCs
  const scriptPath = path.join(tmpSamplesDir, "gen_samples.py");
  const scriptContent = `
import sys
sys.path.insert(0, r'''${backendDir}''')
import json
from pathlib import Path
from app.sample_generator import generate_all_samples

res = generate_all_samples(Path(r'''${tmpSamplesDir}'''))
output = {}
for k, m in res.items():
    elements = m.get("elements", [])
    spaces = [e for e in elements if e.get("ifc_type") == "IfcSpace"]
    u101 = next((e for e in spaces if e.get("name") == "Unit 101"), spaces[0] if spaces else None)
    u201 = next((e for e in spaces if e.get("name") == "Unit 201"), None)
    u301 = next((e for e in spaces if e.get("name") == "Unit 301"), None)
    output[k] = {
        "path": str(m["filepath"]),
        "name": Path(m["filepath"]).name,
        "unit101Guid": u101["global_id"] if u101 else "",
        "unit201Guid": u201["global_id"] if u201 else "",
        "unit301Guid": u301["global_id"] if u301 else "",
    }
print("JSON_START" + json.dumps(output) + "JSON_END")
`;
  fs.writeFileSync(scriptPath, scriptContent.trim(), "utf-8");

  const pyOutput = execSync(`"${pythonExe}" "${scriptPath}"`, {
    cwd: backendDir,
    encoding: "utf-8",
  });

  const jsonStr = pyOutput.split("JSON_START")[1].split("JSON_END")[0];
  sampleFiles = JSON.parse(jsonStr);

  // Spawn backend server
  serverProc = spawn(pythonExe, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(OWN_PORT)], {
    cwd: backendDir,
    env: { ...process.env, MT_DATA_DIR: tmpDataDir },
    stdio: "pipe",
  });

  // Poll /health
  let isUp = false;
  for (let attempt = 0; attempt < 60; attempt++) {
    try {
      await new Promise<void>((resolve, reject) => {
        const req = http.get(`${BASE}/health`, (res) => {
          if (res.statusCode === 200) {
            isUp = true;
            resolve();
          } else {
            reject(new Error(`Status ${res.statusCode}`));
          }
        });
        req.on("error", reject);
      });
      if (isUp) break;
    } catch (_) {
      await new Promise((r) => setTimeout(r, 500));
    }
  }

  expect(isUp).toBe(true);
});

test.afterAll(async () => {
  if (serverProc) {
    serverProc.kill("SIGTERM");
    serverProc = null;
  }
  try {
    fs.rmSync(tmpDataDir, { recursive: true, force: true });
    fs.rmSync(tmpSamplesDir, { recursive: true, force: true });
  } catch (_) {}
});

test("STEP 4: Ask AI panel with chips, 3D highlight, and filter builder pre-fill", async ({ page }) => {
  test.setTimeout(120000);

  // Intercept LLM status to simulate configured Anthropic provider
  await page.route("**/api/llm/status", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        provider: "anthropic",
        model: "claude-sonnet-5-5",
        configured: true,
        today_requests: 12,
        daily_limit: 300,
      }),
    });
  });

  await page.goto(`${BASE}`, { waitUntil: "networkidle" });
  await page.waitForSelector("#viewer-container canvas", { timeout: 15000 });

  // 1. Upload Building A and Building B
  const fileInput = page.locator("#ifc-file-input");
  await fileInput.setInputFiles([sampleFiles["A"].path, sampleFiles["B"].path]);

  // Wait until READY badges appear for both models
  await expect(page.locator(".badge-ready").first()).toBeVisible({ timeout: 45000 });
  await expect(page.locator(".badge-ready").nth(1)).toBeVisible({ timeout: 45000 });

  // 2. Import Live Data (sales_A.csv)
  await clickToolbar(page, "#import-live-btn");
  await expect(page.locator("#import-live-modal")).toBeVisible();
  await page.locator("#live-file-input").setInputFiles(salesCsvFixture);
  await page.locator("#live-key-col-input").fill("Unit");
  await page.locator("#live-key-type-select").selectOption("Space name");
  await page.locator("#submit-import-btn").click();
  await expect(page.locator("#import-result-msg")).toBeVisible({ timeout: 10000 });
  await page.locator("#close-import-btn").click();

  // 3. Verify AI Status Badge shows provider / model
  const aiBadge = page.locator("#ai-status-badge");
  await expect(aiBadge).toBeVisible();
  await expect(aiBadge).toHaveText(/claude-sonnet-5-5/);

  // 4. Intercept POST /api/projects/*/ask to simulate valid translated query
  const unit101Gid = sampleFiles["A"].unit101Guid;
  const unit301Gid = sampleFiles["A"].unit301Guid || unit101Gid;

  await page.route("**/api/projects/*/ask", async (route) => {
    const postData = JSON.parse(route.request().postData() || "{}");
    const q = (postData.question || "").toLowerCase();

    if (q.includes("sold") && q.includes("2-bedroom")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          answer: "Found 2 matching elements matching: Type: IfcSpace | MP_Unit.Bedrooms = 2 AND Live.Status = Sold.",
          interpreted_query: {
            match: "all",
            ifc_class: "IfcSpace",
            conditions: [
              { pset: "MP_Unit", name: "Bedrooms", op: "=", value: 2 },
              { pset: "Live", name: "Status", op: "=", value: "Sold" },
            ],
            aggregate: null,
          },
          human_readable_filter: "Type: IfcSpace | MP_Unit.Bedrooms = 2 AND Live.Status = Sold",
          count: 2,
          items: [
            { model_id: 1, global_id: unit101Gid, name: "Unit 101", ifc_class: "IfcSpace" },
            { model_id: 1, global_id: unit301Gid, name: "Unit 301", ifc_class: "IfcSpace" },
          ],
          aggregate_value: null,
          latency_ms: 245.8,
          provider: "anthropic",
          model: "claude-sonnet-5-5",
        }),
      });
      return;
    }

    // Default fallback
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        answer: "I couldn't map that question to the model data.",
        interpreted_query: null,
        human_readable_filter: null,
        count: 0,
        items: [],
        aggregate_value: null,
        latency_ms: 150.0,
        provider: "anthropic",
        model: "claude-sonnet-5-5",
      }),
    });
  });

  // 5. Open Ask AI Modal
  await page.locator("#toggle-ask-btn").click();
  const askModal = page.locator("#ask-modal");
  await expect(askModal).toBeVisible();

  // 6. Ask: "show sold 2-bedroom units" via suggestion chip or input
  await page.locator('#ask-input').fill("show sold 2-bedroom units");
  await page.locator('#ask-send-btn').click();

  // 7. Verify Assistant Response
  const assistantBubble = page.locator(".ask-bubble-assistant").last();
  await expect(assistantBubble).toBeVisible({ timeout: 10000 });
  await expect(assistantBubble).toContainText("Found 2 matching elements");

  // 8. Verify Interpretation Chips
  const chips = assistantBubble.locator(".ask-chip");
  await expect(chips.first()).toBeVisible();
  const chipTexts = await chips.allTextContents();
  expect(chipTexts.some((t) => t.includes("IfcSpace"))).toBe(true);
  expect(chipTexts.some((t) => t.includes("MP_Unit.Bedrooms = 2"))).toBe(true);
  expect(chipTexts.some((t) => t.includes("Live.Status = Sold"))).toBe(true);

  // 9. Click "Highlight (2)" to trigger 3D highlighting
  const highlightBtn = assistantBubble.locator(".ask-action-highlight");
  await expect(highlightBtn).toBeVisible();
  await highlightBtn.click();

  // Wait a moment for highlight render and pill to show
  await page.waitForTimeout(1000);

  // Capture required screenshot: Ask panel answering "show sold 2-bedroom units" with chips and highlighted in 3D
  const screenShotPath = path.join(screensDir, "ask_panel_sold_2br.png");
  await page.screenshot({ path: screenShotPath, fullPage: true });
  expect(fs.existsSync(screenShotPath)).toBe(true);
  console.log(`[E2E Step 4] Screenshot captured: ${screenShotPath}`);

  // 10. Click "Edit in filter builder"
  const editFilterBtn = assistantBubble.locator(".ask-action-edit-filter");
  await expect(editFilterBtn).toBeVisible();
  await editFilterBtn.click();

  // Verify Ask modal closed and Filter modal opened
  await expect(askModal).toBeHidden();
  const filterModal = page.locator("#filter-modal");
  await expect(filterModal).toBeVisible();

  // Verify conditions are pre-filled
  const condRows = page.locator(".filter-condition-row");
  await expect(condRows.first()).toBeVisible();
  const condText = await condRows.allTextContents();
  expect(condText.some((t) => t.includes("Bedrooms") || t.includes("MP_Unit"))).toBe(true);
});

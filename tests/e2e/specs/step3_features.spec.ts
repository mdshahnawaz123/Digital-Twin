import { test, expect } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { execSync } from "node:child_process";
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
const screensDir = evidenceDir("step3_screens");
const salesCsvFixture = path.resolve(repoRoot, "tests/fixtures/sales_A.csv");

let serverProc: ChildProcess | null = null;
let tmpDataDir: string = "";
let tmpSamplesDir: string = "";
let sampleFiles: {
  [key: string]: {
    path: string;
    name: string;
    unit101Guid: string;
    unit301Guid?: string;
    wall1Guid: string;
    level1StoreyGuid: string;
    level1ExpressIds: number[];
    level2ExpressIds: number[];
    level3ExpressIds: number[];
    allExpressIds: number[];
  };
} = {};

test.beforeAll(async () => {
  OWN_PORT = await freePort();
  BASE = `http://127.0.0.1:${OWN_PORT}`;
  // Ensure screenshot output directory exists
  if (!fs.existsSync(screensDir)) {
    fs.mkdirSync(screensDir, { recursive: true });
  }

  // 1. Create temporary folders
  tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_data_step3_"));
  tmpSamplesDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_samples_step3_"));

  // 2. Generate source sample IFCs (A, B, C)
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
    walls = [e for e in elements if e.get("ifc_type") == "IfcWall"]

    unit101 = next((e for e in spaces if e.get("name") == "Unit 101"), spaces[0] if spaces else None)
    unit301 = next((e for e in spaces if e.get("name") == "Unit 301"), None)
    wall1 = next((e for e in walls if "South Wall" in e.get("name", "") and "Level 1" in e.get("name", "")), walls[0] if walls else None)

    lvl1_elems = [e["express_id"] for e in elements if e.get("storey") == "Level 1" and e.get("express_id") is not None]
    lvl2_elems = [e["express_id"] for e in elements if e.get("storey") == "Level 2" and e.get("express_id") is not None]
    lvl3_elems = [e["express_id"] for e in elements if e.get("storey") == "Level 3" and e.get("express_id") is not None]
    lvl1_storey_gid = next((e["storey_global_id"] for e in elements if e.get("storey") == "Level 1"), "")

    all_exp_ids = [e["express_id"] for e in elements if e.get("express_id") is not None]

    output[k] = {
        "path": str(m["filepath"]),
        "name": Path(m["filepath"]).name,
        "unit101Guid": unit101["global_id"] if unit101 else "",
        "unit301Guid": unit301["global_id"] if unit301 else "",
        "wall1Guid": wall1["global_id"] if wall1 else "",
        "level1StoreyGuid": lvl1_storey_gid,
        "level1ExpressIds": lvl1_elems,
        "level2ExpressIds": lvl2_elems,
        "level3ExpressIds": lvl3_elems,
        "allExpressIds": all_exp_ids,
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
  console.log("[E2E Step 3] Generated sample files:", sampleFiles);

  // 3. Spawn backend server with isolated MT_DATA_DIR
  serverProc = spawn(pythonExe, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(OWN_PORT)], {
    cwd: backendDir,
    env: { ...process.env, MT_DATA_DIR: tmpDataDir },
    stdio: "pipe",
  });

  serverProc.stdout?.on("data", (d) => {
    console.log("[E2E Server STDOUT]", d.toString().trim());
  });

  serverProc.stderr?.on("data", (d) => {
    console.log("[E2E Server STDERR]", d.toString().trim());
  });

  // 4. Poll /health until server responds HTTP 200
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
  console.log(`[E2E Step 3] Backend server running at ${BASE} with isolated MT_DATA_DIR`);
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

test("STEP 3: comprehensive features test (unplaced offset, live placement, highlight color, color-by, query filter, live import)", async ({
  page,
}) => {
  test.setTimeout(120000);

  // Fail e2e if ANY request goes to an external host
  page.on("request", (req) => {
    const url = new URL(req.url());
    if (url.protocol === "blob:" || url.protocol === "data:") return;
    if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
      throw new Error(`CRITICAL: External network request attempted to ${req.url()}`);
    }
  });

  page.on("console", (msg) => console.log("[BROWSER]", msg.type(), msg.text()));
  page.on("pageerror", (err) => console.log("[BROWSER ERROR]", err));

  // 1. Open app with ?test=1
  await page.goto(`${BASE}/?test=1`);
  await expect(page).toHaveTitle(/ArchiTwin Hub/);

  // Wait for initial app ready
  await expect(page.locator(".logo-title")).toBeVisible();
  await page.waitForFunction(() => !!window.__mt);
  await page.waitForFunction(() => {
    const sel = document.getElementById("project-select") as HTMLSelectElement;
    return !!sel && sel.value !== "" && sel.options.length > 0;
  });

  // 2. Upload samples A, B, and C
  const fileA = sampleFiles["A"].path;
  const fileB = sampleFiles["B"].path;
  const fileC = sampleFiles["C"].path;

  const fileInput = page.locator("#ifc-file-input");
  await fileInput.setInputFiles([fileA, fileB, fileC]);

  console.log("[E2E Step 3] Waiting for models to finish background processing and 3D load...");
  await page.waitForFunction(
    () => {
      return window.__mt && window.__mt.models.length === 3;
    },
    null,
    { timeout: 60000 }
  );

  const loadedModels = await page.evaluate(() => window.__mt?.models);
  expect(loadedModels).toBeDefined();
  expect(loadedModels?.length).toBe(3);

  const modelA = loadedModels?.find((m) => m.name.toLowerCase().includes("sample_building_a.ifc"));
  const modelB = loadedModels?.find((m) => m.name.toLowerCase().includes("sample_building_b.ifc"));
  const modelC = loadedModels?.find((m) => m.name.toLowerCase().includes("sample_building_c.ifc"));

  expect(modelA).toBeDefined();
  expect(modelB).toBeDefined();
  expect(modelC).toBeDefined();

  // --------------------------------------------------------------------------
  // A.2 Unplaced Model Bounding Box & Live Placement Form
  // --------------------------------------------------------------------------
  console.log("[E2E Step 3] Testing unplaced Model C positioning...");

  // Model C has georef_source === "none", so it must show the "UNPLACED" badge
  const unplacedBadge = page.locator(".badge-unplaced");
  await expect(unplacedBadge).toBeVisible();
  await expect(unplacedBadge).toHaveText("UNPLACED");

  // Model C must NOT overlap Model A: C's min.x must be >= A's max.x
  const boxA = modelA!.boundingBox;
  const boxC = modelC!.boundingBox;
  console.log(`[E2E Step 3] Box A max X: ${boxA.max.x.toFixed(2)}, Box C min X: ${boxC.min.x.toFixed(2)}`);
  expect(boxC.min.x).toBeGreaterThanOrEqual(boxA.max.x + 25); // At least 25m east of A (placed 30m east)

  // Save screenshot: c_placement_before.png
  const screenCBefore = path.resolve(screensDir, "c_placement_before.png");
  await page.screenshot({ path: screenCBefore });
  console.log("[E2E Step 3] Saved screenshot: c_placement_before.png");

  // Update C's placement live to (-60, 0, 0°) via placement form
  const cId = modelC!.id;
  await page.fill(`#place-x-${cId}`, "-60");
  await page.fill(`#place-y-${cId}`, "0");
  await page.fill(`#place-rot-${cId}`, "0");
  await page.click(`#set-placement-btn-${cId}`);

  // Badge must change to "MANUAL"
  const manualBadge = page.locator(`.georef-badge-container-${cId} .badge-manual`);
  await expect(manualBadge).toBeVisible({ timeout: 5000 });
  await expect(manualBadge).toHaveText("MANUAL");

  // Model C bounding box in 3D scene must update to X = -60
  // Poll until the live move is reflected (a fixed 500 ms sleep was flaky on slower machines)
  await expect
    .poll(async () => (await page.evaluate((id) => window.__mt?.getModelBoundingBox(id), cId))?.min.x ?? 0, { timeout: 10000 })
    .toBeLessThan(-50);
  const updatedBoxC = await page.evaluate((id) => window.__mt?.getModelBoundingBox(id), cId);
  console.log(`[E2E Step 3] Updated Box C center X: ${updatedBoxC?.center.x.toFixed(2)}`);
  expect(updatedBoxC?.min.x).toBeLessThan(-50);
  expect(updatedBoxC?.center.x).toBeGreaterThanOrEqual(-65);
  expect(updatedBoxC?.center.x).toBeLessThanOrEqual(-50);

  // Save screenshot: c_placement_after.png
  const screenCAfter = path.resolve(screensDir, "c_placement_after.png");
  await page.screenshot({ path: screenCAfter });
  console.log("[E2E Step 3] Saved screenshot: c_placement_after.png");

  // --------------------------------------------------------------------------
  // A.1 Selection Highlight Visible on Semi-Transparent Units (#ff3d71)
  // --------------------------------------------------------------------------
  console.log("[E2E Step 3] Testing selection highlight on semi-transparent unit...");

  // Isolate Level 1 of Model A so Unit 101 is directly under the raycast in top view
  const lvl1StoreyGuid = sampleFiles["A"].level1StoreyGuid;
  await page.evaluate(
    ({ modelId, storeyGuid }) => window.__mt?.isolateStorey(modelId, storeyGuid),
    { modelId: modelA!.id, storeyGuid: lvl1StoreyGuid }
  );
  await page.waitForTimeout(800);

  // Switch to Top View
  await clickToolbar(page, "#top-view-btn");
  await page.waitForTimeout(1000);

  const unit101Guid = sampleFiles["A"].unit101Guid;
  const screenPos = await page.evaluate((guid) => window.__mt?.getScreenPosition(guid), unit101Guid);
  expect(screenPos).toBeDefined();
  expect(screenPos?.inView).toBe(true);

  // Sample pixel color before selection
  const pixelBefore = await page.evaluate(
    (pos) => window.__mt?.getCanvasPixelColor(pos!.x, pos!.y),
    screenPos
  );
  console.log("[E2E Step 3] Pixel before selection:", pixelBefore);

  // Click unit 101
  await page.mouse.click(screenPos!.x, screenPos!.y);
  await page.waitForTimeout(500);

  // Check selection via hook
  const selection = await page.evaluate(() => window.__mt?.getSelection());
  expect(selection).toBeDefined();
  expect(selection?.globalId).toBe(unit101Guid);

  // Sample pixel color after selection
  const pixelAfter = await page.evaluate(
    (pos) => window.__mt?.getCanvasPixelColor(pos!.x, pos!.y),
    screenPos
  );
  console.log("[E2E Step 3] Pixel after selection:", pixelAfter);

  // Assert: afterColor differs from beforeColor
  expect(pixelAfter?.g).not.toBe(pixelBefore?.g); // white and the highlight pink both have red 255

  // Assert: afterColor is close to #ff3d71 (r: 255, g: 61, b: 113)
  // High red component (> 200), low green (< 100), moderate blue (> 70)
  expect(pixelAfter?.r).toBeGreaterThan(200);
  expect(pixelAfter?.g).toBeLessThan(100);
  expect(pixelAfter?.b).toBeGreaterThan(70);
  console.log("[E2E Step 3] Selection highlight color confirmed close to #ff3d71!");

  // Restore all storeys
  await page.click("#show-all-btn");
  await page.waitForTimeout(500);

  // Clear selection by clicking empty sky
  const canvasRect = await page.locator("#viewer-container canvas").boundingBox();
  const skyX = Math.round((canvasRect?.x || 320) + 30);
  const skyY = Math.round((canvasRect?.y || 52) + 30);
  await page.mouse.click(skyX, skyY);
  await page.waitForTimeout(500);

  // --------------------------------------------------------------------------
  // B. Colour by MP_Unit.UnitType in Top View
  // --------------------------------------------------------------------------
  console.log("[E2E Step 3] Testing Colour by MP_Unit.UnitType...");

  const colorBySelect = page.locator("#color-by-select");

  await openMenuFor(page, "#color-by-select");
  await expect(colorBySelect).toBeVisible();

  // Wait for properties to populate into #color-by-select
  await page.waitForFunction(() => {
    const sel = document.getElementById("color-by-select") as HTMLSelectElement;
    return sel && Array.from(sel.options).some((o) => o.value.includes("UnitType"));
  }, null, { timeout: 15000 });

  // Select MP_Unit > UnitType
  await openMenuFor(page, "#color-by-select");
  await colorBySelect.selectOption("MP_Unit|UnitType|text");
  await page.waitForTimeout(1000);

  // Assert legend overlay is visible
  const legendOverlay = page.locator("#legend-overlay");
  await expect(legendOverlay).toBeVisible();

  // Assert legend counts against API
  const pId = Number(await page.locator("#project-select").inputValue());
  const apiValuesRes = await page.request.get(
    `${BASE}/api/projects/${pId}/property-values?pset=MP_Unit&name=UnitType`
  );
  expect(apiValuesRes.ok()).toBe(true);
  const apiValues = await apiValuesRes.json();
  const apiCounts: Record<string, number> = {};
  for (const v of apiValues) {
    const s = String(v.value);
    apiCounts[s] = (apiCounts[s] || 0) + 1;
  }
  console.log("[E2E Step 3] API property values counts for UnitType:", apiCounts);

  const legend = await page.evaluate(() => window.__mt?.getLegend());
  console.log("[E2E Step 3] UI legend entries:", legend);
  expect(legend?.length).toBeGreaterThan(0);

  for (const item of legend || []) {
    expect(item.count).toBe(apiCounts[item.label]);
  }

  // Save screenshot: coloured_by_unittype.png
  const screenUnitType = path.resolve(screensDir, "coloured_by_unittype.png");
  await page.screenshot({ path: screenUnitType });
  console.log("[E2E Step 3] Saved screenshot: coloured_by_unittype.png");

  // Test "Clear colours"
  await clickToolbar(page, "#clear-color-btn");
  await page.waitForTimeout(500);
  await expect(legendOverlay).toBeHidden();

  // --------------------------------------------------------------------------
  // D. Live Data Import from CSV & Colour by Live.Status
  // --------------------------------------------------------------------------
  console.log("[E2E Step 3] Testing live data import from sales_A.csv...");

  await clickToolbar(page, "#import-live-btn");
  const importModal = page.locator("#import-live-modal");
  await expect(importModal).toBeVisible();

  // Upload sales_A.csv
  const liveFileInput = page.locator("#live-file-input");
  await liveFileInput.setInputFiles(salesCsvFixture);
  await page.fill("#live-key-col-input", "Unit");
  await page.selectOption("#live-key-type-select", "Space name");

  // Step D.1: Submit import without model restriction -> ambiguity detected
  await page.click("#submit-import-btn");
  const resultMsg = page.locator("#import-result-msg");
  await expect(resultMsg).toBeVisible({ timeout: 10000 });
  await expect(resultMsg).toContainText("Ambiguous: 3");
  await expect(resultMsg).toContainText("Matched: 3");
  await expect(resultMsg).toContainText("Duplicates: 1");
  console.log("[E2E Step 3] Ambiguity without model restriction successfully verified (3 ambiguous, 3 matched)!");

  // Step D.2: Select Building A restriction -> all 6 units of A uniquely matched
  await page.selectOption("#live-model-select", { label: "sample_building_a.ifc" });
  await page.click("#submit-import-btn");
  await expect(resultMsg).toContainText("Matched: 6");
  await expect(resultMsg).toContainText("Ambiguous: 0");
  await expect(resultMsg).toContainText("Duplicates: 1");
  console.log("[E2E Step 3] Model-restricted import successful: all 6 units of Building A matched!");

  // Close modal
  await page.click("#close-import-btn");
  await expect(importModal).toBeHidden();

  // Wait for Live properties to populate in #color-by-select
  await page.waitForFunction(() => {
    const sel = document.getElementById("color-by-select") as HTMLSelectElement;
    return sel && Array.from(sel.options).some((o) => o.value.startsWith("Live|Status"));
  }, null, { timeout: 15000 });

  // Colour by Live > Status
  await openMenuFor(page, "#color-by-select");
  await colorBySelect.selectOption("Live|Status|text");
  await page.waitForTimeout(1000);
  await expect(legendOverlay).toBeVisible();

  const liveLegend = await page.evaluate(() => window.__mt?.getLegend());
  console.log("[E2E Step 3] Live.Status legend:", liveLegend);

  // sales_A.csv has: Available: 2, Reserved: 2, Sold: 2
  const liveCounts: Record<string, number> = {};
  for (const item of liveLegend || []) {
    liveCounts[item.label] = item.count;
  }
  expect(liveCounts["Available"]).toBe(2);
  expect(liveCounts["Reserved"]).toBe(2);
  expect(liveCounts["Sold"]).toBe(2);

  // Assert A Unit 301's pixel colour equals the "Sold" legend colour
  const soldLegendItem = liveLegend?.find((it: any) => it.label === "Sold");
  expect(soldLegendItem).toBeTruthy();
  const soldHex = soldLegendItem!.color;
  const expSoldR = parseInt(soldHex.slice(1, 3), 16);
  const expSoldG = parseInt(soldHex.slice(3, 5), 16);
  const expSoldB = parseInt(soldHex.slice(5, 7), 16);

  const unit301Guid = sampleFiles.A.unit301Guid;
  expect(unit301Guid).toBeTruthy();
  const unit301ScreenPos = await page.evaluate(async (gid) => await window.__mt?.getScreenPosition(gid), unit301Guid);
  console.log("[E2E Step 3] Unit 301 screen pos:", unit301ScreenPos);
  expect(unit301ScreenPos).toBeTruthy();

  const pixel301 = await page.evaluate((pos) => window.__mt?.getCanvasPixelColor(pos!.x, pos!.y), unit301ScreenPos);
  console.log("[E2E Step 3] Unit 301 pixel colour:", pixel301, "Expected Sold color:", soldHex);

  expect(Math.abs(pixel301!.r - expSoldR)).toBeLessThanOrEqual(30);
  expect(Math.abs(pixel301!.g - expSoldG)).toBeLessThanOrEqual(30);
  expect(Math.abs(pixel301!.b - expSoldB)).toBeLessThanOrEqual(30);
  console.log("[E2E Step 3] Confirmed Unit 301 pixel matches Sold legend colour!");

  // Save screenshot: coloured_by_live_status.png
  const screenLiveStatus = path.resolve(screensDir, "coloured_by_live_status.png");
  await page.screenshot({ path: screenLiveStatus });
  console.log("[E2E Step 3] Saved screenshot: coloured_by_live_status.png");

  // Clear colours
  await clickToolbar(page, "#clear-color-btn");
  await page.waitForTimeout(500);

  // --------------------------------------------------------------------------
  // C. Smart Filter Builder: "Bedrooms = 2" and Isolate
  // --------------------------------------------------------------------------
  console.log("[E2E Step 3] Testing Smart Filter Builder (Bedrooms = 2)...");

  await clickToolbar(page, "#toggle-filter-btn");
  const filterModal = page.locator("#filter-modal");
  await expect(filterModal).toBeVisible();

  // Set condition row: MP_Unit > Bedrooms = 2
  const propSelect = page.locator(".filter-condition-row .cond-prop").first();
  await page.waitForFunction(() => {
    const sel = document.querySelector(".filter-condition-row .cond-prop") as HTMLSelectElement;
    return sel && Array.from(sel.options).some((o) => o.value.includes("Bedrooms"));
  }, null, { timeout: 10000 });
  await propSelect.selectOption("MP_Unit|Bedrooms|numeric");

  const opSelect = page.locator(".filter-condition-row .cond-op").first();
  await opSelect.selectOption("=");

  const valInput = page.locator(".filter-condition-row .cond-val").first();
  await valInput.fill("2");

  // Apply filter
  await page.click("#apply-filter-btn");

  // Assert result count
  const filterResultCount = page.locator("#filter-result-count");
  await expect(filterResultCount).toContainText(/3 element\(s\) found/i);
  console.log("[E2E Step 3] Filter returned 3 matching 2-bedroom units across masterplan!");

  // Click Isolate results
  await page.click("#isolate-filter-btn");
  await page.waitForTimeout(800);

  // Close filter modal so the 3 isolated units in 3D and status pill are clearly visible
  await page.click("#close-filter-btn");
  await expect(filterModal).toBeHidden();
  await page.waitForTimeout(600);

  // Save screenshot: filter_bedrooms_isolated.png
  const screenFilterIsolated = path.resolve(screensDir, "filter_bedrooms_isolated.png");
  await page.screenshot({ path: screenFilterIsolated });
  console.log("[E2E Step 3] Saved screenshot: filter_bedrooms_isolated.png (dialog closed, 3 isolated units visible)");

  // Reset filter isolation
  await page.click("#show-all-btn");
  await page.waitForTimeout(500);

  console.log("[E2E Step 3] ALL STEP 3 TESTS PASSED PERFECTLY!");
});

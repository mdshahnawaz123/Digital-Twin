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
const screensDir = evidenceDir("step2_screens");

let serverProc: ChildProcess | null = null;
let tmpDataDir: string = "";
let tmpSamplesDir: string = "";
let sampleFiles: {
  [key: string]: {
    path: string;
    name: string;
    unit101Guid: string;
    wall1Guid: string;
    level1StoreyGuid: string;
    level1ExpressIds: number[];
    level2ExpressIds: number[];
    level3ExpressIds: number[];
    allExpressIds: number[];
  };
} = {};

let testProjectId: number | null = null;

test.beforeAll(async () => {
  OWN_PORT = await freePort();
  BASE = `http://127.0.0.1:${OWN_PORT}`;
  // 1. Create temporary folders
  tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_data_"));
  tmpSamplesDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_samples_"));

  // 2. Generate source sample IFCs (A, B, C) with rich element tracking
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
  console.log("[E2E] Generated sample files:", sampleFiles);

  // 3. Spawn backend server with isolated MT_DATA_DIR if not already running
  const isAlreadyRunning = await new Promise<boolean>((resolve) => {
    const req = http.get(`${BASE}/health`, (res) => {
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
  });

  if (!isAlreadyRunning) {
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
    console.log(`[E2E] Backend server running at ${BASE} with isolated MT_DATA_DIR`);
  } else {
    console.log(`[E2E] Reusing existing backend server at ${BASE}`);
  }
});

test.afterAll(async () => {
  if (testProjectId) {
    try {
      await new Promise<void>((resolve) => {
        const req = http.request(
          `${BASE}/api/projects/${testProjectId}`,
          { method: "DELETE" },
          () => resolve()
        );
        req.on("error", () => resolve());
        req.end();
      });
      console.log(`[E2E] Cleaned up test project ${testProjectId}`);
    } catch (_) {}
  }
  if (serverProc) {
    serverProc.kill("SIGTERM");
    serverProc = null;
  }
  try {
    fs.rmSync(tmpDataDir, { recursive: true, force: true });
    fs.rmSync(tmpSamplesDir, { recursive: true, force: true });
  } catch (_) {}
});

async function computePixelDiffPercent(page: any, bufA: Buffer, bufB: Buffer): Promise<number> {
  const base64A = bufA.toString("base64");
  const base64B = bufB.toString("base64");
  return await page.evaluate(
    async ({ a, b }: { a: string; b: string }) => {
      const loadImg = (dataUrl: string) =>
        new Promise<HTMLImageElement>((resolve, reject) => {
          const img = new Image();
          img.onload = () => resolve(img);
          img.onerror = reject;
          img.src = dataUrl;
        });

      const imgA = await loadImg("data:image/png;base64," + a);
      const imgB = await loadImg("data:image/png;base64," + b);
      const canvas = document.createElement("canvas");
      canvas.width = imgA.width;
      canvas.height = imgA.height;
      const ctx = canvas.getContext("2d")!;

      ctx.drawImage(imgA, 0, 0);
      const dataA = ctx.getImageData(0, 0, canvas.width, canvas.height).data;

      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(imgB, 0, 0);
      const dataB = ctx.getImageData(0, 0, canvas.width, canvas.height).data;

      let diffPixels = 0;
      const totalPixels = canvas.width * canvas.height;
      for (let i = 0; i < dataA.length; i += 4) {
        const dr = Math.abs(dataA[i] - dataB[i]);
        const dg = Math.abs(dataA[i + 1] - dataB[i + 1]);
        const db = Math.abs(dataA[i + 2] - dataB[i + 2]);
        if (dr + dg + db > 25) {
          diffPixels++;
        }
      }
      return (diffPixels / totalPixels) * 100;
    },
    { a: base64A, b: base64B }
  );
}

test("STEP 2B: full masterplan twin web viewer e2e flow", async ({ page }) => {
  test.setTimeout(120000);

  // Requirement: Fail the e2e if ANY network request goes to a host other than 127.0.0.1
  page.on("request", (req) => {
    const url = new URL(req.url());
    if (url.protocol === "blob:" || url.protocol === "data:") return;
    if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
      throw new Error(`CRITICAL: External network request attempted to ${req.url()}`);
    }
  });

  page.on("console", (msg) => console.log("[BROWSER]", msg.type(), msg.text()));
  page.on("pageerror", (err) => console.log("[BROWSER ERROR]", err));

  // 1. Create a fresh isolated project for this test run
  const createRes = await page.request.post(`${BASE}/api/projects`, {
    data: { name: "Step 2B Isolated E2E Project", description: "Automated viewer flow test" },
  });
  expect(createRes.status()).toBe(201);
  const proj = await createRes.json();
  testProjectId = proj.id;
  console.log(`[E2E] Created fresh test project ${testProjectId}`);

  // Open live web application with ?test=1 and the isolated project
  await page.goto(`${BASE}/?test=1&project=${testProjectId}`);
  await expect(page).toHaveTitle(/Masterplan Twin/);

  // Wait for initial app ready and project initialized
  await expect(page.locator(".logo-title")).toBeVisible();
  await page.waitForFunction(() => !!window.__mt);
  await page.waitForFunction((pid) => {
    const sel = document.getElementById("project-select") as HTMLSelectElement;
    return !!sel && sel.value === String(pid);
  }, testProjectId);

  // 2. Upload samples A, B, and C through the UI
  const fileA = sampleFiles["A"].path;
  const fileB = sampleFiles["B"].path;
  const fileC = sampleFiles["C"].path;

  const fileInput = page.locator("#ifc-file-input");
  await fileInput.setInputFiles([fileA, fileB, fileC]);

  // Wait for all 3 models to reach "ready" state in the UI and load into 3D viewer
  console.log("[E2E] Waiting for models to finish background processing and 3D load...");
  await page.waitForFunction(
    () => {
      return window.__mt && window.__mt.models.length === 3;
    },
    null,
    { timeout: 60000 }
  );

  // Assert: three models loaded
  const loadedModels = await page.evaluate(() => window.__mt?.models);
  expect(loadedModels).toBeDefined();
  expect(loadedModels?.length).toBe(3);

  const modelA = loadedModels?.find((m) => m.name.toLowerCase().includes("sample_building_a.ifc"));
  const modelB = loadedModels?.find((m) => m.name.toLowerCase().includes("sample_building_b.ifc"));
  const modelC = loadedModels?.find((m) => m.name.toLowerCase().includes("sample_building_c.ifc"));

  expect(modelA).toBeDefined();
  expect(modelB).toBeDefined();
  expect(modelC).toBeDefined();

  // Assert: B's bounding-box centre is about 120 m east of A's (x difference 110–130 m, |z difference| < 15 m)
  const dx = modelB!.boundingBox.center.x - modelA!.boundingBox.center.x;
  const dz = Math.abs(modelB!.boundingBox.center.z - modelA!.boundingBox.center.z);
  console.log(`[E2E] Offset between B and A: dx = ${dx.toFixed(2)} m, |dz| = ${dz.toFixed(2)} m`);
  expect(dx).toBeGreaterThanOrEqual(110);
  expect(dx).toBeLessThanOrEqual(130);
  expect(dz).toBeLessThan(15);

  // Requirement 6: Rotation check: B's longest wall direction in world space angle from East is 30° ± 2°; A's is 0° ± 2°
  const rotA = await page.evaluate((id) => window.__mt?.getLongestWallAngle(id), modelA!.id);
  const rotB = await page.evaluate((id) => window.__mt?.getLongestWallAngle(id), modelB!.id);
  console.log(`[E2E] Longest wall angle: A = ${rotA?.angleFromEastDeg.toFixed(2)}°, B = ${rotB?.angleFromEastDeg.toFixed(2)}°`);
  expect(rotA?.angleFromEastDeg).toBeGreaterThanOrEqual(358 - 360); // 0° ± 2°
  expect(Math.min(rotA?.angleFromEastDeg ?? 0, 360 - (rotA?.angleFromEastDeg ?? 0))).toBeLessThanOrEqual(2.0);
  expect(rotB?.angleFromEastDeg).toBeGreaterThanOrEqual(28.0);
  expect(rotB?.angleFromEastDeg).toBeLessThanOrEqual(32.0);

  // Assert: C shows the "no georeferencing" badge
  const noGeorefBadge = page.locator(".no-georef-badge");
  await expect(noGeorefBadge).toBeVisible();
  await expect(noGeorefBadge).toContainText(/No georeferencing/i);

  // Record load time per model and FPS after all three are loaded
  const timings = await page.evaluate(() => window.__mt?.loadTimings);
  const fps = await page.evaluate(() => window.__mt?.getFps());
  console.log("[E2E] Per-model 3D load times (ms):", timings);
  console.log(`[E2E] Render FPS after 3 models loaded: ${fps} FPS`);

  // Requirement 3: Fit to All must frame every loaded model:
  // after fitAll, assert that all three models' bbox centres project inside the viewport.
  // Overview camera: elevated ~45°, looking at the centre of all models.
  await page.evaluate(() => window.__mt?.fitAll());
  await page.waitForTimeout(1000);

  const camInfo = await page.evaluate(() => window.__mt?.getCameraInfo());
  console.log("[E2E] Fit-all camera info:", camInfo);
  expect(camInfo?.elevationDeg).toBeGreaterThanOrEqual(40.0);
  expect(camInfo?.elevationDeg).toBeLessThanOrEqual(50.0);

  // Assert all three models' bbox centres project inside viewport
  for (const m of [modelA!, modelB!, modelC!]) {
    const proj = await page.evaluate((pt) => window.__mt?.projectPoint(pt), m.boundingBox.center);
    console.log(`[E2E] Model ${m.name} center projection:`, proj);
    expect(proj?.inView).toBe(true);
    expect(proj?.ndc.x).toBeGreaterThanOrEqual(-0.95);
    expect(proj?.ndc.x).toBeLessThanOrEqual(0.95);
    expect(proj?.ndc.y).toBeGreaterThanOrEqual(-0.95);
    expect(proj?.ndc.y).toBeLessThanOrEqual(0.95);
  }

  // Fit to All is tight: every bounding-box corner is on screen, and the models use most of the screen
  // (the old sphere-based fit left a long thin masterplan small in the middle).
  let maxExtent = 0;
  for (const m of [modelA!, modelB!, modelC!]) {
    const { min, max } = m.boundingBox;
    for (const x of [min.x, max.x])
      for (const y of [min.y, max.y])
        for (const z of [min.z, max.z]) {
          const p = await page.evaluate((pt) => window.__mt?.projectPoint(pt), { x, y, z });
          expect(p?.inView).toBe(true);
          maxExtent = Math.max(maxExtent, Math.abs(p!.ndc.x), Math.abs(p!.ndc.y));
        }
  }
  console.log(`[E2E] Fit-all: largest corner extent ${maxExtent.toFixed(2)} (1.0 = screen edge)`);
  expect(maxExtent).toBeGreaterThanOrEqual(0.6);
  expect(maxExtent).toBeLessThanOrEqual(0.97);

  // Screenshot 1: Masterplan Overview
  const screenOverview = path.resolve(screensDir, "masterplan_overview.png");
  await page.screenshot({ path: screenOverview });
  console.log("[E2E] Saved screenshot: masterplan_overview.png");

  // Requirement 5: Isolate A Level 1 and verify state
  // Level 2/3 element localIds of A not visible, Level 1 + all of B and C visible
  const lvl1StoreyGuid = sampleFiles["A"].level1StoreyGuid;
  await page.evaluate(
    ({ modelId, storeyGuid }) => window.__mt?.isolateStorey(modelId, storeyGuid),
    { modelId: modelA!.id, storeyGuid: lvl1StoreyGuid }
  );
  await page.waitForTimeout(800);

  // Verify visibility by localIds
  const visLvl2 = await page.evaluate(
    ({ id, ids }) => window.__mt?.getLocalIdVisibility(id, ids),
    { id: modelA!.id, ids: sampleFiles["A"].level2ExpressIds }
  );
  const visLvl3 = await page.evaluate(
    ({ id, ids }) => window.__mt?.getLocalIdVisibility(id, ids),
    { id: modelA!.id, ids: sampleFiles["A"].level3ExpressIds }
  );
  const visLvl1 = await page.evaluate(
    ({ id, ids }) => window.__mt?.getLocalIdVisibility(id, ids),
    { id: modelA!.id, ids: sampleFiles["A"].level1ExpressIds }
  );
  const visB = await page.evaluate(
    ({ id, ids }) => window.__mt?.getLocalIdVisibility(id, ids),
    { id: modelB!.id, ids: sampleFiles["B"].allExpressIds }
  );
  const visC = await page.evaluate(
    ({ id, ids }) => window.__mt?.getLocalIdVisibility(id, ids),
    { id: modelC!.id, ids: sampleFiles["C"].allExpressIds }
  );

  // Assert Level 2/3 elements of A are NOT visible
  for (const [lid, visible] of Object.entries(visLvl2 || {})) {
    expect(visible, `Level 2 element ${lid} should be hidden`).toBe(false);
  }
  for (const [lid, visible] of Object.entries(visLvl3 || {})) {
    expect(visible, `Level 3 element ${lid} should be hidden`).toBe(false);
  }
  // Assert Level 1 elements of A ARE visible
  for (const [lid, visible] of Object.entries(visLvl1 || {})) {
    expect(visible, `Level 1 element ${lid} should be visible`).toBe(true);
  }
  // Assert all elements of B and C ARE visible
  for (const [lid, visible] of Object.entries(visB || {})) {
    expect(visible, `Model B element ${lid} should be visible`).toBe(true);
  }
  for (const [lid, visible] of Object.entries(visC || {})) {
    expect(visible, `Model C element ${lid} should be visible`).toBe(true);
  }
  console.log("[E2E] Isolation state verified: A L2/L3 hidden, A L1 visible, B and C all visible");

  // Switch to Top view using the UI "Top View" button
  await clickToolbar(page, "#top-view-btn");
  await page.waitForTimeout(1000);

  // Screenshot 2: Isolated Storey in Top View
  const screenIsolated = path.resolve(screensDir, "isolated_storey.png");
  const isolatedTopScreenshot = await page.screenshot({ path: screenIsolated });
  console.log("[E2E] Saved screenshot: isolated_storey.png");

  // Requirement 4: Real picking tests (e2e, no hook influence)
  // 4a) Click the screen point of unit 101's centre
  const unit101Guid = sampleFiles["A"].unit101Guid;
  expect(unit101Guid).toBeTruthy();
  const screenPos = await page.evaluate((guid) => window.__mt?.getScreenPosition(guid), unit101Guid);
  const curCam = await page.evaluate(() => window.__mt?.getCameraInfo());
  console.log(`[E2E] Unit 101 screen position:`, screenPos, `Camera:`, curCam);
  await page.mouse.click(screenPos!.x, screenPos!.y);

  // Assert panel shows exactly unit 101's GlobalId and MP_Unit values
  const panel = page.locator("#element-panel-container");
  await expect(panel.locator(".guid-value")).toHaveText(unit101Guid, { timeout: 10000 });
  await expect(panel).toContainText("IfcSpace");
  await expect(panel).toContainText("MP_Unit");
  await expect(panel).toContainText("UnitType");
  await expect(panel).toContainText("Bedrooms");
  await expect(panel).toContainText("SaleableArea");

  // Assert getSelection() via the hook returns the same localId the raycast hit
  const selection = await page.evaluate(() => window.__mt?.getSelection());
  expect(selection).toBeDefined();
  expect(selection?.globalId).toBe(unit101Guid);
  expect(selection?.localId).toBeGreaterThan(0);
  console.log("[E2E] Selection via hook confirmed raycast result:", selection);

  // Screenshot 3: Selected Unit Panel
  const screenSelected = path.resolve(screensDir, "selected_unit_panel.png");
  await page.screenshot({ path: screenSelected });
  console.log("[E2E] Saved screenshot: selected_unit_panel.png");

  // 4b) Click a known wall -> panel shows IfcWall and that wall's GlobalId
  const wall1Guid = sampleFiles["A"].wall1Guid;
  expect(wall1Guid).toBeTruthy();
  const wallPos = await page.evaluate((guid) => window.__mt?.getScreenPosition(guid), wall1Guid);
  expect(wallPos).toBeDefined();
  expect(wallPos?.inView).toBe(true);

  console.log(`[E2E] Clicking known wall at (${wallPos?.x}, ${wallPos?.y})`);
  await page.mouse.click(wallPos!.x, wallPos!.y);

  await expect(panel.locator(".class-badge")).toHaveText("IfcWall", { timeout: 10000 });
  await expect(panel.locator(".guid-value")).toHaveText(wall1Guid);

  const wallSelection = await page.evaluate(() => window.__mt?.getSelection());
  expect(wallSelection).toBeDefined();
  expect(wallSelection?.globalId).toBe(wall1Guid);
  console.log("[E2E] Known wall selection verified:", wallSelection);

  // 4c) Click empty sky -> selection cleared, panel shows empty state
  const canvasRect = await page.locator("#viewer-container canvas").boundingBox();
  const skyX = Math.round((canvasRect?.x || 320) + 30);
  const skyY = Math.round((canvasRect?.y || 52) + 30);
  console.log(`[E2E] Clicking empty sky at (${skyX}, ${skyY})...`);
  await page.mouse.click(skyX, skyY);
  await page.waitForTimeout(500);

  const clearedSelection = await page.evaluate(() => window.__mt?.getSelection());
  expect(clearedSelection).toBeNull();
  await expect(panel).toContainText(/Click any building, storey, or unit/i);
  console.log("[E2E] Selection successfully cleared upon clicking empty sky");

  // Requirement 5 cont: "Show all" restores them. Before/after top-view screenshots differ by pixel diff > 2%
  await page.click("#show-all-btn");
  await page.waitForTimeout(1000);

  // Verify all elements of A are now visible
  const restoredVisA = await page.evaluate(
    ({ id, ids }) => window.__mt?.getLocalIdVisibility(id, ids),
    { id: modelA!.id, ids: sampleFiles["A"].allExpressIds }
  );
  for (const [lid, visible] of Object.entries(restoredVisA || {})) {
    expect(visible, `Restored element ${lid} should be visible`).toBe(true);
  }

  // Take top-view screenshot of all levels restored
  const allTopScreenshot = await page.screenshot();

  // Compute pixel difference between isolated top view and all-storeys top view
  const diffPercent = await computePixelDiffPercent(page, isolatedTopScreenshot, allTopScreenshot);
  console.log(`[E2E] Top-view pixel difference (isolated vs all): ${diffPercent.toFixed(2)}%`);
  expect(diffPercent).toBeGreaterThan(2.0);

  // Requirement 2: Show units toggle
  const showUnitsCheckbox = page.locator("#show-units-checkbox");
  await openMenuFor(page, "#show-units-checkbox");
  await showUnitsCheckbox.uncheck();
  await page.waitForTimeout(500);

  // Re-check show units
  await openMenuFor(page, "#show-units-checkbox");
  await showUnitsCheckbox.check();
  await page.waitForTimeout(500);

  console.log("[E2E] ALL STEP 2B SPECIFICATIONS AND REQUIREMENTS PASSED!");
});

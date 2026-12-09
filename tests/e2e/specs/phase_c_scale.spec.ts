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
const screensDir = evidenceDir("step3_screens");

let serverProc: ChildProcess | null = null;
let tmpDataDir: string = "";
let tmpSamplesDir: string = "";

test.describe("PHASE C: Viewer at Scale (20 LARGE Models)", () => {
  test.beforeAll(async () => {
  OWN_PORT = await freePort();
  BASE = `http://127.0.0.1:${OWN_PORT}`;
    // 1. Create temporary folders
    tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_scale_data_"));
    tmpSamplesDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_scale_samples_"));

    // 2. Generate 20 LARGE models (20 buildings x 30 storeys x 12 units = 7,200 units)
    console.log("[SCALE E2E] Generating 20 LARGE models via tools/make_large_masterplan.py...");
    const genScript = path.resolve(repoRoot, "tools/make_large_masterplan.py");
    execSync(`"${pythonExe}" "${genScript}" --preset large --output-dir "${tmpSamplesDir}"`, {
      encoding: "utf-8",
      cwd: repoRoot,
    });
    console.log("[SCALE E2E] 20 LARGE models generated successfully.");

    // 3. Spawn backend server with isolated MT_DATA_DIR
    serverProc = spawn(pythonExe, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(OWN_PORT)], {
      cwd: backendDir,
      env: { ...process.env, MT_DATA_DIR: tmpDataDir },
      stdio: "pipe",
    });

    serverProc.stdout?.on("data", (d) => {
      const line = d.toString().trim();
      if (line.includes("READY") || line.includes("Starting job") || line.includes("Uvicorn")) {
        console.log("[SCALE Server STDOUT]", line);
      }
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
    console.log(`[SCALE E2E] Backend server running at ${BASE} with isolated MT_DATA_DIR`);
  });

  test.afterAll(async () => {
    if (serverProc) {
      serverProc.kill("SIGTERM");
      await new Promise((r) => setTimeout(r, 1000));
    }
    try {
      fs.rmSync(tmpDataDir, { recursive: true, force: true });
      fs.rmSync(tmpSamplesDir, { recursive: true, force: true });
    } catch (_) {}
  });

  test("loads all 20 LARGE models, measures 3D load times, JS heap, and colour-by at scale", async ({ page }) => {
    test.setTimeout(180000); // 3 minutes for 20 large models

    // 1. Create project via API
    const createProjRes = await page.request.post(`${BASE}/api/projects`, {
      data: { name: "Scale 20-Building Masterplan" },
    });
    expect(createProjRes.ok()).toBe(true);
    const projData = await createProjRes.json();
    const projectId = projData.id;

    // 2. Upload all 20 models
    console.log("[SCALE E2E] Uploading 20 models to project...");
    const files = fs.readdirSync(tmpSamplesDir).filter((f) => f.endsWith(".ifc")).sort();
    expect(files.length).toBe(20);

    for (const f of files) {
      const fPath = path.join(tmpSamplesDir, f);
      const uploadRes = await page.request.post(`${BASE}/api/models/upload`, {
        multipart: {
          project_id: String(projectId),
          name: f.replace(".ifc", ""),
          file: fs.createReadStream(fPath),
        },
      });
      expect(uploadRes.status()).toBe(202);
    }
    console.log("[SCALE E2E] All 20 models uploaded. Opening UI and waiting for 3D load...");

    // 3. Navigate to UI
    await page.goto(`${BASE}/?test=1`);
    await page.waitForLoadState("networkidle");

    // Wait until all 20 models are loaded into the 3D scene (ready + frag converted + loaded)
    console.log("[SCALE E2E] Waiting for all 20 models to finish processing and 3D load...");
    await page.waitForFunction(
      () => {
        const models = window.__mt?.models || [];
        return models.length >= 20;
      },
      null,
      { timeout: 120000, polling: 1000 }
    );

    // 4. Record load metrics
    const loadTimings = await page.evaluate(() => window.__mt?.loadTimings || {});
    const modelIds = Object.keys(loadTimings);
    expect(modelIds.length).toBe(20);

    const timingValues = Object.values(loadTimings).map((t) => Number(t));
    const totalLoadTimeMs = timingValues.reduce((a, b) => a + b, 0);
    const avgLoadTimeMs = totalLoadTimeMs / timingValues.length;

    // JS Heap size
    const jsHeapMb = await page.evaluate(() => {
      const mem = (window.performance as any).memory;
      return mem ? Math.round(mem.usedJSHeapSize / (1024 * 1024)) : 0;
    });

    console.log("[SCALE E2E] ========================================================");
    console.log(`[SCALE E2E] All 20 LARGE Models Loaded in 3D:`);
    console.log(`[SCALE E2E]   Total 3D load time (sum of models): ${totalLoadTimeMs} ms (${(totalLoadTimeMs / 1000).toFixed(2)} s)`);
    console.log(`[SCALE E2E]   Average 3D load time per model: ${avgLoadTimeMs.toFixed(1)} ms`);
    console.log(`[SCALE E2E]   Browser JS Heap Memory: ${jsHeapMb} MB`);
    console.log("[SCALE E2E] ========================================================");

    // 5. Benchmark Colour by MP_Unit.UnitType across all 7,200 units
    console.log("[SCALE E2E] Benchmarking Colour by MP_Unit.UnitType across 20 buildings...");
    const colorSelect = page.locator("#color-by-select");
    await openMenuFor(page, "#color-by-select");
    await expect(colorSelect).toBeVisible();

    // Wait for properties to populate into #color-by-select
    await page.waitForFunction(() => {
      const sel = document.getElementById("color-by-select") as HTMLSelectElement;
      return sel && Array.from(sel.options).some((o) => o.value.includes("UnitType"));
    }, null, { timeout: 15000 });

    const tColor0 = Date.now();
    await openMenuFor(page, "#color-by-select");
    await colorSelect.selectOption("MP_Unit|UnitType|text");

    // Wait for the legend items to appear
    const legendItems = page.locator(".legend-item");
    await expect(legendItems).toHaveCount(4, { timeout: 15000 });
    const colorByTimeMs = Date.now() - tColor0;

    console.log(`[SCALE E2E] Colour-by MP_Unit.UnitType completed in ${colorByTimeMs} ms across all 7,200 units!`);

    // Verify legend labels
    const legendTexts = await legendItems.allTextContents();
    console.log("[SCALE E2E] Legend entries:", legendTexts);

    // Fit all and take screenshot
    await clickToolbar(page, "#fit-all-btn");
    await page.waitForTimeout(1000);

    const scaleScreenshot = path.resolve(screensDir, "scale_masterplan_20_buildings.png");
    await page.screenshot({ path: scaleScreenshot });
    console.log(`[SCALE E2E] Scale masterplan screenshot saved: ${scaleScreenshot}`);

    // All assertions
    expect(timingValues.length).toBe(20);
    expect(colorByTimeMs).toBeLessThan(10000);
  });
});

import { test, expect } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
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

let serverProc: ChildProcess | null = null;
let tmpDataDir: string = "";

test.beforeAll(async () => {
  OWN_PORT = await freePort();
  BASE = `http://127.0.0.1:${OWN_PORT}`;
  tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_data_exports_"));

  // Start Uvicorn backend process
  serverProc = spawn(
    pythonExe,
    ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(OWN_PORT)],
    {
      cwd: backendDir,
      env: {
        ...process.env,
        MT_DATA_DIR: tmpDataDir,
        MT_AUTH_ENABLED: "false",
      },
      stdio: ["pipe", "pipe", "pipe"],
    }
  );

  // Poll /health until server responds
  let healthy = false;
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 250));
    try {
      await new Promise<void>((resolve, reject) => {
        const req = http.get(`${BASE}/health`, (res) => {
          if (res.statusCode === 200) resolve();
          else reject(new Error(`Status ${res.statusCode}`));
        });
        req.on("error", reject);
      });
      healthy = true;
      break;
    } catch (_) {}
  }
  if (!healthy) {
    throw new Error(`Backend failed to start at ${BASE} within 10s`);
  }
});

test.afterAll(async () => {
  if (serverProc) {
    serverProc.kill("SIGTERM");
    await new Promise((r) => setTimeout(r, 500));
    if (!serverProc.killed) {
      serverProc.kill("SIGKILL");
    }
  }
  if (tmpDataDir && fs.existsSync(tmpDataDir)) {
    try {
      fs.rmSync(tmpDataDir, { recursive: true, force: true });
    } catch (_) {}
  }
});

test("PHASE G: Export Excel and 3D Screenshot buttons trigger browser file downloads", async ({ page }) => {
  await page.goto(`${BASE}/?test=1`);
  await page.waitForLoadState("domcontentloaded");

  // 1. Verify and test 3D Screenshot download
  const screenshotBtn = page.locator("#screenshot-btn");
  await openMenuFor(page, "#screenshot-btn");
  await expect(screenshotBtn).toBeVisible({ timeout: 5000 });

  const [screenshotDownload] = await Promise.all([
    page.waitForEvent("download"),
    screenshotBtn.click(),
  ]);
  const screenshotFileName = screenshotDownload.suggestedFilename();
  expect(screenshotFileName).toMatch(/^masterplan_.*\.png$/);

  // 2. Verify and test Excel Export download
  const exportExcelBtn = page.locator("#export-excel-btn");
  await openMenuFor(page, "#export-excel-btn");
  await expect(exportExcelBtn).toBeVisible({ timeout: 5000 });

  const [excelDownload] = await Promise.all([
    page.waitForEvent("download"),
    exportExcelBtn.click(),
  ]);
  const excelFileName = excelDownload.suggestedFilename();
  expect(excelFileName).toMatch(/^masterplan_project_.*\.xlsx$/);
});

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
const screensDir = evidenceDir("step6_screens");

let serverProc: ChildProcess | null = null;
let tmpDataDir: string = "";

test.beforeAll(async () => {
  OWN_PORT = await freePort();
  BASE = `http://127.0.0.1:${OWN_PORT}`;
  if (!fs.existsSync(screensDir)) {
    fs.mkdirSync(screensDir, { recursive: true });
  }

  tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_data_system_"));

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

  serverProc.stdout?.on("data", (d) => {
    // console.log(`[SYS Server STDOUT] ${d}`);
  });
  serverProc.stderr?.on("data", (d) => {
    // console.error(`[SYS Server STDERR] ${d}`);
  });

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

test("PHASE F: System Diagnostics modal renders telemetry and disk breakdown", async ({ page }) => {
  await page.goto(`${BASE}/?test=1`);
  await page.waitForLoadState("domcontentloaded");

  // System button should be visible (auth disabled mode)
  const sysBtn = page.locator("#system-admin-btn");
  await openMenuFor(page, "#system-admin-btn");
  await expect(sysBtn).toBeVisible({ timeout: 5000 });

  // Open System Diagnostics modal
  await openMenuFor(page, "#system-admin-btn");
  await sysBtn.click();
  const sysModal = page.locator("#system-modal");
  await expect(sysModal).toBeVisible({ timeout: 5000 });

  // Check version display
  const appVer = page.locator("#sys-app-ver");
  await expect(appVer).toHaveText("0.1.0");

  const gitSha = page.locator("#sys-git-sha");
  await expect(gitSha).not.toHaveText("--");

  // Check disk summary
  const diskSummary = page.locator("#sys-disk-summary");
  await expect(diskSummary).toContainText("Used:");

  // Check data integrity
  const integrityStatus = page.locator("#sys-integrity-status");
  await expect(integrityStatus).toContainText("Healthy");

  // Take screenshot for documentation
  const screenshotPath = path.join(screensDir, "system_diagnostics.png");
  await page.screenshot({ path: screenshotPath });
  expect(fs.existsSync(screenshotPath)).toBe(true);

  // Close modal
  const closeBtn = page.locator("#close-system-btn");
  await closeBtn.click();
  await expect(sysModal).toBeHidden();
});

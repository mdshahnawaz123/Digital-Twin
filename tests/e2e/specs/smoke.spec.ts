import { test, expect } from "@playwright/test";
import path from "node:path";
import fs from "node:fs";
import os from "node:os";
import http from "node:http";
import { spawn, type ChildProcess } from "node:child_process";
import { freePort, resolvePython, screensDir as evidenceDir } from "../helpers/env";

// Each spec file runs its own backend on a free port (never the owner's app on 8810).
let OWN_PORT = 0;
let BASE = "";

let serverProc: ChildProcess | null = null;
let tmpDataDir: string | null = null;

test.beforeAll(async () => {
  OWN_PORT = await freePort();
  BASE = `http://127.0.0.1:${OWN_PORT}`;
  // Start an isolated backend on this spec file's own free port
  const isAlreadyRunning = await new Promise<boolean>((resolve) => {
    const req = http.get(`${BASE}/health`, (res) => {
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
  });

  if (!isAlreadyRunning) {
    tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_smoke_"));
    const backendDir = path.resolve(__dirname, "../../../backend");
    const pythonExe = resolvePython();

    serverProc = spawn(pythonExe, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(OWN_PORT)], {
      cwd: backendDir,
      env: { ...process.env, MT_DATA_DIR: tmpDataDir },
      stdio: "pipe",
    });

    for (let attempt = 0; attempt < 60; attempt++) {
      try {
        const ok = await new Promise<boolean>((resolve) => {
          const req = http.get(`${BASE}/health`, (res) => {
            resolve(res.statusCode === 200);
          });
          req.on("error", () => resolve(false));
        });
        if (ok) break;
      } catch (_) {}
      await new Promise((r) => setTimeout(r, 500));
    }
  }
});

test.afterAll(async () => {
  if (serverProc) {
    serverProc.kill("SIGTERM");
    serverProc = null;
  }
  if (tmpDataDir) {
    try {
      fs.rmSync(tmpDataDir, { recursive: true, force: true });
    } catch (_) {}
  }
});

test("backend health check returns 200 and status ok", async ({ request }) => {
  const response = await request.get(`${BASE}/health`);
  expect(response.status()).toBe(200);
  const data = await response.json();
  expect(data.status).toBe("ok");
  expect(data.app).toBe("Masterplan Twin");
  expect(data.port).toBe(8810);
});

test("backend /api/health returns 200 and status ok", async ({ request }) => {
  const response = await request.get(`${BASE}/api/health`);
  expect(response.status()).toBe(200);
  const data = await response.json();
  expect(data.status).toBe("ok");
  expect(data.app).toBe("Masterplan Twin");
  expect(data.port).toBe(8810);
});

test("/api/projects returns JSON while web/dist exists", async ({ request }) => {
  const response = await request.get(`${BASE}/api/projects`);
  expect(response.status()).toBe(200);
  const contentType = response.headers()["content-type"];
  expect(contentType).toContain("application/json");
  const data = await response.json();
  expect(Array.isArray(data)).toBe(true);
});

test("live web app loads and mounts viewer", async ({ page }) => {
  await page.goto(`${BASE}/`);
  await expect(page).toHaveTitle(/Masterplan Twin/);

  // Check header logo
  const logo = page.locator(".logo-title");
  await expect(logo).toContainText("Masterplan Twin");

  // Check viewer container and canvas
  const container = page.locator("#viewer-container");
  await expect(container).toBeVisible();
  const canvas = container.locator("canvas");
  await expect(canvas).toBeVisible();
  // no library logo over the 3D view (renderer.showLogo = false; credited in docs/THIRD_PARTY.md)
  await expect(container.locator('[aria-label*="That Open"]')).toBeHidden();

  // Capture screenshot of live running application
  const screenshotPath = path.resolve(__dirname, "../../../docs/reports/live_app_step2.png");
  await page.screenshot({ path: screenshotPath, fullPage: true });
});

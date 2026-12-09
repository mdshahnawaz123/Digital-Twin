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
const screensDir = evidenceDir("step5_screens");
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
  };
} = {};

test.beforeAll(async () => {
  OWN_PORT = await freePort();
  BASE = `http://127.0.0.1:${OWN_PORT}`;
  if (!fs.existsSync(screensDir)) {
    fs.mkdirSync(screensDir, { recursive: true });
  }

  tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_data_auth_"));
  tmpSamplesDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_samples_auth_"));

  // 1. Generate sample IFC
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
    u301 = next((e for e in spaces if e.get("name") == "Unit 301"), None)
    output[k] = {
        "path": str(m["filepath"]),
        "name": Path(m["filepath"]).name,
        "unit101Guid": u101["global_id"] if u101 else "",
        "unit301Guid": u301["global_id"] if u301 else "",
    }
print("JSON_START" + json.dumps(output) + "JSON_END")
`;
  fs.writeFileSync(scriptPath, scriptContent.trim(), "utf-8");

  const pyOutput = execSync(`"${pythonExe}" "${scriptPath}"`, {
    cwd: backendDir,
    encoding: "utf-8",
  });
  sampleFiles = JSON.parse(pyOutput.split("JSON_START")[1].split("JSON_END")[0]);

  // 2. Seed admin user in database
  const seedScript = path.join(tmpSamplesDir, "seed_admin.py");
  const seedContent = `
import sys
sys.path.insert(0, r'''${backendDir}''')
import os
os.environ['MT_DATA_DIR'] = r'''${tmpDataDir}'''
from app.config import settings
from app.database import get_session_factory, get_engine
from app.models import Base, User
from app.auth import hash_password
from datetime import datetime

settings.ensure_directories()
engine = get_engine()
Base.metadata.create_all(engine)
SessionFactory = get_session_factory()
db = SessionFactory()
admin = User(
    username="admin",
    password_hash=hash_password("AdminPass123!"),
    role="admin",
    created_at=datetime.utcnow(),
    failed_login_attempts=0,
    locked_until=None,
)
db.add(admin)
db.commit()
db.close()
print("ADMIN_SEEDED")
`;
  fs.writeFileSync(seedScript, seedContent.trim(), "utf-8");
  execSync(`"${pythonExe}" "${seedScript}"`, { cwd: backendDir });

  // 3. Start server with MT_AUTH_ENABLED=true
  serverProc = spawn(pythonExe, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(OWN_PORT)], {
    cwd: backendDir,
    env: { ...process.env, MT_DATA_DIR: tmpDataDir, MT_AUTH_ENABLED: "true" },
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

test("PHASE E: End-to-end auth flow (login, user creation, role masking)", async ({ page }) => {
  test.setTimeout(120000);

  // 1. Visit app: should show login modal
  await page.goto(`${BASE}/?test=1`);
  await expect(page.locator("#login-modal")).toBeVisible({ timeout: 10000 });

  // 2. Admin logs in
  await page.fill("#login-username", "admin");
  await page.fill("#login-password", "AdminPass123!");
  await page.click("#submit-login-btn");

  // Login modal closes and badge shows admin
  await expect(page.locator("#login-modal")).toBeHidden({ timeout: 5000 });
  await expect(page.locator("#user-role-badge")).toContainText("admin (admin)");
  await openMenuFor(page, "#users-admin-btn");

  // 3. Admin uploads Building A
  const fileChooserPromise = page.waitForEvent("filechooser");
  await page.click("#upload-ifc-btn");
  const fileChooser = await fileChooserPromise;
  await fileChooser.setFiles(sampleFiles.A.path);

  // Wait for model 1 to be ready
  await page.waitForFunction(() => {
    const el = document.querySelector(".badge-ready");
    return el !== null;
  }, { timeout: 30000 });

  // 4. Admin imports live sales data with prices
  await clickToolbar(page, "#import-live-btn");
  await expect(page.locator("#import-live-modal")).toBeVisible();

  const liveFileChooserPromise = page.waitForEvent("filechooser");
  await page.locator("#live-file-input").click();
  const liveFileChooser = await liveFileChooserPromise;
  await liveFileChooser.setFiles(salesCsvFixture);

  await page.fill("#live-key-col-input", "Unit");
  await page.click("#submit-import-btn");

  // Wait for import result
  await expect(page.locator("#import-result-msg")).toContainText("Import Successful!", { timeout: 10000 });
  await page.click("#close-import-btn");

  // 5. Admin opens user management and creates viewer_test
  await clickToolbar(page, "#users-admin-btn");
  await expect(page.locator("#users-modal")).toBeVisible();

  await page.fill("#new-user-username", "viewer_test");
  await page.fill("#new-user-password", "ViewerPass123!");
  await page.selectOption("#new-user-role", "viewer");
  await page.click("#submit-create-user-btn");

  await expect(page.locator("#create-user-msg")).toContainText("created!", { timeout: 5000 });
  await expect(page.locator("#users-table-body")).toContainText("viewer_test");

  // Save screenshot of user management
  await page.screenshot({ path: path.join(screensDir, "admin_user_management.png") });
  await page.click("#close-users-btn");

  // 6. Admin logs out
  await clickToolbar(page, "#logout-header-btn");
  await expect(page.locator("#login-modal")).toBeVisible();

  // 7. Viewer logs in
  await page.fill("#login-username", "viewer_test");
  await page.fill("#login-password", "ViewerPass123!");
  await page.click("#submit-login-btn");

  await expect(page.locator("#login-modal")).toBeHidden({ timeout: 5000 });
  await expect(page.locator("#user-role-badge")).toContainText("viewer_test (viewer)");

  // 8. Role restrictions verified in UI:
  // Upload and live import buttons are hidden for viewer
  await expect(page.locator("#upload-ifc-btn")).toBeHidden();
  await expect(page.locator("#import-live-btn")).toHaveCSS("display", "none");
  await expect(page.locator("#users-admin-btn")).toHaveCSS("display", "none");

  // Placement form in model card is hidden for viewer
  await expect(page.locator(".model-placement-form")).toBeHidden();

  // 9. Field Masking verified:
  // Colour by options must NOT contain Price
  await page.waitForFunction(() => {
    const sel = document.getElementById("color-by-select") as HTMLSelectElement;
    return sel && sel.options.length > 1;
  });
  const colorOptions = await page.locator("#color-by-select option").allTextContents();
  const hasPriceInColorBy = colorOptions.some((opt) => opt.toLowerCase().includes("price"));
  expect(hasPriceInColorBy).toBe(false);

  // Status DOES exist in color by
  const hasStatusInColorBy = colorOptions.some((opt) => opt.includes("Live > Status"));
  expect(hasStatusInColorBy).toBe(true);

  // 10. Select a unit: element panel must NOT display Price
  const screenPos = await page.evaluate(
    (guid) => (window as any).__mt?.getScreenPosition(guid),
    sampleFiles.A.unit101Guid
  );
  if (screenPos && screenPos.inView) {
    await page.mouse.click(screenPos.x, screenPos.y);
  } else {
    const treeNode = page.locator(".tree-node-space", { hasText: "Unit 101" }).first();
    await treeNode.click();
  }
  await expect(page.locator("#element-panel-container")).toBeVisible({ timeout: 5000 });
  const panelText = await page.locator("#element-panel-container").innerText();
  expect(panelText.toLowerCase()).not.toContain("price_aed");

  // Screenshot of viewer seeing units without prices
  await page.screenshot({ path: path.join(screensDir, "viewer_units_no_price.png") });
});

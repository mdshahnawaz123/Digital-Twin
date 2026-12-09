/**
 * Buyer / investor share links (FAST, own server with sign-in ON, temp data folder, sample A).
 * An editor makes a unit-flight link and a tour link in Project ▾ → 🔗 Share with buyers. A buyer (no account) opens
 * them: the flight / tour plays by itself, editing, AI and menus are hidden, a banner says who shared it and until
 * when, no prices; the editor sees the view count and revokes; the revoked link shows "not valid any more".
 */
import { test, expect, type Browser, type Page } from "@playwright/test";
import { spawn, execSync, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { freePort, resolvePython, screensDir } from "../helpers/env";

const backendDir = path.resolve(__dirname, "../../../backend");
const py = resolvePython();
let BASE = "";
let server: ChildProcess | null = null;
let dataDir = "";
let pid = 0;

async function up(url: string) {
  for (let i = 0; i < 80; i++) {
    const ok = await new Promise<boolean>((res) => { http.get(url, (r) => res(r.statusCode === 200)).on("error", () => res(false)); });
    if (ok) return;
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error("server did not start");
}

test.beforeAll(async () => {
  BASE = `http://127.0.0.1:${await freePort()}`;
  dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_share_"));
  const seed = path.join(dataDir, "seed.py");
  fs.writeFileSync(seed, `
import os, sys
from pathlib import Path
sys.path.insert(0, r'''${backendDir}''')
os.environ['MT_DATA_DIR'] = r'''${dataDir}'''
from app.config import settings
settings.ensure_directories()
from app.database import get_engine, get_session_factory
from app.models import Base, ModelFile, Organisation, Project, UnitCommercial, User
from app.auth import hash_password
from app.sample_generator import generate_all_samples
from app.worker import process_model_job
from app.unit_register import build_unit_register
Base.metadata.create_all(get_engine())
db = get_session_factory()()
a = Organisation(name="Marina Developers"); db.add(a); db.commit()
db.add(User(username="erin", password_hash=hash_password("ErinPass123!"), role="editor", org_id=a.id))
p = Project(name="Marina Tower", org_id=a.id); db.add(p); db.commit()
s = generate_all_samples(Path(r'''${dataDir}''') / "samples")
fp = Path(s["A"]["filepath"])
m = ModelFile(project_id=p.id, name="A", filename=fp.name, ifc_path=str(fp.resolve()), sha256="share_a", status="uploaded")
db.add(m); db.commit()
process_model_job(m.id, db)
build_unit_register(db, p.id)
from app.models import Unit
for u in db.query(Unit).filter(Unit.project_id == p.id):
    db.add(UnitCommercial(project_id=p.id, unit_key=u.unit_key, status="available", price=4321000.0, currency="AED"))
db.commit()
print(p.id)
`);
  pid = Number(execSync(`"${py}" "${seed}"`, { cwd: backendDir, env: { ...process.env, MT_DATA_DIR: dataDir } }).toString().trim().split("\n").pop());
  server = spawn(py, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", BASE.split(":").pop()!], {
    cwd: backendDir, env: { ...process.env, MT_DATA_DIR: dataDir, MT_AUTH_ENABLED: "true" }, stdio: "pipe" });
  await up(`${BASE}/health`);
});

test.afterAll(async () => {
  server?.kill("SIGTERM");
  try { fs.rmSync(dataDir, { recursive: true, force: true }); } catch { /* ignore */ }
});

async function signIn(page: Page) {
  await page.setViewportSize({ width: 1500, height: 900 });
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await expect(page.locator("#login-modal")).toBeVisible({ timeout: 60_000 });
  await page.fill("#login-username", "erin");
  await page.fill("#login-password", "ErinPass123!");
  await page.click("#submit-login-btn");
  await expect(page.locator("#login-modal")).toBeHidden();
}

async function createLink(page: Page, kind: string, choose: () => Promise<void>, label: string) {
  await page.selectOption("#sh-kind", kind);
  await choose();
  await page.fill("#sh-label", label);
  const before = await page.locator("#sh-link").inputValue();
  await page.click("#sh-create");
  await expect.poll(() => page.locator("#sh-link").inputValue()).not.toBe(before);
  return page.locator("#sh-link").inputValue();
}

async function buyer(browser: Browser, link: string, size = { width: 1400, height: 860 }) {
  const ctx = await browser.newContext({ viewport: size });
  const page = await ctx.newPage();
  await page.goto(link.replace(/^https?:\/\/[^/]+/, BASE), { waitUntil: "domcontentloaded" });
  return page;
}

test("editor shares a unit flight and a tour; the buyer sees them read-only; revoke ends it", async ({ browser, page }) => {
  test.setTimeout(240_000);
  await signIn(page);
  // a tour to share (recorded through the API with the editor's session)
  const st = await (await page.request.get(`${BASE}/api/auth/status`)).json();
  const pts = Array.from({ length: 6 }, (_, i) => ({ x: i * 2, y: 1.6, z: 5, yaw: 0, pitch: 0, t: i * 0.6 }));
  const tour = await (await page.request.post(`${BASE}/api/projects/${pid}/tours`, { headers: { "X-CSRF-Token": st.csrf_token }, data: { name: "Lobby walk", points: pts } })).json();
  const units = (await (await page.request.get(`${BASE}/api/projects/${pid}/units`)).json()).units;
  const unitKey = units[0].unit_key;

  await page.click("#menu-project-btn");
  await page.click("#toggle-share-btn");
  await expect(page.locator("#share-modal")).toBeVisible();
  await expect(page.locator("#sh-warn")).toContainText("127.0.0.1");
  const unitLink = await createLink(page, "unit", () => page.fill("#sh-unit", unitKey), "Mr Khan");
  const tourLink = await createLink(page, "tour", () => page.selectOption("#sh-tour", tour.id), "Investor preview");
  expect(unitLink).toMatch(/#share=/);
  await expect(page.locator("#sh-list tbody tr")).toHaveCount(2);
  await page.screenshot({ path: path.join(screensDir("share_screens"), "share_staff.png") });

  // buyer opens the unit link on a phone: view-only, flight plays, no prices, no menus
  const b1 = await buyer(browser, unitLink, { width: 390, height: 844 });
  await expect(b1.locator("#share-banner")).toBeVisible({ timeout: 60_000 });
  expect(b1.url()).toContain("shared=1");
  expect(b1.url()).not.toContain("share=");  // the token is gone from the address bar
  await expect(b1.locator("#share-banner")).toContainText("Marina Tower");
  await expect(b1.locator("#share-banner")).toContainText("Shared by Marina Developers");
  await expect(b1.locator("#share-banner")).toContainText("Mr Khan");
  await expect(b1.locator("#share-banner")).not.toContainText("Unit Unit");
  for (const id of ["#menu-project-btn", "#menu-data-btn", "#toggle-ask-btn", "#new-project-btn", "#menu-user-btn"]) {
    await expect(b1.locator(id)).toBeHidden();
  }
  await expect.poll(() => b1.evaluate(() => (window as any).__mtFlight?.info()?.state), { timeout: 90_000 }).not.toBe("idle");
  const unitsJson = await (await b1.request.get(`${BASE}/api/projects/${pid}/units`)).text();
  expect(unitsJson).not.toContain("4321000");
  const st1 = await (await b1.request.get(`${BASE}/api/auth/status`)).json();
  expect((await b1.request.post(`${BASE}/api/projects/${pid}/ask`, { headers: { "X-CSRF-Token": st1.csrf_token }, data: { question: "hi" } })).status()).toBe(403);
  await b1.waitForTimeout(1500);
  await b1.screenshot({ path: path.join(screensDir("share_screens"), "share_buyer_phone.png") });

  // buyer opens the tour link: the tour plays by itself
  const b2 = await buyer(browser, tourLink);
  await expect(b2.locator("#share-banner")).toContainText("Guided tour", { timeout: 60_000 });
  await expect.poll(() => b2.evaluate(() => (window as any).__mtShare.played), { timeout: 90_000 }).toBe(true);

  // the editor sees the views, revokes the unit link; it stops working
  await page.click("#close-share-btn");
  await page.click("#menu-project-btn");
  await page.click("#toggle-share-btn");
  await expect(page.locator("#sh-list")).toContainText("1×");
  await page.locator("#sh-list tr", { hasText: "Mr Khan" }).locator("[data-revoke]").click();
  await expect(page.locator("#sh-list tr", { hasText: "Mr Khan" })).toContainText("revoked");
  expect((await b1.request.get(`${BASE}/api/projects/${pid}`)).status()).toBe(401);
  const b3 = await buyer(browser, unitLink);
  await expect(b3.locator("#share-dead")).toContainText("not valid any more", { timeout: 30_000 });
});

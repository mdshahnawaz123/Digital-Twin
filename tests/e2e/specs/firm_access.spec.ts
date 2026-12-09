/**
 * Platform F2 step 2 screens (FAST, own server with sign-in ON, temp data folder).
 * Firm settings → People: invite a guest to one project and a member from another firm by one-time link;
 * the guest creates an account from the link and sees only that project; the member accepts while signed in and
 * switches firm from the ⋯ menu; the admin sees both, then removes them; a used link does not work twice.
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

async function up(url: string) {
  for (let i = 0; i < 80; i++) {
    const ok = await new Promise<boolean>((res) => {
      http.get(url, (r) => res(r.statusCode === 200)).on("error", () => res(false));
    });
    if (ok) return;
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error("server did not start");
}

test.beforeAll(async () => {
  BASE = `http://127.0.0.1:${await freePort()}`;
  dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_e2e_firm_access_"));
  const seed = path.join(dataDir, "seed.py");
  fs.writeFileSync(seed, `
import os, sys
sys.path.insert(0, r'''${backendDir}''')
os.environ['MT_DATA_DIR'] = r'''${dataDir}'''
from app.config import settings
settings.ensure_directories()
from app.database import get_engine, get_session_factory
from app.models import Base, Organisation, Project, User
from app.auth import hash_password
Base.metadata.create_all(get_engine())
db = get_session_factory()()
a = Organisation(name="Studio A"); b = Organisation(name="Firm B"); db.add_all([a, b]); db.commit()
db.add_all([User(username="anna", password_hash=hash_password("AnnaPass123!"), role="admin", org_id=a.id),
            User(username="bob", password_hash=hash_password("BobPass123!"), role="admin", org_id=b.id),
            Project(name="Shared tower", org_id=a.id), Project(name="Internal only", org_id=a.id),
            Project(name="Bob's own", org_id=b.id)])
db.commit()
print(",".join(str(p.id) for p in db.query(Project).order_by(Project.id)))
`);
  execSync(`"${py}" "${seed}"`, { cwd: backendDir, env: { ...process.env, MT_DATA_DIR: dataDir } });
  server = spawn(py, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", BASE.split(":").pop()!], {
    cwd: backendDir, env: { ...process.env, MT_DATA_DIR: dataDir, MT_AUTH_ENABLED: "true" }, stdio: "pipe" });
  await up(`${BASE}/health`);
});

test.afterAll(async () => {
  server?.kill("SIGTERM");
  try { fs.rmSync(dataDir, { recursive: true, force: true }); } catch { /* ignore */ }
});

async function signIn(page: Page, user: string, pass: string, query = "") {
  await page.goto(`${BASE}/?test=1${query}`, { waitUntil: "domcontentloaded" });
  await expect(page.locator("#login-modal")).toBeVisible({ timeout: 60_000 });
  await page.fill("#login-username", user);
  await page.fill("#login-password", pass);
  await page.click("#submit-login-btn");
  await expect(page.locator("#login-modal")).toBeHidden();
}

const projectNames = (page: Page) => page.evaluate(() =>
  [...document.querySelectorAll<HTMLOptionElement>("#project-select option")].filter((o) => o.value).map((o) => o.text.trim()));

async function openPeople(page: Page) {
  await page.click("#menu-project-btn");
  await page.click("#toggle-firm-menu-btn");
  await expect(page.locator("#firm-modal")).toBeVisible();
  await expect.poll(() => page.evaluate(() => (window as any).__mtFirmAccess?.loaded)).toBe(true);
}

async function createLink(page: Page, kind: string, role: string, days = "") {
  await page.selectOption("#inv-kind", kind);
  await page.selectOption("#inv-role", role);
  if (days) await page.fill("#inv-days", days);
  const before = await page.locator("#inv-link").inputValue();
  await page.click("#inv-create");
  await expect.poll(() => page.locator("#inv-link").inputValue()).toMatch(/#invite=/);
  await expect.poll(() => page.locator("#inv-link").inputValue()).not.toBe(before);
  return page.locator("#inv-link").inputValue();
}

async function freshPage(browser: Browser) {
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  return ctx.newPage();
}

test("guest and member invitations, firm switch, removal", async ({ browser }) => {
  test.setTimeout(180_000);
  const ids = { shared: 1 }; // seeded first in a fresh database

  // Anna (admin of Studio A) invites a guest to "Shared tower" (viewer, 30 days) and Bob as a member (editor)
  const anna = await freshPage(browser);
  await signIn(anna, "anna", "AnnaPass123!", `&project=${ids.shared}`);
  await openPeople(anna);
  await expect(anna.locator("#inv-role option")).toHaveText(["viewer", "editor", "admin"]);
  await anna.selectOption("#inv-kind", "guest");
  await expect(anna.locator("#inv-role option")).toHaveText(["viewer", "editor"]); // a guest is never admin
  const guestLink = await createLink(anna, "guest", "viewer", "30");
  const memberLink = await createLink(anna, "member", "editor");
  expect(guestLink).not.toEqual(memberLink);
  await expect(anna.locator("#inv-list tbody tr")).toHaveCount(2);

  // A new person opens the guest link, creates an account, signs in: only "Shared tower"
  const guest = await freshPage(browser);
  await guest.goto(guestLink.replace(/^https?:\/\/[^/]+/, BASE), { waitUntil: "domcontentloaded" });
  await expect(guest.locator("#invite-modal")).toBeVisible({ timeout: 60_000 });
  expect(guest.url()).not.toContain("invite="); // the token is removed from the address bar
  await guest.fill("#invite-username", "gina");
  await guest.fill("#invite-password", "GinaPass123!");
  await guest.fill("#invite-password2", "GinaPass123!");
  await guest.click("#invite-accept");
  await expect(guest.locator("#invite-modal")).toContainText("is ready");
  await guest.click("#invite-done");
  await signIn(guest, "gina", "GinaPass123!");
  await expect.poll(() => projectNames(guest)).toEqual(["Shared tower"]);
  await guest.click("#menu-user-btn");
  await expect(guest.locator("#firm-current-line")).toContainText("Guest: gina");
  await expect(guest.locator("#switch-firm-btn")).toBeHidden();

  // The used link does not work a second time
  const again = await freshPage(browser);
  await again.goto(guestLink.replace(/^https?:\/\/[^/]+/, BASE), { waitUntil: "domcontentloaded" });
  await expect(again.locator("#invite-modal")).toBeVisible({ timeout: 60_000 });
  await again.fill("#invite-username", "gina2");
  await again.fill("#invite-password", "GinaPass123!");
  await again.fill("#invite-password2", "GinaPass123!");
  await again.click("#invite-accept");
  await expect(again.locator("#invite-err")).toContainText("not valid or has expired");

  // Bob (admin of Firm B) signs in, then opens the member link: accepts, switches firm, sees Studio A's projects
  const bob = await freshPage(browser);
  await signIn(bob, "bob", "BobPass123!");
  await expect.poll(() => projectNames(bob)).toEqual(["Bob's own"]);
  await bob.goto(memberLink.replace(/^https?:\/\/[^/]+/, BASE), { waitUntil: "domcontentloaded" });
  await expect(bob.locator("#invite-modal")).toContainText("bob", { timeout: 60_000 });
  await bob.click("#invite-accept");
  await expect(bob.locator("#invite-modal")).toContainText("Switch firm");
  await bob.click("#invite-done");
  await bob.waitForLoadState("domcontentloaded");
  await bob.click("#menu-user-btn");
  await expect(bob.locator("#firm-current-line")).toContainText("Firm B");
  await expect(bob.locator("#firm-current-line")).toContainText("(admin)");
  await bob.click("#switch-firm-btn");
  await expect(bob.locator("#firm-switch-modal .fa-firm")).toHaveCount(2);
  await bob.locator("#firm-switch-modal [data-firm]").click();
  await bob.waitForLoadState("domcontentloaded");
  await expect.poll(() => projectNames(bob), { timeout: 30_000 }).toEqual(["Shared tower", "Internal only"]);
  await bob.click("#menu-user-btn");
  await expect(bob.locator("#firm-current-line")).toContainText("Studio A");
  await expect(bob.locator("#firm-current-line")).toContainText("(editor)"); // the role in Studio A, not his home role
  await expect(bob.locator("#users-admin-btn")).toBeHidden();

  // Anna sees the accepted invitations, the guest and the member; she removes both
  await anna.click("#close-firm-btn");
  await openPeople(anna);
  await expect(anna.locator("#inv-list")).toContainText("accepted");
  await expect(anna.locator("#inv-list")).toContainText("Shared tower"); // project name, not its number
  await expect(anna.locator("#guests-list")).toContainText("gina");
  await expect(anna.locator("#members-list")).toContainText("bob");
  await expect(anna.locator("#members-list")).toContainText("Firm B");
  await anna.locator("#firm-people").scrollIntoViewIfNeeded();
  await anna.screenshot({ path: path.join(screensDir("firm_access_screens"), "firm_settings_people.png") });
  await anna.locator("#guests-list [data-guest]").click();
  await expect(anna.locator("#guests-list")).toContainText("No guests");
  await anna.locator("#members-list [data-member]").click();
  await expect(anna.locator("#members-list")).toContainText("Nobody from another firm");

  // Gina no longer sees the project; Bob is back in Firm B
  await guest.reload({ waitUntil: "domcontentloaded" });
  await expect.poll(() => projectNames(guest), { timeout: 30_000 }).toEqual([]);
  await expect(guest.locator("#project-select")).toContainText("No projects yet");
  await bob.reload({ waitUntil: "domcontentloaded" });
  await expect.poll(() => projectNames(bob), { timeout: 30_000 }).toEqual(["Bob's own"]);
});

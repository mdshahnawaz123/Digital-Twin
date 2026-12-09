/**
 * Handover pack (FAST suite, isolated test server, own project with sample A).
 * Project ▾ → 📦 Handover: attach a PDF to the element selected in 3D and one to a unit, filter, open, delete;
 * COBie and QR label downloads; a scanned QR label (…&handover=unit:<key> / el:<model>:<GlobalId>) opens the panel on
 * that unit / element and flies to it, also at phone size without sideways scrolling.
 */
import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE, screensDir } from "../helpers/env";

const shots = screensDir("handover_screens");

const PDF = Buffer.from("%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n");
let pid = 0;
let mid = 0;
let gid = "";
let UNIT = "";

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

async function open(page: Page, extra = "", size = { width: 1500, height: 900 }) {
  await page.setViewportSize(size);
  await page.goto(`${BASE}/?test=1&project=${pid}${extra}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => (window as any).__mtHandover && (window as any).__mt?.loadedModelCount >= 1, null, { timeout: 90_000 });
  await expect(page.locator("#load-progress-label")).toContainText("loaded", { timeout: 30_000 });
}

test.describe("Handover pack (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Handover project" }) })).id;
    const form = new FormData();
    form.append("file", new Blob([fs.readFileSync(files.A)]), path.basename(files.A));
    form.append("project_id", String(pid));
    expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(1);
    mid = (await api(`/api/projects/${pid}/models`))[0].id;
    await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
    const units = (await api(`/api/projects/${pid}/units`)).units;
    expect(units.length).toBeGreaterThan(0);
    UNIT = units.find((u: any) => /301/.test(u.unit_key))?.unit_key || units[0].unit_key;
    gid = (await api(`/api/models/${mid}/elements?ifc_type=IfcWall&limit=1`))[0].global_id;
  });

  test("attach to the selected element and to a unit; filter, open, COBie, QR labels, delete", async ({ page }) => {
    await open(page);
    await page.click("#menu-project-btn");
    await page.click("#toggle-handover-btn");
    await expect(page.locator("#handover-modal")).toBeVisible();
    await expect.poll(() => page.evaluate(() => (window as any).__mtHandover.loaded)).toBe(true);
    await expect(page.locator("#ho-tiles")).toContainText("0documents");
    await expect(page.locator("#ho-qr-warn")).toContainText("127.0.0.1"); // the test server's address is not reachable from phones

    // element selected in 3D
    await page.evaluate(([m, g]) => (window as any).__mtHandover.viewer().selectElement(m, g), [mid, gid] as const);
    await expect(page.locator("#ho-sel-name")).toContainText(gid);
    await page.setInputFiles("#ho-file", { name: "wall_warranty.pdf", mimeType: "application/pdf", buffer: PDF });
    await page.selectOption("#ho-type", "warranty");
    await page.click("#ho-upload");
    await expect(page.locator("#ho-status")).toHaveText("Uploaded.");
    // a unit
    await page.check('input[name="ho-link"][value="unit"]');
    await page.fill("#ho-unit", UNIT);
    await page.setInputFiles("#ho-file", { name: "unit_om_manual.pdf", mimeType: "application/pdf", buffer: PDF });
    await page.fill("#ho-title", "Kitchen O&M manual");
    await page.selectOption("#ho-type", "om_manual");
    await page.click("#ho-upload");
    await expect(page.locator("#ho-status")).toHaveText("Uploaded.");
    await expect(page.locator("#ho-list .ho-doc")).toHaveCount(2);
    await expect(page.locator("#ho-tiles")).toContainText("1 / ");
    await expect(page.locator("#ho-list")).toContainText(/^unit\b/i.test(UNIT) ? UNIT : `Unit ${UNIT}`);
    await expect(page.locator("#ho-list")).not.toContainText("Unit Unit");
    await page.screenshot({ path: path.join(shots, "handover_desktop.png") });

    await page.fill("#ho-filter", "kitchen");
    await expect(page.locator("#ho-list .ho-doc")).toHaveCount(1);
    await page.fill("#ho-filter", "");
    await page.selectOption("#ho-type-filter", "warranty");
    await expect(page.locator("#ho-list .ho-doc")).toHaveCount(1);
    await expect(page.locator("#ho-list")).toContainText("wall_warranty.pdf");
    await page.selectOption("#ho-type-filter", "");

    const href = await page.locator("#ho-list .ho-doc a", { hasText: "Open" }).first().getAttribute("href");
    const f = await fetch(`${BASE}${href}`);
    expect(f.headers.get("content-type")).toBe("application/pdf");
    expect(Buffer.from(await f.arrayBuffer()).equals(PDF)).toBe(true);

    const [cobie] = await Promise.all([page.waitForEvent("download"), page.click("#ho-cobie")]);
    expect(cobie.suggestedFilename()).toBe("COBie_Handover_project.xlsx");
    const xlsx = Buffer.concat(await (await cobie.createReadStream()).toArray());
    expect(xlsx.subarray(0, 2).toString()).toBe("PK");
    const [qr] = await Promise.all([page.waitForEvent("download"), page.click("#ho-qr-units")]);
    expect(Buffer.concat(await (await qr.createReadStream()).toArray()).subarray(0, 4).toString()).toBe("%PDF");

    // chip → shows the unit in 3D (no error), then delete the warranty
    await page.locator("#ho-list .ho-chip", { hasText: UNIT }).click();
    await page.locator("#ho-list .ho-doc", { hasText: "wall_warranty.pdf" }).locator("[data-del]").click();
    await expect(page.locator("#ho-list .ho-doc")).toHaveCount(1);
    await page.click("#close-handover-btn");
    await expect(page.locator("#handover-modal")).toBeHidden();
  });

  test("a scanned unit label on a phone opens that unit's documents and flies there", async ({ page }) => {
    await open(page, `&handover=${encodeURIComponent(`unit:${UNIT}`)}`, { width: 390, height: 844 });
    await expect(page.locator("#handover-modal")).toBeVisible({ timeout: 30_000 });
    await expect(page.locator("#ho-focus")).toContainText(UNIT);
    await expect(page.locator("#ho-list .ho-doc")).toHaveCount(1);
    await expect(page.locator("#ho-list")).toContainText("Kitchen O&M manual");
    await expect.poll(() => page.evaluate(() => (window as any).__mtHandover.flown), { timeout: 60_000 }).toBe(true);
    const sideways = await page.evaluate(() => document.querySelector(".ho-body")!.scrollWidth - document.querySelector(".ho-body")!.clientWidth);
    expect(sideways).toBeLessThanOrEqual(1);
    const card = await page.locator(".ho-card").boundingBox();
    expect(card!.width).toBeGreaterThanOrEqual(388); // full width on a phone
    await page.screenshot({ path: path.join(shots, "handover_phone_unit_label.png") });
    await page.click("#ho-clear-focus");
    await expect(page.locator("#ho-focus")).toBeHidden();
  });

  test("a scanned equipment label selects that element", async ({ page }) => {
    // attach a document to the element again, through the API, then open its label link
    const form = new FormData();
    form.append("file", new Blob([PDF]), "datasheet.pdf");
    form.append("doc_type", "datasheet");
    form.append("links", JSON.stringify([{ kind: "element", model_id: mid, global_id: gid }]));
    expect((await fetch(`${BASE}/api/projects/${pid}/handover/documents`, { method: "POST", body: form })).status).toBe(201);
    await open(page, `&handover=el:${mid}:${gid}`);
    await expect(page.locator("#ho-focus")).toBeVisible({ timeout: 30_000 });
    await expect(page.locator("#ho-list .ho-doc")).toHaveCount(1);
    await expect(page.locator("#ho-list")).toContainText("datasheet.pdf");
    await expect.poll(() => page.evaluate(() => (window as any).__mtHandover.flown), { timeout: 60_000 }).toBe(true);
    expect(await page.evaluate(() => (window as any).__mtHandover.selection?.global_id)).toBe(gid);
  });
});

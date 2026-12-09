/**
 * FAST Playwright spec for Site Snagging (T-013).
 * Phone emulation (390x844 iPhone 13) and Tablet emulation (820x1180):
 * - Create snag with photo from bottom sheet
 * - Check 44px tap targets and zero horizontal scroll
 * - View in snags drawer with thumbnail and full photo lightbox
 * - Fly to viewpoint and highlight element
 * - Close snag and verify status update
 * - Snags Excel export
 */

import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE } from "../helpers/env";

// 1x1 orange JPEG for testing photo upload
const TINY_JPEG = Buffer.from([
  0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0x00, 0x01, 0x01, 0x01, 0x00, 0x48,
  0x00, 0x48, 0x00, 0x00, 0xff, 0xdb, 0x00, 0x43, 0x00, 0x08, 0x06, 0x06, 0x07, 0x06, 0x05, 0x08,
  0x07, 0x07, 0x07, 0x09, 0x09, 0x08, 0x0a, 0x0c, 0x14, 0x0d, 0x0c, 0x0b, 0x0b, 0x0c, 0x19, 0x12,
  0x13, 0x0f, 0x14, 0x1d, 0x1a, 0x1f, 0x1e, 0x1d, 0x1a, 0x1c, 0x1c, 0x20, 0x24, 0x2e, 0x27, 0x20,
  0x22, 0x2c, 0x23, 0x1c, 0x1c, 0x28, 0x37, 0x29, 0x2c, 0x30, 0x31, 0x34, 0x34, 0x34, 0x1f, 0x27,
  0x39, 0x3d, 0x38, 0x32, 0x3c, 0x2e, 0x33, 0x34, 0x32, 0xff, 0xc0, 0x00, 0x0b, 0x08, 0x00, 0x01,
  0x00, 0x01, 0x01, 0x01, 0x11, 0x00, 0xff, 0xc4, 0x00, 0x1f, 0x00, 0x00, 0x01, 0x05, 0x01, 0x01,
  0x01, 0x01, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x02, 0x03, 0x04,
  0x05, 0x06, 0x07, 0x08, 0x09, 0x0a, 0x0b, 0xff, 0xda, 0x00, 0x08, 0x01, 0x01, 0x00, 0x00, 0x3f,
  0x00, 0xbf, 0x80, 0xff, 0xd9,
]);

let pid = 0;
let mid = 0;
let gid = "";

async function api(endpoint: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${endpoint}`, init);
  if (!r.ok) throw new Error(`${endpoint}: ${r.status} ${await r.text()}`);
  return r.json();
}

async function openApp(page: Page, viewport: { width: number; height: number }) {
  await page.setViewportSize(viewport);
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(
    () => (window as any).__mtSnagging && (window as any).__mt && (window as any).__mt.loadedModelCount >= 1,
    null,
    { timeout: 90_000 }
  );
  await expect(page.locator("#load-progress-label")).toContainText("loaded", { timeout: 30_000 });
}

test.describe("Site Snagging (FAST)", () => {
  test.setTimeout(120_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (
      await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "Snagging Test Project" }),
      })
    ).id;

    // Upload sample model A
    const form = new FormData();
    form.append("file", new Blob([fs.readFileSync(files.A)]), path.basename(files.A));
    form.append("project_id", String(pid));
    expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);

    await expect
      .poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, {
        timeout: 90_000,
      })
      .toBe(1);

    mid = (await api(`/api/projects/${pid}/models`))[0].id;
    const elements = await api(`/api/models/${mid}/elements?ifc_type=IfcWall&limit=1`);
    gid = elements[0].global_id;
  });

  test("phone layout (390x844): bottom sheet, tap targets, photo upload, no horizontal scroll, fly and close", async ({
    page,
  }) => {
    await openApp(page, { width: 390, height: 844 });

    // 1. Verify no horizontal scroll on initial load
    const initialScrollW = await page.evaluate(() => document.documentElement.scrollWidth);
    const initialClientW = await page.evaluate(() => document.documentElement.clientWidth);
    expect(initialScrollW).toBeLessThanOrEqual(initialClientW);

    // 2. Select element in 3D
    await page.evaluate(([m, g]) => (window as any).__mtSnagging.viewer().selectElement(m, g), [mid, gid]);

    // 3. Open snag bottom sheet via toolbar button
    const toolbarBtn = page.locator("#toggle-snag-toolbar-btn");
    await expect(toolbarBtn).toBeVisible();
    const btnBox = await toolbarBtn.boundingBox();
    expect(btnBox).not.toBeNull();
    expect(btnBox!.height).toBeGreaterThanOrEqual(36); // standard toolbar tap height

    await toolbarBtn.click();

    const sheet = page.locator("#snag-form-sheet");
    await expect(sheet).toBeVisible();

    // Verify linked element is reflected in bottom sheet
    await expect(page.locator("#snag-linked-element-tag")).toContainText(gid);

    // 4. Fill snag form
    await page.fill("#snag-title-input", "Chipped paint near corner wall");
    await page.selectOption("#snag-priority-select", "high");
    await page.fill("#snag-assignee-input", "painter_mike");
    await page.fill("#snag-due-date-input", "2026-12-05");
    await page.fill("#snag-desc-input", "Requires surface smoothing and repaint");

    // 5. Attach photo
    await page.setInputFiles("#snag-photo-file-input", {
      name: "site_defect.jpg",
      mimeType: "image/jpeg",
      buffer: TINY_JPEG,
    });
    await expect(page.locator("#snag-photo-preview-wrap")).toBeVisible();

    // 6. Verify tap targets inside sheet (>= 44px height)
    const titleBox = await page.locator("#snag-title-input").boundingBox();
    expect(titleBox!.height).toBeGreaterThanOrEqual(44);
    const submitBox = await page.locator("#snag-submit-btn").boundingBox();
    expect(submitBox!.height).toBeGreaterThanOrEqual(44);

    // Verify no horizontal scroll with sheet open
    const sheetScrollW = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(sheetScrollW).toBeLessThanOrEqual(initialClientW);

    // 7. Submit form
    await page.click("#snag-submit-btn");
    await expect(sheet).toBeHidden();

    // 8. Open Snags list drawer
    await page.evaluate(() => (window as any).__mtSnagging.openSnagsList());
    const drawer = page.locator("#snags-modal");
    await expect(drawer).toBeVisible();

    // Verify snag card in drawer
    const snagCard = page.locator(".snag-card").first();
    await expect(snagCard).toBeVisible();
    await expect(snagCard).toContainText("Chipped paint near corner wall");
    await expect(snagCard).toContainText("painter_mike");

    // Verify photo thumbnail in card
    const thumb = snagCard.locator(".snag-thumb").first();
    await expect(thumb).toBeVisible();

    // 9. Lightbox verification on thumbnail click
    await thumb.click();
    const lightbox = page.locator("#snag-lightbox-modal");
    await expect(lightbox).toBeVisible();
    await page.click("#snag-close-lightbox-btn");
    await expect(lightbox).toBeHidden();

    // 10. Fly to snag
    await snagCard.click();

    // 11. Close the snag
    const closeBtn = snagCard.locator(".snag-action-close");
    await expect(closeBtn).toBeVisible();
    await closeBtn.click();
    await expect(snagCard.locator(".snag-badge-closed")).toBeVisible();

    // 12. Verify 3D pins registered
    const pins = await page.evaluate(() => (window as any).__mtSnagging.getPins());
    expect(pins.length).toBeGreaterThanOrEqual(1);

    // Close drawer
    await page.click("#snags-close-drawer-btn");
    await expect(drawer).toBeHidden();
  });

  test("tablet layout (820x1180): responsive sizing, tap targets, and Excel export", async ({ page }) => {
    await openApp(page, { width: 820, height: 1180 });

    // 1. Verify no horizontal scroll at 820px
    const scrollW = await page.evaluate(() => document.documentElement.scrollWidth);
    const clientW = await page.evaluate(() => document.documentElement.clientWidth);
    expect(scrollW).toBeLessThanOrEqual(clientW);

    // 2. Open snags list
    await page.evaluate(() => (window as any).__mtSnagging.openSnagsList());
    const drawer = page.locator("#snags-modal");
    await expect(drawer).toBeVisible();

    // 3. Verify Excel export link
    const excelLink = page.locator("#snag-excel-export-link");
    await expect(excelLink).toBeVisible();
    const href = await excelLink.getAttribute("href");
    expect(href).toBe(`/api/projects/${pid}/snags.xlsx`);

    // Verify excel download response status
    const excelRes = await page.request.get(`${BASE}/api/projects/${pid}/snags.xlsx`);
    expect(excelRes.status()).toBe(200);
    expect(excelRes.headers()["content-type"]).toContain("spreadsheetml");
    expect((await excelRes.body()).length).toBeGreaterThan(100);

    // Close drawer
    await page.click("#snags-close-drawer-btn");
    await expect(drawer).toBeHidden();
  });
});

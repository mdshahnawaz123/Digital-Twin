/**
 * Industry features of 2026-12-08 (FAST suite, isolated test server, own project with sample A):
 * ISO 19650 status on a model and in the register, IDS check of the models, Facility management register with a
 * service and a ticket, Navisworks clash import into Issues, and fragments following the camera after the
 * perspective / orthographic switch.
 */
import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE, screensDir } from "../helpers/env";

const shots = screensDir("industry_features_screens");
let pid = 0;
let mid = 0;
let wallGid = "";

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

async function open(page: Page) {
  await page.setViewportSize({ width: 1500, height: 900 });
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => (window as any).__mt?.loadedModelCount >= 1, null, { timeout: 90_000 });
  await expect(page.locator("#load-progress-label")).toContainText("loaded", { timeout: 30_000 });
}

async function menu(page: Page, id: string) {
  await page.click("#menu-project-btn");
  await page.click(`#${id}`);
}

const IDS = `<?xml version="1.0" encoding="UTF-8"?><ids xmlns="http://standards.buildingsmart.org/IDS" xmlns:xs="http://www.w3.org/2001/XMLSchema">
<info><title>Client EIR (test)</title></info><specifications>
<specification name="Walls are named" ifcVersion="IFC4"><applicability minOccurs="0" maxOccurs="unbounded"><entity><name><simpleValue>IFCWALL</simpleValue></name></entity></applicability>
<requirements><attribute><name><simpleValue>Name</simpleValue></name></attribute></requirements></specification>
<specification name="Walls have a fire rating" ifcVersion="IFC4"><applicability minOccurs="0" maxOccurs="unbounded"><entity><name><simpleValue>IFCWALL</simpleValue></name></entity></applicability>
<requirements><property><propertySet><simpleValue>Pset_WallCommon</simpleValue></propertySet><baseName><simpleValue>FireRatingXYZ</simpleValue></baseName></property></requirements></specification>
</specifications></ids>`;

test.describe("Industry features (FAST)", () => {
  test.setTimeout(140_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Industry features" }) })).id;
    const form = new FormData();
    form.append("file", new Blob([fs.readFileSync(files.A)]), path.basename(files.A));
    form.append("project_id", String(pid));
    expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(1);
    mid = (await api(`/api/projects/${pid}/models`))[0].id;
    wallGid = (await api(`/api/models/${mid}/elements?ifc_type=IfcWall&limit=1`))[0].global_id;
  });

  test("ISO 19650 status, IDS, facility management, clash import, camera rebind", async ({ page }) => {
    await open(page);

    // ISO 19650: set S2 · P01 on the model card chip
    await page.click(`#info-status-${mid}`);
    await expect(page.locator("#info-status-dialog")).toBeVisible();
    await expect(page.locator('#is-code option[value="A"]')).toBeEnabled(); // sign-in off: admin
    await page.selectOption("#is-code", "S2");
    await page.fill("#is-rev", "P01");
    await page.fill("#is-note", "for the design team");
    await page.click("#is-save");
    await expect(page.locator(`#info-status-${mid}`)).toHaveText("S2 · P01");
    await menu(page, "toggle-info-status-btn");
    await expect(page.locator("#isr-items")).toContainText("Suitable for information");
    await expect(page.locator("#isr-history")).toContainText("not set → S2");
    await page.screenshot({ path: path.join(shots, "info_status_register.png") });
    await page.locator("#info-status-modal [data-close]").click();

    // IDS: upload and check
    await menu(page, "toggle-ids-btn");
    await page.setInputFiles("#ids-file", { name: "eir.ids", mimeType: "application/xml", buffer: Buffer.from(IDS) });
    await page.click("#ids-upload");
    await expect(page.locator("#ids-msg")).toContainText("2 specification(s)");
    await expect(page.locator("#ids-report")).toContainText("Walls are named");
    await expect(page.locator('#ids-report details[data-status="pass"]')).toHaveCount(1);
    await expect(page.locator('#ids-report details[data-status="fail"]')).toContainText("property missing");
    await page.screenshot({ path: path.join(shots, "ids_report.png") });
    // the reference check (IfcTester on the IFC file)
    await page.locator("[data-ref]").first().click();
    await expect(page.locator("#ids-report")).toContainText("Checked with IfcTester", { timeout: 60_000 });
    await expect(page.locator('#ids-report details[data-status="fail"]')).toContainText("Walls have a fire rating");
    await page.locator("#ids-modal [data-close]").click();

    // Facility management: the sample has no equipment, doors or windows (no COBie components), so the register is empty
    await menu(page, "toggle-fm-btn");
    await expect(page.locator("#fm-tiles")).toContainText("0Assets");
    await expect(page.locator("#fm-list")).toContainText("No managed assets match");
    await expect(page.locator("#fm-xlsx")).toHaveAttribute("href", `/api/projects/${pid}/fm/assets.xlsx`);
    await page.locator("#fm-modal [data-close]").click();

    // Clash import into Issues
    {
      const xml = `<?xml version="1.0"?><exchange><batchtest><clashtests><clashtest name="Walls vs MEP"><clashresults>
        <clashresult name="Clash1" guid="0b5d3c1e-2222-4c3c-8d4e-000000000001" distance="-0.08"><resultstatus>New</resultstatus>
        <clashobjects><clashobject><smarttags><smarttag><name>IfcGUID</name><value>${wallGid}</value></smarttag></smarttags></clashobject></clashobjects>
        </clashresult></clashresults></clashtest></clashtests></batchtest></exchange>`;
      await menu(page, "toggle-issues-btn");
      await page.setInputFiles("#import-clashes-input", { name: "clashes.xml", mimeType: "application/xml", buffer: Buffer.from(xml) });
      await expect.poll(async () => (await api(`/api/projects/${pid}/issues`)).filter((i: any) => i.topic_type === "Clash").length).toBe(1);
      const issue = (await api(`/api/projects/${pid}/issues`)).find((i: any) => i.topic_type === "Clash");
      expect(issue.linked_elements[0].global_id).toBe(wallGid);
    }

    // fragments follow the new camera after the projection switch
    await page.evaluate(() => (window as any).__mt.toggleProjection());
    const rb = await page.evaluate(() => (window as any).__mt.lastCameraRebind());
    expect(rb.models).toBeGreaterThanOrEqual(1);
    expect(rb.camera).toBe("OrthographicCamera");
    await page.evaluate(() => (window as any).__mt.toggleProjection());
    expect((await page.evaluate(() => (window as any).__mt.lastCameraRebind())).camera).toBe("PerspectiveCamera");
  });
});

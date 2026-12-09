/**
 * V2 Revision change report (FAST suite, isolated test server, own project with sample A).
 * Flow as on site: statuses imported, 📌 baseline set in the UI, a revised IFC uploaded through the normal upload path
 * (parent_model_id; room "Unit 302" deleted, "Unit 101" area changed), then the report: model revised, unit changes,
 * sold / reserved units flagged, Excel and PDF downloads.
 */
import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { BASE, resolvePython } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

let pid = 0;
let m1 = 0;
let revPath = "";

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

test.describe("V2 Revision change report (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "V2 revision project" }) })).id;
    const form = new FormData();
    form.append("file", new Blob([fs.readFileSync(files.A)]), "V2-BLD-A.ifc");
    form.append("project_id", String(pid));
    expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(1);
    m1 = (await api(`/api/projects/${pid}/models`))[0].id;
    await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
    const c = new FormData();
    c.append("file", new Blob([Buffer.from("unit_key,status\nUnit 302,sold\nUnit 101,reserved\nUnit 201,available\n")]), "c.csv");
    expect((await api(`/api/projects/${pid}/commercial/import?mode=commit`, { method: "POST", body: c })).status).toBe("committed");
    // revision 2 of the same file: room "Unit 302" deleted, "Unit 101" net/gross area 150 m²
    revPath = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "mt_v2_")), "V2-BLD-A.ifc");
    execFileSync(resolvePython(), ["-c", `
import sys, ifcopenshell, ifcopenshell.api
f = ifcopenshell.open(sys.argv[1])
for sp in f.by_type("IfcSpace"):
    if sp.Name == "Unit 302":
        ifcopenshell.api.run("root.remove_product", f, product=sp)
    elif sp.Name == "Unit 101":
        for rel in sp.IsDefinedBy or []:
            p = getattr(rel, "RelatingPropertyDefinition", None)
            if p is not None and p.is_a("IfcPropertySet") and p.Name == "Pset_SpaceCommon":
                ifcopenshell.api.run("pset.edit_pset", f, pset=p, properties={"NetFloorArea": 150.0, "GrossFloorArea": 150.0})
f.write(sys.argv[2])`, files.A, revPath]);
  });

  test("empty state → 📌 baseline → revised upload → report flags the sold and reserved units; Excel and PDF", async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mt && (window as any).__mt.loadedModelCount >= 1, null, { timeout: 90_000 });
    const openReport = async () => {
      await openMenuFor(page, "#toggle-revision-menu-btn");
      await page.click("#toggle-revision-menu-btn");
      await expect(page.locator("#revision-modal")).toBeVisible();
      await page.waitForFunction(() => (window as any).__mtRevision?.loaded, null, { timeout: 60_000 });
    };
    // the upload already saved an automatic snapshot; the baseline is set on purpose before the design team's re-export
    await openReport();
    await page.click("#rev-baseline-btn");
    await expect(page.locator("#rev-status")).toContainText(/Baseline saved|baseline set/i);
    await page.waitForFunction(() => (window as any).__mtRevision?.loaded);
    await expect(page.locator("#rev-sold-count")).toHaveText("0"); // baseline vs now: nothing changed yet
    await page.click("#close-revision-btn");

    // the revised file comes back from the design team
    const form = new FormData();
    form.append("file", new Blob([fs.readFileSync(revPath)]), "V2-BLD-A.ifc");
    form.append("project_id", String(pid));
    form.append("parent_model_id", String(m1));
    expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    await expect.poll(async () => (await api(`/api/projects/${pid}/revisions/snapshots`)).snapshots.length, { timeout: 120_000 }).toBeGreaterThanOrEqual(3);

    await openReport();
    const rep = await page.evaluate(() => (window as any).__mtRevision.report);
    console.log(`[V2] models ${JSON.stringify(rep.models.map((m: any) => [m.change, m.details]))}; units ${JSON.stringify(rep.units_summary)}; sold affected ${rep.sold_affected.map((u: any) => u.unit_key)}`);
    await expect(page.locator("#rev-sold-count")).toHaveText("2");
    await expect(page.locator('#rev-units tr[data-unit="Unit 302"]')).toContainText("removed");
    await expect(page.locator('#rev-units tr[data-unit="Unit 302"]')).toHaveClass(/warn/);
    await expect(page.locator('#rev-units tr[data-unit="Unit 101"]')).toContainText("150");
    await expect(page.locator(".rev-sec").filter({ hasText: "Models" })).toContainText("new revision v1 → v2");
    expect(await page.locator("#revision-modal").innerText()).not.toMatch(/price|AED|1,?000,?000/i);

    const [x] = await Promise.all([page.waitForEvent("download"), page.click("#rev-xlsx")]);
    expect(x.suggestedFilename()).toBe("V2_revision_project_revision_report.xlsx");
    const [p] = await Promise.all([page.waitForEvent("download"), page.click("#rev-pdf")]);
    expect(p.suggestedFilename()).toBe("V2_revision_project_revision_report.pdf");
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_v2dl_"));
    await p.saveAs(path.join(dir, "r.pdf"));
    expect(fs.readFileSync(path.join(dir, "r.pdf")).subarray(0, 4).toString()).toBe("%PDF");
    fs.rmSync(dir, { recursive: true, force: true });
  });
});

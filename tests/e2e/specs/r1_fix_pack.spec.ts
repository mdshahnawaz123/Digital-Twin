/**
 * R1 Revit fix pack (FAST suite, isolated test server, own project). Building R1-BLD-A as two files (sample A and B),
 * the second placed 1.2 km off; sample A's rooms lose their areas in the TEST database (unbounded-room rule).
 * Checked in the UI: counts = API, filter chips, Show in 3D selects the rooms, BCF + Excel downloads,
 * Record check, then fixing the placement shows "1 fixed".
 */
import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { BASE, E2E_DATA_DIR, resolvePython } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

let pid = 0;
const ids: Record<string, number> = {};

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

async function place(id: number, x: number) {
  await api(`/api/models/${id}/placement`, { method: "PATCH", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ place_x: x, place_y: 10, place_z: 0, place_rot_deg: 0 }) });
}

async function openHealth(page: Page) {
  await openMenuFor(page, "#toggle-health-menu-btn");
  await page.click("#toggle-health-menu-btn");
  await expect(page.locator("#health-modal")).toBeVisible();
  await page.waitForFunction(() => (window as any).__mtFixPack?.loaded, null, { timeout: 60_000 });
}

test.describe("R1 Revit fix pack (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "R1 fix project" }) })).id;
    for (const [k, name] of [["A", "R1-BLD-A-0000001.ifc"], ["B", "R1-BLD-A-0000002.ifc"]]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), name);
      form.append("project_id", String(pid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(2);
    // ensure post-upload background snapshot has completed before modifying placements
    await expect.poll(async () => {
      const fp = await api(`/api/projects/${pid}/fix-pack`);
      return fp.compare?.baseline?.reason || "";
    }, { timeout: 30_000 }).toContain("upload R1-BLD-A-0000002.ifc");
    for (const m of await api(`/api/projects/${pid}/models`)) ids[m.filename] = m.id;
    await place(ids["R1-BLD-A-0000001.ifc"], 10);
    await place(ids["R1-BLD-A-0000002.ifc"], 1210);
    // plant "rooms without area" in the TEST database only (isolated temp data dir of the FAST server)
    const db = path.join(E2E_DATA_DIR, "db", "masterplan.sqlite");
    expect(fs.existsSync(db)).toBe(true);
    execFileSync(resolvePython(), ["-c", `
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); mid = int(sys.argv[2])
g = [r[0] for r in c.execute("select global_id from elements where model_id=? and ifc_type='IfcSpace'", (mid,))]
c.execute("delete from property where model_id=? and name in ('Area','NetFloorArea','GrossFloorArea') and global_id in (%s)" % ",".join("?"*len(g)), [mid, *g])
c.commit()`, db, String(ids["R1-BLD-A-0000001.ifc"])]);
    await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
  });

  test("Data Health shows the fix pack: counts, filter, Show in 3D, downloads, before/after", async ({ page }) => {
    const d = await api(`/api/projects/${pid}/fix-pack`);
    expect(d.summary.by_category.misplaced_model).toBe(1);
    expect(d.summary.by_category.unbounded_room).toBeGreaterThan(0);

    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mt && (window as any).__mt.loadedModelCount >= 2, null, { timeout: 90_000 });
    await openHealth(page);
    await expect(page.locator("#fixpack-total")).toHaveText(String(d.summary.total));
    for (const [k, n] of Object.entries(d.summary.by_category)) await expect(page.locator(`[data-count="${k}"]`)).toHaveText(String(n));
    // each upload records a check automatically (here before the problems were planted: all of them are "new")
    await expect(page.locator(".fixpack-head")).toContainText("Since the last check (upload R1-BLD-A-0000002.ifc");
    await expect(page.locator(".fixpack-head")).toContainText(`${d.summary.total} new`);

    // filter: only the misplaced file
    await page.click('.fixpack-chip[data-cat="misplaced_model"]');
    await expect(page.locator(".fixpack-item")).toHaveCount(1);
    await expect(page.locator(".fixpack-item")).toContainText("R1-BLD-A-0000002.ifc");
    await page.click('.fixpack-chip[data-cat="misplaced_model"]');
    await expect(page.locator(".fixpack-item")).toHaveCount(d.summary.total);

    // Show in 3D on a room issue selects its rooms
    const room = d.issues.find((i: any) => i.category === "unbounded_room");
    await page.locator(`.fixpack-item[data-id="${room.id}"] .fixpack-show`).click();
    await expect(page.locator("#fixpack-status")).toContainText(`${room.elements.length} element(s)`);

    // downloads
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_r1_"));
    const [bcf] = await Promise.all([page.waitForEvent("download"), page.click("#fixpack-bcf-btn")]);
    expect(bcf.suggestedFilename()).toBe("R1_fix_project_fix_pack.bcfzip");
    await bcf.saveAs(path.join(dir, "f.bcfzip"));
    const [xl] = await Promise.all([page.waitForEvent("download"), page.click("#fixpack-excel-btn")]);
    expect(xl.suggestedFilename()).toBe("R1_fix_project_fix_pack.xlsx");
    await xl.saveAs(path.join(dir, "f.xlsx"));
    const out = execFileSync(resolvePython(), ["-c", `
import sys, zipfile, openpyxl
z = zipfile.ZipFile(sys.argv[1]); wb = openpyxl.load_workbook(sys.argv[2])
print(sum(1 for n in z.namelist() if n.endswith("markup.bcf")), wb["Issues"].max_row - 1)`, path.join(dir, "f.bcfzip"), path.join(dir, "f.xlsx")], { encoding: "utf-8" });
    expect(out.trim()).toBe(`${d.summary.total} ${d.summary.total}`);

    // record a check, fix the coordinates (re-export), reopen: 1 fixed
    await page.click("#fixpack-snapshot-btn");
    await expect(page.locator(".fixpack-head")).toContainText("0 fixed");
    await place(ids["R1-BLD-A-0000002.ifc"], 10);
    await page.click("#close-health-btn");
    await openHealth(page);
    await expect(page.locator(".fixpack-head")).toContainText("1 fixed");
    await expect(page.locator('[data-count="misplaced_model"]')).toHaveText("0");
    fs.rmSync(dir, { recursive: true, force: true });
  });
});

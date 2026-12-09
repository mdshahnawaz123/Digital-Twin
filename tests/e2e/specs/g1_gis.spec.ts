/**
 * G1 "Export for GIS / ArcGIS" (FAST suite, isolated test server, own project with sample A).
 * The UI downloads a zip; Python (GDAL via pyogrio, PROJ via pyproj) then reads it like ArcGIS/QGIS would.
 * Layer contents, areas, CRS and viewer price masking are covered in backend/tests/test_g1_gis_export.py.
 */
import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { BASE, resolvePython } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

let pid = 0;

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

test.describe("G1 GIS export (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "G1 gis project" }) })).id;
    const form = new FormData();
    form.append("file", new Blob([fs.readFileSync(files.A)]), path.basename(files.A));
    form.append("project_id", String(pid));
    expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(1);
    await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
  });

  test("Data menu → Export for GIS downloads a zip that GDAL/PROJ read as EPSG:3997 with 4 layers", async ({ page }) => {
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mt && (window as any).__mt.loadedModelCount >= 1, null, { timeout: 90_000 });

    await openMenuFor(page, "#export-gis-btn");
    await page.click("#export-gis-btn");
    await expect(page.locator("#gis-modal")).toBeVisible();

    // a wrong code is refused with a clear message, no download
    await page.fill("#gis-epsg-input", "999999");
    await page.click("#gis-download-btn");
    await expect(page.locator("#gis-status")).toContainText(/Unknown EPSG/i, { timeout: 30_000 });

    await page.fill("#gis-epsg-input", "3997");
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 90_000 }), page.click("#gis-download-btn")]);
    expect(dl.suggestedFilename()).toMatch(/^G1_gis_project_GIS_EPSG3997\.zip$/);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_g1_"));
    const zip = path.join(dir, "pkg.zip");
    await dl.saveAs(zip);
    await expect(page.locator("#gis-status")).toContainText("Downloaded");

    const out = execFileSync(resolvePython(), ["-c", `
import json, sys, zipfile, tempfile, pyogrio
from pyproj import CRS
z = zipfile.ZipFile(sys.argv[1]); d = tempfile.mkdtemp(); z.extract("masterplan.gpkg", d)
g = d + "/masterplan.gpkg"
print(json.dumps({"names": sorted(z.namelist()),
  "layers": sorted(n for n, _ in pyogrio.list_layers(g)),
  "crs": pyogrio.read_info(g, layer="units")["crs"],
  "units": pyogrio.read_info(g, layer="units")["features"],
  "prj_ok": CRS.from_wkt(z.read("ifc/sample_building_a.prj").decode()).equals(CRS.from_epsg(3997), ignore_axis_order=True)}))
`, zip], { encoding: "utf-8" });
    const r = JSON.parse(out.trim().split("\n").pop()!);
    expect(r.names).toEqual(expect.arrayContaining(["masterplan.gpkg", "README.txt", "manifest.json", "ifc/sample_building_a.ifc", "ifc/sample_building_a.prj", "ifc/sample_building_a.wld3"]));
    expect(r.layers).toEqual(["buildings", "rooms", "storeys", "units"]);
    expect(r.crs).toBe("EPSG:3997");
    expect(r.units).toBeGreaterThanOrEqual(6);
    expect(r.prj_ok).toBe(true);
    fs.rmSync(dir, { recursive: true, force: true });
  });
});

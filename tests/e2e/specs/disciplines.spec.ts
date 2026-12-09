/**
 * Model list grouped by discipline (FAST suite, isolated test server, sign-in off).
 * Two samples uploaded under ISO 19650 style names (…-AR-… and …-ST-…): the list shows an Architecture and a Structure
 * heading in that order, each with a show/hide box for the whole discipline; "Discipline" is a schedule field.
 * Code detection: backend/tests/test_disciplines.py.
 */
import { test, expect } from "@playwright/test";
import fs from "node:fs";
import { BASE } from "../helpers/env";

let pid = 0;

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

test.describe("Disciplines (FAST)", () => {
  test.setTimeout(150_000);
  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "Discipline project" }) })).id;
    // structure first, so the order on screen proves the sorting
    for (const [k, name] of [["B", "T1-MDL-BLK01-ST-0000101.ifc"], ["A", "T1-MDL-BLK01-AR-0000101.ifc"]]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), name);
      form.append("project_id", String(pid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(2);
  });

  test("model list grouped by discipline with a show/hide box per discipline", async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await expect.poll(() => page.evaluate(() => ((window as any).__mt?.models || []).length), { timeout: 90_000 }).toBe(2);
    const models = await api(`/api/projects/${pid}/models`);
    expect(models.map((m: any) => m.discipline).sort()).toEqual(["Architecture", "Structure"]);
    const heads = page.locator(".model-disc-header");
    await expect(heads).toHaveCount(2);
    await expect(heads.nth(0)).toContainText("Architecture");
    await expect(heads.nth(1)).toContainText("Structure");
    // hide the whole Structure discipline, then show it again
    const st = models.find((m: any) => m.discipline === "Structure");
    await expect(page.locator(`#vis-model-${st.id}`)).toBeChecked();
    await heads.nth(1).locator(".model-disc-vis").uncheck();
    await expect(page.locator(`#vis-model-${st.id}`)).not.toBeChecked();
    await heads.nth(1).locator(".model-disc-vis").check();
    await expect(page.locator(`#vis-model-${st.id}`)).toBeChecked();
    // Discipline is a schedule / board field
    const fields = await api(`/api/projects/${pid}/schedules/fields?category=${encodeURIComponent("ifc:IfcWall")}`);
    expect(fields.some((f: any) => f.id === "b:discipline")).toBe(true);
  });
});

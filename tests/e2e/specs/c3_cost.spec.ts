/**
 * C3 5D cost (FAST suite, isolated test server, own project with samples A + B).
 * UI: empty state → template download (model quantities) → preview (nothing saved) → import → total = API, cost by
 * building, cash-flow chart from the 4D programme, Excel export. Roles and cost maths: backend/tests/test_c3_cost.py.
 */
import { test, expect } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { BASE } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

let pid = 0;
// the sample rate sheet in docs/samples (indicative AED rates by IFC class) — the same file the owner uses to try 5D
const RATE_SHEET = path.resolve(__dirname, "../../../docs/samples/sample_rate_sheet_AED.xlsx");

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

test.describe("C3 5D cost (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "C3 cost project" }) })).id;
    for (const k of ["A", "B"]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), path.basename(files[k]));
      form.append("project_id", String(pid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(2);
    // a 4D programme (building x category, 3 months each, staggered; first half done) for the cash flow
    const rows = ["Activity ID,Building,Level,Category,Planned Start,Planned Finish,Actual Start,Actual Finish,% Complete"];
    let i = 0;
    for (const b of ["sample_building_a", "sample_building_b"]) for (const c of ["Structure", "Walls"]) {
      const ps = new Date(Date.UTC(2027, i * 2, 1)), pf = new Date(Date.UTC(2027, i * 2 + 3, 0));
      const done = i < 2;
      const iso = (d: Date) => d.toISOString().slice(0, 10);
      rows.push([`A${i + 1}`, b, "", c, iso(ps), iso(pf), done ? iso(ps) : "", done ? iso(new Date(pf.getTime() + 20 * 864e5)) : "", done ? 100 : ""].join(","));
      i++;
    }
    const pf = new FormData();
    pf.append("file", new Blob([Buffer.from(rows.join("\n") + "\n")]), "p.csv");
    expect((await api(`/api/projects/${pid}/programme/import?mode=commit&data_date=2027-06-15`, { method: "POST", body: pf })).status).toBe("committed");
    expect(fs.existsSync(RATE_SHEET)).toBe(true);
  });

  test("template → preview → import → totals, by building, cash flow chart, Excel", async ({ page }) => {
    await page.setViewportSize({ width: 1500, height: 900 });
    await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => (window as any).__mt && (window as any).__mt.loadedModelCount >= 2, null, { timeout: 90_000 });
    await openMenuFor(page, "#toggle-cost-menu-btn");
    await page.click("#toggle-cost-menu-btn");
    await page.waitForFunction(() => (window as any).__mtCost?.loaded, null, { timeout: 60_000 });
    await expect(page.locator("#cost-content")).toContainText("No rate sheet yet");

    const [t] = await Promise.all([page.waitForEvent("download"), page.click("#cost-template-link")]);
    expect(t.suggestedFilename()).toBe("C3_cost_project_rate_sheet_template.xlsx");

    await page.setInputFiles("#cost-file-input", RATE_SHEET);
    await page.click("#cost-preview-btn");
    await expect(page.locator("#cost-status")).toContainText("Preview (nothing saved): 17 rate lines");
    await expect(page.locator("#cost-status")).toContainText("0 row errors");
    expect((await api(`/api/projects/${pid}/cost`)).imported).toBe(false);
    await page.click("#cost-commit-btn");
    await page.waitForFunction(() => (window as any).__mtCost?.loaded && (window as any).__mtCost.summary?.imported, null, { timeout: 60_000 });

    const s = await api(`/api/projects/${pid}/cost`);
    const cf = await api(`/api/projects/${pid}/cost/cashflow`);
    console.log(`[C3] total ${s.total_cost} AED, priced ${s.elements_priced}/${s.elements_total}; cash flow ${cf.months.length} months, planned to data date ${cf.planned_to_data_date}, earned ${cf.earned_to_date}`);
    await expect(page.locator("#cost-total")).toHaveText(`AED ${Math.round(s.total_cost).toLocaleString("en-US")}`);
    await expect(page.locator(".cost-table").first().locator("tr")).toHaveCount(2); // two buildings
    await expect(page.locator("#cost-chart svg rect").first()).toBeVisible();
    expect(await page.locator("#cost-chart svg rect").count()).toBeGreaterThan(cf.months.length); // planned + earned bars
    await expect(page.locator("#cost-chart svg path")).toHaveCount(2);
    expect(cf.unscheduled_cost).toBeGreaterThanOrEqual(0);
    expect(cf.earned_to_date).toBeGreaterThan(0);

    const [x] = await Promise.all([page.waitForEvent("download"), page.click("#cost-export-link")]);
    expect(x.suggestedFilename()).toBe("C3_cost_project_5D_cost.xlsx");
  });
});

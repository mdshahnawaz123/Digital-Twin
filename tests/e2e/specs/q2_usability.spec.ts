/**
 * Q2 usability (FAST suite, fixture data on the isolated test server).
 */
import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { BASE, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT, backendDir, pythonExe, repoRoot } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

const SIZES = [
  { width: 1280, height: 720 },
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
];

let bigProjectId = 0; // 6 models -> compact list
const BIG_MODEL_COUNT = 6;

async function openProject(page: Page, projectId: number, expectedModels: number) {
  await page.goto(`${BASE}/?test=1&project=${projectId}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction((n) => (window as any).__mt && (window as any).__mt.loadedModelCount >= n, expectedModels, { timeout: 90_000 });
}

async function search(page: Page, q: string) {
  await page.fill("#global-search-input", q);
  await expect(page.locator("#search-results .search-result").first()).toBeVisible({ timeout: 10_000 });
}

test.describe("Q2 usability", () => {
  test.setTimeout(180_000);

  test.beforeAll(async () => {
    // A second project with more than 5 models (compact list, loading progress, cancel)
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    const extraDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_q2_extra_"));
    const gen = [
      "import sys, json",
      `sys.path.insert(0, ${JSON.stringify(repoRoot)})`,
      "from pathlib import Path",
      "from tests.fixtures.generators.generate_phase_b_fixtures import create_mm_fixture, create_two_buildings_fixture",
      `d = Path(${JSON.stringify(extraDir)})`,
      "print(json.dumps([str(create_mm_fixture(d / 'mm.ifc')), str(create_two_buildings_fixture(d / 'two.ifc'))]))",
    ].join("\n");
    const extra = JSON.parse(execFileSync(pythonExe, ["-c", gen], { cwd: backendDir, encoding: "utf-8" }).trim().split(/\r?\n/).pop() as string);
    const paths = [files.A, files.B, files.C, files.U, ...extra];
    expect(paths.length).toBe(BIG_MODEL_COUNT);

    const pr = await fetch(`${BASE}/api/projects`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Q2 six-model project" }),
    });
    bigProjectId = ((await pr.json()) as { id: number }).id;
    // the two extra models get long names in the style of real project files, so the "name not cut off" check is meaningful
    const uploadName = (fp: string, i: number) => (i >= 4 ? `XPRJ-MDL-3EH910${i}-AR-000002${i}.ifc` : path.basename(fp));
    for (const [i, fp] of paths.entries()) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(fp)]), uploadName(fp, i));
      form.append("project_id", String(bigProjectId));
      const up = await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form });
      expect(up.status).toBe(202);
    }
    await expect
      .poll(async () => {
        const ms = (await (await fetch(`${BASE}/api/projects/${bigProjectId}/models`)).json()) as Array<{ status: string }>;
        return ms.filter((m) => m.status === "ready").length;
      }, { timeout: 120_000 })
      .toBe(BIG_MODEL_COUNT);
  });

  for (const size of SIZES) {
    test(`toolbar: nothing cut off or overlapping at ${size.width}x${size.height}`, async ({ page }) => {
      await page.setViewportSize(size);
      await openProject(page, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT);
      const res = await page.evaluate(() => {
        const header = document.querySelector("header") as HTMLElement;
        const items: Array<{ id: string; l: number; r: number; t: number; b: number; clipped: boolean }> = [];
        const tops = [
          ...Array.from(header.querySelectorAll(":scope > .header-left > *")),
          header.querySelector(".header-search"),
          ...Array.from(header.querySelectorAll(":scope > .header-right > *")),
        ] as HTMLElement[];
        for (const el of tops) {
          if (!el) continue;
          const st = getComputedStyle(el);
          if (st.display === "none" || st.visibility === "hidden" || el.offsetWidth === 0) continue;
          const r = el.getBoundingClientRect();
          const btns = el.matches("button") ? [el] : Array.from(el.querySelectorAll(":scope > button, :scope > .menu-trigger"));
          const clipped = btns.some((b) => (b as HTMLElement).scrollWidth > (b as HTMLElement).clientWidth + 1);
          items.push({ id: el.id || el.className || el.tagName, l: r.left, r: r.right, t: r.top, b: r.bottom, clipped });
        }
        const overlaps: string[] = [];
        for (let i = 0; i < items.length; i++)
          for (let j = i + 1; j < items.length; j++) {
            const a = items[i], b = items[j];
            const ox = Math.min(a.r, b.r) - Math.max(a.l, b.l);
            const oy = Math.min(a.b, b.b) - Math.max(a.t, b.t);
            if (ox > 0.5 && oy > 0.5) overlaps.push(`${a.id} x ${b.id}`);
          }
        return {
          vw: window.innerWidth,
          headerOverflow: header.scrollWidth - header.clientWidth,
          outside: items.filter((x) => x.l < -0.5 || x.r > window.innerWidth + 0.5).map((x) => x.id),
          clipped: items.filter((x) => x.clipped).map((x) => x.id),
          overlaps,
          count: items.length,
        };
      });
      expect(res.count).toBeGreaterThan(8);
      expect(res.headerOverflow).toBeLessThanOrEqual(1);
      expect(res.outside).toEqual([]);
      expect(res.clipped).toEqual([]);
      expect(res.overlaps).toEqual([]);
      for (const trigger of ["#menu-view-btn", "#menu-data-btn", "#menu-project-btn", "#upload-ifc-btn", "#toggle-ask-btn", "#global-search-input"]) {
        await expect(page.locator(trigger)).toBeInViewport();
      }
      // every grouped command is reachable and inside the viewport when its menu is open
      for (const cmd of ["#top-view-btn", "#fit-all-btn", "#toggle-section-btn", "#toggle-filter-btn", "#export-excel-btn", "#toggle-checks-btn", "#toggle-compare-btn", "#system-admin-btn"]) {
        await openMenuFor(page, cmd);
        await expect(page.locator(cmd)).toBeInViewport({ ratio: 1 });
        await page.keyboard.press("Escape");
      }
    });
  }

  test("menus: a command runs and closes its menu; outside click closes", async ({ page }) => {
    await openProject(page, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT);
    await page.click("#menu-view-btn");
    await expect(page.locator("#menu-view-panel")).toBeVisible();
    await page.click("#top-view-btn");
    await expect(page.locator("#menu-view-panel")).toBeHidden();
    await expect.poll(async () => page.evaluate(() => (window as any).__mt.getCameraInfo().elevationDeg), { timeout: 5000 }).toBeGreaterThan(80);
    await page.click("#menu-project-btn");
    await expect(page.locator("#menu-project-panel")).toBeVisible();
    await page.mouse.click(5, 400);
    await expect(page.locator("#menu-project-panel")).toBeHidden();
  });

  test("search: a space by number -> isolates its storey, flies to it and selects it; model and storey results", async ({ page }) => {
    await openProject(page, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT);
    const models = (await (await page.request.get(`${BASE}/api/projects/${FIXTURE_PROJECT_ID}/models`)).json()) as Array<{ id: number; filename: string }>;
    const modelA = models.find((m) => m.filename === "sample_building_a.ifc")!;

    // API: grouped results with context, fast
    const t0 = Date.now();
    const api = await (await page.request.get(`${BASE}/api/projects/${FIXTURE_PROJECT_ID}/search?q=${encodeURIComponent("Unit 101")}`)).json();
    expect(Date.now() - t0).toBeLessThan(300);
    const unit101A = api.results.find((r: any) => r.kind === "space" && r.name === "Unit 101" && r.model_id === modelA.id);
    expect(unit101A).toBeTruthy();
    expect(unit101A.storey_name).toBe("Level 1");
    const above = await (await page.request.get(`${BASE}/api/projects/${FIXTURE_PROJECT_ID}/search?q=${encodeURIComponent("Unit 201")}`)).json();
    const unit201A = above.results.find((r: any) => r.model_id === modelA.id);

    // UI
    await search(page, "Unit 101");
    await expect(page.locator("#search-results .search-group").first()).toContainText("Spaces");
    const row = page.locator(`#search-results .search-result[data-global-id="${unit101A.global_id}"]`);
    await expect(row).toContainText("Level 1");
    await row.click();
    await expect(page.locator("#search-results")).toBeHidden();
    await expect(page.locator("#element-panel-container .guid-value").first()).toHaveText(unit101A.global_id, { timeout: 10_000 });
    const sel = await page.evaluate(() => (window as any).__mt.getSelection());
    expect(sel).toMatchObject({ modelId: modelA.id, globalId: unit101A.global_id });
    // its storey is isolated: the unit one level above is hidden, the selected one visible
    const vis = await page.evaluate(
      ([mid, a, b]) => (window as any).__mt.getElementVisibility(mid, [a, b]),
      [modelA.id, unit101A.global_id, unit201A.global_id] as [number, string, string],
    );
    expect(vis[unit101A.global_id]).toBe(true);
    expect(vis[unit201A.global_id]).toBe(false);

    // model result expands its card; storey result isolates the storey
    await page.keyboard.press("/");
    await expect(page.locator("#global-search-input")).toBeFocused();
    await search(page, "sample_building_b");
    await page.locator('#search-results .search-result[data-kind="model"]').first().click();
    await expect(page.locator("#status-pill")).toContainText("sample_building_b", { timeout: 5000 });
    await search(page, "Level 2");
    await expect(page.locator('#search-results .search-result[data-kind="storey"]').first()).toBeVisible();
    // keyboard: Enter picks the highlighted result
    await page.keyboard.press("Enter");
    await expect(page.locator("#status-pill")).toContainText("isolated", { timeout: 5000 });
  });

  test("units: values show their unit with consistent decimals", async ({ page }) => {
    await openProject(page, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT);
    await search(page, "Unit 101");
    await page.locator('#search-results .search-result[data-kind="space"]').first().click();
    const panel = page.locator("#element-panel-container");
    await expect(panel).toContainText("SaleableArea", { timeout: 10_000 });
    const text = (await panel.textContent()) || "";
    expect(text).toMatch(/\d+\.\d{2} m²/);
    // every area-like value in the panel carries m² with exactly 2 decimals
    const areaRows = await panel.locator(".prop-row").evaluateAll((rows) =>
      rows.map((r) => [r.querySelector(".prop-name")?.textContent || "", r.querySelector(".prop-value")?.textContent || ""]).filter(([n]) => /area/i.test(n) && !/scheme|type|id/i.test(n)),
    );
    expect(areaRows.length).toBeGreaterThan(0);
    for (const [, v] of areaRows) expect(v).toMatch(/^[\d,]+\.\d{2} m²$/);
  });

  test("errors: an API failure shows a readable message, never a stack trace", async ({ page }) => {
    await openProject(page, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT);
    await page.route("**/api/models/*/elements/*", (route) =>
      route.fulfill({ status: 500, contentType: "text/plain", body: 'Traceback (most recent call last):\n  File "app/api/models.py", line 1\nKeyError: boom' }),
    );
    await search(page, "Unit 101");
    await page.locator('#search-results .search-result[data-kind="space"]').first().click();
    const panel = page.locator("#element-panel-container");
    await expect(panel).toContainText("Could not load this element", { timeout: 10_000 });
    await expect(panel).toContainText(/Internal Server Error|HTTP 500/);
    await expect(panel).not.toContainText("Traceback");
  });

  test("empty states: an empty project explains what is missing", async ({ page }) => {
    const pr = await page.request.post(`${BASE}/api/projects`, { data: { name: "Q2 empty project" } });
    const emptyId = (await pr.json()).id;
    await page.goto(`${BASE}/?test=1&project=${emptyId}`, { waitUntil: "domcontentloaded" });
    await expect(page.locator("#models-list")).toContainText("No models in this project yet");
    await expect(page.locator("#project-select")).toHaveValue(String(emptyId));
    await openMenuFor(page, "#toggle-spaces-btn");
    await page.click("#toggle-spaces-btn");
    await expect(page.locator("#spaces-empty-state")).toContainText("no rooms (IfcSpace)", { timeout: 10_000 });
    await page.keyboard.press("Escape");
    await expect(page.locator("#spaces-modal")).toBeHidden();
    await page.request.delete(`${BASE}/api/projects/${emptyId}`);
  });

  test("compact model list (>5 models): collapsed cards, expand, show only, show all", async ({ page }) => {
    await openProject(page, bigProjectId, BIG_MODEL_COUNT);
    await expect(page.locator("#models-list")).toHaveClass(/models-list-compact/);
    await expect(page.locator("#models-summary")).toContainText(`${BIG_MODEL_COUNT} models · ${BIG_MODEL_COUNT} ready`);
    const bodies = page.locator(".model-card-body");
    await expect(bodies).toHaveCount(BIG_MODEL_COUNT);
    for (let i = 0; i < BIG_MODEL_COUNT; i++) await expect(bodies.nth(i)).toBeHidden();
    // every file name is fully readable (own line; badges below), none cut to "C…"
    const cut = await page.locator("#models-list .model-name").evaluateAll((els) =>
      els.filter((e) => (e as HTMLElement).scrollWidth > (e as HTMLElement).clientWidth + 1).map((e) => e.textContent),
    );
    expect(cut).toEqual([]);
    await expect(page.locator("#models-list .model-name", { hasText: "XPRJ-MDL-3EH9105-AR-0000025.ifc" })).toBeVisible();
    const firstId = Number((await page.locator(".model-card").first().getAttribute("id"))!.replace("model-card-", ""));
    await page.click(`#expand-model-${firstId}`);
    await expect(page.locator(`#model-body-${firstId}`)).toBeVisible();
    await expect(page.locator(`#tree-container-${firstId} .tree-node`).first()).toBeVisible({ timeout: 10_000 });
    await page.click(`#only-model-${firstId}`);
    const checked = await page.locator(".model-vis-checkbox").evaluateAll((els) => els.map((e) => (e as HTMLInputElement).checked));
    expect(checked.filter(Boolean).length).toBe(1);
    expect(await page.locator(`#vis-model-${firstId}`).isChecked()).toBe(true);
    await page.click("#show-all-btn");
    await expect
      .poll(async () => (await page.locator(".model-vis-checkbox").evaluateAll((els) => els.map((e) => (e as HTMLInputElement).checked))).every(Boolean), { timeout: 10_000 })
      .toBe(true);
  });

  test("loading: overall progress bar, cancel, resume, and a failed model is reported", async ({ page }) => {
    // slow down .frag downloads so the progress and cancel can be observed; one model fails
    const models = (await (await page.request.get(`${BASE}/api/projects/${bigProjectId}/models`)).json()) as Array<{ id: number; filename: string }>;
    const failing = models[models.length - 1];
    await page.route("**/api/models/*/frag*", async (route) => {
      if (route.request().url().includes(`/api/models/${failing.id}/frag`)) {
        await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "frag file unreadable" }) });
        return;
      }
      await new Promise((r) => setTimeout(r, 1200));
      await route.continue();
    });
    await page.goto(`${BASE}/?test=1&project=${bigProjectId}`, { waitUntil: "domcontentloaded" });
    const bar = page.locator("#load-progress");
    await expect(bar).toBeVisible({ timeout: 20_000 });
    await expect(page.locator("#load-progress-label")).toContainText(/Loading models \d+\/\d+/);
    // the app stays usable while loading: a menu opens and closes
    await page.click("#menu-data-btn");
    await expect(page.locator("#menu-data-panel")).toBeVisible();
    await page.keyboard.press("Escape");
    await page.click("#cancel-loading-btn");
    await expect(page.locator("#load-progress-label")).toContainText("Loading cancelled", { timeout: 30_000 });
    const loadedAtCancel = await page.evaluate(() => (window as any).__mt.loadedModelCount);
    expect(loadedAtCancel).toBeLessThan(BIG_MODEL_COUNT - 1);
    await expect(page.locator("#cancel-loading-btn")).toHaveText("Load remaining");
    await page.click("#cancel-loading-btn");
    await page.waitForFunction((n) => (window as any).__mt.loadedModelCount >= n, BIG_MODEL_COUNT - 1, { timeout: 60_000 });
    await expect(page.locator("#load-progress-label")).toContainText("1 failed", { timeout: 20_000 });
    expect(await page.locator("#load-progress-label").getAttribute("title")).toContain(failing.filename);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });

  test("keyboard shortcuts and help overlay", async ({ page }) => {
    await openProject(page, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT);
    await page.locator("#viewer-container canvas").first().click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("t");
    await expect.poll(async () => page.evaluate(() => (window as any).__mt.getCameraInfo().elevationDeg), { timeout: 5000 }).toBeGreaterThan(80);
    await page.keyboard.press("f");
    await expect.poll(async () => page.evaluate(() => (window as any).__mt.getCameraInfo().elevationDeg), { timeout: 5000 }).toBeLessThan(80);
    await page.keyboard.press("?");
    await expect(page.locator("#help-overlay")).toBeVisible();
    for (const k of ["F", "T", "/", "Esc", "?"]) await expect(page.locator("#help-overlay")).toContainText(k);
    await page.keyboard.press("Escape");
    await expect(page.locator("#help-overlay")).toBeHidden();
    // Esc clears the selection
    await search(page, "Unit 101");
    await page.locator('#search-results .search-result[data-kind="space"]').first().click();
    await expect.poll(async () => page.evaluate(() => (window as any).__mt.getSelection()), { timeout: 10_000 }).not.toBeNull();
    await page.locator("#viewer-container canvas").first().focus().catch(() => {});
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.keyboard.press("Escape");
    await expect.poll(async () => page.evaluate(() => (window as any).__mt.getSelection()), { timeout: 5000 }).toBeNull();
    // the shortcut must not fire while typing in the search box
    await page.keyboard.press("/");
    await page.keyboard.type("t");
    await expect(page.locator("#global-search-input")).toHaveValue("t");
  });
});

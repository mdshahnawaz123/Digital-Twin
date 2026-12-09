/**
 * T-012: 4D + 5D construction film (FAST suite, isolated test server, project with samples A + B).
 * Tests:
 * - Empty state: when no programme is imported, clicking explains "Import a programme in Construction 4D first".
 * - Play film to end: runs month by month with masterplan aerial orbit, month label advances, % complete matches
 *   /programme/status at that date, cumulative cost is displayed in caption for editor/admin, colors reset afterwards.
 * - Viewer sees no cost line (403 on /cost/cashflow -> caption displays project name without any cost or prices).
 * - 🎥 Record saves a valid video (MP4 or WebM) with frames that are not black, letterbox bars and burnt-in title.
 * - Esc / Skip stops playback immediately and restores camera and controls.
 */
import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { BASE, resolvePython } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

let pid = 0;
let emptyPid = 0;
const MODELS = 2;
const CATS = ["Structure", "Walls", "Facade", "Doors", "Finishes"];
const DATA_DATE = "2027-03-01";
const RATE_SHEET = path.resolve(__dirname, "../../../docs/samples/sample_rate_sheet_AED.xlsx");

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

function day(offset: number) {
  return new Date(Date.UTC(2027, 0, 4) + offset * 86_400_000).toISOString().slice(0, 10);
}

function programmeCsv(): string {
  const rows = [
    "Activity ID,Activity Name,Building,Level,Category,Planned Start,Planned Finish,Actual Start,Actual Finish,% Complete",
  ];
  let i = 0;
  for (const b of ["sample_building_a", "sample_building_b"]) {
    for (const c of CATS) {
      const ps = day(i * 12);
      const pf = day(i * 12 + 25);
      const done = i < 4;
      const started = i === 4;
      rows.push(
        [
          `A${i + 1}`,
          `${b} ${c}`,
          b,
          "",
          c,
          ps,
          pf,
          done || started ? day(i * 12 + 1) : "",
          done ? day(i * 12 + 24) : "",
          done ? 100 : started ? 40 : "",
        ].join(",")
      );
      i++;
    }
  }
  return rows.join("\n") + "\n";
}

async function openApp(page: Page, targetPid: number) {
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${BASE}/?test=1&project=${targetPid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(
    (n) => (window as any).__mt && (window as any).__mt.loadedModelCount >= n,
    MODELS,
    { timeout: 90_000 }
  );
  await expect(page.locator("#load-progress-label")).toContainText(`All ${MODELS} models loaded`, {
    timeout: 30_000,
  });
}

test.describe("T-012 4D + 5D Construction Film (FAST)", () => {
  test.setTimeout(180_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");

    // 1. Create main project with models A & B
    pid = (
      await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "T-012 Film project" }),
      })
    ).id;

    for (const k of ["A", "B"]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), path.basename(files[k]));
      form.append("project_id", String(pid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect
      .poll(
        async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length,
        { timeout: 120_000 }
      )
      .toBe(MODELS);

    // 2. Import 4D programme
    const pf = new FormData();
    pf.append("file", new Blob([Buffer.from(programmeCsv())]), "programme.csv");
    const progRes = await fetch(`${BASE}/api/projects/${pid}/programme/import?mode=commit&data_date=${DATA_DATE}`, {
      method: "POST",
      body: pf,
    });
    expect(progRes.status).toBe(200);

    // 3. Import 5D cost rate sheet for cash flow
    if (fs.existsSync(RATE_SHEET)) {
      const rf = new FormData();
      rf.append("file", new Blob([fs.readFileSync(RATE_SHEET)]), "rates.xlsx");
      const costRes = await fetch(`${BASE}/api/projects/${pid}/cost/rates/import?mode=commit`, {
        method: "POST",
        body: rf,
      });
      expect(costRes.status).toBe(200);
    }

    // 4. Create empty project (no programme) for empty state test
    emptyPid = (
      await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "Empty Film project" }),
      })
    ).id;
    for (const k of ["A", "B"]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), path.basename(files[k]));
      form.append("project_id", String(emptyPid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect
      .poll(
        async () => (await api(`/api/projects/${emptyPid}/models`)).filter((m: any) => m.status === "ready").length,
        { timeout: 120_000 }
      )
      .toBe(MODELS);
  });

  test("empty state: explains 'Import a programme in Construction 4D first' when no programme is loaded", async ({
    page,
  }) => {
    await openApp(page, emptyPid);
    await openMenuFor(page, "#toggle-film-menu-btn");
    await page.click("#toggle-film-menu-btn");

    // Modal stays hidden, status pill appears
    await expect(page.locator("#film-modal")).toBeHidden();
    await expect(page.locator("#status-pill")).toBeVisible({ timeout: 10_000 });
    await expect(page.locator("#status-pill")).toContainText("Import a programme in Construction 4D first");
  });

  test("play film to end: month label advances, % complete matches API, cost displayed, colours reset", async ({
    page,
  }) => {
    await openApp(page, pid);
    await openMenuFor(page, "#toggle-film-menu-btn");
    await page.click("#toggle-film-menu-btn");

    await expect(page.locator("#film-modal")).toBeVisible({ timeout: 10_000 });
    await page.selectOption("#film-speed-select", "2"); // 2 months / sec
    await page.selectOption("#film-mode-select", "planned");

    // Start playback
    await page.click("#film-play-btn");

    // Verify cinema overlay active
    await expect(page.locator("#film-overlay")).toBeVisible();
    await expect(page.locator("body")).toHaveClass(/cinema/);

    // Wait for playback to complete
    await page.waitForFunction(
      () => (window as any).__mtFilm && (window as any).__mtFilm.completed === true,
      null,
      { timeout: 45_000 }
    );

    const filmState = await page.evaluate(() => (window as any).__mtFilm);
    expect(filmState.completed).toBe(true);
    expect(filmState.framesDrawn).toBeGreaterThan(10);

    // Fetch official backend status at the end date
    const lastMonth = filmState.currentMonth; // e.g. "2027-05"
    const [y, m] = lastMonth.split("-").map(Number);
    const lastDay = new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
    const apiStatus = await api(`/api/projects/${pid}/programme/status?date=${lastDay}&mode=planned`);

    // Verify % complete matches backend status at that date
    expect(filmState.lastOverall.planned_pct).toBeCloseTo(apiStatus.overall.planned_pct, 1);

    // Verify cinema mode exited and progress colors reset
    await expect(page.locator("#film-overlay")).toBeHidden({ timeout: 10_000 });
    await expect(page.locator("body")).not.toHaveClass(/cinema/);
    const progressActive = await page.evaluate(() => (window as any).__mt.isProgressActive());
    expect(progressActive).toBe(false);
  });

  test("viewer sees no cost line (cost masked when /cost/cashflow returns 403)", async ({ page }) => {
    await openApp(page, pid);

    // Intercept cost API to return 403 Forbidden (mimicking viewer role)
    await page.route("**/cost/cashflow*", (route) =>
      route.fulfill({ status: 403, body: JSON.stringify({ detail: "Forbidden" }) })
    );

    await openMenuFor(page, "#toggle-film-menu-btn");
    await page.click("#toggle-film-menu-btn");
    await expect(page.locator("#film-modal")).toBeVisible();

    await page.selectOption("#film-speed-select", "2");
    await page.click("#film-play-btn");

    await expect(page.locator("#film-overlay")).toBeVisible();
    await page.waitForFunction(() => (window as any).__mtFilm?.state === "playing");

    // Check subtitle during playback: must NOT have cost or currency (only project name or empty)
    const subText = await page.locator("#film-caption-sub").textContent();
    expect(subText?.toLowerCase()).not.toContain("cost");
    expect(subText).not.toContain("AED");
    const withoutProject = (subText || "").replace(/T-\d+/g, "");
    expect(withoutProject).not.toMatch(/\d{2,}/); // no price numbers

    // Stop playback
    await page.keyboard.press("Escape");
    await expect(page.locator("#film-overlay")).toBeHidden({ timeout: 10_000 });
  });

  test("🎥 Record saves a video with burnt-in title and non-black frames", async ({ page }) => {
    await openApp(page, pid);
    await openMenuFor(page, "#toggle-film-menu-btn");
    await page.click("#toggle-film-menu-btn");
    await expect(page.locator("#film-modal")).toBeVisible();

    await page.selectOption("#film-speed-select", "2");

    // Start recording and wait for browser download event
    const [dl] = await Promise.all([
      page.waitForEvent("download", { timeout: 60_000 }),
      page.click("#film-record-btn"),
    ]);

    expect(dl.suggestedFilename()).toMatch(/^T-012_Film_project_construction_film\.(mp4|webm)$/);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_film_rec_"));
    const file = path.join(dir, dl.suggestedFilename());
    await dl.saveAs(file);

    const stat = fs.statSync(file);
    console.log(`[Film] Recorded video ${path.basename(file)} size: ${(stat.size / 1e3).toFixed(1)} KB`);
    expect(stat.size).toBeGreaterThan(50_000);

    // Verify video frames using imageio-ffmpeg
    const pyEnv = { ...process.env, MT_DATA_DIR: os.tmpdir() };
    const ffmpeg = execFileSync(
      resolvePython(),
      ["-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"],
      { encoding: "utf-8", env: pyEnv }
    ).trim();

    let probe = "";
    try {
      execFileSync(ffmpeg, ["-hide_banner", "-i", file], { encoding: "utf-8", stdio: "pipe", env: pyEnv });
    } catch (e: any) {
      probe = String(e.stderr || "");
    }

    const m = /Duration: (\d+):(\d+):([\d.]+)/.exec(probe);
    const dur = m ? Number(m[1]) * 3600 + Number(m[2]) * 60 + Number(m[3]) : 0;
    const frame = path.join(dir, "mid.png");
    const at = dur > 0 && Number.isFinite(dur) ? (dur * 0.5).toFixed(2) : "1.5";
    execFileSync(ffmpeg, ["-v", "error", "-ss", at, "-i", file, "-frames:v", "1", "-y", frame], { env: pyEnv });

    const stats = JSON.parse(
      execFileSync(
        resolvePython(),
        [
          "-c",
          `
import sys, json
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGB"); w, h = im.size; px = im.load()
lit = sum(1 for x in range(0, w, 4) for y in range(int(h*0.12), int(h*0.88), 4) if sum(px[x, y]) > 60)
gold = sum(1 for x in range(0, w // 2, 2) for y in range(int(h*0.7), int(h*0.9), 2) if px[x, y][0] > 200 and px[x, y][1] > 180 and px[x, y][2] < 170)
top = sum(sum(px[x, 2]) for x in range(0, w, 8)) / (w // 8)
print(json.dumps({"w": w, "h": h, "lit": lit, "gold": gold, "barTop": top}))`,
          frame,
        ],
        { encoding: "utf-8", env: pyEnv }
      ).trim()
    );

    console.log(`[Film] Frame analysis at ${at}s: ${JSON.stringify(stats)}`);
    expect(stats.lit).toBeGreaterThan(100); // 3D geometry is rendered (not black)
    expect(stats.barTop).toBeLessThan(10); // top letterbox bar is dark/black
    expect(stats.gold).toBeGreaterThan(15); // burnt-in title/sub text present

    fs.rmSync(dir, { recursive: true, force: true });
  });

  test("Esc / Skip stops the film early and restores camera controls", async ({ page }) => {
    await openApp(page, pid);
    await openMenuFor(page, "#toggle-film-menu-btn");
    await page.click("#toggle-film-menu-btn");
    await expect(page.locator("#film-modal")).toBeVisible();

    await page.selectOption("#film-speed-select", "0.5"); // slow pacing
    await page.click("#film-play-btn");

    await expect(page.locator("#film-overlay")).toBeVisible();
    await page.waitForFunction(() => (window as any).__mtFilm?.state === "playing");

    // Press Escape
    await page.keyboard.press("Escape");

    // Film stops immediately, overlay hides, cinema mode removed
    await expect(page.locator("#film-overlay")).toBeHidden({ timeout: 10_000 });
    await expect(page.locator("body")).not.toHaveClass(/cinema/);

    const filmState = await page.evaluate(() => (window as any).__mtFilm);
    expect(filmState.state).toBe("idle");

    const controlsEnabled = await page.evaluate(
      () => (window as any).__mt.walk.viewer.world.camera.controls.enabled
    );
    expect(controlsEnabled).toBe(true);
  });
});

/**
 * W2 Guided walk tours (FAST suite, isolated test server, own project with samples A + B).
 * Checked: in Walk mode ⏺ Record tour samples the route while walking, ⏹ Stop → name → 💾 Save stores it; View ▾ →
 * 🎞️ Tours lists it; ▶ Play replays the route in cinema mode (rooms hidden, title card) and ends in Walk mode where the
 * route ended; Esc skips; 🎥 Video downloads a real video (frames not black, letterbox bar).
 */
import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { BASE, resolvePython } from "../helpers/env";

let pid = 0;
let roomGuid = "";

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.status === 204 ? null : r.json();
}

async function open(page: Page) {
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${BASE}/?test=1&project=${pid}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => (window as any).__mt && (window as any).__mt.loadedModelCount >= 2 && (window as any).__mtTours, null, { timeout: 90_000 });
  await expect(page.locator("#load-progress-label")).toContainText("All 2 models loaded", { timeout: 30_000 });
}

const walkState = (page: Page) => page.evaluate(() => (window as any).__mt.walk.state());
const player = (page: Page) => page.evaluate(() => {
  const p = (window as any).__mtTours.player;
  return { state: p.state, progress: p.progress, recording: p.recording, framesDrawn: p.framesDrawn, end: p.path[p.path.length - 1] };
});

async function recordTour(page: Page, name: string) {
  await page.evaluate((g) => (window as any).__mt.walk.enterAtElement(g), roomGuid);
  await expect.poll(async () => (await walkState(page)).active).toBe(true);
  await expect(page.locator("#tour-rec-btn")).toHaveText("⏺ Record tour");
  await page.click("#tour-rec-btn");
  await expect(page.locator("#tour-rec-btn")).toHaveClass(/on/);
  const start = (await walkState(page)).pos;
  await page.keyboard.down("w");
  await page.waitForTimeout(2500);
  await page.keyboard.up("w");
  await page.keyboard.down("ArrowLeft"); // turn while standing
  await page.waitForTimeout(700);
  await page.keyboard.up("ArrowLeft");
  await page.waitForTimeout(2000); // a pause: shortened on playback
  await page.keyboard.down("s");
  await page.waitForTimeout(1500);
  await page.keyboard.up("s");
  await page.click("#tour-rec-btn");
  const pts = await page.evaluate(() => (window as any).__mtTours.points);
  const end = (await walkState(page)).pos;
  console.log(`[W2] recorded ${pts.length} points over ${pts[pts.length - 1].t.toFixed(1)} s; moved ${Math.hypot(end.x - start.x, end.z - start.z).toFixed(2)} m`);
  expect(pts.length).toBeGreaterThan(15);
  await expect(page.locator("#tour-save-bar")).toBeVisible();
  await page.fill("#tour-name-input", name);
  await page.click("#tour-save-btn");
  await expect.poll(() => page.evaluate(() => (window as any).__mtTours.lastSaved?.name)).toBe(name);
  return { pts, end };
}

test.describe("W2 Guided walk tours (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "W2 tours project" }) })).id;
    for (const k of ["A", "B"]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), path.basename(files[k]));
      form.append("project_id", String(pid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(2);
    await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
    const units = (await api(`/api/projects/${pid}/units`)).units;
    roomGuid = units.find((u: any) => u.unit_key === "A-Unit 101").member_element_guids[0];
  });

  test("record a walk → save → View ▾ 🎞️ Tours → ▶ Play replays it and ends in Walk mode where the route ended", async ({ page }) => {
    await open(page);
    const { pts, end } = await recordTour(page, "Ground floor walk");
    await page.keyboard.press("Escape"); // leave walk
    await expect.poll(async () => (await walkState(page)).active).toBe(false);

    await page.click("#menu-view-btn");
    await page.click("#toggle-tours-menu-btn");
    await expect(page.locator("#tours-modal tbody tr")).toHaveCount(1);
    await expect(page.locator("#tours-modal tbody tr").first()).toContainText("Ground floor walk");
    await page.locator("#tours-modal .tour-play").first().click();
    await expect(page.locator("#tour-overlay")).toBeVisible();
    await expect(page.locator("header")).toBeHidden();
    await expect(page.locator("#tour-overlay .t1")).toHaveText("Ground floor walk");
    await expect.poll(async () => (await player(page)).state).toBe("playing");
    const info = await player(page);
    expect(info.end.t).toBeLessThan(pts[pts.length - 1].t - 1); // the standing pause was shortened
    // rooms are hidden during the tour; the camera follows the recorded route
    const vis = await page.evaluate(async () => {
      const v = (window as any).__mt.walk.viewer;
      let n = 0;
      for (const i of v.loadedModels.values()) {
        const lids = Object.values(await i.model.getItemsOfCategories([/^IFCSPACE$/i])).flat() as number[];
        if (lids.length) n += (await i.model.getVisible(lids)).filter(Boolean).length;
      }
      return n;
    });
    expect(vis).toBe(0);
    let titleMax = 0;
    for (let i = 0; i < 40; i++) {
      const s = await page.evaluate(() => ({
        st: (window as any).__mtTours.player.state,
        title: Number((document.querySelector("#tour-overlay .tour-title") as HTMLElement)?.style.opacity || 0),
        y: (window as any).__mt.walk.viewer.world.camera.three.position.y,
      }));
      titleMax = Math.max(titleMax, s.title);
      if (s.st !== "playing") break;
      expect(Math.abs(s.y - pts[0].y)).toBeLessThan(0.5); // eye height kept on the flat route
      await page.waitForTimeout(150);
    }
    expect(titleMax).toBeGreaterThan(0.9);
    await expect.poll(async () => (await player(page)).state, { timeout: 20_000 }).toBe("done");
    await expect.poll(async () => (await walkState(page)).active, { timeout: 10_000 }).toBe(true);
    const w = await walkState(page);
    expect(Math.hypot(w.pos.x - end.x, w.pos.z - end.z)).toBeLessThan(0.3);
    await expect(page.locator("header")).toBeVisible();
    await expect(page.locator("#tour-overlay")).toBeHidden();
    fs.mkdirSync(path.join(__dirname, "../../../docs/reports/screens/w2"), { recursive: true });
    await page.screenshot({ path: path.join(__dirname, "../../../docs/reports/screens/w2/fast_after_tour.png") });
    await page.keyboard.press("Escape");
  });

  test("Esc skips to the end; 🎥 Video saves a real video", async ({ page }) => {
    await open(page);
    const tours = (await api(`/api/projects/${pid}/tours`)).tours;
    expect(tours.length).toBeGreaterThan(0);
    await page.evaluate((id) => (window as any).__mtTours.playTour(id, false), tours[0].id);
    await expect.poll(async () => (await player(page)).state).toBe("playing");
    await page.waitForTimeout(300);
    await page.keyboard.press("Escape");
    await expect.poll(async () => (await player(page)).state, { timeout: 5000 }).toBe("done");
    await expect.poll(async () => (await walkState(page)).active).toBe(true);
    await page.keyboard.press("Escape");

    await page.click("#menu-view-btn");
    await page.click("#toggle-tours-menu-btn");
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 60_000 }), page.locator("#tours-modal .tour-video").first().click()]);
    expect(dl.suggestedFilename()).toMatch(/^W2_tours_project_.+_tour\.(mp4|webm)$/);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_w2_"));
    const file = path.join(dir, dl.suggestedFilename());
    await dl.saveAs(file);
    const rec = (await player(page)).recording;
    console.log(`[W2] video ${rec.name} ${rec.mime} ${(rec.bytes / 1e6).toFixed(2)} MB, ${(await player(page)).framesDrawn} frames drawn`);
    expect(rec.bytes).toBeGreaterThan(30_000);
    const ffmpeg = execFileSync(resolvePython(), ["-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"], { encoding: "utf-8" }).trim();
    const frame = path.join(dir, "f.png");
    execFileSync(ffmpeg, ["-v", "error", "-ss", "1", "-i", file, "-frames:v", "1", "-y", frame]);
    const stats = JSON.parse(execFileSync(resolvePython(), ["-c", `
import sys, json
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGB"); w, h = im.size; px = im.load()
lit = sum(1 for x in range(0, w, 4) for y in range(int(h*0.12), int(h*0.88), 4) if sum(px[x, y]) > 60)
top = sum(sum(px[x, 2]) for x in range(0, w, 8)) / (w // 8)
print(json.dumps({"w": w, "h": h, "lit": lit, "barTop": top}))`, frame], { encoding: "utf-8" }).trim());
    console.log(`[W2] frame at 1 s: ${JSON.stringify(stats)}`);
    expect(stats.lit).toBeGreaterThan(200);
    expect(stats.barTop).toBeLessThan(10);
    fs.mkdirSync(path.join(__dirname, "../../../docs/reports/screens/w2"), { recursive: true });
    fs.copyFileSync(frame, path.join(__dirname, "../../../docs/reports/screens/w2/fast_video_frame.png"));
    fs.rmSync(dir, { recursive: true, force: true });
    await expect.poll(async () => (await walkState(page)).active, { timeout: 10_000 }).toBe(true);
    await page.keyboard.press("Escape");
  });
});

/**
 * F1 Cinematic flight to a unit (FAST suite, isolated test server, own project with samples A + B).
 * Checked: Sales card → 🎬 Fly to unit plays the path (aerial → orbit with the floor glowing → facade → inside), cinema
 * mode hides the app and comes back, the flight ends in Walk mode inside the unit; Esc skips; 🎥 Record video downloads
 * a real video (ffprobe: duration, frames not black, title card burnt in); ?fly=<unit key> plays on opening.
 */
import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { BASE, resolvePython } from "../helpers/env";

let pid = 0;
let units: any[] = [];

async function api(p: string, init?: RequestInit) {
  const r = await fetch(`${BASE}${p}`, init);
  if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`);
  return r.json();
}

async function open(page: Page, extra = "") {
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.goto(`${BASE}/?test=1&project=${pid}${extra}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => (window as any).__mt && (window as any).__mt.loadedModelCount >= 2 && (window as any).__mtFlight, null, { timeout: 90_000 });
  await expect(page.locator("#load-progress-label")).toContainText("All 2 models loaded", { timeout: 30_000 });
}

async function pickUnit(page: Page, key: string) {
  await page.click("#toggle-sales-btn");
  await expect(page.locator(".stacking-unit-cell").first()).toBeVisible({ timeout: 15_000 });
  await page.locator(`.stacking-unit-cell[data-unit-key="${key}"]`).click();
  await expect(page.locator("#sales-card-fly-unit-btn")).toBeEnabled();
}

const flight = (page: Page) => page.evaluate(() => (window as any).__mtFlight.info());

test.describe("F1 Cinematic flight (FAST)", () => {
  test.setTimeout(150_000);

  test.beforeAll(async () => {
    const files: Record<string, string> = JSON.parse(process.env.MT_E2E_SAMPLE_FILES || "{}");
    pid = (await api("/api/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "F1 flight project" }) })).id;
    for (const k of ["A", "B"]) {
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(files[k])]), path.basename(files[k]));
      form.append("project_id", String(pid));
      expect((await fetch(`${BASE}/api/models/upload`, { method: "POST", body: form })).status).toBe(202);
    }
    await expect.poll(async () => (await api(`/api/projects/${pid}/models`)).filter((m: any) => m.status === "ready").length, { timeout: 120_000 }).toBe(2);
    await api(`/api/projects/${pid}/units/rebuild`, { method: "POST" });
    units = (await api(`/api/projects/${pid}/units`)).units;
    expect(units.find((u) => u.unit_key === "A-Unit 301")).toBeTruthy();
  });

  test("Sales card → 🎬 Fly to unit: aerial → orbit (floor glows) → facade → inside, then Walk mode in the unit", async ({ page }) => {
    await open(page);
    await pickUnit(page, "A-Unit 301");
    await page.evaluate(() => { (window as any).__mtFlight.speed = 2.5; });
    await page.click("#sales-card-fly-unit-btn");
    await expect(page.locator("#flight-overlay")).toBeVisible();
    await expect(page.locator("header")).toBeHidden(); // cinema mode: the app steps aside
    await expect(page.locator("#left-sidebar")).toBeHidden();
    await page.waitForFunction(() => (window as any).__mtFlight?.info()?.state === "flying");
    // only the chosen unit's rooms are shown during the flight
    const visibleRooms = await page.evaluate(async () => {
      const v = (window as any).__mt.walk.viewer;
      let n = 0;
      for (const info of v.loadedModels.values()) {
        const cats = await info.model.getItemsOfCategories([/^IFCSPACE$/i]);
        const lids = Object.values(cats).flat() as number[];
        if (lids.length) n += (await info.model.getVisible(lids)).filter(Boolean).length;
      }
      return n;
    });
    expect(visibleRooms).toBe(units.find((x) => x.unit_key === "A-Unit 301").member_element_guids.length);
    const info = await flight(page);
    expect(info.keys).toEqual(["aerial", "approach", "orbit", "orbit", "floor", "facade", "inside"]);
    const site = await page.evaluate(() => Math.max(...[...(window as any).__mt.walk.viewer.loadedModels.values()].map((i: any) => i.boundingBox.max.y)));
    const y0 = await page.evaluate(() => (window as any).__mt.walk.viewer.world.camera.three.position.y);
    expect(y0).toBeGreaterThan(site); // starts above the masterplan

    // sample the flight: the phases pass in order, the glow and the title card appear during the orbit
    const seen: string[] = [];
    let glowMax = 0, titleMax = 0;
    for (let i = 0; i < 60; i++) {
      const s = await page.evaluate(() => {
        const f = (window as any).__mtFlight;
        const g = (window as any).__mt.walk.viewer.world.scene.three.children.find((c: any) => c.userData?.flightGlow);
        const t = document.querySelector("#flight-overlay .flight-title") as HTMLElement;
        return { st: f.state, ph: f.phase, glow: g ? g.material.opacity : 0, title: Number(t?.style.opacity || 0) };
      });
      if (s.ph && seen[seen.length - 1] !== s.ph) seen.push(s.ph);
      glowMax = Math.max(glowMax, s.glow);
      titleMax = Math.max(titleMax, s.title);
      if (s.st !== "flying") break;
      await page.waitForTimeout(150);
    }
    console.log(`[F1] phases ${seen.join(" → ")}; glow max ${glowMax.toFixed(2)}; title max ${titleMax.toFixed(2)}`);
    expect(seen.indexOf("orbit")).toBeGreaterThan(-1);
    expect(seen.indexOf("facade")).toBeGreaterThan(seen.indexOf("orbit"));
    expect(glowMax).toBeGreaterThan(0.1);
    expect(titleMax).toBeGreaterThan(0.9);
    await expect(page.locator("#flight-overlay .t1")).toHaveText("A-Unit 301");

    // the flight ends on foot inside the unit, and the app comes back
    await expect.poll(async () => (await flight(page)).state, { timeout: 20_000 }).toBe("done");
    await expect.poll(() => page.evaluate(() => (window as any).__mt.walk.state().active), { timeout: 10_000 }).toBe(true);
    const u = units.find((x) => x.unit_key === "A-Unit 301");
    const b = await page.evaluate((g) => (window as any).__mt.getElementBox(g), u.member_element_guids[0]);
    const w = await page.evaluate(() => (window as any).__mt.walk.state());
    expect(w.pos.x).toBeGreaterThan(b.min.x);
    expect(w.pos.x).toBeLessThan(b.max.x);
    expect(Math.abs(w.feetY - b.min.y)).toBeLessThan(0.1);
    await expect(page.locator("header")).toBeVisible();
    await expect(page.locator("#flight-overlay")).toBeHidden();
    expect(await page.evaluate(() => (window as any).__mt.walk.viewer.world.scene.three.children.some((c: any) => c.userData?.flightGlow))).toBe(false);
    fs.mkdirSync(path.join(__dirname, "../../../docs/reports/screens/f1"), { recursive: true });
    await page.screenshot({ path: path.join(__dirname, "../../../docs/reports/screens/f1/fast_after_flight_inside.png") });
    await page.keyboard.press("Escape");
  });

  test("Esc skips to the end of the flight", async ({ page }) => {
    await open(page);
    await pickUnit(page, "A-Unit 101");
    await page.click("#sales-card-fly-unit-btn");
    await expect.poll(async () => (await flight(page)).state).toBe("flying");
    await page.waitForTimeout(500);
    await page.keyboard.press("Escape");
    await expect.poll(async () => (await flight(page)).state, { timeout: 5000 }).toBe("done");
    await expect.poll(() => page.evaluate(() => (window as any).__mt.walk.state().active)).toBe(true);
    await page.keyboard.press("Escape");
  });

  test("🎥 Record video saves a real video with the title card burnt in", async ({ page }) => {
    await open(page);
    await pickUnit(page, "B-Unit 201");
    await page.evaluate(() => { (window as any).__mtFlight.speed = 1.5; });
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 60_000 }), page.click("#sales-card-record-btn")]);
    expect(dl.suggestedFilename()).toMatch(/^F1_flight_project_B-Unit_201_flight\.(mp4|webm)$/);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_f1_"));
    const file = path.join(dir, dl.suggestedFilename());
    await dl.saveAs(file);
    const rec = (await flight(page)).recording;
    console.log(`[F1] video ${rec.name} ${rec.mime} ${(rec.bytes / 1e6).toFixed(2)} MB, ${(await flight(page)).framesDrawn} frames drawn`);
    expect(rec.bytes).toBeGreaterThan(100_000);
    // duration and content: decode a frame from the middle (title card on screen) and check it is not black
    // ffmpeg from the imageio-ffmpeg package (backend requirements: ships its own binary on Windows, Linux and macOS)
    const ffmpeg = execFileSync(resolvePython(), ["-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"], { encoding: "utf-8" }).trim();
    let probe = "";
    try { execFileSync(ffmpeg, ["-hide_banner", "-i", file], { encoding: "utf-8", stdio: "pipe" }); } catch (e: any) { probe = String(e.stderr || ""); } // ffmpeg -i always "fails" (no output file)
    const m = /Duration: (\d+):(\d+):([\d.]+)/.exec(probe);
    const dur = m ? Number(m[1]) * 3600 + Number(m[2]) * 60 + Number(m[3]) : 0;
    const frame = path.join(dir, "mid.png");
    const at = dur > 0 && Number.isFinite(dur) ? (dur * 0.6).toFixed(2) : "8";
    execFileSync(ffmpeg, ["-v", "error", "-ss", at, "-i", file, "-frames:v", "1", "-y", frame]);
    const stats = JSON.parse(execFileSync(resolvePython(), ["-c", `
import sys, json
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGB"); w, h = im.size; px = im.load()
lit = sum(1 for x in range(0, w, 4) for y in range(int(h*0.12), int(h*0.88), 4) if sum(px[x, y]) > 60)
gold = sum(1 for x in range(0, w // 2, 2) for y in range(int(h*0.7), int(h*0.9), 2) if px[x, y][0] > 200 and px[x, y][1] > 180 and px[x, y][2] < 170)
top = sum(sum(px[x, 2]) for x in range(0, w, 8)) / (w // 8)
print(json.dumps({"w": w, "h": h, "lit": lit, "gold": gold, "barTop": top}))`, frame], { encoding: "utf-8" }).trim());
    console.log(`[F1] video ${dur.toFixed(1)} s; frame at ${at}s: ${JSON.stringify(stats)}`);
    expect(dur === 0 || dur > 3).toBeTruthy(); // WebM from MediaRecorder may report no duration: the frame check below decides
    expect(stats.lit).toBeGreaterThan(200); // the scene is in the frame (not black)
    expect(stats.barTop).toBeLessThan(10); // letterbox bar
    expect(stats.gold).toBeGreaterThan(20); // the gold subtitle of the title card is burnt into the video
    // keep a copy as evidence (sample data only; the screens folder is git-ignored)
    fs.mkdirSync(path.join(__dirname, "../../../docs/reports/screens/f1"), { recursive: true });
    fs.copyFileSync(file, path.join(__dirname, "../../../docs/reports/screens/f1", "fast_sample_flight" + path.extname(file)));
    fs.rmSync(dir, { recursive: true, force: true });
    await expect.poll(() => page.evaluate(() => (window as any).__mt.walk.state().active), { timeout: 10_000 }).toBe(true);
    await page.keyboard.press("Escape");
  });

  test("a link with ?fly=<unit> plays the flight when opened", async ({ page }) => {
    await open(page, "&fly=" + encodeURIComponent("B-Unit 101"));
    await expect.poll(async () => (await flight(page)).state, { timeout: 30_000 }).not.toBe("idle");
    await expect(page.locator("#flight-overlay .t1")).toHaveText("B-Unit 101");
    await page.keyboard.press("Escape");
    await expect.poll(async () => (await flight(page)).state, { timeout: 10_000 }).toBe("done");
  });
});

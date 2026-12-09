/**
 * Pixel checks on what is actually on screen.
 *
 * Reading the WebGL canvas with gl.readPixels outside a render returns a cleared buffer (all zeros) because the
 * viewer does not keep its drawing buffer, so every pixel looked "non-background" and a 5% check could never fail.
 * These helpers decode a real Playwright screenshot of the canvas instead.
 */
import type { Page } from "@playwright/test";

export const VIEWER_BACKGROUND = { r: 0x13, g: 0x17, b: 0x1f }; // viewer.ts backgroundColor 0x13171f

const decodeInPage = async (page: Page, png: Buffer, mode: "percent" | "pixel", x = 0, y = 0) =>
  page.evaluate(
    async ({ b64, mode, x, y, bg }) => {
      const bin = atob(b64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const bmp = await createImageBitmap(new Blob([bytes], { type: "image/png" }));
      const c = document.createElement("canvas");
      c.width = bmp.width;
      c.height = bmp.height;
      const ctx = c.getContext("2d")!;
      ctx.drawImage(bmp, 0, 0);
      if (mode === "pixel") {
        const d = ctx.getImageData(Math.round(x), Math.round(y), 1, 1).data;
        return { r: d[0], g: d[1], b: d[2], a: d[3] };
      }
      const d = ctx.getImageData(0, 0, bmp.width, bmp.height).data;
      let n = 0;
      for (let i = 0; i < d.length; i += 4) {
        if (Math.abs(d[i] - bg.r) > 15 || Math.abs(d[i + 1] - bg.g) > 15 || Math.abs(d[i + 2] - bg.b) > 15) n++;
      }
      return +((n / (bmp.width * bmp.height)) * 100).toFixed(2);
    },
    { b64: png.toString("base64"), mode, x, y, bg: VIEWER_BACKGROUND },
  );

/** Percentage of the 3D view's on-screen pixels that are not the viewer background colour. */
export async function screenNonBackgroundPercent(page: Page): Promise<number> {
  const png = await page.locator("#viewer-container canvas").screenshot();
  return (await decodeInPage(page, png, "percent")) as number;
}

/** Colour of the on-screen pixel at page coordinates (x, y), taken from a real screenshot. */
export async function screenPixel(page: Page, x: number, y: number): Promise<{ r: number; g: number; b: number; a: number }> {
  const png = await page.screenshot({ clip: { x: Math.round(x), y: Math.round(y), width: 1, height: 1 } });
  return (await decodeInPage(page, png, "pixel", 0, 0)) as { r: number; g: number; b: number; a: number };
}

/**
 * Negative control: point the camera at the empty sky, measure, and restore the view.
 * Proves the measurement can report "nothing visible", so a pass of the real check means something.
 */
export async function skyPercent(page: Page): Promise<number> {
  const vp = await page.evaluate(() => (window as any).__mt.getViewpointData());
  const p = vp.camera_position;
  await page.evaluate(
    (p) =>
      (window as any).__mt.restoreViewpointData({
        camera_position: p,
        camera_target: { x: p.x + 0.001, y: p.y + 100000, z: p.z + 0.001 },
      }),
    p,
  );
  await page.waitForTimeout(800);
  const pct = await screenNonBackgroundPercent(page);
  await page.evaluate((vp) => (window as any).__mt.restoreViewpointData(vp), vp);
  await page.waitForTimeout(800);
  return pct;
}

/** Percentage of the 3D view's on-screen pixels close to one of the given colours (hex), from a real screenshot. */
export async function screenColourPercent(page: Page, hexes: string[], tolerance = 40): Promise<number> {
  const png = await page.locator("#viewer-container canvas").screenshot();
  const cols = hexes.map((h) => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)]);
  return page.evaluate(
    async ({ b64, cols, tol }) => {
      const bin = atob(b64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const bmp = await createImageBitmap(new Blob([bytes], { type: "image/png" }));
      const c = document.createElement("canvas");
      c.width = bmp.width;
      c.height = bmp.height;
      const ctx = c.getContext("2d")!;
      ctx.drawImage(bmp, 0, 0);
      const d = ctx.getImageData(0, 0, bmp.width, bmp.height).data;
      let n = 0;
      for (let i = 0; i < d.length; i += 4) {
        for (const [r, g, b] of cols) {
          if (Math.abs(d[i] - r) <= tol && Math.abs(d[i + 1] - g) <= tol && Math.abs(d[i + 2] - b) <= tol) {
            n++;
            break;
          }
        }
      }
      return +((n / (bmp.width * bmp.height)) * 100).toFixed(3);
    },
    { b64: png.toString("base64"), cols, tol: tolerance },
  );
}

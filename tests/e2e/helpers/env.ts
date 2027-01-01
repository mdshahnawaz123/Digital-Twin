/**
 * Shared settings for the Playwright suites.
 *
 * FAST suite: global-setup.fast.ts starts ONE isolated backend on a free port with a temporary MT_DATA_DIR,
 * seeds a fixture project and exports MT_E2E_BASE / MT_E2E_FIXTURE_PROJECT_ID / MT_E2E_DATA_DIR.
 * It never touches the owner's app on 127.0.0.1:8810 or data/.
 */
import fs from "node:fs";
import path from "node:path";

export const repoRoot = path.resolve(__dirname, "../../..");
export const backendDir = path.resolve(repoRoot, "backend");

/** Python of the backend venv on Windows or Linux/macOS (override with MT_PYTHON). */
export function resolvePython(): string {
  if (process.env.MT_PYTHON) return process.env.MT_PYTHON;
  const win = path.resolve(backendDir, ".venv/Scripts/python.exe");
  if (fs.existsSync(win)) return win;
  const posix = path.resolve(backendDir, ".venv/bin/python");
  if (fs.existsSync(posix)) return posix;
  return process.platform === "win32" ? "python" : "python3";
}

export const pythonExe = resolvePython();

/** Base URL of the backend under test (no trailing slash). */
export const BASE: string = (process.env.MT_E2E_BASE || "http://127.0.0.1:8811").replace(/\/$/, "");

/** Project seeded by the fast global setup (samples A, B, C + unassigned-element fixture). */
export const FIXTURE_PROJECT_ID: number = Number(process.env.MT_E2E_FIXTURE_PROJECT_ID || "0");

/** Number of ready models in the fixture project. */
export const FIXTURE_MODEL_COUNT: number = Number(process.env.MT_E2E_FIXTURE_MODEL_COUNT || "0");

/** Temporary data dir of the fast-suite server (for direct DB fixtures). */
export const E2E_DATA_DIR: string = process.env.MT_E2E_DATA_DIR || "";

/** Screenshots: test-results, or docs/reports/<subdir> for an evidence run (MT_E2E_EVIDENCE=1). */
export function screensDir(subdir: string): string {
  const dir = process.env.MT_E2E_EVIDENCE === "1"
    ? path.resolve(repoRoot, "docs/reports", subdir)
    : path.resolve(repoRoot, "tests/e2e/test-results/screens", subdir);
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

/** A free TCP port on 127.0.0.1 (for spec files that start their own backend). */
export async function freePort(): Promise<number> {
  const net = await import("node:net");
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const port = (srv.address() as import("node:net").AddressInfo).port;
      srv.close(() => resolve(port));
    });
  });
}

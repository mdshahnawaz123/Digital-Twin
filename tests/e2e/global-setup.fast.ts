/**
 * FAST suite global setup: one isolated backend + one seeded fixture project.
 * - free TCP port (never 8810, so the owner's running app is never touched)
 * - temporary MT_DATA_DIR, auth disabled
 * - fixture project: sample A, B, C + an "unassigned elements" fixture, all processed to "ready"
 */
import { spawn, execFileSync } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { backendDir, pythonExe, repoRoot } from "./helpers/env";

const STATE_FILE = path.resolve(__dirname, "test-results", ".fast-server.json");

async function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const port = (srv.address() as net.AddressInfo).port;
      srv.close(() => resolve(port));
    });
  });
}

async function waitHealthy(base: string, seconds: number): Promise<void> {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) {
    try {
      const r = await fetch(`${base}/health`);
      if (r.ok) return;
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 300));
  }
  throw new Error(`Fast-suite backend did not become healthy at ${base}`);
}

export default async function globalSetup(): Promise<void> {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_fast_data_"));
  const samplesDir = fs.mkdtempSync(path.join(os.tmpdir(), "mt_fast_samples_"));
  const port = Number(process.env.MT_E2E_PORT || (await freePort()));
  if (port === 8810) throw new Error("The fast suite must not use port 8810 (the owner's app).");
  const base = `http://127.0.0.1:${port}`;

  // 1. Generate fixture IFC files (sample A/B/C + a model with elements outside any storey)
  const gen = [
    "import json, sys",
    "from pathlib import Path",
    `sys.path.insert(0, ${JSON.stringify(repoRoot)})`,
    "from app.sample_generator import generate_all_samples",
    "from tests.fixtures.generators.generate_phase_b_fixtures import create_unassigned_fixture",
    `d = Path(${JSON.stringify(samplesDir)})`,
    "meta = generate_all_samples(d)",
    "u = create_unassigned_fixture(d / 'fixture_unassigned.ifc')",
    "print(json.dumps({'A': str(meta['A']['filepath']), 'B': str(meta['B']['filepath']), 'C': str(meta['C']['filepath']), 'U': str(u)}))",
  ].join("\n");
  const genOut = execFileSync(pythonExe, ["-c", gen], {
    cwd: backendDir,
    env: { ...process.env, MT_DATA_DIR: dataDir },
    encoding: "utf-8",
  });
  const files = JSON.parse(genOut.trim().split(/\r?\n/).pop() as string) as Record<string, string>;

  // 2. Start the isolated backend
  const proc = spawn(pythonExe, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(port)], {
    cwd: backendDir,
    env: { ...process.env, MT_DATA_DIR: dataDir, MT_AUTH_ENABLED: "false" },
    stdio: ["ignore", "pipe", "pipe"],
    detached: process.platform !== "win32",
  });
  const logFile = fs.createWriteStream(path.join(dataDir, "server.log"));
  proc.stdout?.pipe(logFile);
  proc.stderr?.pipe(logFile);
  await waitHealthy(base, 60);

  // 3. Seed the fixture project
  const pr = await fetch(`${base}/api/projects`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "E2E Fixture Project", description: "fast suite fixture" }),
  });
  if (pr.status !== 201) throw new Error(`Could not create fixture project: ${pr.status} ${await pr.text()}`);
  const project = (await pr.json()) as { id: number };

  const modelIds: number[] = [];
  for (const key of ["A", "B", "C", "U"]) {
    const fp = files[key];
    const form = new FormData();
    form.append("file", new Blob([fs.readFileSync(fp)]), path.basename(fp));
    form.append("project_id", String(project.id));
    const up = await fetch(`${base}/api/models/upload`, { method: "POST", body: form });
    if (up.status !== 202) throw new Error(`Upload of ${fp} failed: ${up.status} ${await up.text()}`);
    modelIds.push(((await up.json()) as { id: number }).id);
  }

  // 4. Wait until every fixture model is ready
  const deadline = Date.now() + 120_000;
  for (;;) {
    const r = await fetch(`${base}/api/projects/${project.id}/models`);
    const models = (await r.json()) as Array<{ id: number; status: string; error?: string }>;
    const failed = models.filter((m) => m.status === "failed");
    if (failed.length) throw new Error(`Fixture model(s) failed: ${JSON.stringify(failed)}`);
    if (models.length === modelIds.length && models.every((m) => m.status === "ready")) break;
    if (Date.now() > deadline) throw new Error(`Fixture models not ready: ${JSON.stringify(models)}`);
    await new Promise((r) => setTimeout(r, 500));
  }

  process.env.MT_E2E_BASE = base;
  process.env.MT_E2E_FIXTURE_PROJECT_ID = String(project.id);
  process.env.MT_E2E_FIXTURE_MODEL_COUNT = String(modelIds.length);
  process.env.MT_E2E_DATA_DIR = dataDir;
  process.env.MT_E2E_SAMPLE_FILES = JSON.stringify(files);

  fs.mkdirSync(path.dirname(STATE_FILE), { recursive: true });
  fs.writeFileSync(
    STATE_FILE,
    JSON.stringify({ pid: proc.pid, base, dataDir, samplesDir, projectId: project.id, modelIds }, null, 2),
  );
  console.log(`[fast-setup] backend ${base} (temp data ${dataDir}), fixture project ${project.id}, models ${modelIds.join(",")}`);
}

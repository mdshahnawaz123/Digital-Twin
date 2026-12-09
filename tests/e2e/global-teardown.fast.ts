/** FAST suite teardown: stop the isolated backend and delete its temporary data. */
import { execSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const STATE_FILE = path.resolve(__dirname, "test-results", ".fast-server.json");

export default async function globalTeardown(): Promise<void> {
  if (!fs.existsSync(STATE_FILE)) return;
  const st = JSON.parse(fs.readFileSync(STATE_FILE, "utf-8")) as { pid: number; dataDir: string; samplesDir: string };
  try {
    if (process.platform === "win32") execSync(`taskkill /PID ${st.pid} /T /F`, { stdio: "ignore" });
    else process.kill(-st.pid, "SIGTERM");
  } catch {
    /* already stopped */
  }
  await new Promise((r) => setTimeout(r, 1000));
  for (const d of [st.dataDir, st.samplesDir]) {
    try {
      fs.rmSync(d, { recursive: true, force: true });
    } catch {
      /* Windows may still hold a lock briefly; temp dir is harmless */
    }
  }
  fs.rmSync(STATE_FILE, { force: true });
}

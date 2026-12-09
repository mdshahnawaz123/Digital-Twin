/** REAL-DATA suite guard: fail the run if any table of the real project changed during the tests. */
import fs from "node:fs";
import path from "node:path";
import { fingerprint, REAL_STATE } from "./global-setup.real";

type FP = {
  tables: Record<string, { rows: number; sha256: string }>;
  whole_db?: { tables: Record<string, number>; sha256: Record<string, string> };
};

export default async function globalTeardown(): Promise<void> {
  if (!fs.existsSync(REAL_STATE)) return;
  const before = JSON.parse(fs.readFileSync(REAL_STATE, "utf-8")) as FP;
  const afterFile = path.resolve(path.dirname(REAL_STATE), ".real-guard-after.json");
  const after = fingerprint(afterFile) as FP;
  const changed: string[] = [];
  const names = new Set([...Object.keys(before.tables), ...Object.keys(after.tables)]);
  for (const t of names) {
    const b = before.tables[t];
    const a = after.tables[t];
    if (!b || !a || b.rows !== a.rows || b.sha256 !== a.sha256) {
      changed.push(`${t}: rows ${b?.rows ?? "-"} -> ${a?.rows ?? "-"}${b && a && b.sha256 !== a.sha256 ? " (content changed)" : ""}`);
    }
  }
  // Whole database: no table, row, project or model may appear or disappear anywhere (not only in the real project)
  const wb = before.whole_db;
  const wa = after.whole_db;
  if (!wb || !wa) {
    changed.push("whole-database section missing from the fingerprint");
  } else {
    for (const t of new Set([...Object.keys(wb.tables), ...Object.keys(wa.tables)])) {
      if (wb.tables[t] !== wa.tables[t]) changed.push(`[whole db] ${t}: rows ${wb.tables[t] ?? "-"} -> ${wa.tables[t] ?? "-"}`);
    }
    for (const t of new Set([...Object.keys(wb.sha256), ...Object.keys(wa.sha256)])) {
      if (wb.sha256[t] !== wa.sha256[t]) changed.push(`[whole db] ${t}: content changed`);
    }
  }
  if (changed.length) {
    throw new Error(`[real-guard] FAILED: the real-data suite modified the database:\n  ${changed.join("\n  ")}`);
  }
  console.log(
    `[real-guard] PASSED: ${names.size} tables of the real project unchanged (row counts + SHA-256); ` +
      `whole database unchanged (${Object.keys(wa!.tables).length} tables, projects and model_files rows).`,
  );
}

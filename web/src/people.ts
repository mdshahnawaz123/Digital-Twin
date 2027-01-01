// Names for people. On the web version a sign-in name is an account number ("rea:…"), which tells a reader nothing.
import { getAuthHeaders } from "./api";
import { t } from "./i18n";

let names: Record<string, string> = {};

export async function loadPeople(): Promise<void> {
  try {
    const r = await fetch("/api/people", { headers: getAuthHeaders() });
    if (r.ok) names = await r.json();
  } catch { /* the lists say "Team member" */ }
}

export function personName(username: unknown): string {
  const u = String(username ?? "");
  return names[u] || (/^rea:[0-9a-f]{32}$/.test(u) ? t("projects.teamMember") : u);
}

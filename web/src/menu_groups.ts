/**
 * Groups the Project ▾ menu under headings. Items are appended by many modules at different times, so one
 * MutationObserver re-sorts the panel whenever children change. Button ids are never changed.
 */

import { t } from "./i18n";

export const MENU_GROUPS = ["Models & data", "Coordinate", "Quantities & cost", "Deliver", "Sales", "Admin"] as const;
export type MenuGroup = (typeof MENU_GROUPS)[number];

const GROUP_I18N: Record<MenuGroup, string> = {
  "Models & data": "header.groupModelsData",
  Coordinate: "header.groupCoordinate",
  "Quantities & cost": "header.groupQuantitiesCost",
  Deliver: "header.groupDeliver",
  Sales: "header.groupSales",
  Admin: "header.groupAdmin",
};

/** Button id → [group, order within the group]. Unknown ids fall into "Models & data", after the known ones. */
export const PROJECT_MENU_MAP: Record<string, [MenuGroup, number]> = {
  "toggle-acc-btn": ["Models & data", 10],
  "toggle-buildings-btn": ["Models & data", 20],
  "toggle-spaces-btn": ["Models & data", 30],
  "toggle-health-menu-btn": ["Models & data", 40],
  "toggle-checks-btn": ["Models & data", 50],
  "toggle-ids-btn": ["Models & data", 55],
  "toggle-schedules-btn": ["Models & data", 60],
  "toggle-boards-btn": ["Models & data", 70],
  "toggle-issues-btn": ["Coordinate", 10],
  "toggle-markup-btn": ["Coordinate", 15],
  "toggle-snags-menu-btn": ["Coordinate", 20],
  "toggle-compare-btn": ["Coordinate", 30],
  "toggle-revision-menu-btn": ["Coordinate", 40],
  "toggle-design-options-btn": ["Coordinate", 50],
  "toggle-concepts-btn": ["Coordinate", 60],
  "toggle-drift-btn": ["Coordinate", 70],
  "toggle-ai-changes-btn": ["Coordinate", 80],
  "toggle-boq-btn": ["Quantities & cost", 10],
  "toggle-cost-menu-btn": ["Quantities & cost", 20],
  "toggle-progress-menu-btn": ["Quantities & cost", 30],
  "toggle-handover-btn": ["Deliver", 10],
  "toggle-info-status-btn": ["Deliver", 12],
  "toggle-fm-btn": ["Deliver", 14],
  "toggle-weekly-report-menu-btn": ["Deliver", 20],
  "toggle-film-menu-btn": ["Deliver", 30],
  "toggle-share-btn": ["Deliver", 40],
  "export-gis-btn": ["Deliver", 50],
  "toggle-sales-menu-btn": ["Sales", 10],
  "toggle-dashboard-menu-btn": ["Sales", 20],
  "rename-project-btn": ["Admin", 2],
  "delete-project-btn": ["Admin", 4],
  "toggle-firm-menu-btn": ["Admin", 10],
  "toggle-api-keys-btn": ["Admin", 20],
};

function slug(g: string): string {
  return g.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

function keyOf(el: Element): [number, number] {
  const m = PROJECT_MENU_MAP[el.id];
  if (m) return [MENU_GROUPS.indexOf(m[0]), m[1]];
  return [0, 1000];
}

function isShown(el: HTMLElement): boolean {
  return el.style.display !== "none" && !el.hidden;
}

/** Put headings and items in group order; hide a heading whose group has no visible item. Returns true if the DOM changed. */
export function sortMenuPanel(panel: HTMLElement): boolean {
  const heads = new Map<number, HTMLElement>();
  MENU_GROUPS.forEach((g, i) => {
    let h = panel.querySelector<HTMLElement>(`:scope > .menu-group-heading[data-group="${slug(g)}"]`);
    if (!h) {
      h = document.createElement("div");
      h.className = "menu-group-heading";
      h.setAttribute("role", "presentation");
      h.dataset.group = slug(g);
      h.dataset.i18n = GROUP_I18N[g];
      h.textContent = t(GROUP_I18N[g]);
    } else {
      h.dataset.i18n = GROUP_I18N[g];
      h.textContent = t(GROUP_I18N[g]);
    }
    heads.set(i, h);
  });
  const items = Array.from(panel.children).filter((c) => !c.classList.contains("menu-group-heading")) as HTMLElement[];
  const withIdx = items.map((el, i) => ({ el, k: keyOf(el), i }));
  withIdx.sort((a, b) => a.k[0] - b.k[0] || a.k[1] - b.k[1] || a.i - b.i);
  const desired: HTMLElement[] = [];
  MENU_GROUPS.forEach((_, gi) => {
    const members = withIdx.filter((x) => x.k[0] === gi).map((x) => x.el);
    const h = heads.get(gi)!;
    const want = members.some(isShown) ? "" : "none";
    if (h.style.display !== want) h.style.display = want;
    desired.push(h, ...members);
  });
  const current = Array.from(panel.children);
  if (current.length === desired.length && current.every((c, i) => c === desired[i])) return false;
  desired.forEach((el) => panel.appendChild(el));
  return true;
}

/** Install the grouping on #menu-project-panel (idempotent). */
export function setupProjectMenuGroups(): void {
  const panel = document.getElementById("menu-project-panel");
  if (!panel || panel.dataset.grouped) return;
  panel.dataset.grouped = "1";
  const obs = new MutationObserver(() => {
    obs.disconnect();
    try { sortMenuPanel(panel); } finally {
      obs.observe(panel, { childList: true, subtree: true, attributes: true, attributeFilter: ["style", "hidden"] });
    }
  });
  sortMenuPanel(panel);
  obs.observe(panel, { childList: true, subtree: true, attributes: true, attributeFilter: ["style", "hidden"] });
}

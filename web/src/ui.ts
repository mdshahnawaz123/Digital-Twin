/**
 * Q2 usability: grouped toolbar menus, keyboard shortcuts, help overlay and the search box.
 * Pure DOM wiring; the 3D/actions are passed in by main.ts.
 */
import type { SearchResultItem } from "./api";
import { t } from "./i18n";

/* ------------------------------------------------------------------ menus */

export function closeAllMenus(except?: Element | null): boolean {
  let closed = false;
  document.querySelectorAll<HTMLElement>(".menu.open").forEach((m) => {
    if (m === except) return;
    m.classList.remove("open");
    m.querySelector(".menu-trigger")?.setAttribute("aria-expanded", "false");
    closed = true;
  });
  return closed;
}

export function setupMenus(): void {
  document.querySelectorAll<HTMLElement>(".menu").forEach((menu) => {
    const trigger = menu.querySelector<HTMLElement>(".menu-trigger");
    const panel = menu.querySelector<HTMLElement>(".menu-panel");
    if (!trigger || !panel) return;
    trigger.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = !menu.classList.contains("open");
      closeAllMenus(menu);
      menu.classList.toggle("open", open);
      trigger.setAttribute("aria-expanded", String(open));
    });
    // A command closes its menu; form fields (colour-by select, checkboxes) keep it open
    panel.addEventListener("click", (e) => {
      const target = e.target as HTMLElement;
      if (target.closest("button.menu-item")) closeAllMenus();
      e.stopPropagation();
    });
  });
  document.addEventListener("click", () => closeAllMenus());
}

/* ------------------------------------------------------------------ toast + docks */

let toastTimer: number | undefined;

/** Small non-blocking message, bottom centre; hides itself after 4 s. */
export function toast(text: string, kind: "info" | "warn" | "error" | "ok" = "info"): void {
  let el = document.getElementById("app-toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "app-toast";
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    document.body.appendChild(el);
  }
  el.className = `app-toast toast-${kind}`;
  el.textContent = text;
  el.style.display = "";
  if (toastTimer) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => { if (el) el.style.display = "none"; }, 4000);
}

export const NO_PROJECT_MSG = "Choose or create a project first";

/** Returns true when a project is selected; otherwise shows the "no project" toast. */
export function requireProject(pid: number | null | undefined): pid is number {
  if (pid) return true;
  toast(NO_PROJECT_MSG, "warn");
  return false;
}

/** The right-side docks (Sales, Dashboard, Progress, Cost) share one position: opening one closes the others
 * through their own close buttons (so each tool can clean up, e.g. 4D colours). */
export function openDock(id: string): void {
  document.querySelectorAll<HTMLElement>(".sales-dock").forEach((d) => {
    if (d.id === id || d.style.display === "none") return;
    const close = d.querySelector<HTMLElement>(".modal-close-btn");
    if (close) close.click();
    if (d.style.display !== "none") d.style.display = "none";
  });
}

/* ------------------------------------------------------------------ help */

export function toggleHelp(show?: boolean): void {
  const overlay = document.getElementById("help-overlay");
  if (!overlay) return;
  const visible = overlay.style.display === "flex";
  overlay.style.display = (show ?? !visible) ? "flex" : "none";
}

export function setupHelp(): void {
  document.getElementById("help-btn")?.addEventListener("click", () => toggleHelp(true));
  document.getElementById("close-help-btn")?.addEventListener("click", () => toggleHelp(false));
  document.getElementById("help-overlay")?.addEventListener("click", (e) => {
    if (e.target === e.currentTarget) toggleHelp(false);
  });
}

/* ------------------------------------------------------------------ shortcuts */

export interface ShortcutActions {
  fitAll: () => void;
  topView: () => void;
  clearSelection: () => void;
  focusSearch: () => void;
  /** Shift+H: unhide everything. */
  showAll?: () => void;
}

/** Click a control only if it is on screen (used by shortcuts so they reuse the existing buttons). */
function clickIfVisible(id: string): boolean {
  const el = document.getElementById(id);
  if (!el || el.getClientRects().length === 0 || (el as HTMLButtonElement).disabled) return false;
  el.click();
  return true;
}

function isTyping(el: Element | null): boolean {
  if (!el) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (el as HTMLElement).isContentEditable;
}

/** Visible modal dialogs (the app's dialogs are elements with an id ending in "-modal"). */
export function openModals(): HTMLElement[] {
  return Array.from(document.querySelectorAll<HTMLElement>('[id$="-modal"]')).filter(
    (m) => getComputedStyle(m).display !== "none" && m.getClientRects().length > 0,
  );
}

export function setupShortcuts(actions: ShortcutActions): void {
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "Escape") {
      const search = document.getElementById("search-results");
      if (search && search.style.display !== "none") {
        search.style.display = "none";
        (document.activeElement as HTMLElement | null)?.blur();
        return;
      }
      if (closeAllMenus()) return;
      const help = document.getElementById("help-overlay");
      if (help && help.style.display === "flex") {
        toggleHelp(false);
        return;
      }
      const modals = openModals();
      if (modals.length) {
        const top = modals[modals.length - 1];
        const close = top.querySelector<HTMLElement>(".modal-close-btn");
        if (close) close.click();
        else top.style.display = "none";
        return;
      }
      if (isTyping(document.activeElement)) {
        (document.activeElement as HTMLElement).blur();
        return;
      }
      actions.clearSelection();
      return;
    }
    if (isTyping(document.activeElement)) return;
    if (e.key === "/") {
      e.preventDefault();
      actions.focusSearch();
    } else if (e.key === "f" || e.key === "F") {
      e.preventDefault();
      actions.fitAll();
    } else if (e.key === "t" || e.key === "T") {
      e.preventDefault();
      actions.topView();
    } else if (document.body.classList.contains("cinema") && /^[hHiImMsS]$/.test(e.key)) {
      return; // flight / tour playback: no viewer shortcuts
    } else if ((e.key === "h" || e.key === "H") && e.shiftKey) {
      e.preventDefault();
      if (!clickIfVisible("tt-show-all")) actions.showAll?.();
    } else if (e.key === "h" || e.key === "H") {
      e.preventDefault();
      clickIfVisible("tt-hide");
    } else if (e.key === "i" || e.key === "I") {
      e.preventDefault();
      clickIfVisible("tt-only-type");
    } else if (e.key === "m" || e.key === "M") {
      e.preventDefault();
      document.getElementById("toggle-measure-btn")?.click();
    } else if (e.key === "s" || e.key === "S") {
      e.preventDefault();
      document.getElementById("toggle-section-btn")?.click();
    } else if (e.key === "?") {
      e.preventDefault();
      toggleHelp();
    }
  });
}

/* ------------------------------------------------------------------ search */

export interface SearchDeps {
  getProjectId: () => number | null;
  search: (projectId: number, q: string, signal: AbortSignal) => Promise<{ results: SearchResultItem[]; totals: Record<string, number> }>;
  onSelect: (item: SearchResultItem) => void | Promise<void>;
}

const GROUP_LABEL: Record<string, string> = { space: "Spaces", storey: "Storeys", model: "Models" };

function esc(s: string): string {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[c] as string);
}

export function setupSearch(deps: SearchDeps): { focus: () => void } {
  const input = document.getElementById("global-search-input") as HTMLInputElement | null;
  const box = document.getElementById("search-results") as HTMLElement | null;
  if (!input || !box) return { focus: () => {} };
  let items: SearchResultItem[] = [];
  let active = -1;
  let ctrl: AbortController | null = null;
  let timer: number | undefined;

  const hide = () => {
    box.style.display = "none";
    active = -1;
  };
  const setActive = (i: number) => {
    const rows = box.querySelectorAll<HTMLElement>(".search-result");
    rows.forEach((r, k) => r.classList.toggle("active", k === i));
    active = i;
    rows[i]?.scrollIntoView({ block: "nearest" });
  };
  const choose = async (i: number) => {
    const item = items[i];
    if (!item) return;
    hide();
    input.blur();
    await deps.onSelect(item);
  };

  const render = (totals: Record<string, number>) => {
    if (!items.length) {
      box.innerHTML = `<div class="search-empty">${esc(t("projects.searchNoMatch", { query: input.value.trim() }))}</div>`;
      box.style.display = "block";
      return;
    }
    let html = "";
    let idx = 0;
    for (const kind of ["space", "storey", "model"]) {
      const group = items.filter((x) => x.kind === kind);
      if (!group.length) continue;
      const more = (totals[kind] || 0) > group.length ? ` (showing ${group.length} of ${totals[kind]})` : "";
      html += `<div class="search-group">${GROUP_LABEL[kind]}${more}</div>`;
      for (const it of group) {
        const title = kind === "space" ? `${it.name}${it.long_name ? " · " + it.long_name : ""}` : it.name || "(unnamed)";
        html += `<button type="button" class="search-result" role="option" data-index="${idx}" data-kind="${kind}" data-global-id="${esc(it.global_id || "")}" data-model-id="${it.model_id}">
          <span class="sr-title">${esc(title)}</span><span class="sr-sub">${esc(it.context)}</span></button>`;
        idx += 1;
      }
    }
    // keep the order of the rendered rows
    items = ["space", "storey", "model"].flatMap((k) => items.filter((x) => x.kind === k));
    box.innerHTML = html;
    box.style.display = "block";
    box.querySelectorAll<HTMLElement>(".search-result").forEach((el) => {
      el.addEventListener("mousedown", (e) => e.preventDefault());
      el.addEventListener("click", () => choose(Number(el.dataset.index)));
    });
    setActive(0);
  };

  const run = async () => {
    const q = input.value.trim();
    const pid = deps.getProjectId();
    if (!q || !pid) {
      hide();
      return;
    }
    ctrl?.abort();
    ctrl = new AbortController();
    try {
      const res = await deps.search(pid, q, ctrl.signal);
      if (input.value.trim() !== q) return;
      items = res.results;
      render(res.totals || {});
    } catch (err: any) {
      if (err?.name === "AbortError") return;
      box.innerHTML = `<div class="search-empty error-state">${esc(err?.message || t("projects.searchFailed"))}</div>`;
      box.style.display = "block";
    }
  };

  input.addEventListener("input", () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(run, 120);
  });
  input.addEventListener("focus", () => {
    if (input.value.trim() && box.innerHTML) box.style.display = "block";
  });
  input.addEventListener("blur", () => window.setTimeout(hide, 150));
  input.addEventListener("keydown", (e) => {
    if (box.style.display === "none") return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive(Math.min(active + 1, items.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive(Math.max(active - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (active >= 0) choose(active);
    }
  });
  return {
    focus: () => {
      input.focus();
      input.select();
    },
  };
}

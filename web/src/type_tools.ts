/**
 * Information panel actions for the selected element (2026-11-10): select all elements of the same type (or IFC
 * class), hide the element or its whole type, show only that type, and show everything again.
 * "Type" = Revit Family and Type when the element has it, otherwise the same class and name (server: /same-type).
 */
import { apiErrorMessage, getAuthHeaders, isOldServer, OLD_SERVER_MSG } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const num = (v: number) => v.toLocaleString("en-GB");

type Items = Array<{ model_id: number; global_id: string }>;

const state: any = ((window as any).__mtTypeTools = { last: null, hidden: 0, cache: new Map<string, any>() });

function flatten(models: Record<string, string[]>): Items {
  const out: Items = [];
  for (const [mid, guids] of Object.entries(models)) for (const g of guids) out.push({ model_id: Number(mid), global_id: g });
  return out;
}

export function mountTypeTools(panel: HTMLElement, getViewer: () => any, getProjectId: () => number | null, modelId: number, globalId: string) {
  const header = panel.querySelector(".element-header");
  if (!header || panel.querySelector("#tt-bar")) return;
  const bar = document.createElement("div");
  bar.id = "tt-bar";
  bar.style.cssText = "background:#0f172a;border:1px solid #1e293b;border-radius:6px;padding:8px;margin:-8px 0 16px;display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:11px;color:#94a3b8";
  bar.innerHTML = `
    <button class="app-btn app-btn-sm" id="tt-same" title="Highlight every element of this type in 3D">◎ Select same type</button>
    <button class="app-btn app-btn-sm" id="tt-class" title="Highlight every element of this IFC class">◎ Same class</button>
    <button class="app-btn app-btn-sm" id="tt-hide" title="Hide this element">🙈 Hide</button>
    <button class="app-btn app-btn-sm" id="tt-hide-type" title="Hide every element of this type">🙈 Hide type</button>
    <button class="app-btn app-btn-sm" id="tt-only-type" title="Show only this type; hide everything else">👁 Show only type</button>
    <button class="app-btn app-btn-sm" id="tt-show-all" title="Unhide everything and clear the highlight">↺ Show all</button>
    <div id="tt-status" style="flex-basis:100%"></div>`;
  header.after(bar);
  const status = (t: string) => ((bar.querySelector("#tt-status") as HTMLElement).innerHTML = t);
  if (state.hidden) status(`${state.hidden < 0 ? "Only one type shown" : `${num(state.hidden)} hidden`}. ↺ Show all brings everything back.`);

  async function group(scope: "type" | "class") {
    const pid = getProjectId();
    if (!pid) { status("Open a project first."); return null; }
    const key = `${pid}|${modelId}|${globalId}|${scope}`;
    if (state.cache.has(key)) return state.cache.get(key);
    status("Finding the elements…");
    const q = new URLSearchParams({ model_id: String(modelId), global_id: globalId, scope });
    const r = await fetch(`/api/projects/${pid}/same-type?${q}`, { headers: getAuthHeaders() });
    if (!r.ok) { status(esc((await isOldServer(r)) ? OLD_SERVER_MSG : await apiErrorMessage(r, "Could not find the elements"))); return null; }
    const g = await r.json();
    g.items = flatten(g.models);
    if (state.cache.size > 50) state.cache.clear();
    state.cache.set(key, g);
    return g;
  }
  const v = () => getViewer();
  const run = async (fn: () => Promise<void>) => { try { await fn(); } catch (e: any) { status(esc(e?.message || e)); } };

  (bar.querySelector("#tt-same") as HTMLElement).onclick = () => run(async () => {
    const g = await group("type"); if (!g) return;
    const n = await v().highlightItems(g.items);
    state.last = { action: "select", scope: "type", label: g.label, count: g.count, shown: n };
    status(`<b style="color:#e2e8f0">${esc(g.label)}</b>: ${num(n)} highlighted <span title="${esc(g.how)}">(${esc(g.how)})</span>${n < g.count ? `, ${num(g.count - n)} in models not loaded` : ""}.`);
  });
  (bar.querySelector("#tt-class") as HTMLElement).onclick = () => run(async () => {
    const g = await group("class"); if (!g) return;
    const n = await v().highlightItems(g.items);
    state.last = { action: "select", scope: "class", label: g.label, count: g.count, shown: n };
    status(`<b style="color:#e2e8f0">${esc(g.label)}</b>: ${num(n)} highlighted.`);
  });
  (bar.querySelector("#tt-hide") as HTMLElement).onclick = () => run(async () => {
    const n = await v().hideItems([{ model_id: modelId, global_id: globalId }]);
    state.hidden = Math.max(0, state.hidden) + n;
    state.last = { action: "hide", count: n };
    status(`Hidden. ${num(state.hidden)} hidden in all. ↺ Show all brings them back.`);
  });
  (bar.querySelector("#tt-hide-type") as HTMLElement).onclick = () => run(async () => {
    const g = await group("type"); if (!g) return;
    await v().clearItemHighlights();
    const n = await v().hideItems(g.items);
    state.hidden = Math.max(0, state.hidden) + n;
    state.last = { action: "hide-type", label: g.label, count: n };
    status(`<b style="color:#e2e8f0">${esc(g.label)}</b>: ${num(n)} hidden. ↺ Show all brings them back.`);
  });
  (bar.querySelector("#tt-only-type") as HTMLElement).onclick = () => run(async () => {
    const g = await group("type"); if (!g) return;
    const n = await v().showOnlyItems(g.items);
    state.hidden = -1;
    state.last = { action: "only-type", label: g.label, count: n };
    status(`Only <b style="color:#e2e8f0">${esc(g.label)}</b> shown (${num(n)}). ↺ Show all brings everything back.`);
  });
  (bar.querySelector("#tt-show-all") as HTMLElement).onclick = () => run(async () => {
    await v().unhideAll();
    state.hidden = 0;
    state.last = { action: "show-all" };
    status("Everything visible again.");
  });
}

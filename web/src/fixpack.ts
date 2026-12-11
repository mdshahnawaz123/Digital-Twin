/**
 * R1: Revit fix pack, shown at the top of Data Health. Counts per problem (with "fixed since the last check"),
 * downloads (BCF 2.1 for Revit / Navisworks / BIMcollab, Excel for the BIM manager) and the issue list with
 * "Show" (selects the problem rooms in 3D). Everything comes from GET /api/projects/{id}/fix-pack.
 */
import { apiErrorMessage, getAuthHeaders } from "./api";
import type { MasterplanViewer } from "./viewer";

interface FixIssue {
  id: string; category: string; category_label: string; severity: string; owner: string; model_id: number | null;
  model_file: string; storey: string; unit_key: string; title: string; detail: string; fix: string[];
  elements: Array<{ global_id: string; name?: string; number?: string }>;
}

const SEV_COLOR: Record<string, string> = { high: "#ef4444", medium: "#f59e0b", low: "#94a3b8" };
const esc = (t: string) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);

export function setupFixPack(getProjectId: () => number | null, getViewer: () => MasterplanViewer | null,
                             canEdit: () => boolean) {
  const root = document.getElementById("fixpack-section");
  if (!root) return;
  let issues: FixIssue[] = [];
  let filter = "";
  const hook: any = ((window as any).__mtFixPack = { loaded: false, summary: null, shown: 0 });

  async function download(kind: "bcf" | "excel") {
    const pid = getProjectId();
    const status = document.getElementById("fixpack-status")!;
    if (!pid) return;
    status.textContent = "Preparing…";
    const r = await fetch(`/api/projects/${pid}/fix-pack/${kind}`, { headers: getAuthHeaders() });
    if (!r.ok) { status.textContent = await apiErrorMessage(r, "Download failed"); return; }
    const cd = r.headers.get("content-disposition") || "";
    const name = /filename="?([^";]+)"?/.exec(cd)?.[1] || `fix_pack.${kind === "bcf" ? "bcfzip" : "xlsx"}`;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob());
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    status.textContent = `Downloaded ${name}`;
  }

  async function load() {
    const pid = getProjectId();
    if (!pid) return;
    hook.loaded = false;
    root!.innerHTML = `<div class="fixpack-loading">Checking the models for data problems…</div>`;
    const r = await fetch(`/api/projects/${pid}/fix-pack`, { headers: getAuthHeaders() });
    if (!r.ok) { root!.innerHTML = `<div class="error-state">${esc(await apiErrorMessage(r, "Fix pack failed"))}</div>`; return; }
    const d = await r.json();
    issues = d.issues;
    hook.summary = d.summary;
    const c = d.compare || {};
    const trend = c.baseline
      ? `Since the last check (${esc(c.baseline.reason)}, ${esc(c.baseline.taken_at.slice(0, 16).replace("T", " "))}): ` +
        `<b style="color:#4ade80">${c.fixed_since_last} fixed</b>, <b style="color:${c.new_since_last ? "#f87171" : "#94a3b8"}">${c.new_since_last} new</b>`
      : "No earlier check yet: the next upload (or 📌 Record check) is compared with this one.";
    const chips = Object.entries(d.categories).map(([k, m]: any) =>
      `<button class="fixpack-chip${filter === k ? " active" : ""}" data-cat="${k}" title="${esc(m.owner)}">` +
      `<i style="background:${SEV_COLOR[m.severity]}"></i>${esc(m.label)} <b data-count="${k}">${d.summary.by_category[k]}</b></button>`).join("");
    root!.innerHTML =
      `<div class="fixpack-head"><div><b>🧰 Revit fix pack</b> · <span id="fixpack-total">${d.summary.total}</span> problems ` +
      `(${d.summary.elements.toLocaleString()} elements) · ${trend}</div>` +
      `<div class="fixpack-actions"><button id="fixpack-bcf-btn" class="app-btn app-btn-sm app-btn-primary">📥 BCF (Revit / Navisworks)</button>` +
      `<button id="fixpack-excel-btn" class="app-btn app-btn-sm">📊 Excel</button>` +
      (canEdit() ? `<button id="fixpack-snapshot-btn" class="app-btn app-btn-sm" title="Save today's list, to compare after the next re-export">📌 Record check</button>` : "") +
      `</div></div><div class="fixpack-chips">${chips}</div><div id="fixpack-status" class="fixpack-status"></div>` +
      `<div id="fixpack-list" class="fixpack-list"></div>`;
    renderList();
    root!.querySelectorAll<HTMLButtonElement>(".fixpack-chip").forEach((b) => b.addEventListener("click", () => {
      filter = filter === b.dataset.cat ? "" : b.dataset.cat!;
      root!.querySelectorAll(".fixpack-chip").forEach((x) => x.classList.toggle("active", (x as HTMLElement).dataset.cat === filter));
      renderList();
    }));
    document.getElementById("fixpack-bcf-btn")!.addEventListener("click", () => download("bcf"));
    document.getElementById("fixpack-excel-btn")!.addEventListener("click", () => download("excel"));
    document.getElementById("fixpack-snapshot-btn")?.addEventListener("click", async () => {
      const s = await fetch(`/api/projects/${pid}/fix-pack/snapshot`, { method: "POST", headers: getAuthHeaders() });
      document.getElementById("fixpack-status")!.textContent = s.ok ? "Check recorded: the next upload is compared with today's list." : await apiErrorMessage(s, "Could not record");
      if (s.ok) await load();
    });
    hook.loaded = true;
  }

  function renderList() {
    const list = document.getElementById("fixpack-list");
    if (!list) return;
    const rows = issues.filter((i) => !filter || i.category === filter);
    const shown = rows.slice(0, 150);
    hook.shown = shown.length;
    list.innerHTML = shown.length ? shown.map((i) =>
      `<details class="fixpack-item" data-id="${i.id}"><summary><i style="background:${SEV_COLOR[i.severity]}"></i>` +
      `<span class="t">${esc(i.title)}</span><span class="o">${esc(i.owner)}</span>` +
      (i.elements.length ? `<button class="app-btn app-btn-sm fixpack-show" data-id="${i.id}">Show in 3D</button>` : "") +
      `</summary><div class="d">${esc(i.detail)}</div><ol>${i.fix.map((f) => `<li>${esc(f)}</li>`).join("")}</ol>` +
      (i.elements.length ? `<div class="g">Rooms: ${i.elements.slice(0, 20).map((e) => esc(e.name || e.number || e.global_id)).join(", ")}` +
        `${i.elements.length > 20 ? ` … (+${i.elements.length - 20})` : ""}</div>` : "") + `</details>`).join("") +
      (rows.length > shown.length ? `<div class="fixpack-more">${rows.length - shown.length} more in the Excel / BCF download</div>` : "")
      : `<div class="empty-state">No problems of this kind. 🎉</div>`;
    list.querySelectorAll<HTMLButtonElement>(".fixpack-show").forEach((b) => b.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const it = issues.find((x) => x.id === b.dataset.id);
      const v = getViewer();
      if (!it || !v) return;
      const mid = it.model_id ?? [...v.loadedModels.keys()][0];
      await v.highlightQueryResults(it.elements.map((el) => ({ model_id: mid, global_id: el.global_id })) as any);
      document.getElementById("fixpack-status")!.textContent = `${it.elements.length} element(s) of ${it.unit_key || it.model_file} selected in 3D`;
    }));
  }

  document.getElementById("toggle-health-menu-btn")?.addEventListener("click", () => { load(); });
  (window as any).__mtFixPackReload = load;
}

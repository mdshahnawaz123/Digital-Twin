/**
 * ISO 19650 information status (backend: app/info_status.py, /api/projects/{id}/info-status).
 * A coloured chip per CDE state, and a small dialog to set the code, revision and a note. Authorisation codes
 * (A, B, CR) are offered to admins only; the server refuses them for anyone else too.
 */
import { apiErrorMessage, getAuthHeaders } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);

export const STATE_LABEL: Record<string, string> = { wip: "Work in progress", shared: "Shared", published: "Published", archived: "Archived" };
const STATE_COLOUR: Record<string, string> = { wip: "#64748b", shared: "#2563eb", published: "#16a34a", archived: "#78716c" };

export const CODES: { code: string; meaning: string; state: string }[] = [
  { code: "S0", meaning: "Work in progress", state: "wip" },
  { code: "S1", meaning: "Suitable for coordination", state: "shared" },
  { code: "S2", meaning: "Suitable for information", state: "shared" },
  { code: "S3", meaning: "Suitable for review and comment", state: "shared" },
  { code: "S4", meaning: "Suitable for stage approval", state: "shared" },
  { code: "S6", meaning: "Suitable for PIM authorisation", state: "shared" },
  { code: "S7", meaning: "Suitable for AIM authorisation", state: "shared" },
  { code: "A", meaning: "Authorised and accepted (with stage number)", state: "published" },
  { code: "B", meaning: "Partially authorised, with comments (with stage number)", state: "published" },
  { code: "CR", meaning: "As-constructed record", state: "published" },
];

export function stateOf(code: string | null | undefined): string | null {
  if (!code) return null;
  const k = /^[AB]\d+$/.test(code) ? code[0] : code;
  return CODES.find((c) => c.code === k)?.state ?? null;
}

/** A chip like "S2 · P01" coloured by CDE state; "No status" when unset. */
export function infoStatusChip(code: string | null | undefined, rev: string | null | undefined, opts: { id?: string; clickable?: boolean } = {}): string {
  const st = stateOf(code);
  const label = code ? `${esc(code)}${rev ? " · " + esc(rev) : ""}` : (rev ? esc(rev) : "No status");
  const colour = st ? STATE_COLOUR[st] : "#334155";
  const title = code ? `ISO 19650: ${STATE_LABEL[st || ""] || ""} — ${esc(CODES.find((c) => c.code === (/^[AB]\d+$/.test(code) ? code[0] : code))?.meaning || "")}` : "ISO 19650 status not set";
  return `<span ${opts.id ? `id="${opts.id}"` : ""} class="badge info-status-chip" data-state="${st || "none"}" title="${title}${opts.clickable ? " (click to change)" : ""}"
    style="background:${colour};color:#fff;${opts.clickable ? "cursor:pointer;" : ""}">${label}</span>`;
}

/** Open the dialog; resolves with the server's answer, or null when cancelled. */
export function openInfoStatusDialog(pid: number, kind: "model" | "document", id: number, name: string,
  current: { info_status?: string | null; info_revision?: string | null }, isAdmin: boolean): Promise<any | null> {
  return new Promise((resolve) => {
    const back = document.createElement("div");
    back.className = "modal-backdrop";
    back.id = "info-status-dialog";
    back.style.display = "flex";
    back.style.zIndex = "10050";
    const cur = current.info_status || "";
    const curKey = /^[AB]\d+$/.test(cur) ? cur[0] : cur;
    const opts = CODES.map((c) => {
      const locked = c.state === "published" && !isAdmin;
      return `<option value="${c.code}" ${c.code === curKey ? "selected" : ""} ${locked ? "disabled" : ""}>${c.code} — ${esc(c.meaning)}${locked ? " (admin)" : ""}</option>`;
    }).join("");
    back.innerHTML = `
      <div class="modal-card" style="max-width:440px;width:94vw">
        <div class="modal-header"><span style="font-weight:600;color:#fff">ISO 19650 status</span>
          <button class="modal-close-btn" data-x aria-label="Close">×</button></div>
        <div class="modal-body" style="display:flex;flex-direction:column;gap:8px;font-size:12px;color:#e2e8f0">
          <div style="color:#94a3b8;overflow-wrap:anywhere">${esc(name)}</div>
          <label>Status code <select id="is-code" class="app-select"><option value="" ${cur ? "" : "selected"}>— not set —</option>${opts}</select></label>
          <label id="is-stage-row" style="display:none">Stage number <input id="is-stage" type="number" min="1" max="99" class="app-text-input" style="width:80px" value="${/^[AB]\d+$/.test(cur) ? cur.slice(1) : "1"}"></label>
          <label>Revision <input id="is-rev" class="app-text-input" placeholder="P01 before contract, C01 after" value="${esc(current.info_revision || "")}" maxlength="20"></label>
          <label>Note <input id="is-note" class="app-text-input" placeholder="Why (kept in the history)" maxlength="1000"></label>
          <div style="color:#94a3b8;font-size:11px">Codes: UK National Annex to BS EN ISO 19650-2 (2021). Authorising (A, B, CR) is for admins.</div>
          <div style="display:flex;gap:8px;align-items:center"><button id="is-save" class="app-btn app-btn-primary app-btn-sm">Save</button><span id="is-msg" style="color:#fbbf24"></span></div>
        </div>
      </div>`;
    document.body.appendChild(back);
    const q = <T extends HTMLElement>(s: string) => back.querySelector(s) as T;
    const sync = () => { q<HTMLElement>("#is-stage-row").style.display = /^[AB]$/.test(q<HTMLSelectElement>("#is-code").value) ? "" : "none"; };
    sync();
    q("#is-code").addEventListener("change", sync);
    const done = (v: any) => { back.remove(); resolve(v); };
    q("[data-x]").addEventListener("click", () => done(null));
    back.addEventListener("click", (e) => { if (e.target === back) done(null); });
    q("#is-save").addEventListener("click", async () => {
      let code = q<HTMLSelectElement>("#is-code").value;
      if (/^[AB]$/.test(code)) code += String(Math.max(1, Math.min(99, Number(q<HTMLInputElement>("#is-stage").value) || 1)));
      const body = { code: code || null, revision: q<HTMLInputElement>("#is-rev").value.trim() || null, note: q<HTMLInputElement>("#is-note").value.trim() };
      const r = await fetch(`/api/projects/${pid}/info-status/${kind === "model" ? "models" : "documents"}/${id}`, {
        method: "PATCH", headers: getAuthHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
      if (!r.ok) { q("#is-msg").textContent = await apiErrorMessage(r, "Could not save the status"); return; }
      done(await r.json());
    });
  });
}

/**
 * Decision Room (Project ▾ → 📐 Concepts → ⚖ Decision Room): two or three concept versions side by side, then the
 * record of which one was approved, by whom, when and why. Editors open and withdraw decisions; admins approve.
 * A decided record keeps the figures as they were (the server stores a snapshot). Money rows: editors and admins only.
 */
import { apiErrorMessage, getAuthHeaders, getProjectIssues } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const num = (v: any, d = 0) => (typeof v === "number" && isFinite(v) ? v.toLocaleString("en-GB", { maximumFractionDigits: d }) : "—");
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const when = (t: any) => (t ? String(t).slice(0, 16).replace("T", " ") : "");
const DIGITS: Record<string, number> = { far: 2, height: 1, coverage: 1, efficiency_pct: 1, green_pct: 1, canopy_pct: 1, margin_pct: 1 };

export function setupDecisions(getProjectId: () => number | null, canEdit: () => boolean, canDecide: () => boolean) {
  if (document.getElementById("decisions-modal")) return;
  const modal = document.createElement("div");
  modal.id = "decisions-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 1100px; width: 96vw; max-height: 90vh; display: flex; flex-direction: column;">
      <div class="modal-header"><span style="font-weight:600;font-size:15px;color:#fff">⚖ Decision Room</span>
        <button id="close-decisions-btn" class="modal-close-btn" aria-label="Close">×</button></div>
      <div class="modal-body dr-body">
        <div id="dr-new" class="dr-box"></div>
        <div id="dr-list"></div>
        <div id="dr-detail"></div>
        <div id="dr-status" class="dr-quiet"></div>
      </div>
    </div>`;
  document.body.appendChild(modal);
  const style = document.createElement("style");
  style.textContent = `
    .dr-body { overflow-y: auto; font-size: 12px; color: #e2e8f0; display: flex; flex-direction: column; gap: 12px; }
    .dr-body h4 { margin: 0 0 6px; font-size: 13px; }
    .dr-box { border: 1px solid #1e293b; border-radius: 6px; padding: 8px; display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .dr-quiet { color: #94a3b8; font-size: 11px; } .dr-good { color: #4ade80; } .dr-bad { color: #f87171; } .dr-warn { color: #fbbf24; }
    .dr-body table { width: 100%; border-collapse: collapse; }
    .dr-body th, .dr-body td { text-align: left; padding: 5px 8px; border-bottom: 1px solid #1e293b; vertical-align: top; }
    .dr-body td.num, .dr-body th.num { text-align: right; font-variant-numeric: tabular-nums; }
    .dr-body td.dr-mark { background: #12324a; font-weight: 600; } .dr-tag { display:block; font-size: 10px; color: #7dd3fc; font-weight: 400; }
    .dr-body th.dr-chosen, .dr-body td.dr-chosen { box-shadow: inset 2px 0 #4ade80, inset -2px 0 #4ade80; }
    .dr-body th.dr-chosen { box-shadow: inset 2px 0 #4ade80, inset -2px 0 #4ade80, inset 0 2px #4ade80; }
    .dr-body tr.dr-pick { cursor: pointer; } .dr-body tr.dr-pick:hover { background: #172033; } .dr-body tr.dr-on { background: #1e3a5f; }
    .dr-record { border-left: 3px solid #4ade80; padding: 6px 10px; background: #0f2a1f; border-radius: 4px; }`;
  document.head.appendChild(style);

  const hook: any = ((window as any).__mtDecisions = { list: [], detail: null, loaded: false });
  const status = (t: string) => ($("dr-status").textContent = t);
  const post = (url: string, body?: any) => fetch(url, { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }), body: body ? JSON.stringify(body) : undefined });
  const stateBadge = (d: any) => d.status === "decided" ? `<span class="dr-good">✓ approved: ${esc(d.chosen_label)}</span>`
    : d.status === "withdrawn" ? '<span class="dr-quiet">withdrawn</span>' : '<span class="dr-warn">open</span>';

  async function open() {
    modal.style.display = "flex";
    status("");
    if (!getProjectId()) { $("dr-list").innerHTML = '<div class="dr-quiet">Open a project first.</div>'; $("dr-new").style.display = "none"; $("dr-detail").innerHTML = ""; return; }
    await Promise.all([renderNew(), loadList()]);
  }

  async function renderNew() {
    const box = $("dr-new");
    if (!canEdit()) { box.style.display = "none"; return; }
    box.style.display = "";
    const pid = getProjectId();
    const [r, markups] = await Promise.all([
      fetch(`/api/projects/${pid}/concepts`, { headers: getAuthHeaders() }),
      pid ? getProjectIssues(pid, { has_markup: true }).catch(() => []) : Promise.resolve([]),
    ]);
    const versions = r.ok ? await r.json() : [];
    if (versions.length < 2) { box.innerHTML = '<span class="dr-quiet">Import at least two concept versions to compare them here.</span>'; return; }
    box.innerHTML = `<b>New decision</b>
      <input id="dr-title" class="app-input" placeholder="e.g. Tower height for the board meeting" style="flex:1;min-width:220px" maxlength="200">
      <span class="dr-quiet">Pick 2 or 3:</span>
      ${versions.map((v: any) => `<label class="dr-quiet" style="white-space:nowrap"><input type="checkbox" class="dr-opt" value="${v.id}"> v${v.version_no} ${esc(v.option_name)}${v.verified === false ? " ✗" : ""}</label>`).join("")}
      ${markups.length ? `<span class="dr-quiet" style="flex-basis:100%">Cite review markups (optional): ${markups.map((m) => `<label style="white-space:nowrap;margin-right:8px;"><input type="checkbox" class="dr-mk" value="${m.id}"> ✏️ #${m.id} ${esc(m.title)}</label>`).join("")}</span>` : ""}
      <button class="app-btn app-btn-sm app-btn-primary" id="dr-open">Open decision</button>`;
    $("dr-open").onclick = async () => {
      const ids = [...document.querySelectorAll<HTMLInputElement>(".dr-opt:checked")].map((i) => Number(i.value));
      const cited_markup_ids = [...document.querySelectorAll<HTMLInputElement>(".dr-mk:checked")].map((i) => Number(i.value));
      const res = await post(`/api/projects/${getProjectId()}/decisions`, { title: ($("dr-title") as HTMLInputElement).value, concept_ids: ids, cited_markup_ids });
      if (!res.ok) { status(await apiErrorMessage(res, "Could not open the decision")); return; }
      const d = await res.json();
      ($("dr-title") as HTMLInputElement).value = "";
      document.querySelectorAll<HTMLInputElement>(".dr-opt, .dr-mk").forEach((i) => (i.checked = false));
      status(`Decision opened: ${d.title}.`);
      await loadList();
      show(d);
    };
  }

  async function loadList() {
    const r = await fetch(`/api/projects/${getProjectId()}/decisions`, { headers: getAuthHeaders() });
    hook.list = r.ok ? await r.json() : [];
    $("dr-list").innerHTML = hook.list.length ? `<h4>Decisions</h4><table><thead><tr><th>Decision</th><th>Options</th><th>Status</th><th>Opened</th><th>Approved by</th></tr></thead><tbody>
      ${hook.list.map((d: any) => `<tr class="dr-pick ${hook.detail?.id === d.id ? "dr-on" : ""}" data-d="${d.id}"><td>${esc(d.title)}</td>
        <td>${d.options.map((o: any) => esc(o.label)).join(" · ")}</td><td>${stateBadge(d)}</td>
        <td>${esc(d.created_by)} ${esc(when(d.created_at))}</td><td>${d.status === "decided" ? `${esc(d.decided_by)} ${esc(when(d.decided_at))}` : ""}</td></tr>`).join("")}</tbody></table>`
      : '<div class="dr-quiet">No decisions yet.</div>';
    document.querySelectorAll<HTMLElement>("#dr-list [data-d]").forEach((tr) => (tr.onclick = () => openDetail(Number(tr.dataset.d))));
    hook.loaded = true;
  }

  async function openDetail(id: number) {
    const r = await fetch(`/api/projects/${getProjectId()}/decisions/${id}`, { headers: getAuthHeaders() });
    if (!r.ok) { status(await apiErrorMessage(r, "Could not open the decision")); return; }
    show(await r.json());
  }

  function show(d: any) {
    hook.detail = d;
    const opts = d.options;
    const chosenIdx = opts.findIndex((o: any) => o.id === d.chosen_concept_id);
    const cls = (i: number) => (i === chosenIdx ? "dr-chosen" : "");
    const head = opts.map((o: any, i: number) => `<th class="num ${cls(i)}">${esc(o.label)}<span class="dr-tag">${o.verified === true ? "✓ verified" : o.verified === false ? "✗ does not verify" : "– not verified here"}${o.on_site && d.status !== "decided" ? " · on site" : ""}</span>
      ${d.status !== "decided" ? `<button class="app-btn app-btn-sm dr-3d" data-c="${o.id}" style="margin-top:4px">Show in 3D</button>` : ""}</th>`).join("");
    const body = d.rows.map((row: any) => `<tr><td>${esc(row.label)}${row.money ? ' <span class="dr-quiet">(editors)</span>' : ""}</td>${row.values.map((v: any, i: number) => {
      const marked = row.mark && row.mark.index.includes(i);
      return `<td class="num ${marked ? "dr-mark" : ""} ${cls(i)}">${num(v, DIGITS[row.key] ?? 0)}${marked ? `<span class="dr-tag">${row.mark.kind}</span>` : ""}</td>`;
    }).join("")}</tr>`).join("");
    const record = d.status === "decided" ? `<div class="dr-record"><b>Approved: ${esc(d.chosen_label)}</b> by ${esc(d.decided_by || "—")} on ${esc(when(d.decided_at))}
        <div style="margin-top:4px">Why: ${esc(d.reason)}</div>
        <div class="dr-quiet" style="margin-top:4px">The figures above are as they were at the decision. Package fingerprints: ${opts.map((o: any) => `${esc(o.label)} ${esc(String(o.outputs_hash || "").slice(0, 12))}…`).join(" · ")}</div></div>`
      : d.status === "withdrawn" ? '<div class="dr-quiet">This decision was withdrawn.</div>' : "";
    const act = d.status !== "open" ? "" : canDecide() ? `<div class="dr-box"><b>Approve</b>
        ${opts.map((o: any) => `<label style="white-space:nowrap"><input type="radio" name="dr-choice" value="${o.id}" ${o.verified === false ? "disabled" : ""}> ${esc(o.label)}</label>`).join("")}
        <textarea id="dr-reason" class="app-input" rows="2" style="flex-basis:100%" placeholder="Why this option (at least 10 characters): it becomes part of the record"></textarea>
        <label class="dr-quiet"><input type="checkbox" id="dr-onsite" checked> Show the approved option on the site for everyone</label>
        <button class="app-btn app-btn-sm app-btn-primary" id="dr-approve">Approve</button>
        ${canEdit() ? '<button class="app-btn app-btn-sm" id="dr-withdraw">Withdraw</button>' : ""}</div>`
      : `<div class="dr-quiet">An admin approves one option.${canEdit() ? ' <button class="app-btn app-btn-sm" id="dr-withdraw">Withdraw</button>' : ""}</div>`;
    const cited = Array.isArray(d.cited_markups) && d.cited_markups.length
      ? `<div class="dr-box" style="margin-top:6px;"><b>✏️ Cited markups</b> ${d.cited_markups.map((m: any) => `<button type="button" class="app-btn app-btn-sm dr-open-mk" data-mk-id="${m.id}">#${m.id} ${esc(m.title)}</button>`).join("")}</div>`
      : "";
    $("dr-detail").innerHTML = `<h4>${esc(d.title)} ${stateBadge(d)}</h4>
      <div class="dr-quiet">Opened by ${esc(d.created_by || "—")} on ${esc(when(d.created_at))}. Marked cells show the highest or lowest value in a row where that is what is usually looked for; they are not a recommendation. Rules and rates are project assumptions, not authority approvals.</div>
      <table style="margin-top:6px"><thead><tr><th></th>${head}</tr></thead><tbody>${body}</tbody></table>
      ${cited}${record}${act}`;
    document.querySelectorAll<HTMLElement>(".dr-open-mk").forEach((b) => {
      b.onclick = () => { void (window as any).__mtOpenIssueMarkup?.(Number(b.dataset.mkId)); };
    });
    document.querySelectorAll<HTMLElement>("#dr-list [data-d]").forEach((tr) => tr.classList.toggle("dr-on", Number(tr.dataset.d) === d.id));
    document.querySelectorAll<HTMLElement>(".dr-3d").forEach((b) => (b.onclick = async () => {
      const ok = await (window as any).__mtConcepts?.preview?.(Number(b.dataset.c));
      if (ok) { modal.style.display = "none"; const cm = document.getElementById("concepts-modal"); if (cm) cm.style.display = "none"; hook.previewed = Number(b.dataset.c); }
    }));
    $("dr-approve")?.addEventListener("click", async () => {
      const choice = document.querySelector<HTMLInputElement>('input[name="dr-choice"]:checked');
      if (!choice) { status("Choose the option to approve."); return; }
      const res = await post(`/api/projects/${getProjectId()}/decisions/${d.id}/decide`, { concept_id: Number(choice.value),
        reason: ($("dr-reason") as HTMLTextAreaElement).value, show_on_site: ($("dr-onsite") as HTMLInputElement).checked });
      if (!res.ok) { status(await apiErrorMessage(res, "Could not approve")); return; }
      const done = await res.json();
      status(`Approved: ${done.chosen_label}.`);
      if (($("dr-onsite") as HTMLInputElement | null)?.checked !== false) await (window as any).__mtConcepts?.reloadSite?.();
      await loadList();
      show(done);
    });
    $("dr-withdraw")?.addEventListener("click", async () => {
      const res = await post(`/api/projects/${getProjectId()}/decisions/${d.id}/withdraw`);
      if (!res.ok) { status(await apiErrorMessage(res, "Could not withdraw")); return; }
      status("Withdrawn.");
      await loadList();
      await openDetail(d.id);
    });
  }

  $("close-decisions-btn").onclick = () => (modal.style.display = "none");
  modal.addEventListener("click", (e) => { if (e.target === modal) modal.style.display = "none"; });
  document.addEventListener("click", (e) => { if ((e.target as HTMLElement)?.id === "cc-decide-btn") open(); });
  hook.open = open;
}

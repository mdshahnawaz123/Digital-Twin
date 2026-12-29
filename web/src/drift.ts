/**
 * Change drift (Project ▾ → 📐 Concepts → 📏 Drift): the live models against the approved concept (Decision Room).
 * Per building: homes and NIA from the unit register, storeys above ground and top floor level from the model levels.
 * Editors pair each concept building with a unit-register building and a model building when the names differ.
 */
import { apiErrorMessage, getAuthHeaders } from "./api";

const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);
const num = (v: any, d = 0) => (typeof v === "number" && isFinite(v) ? v.toLocaleString("en-GB", { maximumFractionDigits: d }) : "—");
const sgn = (v: any, d = 0) => (typeof v === "number" && isFinite(v) ? (v > 0 ? "+" : v < 0 ? "−" : "±") + num(Math.abs(v), d) : "—");
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const DIG: Record<string, number> = { nia: 0, top_level: 1 };

export function setupDrift(getProjectId: () => number | null, canEdit: () => boolean) {
  if (document.getElementById("drift-modal")) return;
  const modal = document.createElement("div");
  modal.id = "drift-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 980px; width: 96vw; max-height: 90vh; display: flex; flex-direction: column;">
      <div class="modal-header"><span style="font-weight:600;font-size:15px;color:#fff">📏 Drift from the approved concept</span>
        <button id="close-drift-btn" class="modal-close-btn" aria-label="Close">×</button></div>
      <div class="modal-body df-body"><div id="df-head"></div><div id="df-list"></div><div id="df-status" class="df-quiet"></div></div>
    </div>`;
  document.body.appendChild(modal);
  const style = document.createElement("style");
  style.textContent = `
    .df-body { overflow-y: auto; font-size: 12px; color: #e2e8f0; display: flex; flex-direction: column; gap: 12px; }
    .df-quiet { color: #94a3b8; font-size: 11px; } .df-good { color: #4ade80; } .df-bad { color: #f87171; } .df-warn { color: #fbbf24; }
    .df-card { border: 1px solid #1e293b; border-radius: 6px; padding: 8px 10px; }
    .df-card h4 { margin: 0 0 6px; font-size: 13px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .df-body table { width: 100%; border-collapse: collapse; margin-top: 6px; }
    .df-body th, .df-body td { text-align: left; padding: 4px 6px; border-bottom: 1px solid #1e293b; }
    .df-body td.num, .df-body th.num { text-align: right; font-variant-numeric: tabular-nums; }
    .df-body tr.df-drift td { background: #3b1d1d; } .df-pair { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }`;
  document.head.appendChild(style);

  const hook: any = ((window as any).__mtDrift = { data: null, loaded: false });
  const status = (t: string) => ($("df-status").textContent = t);
  const verdict = (s: string, n: number) => s === "same" ? '<span class="df-good">✓ matches the approved concept</span>'
    : s === "drift" ? `<span class="df-bad">⚠ ${n} change${n === 1 ? "" : "s"} from the approved concept</span>`
    : s === "incomplete" ? '<span class="df-warn">– some buildings are not paired with live data yet</span>' : "";

  async function open() {
    modal.style.display = "flex";
    status("");
    await load();
  }

  async function load() {
    const pid = getProjectId();
    if (!pid) { $("df-head").innerHTML = '<div class="df-quiet">Open a project first.</div>'; $("df-list").innerHTML = ""; return; }
    const r = await fetch(`/api/projects/${pid}/drift`, { headers: getAuthHeaders() });
    if (!r.ok) { status(await apiErrorMessage(r, "Could not check drift")); return; }
    const d = (hook.data = await r.json());
    hook.loaded = true;
    if (!d.approved) { $("df-head").innerHTML = `<div class="df-quiet">${esc(d.note)}</div>`; $("df-list").innerHTML = ""; return; }
    const a = d.approved;
    const gk = d.gatekeeper || {};
    const fin = d.financial_impact;
    const gkBadge = gk.verdict === "PASS"
      ? '<span class="df-good" style="font-weight:700">🛡️ STAGE GATE: PASS — Consultant BIM Matches Approved Concept</span>'
      : gk.verdict === "REVIEW_REQUIRED"
      ? '<span class="df-bad" style="font-weight:700">🚨 STAGE GATE: REVIEW REQUIRED — Consultant BIM Deviates from Approved Concept</span>'
      : '<span class="df-warn" style="font-weight:700">⏳ STAGE GATE: PENDING — Pair Live BIM Buildings to Complete Gate Check</span>';
    const gkBanner = `<div id="df-gatekeeper-card" style="border:1px solid ${gk.verdict === "PASS" ? "#166534" : gk.verdict === "REVIEW_REQUIRED" ? "#991b1b" : "#92400e"};background:${gk.verdict === "PASS" ? "rgba(22,101,52,0.16)" : gk.verdict === "REVIEW_REQUIRED" ? "rgba(153,27,27,0.18)" : "rgba(146,64,14,0.16)"};border-radius:8px;padding:10px 12px;margin-top:8px;display:flex;flex-direction:column;gap:8px;">
      <div>${gkBadge}</div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:8px;">
        <div style="background:rgba(15,23,42,0.65);border:1px solid #1e293b;border-radius:6px;padding:6px 8px;">
          <div class="df-quiet">Δ Homes (Live vs Approved)</div>
          <div style="font-size:15px;font-weight:700;color:#fff">${sgn(gk.delta_homes ?? 0, 0)} <span class="df-quiet">(${num(gk.live_homes ?? 0)} / ${num(gk.approved_homes ?? 0)})</span></div>
        </div>
        <div style="background:rgba(15,23,42,0.65);border:1px solid #1e293b;border-radius:6px;padding:6px 8px;">
          <div class="df-quiet">Δ Sellable NIA (m²)</div>
          <div style="font-size:15px;font-weight:700;color:#fff">${sgn(gk.delta_nia ?? 0, 1)} m² <span class="df-quiet">(${num(gk.live_nia ?? 0, 1)} / ${num(gk.approved_nia ?? 0, 1)})</span></div>
        </div>
        ${fin ? `<div id="df-revenue-impact" style="background:rgba(15,23,42,0.65);border:1px solid #1e293b;border-radius:6px;padding:6px 8px;">
          <div class="df-quiet">Est. Revenue Impact (AED · editors)</div>
          <div style="font-size:15px;font-weight:700;color:${(fin.estimated_revenue_delta_aed || 0) < 0 ? "#f87171" : "#4ade80"}">${sgn(fin.estimated_revenue_delta_aed ?? 0, 0)} AED</div>
        </div>` : ""}
      </div>
    </div>`;
    $("df-head").innerHTML = `<div><b>Checked against ${esc(a.label)}</b>, approved in “${esc(a.decision)}” by ${esc(a.decided_by || "—")} on ${esc(String(a.decided_at || "").slice(0, 16).replace("T", " "))}.</div>
      <div style="margin-top:4px;font-size:13px">${verdict(d.status, d.drift_count)}</div>
      ${gkBanner}
      <div class="df-quiet" style="margin-top:4px">Homes and NIA from the unit register (units from models or Excel); storeys above ground and top floor level from the model levels.
      Allowed: NIA within 2 %, top floor level within 0.5 m; homes and storeys must match.</div>`;
    const opt = (names: string[], cur: string | null) => `<option value="">— not paired —</option>${names.map((n) => `<option ${n === cur ? "selected" : ""}>${esc(n)}</option>`).join("")}`;
    $("df-list").innerHTML = d.buildings.map((b: any, i: number) => {
      const how = (h: string | null) => (h === "editor" ? "paired by an editor" : h === "name" ? "same name" : "");
      const pairing = canEdit()
        ? `<div class="df-pair"><label class="df-quiet">Unit register building <select class="app-select df-u" data-i="${i}">${opt(d.live_unit_buildings, b.units_building)}</select></label>
           <label class="df-quiet">Model building <select class="app-select df-l" data-i="${i}">${opt(d.live_level_buildings, b.levels_building)}</select></label></div>`
        : `<div class="df-quiet">Unit register: ${esc(b.units_building || "not paired")} ${how(b.units_how)} · Models: ${esc(b.levels_building || "not paired")} ${how(b.levels_how)}</div>`;
      const rows = b.metrics.map((m: any) => `<tr class="${m.status === "drift" ? "df-drift" : ""}"><td>${esc(m.label)}</td>
        <td class="num">${num(m.approved, DIG[m.key] ?? 0)} ${esc(m.unit)}</td><td class="num">${m.live == null ? "—" : `${num(m.live, DIG[m.key] ?? 0)} ${esc(m.unit)}`}</td>
        <td class="num">${m.delta == null ? "" : sgn(m.delta, DIG[m.key] ?? 0)}</td>
        <td>${m.status === "same" ? '<span class="df-good">✓</span>' : m.status === "drift" ? '<span class="df-bad">changed</span>' : '<span class="df-quiet">no live data</span>'}</td></tr>`).join("");
      const LBL: Record<string, string> = { studio: "Studio", b1: "1 Bed", b2: "2 Bed", b3: "3 Bed", b4: "4 Bed" };
      const mixTxt = (mx: any) => (mx ? Object.entries(mx).map(([k, v]) => `${esc(LBL[k] || k)} ${v}`).join(", ") : "—");
      return `<div class="df-card"><h4>${esc(b.concept.name)}${b.concept.tag ? ` <span class="df-quiet">${esc(b.concept.tag)}</span>` : ""}</h4>${pairing}
        <table><thead><tr><th></th><th class="num">Approved</th><th class="num">Live now</th><th class="num">Change</th><th></th></tr></thead><tbody>${rows}</tbody></table>
        <div class="df-quiet" style="margin-top:4px">Home mix: approved ${mixTxt(b.mix.approved)} · live ${mixTxt(b.mix.live)} (type names may differ between ArchiTwin Concept and the models)</div></div>`;
    }).join("");
    const send = async (i: number, body: any) => {
      const res = await fetch(`/api/projects/${pid}/drift/pair`, { method: "POST", headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ concept_building: d.buildings[i].concept.id, ...body }) });
      if (!res.ok) { status(await apiErrorMessage(res, "Could not pair")); return; }
      status("Pairing saved.");
      await load();
    };
    document.querySelectorAll<HTMLSelectElement>(".df-u").forEach((s) => (s.onchange = () => send(Number(s.dataset.i), { units_building: s.value })));
    document.querySelectorAll<HTMLSelectElement>(".df-l").forEach((s) => (s.onchange = () => send(Number(s.dataset.i), { levels_building: s.value })));
  }

  $("close-drift-btn").onclick = () => (modal.style.display = "none");
  modal.addEventListener("click", (e) => { if (e.target === modal) modal.style.display = "none"; });
  document.addEventListener("click", (e) => { if ((e.target as HTMLElement)?.id === "cc-drift-btn") open(); });
  hook.open = open;
}

/**
 * In-app Local AI Assistant drawer for Masterplan Twin.
 * Connects strictly to a loopback OpenAI-compatible server (default: local llama-server Qwen3-14B on 127.0.0.1:8080)
 * so zero project data leaves the user's PC, at $0 API cost, respecting RBAC (viewer vs editor/admin) and live project state.
 */
import { getAuthHeaders } from "./api";

const DEFAULT_BASE_URL = "http://127.0.0.1:8080";
const DEFAULT_MODEL = "qwen3-14b";
const ALLOWED_HOSTS = new Set(["127.0.0.1", "localhost", "::1"]);

interface ToolCallItem {
  id: string;
  type: "function";
  function: { name: string; arguments: string };
}

interface ChatMsg {
  role: "system" | "user" | "assistant" | "tool";
  content: string;
  tool_calls?: ToolCallItem[];
  tool_call_id?: string;
  name?: string;
}

function validateLoopbackUrl(raw: string | null | undefined): string | null {
  const s = String(raw || DEFAULT_BASE_URL).trim().replace(/\/+$/, "");
  try {
    const u = new URL(s);
    if ((u.protocol === "http:" || u.protocol === "https:") && ALLOWED_HOSTS.has(u.hostname)) {
      return `${u.protocol}//${u.host}`;
    }
  } catch {
    // invalid URL
  }
  return null;
}

const TOOLS = [
  {
    type: "function",
    function: {
      name: "get_project_summary",
      description: "Get summary of the active Masterplan Twin project: models by discipline, buildings, rooms, areas, and unit KPIs.",
      parameters: { type: "object", properties: {} },
    },
  },
  {
    type: "function",
    function: {
      name: "get_bim_clashes",
      description: "Fetch inter-discipline BIM clashes and severity breakdown for the active Masterplan Twin project.",
      parameters: { type: "object", properties: {} },
    },
  },
  {
    type: "function",
    function: {
      name: "get_compliance_and_carbon",
      description: "Inspect fire-egress compliance, embodied carbon summary, and design drift / gatekeeper status for the active project.",
      parameters: { type: "object", properties: {} },
    },
  },
  {
    type: "function",
    function: {
      name: "create_issue",
      description: "Create a coordination issue / snag in the active project (requires editor/admin permission and user Approve confirmation).",
      parameters: {
        type: "object",
        properties: {
          title: { type: "string", description: "Short issue title" },
          description: { type: "string", description: "Detailed observation or recommended action" },
          priority: { type: "string", enum: ["low", "normal", "high", "critical"] },
        },
        required: ["title"],
      },
    },
  },
  {
    type: "function",
    function: {
      name: "list_ai_changes",
      description: "List recent AI-initiated changes and undo history for the active project.",
      parameters: { type: "object", properties: {} },
    },
  },
];

async function streamChat(
  baseUrl: string,
  body: Record<string, unknown>,
  onDelta: (st: { content: string; reasoning: string }) => void,
  signal: AbortSignal,
): Promise<{ content: string; reasoning: string; tool_calls: ToolCallItem[] }> {
  const res = await fetch(`${baseUrl}/v1/chat/completions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...body, stream: true }),
    signal,
  });
  if (!res.ok) throw new Error(`Local AI HTTP ${res.status}`);
  if (!res.body) {
    const d = await res.json();
    const m = d?.choices?.[0]?.message || {};
    return { content: m.content || "", reasoning: m.reasoning_content || "", tool_calls: m.tool_calls || [] };
  }
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  let content = "";
  let reasoning = "";
  const tcMap = new Map<number, ToolCallItem>();

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let nl: number;
    while ((nl = buf.indexOf("\n")) !== -1) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (!line.startsWith("data:")) continue;
      const raw = line.slice(5).trim();
      if (!raw || raw === "[DONE]") continue;
      let chunk: any;
      try {
        chunk = JSON.parse(raw);
      } catch {
        continue;
      }
      const delta = chunk?.choices?.[0]?.delta;
      if (!delta) continue;
      if (typeof delta.reasoning_content === "string" && delta.reasoning_content) {
        reasoning += delta.reasoning_content;
        onDelta({ content, reasoning });
      }
      if (typeof delta.content === "string" && delta.content) {
        content += delta.content;
        onDelta({ content, reasoning });
      }
      if (Array.isArray(delta.tool_calls)) {
        for (const tc of delta.tool_calls) {
          const idx = typeof tc.index === "number" ? tc.index : 0;
          if (!tcMap.has(idx)) {
            tcMap.set(idx, { id: tc.id || `call_${idx}`, type: "function", function: { name: "", arguments: "" } });
          }
          const entry = tcMap.get(idx)!;
          if (tc.id) entry.id = tc.id;
          if (tc.function?.name) entry.function.name += tc.function.name;
          if (tc.function?.arguments) entry.function.arguments += tc.function.arguments;
        }
      }
    }
  }
  const tool_calls = [...tcMap.entries()].sort((a, b) => a[0] - b[0]).map(([, v]) => v);
  return { content, reasoning, tool_calls };
}

export function setupLocalAiDrawer(
  getProjectId: () => number | null,
  canEdit: () => boolean,
) {
  if (document.getElementById("mt-local-ai-btn")) return;

  const btn = document.createElement("button");
  btn.id = "mt-local-ai-btn";
  btn.type = "button";
  btn.className = "app-btn app-btn-sm";
  btn.title = "Local AI Assistant (Qwen3-14B on your PC — $0 cost, 100% private)";
  btn.textContent = "✨ Local AI";

  const anchor = document.getElementById("ai-connect-btn") || document.getElementById("ai-status-badge");
  if (anchor?.parentElement) {
    anchor.parentElement.insertBefore(btn, anchor.nextSibling);
  } else {
    document.body.appendChild(btn);
  }

  const drawer = document.createElement("aside");
  drawer.id = "mt-local-ai-drawer";
  drawer.setAttribute("aria-label", "Local AI Assistant");
  drawer.style.cssText = [
    "position:fixed", "top:56px", "right:14px", "bottom:14px", "width:390px", "max-width:94vw",
    "z-index:9500", "display:none", "flex-direction:column",
    "background:#0f172a", "color:#f1f5f9", "border:1px solid #334155", "border-radius:12px",
    "box-shadow:0 16px 40px rgba(0,0,0,0.45)", "font-family:system-ui,-apple-system,sans-serif",
  ].join(";");
  drawer.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 12px;border-bottom:1px solid #1e293b;">
      <span style="font-weight:600;font-size:14px;">✨ Local AI Assistant</span>
      <div style="display:flex;gap:6px;align-items:center;">
        <button type="button" id="mt-ai-clear" class="app-btn app-btn-sm">Clear</button>
        <button type="button" id="mt-ai-close" class="app-btn app-btn-sm" aria-label="Close">×</button>
      </div>
    </div>
    <div style="padding:8px 12px;border-bottom:1px solid #1e293b;background:#0b1220;font-size:11.5px;display:flex;flex-direction:column;gap:6px;">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <span id="mt-ai-status" style="font-weight:600;color:#94a3b8;">Checking local AI…</span>
        <a href="http://127.0.0.1:3080" target="_blank" rel="noopener" style="color:#60a5fa;text-decoration:none;font-size:11px;">Open Harness ↗</a>
      </div>
      <div style="display:flex;gap:6px;">
        <input id="mt-ai-url" type="text" value="${DEFAULT_BASE_URL}" aria-label="Local AI URL" style="flex:1;background:#1e293b;color:#f1f5f9;border:1px solid #334155;border-radius:6px;padding:3px 6px;font-size:11px;" />
        <input id="mt-ai-model" type="text" value="${DEFAULT_MODEL}" aria-label="Model ID" style="width:96px;background:#1e293b;color:#f1f5f9;border:1px solid #334155;border-radius:6px;padding:3px 6px;font-size:11px;" />
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:4px;">
        <button type="button" class="app-btn app-btn-sm" data-mt-ai-quick="Summarize this project's models, buildings, rooms, and unit KPIs.">Summary</button>
        <button type="button" class="app-btn app-btn-sm" data-mt-ai-quick="Check BIM clashes and list the top issues to resolve.">Clashes</button>
        <button type="button" class="app-btn app-btn-sm" data-mt-ai-quick="Check fire egress compliance, embodied carbon, and drift status.">Compliance</button>
      </div>
    </div>
    <div id="mt-ai-log" style="flex:1;overflow-y:auto;padding:10px 12px;display:flex;flex-direction:column;gap:8px;"></div>
    <div style="padding:8px 12px;border-top:1px solid #1e293b;display:flex;gap:6px;align-items:flex-end;">
      <textarea id="mt-ai-input" rows="2" placeholder="Ask about models, clashes, carbon, compliance, or create an issue…" style="flex:1;resize:none;background:#1e293b;color:#f1f5f9;border:1px solid #334155;border-radius:8px;padding:6px 8px;font:12.5px/1.35 system-ui,-apple-system,sans-serif;"></textarea>
      <button type="button" id="mt-ai-send" class="app-btn app-btn-sm" style="height:36px;background:#2563eb;color:#fff;border-color:#2563eb;">Send</button>
    </div>
  `;
  document.body.appendChild(drawer);

  const logEl = drawer.querySelector("#mt-ai-log") as HTMLDivElement;
  const inputEl = drawer.querySelector("#mt-ai-input") as HTMLTextAreaElement;
  const sendBtn = drawer.querySelector("#mt-ai-send") as HTMLButtonElement;
  const statusEl = drawer.querySelector("#mt-ai-status") as HTMLSpanElement;
  const urlInput = drawer.querySelector("#mt-ai-url") as HTMLInputElement;
  const modelInput = drawer.querySelector("#mt-ai-model") as HTMLInputElement;

  let baseUrl = DEFAULT_BASE_URL;
  let modelId = DEFAULT_MODEL;
  try {
    baseUrl = validateLoopbackUrl(localStorage.getItem("mt.localAiUrl")) || DEFAULT_BASE_URL;
    modelId = localStorage.getItem("mt.localAiModel") || DEFAULT_MODEL;
  } catch {
    // ignore storage errors
  }
  urlInput.value = baseUrl;
  modelInput.value = modelId;

  const history: ChatMsg[] = [];
  let busy = false;
  let activeAbort: AbortController | null = null;

  async function checkHealth() {
    const valid = validateLoopbackUrl(urlInput.value);
    if (!valid) {
      statusEl.textContent = "Loopback URL only (127.0.0.1)";
      statusEl.style.color = "#f87171";
      return false;
    }
    baseUrl = valid;
    modelId = modelInput.value.trim() || DEFAULT_MODEL;
    try {
      localStorage.setItem("mt.localAiUrl", baseUrl);
      localStorage.setItem("mt.localAiModel", modelId);
    } catch {
      // ignore
    }
    try {
      const r = await fetch(`${baseUrl}/health`, { method: "GET" });
      if (r.ok) {
        statusEl.textContent = `Local AI online (${modelId})`;
        statusEl.style.color = "#4ade80";
        return true;
      }
    } catch {
      // offline
    }
    statusEl.textContent = "Local AI offline — start llama-server on :8080";
    statusEl.style.color = "#fbbf24";
    return false;
  }

  function createBubble(role: "user" | "assistant" | "tool", text = "", meta = ""): HTMLDivElement {
    const div = document.createElement("div");
    div.style.cssText = role === "tool"
      ? "font-size:11px;color:#cbd5e1;background:#1e293b;border-left:3px solid #3b82f6;padding:5px 8px;border-radius:6px;white-space:pre-wrap;word-break:break-word;"
      : role === "user"
        ? "align-self:flex-end;max-width:88%;background:#2563eb;color:#fff;padding:8px 10px;border-radius:10px 10px 2px 10px;font-size:12.5px;white-space:pre-wrap;word-break:break-word;"
        : "align-self:flex-start;max-width:94%;background:#1e293b;color:#f1f5f9;border:1px solid #334155;padding:8px 10px;border-radius:10px 10px 10px 2px;font-size:12.5px;white-space:pre-wrap;word-break:break-word;";
    div.textContent = meta ? `${meta}\n${text}` : text;
    logEl.appendChild(div);
    logEl.scrollTop = logEl.scrollHeight;
    return div;
  }

  function requestApproval(summaryText: string): Promise<boolean> {
    return new Promise((resolve) => {
      const card = document.createElement("div");
      card.style.cssText = "background:#422006;border:1px solid #f59e0b;border-radius:8px;padding:8px 10px;font-size:12px;color:#fef3c7;display:flex;flex-direction:column;gap:6px;";
      const msg = document.createElement("div");
      msg.textContent = summaryText;
      const row = document.createElement("div");
      row.style.cssText = "display:flex;gap:6px;";
      const okBtn = document.createElement("button");
      okBtn.type = "button"; okBtn.className = "app-btn app-btn-sm";
      okBtn.style.cssText = "background:#2563eb;color:#fff;border-color:#2563eb;";
      okBtn.textContent = "Approve";
      const noBtn = document.createElement("button");
      noBtn.type = "button"; noBtn.className = "app-btn app-btn-sm";
      noBtn.textContent = "Cancel";
      const done = (approved: boolean) => {
        okBtn.disabled = true; noBtn.disabled = true;
        msg.textContent = `${summaryText} — ${approved ? "Approved" : "Cancelled"}`;
        resolve(approved);
      };
      okBtn.onclick = () => done(true);
      noBtn.onclick = () => done(false);
      row.append(okBtn, noBtn);
      card.append(msg, row);
      logEl.appendChild(card);
      logEl.scrollTop = logEl.scrollHeight;
    });
  }

  async function apiJson(path: string, init?: RequestInit): Promise<any> {
    const r = await fetch(path, { ...init, headers: getAuthHeaders(init?.headers as Record<string, string> | undefined) });
    const txt = await r.text();
    let parsed: any;
    try { parsed = JSON.parse(txt); } catch { parsed = { raw: txt.slice(0, 300) }; }
    if (!r.ok) return { error: `HTTP ${r.status}`, detail: parsed?.detail || parsed?.raw || r.statusText };
    return parsed;
  }

  async function executeTool(name: string, args: Record<string, any>): Promise<Record<string, unknown>> {
    const pid = getProjectId();
    if (!pid) return { error: "No active project selected." };

    if (name === "get_project_summary") {
      const [proj, models, spaces, kpis] = await Promise.all([
        apiJson(`/api/projects/${pid}`),
        apiJson(`/api/projects/${pid}/models`),
        apiJson(`/api/projects/${pid}/spaces/dashboard`),
        apiJson(`/api/projects/${pid}/kpis`),
      ]);
      const mList = Array.isArray(models) ? models : [];
      const byDisc: Record<string, number> = {};
      for (const m of mList) {
        const d = String(m?.discipline || "OTHER").toUpperCase();
        byDisc[d] = (byDisc[d] || 0) + 1;
      }
      return {
        project_id: pid,
        name: proj?.name || `Project ${pid}`,
        crs: proj?.crs || null,
        model_count: mList.length,
        models_by_discipline: byDisc,
        rooms_total: spaces?.rooms_total_count ?? null,
        rooms_area_m2: spaces?.rooms_total_area_m2 ?? null,
        buildings_count: Array.isArray(spaces?.by_building) ? spaces.by_building.length : null,
        units: kpis?.summary || null,
      };
    }

    if (name === "get_bim_clashes") {
      const d = await apiJson(`/api/projects/${pid}/clashes`);
      if (d?.error) return d;
      const items = Array.isArray(d?.clashes) ? d.clashes : (Array.isArray(d) ? d : []);
      return {
        project_id: pid,
        total_clashes: d?.total ?? items.length,
        summary: d?.summary || null,
        sample: items.slice(0, 15),
      };
    }

    if (name === "get_compliance_and_carbon") {
      const [egress, carbon, drift] = await Promise.all([
        apiJson(`/api/projects/${pid}/fire-egress`),
        apiJson(`/api/projects/${pid}/carbon`),
        apiJson(`/api/projects/${pid}/drift`),
      ]);
      return { project_id: pid, fire_egress: egress, carbon, drift_gatekeeper: drift?.gatekeeper || drift };
    }

    if (name === "create_issue") {
      if (!canEdit()) return { error: "Read-only role (viewer): creating issues requires editor or admin permission." };
      const title = String(args.title || "").trim();
      if (!title) return { error: "title is required" };
      const priority = ["low", "normal", "high", "critical"].includes(String(args.priority || "normal"))
        ? String(args.priority || "normal")
        : "normal";
      const ok = await requestApproval(`Create ${priority} issue "${title}" in Project ${pid}?`);
      if (!ok) return { cancelled: true };
      return await apiJson(`/api/projects/${pid}/issues`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, description: String(args.description || ""), priority }),
      });
    }

    if (name === "list_ai_changes") {
      return await apiJson(`/api/projects/${pid}/ai-changes?limit=20`);
    }

    return { error: `Unknown tool: ${name}` };
  }

  async function sendPrompt(text: string) {
    const prompt = text.trim();
    if (!prompt || busy) return;
    const valid = validateLoopbackUrl(urlInput.value);
    if (!valid) {
      createBubble("assistant", "Only local loopback AI URLs (http://127.0.0.1:8080) are allowed.");
      return;
    }
    baseUrl = valid;
    modelId = modelInput.value.trim() || DEFAULT_MODEL;
    busy = true;
    activeAbort = new AbortController();
    sendBtn.disabled = true;
    sendBtn.textContent = "…";
    createBubble("user", prompt);
    history.push({ role: "user", content: prompt });

    const pid = getProjectId();
    const sys = [
      `You are the local Masterplan Twin BIM Assistant running on the user's PC (active project_id=${pid ?? "none"}).`,
      "Always call the provided tools for live project metrics, clashes, carbon, and compliance instead of guessing.",
      "Keep replies concise and actionable.",
    ].join(" ");

    try {
      for (let step = 0; step < 6; step++) {
        const bubble = createBubble("assistant", "Thinking…");
        const streamed = await streamChat(
          baseUrl,
          {
            model: modelId,
            messages: [{ role: "system", content: sys }, ...history.slice(-16)],
            tools: TOOLS,
            tool_choice: "auto",
            max_tokens: 1536,
          },
          ({ content, reasoning }) => {
            if (content) bubble.textContent = content;
            else if (reasoning) bubble.textContent = `Thinking… (${reasoning.length} chars)`;
            logEl.scrollTop = logEl.scrollHeight;
          },
          activeAbort.signal,
        );
        const toolCalls = streamed.tool_calls || [];
        history.push({
          role: "assistant",
          content: streamed.content || "",
          ...(toolCalls.length ? { tool_calls: toolCalls } : {}),
        });
        if (!toolCalls.length) {
          bubble.textContent = streamed.content.trim() || "(Done)";
          break;
        }
        if (!streamed.content.trim()) bubble.remove();
        for (const tc of toolCalls) {
          const fnName = tc.function?.name || "";
          let fnArgs: Record<string, any> = {};
          try { fnArgs = JSON.parse(tc.function?.arguments || "{}"); } catch { fnArgs = {}; }
          const result = await executeTool(fnName, fnArgs);
          createBubble("tool", JSON.stringify(result).slice(0, 600), `Tool: ${fnName}`);
          history.push({
            role: "tool",
            tool_call_id: tc.id || `call_${step}`,
            name: fnName,
            content: JSON.stringify(result),
          });
        }
      }
    } catch (e: any) {
      if (e?.name !== "AbortError") {
        createBubble("assistant", `Local AI failed: ${e?.message || e}. Ensure llama-server is running on ${baseUrl}.`);
      }
    } finally {
      busy = false;
      activeAbort = null;
      sendBtn.disabled = false;
      sendBtn.textContent = "Send";
    }
  }

  btn.addEventListener("click", () => {
    const open = drawer.style.display === "flex";
    drawer.style.display = open ? "none" : "flex";
    if (!open) {
      void checkHealth();
      inputEl.focus();
    }
  });
  drawer.querySelector("#mt-ai-close")?.addEventListener("click", () => { drawer.style.display = "none"; });
  drawer.querySelector("#mt-ai-clear")?.addEventListener("click", () => {
    activeAbort?.abort();
    history.length = 0;
    logEl.innerHTML = "";
  });
  sendBtn.addEventListener("click", () => {
    const v = inputEl.value;
    inputEl.value = "";
    void sendPrompt(v);
  });
  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      const v = inputEl.value;
      inputEl.value = "";
      void sendPrompt(v);
    }
  });
  urlInput.addEventListener("change", () => { void checkHealth(); });
  modelInput.addEventListener("change", () => { void checkHealth(); });
  drawer.querySelectorAll<HTMLButtonElement>("[data-mt-ai-quick]").forEach((b) => {
    b.addEventListener("click", () => { void sendPrompt(b.dataset.mtAiQuick || ""); });
  });
}

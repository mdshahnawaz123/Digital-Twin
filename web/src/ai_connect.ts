/**
 * 1-Click AI & Agent Connector for Non-Technical Users.
 * Automatically configures Claude Desktop MCP, connects Local Qwen (Ollama),
 * and links Cloud AI (ChatGPT / Claude) with zero manual configuration.
 */

import { getAIProviders, setupClaudeMCP, connectLocalAI, connectCloudAI, getMCPConfig } from "./api";
import { t } from "./i18n";

/** Web version (shared server): the AI is set up for everyone by the service, so the
 * desktop-only connector (Claude Desktop config, local Qwen, your own API key) is hidden. */
export function applyAIConnectMode(hosted: boolean) {
  const btn = document.getElementById("ai-connect-btn");
  if (btn) btn.style.display = hosted ? "none" : "";
  const badge = document.getElementById("ai-status-badge");
  if (badge) {
    badge.title = hosted
      ? "AI assistant status. On the web version the AI is set up for everyone by the service."
      : "Click to 1-Click Connect Claude Desktop (MCP) or Local Qwen";
  }
}

function showHostedNotice() {
  let note = document.getElementById("ai-hosted-notice");
  if (!note) {
    note = document.createElement("div");
    note.id = "ai-hosted-notice";
    note.setAttribute("role", "dialog");
    note.setAttribute("aria-modal", "true");
    note.setAttribute("aria-labelledby", "ai-hosted-notice-title");
    note.style.cssText = "position:fixed;inset:0;background:rgba(15,23,42,0.6);display:flex;align-items:center;justify-content:center;z-index:9999;font-family:system-ui,-apple-system,sans-serif;";
    note.innerHTML = `
      <div style="background:#0f172a;border:1px solid #334155;border-radius:14px;max-width:440px;width:92vw;padding:22px;color:#f8fafc;">
        <h3 id="ai-hosted-notice-title" style="margin:0 0 10px;font-size:17px;">AI assistant on the web version</h3>
        <p style="margin:0 0 10px;color:#cbd5e1;line-height:1.5;font-size:14px;">The AI assistant is already set up for everyone on this server, so there is nothing to connect.</p>
        <p style="margin:0 0 16px;color:#cbd5e1;line-height:1.5;font-size:14px;">Connecting Claude Desktop, a local Qwen model or your own API key is part of the desktop version, which runs on your own computer.</p>
        <button type="button" id="ai-hosted-notice-close" class="app-btn app-btn-sm">Close</button>
      </div>`;
    document.body.appendChild(note);
    const close = () => { note!.style.display = "none"; };
    note.addEventListener("click", (e) => { if (e.target === note) close(); });
    note.addEventListener("keydown", (e) => { if ((e as KeyboardEvent).key === "Escape") close(); });
    document.getElementById("ai-hosted-notice-close")?.addEventListener("click", close);
  }
  note.style.display = "flex";
  (document.getElementById("ai-hosted-notice-close") as HTMLButtonElement | null)?.focus();
}

export function setupAIConnect(isHosted: () => boolean = () => false) {
  // 1. Create or mount the 1-Click AI Connect Button
  let btn = document.getElementById("ai-connect-btn");
  if (!btn) {
    btn = document.createElement("button");
    btn.id = "ai-connect-btn";
    btn.setAttribute("type", "button");
    btn.className = "app-btn app-btn-sm header-ai-connect-btn";
    btn.title = "Connect AI (Claude Desktop MCP / Local Qwen / Cloud)";
    btn.setAttribute("aria-label", "Connect AI");
    btn.innerHTML = `<span>🤖</span> <span class="ai-connect-label" data-i18n="viewer.connectAi">${t("viewer.connectAi")}</span>`;
    const badge = document.getElementById("ai-status-badge");
    if (badge && badge.parentNode) {
      btn.style.cssText = `
        background: linear-gradient(135deg, #0284c7, #6366f1);
        color: #ffffff;
        border: 1px solid rgba(255,255,255,0.2);
        font-weight: 600;
        display: inline-flex;
        align-items: center;
        gap: 4px;
        cursor: pointer;
        white-space: nowrap;
        flex-shrink: 0;
      `;
      // At narrow desktop widths (<= 1360px), shrink to an icon with tooltip so the button stays keyboard-reachable without overflowing the header
      const styleId = "ai-connect-responsive-style";
      if (!document.getElementById(styleId)) {
        const styleEl = document.createElement("style");
        styleEl.id = styleId;
        styleEl.textContent = `@media (max-width: 1360px) { #ai-connect-btn .ai-connect-label { display: none; } #ai-connect-btn { padding: 5px 8px; } }`;
        document.head.appendChild(styleEl);
      }
      badge.parentNode.insertBefore(btn, badge.nextSibling);
    }
  }

  // Also make the existing AI status badge interactive
  const badge = document.getElementById("ai-status-badge");
  if (badge) {
    badge.style.cursor = "pointer";
    badge.title = "Click to 1-Click Connect Claude Desktop (MCP) or Local Qwen";
    badge.addEventListener("click", () => openModal());
  }

  // 2. Create the Modal Dialog
  let modal = document.getElementById("ai-connect-modal");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "ai-connect-modal";
    modal.style.cssText = `
      position: fixed;
      inset: 0;
      background: rgba(15, 23, 42, 0.75);
      backdrop-filter: blur(8px);
      display: none;
      align-items: center;
      justify-content: center;
      z-index: 9999;
      font-family: system-ui, -apple-system, sans-serif;
    `;
    modal.innerHTML = `
      <div style="
        background: #0f172a;
        border: 1px solid #334155;
        border-radius: 16px;
        width: 580px;
        max-width: 95vw;
        max-height: 90vh;
        overflow-y: auto;
        color: #f8fafc;
        box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.7);
        padding: 24px;
        display: flex;
        flex-direction: column;
        gap: 18px;
      ">
        <!-- Header -->
        <div style="display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid #1e293b; padding-bottom: 14px;">
          <div>
            <h3 style="margin: 0; font-size: 17px; font-weight: 700; display: flex; align-items: center; gap: 8px;">
              <span>🤖</span> 1-Click AI & Agent Connector
            </h3>
            <div style="font-size: 12px; color: #94a3b8; margin-top: 3px;">
              Connect Claude AI Desktop (MCP) or Local Qwen in 1 click without any technical setup.
            </div>
          </div>
          <button id="ai-modal-close" style="background: transparent; border: none; color: #94a3b8; font-size: 18px; cursor: pointer; padding: 4px;">✕</button>
        </div>

        <div id="ai-feedback-banner" style="display: none; padding: 10px 14px; border-radius: 8px; font-size: 12px; font-weight: 500;"></div>

        <!-- Section 1: Claude Desktop (MCP) -->
        <div style="background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px; display: flex; flex-direction: column; gap: 10px;">
          <div style="display: flex; align-items: center; justify-content: space-between;">
            <div style="font-weight: 700; font-size: 14px; color: #38bdf8; display: flex; align-items: center; gap: 6px;">
              <span>⚡</span> Claude AI Desktop (MCP Agent)
            </div>
            <span id="claude-status-pill" style="font-size: 11px; padding: 2px 8px; border-radius: 12px; background: #334155; color: #94a3b8;">Checking...</span>
          </div>
          <div style="font-size: 12px; color: #cbd5e1; line-height: 1.4;">
            Allows <b>Claude AI</b> to directly inspect your 3D models, check Dubai Civil Defence compliance, and simulate 4D construction phasing.
          </div>
          <div style="display: flex; gap: 8px; margin-top: 4px;">
            <button id="claude-1click-btn" class="app-btn app-btn-sm" style="flex: 2; background: #0284c7; color: white; font-weight: 600; padding: 8px 12px; border: none; border-radius: 6px; cursor: pointer;">
              ⚡ 1-Click Setup Claude Desktop
            </button>
            <button id="claude-copy-btn" class="app-btn app-btn-sm" style="flex: 1; background: #334155; color: #e2e8f0; border: none; border-radius: 6px; cursor: pointer;">
              📋 Copy Config
            </button>
          </div>
          <div id="claude-note" style="font-size: 11px; color: #94a3b8; margin-top: 2px;">
            Automatically detects and writes to your Claude Desktop configuration file.
          </div>
        </div>

        <!-- Section 2: Local AI (Qwen / Ollama) -->
        <div style="background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px; display: flex; flex-direction: column; gap: 10px;">
          <div style="display: flex; align-items: center; justify-content: space-between;">
            <div style="font-weight: 700; font-size: 14px; color: #34d399; display: flex; align-items: center; gap: 6px;">
              <span>🟢</span> Local AI (Qwen 2.5 / DeepSeek - 100% Free & Offline)
            </div>
            <span id="ollama-status-pill" style="font-size: 11px; padding: 2px 8px; border-radius: 12px; background: #334155; color: #94a3b8;">Checking...</span>
          </div>
          <div style="font-size: 12px; color: #cbd5e1; line-height: 1.4;">
            Runs completely offline on your computer. Zero subscription costs, zero API keys, and your project data never leaves your workstation.
          </div>
          <div style="display: flex; gap: 8px; align-items: center;">
            <select id="local-model-select" style="flex: 1; background: #0f172a; color: white; border: 1px solid #475569; border-radius: 6px; padding: 6px 10px; font-size: 12px;">
              <option value="qwen2.5-coder">Qwen 2.5 Coder (Recommended)</option>
              <option value="qwen2.5:7b">Qwen 2.5 (7B)</option>
              <option value="deepseek-r1">DeepSeek R1</option>
              <option value="llama3">Llama 3</option>
            </select>
            <button id="local-1click-btn" class="app-btn app-btn-sm" style="flex: 1; background: #059669; color: white; font-weight: 600; padding: 8px 12px; border: none; border-radius: 6px; cursor: pointer;">
              🟢 1-Click Connect Local Qwen
            </button>
          </div>
          <div id="ollama-note" style="font-size: 11px; color: #94a3b8;">
            Works with Ollama, LM Studio, or LocalAI running on your PC.
          </div>
        </div>

        <!-- Section 3: Cloud AI (ChatGPT / Claude API) -->
        <details style="background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 14px; color: #cbd5e1; font-size: 12px;">
          <summary style="font-weight: 600; cursor: pointer; color: #e2e8f0; display: flex; align-items: center; gap: 6px;">
            <span>☁️</span> Cloud AI (Claude Opus/Sonnet/Haiku, ChatGPT GPT-4o/o1, Gemini)
          </summary>
          <div style="display: flex; flex-direction: column; gap: 10px; margin-top: 12px;">
            <div style="font-size: 11px; color: #94a3b8;">
              Works with <b>any model</b> authorized by your API key (including Claude 3 Opus, 3.5 Sonnet, 3.5 Haiku, OpenAI o1, GPT-4o, or custom model IDs).
            </div>
            <div style="display: flex; gap: 8px;">
              <select id="cloud-provider-select" style="flex: 1; background: #0f172a; color: white; border: 1px solid #475569; border-radius: 6px; padding: 6px 10px; font-size: 12px;">
                <option value="anthropic">Claude (Anthropic)</option>
                <option value="openai">ChatGPT / Codex (OpenAI)</option>
                <option value="google">Gemini (Google)</option>
              </select>
              <select id="cloud-model-preset" style="flex: 1.5; background: #0f172a; color: white; border: 1px solid #475569; border-radius: 6px; padding: 6px 10px; font-size: 12px;">
                <option value="claude-3-5-sonnet-20241022">Claude 3.5 Sonnet (Default)</option>
                <option value="claude-3-opus-20240229">Claude 3 Opus (Maximum Reasoning)</option>
                <option value="claude-3-5-haiku-20241022">Claude 3.5 Haiku (Fast & Lightweight)</option>
                <option value="custom">✎ Custom Model ID...</option>
              </select>
            </div>
            <div id="cloud-custom-model-row" style="display: none;">
              <input id="cloud-custom-model-input" type="text" placeholder="Enter custom model ID (e.g. claude-3-opus-20240229, o1, fable...)" style="width: 100%; box-sizing: border-box; background: #0f172a; color: white; border: 1px solid #38bdf8; border-radius: 6px; padding: 6px 10px; font-size: 12px;" />
            </div>
            <div>
              <input id="cloud-api-key" type="password" placeholder="Enter your API Key (sk-...)" style="width: 100%; box-sizing: border-box; background: #0f172a; color: white; border: 1px solid #475569; border-radius: 6px; padding: 7px 10px; font-size: 12px;" />
            </div>
            <button id="cloud-connect-btn" class="app-btn app-btn-sm" style="background: #4f46e5; color: white; font-weight: 600; padding: 8px 14px; border: none; border-radius: 6px; cursor: pointer;">
              Save & Connect Cloud Model
            </button>
          </div>
        </details>
      </div>
    `;
    document.body.appendChild(modal);

    // Event listeners
    btn.addEventListener("click", () => openModal());
    document.getElementById("ai-modal-close")?.addEventListener("click", () => closeModal());
    modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });

    // 1-Click Claude Setup
    document.getElementById("claude-1click-btn")?.addEventListener("click", async () => {
      showFeedback("Configuring Claude Desktop MCP automatically…", "info");
      try {
        const res = await setupClaudeMCP();
        showFeedback("✓ " + (res.message || "Claude Desktop configured successfully! Restart Claude Desktop to use Masterplan Twin tools."), "success");
        await refreshModalStatus();
      } catch (err: any) {
        showFeedback("Could not auto-write config: " + (err.message || "Unknown error"), "error");
      }
    });

    // Copy Config
    document.getElementById("claude-copy-btn")?.addEventListener("click", async () => {
      try {
        const cfg = await getMCPConfig();
        await navigator.clipboard.writeText(JSON.stringify(cfg, null, 2));
        showFeedback("✓ Claude MCP config JSON copied to clipboard!", "success");
      } catch (err: any) {
        showFeedback("Copy failed: " + err.message, "error");
      }
    });

    // 1-Click Local Qwen Setup
    document.getElementById("local-1click-btn")?.addEventListener("click", async () => {
      const select = document.getElementById("local-model-select") as HTMLSelectElement;
      const model = select?.value || "qwen2.5-coder";
      showFeedback(`Connecting to Local AI (${model})…`, "info");
      try {
        const res = await connectLocalAI(model);
        showFeedback("✓ " + (res.message || `Connected to Local AI (${model})! 100% offline & free.`), "success");
        await refreshModalStatus();
      } catch (err: any) {
        showFeedback("Local connect failed: " + err.message, "error");
      }
    });

    // Cloud Model Dropdown & Custom Model Handling
    const provSelect = document.getElementById("cloud-provider-select") as HTMLSelectElement;
    const modelSelect = document.getElementById("cloud-model-preset") as HTMLSelectElement;
    const customRow = document.getElementById("cloud-custom-model-row") as HTMLElement;
    const customInput = document.getElementById("cloud-custom-model-input") as HTMLInputElement;

    const providerModels: Record<string, Array<{ value: string; label: string }>> = {
      anthropic: [
        { value: "claude-3-5-sonnet-20241022", label: "Claude 3.5 Sonnet (Default)" },
        { value: "claude-3-opus-20240229", label: "Claude 3 Opus (Maximum Reasoning)" },
        { value: "claude-3-5-haiku-20241022", label: "Claude 3.5 Haiku (Fast & Lightweight)" },
        { value: "custom", label: "✎ Custom Model ID..." },
      ],
      openai: [
        { value: "gpt-4o", label: "ChatGPT GPT-4o (Default)" },
        { value: "gpt-4o-mini", label: "ChatGPT GPT-4o mini (Fast)" },
        { value: "o1", label: "OpenAI o1 (Deep Reasoning)" },
        { value: "o3-mini", label: "OpenAI o3-mini" },
        { value: "custom", label: "✎ Custom Model ID..." },
      ],
      google: [
        { value: "gemini-2.0-flash", label: "Gemini 2.0 Flash (Default)" },
        { value: "gemini-1.5-pro", label: "Gemini 1.5 Pro" },
        { value: "custom", label: "✎ Custom Model ID..." },
      ],
    };

    provSelect?.addEventListener("change", () => {
      const p = provSelect.value;
      const list = providerModels[p] || [];
      if (modelSelect) {
        modelSelect.innerHTML = list.map(m => `<option value="${m.value}">${m.label}</option>`).join("");
        if (customRow) customRow.style.display = modelSelect.value === "custom" ? "block" : "none";
      }
    });

    modelSelect?.addEventListener("change", () => {
      if (customRow) customRow.style.display = modelSelect.value === "custom" ? "block" : "none";
      if (modelSelect.value === "custom") {
        customInput?.focus();
      }
    });

    // Cloud Connect
    document.getElementById("cloud-connect-btn")?.addEventListener("click", async () => {
      const prov = provSelect?.value || "anthropic";
      let chosenModel = modelSelect?.value || "claude-3-5-sonnet-20241022";
      if (chosenModel === "custom") {
        chosenModel = customInput?.value.trim() || "";
        if (!chosenModel) {
          showFeedback("Please enter your custom model name (e.g. claude-3-opus-20240229)", "error");
          return;
        }
      }
      const key = (document.getElementById("cloud-api-key") as HTMLInputElement)?.value || "";
      if (!key.trim()) {
        showFeedback("Please enter your API key", "error");
        return;
      }
      showFeedback(`Connecting to ${prov} (${chosenModel})…`, "info");
      try {
        const res = await connectCloudAI(prov, key, chosenModel);
        showFeedback("✓ " + (res.message || `Connected to ${prov} (${chosenModel})!`), "success");
        await refreshModalStatus();
      } catch (err: any) {
        showFeedback("Cloud connect failed: " + err.message, "error");
      }
    });
  }

  function openModal() {
    if (isHosted()) { showHostedNotice(); return; }
    if (modal) modal.style.display = "flex";
    refreshModalStatus();
  }

  function closeModal() {
    if (modal) modal.style.display = "none";
  }

  function showFeedback(msg: string, type: "info" | "success" | "error") {
    const banner = document.getElementById("ai-feedback-banner");
    if (!banner) return;
    banner.textContent = msg;
    banner.style.display = "block";
    if (type === "success") {
      banner.style.background = "rgba(16, 185, 129, 0.2)";
      banner.style.border = "1px solid #10b981";
      banner.style.color = "#34d399";
    } else if (type === "error") {
      banner.style.background = "rgba(239, 68, 68, 0.2)";
      banner.style.border = "1px solid #ef4444";
      banner.style.color = "#f87171";
    } else {
      banner.style.background = "rgba(2, 132, 199, 0.2)";
      banner.style.border = "1px solid #0284c7";
      banner.style.color = "#38bdf8";
    }
  }

  async function refreshModalStatus() {
    try {
      const data = await getAIProviders();
      const claudePill = document.getElementById("claude-status-pill");
      if (claudePill) {
        if (data.claude_desktop?.is_configured) {
          claudePill.textContent = "✓ Connected";
          claudePill.style.background = "rgba(16, 185, 129, 0.2)";
          claudePill.style.color = "#34d399";
        } else {
          claudePill.textContent = "Not Connected";
          claudePill.style.background = "#334155";
          claudePill.style.color = "#94a3b8";
        }
      }

      const ollamaPill = document.getElementById("ollama-status-pill");
      const ollamaNote = document.getElementById("ollama-note");
      if (ollamaPill) {
        if (data.local_ollama?.running) {
          ollamaPill.textContent = `✓ Ollama Detected (${data.local_ollama.models?.length || 0} models)`;
          ollamaPill.style.background = "rgba(16, 185, 129, 0.2)";
          ollamaPill.style.color = "#34d399";
          if (ollamaNote && data.local_ollama.models?.length) {
            ollamaNote.textContent = `Found installed models: ${data.local_ollama.models.slice(0, 3).join(", ")}`;
          }
        } else {
          ollamaPill.textContent = "Ollama Offline";
          ollamaPill.style.background = "#334155";
          ollamaPill.style.color = "#94a3b8";
        }
      }
    } catch {
      // offline or pending
    }
  }
}

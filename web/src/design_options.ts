/** Design Options: link Masterplan Twin to the separate local REA Spacio studio. */
import { checkDesignStudioStatus, getDesignStudioConfig, type DesignStudioConfig } from "./api";

function setStatus(el: HTMLElement, text: string, state: "idle" | "ok" | "warn" | "error"): void {
  el.textContent = text;
  el.dataset.state = state;
  if (state === "ok") {
    el.style.borderColor = "#166534";
    el.style.background = "rgba(22, 101, 52, 0.18)";
    el.style.color = "#86efac";
  } else if (state === "warn") {
    el.style.borderColor = "#92400e";
    el.style.background = "rgba(146, 64, 14, 0.18)";
    el.style.color = "#fcd34d";
  } else if (state === "error") {
    el.style.borderColor = "#991b1b";
    el.style.background = "rgba(153, 27, 27, 0.18)";
    el.style.color = "#fca5a5";
  } else {
    el.style.borderColor = "#334155";
    el.style.background = "#0f172a";
    el.style.color = "#94a3b8";
  }
}

export function setupDesignOptions(): void {
  const trigger = document.getElementById("toggle-design-options-btn") as HTMLButtonElement | null;
  const modal = document.getElementById("design-options-modal") as HTMLElement | null;
  const closeBtn = document.getElementById("close-design-options-btn") as HTMLButtonElement | null;
  const openBtn = document.getElementById("open-design-studio-btn") as HTMLAnchorElement | null;
  const testBtn = document.getElementById("test-design-studio-btn") as HTMLButtonElement | null;
  const uploadBtn = document.getElementById("design-studio-upload-btn") as HTMLButtonElement | null;
  const statusEl = document.getElementById("design-studio-status") as HTMLElement | null;
  const urlEl = document.getElementById("design-studio-url") as HTMLElement | null;
  if (!trigger || !modal || !statusEl || !urlEl) return;

  let config: DesignStudioConfig | null = null;

  const applyConfig = (cfg: DesignStudioConfig) => {
    config = cfg;
    urlEl.textContent = cfg.enabled ? `Configured URL: ${cfg.url}` : cfg.error || "Design Options Studio is not configured.";
    if (cfg.enabled && openBtn) {
      openBtn.href = cfg.url;
      openBtn.removeAttribute("aria-disabled");
      openBtn.style.opacity = "1";
      openBtn.style.pointerEvents = "";
      setStatus(statusEl, document.body.classList.contains("hosted-web")
        ? "Design there, then press Hub and \u201cSend to ArchiTwin Hub\u201d: the concept arrives under Concepts here."
        : "Studio link ready. Start the studio app, then use Test connection if needed.", "ok");
    } else {
      if (openBtn) {
        openBtn.href = "#";
        openBtn.setAttribute("aria-disabled", "true");
        openBtn.style.opacity = "0.5";
        openBtn.style.pointerEvents = "none";
      }
      setStatus(statusEl, cfg.error || "Design Options Studio is not configured.", "warn");
    }
  };

  const loadConfig = async () => {
    setStatus(statusEl, "Checking studio configuration…", "idle");
    try {
      applyConfig(await getDesignStudioConfig());
    } catch (err: any) {
      setStatus(statusEl, err?.message || "Could not load the Design Options Studio configuration.", "error");
    }
  };

  const open = () => {
    modal.style.display = "flex";
    void loadConfig();
  };
  const close = () => { modal.style.display = "none"; };

  trigger.addEventListener("click", open);
  closeBtn?.addEventListener("click", close);
  modal.addEventListener("click", (event) => {
    if (event.target === modal) close();
  });
  openBtn?.addEventListener("click", (event) => {
    if (!config?.enabled) event.preventDefault();
  });
  testBtn?.addEventListener("click", async () => {
    testBtn.disabled = true;
    setStatus(statusEl, "Testing connection to the studio…", "idle");
    try {
      const status = await checkDesignStudioStatus();
      if (status.reachable) {
        setStatus(statusEl, `Studio reachable · ${status.latency_ms ?? "?"} ms`, "ok");
      } else {
        const detail = (status.detail || "No response").slice(0, 160);
        setStatus(statusEl, `Studio not reachable · ${detail}`, "warn");
      }
    } catch (err: any) {
      setStatus(statusEl, err?.message || "Connection test failed.", "error");
    } finally {
      testBtn.disabled = false;
    }
  });
  uploadBtn?.addEventListener("click", () => {
    close();
    (document.getElementById("ifc-file-input") as HTMLInputElement | null)?.click();
  });
  if (uploadBtn && uploadBtn.parentElement && !document.getElementById("design-studio-concepts-btn")) {
    const conceptsBtn = document.createElement("button");
    conceptsBtn.id = "design-studio-concepts-btn";
    conceptsBtn.className = "app-btn";
    conceptsBtn.style.padding = "7px 14px";
    conceptsBtn.title = "Import .concept.json packages, compare in Decision Room, and check live Drift";
    conceptsBtn.textContent = "📐 Concepts & Decision Room";
    conceptsBtn.addEventListener("click", () => {
      close();
      (document.getElementById("toggle-concepts-btn") as HTMLButtonElement | null)?.click();
    });
    uploadBtn.parentElement.appendChild(conceptsBtn);
  }
}

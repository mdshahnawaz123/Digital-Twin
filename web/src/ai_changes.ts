/**
 * T-015: AI Changes list & Undo + API Keys Management.
 * Injected dynamically from TypeScript without editing web/index.html.
 */
import { apiErrorMessage, getAuthHeaders } from "./api";

const esc = (t: unknown) =>
  String(t ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#039;",
      }[c] as any)
  );

/** Sets up the Coordinate -> 🤖 AI changes modal and menu item */
export function setupAiChanges(getProjectId: () => number | null, canEdit: () => boolean) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-ai-changes-btn")) return;

  const btn = document.createElement("button");
  btn.id = "toggle-ai-changes-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "View changes made by AI tools and revert them if needed";
  btn.textContent = "🤖 AI changes";
  menu.appendChild(btn);

  const modal = document.createElement("div");
  modal.id = "ai-changes-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 850px; max-height: 85vh; display: flex; flex-direction: column;">
      <div class="modal-header">
        <span style="font-weight: 600; font-size: 15px; color: #fff;">🤖 AI Changes & History</span>
        <button id="close-ai-changes-btn" class="modal-close-btn">×</button>
      </div>
      <div class="modal-body" style="overflow-y: auto; padding: 16px; color: #ddd; font-size: 13px;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
          <p style="margin: 0; color: #aaa;">Review coordinate movements, issue creations, and actions taken by AI connectors.</p>
          <button id="refresh-ai-changes-btn" class="app-btn app-btn-sm">↻ Refresh</button>
        </div>
        <div id="ai-changes-status" style="margin-bottom: 10px; font-size: 12px; color: #ff8585;"></div>
        <div id="ai-changes-list" style="overflow-x: auto;">
          <div style="color: #888; text-align: center; padding: 20px;">Loading changes...</div>
        </div>
      </div>
    </div>
  `;
  document.body.appendChild(modal);

  const openModal = () => {
    modal.style.display = "flex";
    loadChanges();
  };
  const closeModal = () => (modal.style.display = "none");

  btn.addEventListener("click", openModal);
  document.getElementById("close-ai-changes-btn")?.addEventListener("click", closeModal);
  document.getElementById("refresh-ai-changes-btn")?.addEventListener("click", () => loadChanges());
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });

  async function loadChanges() {
    const pid = getProjectId();
    const listEl = document.getElementById("ai-changes-list");
    const statusEl = document.getElementById("ai-changes-status");
    if (!listEl) return;
    if (statusEl) statusEl.textContent = "";

    if (!pid) {
      listEl.innerHTML = `<div style="color: #888; text-align: center; padding: 20px;">Please open a project first.</div>`;
      return;
    }

    try {
      const resp = await fetch(`/api/projects/${pid}/ai-changes`, { headers: getAuthHeaders() });
      if (!resp.ok) {
        listEl.innerHTML = `<div style="color: #ff8585; padding: 12px;">${await apiErrorMessage(resp, "Failed to load AI changes")}</div>`;
        return;
      }
      const items = await resp.json();
      if (!items.length) {
        listEl.innerHTML = `<div style="color: #888; text-align: center; padding: 30px;">No changes have been made by AI agents in this project yet.</div>`;
        return;
      }

      const editable = canEdit();
      let html = `
        <table style="width: 100%; border-collapse: collapse; font-size: 12px; text-align: left;">
          <thead>
            <tr style="border-bottom: 1px solid #333; color: #888;">
              <th style="padding: 8px;">Time (UTC)</th>
              <th style="padding: 8px;">Action</th>
              <th style="padding: 8px;">Object ID</th>
              <th style="padding: 8px;">Details</th>
              <th style="padding: 8px;">Status</th>
              <th style="padding: 8px; text-align: right;">Action</th>
            </tr>
          </thead>
          <tbody>
      `;

      for (const item of items) {
        const isUndone = Boolean(item.undone_at);
        let detailStr = "";
        if (item.kind === "model_placement") {
          const a = item.after || {};
          detailStr = `x: ${a.place_x ?? 0}, y: ${a.place_y ?? 0}, rot: ${a.place_rot_deg ?? 0}°`;
        } else if (item.kind === "issue_created") {
          detailStr = esc(item.after?.title || "Issue created");
        }

        const dateStr = item.at ? item.at.replace("T", " ").substring(0, 19) : "—";
        const statusBadge = isUndone
          ? `<span style="background: #332020; color: #ff8585; padding: 2px 6px; border-radius: 4px; font-size: 11px;">Undone (${esc(item.undone_at.substring(0, 16))})</span>`
          : `<span style="background: #1c2e1c; color: #73d13d; padding: 2px 6px; border-radius: 4px; font-size: 11px;">Active</span>`;

        html += `
          <tr style="border-bottom: 1px solid #222;" data-change-id="${item.id}">
            <td style="padding: 8px; color: #aaa;">${esc(dateStr)}</td>
            <td style="padding: 8px; font-weight: 500;">${esc(item.kind)}</td>
            <td style="padding: 8px; color: #888;">#${esc(item.object_id)}</td>
            <td style="padding: 8px; color: #ccc;">${detailStr}</td>
            <td style="padding: 8px;">${statusBadge}</td>
            <td style="padding: 8px; text-align: right;">
              ${
                !isUndone && editable
                  ? `<button class="app-btn app-btn-sm undo-change-btn" data-id="${item.id}" style="font-size: 11px; padding: 2px 8px;">Undo</button>`
                  : ""
              }
            </td>
          </tr>
        `;
      }

      html += `</tbody></table>`;
      listEl.innerHTML = html;

      // Hook up undo buttons
      listEl.querySelectorAll<HTMLButtonElement>(".undo-change-btn").forEach((b) => {
        b.addEventListener("click", async () => {
          const changeId = b.dataset.id;
          if (!changeId) return;
          b.disabled = true;
          b.textContent = "Undoing...";
          try {
            const uResp = await fetch(`/api/projects/${pid}/ai-changes/${changeId}/undo`, {
              method: "POST",
              headers: getAuthHeaders(),
            });
            if (!uResp.ok) {
              const err = await uResp.json().catch(() => ({ detail: "Undo failed" }));
              if (statusEl) statusEl.textContent = `⚠️ ${err.detail || "Undo failed"}`;
              b.disabled = false;
              b.textContent = "Undo";
              return;
            }
            // Success
            loadChanges();
          } catch (e: any) {
            if (statusEl) statusEl.textContent = `⚠️ Error: ${e.message}`;
            b.disabled = false;
            b.textContent = "Undo";
          }
        });
      });
    } catch (e: any) {
      listEl.innerHTML = `<div style="color: #ff8585; padding: 12px;">Failed to load: ${esc(e.message)}</div>`;
    }
  }
}

/** Sets up the Admin -> 🔑 API keys modal and menu item */
export function setupApiKeys(getProjectId: () => number | null, isAdmin: () => boolean) {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-api-keys-btn")) return;

  const btn = document.createElement("button");
  btn.id = "toggle-api-keys-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Manage API keys and connectors for external AI clients";
  btn.textContent = "🔑 API keys";
  menu.appendChild(btn);

  const refreshRole = () => (btn.style.display = isAdmin() ? "" : "none");
  refreshRole();
  document.getElementById("menu-project-btn")?.addEventListener("click", refreshRole);

  const modal = document.createElement("div");
  modal.id = "api-keys-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 850px; max-height: 85vh; display: flex; flex-direction: column;">
      <div class="modal-header">
        <span style="font-weight: 600; font-size: 15px; color: #fff;">🔑 API Keys & AI Connectors</span>
        <button id="close-api-keys-btn" class="modal-close-btn">×</button>
      </div>
      <div class="modal-body" style="overflow-y: auto; padding: 16px; color: #ddd; font-size: 13px;">
        <section style="background: #181c24; border: 1px solid #2a3346; border-radius: 6px; padding: 14px; margin-bottom: 20px;">
          <h4 style="margin: 0 0 10px 0; color: #fff; font-size: 14px;">Generate New API Key</h4>
          
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 12px;">
            <div>
              <label style="display: block; font-size: 12px; color: #aaa; margin-bottom: 4px;">Key Label / Client Name</label>
              <input id="key-label-input" class="app-text-input" style="width: 100%; box-sizing: border-box;" placeholder="e.g. Claude Desktop, Qwen MCP" />
            </div>
            <div>
              <label style="display: block; font-size: 12px; color: #aaa; margin-bottom: 4px;">Scope / Permission</label>
              <select id="key-scope-select" class="app-select" style="width: 100%; box-sizing: border-box;">
                <option value="models:read">Read models (read-only)</option>
                <option value="project:edit">Edit this project (AI)</option>
              </select>
            </div>
          </div>

          <div id="key-edit-options" style="display: none; background: #201a14; border: 1px solid #4a341b; border-radius: 4px; padding: 10px; margin-bottom: 12px;">
            <div style="color: #e6a23c; font-size: 12px; margin-bottom: 8px;">
              ⚠️ <b>Warning:</b> Edit keys allow external AI clients to directly modify coordinate placements and raise issues in the project.
            </div>
            <div style="display: flex; gap: 12px; align-items: center;">
              <div>
                <label style="font-size: 11px; color: #aaa;">Project ID: </label>
                <span id="key-project-display" style="font-weight: bold; color: #fff;"></span>
              </div>
              <div style="display: flex; align-items: center; gap: 6px;">
                <label style="font-size: 11px; color: #aaa;">Expiry (max 90 days): </label>
                <input id="key-days-input" class="app-text-input" type="number" min="1" max="90" value="30" style="width: 60px;" />
                <span style="font-size: 11px; color: #aaa;">days</span>
              </div>
            </div>
          </div>

          <div style="display: flex; justify-content: flex-end; align-items: center; gap: 10px;">
            <span id="key-create-status" style="font-size: 12px; color: #ff8585;"></span>
            <button id="key-generate-btn" class="app-btn app-btn-primary">Generate Key</button>
          </div>

          <div id="new-key-display-box" style="display: none; margin-top: 14px; background: #132415; border: 1px solid #2b542c; border-radius: 6px; padding: 12px;">
            <div style="color: #73d13d; font-weight: 600; font-size: 13px; margin-bottom: 4px;">✓ Key Generated Successfully</div>
            <div style="color: #ff9800; font-size: 11px; margin-bottom: 8px;">⚠️ Copy this key now: it is stored only as a hash and cannot be shown again.</div>
            <div style="display: flex; gap: 8px; align-items: center;">
              <input id="new-token-val" class="app-text-input" readonly style="flex: 1; font-family: monospace; background: #0c180e; color: #a3e635;" />
              <button id="copy-token-btn" class="app-btn app-btn-sm">Copy</button>
            </div>
          </div>
        </section>

        <section>
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
            <h4 style="margin: 0; color: #fff; font-size: 14px;">Existing API Keys</h4>
            <button id="refresh-keys-btn" class="app-btn app-btn-sm">↻ Refresh</button>
          </div>
          <div id="keys-list-container">Loading keys...</div>
        </section>
      </div>
    </div>
  `;
  document.body.appendChild(modal);

  const openModal = () => {
    modal.style.display = "flex";
    updateEditOptions();
    loadKeys();
  };
  const closeModal = () => (modal.style.display = "none");

  btn.addEventListener("click", openModal);
  document.getElementById("close-api-keys-btn")?.addEventListener("click", closeModal);
  document.getElementById("refresh-keys-btn")?.addEventListener("click", () => loadKeys());
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });

  const scopeSelect = document.getElementById("key-scope-select") as HTMLSelectElement;
  const editOptions = document.getElementById("key-edit-options") as HTMLElement;
  const projectDisplay = document.getElementById("key-project-display") as HTMLElement;

  function updateEditOptions() {
    const isEdit = scopeSelect.value === "project:edit";
    editOptions.style.display = isEdit ? "block" : "none";
    const pid = getProjectId();
    projectDisplay.textContent = pid ? String(pid) : "No project active";
  }

  scopeSelect?.addEventListener("change", updateEditOptions);

  // Generate Key
  const genBtn = document.getElementById("key-generate-btn") as HTMLButtonElement;
  genBtn?.addEventListener("click", async () => {
    const labelInput = document.getElementById("key-label-input") as HTMLInputElement;
    const daysInput = document.getElementById("key-days-input") as HTMLInputElement;
    const statusEl = document.getElementById("key-create-status") as HTMLElement;
    const displayBox = document.getElementById("new-key-display-box") as HTMLElement;
    const tokenVal = document.getElementById("new-token-val") as HTMLInputElement;

    statusEl.textContent = "";
    displayBox.style.display = "none";

    const label = labelInput.value.trim();
    if (!label) {
      statusEl.textContent = "Please enter a key label.";
      return;
    }

    const scope = scopeSelect.value;
    const pid = getProjectId();
    let body: any = { label, scope };

    if (scope === "project:edit") {
      if (!pid) {
        statusEl.textContent = "An edit key requires an active project.";
        return;
      }
      body.project_id = pid;
      const days = parseInt(daysInput.value || "30", 10);
      if (isNaN(days) || days < 1 || days > 90) {
        statusEl.textContent = "Expiry must be between 1 and 90 days.";
        return;
      }
      body.days = days;
    }

    genBtn.disabled = true;
    try {
      const resp = await fetch("/api/api-tokens", {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(body),
      });

      if (!resp.ok) {
        statusEl.textContent = `⚠️ ${await apiErrorMessage(resp, "Failed to create key")}`;
        genBtn.disabled = false;
        return;
      }

      const res = await resp.json();
      tokenVal.value = res.token || "";
      displayBox.style.display = "block";
      labelInput.value = "";
      loadKeys();
    } catch (e: any) {
      statusEl.textContent = `⚠️ Error: ${e.message}`;
    } finally {
      genBtn.disabled = false;
    }
  });

  // Copy button
  document.getElementById("copy-token-btn")?.addEventListener("click", () => {
    const tokenVal = document.getElementById("new-token-val") as HTMLInputElement;
    if (tokenVal?.value) {
      navigator.clipboard.writeText(tokenVal.value);
      const copyBtn = document.getElementById("copy-token-btn") as HTMLButtonElement;
      if (copyBtn) {
        copyBtn.textContent = "Copied!";
        setTimeout(() => (copyBtn.textContent = "Copy"), 2000);
      }
    }
  });

  // Load existing keys
  async function loadKeys() {
    const listEl = document.getElementById("keys-list-container");
    if (!listEl) return;
    try {
      const resp = await fetch("/api/api-tokens", { headers: getAuthHeaders() });
      if (!resp.ok) {
        listEl.innerHTML = `<div style="color: #ff8585; padding: 12px;">${await apiErrorMessage(resp, "Could not load keys")}</div>`;
        return;
      }
      const keys = await resp.json();
      if (!keys.length) {
        listEl.innerHTML = `<div style="color: #888; text-align: center; padding: 20px;">No API keys generated yet.</div>`;
        return;
      }

      let html = `
        <table style="width: 100%; border-collapse: collapse; font-size: 12px; text-align: left;">
          <thead>
            <tr style="border-bottom: 1px solid #333; color: #888;">
              <th style="padding: 8px;">Label</th>
              <th style="padding: 8px;">Scope</th>
              <th style="padding: 8px;">Project</th>
              <th style="padding: 8px;">Created</th>
              <th style="padding: 8px;">Expires</th>
              <th style="padding: 8px;">Status</th>
              <th style="padding: 8px; text-align: right;">Action</th>
            </tr>
          </thead>
          <tbody>
      `;

      for (const k of keys) {
        const isRevoked = k.revoked;
        const statusBadge = isRevoked
          ? `<span style="background: #332020; color: #ff8585; padding: 2px 6px; border-radius: 4px; font-size: 11px;">Revoked</span>`
          : `<span style="background: #1c2e1c; color: #73d13d; padding: 2px 6px; border-radius: 4px; font-size: 11px;">Active</span>`;

        html += `
          <tr style="border-bottom: 1px solid #222;" data-token-id="${k.id}">
            <td style="padding: 8px; font-weight: 500; color: #fff;">${esc(k.label)}</td>
            <td style="padding: 8px; font-family: monospace; color: #60a5fa;">${esc(k.scope)}</td>
            <td style="padding: 8px; color: #aaa;">${k.project_id ? `#${k.project_id}` : "All (non-confidential)"}</td>
            <td style="padding: 8px; color: #888;">${esc(k.created_at ? k.created_at.substring(0, 10) : "—")}</td>
            <td style="padding: 8px; color: #888;">${esc(k.expires_at ? k.expires_at.substring(0, 10) : "Never")}</td>
            <td style="padding: 8px;">${statusBadge}</td>
            <td style="padding: 8px; text-align: right;">
              ${
                !isRevoked
                  ? `<button class="app-btn app-btn-sm revoke-token-btn" data-id="${k.id}" style="color: #ff8585; font-size: 11px; padding: 2px 8px;">Revoke</button>`
                  : ""
              }
            </td>
          </tr>
        `;
      }

      html += `</tbody></table>`;
      listEl.innerHTML = html;

      // Hook up revoke buttons
      listEl.querySelectorAll<HTMLButtonElement>(".revoke-token-btn").forEach((b) => {
        b.addEventListener("click", async () => {
          const tid = b.dataset.id;
          if (!tid) return;
          if (!confirm("Are you sure you want to revoke this API key? Any AI client using it will be disconnected.")) return;
          b.disabled = true;
          try {
            const rResp = await fetch(`/api/api-tokens/${tid}`, { method: "DELETE", headers: getAuthHeaders() });
            if (!rResp.ok) {
              alert(await apiErrorMessage(rResp, "Failed to revoke key"));
              b.disabled = false;
              return;
            }
            loadKeys();
          } catch (e: any) {
            alert(`Error: ${e.message}`);
            b.disabled = false;
          }
        });
      });
    } catch (e: any) {
      listEl.innerHTML = `<div style="color: #ff8585; padding: 12px;">Failed to load: ${esc(e.message)}</div>`;
    }
  }
}

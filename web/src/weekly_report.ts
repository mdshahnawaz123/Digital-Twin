/**
 * L3: Weekly management report UI (PDF + Excel).
 *
 * Injected into #menu-project-panel from TypeScript (never touches index.html).
 */

export function setupWeeklyReport(getProjectId: () => number | null): void {
  const menu = document.getElementById("menu-project-panel");
  if (!menu || document.getElementById("toggle-weekly-report-menu-btn")) return;

  const btn = document.createElement("button");
  btn.id = "toggle-weekly-report-menu-btn";
  btn.className = "app-btn menu-item";
  btn.setAttribute("role", "menuitem");
  btn.title = "Weekly Management Report: download 1-click PDF & Excel covering progress, cost, quality, revisions, and sales";
  btn.textContent = "🗞️ Weekly report";
  menu.appendChild(btn);

  const modal = document.createElement("div");
  modal.id = "weekly-report-modal";
  modal.className = "modal-backdrop";
  modal.style.display = "none";
  modal.innerHTML = `
    <div class="modal-card" style="max-width: 480px; display: flex; flex-direction: column;">
      <div class="modal-header">
        <span style="font-weight: 600; font-size: 15px; color: #fff;">📊 Weekly Management Report</span>
        <button id="close-weekly-report-btn" class="modal-close-btn" aria-label="Close">×</button>
      </div>
      <div class="modal-body" style="padding: 16px; font-size: 13px; color: #e2e8f0; display: flex; flex-direction: column; gap: 14px;">
        <p style="margin: 0; color: #94a3b8; line-height: 1.45;">
          Download the latest executive summary covering 4D progress, commercial cost &amp; cash flow, data quality, revision changes, and sales inventory.
        </p>
        <div style="display: flex; gap: 12px; margin-top: 4px;">
          <a id="weekly-report-pdf-btn" class="app-btn app-btn-primary" href="#" download style="flex: 1; text-align: center; text-decoration: none; display: flex; align-items: center; justify-content: center; gap: 6px; padding: 10px 14px; font-weight: 600;">
            📄 Download PDF
          </a>
          <a id="weekly-report-xlsx-btn" class="app-btn app-btn-secondary" href="#" download style="flex: 1; text-align: center; text-decoration: none; display: flex; align-items: center; justify-content: center; gap: 6px; padding: 10px 14px; font-weight: 600;">
            📊 Download Excel
          </a>
        </div>
        <div id="weekly-report-msg" style="font-size: 12px; color: #64748b; text-align: center; min-height: 16px;"></div>
      </div>
    </div>
  `;
  document.body.appendChild(modal);

  const closeBtn = document.getElementById("close-weekly-report-btn");
  const pdfBtn = document.getElementById("weekly-report-pdf-btn") as HTMLAnchorElement | null;
  const xlsxBtn = document.getElementById("weekly-report-xlsx-btn") as HTMLAnchorElement | null;
  const msgEl = document.getElementById("weekly-report-msg");

  function openModal(): void {
    const pid = getProjectId();
    if (!pid) {
      if (msgEl) msgEl.textContent = "Please select or load a project first.";
      if (pdfBtn) { pdfBtn.removeAttribute("href"); }
      if (xlsxBtn) { xlsxBtn.removeAttribute("href"); }
    } else {
      if (msgEl) msgEl.textContent = `Ready for download (Project #${pid})`;
      if (pdfBtn) {
        pdfBtn.href = `/api/projects/${pid}/weekly-report.pdf`;
      }
      if (xlsxBtn) {
        xlsxBtn.href = `/api/projects/${pid}/weekly-report.xlsx`;
      }
    }
    modal.style.display = "flex";
  }

  function closeModal(): void {
    modal.style.display = "none";
  }

  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    openModal();
  });

  if (closeBtn) {
    closeBtn.addEventListener("click", closeModal);
  }

  modal.addEventListener("click", (e) => {
    if (e.target === modal) {
      closeModal();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && modal.style.display === "flex") {
      closeModal();
    }
  });
}

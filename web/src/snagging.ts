/**
 * T-013: Site snagging on phone/tablet (photo pinned to 3D model -> issue).
 *
 * Requirements:
 * - 📍 Snag button in toolbar (opens mobile bottom sheet for photo capture & pinning)
 * - Snags button in #menu-project-panel (opens snags drawer with filters, thumbnails, Excel export)
 * - Photo input: <input type="file" accept="image/*" capture="environment"> with thumbnail preview
 * - Responsive phone layout at 390x844 and tablet at 820x1180:
 *   - Big tap targets (>= 44px)
 *   - Bottom sheet layout
 *   - No horizontal scroll
 *   - 3D view stays visible and usable behind it
 * - Snag list: status/assignee/overdue filters, tap row to fly & highlight, photo thumbnails (lightbox on tap), Close/Reopen
 * - 3D pin markers shown while snags list is active
 */

import * as THREE from "three";
import { getAuthHeaders, apiErrorMessage } from "./api";
import { personName } from "./people";
import { t } from "./i18n";

export interface SnagIssue {
  id: number;
  guid?: string;
  project_id: number;
  title: string;
  description?: string | null;
  status: string;
  priority: string;
  topic_type: string;
  stage?: string | null;
  creation_author?: string;
  creation_date?: string;
  assigned_to?: string | null;
  due_date?: string | null;
  viewpoint_data?: any;
  linked_elements?: any;
  photos?: SnagPhoto[];
}

export interface SnagPhoto {
  id: number;
  issue_id: number;
  project_id: number;
  content_type: string;
  width: number;
  height: number;
  size: number;
  created_by?: string;
  created_at?: string;
  url: string;
  thumb_url: string;
}

const escapeHtml = (s: unknown) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => (({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]));

export class SnaggingController {
  private viewer: any;
  private getProjectId: () => number | null;
  private getRole: () => string | null;
  private isAuthEnabled: () => boolean;
  private showStatusPill: (msg: string, duration?: number) => void;

  private activeSnags: SnagIssue[] = [];
  private pinsGroup: THREE.Group | null = null;
  private selectedElement: { modelId: number; globalId: string } | null = null;
  private capturedViewpoint: any = null;
  private currentPhotoFile: File | null = null;

  // UI elements
  private formSheet!: HTMLElement;
  private listModal!: HTMLElement;
  private lightboxModal!: HTMLElement;

  constructor(
    viewer: any,
    getProjectId: () => number | null,
    getRole: () => string | null,
    isAuthEnabled: () => boolean,
    showStatusPill: (msg: string, duration?: number) => void
  ) {
    this.viewer = viewer;
    this.getProjectId = getProjectId;
    this.getRole = getRole;
    this.isAuthEnabled = isAuthEnabled;
    this.showStatusPill = showStatusPill;

    this.initUI();
    this.setupViewerHooks();

    // Expose test hook
    (window as any).__mtSnagging = {
      viewer: () => this.viewer,
      openNewSnagForm: () => this.openFormSheet(),
      openSnagsList: () => this.openSnagsList(),
      closeAll: () => {
        this.closeFormSheet();
        this.closeSnagsList();
        this.closeLightbox();
      },
      getPins: () => this.pinsGroup?.children.map((c) => ({ id: c.userData.issueId, pos: c.position })) ?? [],
      getSnags: () => [...this.activeSnags],
      refreshPins: () => this.refreshPins(),
    };
  }

  private canEdit(): boolean {
    if (!this.isAuthEnabled()) return true;
    const role = this.getRole();
    return role === "editor" || role === "admin";
  }

  private initUI() {
    this.injectStyles();
    this.injectMenuButtons();
    this.buildFormSheet();
    this.buildListModal();
    this.buildLightbox();
  }

  private injectStyles() {
    if (document.getElementById("snagging-styles")) return;
    const style = document.createElement("style");
    style.id = "snagging-styles";
    style.textContent = `
      .snag-btn-tap {
        min-height: 46px !important;
        min-width: 46px !important;
        box-sizing: border-box !important;
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        touch-action: manipulation !important;
      }
      @media (min-width: 641px) {
        #toggle-snag-toolbar-btn.snag-btn-tap {
          min-height: 36px !important;
          min-width: 44px !important;
        }
      }
      #menu-project-panel .snag-btn-tap { justify-content: flex-start !important; width: 100%; }  /* lines up with the other menu items */
      .snag-input-tap {
        min-height: 46px !important;
        padding: 10px 12px !important;
        box-sizing: border-box !important;
        font-size: 14px !important;
        touch-action: manipulation !important;
      }
      .snag-bottom-sheet {
        position: fixed;
        bottom: 0;
        left: 0;
        right: 0;
        max-height: 80vh;
        background: #0f172a;
        color: #f8fafc;
        border-top: 2px solid #e11d48;
        border-radius: 16px 16px 0 0;
        box-shadow: 0 -10px 30px rgba(0,0,0,0.6);
        z-index: 2200;
        padding: 16px;
        box-sizing: border-box;
        overflow-y: auto;
        overflow-x: hidden;
        width: 100%;
        max-width: 100vw;
        animation: snagSlideUp 0.22s ease-out;
      }
      @media (min-width: 640px) {
        .snag-bottom-sheet {
          left: 50%;
          transform: translateX(-50%);
          max-width: 560px;
          border-radius: 16px;
          bottom: 24px;
        }
      }
      @keyframes snagSlideUp {
        from { transform: translateY(100%); }
        to { transform: translateY(0); }
      }
      @media (min-width: 640px) {
        @keyframes snagSlideUp {
          from { transform: translate(-50%, 100%); }
          to { transform: translate(-50%, 0); }
        }
      }
      .snag-drawer-modal {
        position: fixed;
        top: 0;
        right: 0;
        bottom: 0;
        width: 100%;
        max-width: 480px;
        background: #0f172a;
        color: #f8fafc;
        border-left: 1px solid #334155;
        box-shadow: -10px 0 30px rgba(0,0,0,0.6);
        z-index: 2150;
        display: flex;
        flex-direction: column;
        box-sizing: border-box;
        overflow-x: hidden;
      }
      @media (max-width: 640px) {
        .snag-drawer-modal {
          max-width: 100vw;
          border-left: none;
        }
      }
      .snag-card {
        background: #1e293b;
        border: 1px solid #334155;
        border-radius: 8px;
        padding: 12px;
        margin-bottom: 8px;
        box-sizing: border-box;
        cursor: pointer;
        transition: border-color 0.15s, background 0.15s;
      }
      .snag-card:hover {
        border-color: #38bdf8;
        background: #243247;
      }
      .snag-badge {
        display: inline-block;
        padding: 3px 8px;
        border-radius: 9999px;
        font-size: 11px;
        font-weight: 600;
        text-transform: capitalize;
      }
      .snag-badge-open { background: #fee2e2; color: #991b1b; }
      .snag-badge-in-progress { background: #fef3c7; color: #92400e; }
      .snag-badge-closed { background: #d1fae5; color: #065f46; }
      .snag-badge-critical { background: #7f1d1d; color: #fecaca; }
      .snag-badge-high { background: #c2410c; color: #ffedd5; }
      .snag-badge-normal { background: #334155; color: #f1f5f9; }
      .snag-badge-low { background: #1e293b; color: #94a3b8; }
      .snag-thumb {
        width: 60px;
        height: 60px;
        object-fit: cover;
        border-radius: 6px;
        border: 1px solid #475569;
        cursor: zoom-in;
      }
    `;
    document.head.appendChild(style);
  }

  private injectMenuButtons() {
    // 1. In toolbar header (next to Project menu / Sales button)
    if (!document.getElementById("toggle-snag-toolbar-btn")) {
      const headerLeft = document.querySelector(".header-left");
      const projectMenu = document.querySelector('.menu[data-menu="project"]');
      const btn = document.createElement("button");
      btn.id = "toggle-snag-toolbar-btn";
      btn.type = "button";
      btn.className = "app-btn snag-btn-tap";
      btn.title = "Site snagging: photo pinned to 3D model";
      btn.style.background = "#e11d48";
      btn.style.borderColor = "#be123c";
      btn.style.color = "#ffffff";
      btn.style.fontWeight = "600";
      btn.innerHTML = `<span style="font-size:16px;margin-inline-end:4px;">📍</span> <span data-i18n="viewer.snagBtn">${t("viewer.snagBtn")}</span>`;
      btn.addEventListener("click", () => this.openFormSheet());

      if (projectMenu && projectMenu.nextSibling) {
        projectMenu.parentNode?.insertBefore(btn, projectMenu.nextSibling);
      } else if (headerLeft) {
        headerLeft.appendChild(btn);
      }
    }

    // 2. In #menu-project-panel
    if (!document.getElementById("toggle-snags-menu-btn")) {
      const menuPanel = document.getElementById("menu-project-panel");
      if (menuPanel) {
        const itemBtn = document.createElement("button");
        itemBtn.id = "toggle-snags-menu-btn";
        itemBtn.type = "button";
        itemBtn.className = "app-btn menu-item snag-btn-tap";
        itemBtn.setAttribute("role", "menuitem");
        itemBtn.title = "Site Snags & Issues";
        itemBtn.innerHTML = `📍 Snags`;
        itemBtn.addEventListener("click", () => {
          menuPanel.classList.remove("open");
          this.openSnagsList();
        });
        menuPanel.appendChild(itemBtn);
      }
    }
  }

  private setupViewerHooks() {
    if (!this.viewer) return;
    const origSel = this.viewer.onElementSelected;
    this.viewer.onElementSelected = (modelId: number, globalId: string) => {
      this.selectedElement = { modelId, globalId };
      this.updateFormElementTag();
      origSel?.call(this.viewer, modelId, globalId);
    };

    const origClear = this.viewer.onSelectionCleared;
    this.viewer.onSelectionCleared = () => {
      this.selectedElement = null;
      this.updateFormElementTag();
      origClear?.call(this.viewer);
    };
  }

  private updateFormElementTag() {
    const tag = document.getElementById("snag-linked-element-tag");
    if (!tag) return;
    if (this.selectedElement) {
      tag.innerHTML = `Linked 3D Element: <strong style="color:#38bdf8;">${escapeHtml(this.selectedElement.globalId)}</strong>`;
      tag.style.background = "#0c4a6e";
    } else {
      tag.innerHTML = `No 3D element linked (tap an element in 3D to link)`;
      tag.style.background = "#1e293b";
    }
  }

  // ==========================================
  // Form Bottom Sheet (New Snag)
  // ==========================================
  private buildFormSheet() {
    const sheet = document.createElement("div");
    sheet.id = "snag-form-sheet";
    sheet.className = "snag-bottom-sheet";
    sheet.style.display = "none";
    sheet.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #334155;padding-bottom:10px;margin-bottom:12px;">
        <div style="display:flex;align-items:center;gap:8px;">
          <span style="font-size:18px;">📍</span>
          <span style="font-size:16px;font-weight:700;color:#fff;">New Site Snag</span>
        </div>
        <button id="snag-close-sheet-btn" class="app-btn snag-btn-tap" style="background:transparent;border:none;color:#94a3b8;font-size:20px;padding:4px 8px;">✕</button>
      </div>

      <div style="display:flex;flex-direction:column;gap:12px;">
        <div>
          <label style="display:block;font-size:12px;font-weight:600;color:#cbd5e1;margin-bottom:4px;">Title *</label>
          <input id="snag-title-input" class="app-text-input snag-input-tap" placeholder="e.g. Broken conduit / missing sealant" style="width:100%;" required />
        </div>

        <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
          <div>
            <label style="display:block;font-size:12px;font-weight:600;color:#cbd5e1;margin-bottom:4px;">Priority</label>
            <select id="snag-priority-select" class="app-select snag-input-tap" style="width:100%;">
              <option value="low">Low</option>
              <option value="normal" selected>Normal</option>
              <option value="high">High</option>
              <option value="critical">Critical</option>
            </select>
          </div>
          <div>
            <label style="display:block;font-size:12px;font-weight:600;color:#cbd5e1;margin-bottom:4px;">Due Date</label>
            <input id="snag-due-date-input" type="date" class="app-text-input snag-input-tap" style="width:100%;" />
          </div>
        </div>

        <div>
          <label style="display:block;font-size:12px;font-weight:600;color:#cbd5e1;margin-bottom:4px;">Assignee</label>
          <input id="snag-assignee-input" class="app-text-input snag-input-tap" placeholder="e.g. contractor@firm.ae" style="width:100%;" />
        </div>

        <div>
          <label style="display:block;font-size:12px;font-weight:600;color:#cbd5e1;margin-bottom:4px;">Description</label>
          <textarea id="snag-desc-input" class="app-text-input" rows="2" placeholder="Inspection notes or remedy details..." style="width:100%;box-sizing:border-box;font-size:13px;padding:8px;"></textarea>
        </div>

        <!-- Photo capture -->
        <div>
          <label style="display:block;font-size:12px;font-weight:600;color:#cbd5e1;margin-bottom:4px;">Site Photo</label>
          <input id="snag-photo-file-input" type="file" accept="image/*" capture="environment" style="display:none;" />
          <button id="snag-add-photo-btn" type="button" class="app-btn snag-btn-tap" style="width:100%;background:#334155;border-color:#475569;color:#fff;font-weight:600;gap:8px;">
            📷 Take or Choose Photo
          </button>
          <div id="snag-photo-preview-wrap" style="display:none;margin-top:8px;position:relative;background:#000;border-radius:8px;padding:4px;border:1px solid #475569;">
            <img id="snag-photo-preview-img" style="max-height:120px;max-width:100%;border-radius:4px;display:block;margin:0 auto;" />
            <button id="snag-photo-clear-btn" type="button" class="app-btn snag-btn-tap" style="position:absolute;top:6px;right:6px;background:rgba(225,29,72,0.9);color:#fff;border:none;border-radius:4px;padding:4px 8px;">✕ Remove</button>
          </div>
        </div>

        <!-- Linked 3D Element Indicator -->
        <div id="snag-linked-element-tag" style="font-size:12px;color:#94a3b8;padding:8px 10px;background:#1e293b;border-radius:6px;border:1px solid #334155;">
          No 3D element linked (tap an element in 3D to link)
        </div>

        <!-- Buttons -->
        <div style="display:flex;gap:10px;margin-top:6px;">
          <button id="snag-submit-btn" class="app-btn app-btn-primary snag-btn-tap" style="flex:1;background:#e11d48;border-color:#be123c;font-weight:700;">Save Snag</button>
          <button id="snag-cancel-btn" class="app-btn snag-btn-tap" style="background:#334155;border-color:#475569;">Cancel</button>
        </div>
      </div>
    `;

    document.body.appendChild(sheet);
    this.formSheet = sheet;

    // Event wiring
    sheet.querySelector("#snag-close-sheet-btn")?.addEventListener("click", () => this.closeFormSheet());
    sheet.querySelector("#snag-cancel-btn")?.addEventListener("click", () => this.closeFormSheet());

    const photoInput = sheet.querySelector("#snag-photo-file-input") as HTMLInputElement;
    const addPhotoBtn = sheet.querySelector("#snag-add-photo-btn") as HTMLButtonElement;
    const previewWrap = sheet.querySelector("#snag-photo-preview-wrap") as HTMLElement;
    const previewImg = sheet.querySelector("#snag-photo-preview-img") as HTMLImageElement;
    const clearPhotoBtn = sheet.querySelector("#snag-photo-clear-btn") as HTMLButtonElement;

    addPhotoBtn?.addEventListener("click", () => photoInput.click());

    photoInput?.addEventListener("change", () => {
      const file = photoInput.files?.[0];
      if (file) {
        this.currentPhotoFile = file;
        const reader = new FileReader();
        reader.onload = (e) => {
          previewImg.src = e.target?.result as string;
          previewWrap.style.display = "block";
          addPhotoBtn.style.display = "none";
        };
        reader.readAsDataURL(file);
      }
    });

    clearPhotoBtn?.addEventListener("click", () => {
      this.currentPhotoFile = null;
      photoInput.value = "";
      previewWrap.style.display = "none";
      addPhotoBtn.style.display = "flex";
    });

    sheet.querySelector("#snag-submit-btn")?.addEventListener("click", () => this.submitNewSnag());
  }

  public openFormSheet() {
    if (!this.canEdit()) {
      this.showStatusPill("Editor permissions required to create site snags", 3000);
      return;
    }

    // Capture current viewpoint and selection
    this.capturedViewpoint = this.viewer?.getCurrentViewpointData?.() ?? null;
    const sel = (this.viewer as any)?.selectedItem;
    if (sel && sel.globalId) {
      this.selectedElement = { modelId: sel.modelId, globalId: sel.globalId };
    }
    this.updateFormElementTag();

    // Reset inputs
    (document.getElementById("snag-title-input") as HTMLInputElement).value = "";
    (document.getElementById("snag-desc-input") as HTMLTextAreaElement).value = "";
    (document.getElementById("snag-assignee-input") as HTMLInputElement).value = "";
    (document.getElementById("snag-due-date-input") as HTMLInputElement).value = "";
    this.currentPhotoFile = null;
    const photoInput = document.getElementById("snag-photo-file-input") as HTMLInputElement;
    if (photoInput) photoInput.value = "";
    const previewWrap = document.getElementById("snag-photo-preview-wrap") as HTMLElement;
    if (previewWrap) previewWrap.style.display = "none";
    const addPhotoBtn = document.getElementById("snag-add-photo-btn") as HTMLElement;
    if (addPhotoBtn) addPhotoBtn.style.display = "flex";

    this.formSheet.style.display = "block";
  }

  public closeFormSheet() {
    this.formSheet.style.display = "none";
  }

  private async submitNewSnag() {
    const projId = this.getProjectId();
    if (!projId) {
      alert("No project selected.");
      return;
    }

    const titleInput = document.getElementById("snag-title-input") as HTMLInputElement;
    const title = titleInput.value.trim();
    if (!title) {
      alert("Please provide a snag title.");
      return;
    }

    const priority = (document.getElementById("snag-priority-select") as HTMLSelectElement).value;
    const assignee = (document.getElementById("snag-assignee-input") as HTMLInputElement).value.trim() || null;
    const dueDate = (document.getElementById("snag-due-date-input") as HTMLInputElement).value || null;
    const description = (document.getElementById("snag-desc-input") as HTMLTextAreaElement).value.trim() || null;

    const linkedElements = this.selectedElement
      ? [{ model_id: this.selectedElement.modelId, global_id: this.selectedElement.globalId }]
      : undefined;

    const submitBtn = document.getElementById("snag-submit-btn") as HTMLButtonElement;
    submitBtn.textContent = "Saving...";
    submitBtn.disabled = true;

    try {
      // 1. Create issue
      const issuePayload: any = {
        title,
        description,
        topic_type: "Snag",
        priority,
        assigned_to: assignee,
        due_date: dueDate ? `${dueDate}T12:00:00` : null,
        viewpoint_data: this.capturedViewpoint || undefined,
        linked_elements: linkedElements,
      };

      const res = await fetch(`/api/projects/${projId}/issues`, {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(issuePayload),
      });

      if (!res.ok) {
        throw new Error(await res.text());
      }
      const createdIssue = await res.json();

      // 2. Upload photo if selected
      let photoProblem = "";
      if (this.currentPhotoFile) {
        const fd = new FormData();
        fd.append("file", this.currentPhotoFile);
        const upRes = await fetch(`/api/projects/${projId}/issues/${createdIssue.id}/photos`, {
          method: "POST",
          headers: getAuthHeaders(),
          body: fd,
        });
        if (!upRes.ok) {
          photoProblem = await apiErrorMessage(upRes, "the photo could not be saved");
        }
      }

      this.showStatusPill(photoProblem ? `Snag saved without its photo: ${photoProblem}` : "📍 Snag created successfully", photoProblem ? 9000 : 3000);
      this.closeFormSheet();
      await this.refreshPins();
    } catch (err: any) {
      alert(`Failed to save snag: ${err.message || err}`);
    } finally {
      submitBtn.textContent = "Save Snag";
      submitBtn.disabled = false;
    }
  }

  // ==========================================
  // Snags List Drawer / Modal
  // ==========================================
  private buildListModal() {
    const drawer = document.createElement("div");
    drawer.id = "snags-modal";
    drawer.className = "snag-drawer-modal";
    drawer.style.display = "none";
    drawer.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;padding:14px 16px;background:#090d16;border-bottom:1px solid #334155;">
        <div style="display:flex;align-items:center;gap:8px;">
          <span style="font-size:20px;">📍</span>
          <span style="font-size:16px;font-weight:700;color:#fff;">Site Snags</span>
          <span id="snags-total-count" style="font-size:12px;background:#334155;color:#94a3b8;padding:2px 8px;border-radius:9999px;">0</span>
        </div>
        <button id="snags-close-drawer-btn" class="app-btn snag-btn-tap" style="background:transparent;border:none;color:#94a3b8;font-size:20px;padding:4px 8px;">✕</button>
      </div>

      <!-- Filters & Excel export -->
      <div style="padding:12px 16px;background:#1e293b;border-bottom:1px solid #334155;display:flex;flex-direction:column;gap:10px;">
        <div style="display:flex;gap:8px;align-items:center;">
          <input id="snag-filter-text" class="app-text-input snag-input-tap" placeholder="Search by title / assignee..." style="flex:1;" />
          <a id="snag-excel-export-link" class="app-btn snag-btn-tap" style="background:#059669;border-color:#047857;color:#fff;text-decoration:none;font-weight:600;padding:0 12px;" href="#" download>
            📊 Excel
          </a>
        </div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <select id="snag-filter-status-select" class="app-select snag-input-tap" style="min-width:110px;">
            <option value="">All Statuses</option>
            <option value="open">Open</option>
            <option value="in_progress">In Progress</option>
            <option value="closed">Closed</option>
          </select>

          <label style="display:inline-flex;align-items:center;gap:6px;font-size:13px;color:#cbd5e1;cursor:pointer;min-height:44px;">
            <input type="checkbox" id="snag-filter-overdue-checkbox" style="width:18px;height:18px;" />
            Overdue only
          </label>
        </div>
      </div>

      <!-- Items List -->
      <div id="snags-list-container" style="flex:1;overflow-y:auto;overflow-x:hidden;padding:12px 16px;box-sizing:border-box;">
        <div style="text-align:center;color:#64748b;margin-top:40px;">Loading snags...</div>
      </div>
    `;

    document.body.appendChild(drawer);
    this.listModal = drawer;

    drawer.querySelector("#snags-close-drawer-btn")?.addEventListener("click", () => this.closeSnagsList());

    const filterText = drawer.querySelector("#snag-filter-text") as HTMLInputElement;
    const filterStatus = drawer.querySelector("#snag-filter-status-select") as HTMLSelectElement;
    const filterOverdue = drawer.querySelector("#snag-filter-overdue-checkbox") as HTMLInputElement;

    filterText?.addEventListener("input", () => this.renderSnagsList());
    filterStatus?.addEventListener("change", () => this.renderSnagsList());
    filterOverdue?.addEventListener("change", () => this.renderSnagsList());
  }

  public async openSnagsList() {
    this.listModal.style.display = "flex";
    const projId = this.getProjectId();
    if (projId) {
      const excelLink = document.getElementById("snag-excel-export-link") as HTMLAnchorElement;
      if (excelLink) {
        excelLink.href = `/api/projects/${projId}/snags.xlsx`;
      }
    }
    await this.fetchSnags();
    await this.refreshPins();
  }

  public closeSnagsList() {
    this.listModal.style.display = "none";
    if (this.pinsGroup) {
      this.pinsGroup.visible = false;
    }
  }

  private async fetchSnags() {
    const projId = this.getProjectId();
    if (!projId) return;

    try {
      const res = await fetch(`/api/projects/${projId}/issues`, { headers: getAuthHeaders() });
      if (!res.ok) throw new Error(await res.text());
      const issues: SnagIssue[] = await res.json();
      // Filter for topic_type Snag
      this.activeSnags = issues.filter((i) => (i.topic_type || "").toLowerCase() === "snag");

      // Fetch photos for each snag in parallel
      await Promise.all(
        this.activeSnags.map(async (s) => {
          try {
            const pRes = await fetch(`/api/projects/${projId}/issues/${s.id}/photos`, { headers: getAuthHeaders() });
            if (pRes.ok) {
              s.photos = await pRes.json();
            }
          } catch (e) {
            s.photos = [];
          }
        })
      );

      const countBadge = document.getElementById("snags-total-count");
      if (countBadge) countBadge.textContent = String(this.activeSnags.length);

      this.renderSnagsList();
    } catch (err: any) {
      console.error("[Snagging] Failed to fetch snags:", err);
      const listContainer = document.getElementById("snags-list-container");
      if (listContainer) {
        listContainer.innerHTML = `<div style="color:#ef4444;text-align:center;margin-top:30px;">Failed to load snags: ${escapeHtml(err.message || err)}</div>`;
      }
    }
  }

  private renderSnagsList() {
    const listContainer = document.getElementById("snags-list-container");
    if (!listContainer) return;

    const filterText = (document.getElementById("snag-filter-text") as HTMLInputElement)?.value.toLowerCase().trim() || "";
    const filterStatus = (document.getElementById("snag-filter-status-select") as HTMLSelectElement)?.value || "";
    const filterOverdue = (document.getElementById("snag-filter-overdue-checkbox") as HTMLInputElement)?.checked || false;

    const todayStr = new Date().toISOString().split("T")[0];

    const filtered = this.activeSnags.filter((s) => {
      if (filterStatus && s.status !== filterStatus) return false;
      if (filterText) {
        const matchTitle = (s.title || "").toLowerCase().includes(filterText);
        const matchAssignee = (s.assigned_to || "").toLowerCase().includes(filterText);
        if (!matchTitle && !matchAssignee) return false;
      }
      if (filterOverdue) {
        if (s.status === "closed" || !s.due_date) return false;
        const dueStr = s.due_date.split("T")[0];
        if (dueStr >= todayStr) return false;
      }
      return true;
    });

    if (filtered.length === 0) {
      listContainer.innerHTML = `<div style="text-align:center;color:#64748b;margin-top:40px;">No snags match current filters.</div>`;
      return;
    }

    const canEdit = this.canEdit();

    listContainer.innerHTML = filtered
      .map((s) => {
        const isOverdue = s.due_date && s.status !== "closed" && s.due_date.split("T")[0] < todayStr;
        const dueLabel = s.due_date ? s.due_date.split("T")[0] : "No due date";
        const photosHtml =
          s.photos && s.photos.length > 0
            ? `<div style="display:flex;gap:6px;margin-top:8px;overflow-x:auto;">
                ${s.photos
                  .map(
                    (p) =>
                      `<img src="${escapeHtml(p.thumb_url)}" class="snag-thumb" title="Click to view full photo" data-full-url="${escapeHtml(p.url)}" />`
                  )
                  .join("")}
               </div>`
            : "";

        const statusClass = `snag-badge-${(s.status || "open").replace("_", "-")}`;
        const prioClass = `snag-badge-${s.priority || "normal"}`;

        const toggleBtn = canEdit
          ? s.status === "closed"
            ? `<button class="app-btn app-btn-sm snag-btn-tap snag-action-reopen" data-id="${s.id}" style="background:#0284c7;border-color:#0369a1;color:#fff;padding:4px 10px;">Reopen</button>`
            : `<button class="app-btn app-btn-sm snag-btn-tap snag-action-close" data-id="${s.id}" style="background:#059669;border-color:#047857;color:#fff;padding:4px 10px;">Close</button>`
          : "";

        return `
          <div class="snag-card" data-id="${s.id}">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
              <div style="font-weight:700;font-size:14px;color:#f8fafc;">${escapeHtml(s.title)}</div>
              <div style="display:flex;gap:4px;">
                <span class="snag-badge ${prioClass}">${escapeHtml(s.priority)}</span>
                <span class="snag-badge ${statusClass}">${escapeHtml(s.status)}</span>
              </div>
            </div>

            <div style="display:flex;flex-wrap:wrap;gap:12px;font-size:12px;color:#94a3b8;margin-top:6px;">
              ${s.assigned_to ? `<span>👤 ${escapeHtml(s.assigned_to)}</span>` : ""}
              <span style="${isOverdue ? "color:#f87171;font-weight:700;" : ""}">📅 ${escapeHtml(dueLabel)} ${isOverdue ? "(OVERDUE)" : ""}</span>
              ${s.creation_author ? `<span>By: ${escapeHtml(personName(s.creation_author))}</span>` : ""}
            </div>

            ${s.description ? `<div style="font-size:12px;color:#cbd5e1;margin-top:6px;">${escapeHtml(s.description)}</div>` : ""}

            ${photosHtml}

            <div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;padding-top:8px;border-top:1px solid #334155;">
              <span style="font-size:11px;color:#38bdf8;">🎯 Tap card to fly to 3D spot</span>
              ${toggleBtn}
            </div>
          </div>
        `;
      })
      .join("");

    // Wire clicks on cards (fly to spot)
    listContainer.querySelectorAll(".snag-card").forEach((card) => {
      card.addEventListener("click", (e) => {
        const target = e.target as HTMLElement;
        if (target.classList.contains("snag-thumb") || target.classList.contains("snag-action-close") || target.classList.contains("snag-action-reopen")) {
          return;
        }
        const id = Number(card.getAttribute("data-id"));
        this.flyToSnag(id);
      });
    });

    // Wire thumbnail clicks for lightbox
    listContainer.querySelectorAll(".snag-thumb").forEach((img) => {
      img.addEventListener("click", (e) => {
        e.stopPropagation();
        const fullUrl = img.getAttribute("data-full-url");
        if (fullUrl) {
          this.openLightbox(fullUrl);
        }
      });
    });

    // Wire close/reopen buttons
    listContainer.querySelectorAll(".snag-action-close").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const id = Number(btn.getAttribute("data-id"));
        await this.updateSnagStatus(id, "closed");
      });
    });

    listContainer.querySelectorAll(".snag-action-reopen").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const id = Number(btn.getAttribute("data-id"));
        await this.updateSnagStatus(id, "open");
      });
    });
  }

  private async flyToSnag(snagId: number) {
    const snag = this.activeSnags.find((s) => s.id === snagId);
    if (!snag || !this.viewer) return;

    // 1. Apply viewpoint
    if (snag.viewpoint_data) {
      try {
        let vp = snag.viewpoint_data;
        if (typeof vp === "string") vp = JSON.parse(vp);
        await this.viewer.applyViewpointData?.(vp);
      } catch (err) {
        console.warn("[Snagging] Could not apply viewpoint:", err);
      }
    }

    // 2. Highlight and fly to linked element if present
    if (snag.linked_elements) {
      try {
        let els = snag.linked_elements;
        if (typeof els === "string") els = JSON.parse(els);
        if (Array.isArray(els) && els.length > 0) {
          const first = els[0];
          const mId = first.model_id || this.viewer.loadedModels.keys().next().value || 1;
          await this.viewer.flyToElement?.(mId, first.global_id);
          await this.viewer.selectElement?.(mId, first.global_id);
        }
      } catch (err) {
        console.warn("[Snagging] Could not fly to element:", err);
      }
    }

    this.showStatusPill(`Focused snag: ${snag.title}`, 2500);
  }

  private async updateSnagStatus(snagId: number, newStatus: string) {
    try {
      const res = await fetch(`/api/issues/${snagId}`, {
        method: "PATCH",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ status: newStatus }),
      });
      if (!res.ok) throw new Error(await res.text());

      const snag = this.activeSnags.find((s) => s.id === snagId);
      if (snag) snag.status = newStatus;

      this.showStatusPill(`Snag marked ${newStatus}`, 2500);
      this.renderSnagsList();
      await this.refreshPins();
    } catch (err: any) {
      alert(`Failed to update snag: ${err.message || err}`);
    }
  }

  // ==========================================
  // Lightbox Modal for Photo Full View
  // ==========================================
  private buildLightbox() {
    const modal = document.createElement("div");
    modal.id = "snag-lightbox-modal";
    modal.className = "modal-backdrop";
    modal.style.display = "none";
    modal.style.zIndex = "2500";
    modal.innerHTML = `
      <div style="position:relative;max-width:90vw;max-height:90vh;display:flex;flex-direction:column;align-items:center;justify-content:center;">
        <button id="snag-close-lightbox-btn" class="app-btn snag-btn-tap" style="position:absolute;top:-48px;right:0;background:rgba(0,0,0,0.7);color:#fff;font-size:24px;border:none;">✕</button>
        <img id="snag-lightbox-img" style="max-width:90vw;max-height:85vh;object-fit:contain;border-radius:8px;box-shadow:0 10px 40px rgba(0,0,0,0.8);border:1px solid #475569;" />
      </div>
    `;
    document.body.appendChild(modal);
    this.lightboxModal = modal;

    modal.querySelector("#snag-close-lightbox-btn")?.addEventListener("click", () => this.closeLightbox());
    modal.addEventListener("click", (e) => {
      if (e.target === modal) this.closeLightbox();
    });
  }

  private openLightbox(fullUrl: string) {
    const img = document.getElementById("snag-lightbox-img") as HTMLImageElement;
    if (img) img.src = fullUrl;
    this.lightboxModal.style.display = "flex";
  }

  private closeLightbox() {
    this.lightboxModal.style.display = "none";
    const img = document.getElementById("snag-lightbox-img") as HTMLImageElement;
    if (img) img.src = "";
  }

  // ==========================================
  // 3D Pins in Scene
  // ==========================================
  public async refreshPins() {
    if (!this.viewer?.world?.scene?.three) return;
    const scene = this.viewer.world.scene.three;

    if (!this.pinsGroup) {
      this.pinsGroup = new THREE.Group();
      this.pinsGroup.name = "snag_pins_group";
      scene.add(this.pinsGroup);
    }

    // Clear old pin meshes
    while (this.pinsGroup.children.length > 0) {
      const obj = this.pinsGroup.children[0];
      this.pinsGroup.remove(obj);
      if ((obj as any).geometry) (obj as any).geometry.dispose();
      if ((obj as any).material) (obj as any).material.dispose();
    }

    const pinGeo = new THREE.SphereGeometry(0.7, 16, 16);
    const openMat = new THREE.MeshStandardMaterial({
      color: 0xef4444,
      emissive: 0xef4444,
      emissiveIntensity: 0.5,
      roughness: 0.3,
    });
    const closedMat = new THREE.MeshStandardMaterial({
      color: 0x10b981,
      emissive: 0x10b981,
      emissiveIntensity: 0.4,
      roughness: 0.3,
    });

    for (const snag of this.activeSnags) {
      let pos: { x: number; y: number; z: number } | null = null;
      if (snag.viewpoint_data) {
        try {
          const vp = typeof snag.viewpoint_data === "string" ? JSON.parse(snag.viewpoint_data) : snag.viewpoint_data;
          if (vp) {
            pos = vp.camera_target || vp.target || vp.camera_position || vp.position || null;
          }
        } catch (e) {}
      }
      if (!pos) {
        pos = { x: 0, y: 1.5, z: 0 };
      }

      if (pos) {
        const mat = snag.status === "closed" ? closedMat : openMat;
        const mesh = new THREE.Mesh(pinGeo, mat);
        mesh.position.set(pos.x, pos.y, pos.z);
        mesh.userData = { issueId: snag.id };
        this.pinsGroup.add(mesh);
      }
    }

    this.pinsGroup.visible = true;
  }
}

export function setupSnagging(
  getViewer: () => any,
  getProjectId: () => number | null,
  getRole: () => string | null,
  isAuthEnabled: () => boolean,
  showStatusPill: (msg: string, duration?: number) => void
): SnaggingController {
  return new SnaggingController(getViewer(), getProjectId, getRole, isAuthEnabled, showStatusPill);
}

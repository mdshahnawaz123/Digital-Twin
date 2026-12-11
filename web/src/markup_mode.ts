/**
 * T-034: Design Review Markup Mode over the 3D viewer.
 * - Tools: pen, arrow, rectangle, revision cloud, text, colour swatches; undo / redo / clear.
 * - Freezes 3D camera controls while drawing.
 * - Hides price/cost overlays before capturing the burnt-in PNG snapshot (no price leaks for restricted roles).
 * - Saves camera viewpoint, burnt-in PNG snapshot, vector markup JSON, selected element GlobalIds, and optional
 *   design option (ConceptVersion) link as a new issue or a comment on an existing issue.
 * - Opens any saved markup by restoring camera viewpoint and redrawing the vector markup on top of the 3D scene.
 */
import {
  MARKUP_COLORS,
  MarkupStore,
  isValidMarkupDocument,
  normalizePoint,
  renderMarkupToCanvas,
  type MarkupDocument,
  type MarkupShape,
  type MarkupTool,
  type NormalizedPoint,
} from "./markup_model";
import {
  addIssueComment,
  createIssue,
  getAuthHeaders,
  getProjectIssues,
  type IssueResponse,
  type LinkedElementItem,
  type ViewpointCreate,
} from "./api";

export interface MarkupHost {
  getProjectId: () => number | null;
  canEdit: () => boolean;
  canSeePrices: () => boolean;
  getViewerContainer: () => HTMLElement | null;
  setCameraFrozen: (frozen: boolean) => void;
  getCurrentViewpoint: () => ViewpointCreate | null;
  applyViewpoint: (vp: any) => Promise<void>;
  captureWebGLPng: () => string | null;
  getSelectedElements: () => LinkedElementItem[];
  onSaved?: (issueId: number) => void;
  toast?: (msg: string) => void;
}

const PRICE_OVERLAY_SELECTORS = [
  "#cost-panel",
  "#boq-panel",
  "#sales-panel",
  ".cost-overlay",
  "[data-price-overlay]",
];

function loadImage(src: string): Promise<HTMLImageElement | null> {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = src;
  });
}

export class ReviewMarkupController {
  private host: MarkupHost;
  private store = new MarkupStore();
  private mode: "idle" | "draw" | "view" = "idle";
  private tool: MarkupTool = "arrow";
  private color: string = MARKUP_COLORS[0];
  private strokeWidth = 3;

  private canvas: HTMLCanvasElement | null = null;
  private toolbar: HTMLElement | null = null;
  private viewBanner: HTMLElement | null = null;

  private drawing = false;
  private draftPoints: NormalizedPoint[] = [];

  constructor(host: MarkupHost) {
    this.host = host;
    this.installGlobalHook();
  }

  private installGlobalHook(): void {
    (window as any).__mtMarkup = {
      start: (defaultConceptVersionId?: number | null) => this.enterDrawMode(defaultConceptVersionId),
      exit: () => this.exit(),
      isActive: () => this.mode !== "idle",
      getMode: () => this.mode,
      setTool: (t: MarkupTool) => this.setTool(t),
      setColor: (c: string) => this.setColor(c),
      addShape: (s: Omit<MarkupShape, "id">) => {
        this.store.addShape(s);
        this.redraw();
      },
      undo: () => {
        const ok = this.store.undo();
        this.redraw();
        this.syncToolbarState();
        return ok;
      },
      redo: () => {
        const ok = this.store.redo();
        this.redraw();
        this.syncToolbarState();
        return ok;
      },
      getDocument: () => this.store.toJSON(),
      saveAsNewIssue: (title: string, opts?: { description?: string; conceptVersionId?: number | null }) =>
        this.saveMarkup({ title, description: opts?.description, conceptVersionId: opts?.conceptVersionId ?? null }),
      saveAsComment: (issueId: number, comment: string) =>
        this.saveMarkup({ targetIssueId: issueId, comment }),
      openIssueMarkup: (issue: IssueResponse) => this.openSavedMarkup(issue),
      openCommentMarkup: (title: string, markup: MarkupDocument, viewpoint?: any) =>
        this.openVectorMarkup(title, markup, viewpoint),
    };
  }

  public isActive(): boolean {
    return this.mode !== "idle";
  }

  public setTool(t: MarkupTool): void {
    this.tool = t;
    this.syncToolbarState();
  }

  public setColor(c: string): void {
    this.color = c;
    this.syncToolbarState();
  }

  public async enterDrawMode(defaultConceptVersionId?: number | null): Promise<void> {
    if (!this.host.canEdit()) {
      this.host.toast?.("Viewers cannot create markups.");
      return;
    }
    if (!this.host.getProjectId()) {
      this.host.toast?.("Open a project first.");
      return;
    }
    this.exit();
    this.mode = "draw";
    this.store.load(null);
    this.host.setCameraFrozen(true);
    this.mountCanvas(true);
    await this.mountToolbar(defaultConceptVersionId ?? null);
    this.redraw();
  }

  public async openSavedMarkup(issue: IssueResponse): Promise<void> {
    if (issue.viewpoint_data) {
      await this.host.applyViewpoint(issue.viewpoint_data);
    }
    if (issue.markup_json && isValidMarkupDocument(issue.markup_json)) {
      await this.openVectorMarkup(issue.title, issue.markup_json);
    }
  }

  public async openVectorMarkup(title: string, doc: MarkupDocument, viewpoint?: any): Promise<void> {
    if (viewpoint) {
      await this.host.applyViewpoint(viewpoint);
    }
    this.exit();
    this.mode = "view";
    this.store.load(doc);
    this.mountCanvas(false);
    this.mountViewBanner(title);
    this.redraw();
  }

  public exit(): void {
    this.drawing = false;
    this.draftPoints = [];
    if (this.mode === "draw") {
      this.host.setCameraFrozen(false);
    }
    this.mode = "idle";
    this.canvas?.remove();
    this.canvas = null;
    this.toolbar?.remove();
    this.toolbar = null;
    this.viewBanner?.remove();
    this.viewBanner = null;
    window.removeEventListener("resize", this.onResize);
  }

  private onResize = (): void => {
    this.sizeCanvas();
    this.redraw();
  };

  private sizeCanvas(): void {
    const container = this.host.getViewerContainer();
    if (!this.canvas || !container) return;
    const rect = container.getBoundingClientRect();
    const w = Math.max(1, Math.round(rect.width));
    const h = Math.max(1, Math.round(rect.height));
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
    }
  }

  private mountCanvas(interactive: boolean): void {
    const container = this.host.getViewerContainer();
    if (!container) return;
    const cv = document.createElement("canvas");
    cv.id = "markup-overlay-canvas";
    cv.dataset.mode = interactive ? "draw" : "view";
    cv.style.cssText = [
      "position:absolute",
      "inset:0",
      "width:100%",
      "height:100%",
      "z-index:45",
      interactive ? "pointer-events:auto;cursor:crosshair;touch-action:none" : "pointer-events:none",
    ].join(";");
    container.appendChild(cv);
    this.canvas = cv;
    this.sizeCanvas();
    window.addEventListener("resize", this.onResize);

    if (interactive) {
      cv.addEventListener("pointerdown", (e) => this.onPointerDown(e));
      cv.addEventListener("pointermove", (e) => this.onPointerMove(e));
      cv.addEventListener("pointerup", (e) => this.onPointerUp(e));
      cv.addEventListener("pointercancel", () => {
        this.drawing = false;
        this.draftPoints = [];
        this.redraw();
      });
    }
  }

  private canvasPoint(e: PointerEvent): NormalizedPoint {
    const rect = this.canvas!.getBoundingClientRect();
    return normalizePoint(e.clientX - rect.left, e.clientY - rect.top, rect.width, rect.height);
  }

  private onPointerDown(e: PointerEvent): void {
    if (this.mode !== "draw" || !this.canvas) return;
    e.preventDefault();
    const pt = this.canvasPoint(e);
    if (this.tool === "text") {
      const txt = window.prompt("Markup callout text:");
      if (txt && txt.trim()) {
        this.store.addShape({
          tool: "text",
          color: this.color,
          strokeWidth: this.strokeWidth,
          points: [pt],
          text: txt.trim(),
        });
        this.redraw();
        this.syncToolbarState();
      }
      return;
    }
    this.drawing = true;
    this.draftPoints = [pt, pt];
    this.canvas.setPointerCapture?.(e.pointerId);
    this.redraw();
  }

  private onPointerMove(e: PointerEvent): void {
    if (!this.drawing || this.mode !== "draw" || !this.canvas) return;
    const pt = this.canvasPoint(e);
    if (this.tool === "pen") {
      this.draftPoints.push(pt);
    } else {
      this.draftPoints[1] = pt;
    }
    this.redraw();
  }

  private onPointerUp(e: PointerEvent): void {
    if (!this.drawing || this.mode !== "draw" || !this.canvas) return;
    const pt = this.canvasPoint(e);
    if (this.tool === "pen") {
      this.draftPoints.push(pt);
    } else {
      this.draftPoints[1] = pt;
    }
    this.drawing = false;
    const pts = this.draftPoints;
    this.draftPoints = [];

    if (pts.length >= 2) {
      const [a, b] = [pts[0], pts[pts.length - 1]];
      const dist = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (dist > 0.004 || this.tool === "pen") {
        this.store.addShape({
          tool: this.tool,
          color: this.color,
          strokeWidth: this.strokeWidth,
          points: this.tool === "pen" ? pts : [a, b],
        });
      }
    }
    this.redraw();
    this.syncToolbarState();
  }

  private redraw(): void {
    if (!this.canvas) return;
    const ctx = this.canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    const preview: MarkupShape | null =
      this.drawing && this.draftPoints.length >= 2
        ? {
            id: "preview",
            tool: this.tool,
            color: this.color,
            strokeWidth: this.strokeWidth,
            points: this.draftPoints,
          }
        : null;
    renderMarkupToCanvas(ctx, this.store.toJSON(), this.canvas.width, this.canvas.height, preview);
  }

  private mountViewBanner(title: string): void {
    const container = this.host.getViewerContainer();
    if (!container) return;
    const bar = document.createElement("div");
    bar.id = "markup-view-banner";
    bar.style.cssText =
      "position:absolute;top:14px;left:50%;transform:translateX(-50%);z-index:55;display:flex;align-items:center;gap:10px;padding:7px 14px;border-radius:10px;background:rgba(15,23,42,0.92);border:1px solid #38bdf8;color:#f8fafc;font-size:12px;box-shadow:0 8px 24px rgba(0,0,0,0.45);";
    bar.innerHTML = `<span style="font-weight:700;color:#7dd3fc;">✏️ Markup:</span>
      <span id="markup-view-title"></span>
      <button type="button" id="markup-view-close" class="app-btn app-btn-sm" style="padding:3px 9px;">Dismiss</button>`;
    bar.querySelector("#markup-view-title")!.textContent = title;
    bar.querySelector("#markup-view-close")!.addEventListener("click", () => this.exit());
    container.appendChild(bar);
    this.viewBanner = bar;
  }

  private async mountToolbar(defaultConceptVersionId: number | null = null): Promise<void> {
    const container = this.host.getViewerContainer();
    if (!container) return;
    const pid = this.host.getProjectId();

    let concepts: Array<{ id: number; version_no: number; option_name: string }> = [];
    let issues: IssueResponse[] = [];
    if (pid) {
      try {
        const [cr, iss] = await Promise.all([
          fetch(`/api/projects/${pid}/concepts`, { headers: getAuthHeaders() }).then((r) => (r.ok ? r.json() : [])),
          getProjectIssues(pid).catch(() => []),
        ]);
        concepts = Array.isArray(cr) ? cr : [];
        issues = Array.isArray(iss) ? iss : [];
      } catch {
        /* ignore */
      }
    }

    const bar = document.createElement("div");
    bar.id = "markup-toolbar";
    bar.style.cssText =
      "position:absolute;top:12px;left:50%;transform:translateX(-50%);z-index:60;display:flex;flex-direction:column;gap:8px;padding:10px 14px;border-radius:12px;background:rgba(15,23,42,0.95);border:1px solid #475569;color:#f8fafc;font-size:12px;box-shadow:0 12px 32px rgba(0,0,0,0.5);max-width:calc(100vw - 24px);";

    const tools: Array<[MarkupTool, string]> = [
      ["pen", "Pen"],
      ["arrow", "Arrow"],
      ["rect", "Rect"],
      ["cloud", "Cloud"],
      ["text", "Text"],
    ];

    bar.innerHTML = `
      <div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;">
        <span style="font-weight:700;color:#7dd3fc;margin-right:4px;">✏️ Markup (Camera Frozen)</span>
        ${tools
          .map(
            ([k, lbl]) =>
              `<button type="button" class="app-btn app-btn-sm" data-mk-tool="${k}" style="padding:4px 9px;">${lbl}</button>`
          )
          .join("")}
        <span style="width:1px;height:18px;background:#334155;margin:0 2px;"></span>
        ${MARKUP_COLORS.map(
          (c) =>
            `<button type="button" data-mk-color="${c}" aria-label="Color ${c}" style="width:18px;height:18px;border-radius:50%;background:${c};border:2px solid #334155;cursor:pointer;padding:0;"></button>`
        ).join("")}
        <span style="width:1px;height:18px;background:#334155;margin:0 2px;"></span>
        <button type="button" id="markup-undo-btn" class="app-btn app-btn-sm" style="padding:4px 8px;">Undo</button>
        <button type="button" id="markup-redo-btn" class="app-btn app-btn-sm" style="padding:4px 8px;">Redo</button>
        <button type="button" id="markup-clear-btn" class="app-btn app-btn-sm" style="padding:4px 8px;">Clear</button>
        <button type="button" id="markup-exit-btn" class="app-btn app-btn-sm" style="padding:4px 9px;margin-left:auto;">Exit</button>
      </div>
      <div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;">
        <input id="markup-title-input" type="text" placeholder="Markup title / review note..." style="flex:1;min-width:170px;background:#0f172a;color:#fff;border:1px solid #475569;border-radius:6px;padding:5px 8px;font-size:12px;" />
        <select id="markup-target-select" style="background:#0f172a;color:#fff;border:1px solid #475569;border-radius:6px;padding:5px 8px;font-size:11.5px;">
          <option value="new">Save as new issue</option>
          ${issues.map((i) => `<option value="${i.id}">Comment on #${i.id}: ${i.title.slice(0, 28).replace(/</g, "&lt;")}</option>`).join("")}
        </select>
        ${
          concepts.length
            ? `<select id="markup-concept-select" style="background:#0f172a;color:#fff;border:1px solid #475569;border-radius:6px;padding:5px 8px;font-size:11.5px;">
                <option value="">Design option (optional)</option>
                ${concepts.map((c) => `<option value="${c.id}" ${defaultConceptVersionId === c.id ? "selected" : ""}>v${c.version_no} · ${String(c.option_name || "").replace(/</g, "&lt;")}</option>`).join("")}
              </select>`
            : ""
        }
        <button type="button" id="markup-save-btn" class="app-btn app-btn-sm app-btn-primary" style="padding:5px 14px;font-weight:700;">Save Markup</button>
      </div>
    `;

    container.appendChild(bar);
    this.toolbar = bar;

    bar.querySelectorAll<HTMLButtonElement>("[data-mk-tool]").forEach((btn) => {
      btn.addEventListener("click", () => this.setTool(btn.dataset.mkTool as MarkupTool));
    });
    bar.querySelectorAll<HTMLButtonElement>("[data-mk-color]").forEach((btn) => {
      btn.addEventListener("click", () => this.setColor(btn.dataset.mkColor!));
    });
    bar.querySelector("#markup-undo-btn")!.addEventListener("click", () => {
      this.store.undo();
      this.redraw();
      this.syncToolbarState();
    });
    bar.querySelector("#markup-redo-btn")!.addEventListener("click", () => {
      this.store.redo();
      this.redraw();
      this.syncToolbarState();
    });
    bar.querySelector("#markup-clear-btn")!.addEventListener("click", () => {
      this.store.clear();
      this.redraw();
      this.syncToolbarState();
    });
    bar.querySelector("#markup-exit-btn")!.addEventListener("click", () => this.exit());
    bar.querySelector("#markup-save-btn")!.addEventListener("click", async () => {
      const titleInput = bar.querySelector("#markup-title-input") as HTMLInputElement;
      const targetSel = bar.querySelector("#markup-target-select") as HTMLSelectElement;
      const conceptSel = bar.querySelector("#markup-concept-select") as HTMLSelectElement | null;
      const saveBtn = bar.querySelector("#markup-save-btn") as HTMLButtonElement;

      const text = titleInput.value.trim() || "Design review markup";
      const targetVal = targetSel.value;
      const conceptId = conceptSel && conceptSel.value ? Number(conceptSel.value) : null;
      saveBtn.disabled = true;
      try {
        if (targetVal === "new") {
          await this.saveMarkup({ title: text, conceptVersionId: conceptId });
        } else {
          await this.saveMarkup({ targetIssueId: Number(targetVal), comment: text });
        }
      } catch (err: any) {
        this.host.toast?.(`Failed to save markup: ${err?.message || err}`);
      } finally {
        saveBtn.disabled = false;
      }
    });

    this.syncToolbarState();
  }

  private syncToolbarState(): void {
    if (!this.toolbar) return;
    this.toolbar.querySelectorAll<HTMLButtonElement>("[data-mk-tool]").forEach((btn) => {
      const on = btn.dataset.mkTool === this.tool;
      btn.style.background = on ? "#2563eb" : "";
      btn.style.borderColor = on ? "#60a5fa" : "";
    });
    this.toolbar.querySelectorAll<HTMLButtonElement>("[data-mk-color]").forEach((btn) => {
      btn.style.borderColor = btn.dataset.mkColor === this.color ? "#38bdf8" : "#334155";
      btn.style.transform = btn.dataset.mkColor === this.color ? "scale(1.18)" : "";
    });
    const undoBtn = this.toolbar.querySelector("#markup-undo-btn") as HTMLButtonElement | null;
    const redoBtn = this.toolbar.querySelector("#markup-redo-btn") as HTMLButtonElement | null;
    if (undoBtn) undoBtn.disabled = !this.store.canUndo;
    if (redoBtn) redoBtn.disabled = !this.store.canRedo;
  }

  /**
   * Capture 3D WebGL frame with cost/price overlays hidden, then burn vector markup onto the PNG.
   */
  private async captureBurntInSnapshot(): Promise<string | undefined> {
    const hiddenEls: Array<[HTMLElement, string]> = [];
    // Hide cost/price overlays while capturing so restricted roles never leak prices into snapshots
    if (!this.host.canSeePrices()) {
      for (const sel of PRICE_OVERLAY_SELECTORS) {
        document.querySelectorAll<HTMLElement>(sel).forEach((el) => {
          if (el.style.display !== "none") {
            hiddenEls.push([el, el.style.display]);
            el.style.display = "none";
          }
        });
      }
    }
    let basePng: string | null = null;
    try {
      basePng = this.host.captureWebGLPng();
    } finally {
      for (const [el, prev] of hiddenEls) el.style.display = prev;
    }

    const w = this.canvas?.width || 1280;
    const h = this.canvas?.height || 720;
    const out = document.createElement("canvas");
    out.width = w;
    out.height = h;
    const ctx = out.getContext("2d");
    if (!ctx) return basePng || undefined;

    if (basePng) {
      const img = await loadImage(basePng);
      if (img) ctx.drawImage(img, 0, 0, w, h);
    }
    renderMarkupToCanvas(ctx, this.store.toJSON(), w, h);
    return out.toDataURL("image/png");
  }

  public async saveMarkup(opts: {
    title?: string;
    description?: string;
    targetIssueId?: number;
    comment?: string;
    conceptVersionId?: number | null;
  }): Promise<IssueResponse | { issue_id: number }> {
    const pid = this.host.getProjectId();
    if (!pid) throw new Error("No active project");
    const doc = this.store.toJSON();
    const vp = this.host.getCurrentViewpoint() || undefined;
    const snapshot = await this.captureBurntInSnapshot();
    const linked = this.host.getSelectedElements();

    if (opts.targetIssueId) {
      await addIssueComment(opts.targetIssueId, opts.comment || opts.title || "Design review markup", {
        markup_json: doc,
        viewpoint_data: vp,
        snapshot_png_base64: snapshot,
      });
      this.exit();
      this.host.onSaved?.(opts.targetIssueId);
      this.host.toast?.("Markup saved as comment on issue.");
      return { issue_id: opts.targetIssueId };
    }

    const created = await createIssue(pid, {
      title: opts.title || "Design review markup",
      description: opts.description || "3D design review markup",
      topic_type: "Remark",
      viewpoint_data: vp,
      linked_elements: linked.length ? linked : undefined,
      snapshot_png_base64: snapshot,
      markup_json: doc,
      concept_version_id: opts.conceptVersionId ?? undefined,
    });
    this.exit();
    this.host.onSaved?.(created.id);
    this.host.toast?.(`Saved markup as Issue #${created.id}.`);
    return created;
  }
}

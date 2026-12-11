/**
 * T-034 Part 6: 2D PDF & Image Sheet Markup Modal.
 * Reuses the exact mt-markup/1.0 vector model (pen, arrow, rect, revision cloud, text, colour, undo/redo)
 * over uploaded Handover Documents (PDF via inline browser viewer, or PNG/JPEG/WebP image with burnt-in PNG export).
 * Saves as a new issue or comment on an existing issue, and restores cleanly when opened from Issues.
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
  type SheetReference,
} from "./markup_model";
import { addIssueComment, createIssue, getAuthHeaders, getProjectIssues, type IssueResponse } from "./api";

const esc = (s: unknown) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" } as any)[c]);

export function isMarkupableSheet(contentType?: string | null, filename?: string | null): boolean {
  const ct = String(contentType || "").toLowerCase();
  const fn = String(filename || "").toLowerCase();
  return (
    ct === "application/pdf" ||
    ct.startsWith("image/") ||
    /\.(pdf|png|jpe?g|webp)$/.test(fn)
  );
}

export interface SheetMarkupOptions {
  sheet: SheetReference;
  mode: "draw" | "view";
  initialDoc?: MarkupDocument | null;
  issueTitle?: string;
  canEdit?: boolean;
  onSaved?: (issueId: number) => void;
  toast?: (msg: string) => void;
}

export async function openSheetMarkupModal(opts: SheetMarkupOptions): Promise<{ close: () => void }> {
  document.getElementById("sheet-markup-modal")?.remove();

  const { sheet, mode } = opts;
  const isPdf = sheet.content_type === "application/pdf" || /\.pdf$/i.test(sheet.filename);
  const fileUrl = `/api/projects/${sheet.project_id}/handover/documents/${sheet.document_id}/file`;

  const store = new MarkupStore(opts.initialDoc && isValidMarkupDocument(opts.initialDoc) ? opts.initialDoc : null);
  store.setSheet(sheet);

  let tool: MarkupTool = "arrow";
  let color: string = MARKUP_COLORS[0];
  let strokeWidth = 3;
  let drawing = false;
  let draftPoints: NormalizedPoint[] = [];
  let drawEnabled = mode === "draw";

  let concepts: Array<{ id: number; version_no: number; option_name: string }> = [];
  let issues: IssueResponse[] = [];
  if (mode === "draw") {
    try {
      const [cr, iss] = await Promise.all([
        fetch(`/api/projects/${sheet.project_id}/concepts`, { headers: getAuthHeaders() }).then((r) => (r.ok ? r.json() : [])),
        getProjectIssues(sheet.project_id).catch(() => []),
      ]);
      concepts = Array.isArray(cr) ? cr : [];
      issues = Array.isArray(iss) ? iss : [];
    } catch {
      /* ignore */
    }
  }

  const backdrop = document.createElement("div");
  backdrop.id = "sheet-markup-modal";
  backdrop.dataset.mode = mode;
  backdrop.dataset.documentId = String(sheet.document_id);
  backdrop.style.cssText =
    "position:fixed;inset:0;z-index:2600;background:rgba(10,15,28,0.88);display:flex;flex-direction:column;padding:12px;box-sizing:border-box;gap:8px;";

  const tools: Array<[MarkupTool, string]> = [
    ["pen", "Pen"],
    ["arrow", "Arrow"],
    ["rect", "Rect"],
    ["cloud", "Cloud"],
    ["text", "Text"],
  ];

  backdrop.innerHTML = `
    <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:8px 12px;border-radius:10px;background:#0f172a;border:1px solid #334155;color:#f8fafc;font-size:12px;">
      <span style="font-weight:700;color:#7dd3fc;">📄 ${mode === "draw" ? "Sheet Markup" : "Saved Sheet Markup"}:</span>
      <span id="sheet-markup-heading" style="font-weight:600;max-width:280px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(opts.issueTitle || sheet.title || sheet.filename)}</span>
      ${
        mode === "draw"
          ? `
        <span style="width:1px;height:18px;background:#334155;"></span>
        ${tools.map(([k, lbl]) => `<button type="button" class="app-btn app-btn-sm" data-sm-tool="${k}" style="padding:4px 9px;">${lbl}</button>`).join("")}
        <span style="width:1px;height:18px;background:#334155;"></span>
        ${MARKUP_COLORS.map((c) => `<button type="button" data-sm-color="${c}" aria-label="Color ${c}" style="width:18px;height:18px;border-radius:50%;background:${c};border:2px solid #334155;cursor:pointer;padding:0;"></button>`).join("")}
        <span style="width:1px;height:18px;background:#334155;"></span>
        <button type="button" id="sm-undo-btn" class="app-btn app-btn-sm" style="padding:4px 8px;">Undo</button>
        <button type="button" id="sm-redo-btn" class="app-btn app-btn-sm" style="padding:4px 8px;">Redo</button>
        <button type="button" id="sm-clear-btn" class="app-btn app-btn-sm" style="padding:4px 8px;">Clear</button>
        ${isPdf ? `<button type="button" id="sm-pdf-mode-btn" class="app-btn app-btn-sm" style="padding:4px 9px;" title="Toggle between drawing on top of the PDF and scrolling/zooming the PDF">Mode: Drawing</button>` : ""}
      `
          : `<span style="color:#94a3b8;font-size:11.5px;">(${store.shapes.length} markup shape${store.shapes.length === 1 ? "" : "s"})</span>`
      }
      <button type="button" id="sm-close-btn" class="app-btn app-btn-sm" style="margin-left:auto;padding:4px 10px;">Close</button>
    </div>
    ${
      mode === "draw"
        ? `
      <div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:7px 12px;border-radius:10px;background:#0f172a;border:1px solid #334155;color:#f8fafc;font-size:12px;">
        <input id="sm-title-input" type="text" placeholder="Sheet markup title / review note..." value="${esc(sheet.title ? `${sheet.title} markup` : "")}"
          style="flex:1;min-width:180px;background:#1e293b;color:#fff;border:1px solid #475569;border-radius:6px;padding:5px 8px;font-size:12px;" />
        <select id="sm-target-select" style="background:#1e293b;color:#fff;border:1px solid #475569;border-radius:6px;padding:5px 8px;font-size:11.5px;">
          <option value="new">Save as new issue</option>
          ${issues.map((i) => `<option value="${i.id}">Comment on #${i.id}: ${esc(i.title.slice(0, 28))}</option>`).join("")}
        </select>
        ${
          concepts.length
            ? `<select id="sm-concept-select" style="background:#1e293b;color:#fff;border:1px solid #475569;border-radius:6px;padding:5px 8px;font-size:11.5px;">
                <option value="">Design option (optional)</option>
                ${concepts.map((c) => `<option value="${c.id}">v${c.version_no} · ${esc(c.option_name)}</option>`).join("")}
              </select>`
            : ""
        }
        <button type="button" id="sm-save-btn" class="app-btn app-btn-sm app-btn-primary" style="padding:5px 14px;font-weight:700;">Save Sheet Markup</button>
      </div>
    `
        : ""
    }
    <div id="sheet-markup-stage" style="position:relative;flex:1;min-height:0;border-radius:10px;overflow:hidden;border:1px solid #334155;background:#1e293b;display:flex;align-items:center;justify-content:center;">
      ${
        isPdf
          ? `<iframe id="sheet-markup-pdf" src="${fileUrl}#toolbar=0&navpanes=0" style="width:100%;height:100%;border:0;background:#fff;"></iframe>`
          : `<img id="sheet-markup-img" src="${fileUrl}" alt="${esc(sheet.title || sheet.filename)}" style="max-width:100%;max-height:100%;object-fit:contain;display:block;user-select:none;pointer-events:none;" />`
      }
      <canvas id="sheet-markup-canvas" data-mode="${mode}" style="position:absolute;inset:0;width:100%;height:100%;z-index:10;${
        drawEnabled ? "pointer-events:auto;cursor:crosshair;touch-action:none;" : "pointer-events:none;"
      }"></canvas>
    </div>
  `;

  document.body.appendChild(backdrop);

  const stage = backdrop.querySelector("#sheet-markup-stage") as HTMLElement;
  const canvas = backdrop.querySelector("#sheet-markup-canvas") as HTMLCanvasElement;
  const imgEl = backdrop.querySelector("#sheet-markup-img") as HTMLImageElement | null;

  const sizeCanvas = () => {
    const r = stage.getBoundingClientRect();
    const w = Math.max(1, Math.round(r.width));
    const h = Math.max(1, Math.round(r.height));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
  };

  const redraw = () => {
    sizeCanvas();
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const preview: MarkupShape | null =
      drawing && draftPoints.length >= 2
        ? { id: "preview", tool, color, strokeWidth, points: draftPoints }
        : null;
    renderMarkupToCanvas(ctx, store.toJSON(), canvas.width, canvas.height, preview);
  };

  const syncToolbar = () => {
    backdrop.querySelectorAll<HTMLButtonElement>("[data-sm-tool]").forEach((b) => {
      const on = b.dataset.smTool === tool;
      b.style.background = on ? "#2563eb" : "";
      b.style.borderColor = on ? "#60a5fa" : "";
    });
    backdrop.querySelectorAll<HTMLButtonElement>("[data-sm-color]").forEach((b) => {
      b.style.borderColor = b.dataset.smColor === color ? "#38bdf8" : "#334155";
      b.style.transform = b.dataset.smColor === color ? "scale(1.18)" : "";
    });
    const undoBtn = backdrop.querySelector("#sm-undo-btn") as HTMLButtonElement | null;
    const redoBtn = backdrop.querySelector("#sm-redo-btn") as HTMLButtonElement | null;
    if (undoBtn) undoBtn.disabled = !store.canUndo;
    if (redoBtn) redoBtn.disabled = !store.canRedo;
  };

  const onResize = () => redraw();
  window.addEventListener("resize", onResize);

  const close = () => {
    window.removeEventListener("resize", onResize);
    backdrop.remove();
  };

  const canvasPt = (e: PointerEvent): NormalizedPoint => {
    const r = canvas.getBoundingClientRect();
    return normalizePoint(e.clientX - r.left, e.clientY - r.top, r.width, r.height);
  };

  if (mode === "draw") {
    canvas.addEventListener("pointerdown", (e) => {
      if (!drawEnabled) return;
      e.preventDefault();
      const pt = canvasPt(e);
      if (tool === "text") {
        const txt = window.prompt("Sheet callout text:");
        if (txt && txt.trim()) {
          store.addShape({ tool: "text", color, strokeWidth, points: [pt], text: txt.trim() });
          redraw();
          syncToolbar();
        }
        return;
      }
      drawing = true;
      draftPoints = [pt, pt];
      canvas.setPointerCapture?.(e.pointerId);
      redraw();
    });
    canvas.addEventListener("pointermove", (e) => {
      if (!drawing) return;
      const pt = canvasPt(e);
      if (tool === "pen") draftPoints.push(pt);
      else draftPoints[1] = pt;
      redraw();
    });
    canvas.addEventListener("pointerup", (e) => {
      if (!drawing) return;
      const pt = canvasPt(e);
      if (tool === "pen") draftPoints.push(pt);
      else draftPoints[1] = pt;
      drawing = false;
      const pts = draftPoints;
      draftPoints = [];
      if (pts.length >= 2) {
        const [a, b] = [pts[0], pts[pts.length - 1]];
        if (Math.hypot(b[0] - a[0], b[1] - a[1]) > 0.004 || tool === "pen") {
          store.addShape({ tool, color, strokeWidth, points: tool === "pen" ? pts : [a, b] });
        }
      }
      redraw();
      syncToolbar();
    });

    backdrop.querySelectorAll<HTMLButtonElement>("[data-sm-tool]").forEach((b) => {
      b.onclick = () => { tool = b.dataset.smTool as MarkupTool; syncToolbar(); };
    });
    backdrop.querySelectorAll<HTMLButtonElement>("[data-sm-color]").forEach((b) => {
      b.onclick = () => { color = b.dataset.smColor!; syncToolbar(); };
    });
    backdrop.querySelector("#sm-undo-btn")?.addEventListener("click", () => { store.undo(); redraw(); syncToolbar(); });
    backdrop.querySelector("#sm-redo-btn")?.addEventListener("click", () => { store.redo(); redraw(); syncToolbar(); });
    backdrop.querySelector("#sm-clear-btn")?.addEventListener("click", () => { store.clear(); redraw(); syncToolbar(); });
    backdrop.querySelector("#sm-pdf-mode-btn")?.addEventListener("click", (e) => {
      drawEnabled = !drawEnabled;
      canvas.style.pointerEvents = drawEnabled ? "auto" : "none";
      canvas.style.cursor = drawEnabled ? "crosshair" : "default";
      (e.currentTarget as HTMLButtonElement).textContent = drawEnabled ? "Mode: Drawing" : "Mode: Pan/Zoom PDF";
    });

    const captureSheetPng = (): string => {
      const w = Math.max(640, canvas.width || 960);
      const h = Math.max(400, canvas.height || 640);
      const out = document.createElement("canvas");
      out.width = w;
      out.height = h;
      const ctx = out.getContext("2d")!;
      ctx.fillStyle = "#f8fafc";
      ctx.fillRect(0, 0, w, h);
      if (imgEl && imgEl.complete && imgEl.naturalWidth > 0) {
        const scale = Math.min(w / imgEl.naturalWidth, h / imgEl.naturalHeight);
        const dw = imgEl.naturalWidth * scale;
        const dh = imgEl.naturalHeight * scale;
        ctx.drawImage(imgEl, (w - dw) / 2, (h - dh) / 2, dw, dh);
      } else {
        // PDF backdrop card so BCF snapshot clearly identifies the marked-up sheet
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(24, 24, w - 48, h - 48);
        ctx.strokeStyle = "#cbd5e1";
        ctx.lineWidth = 2;
        ctx.strokeRect(24, 24, w - 48, h - 48);
        ctx.fillStyle = "#334155";
        ctx.font = "600 16px sans-serif";
        ctx.fillText(`PDF Sheet: ${sheet.title || sheet.filename}`, 40, 54);
      }
      renderMarkupToCanvas(ctx, store.toJSON(), w, h);
      return out.toDataURL("image/png");
    };

    backdrop.querySelector("#sm-save-btn")?.addEventListener("click", async () => {
      const titleInput = backdrop.querySelector("#sm-title-input") as HTMLInputElement;
      const targetSel = backdrop.querySelector("#sm-target-select") as HTMLSelectElement;
      const conceptSel = backdrop.querySelector("#sm-concept-select") as HTMLSelectElement | null;
      const saveBtn = backdrop.querySelector("#sm-save-btn") as HTMLButtonElement;
      const title = titleInput.value.trim() || `${sheet.title || sheet.filename} markup`;
      const doc = store.toJSON();
      const snapshot = captureSheetPng();
      const conceptId = conceptSel && conceptSel.value ? Number(conceptSel.value) : undefined;
      saveBtn.disabled = true;
      try {
        if (targetSel.value === "new") {
          const created = await createIssue(sheet.project_id, {
            title,
            description: `2D sheet markup on ${sheet.filename}`,
            topic_type: "Remark",
            snapshot_png_base64: snapshot,
            markup_json: doc,
            concept_version_id: conceptId,
          });
          close();
          opts.onSaved?.(created.id);
          opts.toast?.(`Saved sheet markup as Issue #${created.id}.`);
        } else {
          const targetId = Number(targetSel.value);
          await addIssueComment(targetId, title, {
            markup_json: doc,
            snapshot_png_base64: snapshot,
          });
          close();
          opts.onSaved?.(targetId);
          opts.toast?.("Saved sheet markup as comment.");
        }
      } catch (err: any) {
        opts.toast?.(`Failed to save sheet markup: ${err?.message || err}`);
      } finally {
        saveBtn.disabled = false;
      }
    });
  }

  backdrop.querySelector("#sm-close-btn")?.addEventListener("click", close);
  imgEl?.addEventListener("load", () => redraw());

  (window as any).__mtSheetMarkup = {
    getDocument: () => store.toJSON(),
    close,
  };

  syncToolbar();
  requestAnimationFrame(() => redraw());
  return { close };
}

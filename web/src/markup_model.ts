/**
 * T-034: Pure vector markup JSON model, undo/redo history store, revision cloud geometry,
 * and 2D canvas renderer (used for live 3D overlay and burnt-in BCF PNG snapshot compositing).
 */

export const MARKUP_SCHEMA = "mt-markup/1.0" as const;

export type MarkupTool = "pen" | "arrow" | "rect" | "cloud" | "text";

export type NormalizedPoint = [number, number]; // [0..1, 0..1] viewport coordinates

export interface MarkupShape {
  id: string;
  tool: MarkupTool;
  color: string;
  strokeWidth: number;
  points: NormalizedPoint[];
  text?: string;
}

export interface SheetReference {
  document_id: number;
  project_id: number;
  title: string;
  filename: string;
  content_type: string;
  page?: number;
}

export interface MarkupDocument {
  schema: typeof MARKUP_SCHEMA;
  version: 1;
  shapes: MarkupShape[];
  sheet?: SheetReference;
}

export const MARKUP_COLORS = [
  "#ef4444", // red
  "#f59e0b", // amber
  "#22c55e", // green
  "#3b82f6", // blue
  "#ffffff", // white
] as const;

let _seq = 0;
export function nextShapeId(): string {
  _seq += 1;
  return `mk_${Date.now().toString(36)}_${_seq}`;
}

export function clamp01(v: number): number {
  if (!Number.isFinite(v)) return 0;
  return Math.max(0, Math.min(1, v));
}

export function normalizePoint(x: number, y: number, width: number, height: number): NormalizedPoint {
  const w = Math.max(1, width);
  const h = Math.max(1, height);
  return [
    Math.round(clamp01(x / w) * 10000) / 10000,
    Math.round(clamp01(y / h) * 10000) / 10000,
  ];
}

export function isValidMarkupDocument(raw: unknown): raw is MarkupDocument {
  if (!raw || typeof raw !== "object") return false;
  const d = raw as Record<string, unknown>;
  if (d.schema !== MARKUP_SCHEMA || !Array.isArray(d.shapes)) return false;
  return d.shapes.every((s) => {
    if (!s || typeof s !== "object") return false;
    const o = s as Record<string, unknown>;
    return (
      typeof o.id === "string" &&
      ["pen", "arrow", "rect", "cloud", "text"].includes(String(o.tool)) &&
      typeof o.color === "string" &&
      typeof o.strokeWidth === "number" &&
      Array.isArray(o.points) &&
      o.points.length >= 1
    );
  });
}

export function createEmptyMarkup(): MarkupDocument {
  return { schema: MARKUP_SCHEMA, version: 1, shapes: [] };
}

function cloneShapes(shapes: MarkupShape[]): MarkupShape[] {
  return shapes.map((s) => ({
    ...s,
    points: s.points.map(([x, y]) => [x, y] as NormalizedPoint),
  }));
}

/**
 * Undo/redo vector markup history store.
 */
export class MarkupStore {
  private past: MarkupShape[][] = [];
  private present: MarkupShape[] = [];
  private future: MarkupShape[][] = [];
  private sheetRef: SheetReference | undefined = undefined;

  constructor(initial?: MarkupDocument | null) {
    if (initial && isValidMarkupDocument(initial)) {
      this.present = cloneShapes(initial.shapes);
      this.sheetRef = initial.sheet ? { ...initial.sheet } : undefined;
    }
  }

  get shapes(): readonly MarkupShape[] {
    return this.present;
  }

  get canUndo(): boolean {
    return this.past.length > 0;
  }

  get canRedo(): boolean {
    return this.future.length > 0;
  }

  addShape(shape: Omit<MarkupShape, "id"> & { id?: string }): MarkupShape {
    const clean: MarkupShape = {
      id: shape.id || nextShapeId(),
      tool: shape.tool,
      color: shape.color || "#ef4444",
      strokeWidth: Number.isFinite(shape.strokeWidth) && shape.strokeWidth > 0 ? shape.strokeWidth : 3,
      points: shape.points.map(([x, y]) => [clamp01(x), clamp01(y)] as NormalizedPoint),
      ...(shape.text !== undefined ? { text: String(shape.text) } : {}),
    };
    this.past.push(cloneShapes(this.present));
    this.present = [...cloneShapes(this.present), clean];
    this.future = [];
    return clean;
  }

  undo(): boolean {
    const prev = this.past.pop();
    if (!prev) return false;
    this.future.push(cloneShapes(this.present));
    this.present = prev;
    return true;
  }

  redo(): boolean {
    const next = this.future.pop();
    if (!next) return false;
    this.past.push(cloneShapes(this.present));
    this.present = next;
    return true;
  }

  clear(): void {
    if (!this.present.length) return;
    this.past.push(cloneShapes(this.present));
    this.present = [];
    this.future = [];
  }

  load(doc: MarkupDocument | null | undefined): void {
    this.past = [];
    this.future = [];
    this.present = doc && isValidMarkupDocument(doc) ? cloneShapes(doc.shapes) : [];
    this.sheetRef = doc && isValidMarkupDocument(doc) && doc.sheet ? { ...doc.sheet } : undefined;
  }

  setSheet(sheet: SheetReference | undefined): void {
    this.sheetRef = sheet ? { ...sheet } : undefined;
  }

  getSheet(): SheetReference | undefined {
    return this.sheetRef ? { ...this.sheetRef } : undefined;
  }

  toJSON(): MarkupDocument {
    return {
      schema: MARKUP_SCHEMA,
      version: 1,
      shapes: cloneShapes(this.present),
      ...(this.sheetRef ? { sheet: { ...this.sheetRef } } : {}),
    };
  }
}

export interface CloudArc {
  cx: number;
  cy: number;
  r: number;
  startAngle: number;
  endAngle: number;
}

/**
 * Pure geometry generator for scalloped architectural revision cloud arcs around a box [x0, y0, x1, y1].
 */
export function revisionCloudArcs(x0: number, y0: number, x1: number, y1: number, pitch = 18): CloudArc[] {
  const minX = Math.min(x0, x1);
  const maxX = Math.max(x0, x1);
  const minY = Math.min(y0, y1);
  const maxY = Math.max(y0, y1);
  const w = maxX - minX;
  const h = maxY - minY;
  if (w < 4 || h < 4) return [];

  const step = Math.max(10, Math.min(pitch, Math.max(w, h) / 4));
  const corners: Array<[number, number]> = [
    [minX, minY],
    [maxX, minY],
    [maxX, maxY],
    [minX, maxY],
  ];
  const arcs: CloudArc[] = [];
  for (let e = 0; e < 4; e++) {
    const [ax, ay] = corners[e];
    const [bx, by] = corners[(e + 1) % 4];
    const len = Math.hypot(bx - ax, by - ay);
    const count = Math.max(2, Math.round(len / step));
    const seg = len / count;
    const r = seg * 0.56;
    const baseAngle = Math.atan2(by - ay, bx - ax);
    for (let i = 0; i < count; i++) {
      const t = (i + 0.5) / count;
      arcs.push({
        cx: ax + (bx - ax) * t,
        cy: ay + (by - ay) * t,
        r,
        startAngle: baseAngle + Math.PI,
        endAngle: baseAngle,
      });
    }
  }
  return arcs;
}

/**
 * Draw a MarkupDocument onto a 2D canvas context at (width, height).
 */
export function renderMarkupToCanvas(
  ctx: CanvasRenderingContext2D,
  doc: MarkupDocument | null | undefined,
  width: number,
  height: number,
  previewShape?: MarkupShape | null
): void {
  const shapes: MarkupShape[] = [
    ...(doc && isValidMarkupDocument(doc) ? doc.shapes : []),
    ...(previewShape ? [previewShape] : []),
  ];
  const px = (p: NormalizedPoint): [number, number] => [p[0] * width, p[1] * height];

  ctx.save();
  ctx.lineCap = "round";
  ctx.lineJoin = "round";

  for (const s of shapes) {
    if (!s.points.length) continue;
    ctx.strokeStyle = s.color || "#ef4444";
    ctx.fillStyle = s.color || "#ef4444";
    ctx.lineWidth = Math.max(1.5, s.strokeWidth || 3);

    if (s.tool === "pen") {
      ctx.beginPath();
      const [sx, sy] = px(s.points[0]);
      ctx.moveTo(sx, sy);
      for (let i = 1; i < s.points.length; i++) {
        const [x, y] = px(s.points[i]);
        ctx.lineTo(x, y);
      }
      ctx.stroke();
    } else if (s.tool === "arrow" && s.points.length >= 2) {
      const [x0, y0] = px(s.points[0]);
      const [x1, y1] = px(s.points[s.points.length - 1]);
      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);
      ctx.stroke();
      const ang = Math.atan2(y1 - y0, x1 - x0);
      const head = Math.max(12, ctx.lineWidth * 4.5);
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x1 - head * Math.cos(ang - Math.PI / 6), y1 - head * Math.sin(ang - Math.PI / 6));
      ctx.lineTo(x1 - head * Math.cos(ang + Math.PI / 6), y1 - head * Math.sin(ang + Math.PI / 6));
      ctx.closePath();
      ctx.fill();
    } else if (s.tool === "rect" && s.points.length >= 2) {
      const [x0, y0] = px(s.points[0]);
      const [x1, y1] = px(s.points[s.points.length - 1]);
      ctx.strokeRect(Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0));
    } else if (s.tool === "cloud" && s.points.length >= 2) {
      const [x0, y0] = px(s.points[0]);
      const [x1, y1] = px(s.points[s.points.length - 1]);
      const arcs = revisionCloudArcs(x0, y0, x1, y1);
      ctx.beginPath();
      for (const a of arcs) {
        ctx.moveTo(a.cx + a.r * Math.cos(a.startAngle), a.cy + a.r * Math.sin(a.startAngle));
        ctx.arc(a.cx, a.cy, a.r, a.startAngle, a.endAngle, false);
      }
      ctx.stroke();
    } else if (s.tool === "text" && s.text) {
      const [x, y] = px(s.points[0]);
      const fontPx = Math.max(14, Math.round((s.strokeWidth || 3) * 5.2));
      ctx.font = `700 ${fontPx}px -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif`;
      const m = ctx.measureText(s.text);
      const padX = 6;
      const padY = 4;
      ctx.fillStyle = "rgba(15, 23, 42, 0.82)";
      ctx.fillRect(x - padX, y - fontPx - padY + 2, m.width + padX * 2, fontPx + padY * 2);
      ctx.strokeStyle = s.color || "#ef4444";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(x - padX, y - fontPx - padY + 2, m.width + padX * 2, fontPx + padY * 2);
      ctx.fillStyle = s.color || "#ffffff";
      ctx.fillText(s.text, x, y);
    }
  }
  ctx.restore();
}

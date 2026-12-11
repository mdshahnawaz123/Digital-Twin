import { describe, expect, it } from "vitest";
import {
  MARKUP_SCHEMA,
  MarkupStore,
  createEmptyMarkup,
  isValidMarkupDocument,
  normalizePoint,
  revisionCloudArcs,
} from "./markup_model";

describe("T-034 design review markup model", () => {
  it("normalizes and clamps viewport coordinates to [0, 1]", () => {
    expect(normalizePoint(250, 100, 1000, 500)).toEqual([0.25, 0.2]);
    expect(normalizePoint(-40, 9999, 800, 600)).toEqual([0, 1]);
  });

  it("supports pen, arrow, rect, cloud, text shapes with undo/redo and JSON round-trip", () => {
    const store = new MarkupStore();
    expect(store.shapes).toHaveLength(0);
    expect(store.canUndo).toBe(false);
    expect(store.canRedo).toBe(false);

    store.addShape({ tool: "arrow", color: "#ef4444", strokeWidth: 3, points: [[0.1, 0.2], [0.5, 0.4]] });
    store.addShape({ tool: "cloud", color: "#f59e0b", strokeWidth: 3, points: [[0.3, 0.3], [0.6, 0.6]] });
    store.addShape({ tool: "text", color: "#ffffff", strokeWidth: 3, points: [[0.32, 0.28]], text: "Check slab" });
    expect(store.shapes).toHaveLength(3);
    expect(store.canUndo).toBe(true);

    // Undo / redo stack
    expect(store.undo()).toBe(true);
    expect(store.shapes).toHaveLength(2);
    expect(store.canRedo).toBe(true);
    expect(store.redo()).toBe(true);
    expect(store.shapes).toHaveLength(3);

    // JSON round-trip & schema validation
    const doc = store.toJSON();
    expect(doc.schema).toBe(MARKUP_SCHEMA);
    expect(isValidMarkupDocument(doc)).toBe(true);

    const restored = new MarkupStore(doc);
    expect(restored.shapes).toHaveLength(3);
    expect(restored.shapes[0].tool).toBe("arrow");
    expect(restored.shapes[1].tool).toBe("cloud");
    expect(restored.shapes[2].text).toBe("Check slab");

    // Clear is undoable
    restored.clear();
    expect(restored.shapes).toHaveLength(0);
    expect(restored.undo()).toBe(true);
    expect(restored.shapes).toHaveLength(3);
  });

  it("rejects malformed markup JSON payloads", () => {
    expect(isValidMarkupDocument(null)).toBe(false);
    expect(isValidMarkupDocument({ schema: "wrong/1.0", shapes: [] })).toBe(false);
    expect(isValidMarkupDocument({ schema: MARKUP_SCHEMA, shapes: [{ id: "1", tool: "bad", color: "#fff", strokeWidth: 2, points: [[0, 0]] }] })).toBe(false);
    expect(isValidMarkupDocument(createEmptyMarkup())).toBe(true);
  });

  it("generates scalloped revision cloud arcs around a dragged box", () => {
    const arcs = revisionCloudArcs(100, 100, 300, 220, 20);
    expect(arcs.length).toBeGreaterThanOrEqual(8);
    expect(arcs.every((a) => Number.isFinite(a.cx) && Number.isFinite(a.cy) && a.r > 0)).toBe(true);
    expect(revisionCloudArcs(10, 10, 11, 11)).toHaveLength(0);
  });

  it("preserves optional 2D sheet reference metadata across store load and JSON round-trip", () => {
    const sheet = {
      document_id: 42,
      project_id: 7,
      title: "A101 Ground Floor Plan",
      filename: "A101.pdf",
      content_type: "application/pdf",
      page: 1,
    };
    const store = new MarkupStore();
    store.setSheet(sheet);
    store.addShape({ tool: "arrow", color: "#ef4444", strokeWidth: 3, points: [[0.2, 0.2], [0.6, 0.5]] });
    const doc = store.toJSON();
    expect(isValidMarkupDocument(doc)).toBe(true);
    expect(doc.sheet).toEqual(sheet);

    const restored = new MarkupStore(doc);
    expect(restored.getSheet()).toEqual(sheet);
    expect(restored.toJSON().sheet).toEqual(sheet);
  });
});

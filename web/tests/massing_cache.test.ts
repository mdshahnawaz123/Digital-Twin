import { beforeEach, describe, expect, it } from "vitest";
import { massingKey, recalledMassing, rememberMassing } from "../src/massing_cache";

const store = new Map<string, string>();
(globalThis as any).localStorage = {
  get length() { return store.size; },
  key: (i: number) => [...store.keys()][i] ?? null,
  getItem: (k: string) => store.get(k) ?? null,
  setItem: (k: string, v: string) => void store.set(k, v),
  removeItem: (k: string) => void store.delete(k),
};

const rec = { id: 7, sha256: "abc", place_x: 10, place_y: 0, place_z: -5, place_rot_deg: 0 };
const box = { min: { x: 0, y: 0, z: 0 }, max: { x: 40, y: 120, z: 30 } };

describe("Q3 remembered massing", () => {
  beforeEach(() => store.clear());

  it("remembers and recalls a model's box", () => {
    rememberMassing(rec, box);
    expect(recalledMassing(rec)).toEqual(box);
  });

  it("a re-upload (new sha) or a move forgets it, and old keys are cleaned up", () => {
    rememberMassing(rec, box);
    expect(recalledMassing({ ...rec, sha256: "def" })).toBeNull();
    expect(recalledMassing({ ...rec, place_x: 11 })).toBeNull();
    rememberMassing({ ...rec, sha256: "def" }, box);
    expect([...store.keys()].filter((k) => k.includes(":7:"))).toEqual([massingKey({ ...rec, sha256: "def" })]);
  });

  it("ignores broken boxes and broken storage", () => {
    rememberMassing(rec, { min: { x: 0, y: 0, z: 0 }, max: { x: Infinity, y: 1, z: 1 } } as any);
    expect(recalledMassing(rec)).toBeNull();
    store.set(massingKey(rec), "{not json");
    expect(recalledMassing(rec)).toBeNull();
  });
});

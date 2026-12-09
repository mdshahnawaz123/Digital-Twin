import { describe, it, expect, beforeEach } from "vitest";
import { FragCache } from "../src/fragCache";

describe("FragCache", () => {
  // Mock Cache API for Node/Vitest environment
  const mockStorage = new Map<string, Response>();

  const mockCache = {
    match: async (request: any) => {
      const url = typeof request === "string" ? request : request.url;
      const res = mockStorage.get(url);
      return res ? res.clone() : undefined;
    },
    put: async (request: any, response: Response) => {
      const url = typeof request === "string" ? request : request.url;
      mockStorage.set(url, response.clone());
    },
    delete: async (request: any) => {
      const url = typeof request === "string" ? request : request.url;
      return mockStorage.delete(url);
    },
    keys: async () => {
      return Array.from(mockStorage.keys()).map((url) => new Request(url));
    },
  };

  const mockCaches = {
    open: async (_name: string) => mockCache,
    delete: async (_name: string) => {
      mockStorage.clear();
      return true;
    },
  };

  beforeEach(() => {
    mockStorage.clear();
    (globalThis as any).caches = mockCaches;
  });

  it("generates correct cache URL key", () => {
    const key = FragCache.getCacheKey(42, "abcd1234ef5678");
    expect(key).toBe("https://masterplan-twin.local/cache/frag/42?sha256=abcd1234ef5678");
  });

  it("stores and retrieves ArrayBuffer by modelId and sha256", async () => {
    const buffer = new Uint8Array([1, 2, 3, 4, 5]).buffer;
    await FragCache.put(101, "hash_v1", buffer);

    const hit = await FragCache.get(101, "hash_v1");
    expect(hit).not.toBeNull();
    expect(new Uint8Array(hit!)).toEqual(new Uint8Array([1, 2, 3, 4, 5]));
  });

  it("returns null on cache miss or mismatched sha256", async () => {
    const buffer = new Uint8Array([10, 20]).buffer;
    await FragCache.put(102, "hash_old", buffer);

    const miss = await FragCache.get(102, "hash_new");
    expect(miss).toBeNull();
  });

  it("invalidates older version when a new version is stored", async () => {
    const buf1 = new Uint8Array([1, 1]).buffer;
    const buf2 = new Uint8Array([2, 2]).buffer;

    await FragCache.put(200, "hash_old", buf1);
    expect(await FragCache.get(200, "hash_old")).not.toBeNull();

    await FragCache.put(200, "hash_new", buf2);
    // Old version should be evicted
    expect(await FragCache.get(200, "hash_old")).toBeNull();
    // New version should be available
    const hitNew = await FragCache.get(200, "hash_new");
    expect(hitNew).not.toBeNull();
    expect(new Uint8Array(hitNew!)).toEqual(new Uint8Array([2, 2]));
  });

  it("clears entire cache cleanly", async () => {
    await FragCache.put(301, "h1", new Uint8Array([1]).buffer);
    await FragCache.put(302, "h2", new Uint8Array([2]).buffer);

    await FragCache.clear();
    expect(await FragCache.get(301, "h1")).toBeNull();
    expect(await FragCache.get(302, "h2")).toBeNull();
  });
});

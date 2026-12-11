/**
 * Masterplan Twin - Client-side Fragment Binary Cache
 * Caches .frag ArrayBuffers in the browser's Cache API (or IndexedDB fallback),
 * keyed by `${modelId}:${sha256}`.
 * Invalidation occurs automatically when sha256 changes (e.g. model re-uploaded).
 */

const CACHE_NAME = "mt-frag-cache-v1";

export class FragCache {
  private static isCacheApiSupported(): boolean {
    return typeof globalThis !== "undefined" && "caches" in globalThis && Boolean(globalThis.caches);
  }

  /**
   * Generates a unique, normalized cache URL key for a model file.
   */
  public static getCacheKey(modelId: number, sha256?: string): string {
    const hash = sha256 || "nohash";
    return `https://masterplan-twin.local/cache/frag/${modelId}?sha256=${hash}`;
  }

  /**
   * Retrieves a cached ArrayBuffer if available and matching sha256.
   */
  public static async get(modelId: number, sha256?: string): Promise<ArrayBuffer | null> {
    if (!this.isCacheApiSupported() || !sha256) return null;
    try {
      const cache = await caches.open(CACHE_NAME);
      const key = this.getCacheKey(modelId, sha256);
      const match = await cache.match(key);
      if (match) {
        return await match.arrayBuffer();
      }
    } catch (err) {
      console.warn(`[FragCache] Read error for model ${modelId}:`, err);
    }
    return null;
  }

  /**
   * Stores a fetched ArrayBuffer in the cache keyed by modelId and sha256.
   * Cleans up any prior outdated versions for the same modelId.
   */
  public static async put(modelId: number, sha256: string, buffer: ArrayBuffer): Promise<void> {
    if (!this.isCacheApiSupported() || !sha256) return;
    try {
      const cache = await caches.open(CACHE_NAME);

      // Invalidate any older versions of this model in cache
      await this.invalidateModel(modelId, sha256);

      const key = this.getCacheKey(modelId, sha256);
      const response = new Response(buffer.slice(0), {
        headers: {
          "Content-Type": "application/octet-stream",
          "X-Frag-Model-Id": String(modelId),
          "X-Frag-Sha256": sha256,
        },
      });
      await cache.put(key, response);
    } catch (err) {
      console.warn(`[FragCache] Write error for model ${modelId}:`, err);
    }
  }

  /**
   * Invalidate cached versions of a model.
   * If exceptSha256 is provided, only removes versions that don't match that sha256.
   */
  public static async invalidateModel(modelId: number, exceptSha256?: string): Promise<void> {
    if (!this.isCacheApiSupported()) return;
    try {
      const cache = await caches.open(CACHE_NAME);
      const keys = await cache.keys();
      const prefix = `https://masterplan-twin.local/cache/frag/${modelId}?sha256=`;

      for (const req of keys) {
        if (req.url.startsWith(prefix)) {
          if (!exceptSha256 || !req.url.endsWith(`sha256=${exceptSha256}`)) {
            await cache.delete(req);
          }
        }
      }
    } catch (err) {
      console.warn(`[FragCache] Invalidation error for model ${modelId}:`, err);
    }
  }

  /**
   * Clears the entire fragment cache.
   */
  public static async clear(): Promise<void> {
    if (!this.isCacheApiSupported()) return;
    try {
      await caches.delete(CACHE_NAME);
    } catch (err) {
      console.warn("[FragCache] Clear error:", err);
    }
  }
}

import { describe, it, expect, vi } from "vitest";
import * as THREE from "three";
import {
  classifyMaterial,
  buildPbrMaterial,
  extractVisibleScene,
  disposeRenderResources,
  TooManyTrianglesError,
  MATERIAL_PRESETS,
  MAX_RENDER_TRIANGLES,
  type ExtractableFragmentModel,
} from "../src/render_materials";

/** Helper: build a simple cube MeshData (12 triangles) centered at (cx, cy, cz). */
function makeCubeMeshData(cx = 0, cy = 0, cz = 0, size = 2) {
  const box = new THREE.BoxGeometry(size, size, size);
  const pos = box.getAttribute("position").array as Float32Array;
  const idx = box.getIndex()!.array as Uint16Array;
  const m = new THREE.Matrix4().makeTranslation(cx, cy, cz);
  const res = {
    transform: m,
    positions: new Float32Array(pos),
    indices: new Uint16Array(idx),
  };
  box.dispose();
  return res;
}

describe("T-016 Render — PBR Material Table", () => {
  it("maps IFC classes and material names to the expected PBR presets", () => {
    expect(classifyMaterial("IFCWINDOW", null)).toBe("glass");
    expect(classifyMaterial("IFCCURTAINWALL", null)).toBe("glass");
    expect(classifyMaterial("IFCSLAB", null)).toBe("concrete");
    expect(classifyMaterial("IFCCOLUMN", null)).toBe("concrete");
    expect(classifyMaterial("IFCRAILING", null)).toBe("metal");
    expect(classifyMaterial("IFCDOOR", null)).toBe("timber");
    expect(classifyMaterial("IFCWALL", null)).toBe("plaster");
    expect(classifyMaterial("IFCSITE", null)).toBe("landscape");

    // Material name overrides IFC class when explicit
    expect(classifyMaterial("IFCWALL", "Clear Double Glazing Glass")).toBe("glass");
    expect(classifyMaterial("IFCSLAB", "Oak Timber Parquet")).toBe("timber");
    expect(classifyMaterial("IFCWALL", "Brushed Stainless Steel")).toBe("metal");
    expect(classifyMaterial("IFCROOF", "Precast Concrete Panel")).toBe("concrete");
    expect(classifyMaterial("IFCSLAB", "Turf Grass Lawn")).toBe("landscape");
    expect(classifyMaterial("IFCCOLUMN", "White Gypsum Plaster")).toBe("plaster");
  });

  it("returns 'default' when neither class nor material name matches (never invents data)", () => {
    expect(classifyMaterial(null, null)).toBe("default");
    expect(classifyMaterial("", "")).toBe("default");
    expect(classifyMaterial("IFCBUILDINGELEMENTPROXY", "Unknown_XYZ_123")).toBe("default");
  });

  it("builds glass as transmissive low-roughness MeshPhysicalMaterial and preserves viewer colours", () => {
    const glass = buildPbrMaterial("glass", 0x99ccff, 0.35);
    expect(glass).toBeInstanceOf(THREE.MeshPhysicalMaterial);
    const phys = glass as THREE.MeshPhysicalMaterial;
    expect(phys.transmission).toBeGreaterThan(0.5);
    expect(phys.roughness).toBeLessThan(0.15);
    expect(phys.ior).toBeCloseTo(MATERIAL_PRESETS.glass.ior, 2);
    glass.dispose();

    const fallbackMat = buildPbrMaterial("default", 0x336699, 1.0);
    expect(fallbackMat).toBeInstanceOf(THREE.MeshStandardMaterial);
    expect(fallbackMat.color.getHex()).toBe(0x336699);
    fallbackMat.dispose();
  });
});

describe("T-016 Render — Scene Extraction, Triangle Cap, and Filtering", () => {
  it("respects hidden models, hidden/filtered items, and active section plane", async () => {
    const visibleCube = makeCubeMeshData(0, 1, 0, 2); // 12 tris, y in [0, 2]
    const hiddenCube = makeCubeMeshData(10, 1, 0, 2); // 12 tris, hidden by getVisible=false
    const otherModelCube = makeCubeMeshData(20, 1, 0, 2); // 12 tris, hidden model

    const modelA: ExtractableFragmentModel = {
      modelId: 1,
      visible: true,
      matrixWorld: new THREE.Matrix4(),
      getItemsIdsWithGeometry: async () => [101, 102],
      getVisible: async () => [true, false], // 102 is filtered/hidden
      getItemsWithGeometryCategories: async () => ["IFCWALL", "IFCWINDOW"],
      getItemsMaterialDefinition: async (ids) => [
        { definition: { color: new THREE.Color(0xabcdef), opacity: 1.0 }, localIds: ids },
      ],
      getItemsGeometry: async (ids) =>
        ids.map((id) => (id === 101 ? [visibleCube] : [hiddenCube])),
    };

    const modelB: ExtractableFragmentModel = {
      modelId: 2,
      visible: false, // whole model hidden
      matrixWorld: new THREE.Matrix4(),
      getItemsIdsWithGeometry: async () => [201],
      getVisible: async () => [true],
      getItemsGeometry: async () => [[otherModelCube]],
    };

    const extracted = await extractVisibleScene({
      models: [modelA, modelB],
      includeGroundPlane: false,
    });

    // Only item 101 (12 triangles) should be extracted
    expect(extracted.triangleCount).toBe(12);
    expect(extracted.meshCount).toBe(1);
    const mat = extracted.materials[0] as THREE.MeshStandardMaterial;
    expect(mat.color.getHex()).toBe(0xabcdef);
    disposeRenderResources(extracted);

    // Now clip everything above y=5 with a plane keeping y >= 5 (cube is at y in [0, 2])
    const clipPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -5);
    const clipped = await extractVisibleScene({
      models: [modelA],
      sectionPlane: clipPlane,
      includeGroundPlane: false,
    });
    expect(clipped.triangleCount).toBe(0);
    expect(clipped.meshCount).toBe(0);
    disposeRenderResources(clipped);
  });

  it("refuses with a clear message when visible triangles exceed the cap", async () => {
    expect(MAX_RENDER_TRIANGLES).toBe(3_000_000);

    // Create a mesh with 200 triangles and set a low test cap of 50 to prove refusal without allocating 3M tris
    const sphere = new THREE.SphereGeometry(5, 16, 12); // > 300 triangles
    const md = {
      transform: new THREE.Matrix4(),
      positions: new Float32Array(sphere.getAttribute("position").array),
      indices: new Uint16Array(sphere.getIndex()!.array),
    };
    sphere.dispose();

    const heavyModel: ExtractableFragmentModel = {
      modelId: 99,
      visible: true,
      matrixWorld: new THREE.Matrix4(),
      getItemsIdsWithGeometry: async () => [1],
      getVisible: async () => [true],
      getItemsGeometry: async () => [[md]],
    };

    await expect(
      extractVisibleScene({
        models: [heavyModel],
        maxTriangles: 50,
        includeGroundPlane: false,
      })
    ).rejects.toThrowError(TooManyTrianglesError);

    await expect(
      extractVisibleScene({
        models: [heavyModel],
        maxTriangles: 50,
        includeGroundPlane: false,
      })
    ).rejects.toThrow("Too much is visible to render. Hide models or zoom in.");
  });
});

describe("T-016 Render — Cancel & Full Resource Disposal", () => {
  it("disposes every geometry, material, texture, render target, BVH, pathTracer, and renderer", () => {
    const g1 = new THREE.BoxGeometry(1, 1, 1);
    const g2 = new THREE.BoxGeometry(2, 2, 2);
    const g1Dispose = vi.spyOn(g1, "dispose");
    const g2Dispose = vi.spyOn(g2, "dispose");
    const bvhDispose = vi.fn();
    (g1 as any).disposeBoundsTree = bvhDispose;

    const m1 = new THREE.MeshStandardMaterial();
    const m2 = new THREE.MeshPhysicalMaterial();
    const m1Dispose = vi.spyOn(m1, "dispose");
    const m2Dispose = vi.spyOn(m2, "dispose");

    const t1 = new THREE.DataTexture(new Uint8Array(4), 1, 1);
    const t1Dispose = vi.spyOn(t1, "dispose");

    const rt1 = new THREE.WebGLRenderTarget(16, 16);
    const rt1Dispose = vi.spyOn(rt1, "dispose");

    const ptDispose = vi.fn();
    const lowResDispose = vi.fn();
    const fakePathTracer = {
      dispose: ptDispose,
      _lowResPathTracer: { dispose: lowResDispose },
    };

    const loseContext = vi.fn();
    const rendererDispose = vi.fn();
    const fakeRenderer = {
      dispose: rendererDispose,
      getContext: () => ({ getExtension: () => ({ loseContext }) }),
    } as unknown as THREE.WebGLRenderer;

    const report = disposeRenderResources({
      geometries: [g1, g2],
      materials: [m1, m2],
      textures: [t1],
      renderTargets: [rt1],
      pathTracer: fakePathTracer,
      renderer: fakeRenderer,
    });

    expect(report.geometries).toBe(2);
    expect(report.materials).toBe(2);
    expect(report.textures).toBe(1);
    expect(report.renderTargets).toBe(1);
    expect(report.bvhDisposed).toBe(true);
    expect(report.pathTracerDisposed).toBe(true);
    expect(report.rendererDisposed).toBe(true);

    expect(g1Dispose).toHaveBeenCalledTimes(1);
    expect(g2Dispose).toHaveBeenCalledTimes(1);
    expect(bvhDispose).toHaveBeenCalledTimes(1);
    expect(m1Dispose).toHaveBeenCalledTimes(1);
    expect(m2Dispose).toHaveBeenCalledTimes(1);
    expect(t1Dispose).toHaveBeenCalledTimes(1);
    expect(rt1Dispose).toHaveBeenCalledTimes(1);
    expect(ptDispose).toHaveBeenCalledTimes(1);
    expect(lowResDispose).toHaveBeenCalledTimes(1);
    expect(rendererDispose).toHaveBeenCalledTimes(1);
    expect(loseContext).toHaveBeenCalledTimes(1);
  });

  it("aborts cleanly when signal is cancelled mid-extraction", async () => {
    const controller = new AbortController();
    controller.abort();

    const model: ExtractableFragmentModel = {
      modelId: 1,
      visible: true,
      matrixWorld: new THREE.Matrix4(),
      getItemsIdsWithGeometry: async () => [1],
      getVisible: async () => [true],
      getItemsGeometry: async () => [[makeCubeMeshData()]],
    };

    await expect(
      extractVisibleScene({ models: [model], signal: controller.signal })
    ).rejects.toThrow("Render cancelled");
  });
});
